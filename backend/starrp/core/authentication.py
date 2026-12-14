from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from rest_framework_simplejwt.authentication import JWTAuthentication

_CACHE_ATTR = "_starrp_jwt_auth"


class CookieJWTAuthentication(JWTAuthentication):
    """JWT pelo header `Authorization: Bearer` (PDVs) ou pelo cookie httpOnly
    (retaguarda web). Cookies `SameSite=Lax` fecham o vetor de CSRF.

    O resultado fica guardado na requisição: o TenantMiddleware autentica primeiro e o DRF
    reaproveita o MESMO usuário (sem decodificar o token e buscar o usuário de novo, e sem perder
    o perfil/permissões já carregados nele)."""

    def authenticate(self, request):
        django_request = getattr(request, "_request", request)
        cached = getattr(django_request, _CACHE_ATTR, None)
        if cached is not None:
            return cached
        header = self.get_header(request)
        raw_token = self.get_raw_token(header) if header is not None else None
        if raw_token is None:
            raw_token = request.COOKIES.get(settings.JWT_AUTH_COOKIE)
        if not raw_token:
            return None
        validated = self.get_validated_token(raw_token)
        result = (self.get_user(validated), validated)
        setattr(django_request, _CACHE_ATTR, result)
        return result


class UsernameOrEmailBackend(ModelBackend):
    """Login pelo usuário OU pelo e-mail (web, PDV, app e admin usam o mesmo `authenticate`).

    Primeiro o usuário (como sempre). Não achou e o texto tem "@": o e-mail, sem diferenciar maiúsculas — só quando
    UM usuário tem aquele e-mail. Usuários antigos podem dividir o mesmo e-mail (a redefinição de senha manda um link
    por login): e-mail ambíguo não entra, a pessoa usa o usuário. O caminho sem usuário roda o hasher do mesmo jeito,
    para o tempo de resposta não revelar se o e-mail existe."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        user_model = get_user_model()
        if username is None:
            username = kwargs.get(user_model.USERNAME_FIELD)
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is not None or not username or password is None or "@" not in username:
            return user
        found = list(user_model._default_manager.filter(email__iexact=username.strip())[:2])
        if len(found) != 1:
            user_model().set_password(password)  # mesmo custo do caminho com usuário
            return None
        candidate = found[0]
        if candidate.check_password(password) and self.user_can_authenticate(candidate):
            return candidate
        return None
