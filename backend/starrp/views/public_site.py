"""API do site (landing page), sem login, com a chave PÚBLICA cadastrada no admin ("Chaves públicas"):

    GET  /api/v1/public/plans/    os planos ativos marcados "Na landing page"
    POST /api/v1/public/leads/    formulário do site: lead (contato/interesse) ou inscrição

A chave vai no header `X-Public-Key` (no GET também `?key=pk_...`). Ela não é segredo (fica no código do site):
o que protege é a lista de domínios da chave, e as duas rotas a exigem do mesmo jeito. O pedido precisa dizer de
onde vem (`Origin`, ou o `Referer` quando o navegador não manda Origin) e o domínio tem de estar na lista; sem
isso, 403. O servidor do site (renderização no servidor) manda o header `Origin` com o domínio dele.
Domínio conferido não impede quem forja headers fora do navegador: o formulário ainda tem limite por IP
(`public_forms`), campo-armadilha para robô (`website`), tamanho máximo por campo e descarte de envio repetido.

As duas rotas ficam fora do CORS geral da API (`CORS_URLS_REGEX`): aqui o CORS libera só os domínios da chave.
"""
from datetime import timedelta
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from starrp.core.audit import client_ip
from starrp.core.throttling import AnonScopedRateThrottle
from starrp.models import Account, Module, Notification, Plan, PublicApiKey, PublicLead
from starrp.services import master as master_service
from starrp.services import notifications

LABELS = dict(Module.choices)
CACHE_SECONDS = 300
REPEAT_WINDOW = timedelta(minutes=10)  # mesmo envio de novo neste prazo (duplo clique, recarregar): não duplica


def _origin(request):
    """De onde vem o pedido: o `Origin`; sem ele, o esquema+domínio do `Referer`. Vazio = não disse."""
    origin = (request.headers.get("Origin") or "").strip().rstrip("/").lower()
    if origin and origin != "null":
        return origin
    referer = urlsplit((request.headers.get("Referer") or "").strip())
    return f"{referer.scheme}://{referer.netloc}".lower() if referer.scheme and referer.netloc else ""


def _allowed_anywhere(origin):
    return any(origin in key.origins() for key in PublicApiKey.objects.filter(is_active=True))


class PublicSiteView(APIView):
    """Base das rotas do site: chave ativa e domínio da lista da chave, com o CORS só desse domínio."""

    permission_classes = [AllowAny]
    authentication_classes = []
    methods = "GET, OPTIONS"

    def _cors(self, response, origin):
        if origin:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = self.methods
            response["Access-Control-Allow-Headers"] = "X-Public-Key, Content-Type"
            response["Access-Control-Max-Age"] = "600"
        response["Vary"] = "Origin"
        return response

    def site(self, request):
        """A chave do pedido, conferida: ativa e chamada de um domínio dela."""
        token = (request.headers.get("X-Public-Key") or request.query_params.get("key") or "").strip()[:64]
        key = PublicApiKey.objects.filter(token=token, is_active=True).first() if token else None
        if key is None:
            raise PermissionDenied("Chave pública inválida.")
        origin = _origin(request)
        if not origin:
            raise PermissionDenied("Pedido sem domínio de origem (header Origin).")
        if origin not in key.origins():
            raise PermissionDenied("Domínio não permitido para esta chave.")
        return key, origin

    def options(self, request, *args, **kwargs):
        # Pré-voo do navegador (não leva a chave): só responde ao domínio que alguma chave ativa libera.
        origin = (request.headers.get("Origin") or "").strip().rstrip("/").lower()
        return self._cors(Response(status=204), origin if origin and _allowed_anywhere(origin) else "")

    def finalize_response(self, request, response, *args, **kwargs):
        # Erro (chave, domínio, dado ruim) também leva o CORS do domínio liberado, para o site ler a mensagem.
        response = super().finalize_response(request, response, *args, **kwargs)
        origin = (request.headers.get("Origin") or "").strip().rstrip("/").lower()
        if origin and "Access-Control-Allow-Origin" not in response and _allowed_anywhere(origin):
            self._cors(response, origin)
        return response


# ── Planos ────────────────────────────────────────────────────────────────────────────────────────────────────


def plan_payload(plan):
    return {
        "code": plan.code, "name": plan.name, "description": plan.description,
        "features": [line.strip() for line in plan.features.splitlines() if line.strip()],
        "monthly_price": str(plan.monthly_price),
        "yearly_price": None if plan.yearly_price is None else str(plan.yearly_price),
        "setup_price": None if plan.setup_price is None else str(plan.setup_price),
        "trial_days": plan.trial_days, "featured": plan.is_featured,
        "limits": {"stores": plan.max_stores, "users": plan.max_users, "terminals": plan.max_users,  # um PDV por usuário
                   "products": plan.max_products, "customers": plan.max_customers},  # 0 = sem limite
        "modules": [{"code": code, "name": LABELS.get(code, code)} for code in plan.modules or [] if code in LABELS],
    }


