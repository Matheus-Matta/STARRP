"""WebSocket da importação aberta: `ws(s)://<host>/api/v1/ws/imports/?job=<id>`.

Manda as linhas à medida que o worker lê, o progresso e o resultado de cada linha gravada (eventos em
`services/imports/feed.py`). A tela só manda {"type": "ping"}; corrigir, aprovar e recusar são pela API.
"""
import asyncio
import logging
import uuid

from channels.db import database_sync_to_async

from starrp.core.permissions import has_permission_code
from starrp.core.sockets import CLOSE_UNAUTHENTICATED, AuthenticatedConsumer, in_thread
from starrp.core.tenant import clear_current_account
from starrp.services.cosmos.bridge import CosmosDenied, actor_for
from starrp.services.imports import jobs
from starrp.services.imports.feed import Feed

logger = logging.getLogger(__name__)

# De quanto em quanto tempo olha o banco sem ter sido avisado: rápido enquanto o worker anda.
BUSY_WAIT, IDLE_WAIT = 1, 15


def _bound(user):
    """Entra na conta da pessoa (todas as filiais que ela alcança). Quem chama limpa depois."""
    actor_for(user, "*").bind()


@database_sync_to_async
def _can_use(user):
    try:
        _bound(user)
        return has_permission_code(user, "imports.view")
    except CosmosDenied:
        return False
    finally:
        clear_current_account()


def _next(feed, user):
    try:
        _bound(user)
        return feed.next(user)
    except CosmosDenied:
        return [{"type": "gone"}], False, False
    finally:
        clear_current_account()


class ImportConsumer(AuthenticatedConsumer):
    async def allowed(self, user):
        return await _can_use(user)

    async def opened(self):
        try:
            job_id = str(uuid.UUID(self.param("job") or ""))
        except ValueError:
            await self.accept()
            await self.send_json({"type": "gone"})
            await self.close()
            return
        self.group, self.changed = jobs.group(job_id), asyncio.Event()
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        self.task = asyncio.ensure_future(self._run(Feed(job_id)))

    async def disconnect(self, code):
        await super().disconnect(code)
        if getattr(self, "group", None):
            self.task.cancel()
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def _run(self, feed):
        try:
            await self._stream(feed)
        except Exception:  # noqa: BLE001 — banco fora do ar por um instante: fecha e a tela reconecta
            logger.exception("Importação %s: a conexão da tela caiu", feed.job_id)
            await self.close(code=1011)

    async def _stream(self, feed):
        fetch = in_thread(_next)
        while True:
            if await self._session_ended():
                await self.close(code=CLOSE_UNAUTHENTICATED)
                return
            self.changed.clear()  # antes de ler: um aviso que chegue durante a leitura não se perde
            events, more, busy = await fetch(feed, self.scope["user"])
            for event in events:
                await self.send_json(event)
                if event["type"] == "gone":
                    await self.close()
                    return
            if more:
                continue
            try:
                await asyncio.wait_for(self.changed.wait(), timeout=BUSY_WAIT if busy else IDLE_WAIT)
            except TimeoutError:
                pass

    async def import_changed(self, message):
        self.changed.set()

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong"})
