"""Fidelidade e mensagens ao cliente.

    GET|PATCH /loyalty/program/                  o programa da conta (cashback, pontos, validades) — administrador
    GET       /loyalty/points/?customer=         extrato de pontos
    GET       /outbound-messages/?customer=      o que foi mandado ao cliente, por onde e se deu certo
    GET       /message-templates/                os textos (o da conta ou o padrão) — administrador
    PUT|DELETE /message-templates/{mensagem}/    grava o texto da conta | volta ao padrão
    POST      /message-templates/{mensagem}/preview/  {subject, body, button, footer, html, css} → como fica, com dados de exemplo
    POST      /message-templates/{mensagem}/test/     manda o exemplo por e-mail: {"to"}
"""
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.http import Http404
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from starrp.core.errors import BusinessError
from starrp.core.permissions import IsAccountAdmin, has_permission_code
from starrp.core.viewsets import TenantViewSet
from starrp.models import CustomerPoints, LoyaltyProgram, MessageTemplate, OutboundMessage
from starrp.serializers import loyalty as s
from starrp.services import customer_messages, loyalty, message_templates


class LoyaltyProgramView(APIView):
    permission_classes = [IsAccountAdmin]

    def get(self, request):
        return Response(s.LoyaltyProgramSerializer(loyalty.program(request.account.pk), context={"request": request}).data)

    @transaction.atomic
    def patch(self, request):
        current = LoyaltyProgram.all_objects.select_for_update().get(pk=loyalty.program(request.account.pk).pk)
        body = s.LoyaltyProgramSerializer(current, data=request.data, partial=True, context={"request": request})
        body.is_valid(raise_exception=True)
        body.save(updated_by=request.user)
        return Response(body.data)


class CustomerPointsViewSet(TenantViewSet):
    """Extrato imutável: os pontos nascem da compra e saem pela troca, pelo estorno ou pela validade."""

    model = CustomerPoints
    serializer_class = s.CustomerPointsSerializer
    permission_code = "partners"
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["customer", "kind"]


class OutboundMessageViewSet(TenantViewSet):
    model = OutboundMessage
    serializer_class = s.OutboundMessageSerializer
    permission_code = "partners"
    http_method_names = ["get", "head", "options"]
    select_related = ("customer",)
    filterset_fields = ["customer", "sale", "channel", "status", "purpose"]
    search_fields = ["to", "subject", "customer__name"]

    def get_queryset(self):
        qs = super().get_queryset()
        # Cobrança e atraso contam a dívida do cliente: só para quem vê o financeiro.
        return qs if has_permission_code(self.request.user, "finance.view") else qs.filter(installment__isnull=True)


class _TemplateView(APIView):
    permission_classes = [IsAccountAdmin]

    def spec(self, purpose):
        if purpose not in message_templates.SPECS:
            raise Http404
        return message_templates.SPECS[purpose]


class MessageTemplateListView(_TemplateView):
    def get(self, request):
        return Response([message_templates.as_dict(request.account, key) for key in message_templates.SPECS])


class MessageTemplateView(_TemplateView):
    @transaction.atomic
    def put(self, request, purpose):
        self.spec(purpose)
        values = message_templates.check(purpose, request.data)
        row = message_templates.custom(request.account.pk, purpose) or MessageTemplate(
            account=request.account, purpose=purpose, created_by=request.user)
        for field, value in message_templates.stored(values).items():
            setattr(row, field, value)
        row.updated_by = request.user
        row.save()
        return Response(message_templates.as_dict(request.account, purpose))

    def delete(self, request, purpose):
        self.spec(purpose)
        row = message_templates.custom(request.account.pk, purpose)
        if row is not None:
            row.delete()
        return Response(message_templates.as_dict(request.account, purpose))


class MessageTemplatePreviewView(_TemplateView):
    def post(self, request, purpose):
        subject, text, html = _sample(request, self.spec(purpose))
        return Response({"subject": subject, "text": text, "html": html})


class MessageTemplateTestView(_TemplateView):
    # Manda para qualquer endereço (e, sem SMTP da conta, pelo e-mail do sistema): limite por usuário contra disparo.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "message_test"

    def post(self, request, purpose):
        spec, to = self.spec(purpose), str(request.data.get("to") or "").strip()
        try:
            validate_email(to)
        except DjangoValidationError:
            raise BusinessError("Informe um e-mail válido para o teste.", code="email_invalid") from None
        # O SMTP da conta; sem ele, o e-mail do sistema (o mesmo caminho do envio de verdade).
        rows = [r for r in customer_messages._messaging(request.account) if customer_messages._channel_of(r) == "email"]
        subject, text, html = _sample(request, spec)
        customer_messages._service(rows[0]).deliver(customer_messages.Message(
            purpose=purpose, to=to, subject=f"[Teste] {subject}"[:200], text=text, html=html, variables={}))
        return Response({"to": to})


def _sample(request, spec):
    """O texto que está na tela (ainda não salvo), com os dados de exemplo desta mensagem."""
    values = {name: message_templates.SAMPLE[name] for name in spec.variables if name != "loja"}
    values["loja"] = request.store.name if getattr(request, "store", None) else request.account.name
    return message_templates.render(request.account, spec.key, values, message_templates.check(spec.key, request.data))
