"""Planos para a landing page (sem login).

    GET /api/v1/public/plans/          header `X-Public-Key: pk_...` (ou `?key=pk_...`)

A chave é PÚBLICA (fica no código do site) e é cadastrada no admin ("Chaves públicas") com os domínios do site.
O que protege é o domínio: pedido de navegador vindo de outro domínio é recusado, e o CORS só libera os domínios
da chave (esta rota fica fora do CORS geral da API: `CORS_URLS_REGEX`). Sem `Origin` (o servidor do site busca
os planos) vale só a chave. Só saem planos ativos e marcados "Na landing page", sem nada de conta.
"""
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from starrp.models import Module, Plan, PublicApiKey

LABELS = dict(Module.choices)
CACHE_SECONDS = 300


def _origin(request):
    return (request.headers.get("Origin") or "").strip().rstrip("/").lower()


def _allowed_anywhere(origin):
    return any(origin in key.origins() for key in PublicApiKey.objects.filter(is_active=True))


def _cors(response, origin):
    if origin:
        response["Access-Control-Allow-Origin"] = origin
        response["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        response["Access-Control-Allow-Headers"] = "X-Public-Key, Content-Type"
        response["Access-Control-Max-Age"] = "600"
    response["Vary"] = "Origin"
    return response


def plan_payload(plan):
    return {
        "code": plan.code, "name": plan.name, "description": plan.description,
        "features": [line.strip() for line in plan.features.splitlines() if line.strip()],
        "monthly_price": str(plan.monthly_price),
        "yearly_price": None if plan.yearly_price is None else str(plan.yearly_price),
        "setup_price": None if plan.setup_price is None else str(plan.setup_price),
        "trial_days": plan.trial_days, "featured": plan.is_featured,
        "limits": {"stores": plan.max_stores, "users": plan.max_users, "terminals": plan.max_terminals,
                   "products": plan.max_products, "customers": plan.max_customers},  # 0 = sem limite
        "modules": [{"code": code, "name": LABELS.get(code, code)} for code in plan.modules or [] if code in LABELS],
    }


class PublicPlansView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AnonRateThrottle]

    def options(self, request, *args, **kwargs):
        # Pré-voo do navegador (não leva a chave): só responde ao domínio que alguma chave ativa libera.
        origin = _origin(request)
        response = Response(status=204)
        return _cors(response, origin if origin and _allowed_anywhere(origin) else "")

    def get(self, request):
        token = (request.headers.get("X-Public-Key") or request.query_params.get("key") or "").strip()[:64]
        key = PublicApiKey.objects.filter(token=token, is_active=True).first() if token else None
        origin = _origin(request)
        if key is None:
            raise PermissionDenied("Chave pública inválida.")
        if origin and origin not in key.origins():
            raise PermissionDenied("Domínio não permitido para esta chave.")
        plans = Plan.objects.filter(is_active=True, is_public=True)
        response = Response({"plans": [plan_payload(p) for p in plans]})
        response["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"
        return _cors(response, origin)

    def finalize_response(self, request, response, *args, **kwargs):
        # Erro (chave ou domínio) também leva o CORS do domínio liberado, para o site ler a mensagem.
        response = super().finalize_response(request, response, *args, **kwargs)
        origin = _origin(request)
        if origin and "Access-Control-Allow-Origin" not in response and _allowed_anywhere(origin):
            _cors(response, origin)
        return response
