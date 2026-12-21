"""O que todo WebSocket do sistema confere: login, sessão encerrada e acesso (S-12, S-15).

O consumidor diz quem pode (`allowed`) e o que faz depois de aceito (`opened`). Códigos de fechamento que a tela
entende: 4401 = renove o login e volte; 4403 = sem acesso, pare.
"""
import json
import time

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.db import close_old_connections
from rest_framework.utils.encoders import JSONEncoder

CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403
SESSION_RECHECK = 30  # segundos entre uma conferência da sessão no banco e outra


def session_group(user_id):
    """Todas as conexões abertas do usuário: `services/sessions.py` fecha por aqui ao trocar a senha."""
    return f"session_{user_id}"


@database_sync_to_async
def _revoked(user_id, issued):
    """Senha trocada/redefinida depois que o token saiu (`UserProfile.sessions_revoked_at`, S-12)."""
    from starrp.models import UserProfile

    revoked = (UserProfile.all_objects.filter(user_id=user_id).exclude(sessions_revoked_at=None)
               .values_list("sessions_revoked_at", flat=True).first())
    return revoked is not None and (issued is None or int(issued) < int(revoked.timestamp()))


def in_thread(fn):
    """Roda `fn` numa thread do pool, com conexão de banco própria e limpa (como uma requisição)."""
    def run(*args):
        close_old_connections()
        try:
            return fn(*args)
        finally:
            close_old_connections()
    return sync_to_async(run, thread_sensitive=False)


class AuthenticatedConsumer(AsyncJsonWebsocketConsumer):
    @classmethod
    async def encode_json(cls, content):
        """Como a API responde: o serializer devolve UUID, data e Decimal, que o `json` puro recusa."""
        return json.dumps(content, cls=JSONEncoder)

    async def allowed(self, user):
        """Esta pessoa pode abrir esta conexão?"""
        raise NotImplementedError

    async def opened(self):
        """Depois de conferido: entra nos grupos, aceita e começa."""
        await self.accept()

    async def _refuse(self, code):
        """Recusa com o código que a tela entende. Fechar ANTES de aceitar vira um 403 no handshake e o navegador só
        vê 1006: a tela não renovava o cookie e ficava reconectando com o token vencido. Aceitar e fechar na hora
        não entrega nada."""
        await self.accept()
        await self.close(code=code)

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated or await _revoked(user.pk, self.scope.get("token_iat")):
            await self._refuse(CLOSE_UNAUTHENTICATED)
            return
        if not await self.allowed(user):
            await self._refuse(CLOSE_FORBIDDEN)
            return
        self.user_id = user.pk
        self.checked_at = time.monotonic()
        await self.channel_layer.group_add(session_group(user.pk), self.channel_name)
        await self.opened()

    async def disconnect(self, code):
        if getattr(self, "user_id", None):
            await self.channel_layer.group_discard(session_group(self.user_id), self.channel_name)

    def param(self, name):
        params = dict(part.split("=", 1) for part in self.scope.get("query_string", b"").decode().split("&") if "=" in part)
        return params.get(name) or None

    async def _session_ended(self):
        """Token vencido ou senha trocada: fecha (a tela renova pelo cookie e reconecta)."""
        expires = self.scope.get("token_exp")
        if expires is not None and time.time() >= int(expires):
            return True
        if time.monotonic() - getattr(self, "checked_at", 0) < SESSION_RECHECK:
            return False
        self.checked_at = time.monotonic()
        return await _revoked(self.user_id, self.scope.get("token_iat"))

    async def session_revoked(self, message):
        """`sessions.revoke_all`: fecha na hora as abas abertas do usuário."""
        await self.close(code=CLOSE_UNAUTHENTICATED)
