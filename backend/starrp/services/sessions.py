"""Encerrar todas as sessões de um usuário (S-12, docs/SEGURANCA.md): senha trocada ou redefinida.

- refresh tokens: todos para a blacklist (não renovam mais);
- access tokens já emitidos: o middleware recusa os anteriores a `UserProfile.sessions_revoked_at`.
"""
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from starrp.models import UserProfile


def revoke_all(user):
    now = timezone.now()
    UserProfile.all_objects.filter(user=user).update(sessions_revoked_at=now)
    if user.is_superuser:  # entra em qualquer conta sem perfil (X-Account-ID): o corte fica no cache (R4-22)
        lifetime = settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"]
        cache.set(_cache_key(user), int(now.timestamp()), int(lifetime.total_seconds()) + 60)
    outstanding = OutstandingToken.objects.filter(user=user, expires_at__gt=now).exclude(blacklistedtoken__isnull=False)
    BlacklistedToken.objects.bulk_create([BlacklistedToken(token=t) for t in outstanding], ignore_conflicts=True)
    _close_sockets(user)


def _cache_key(user):
    return f"starrp:sessions-revoked:{user.pk}"


def revoked_at(user, profile):
    """Segundo (epoch) a partir do qual o access token vale, ou `None`."""
    moment = getattr(profile, "sessions_revoked_at", None)
    if moment is not None:
        return int(moment.timestamp())
    return cache.get(_cache_key(user)) if user.is_superuser else None


def _close_sockets(user):
    """WebSocket aberto com a senha antiga (Cosmos, importação) fecha na hora (rodada 1, P-9)."""
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    from starrp.core.sockets import session_group

    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(session_group(user.pk), {"type": "session.revoked"})
    except Exception:  # noqa: BLE001 — sem camada de canais: a próxima mensagem do socket confere sozinha
        pass