class PublicPlansView(PublicSiteView):
    throttle_classes = [AnonRateThrottle]

    def get(self, request):
        _key, origin = self.site(request)
        plans = Plan.objects.filter(is_active=True, is_public=True)
        response = Response({"plans": [plan_payload(p) for p in plans]})
        response["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"  # com Vary: Origin (CORS por domínio)
        return self._cors(response, origin)


# ── Formulários (leads e inscrições) ──────────────────────────────────────────────────────────────────────────


class PublicFormsThrottle(AnonScopedRateThrottle):
    scope = "public_forms"


class LeadInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=PublicLead.Kind.choices, default=PublicLead.Kind.LEAD)
    form = serializers.SlugField(max_length=60, required=False, allow_blank=True, default="")
    name = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True, default="")
    phone = serializers.RegexField(r"^[0-9+()\-\s.]{8,20}$", required=False, allow_blank=True, default="",
                                   error_messages={"invalid": "Telefone inválido."})
    company = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    document = serializers.RegexField(r"^[0-9./\-\s]{11,18}$", required=False, allow_blank=True, default="",
                                      error_messages={"invalid": "CPF/CNPJ inválido."})
    plan = serializers.SlugField(max_length=60, required=False, allow_blank=True, default="")
    message = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    consent = serializers.BooleanField(required=False, default=False)
    page_url = serializers.URLField(max_length=500, required=False, allow_blank=True, default="")
    utm_source = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    utm_medium = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    utm_campaign = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    extra = serializers.DictField(required=False, default=dict)
    website = serializers.CharField(required=False, allow_blank=True, default="")  # armadilha: gente não vê

    def validate_plan(self, value):
        if not value:
            return None
        plan = Plan.objects.filter(code=value, is_active=True, is_public=True).first()
        if plan is None:
            raise serializers.ValidationError("Plano desconhecido.")
        return plan

    def validate_extra(self, value):
        """Campos a mais do formulário do site: até 20, nome curto e valor simples (texto até 500)."""
        if len(value) > 20:
            raise serializers.ValidationError("No máximo 20 campos a mais.")
        clean = {}
        for name, item in value.items():
            if not isinstance(name, str) or not 0 < len(name) <= 50:
                raise serializers.ValidationError("Nome de campo inválido (até 50 caracteres).")
            if item is not None and not isinstance(item, (str, int, float, bool)):
                raise serializers.ValidationError(f"\"{name}\": só texto, número ou sim/não.")
            if isinstance(item, str) and len(item) > 500:
                raise serializers.ValidationError(f"\"{name}\": até 500 caracteres.")
            clean[name] = item
        return clean

    def validate(self, attrs):
        if not attrs["email"] and not attrs["phone"]:
            raise serializers.ValidationError({"email": "Informe o e-mail ou o telefone."})
        return attrs


def _notify_master(lead):
    master = Account.objects.filter(is_master=True).first()
    if master is None:
        return
    title = f"{'Nova inscrição' if lead.kind == PublicLead.Kind.SIGNUP else 'Novo lead'} pelo site: {lead.name}"
    body = " — ".join(part for part in (lead.form, lead.email or lead.phone, lead.plan.name if lead.plan else "")
                      if part)
    notifications.send(account=master, title=title[:200], body=body, category=Notification.Category.SYSTEM,
                       permission="account.admin", entity="public_lead", object_id=lead.pk)
    if master_service.lead_email_on(master):
        transaction.on_commit(lambda: _queue_lead_email(lead.pk))


def _queue_lead_email(lead_id):
    from starrp.tasks.messaging import master_lead_email

    try:
        master_lead_email.delay(str(lead_id))
    except Exception:  # noqa: BLE001 — fila fora do ar: manda daqui mesmo (o lead não pode passar sem aviso)
        master_service.lead_received(lead_id)


class PublicLeadView(PublicSiteView):
    throttle_classes = [PublicFormsThrottle]
    methods = "POST, OPTIONS"

    def post(self, request):
        key, origin = self.site(request)
        data = LeadInput(data=request.data)
        data.is_valid(raise_exception=True)
        fields = data.validated_data
        if fields.pop("website"):
            return self._cors(Response({"ok": True}, status=201), origin)  # robô: finge que deu certo
        contact = Q(email__iexact=fields["email"]) if fields["email"] else Q(phone=fields["phone"])
        repeated = PublicLead.objects.filter(contact, site=key, kind=fields["kind"], form=fields["form"],
                                             created_at__gte=timezone.now() - REPEAT_WINDOW).exists()
        if not repeated:
            lead = PublicLead.objects.create(site=key, origin=origin, ip=client_ip(request), **fields)
            _notify_master(lead)
        return self._cors(Response({"ok": True}, status=201), origin)
