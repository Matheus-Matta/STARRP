"""Limites de requisição: só para quem NÃO está logado. Usuário autenticado não tem limite."""
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle


class AnonScopedRateThrottle(ScopedRateThrottle):
    """O limite por escopo (login, redefinição de senha, formulários públicos) vale só para anônimos.

    O escopo vem do `throttle_scope` da view ou, sem ele, do `scope` da subclasse (ex.: `CareersSubmitThrottle`).
    O ScopedRateThrottle do DRF só olha a view: sem `throttle_scope`, ele deixava passar tudo."""

    def allow_request(self, request, view):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return True
        self.scope = getattr(view, self.scope_attr, None) or type(self).scope
        if not self.scope:
            return True
        self.rate = self.get_rate()
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return SimpleRateThrottle.allow_request(self, request, view)
