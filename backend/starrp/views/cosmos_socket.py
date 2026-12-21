"""WebSocket do widget da Cosmos: `ws(s)://<host>/api/v1/ws/cosmos/?store=<id|*>`.

O widget manda:
    {"type": "message", "conversation": "<id>" | null, "text": "...", "finding": "<id>"?,
     "page": {"path", "title"}?, "attachments": ["<id>", ...]?}   (anexos enviados antes em /cosmos/attachments/)
    {"type": "decide", "action": "<id>" | "actions": ["<id>", ...], "approve": true | false}
    {"type": "stop", "conversation": "<id>"}                       (Parar a resposta em andamento)
    {"type": "request", "id": "r1", "op": "conversations" | "messages" | "rename" | "remove" | "findings" |
     "resolve" | "status", "params": {...}}         → {"type": "response", "id": "r1", "ok", "data" | "error"}
     (o que o widget pedia por HTTP: ver `services/cosmos/rpc.py`)
    {"type": "ping"}

E recebe (todas as abas do usuário, pelo grupo `cosmos_<id>`): `conversation`, `message`,
`delta`, `status`, `typing`, `action`, `alert`, `error` — ver `services/cosmos/agent.py`.

A resposta do modelo roda numa thread à parte (`thread_sensitive=False`): uma conversa longa
não segura as dos outros usuários nem as próximas mensagens deste.
"""
import asyncio

from channels.db import database_sync_to_async

from starrp.core.permissions import has_permission_code
from starrp.core.sockets import CLOSE_UNAUTHENTICATED, AuthenticatedConsumer
from starrp.core.sockets import in_thread as _in_thread
from starrp.services.cosmos import agent, events, rpc


@database_sync_to_async
def _can_use(user):
    from starrp.core.tenant import clear_current_account
    from starrp.services.cosmos.bridge import CosmosDenied, actor_for

    try:
        actor = actor_for(user, "*")
        return actor.account.cosmos_active and has_permission_code(user, "cosmos.view")
    except CosmosDenied:
        return False
    finally:
        clear_current_account()


class CosmosConsumer(AuthenticatedConsumer):
    async def allowed(self, user):
        return await _can_use(user)

    async def opened(self):
        self.store_id = self.param("store")
        self.group = events.group(self.user_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_json({"type": "ready", "enabled": agent.enabled()})

    async def disconnect(self, code):
        await super().disconnect(code)
        if getattr(self, "group", None):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        kind = content.get("type") if isinstance(content, dict) else None
        if kind != "ping" and await self._session_ended():
            await self.send_json({"type": "error", "code": "session_expired", "message": "Sessão encerrada."})
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return
        if kind == "ping":
            await self.send_json({"type": "pong"})
        elif kind == "store":
            self.store_id = content.get("store") or None
        elif kind == "message":
            run = _in_thread(agent.send_message)
            self._spawn(run(self.user_id, content.get("text", ""), content.get("conversation") or None,
                            content.get("store") or self.store_id, content.get("finding") or None,
                            content.get("page") or None, content.get("attachments") or None))
        elif kind == "decide":
            run = _in_thread(agent.decide)
            self._spawn(run(self.user_id, content.get("actions") or content.get("action"), bool(content.get("approve"))))
        elif kind == "request":
            # Rápido (lista, falas, alertas): responde direto, sem fila; o `id` casa a resposta com o pedido.
            reply = await _in_thread(rpc.handle)(self.user_id, self.store_id, str(content.get("op") or ""),
                                                 content.get("params") or {})
            await self.send_json({"type": "response", "id": content.get("id"), **reply})
        elif kind == "stop" and content.get("conversation"):
            await _in_thread(agent.stop)(self.user_id, str(content["conversation"]))

    def _spawn(self, coroutine):
        # Fica rodando sozinho; o que ele produzir chega pelo grupo (`cosmos_event`).
        task = asyncio.ensure_future(coroutine)
        self._tasks = getattr(self, "_tasks", set())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def cosmos_event(self, message):
        await self.send_json(message["event"])
