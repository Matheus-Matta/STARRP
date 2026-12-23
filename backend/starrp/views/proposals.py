"""Orçamentos com planos (services/proposals.py).

    GET/POST /proposals/                     lista e cria (com as opções e os itens dentro: `options`)
    GET      /proposals/{id}/link/           o link valendo e a senha (para mandar de novo)
    POST     /proposals/{id}/send/           gera (ou troca) o link e a senha {days, password?}: o link antigo morre
    POST     /proposals/{id}/cancel/         cancela
    POST     /proposals/{id}/reopen/         volta a rascunho (recusado, cancelado ou vencido)
    POST     /proposals/{id}/bill/           gera as cobranças do aceite {first_due, installments, due_day, monthly_start}
    GET      /public/proposals/<token>/      antes da senha: só a loja e o número
    POST     /public/proposals/<token>/      {action: open|view|accept|decline, password|access, ...}
"""
from decimal import Decimal

from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from starrp.core.affiliate_portal import AffiliatePortalMixin
from starrp.core.audit import client_ip
from starrp.core.errors import BusinessError, StateConflict
from starrp.core.permissions import has_permission_code
from starrp.core.serializers import TenantPrimaryKeyField, TenantSerializer, WholeRow
from starrp.core.text import decimals_as_text
from starrp.core.viewsets import TenantViewSet
from starrp.models import ProductVariant, Proposal, ProposalItem, ProposalOption
from starrp.models.platform import Module
from starrp.services import proposals

MAX_OPTIONS = 6
MAX_ITEMS = 60


class ProposalItemInput(WholeRow, serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    variant = TenantPrimaryKeyField(ProductVariant, required=False, allow_null=True, default=None)
    section = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    description = serializers.CharField(max_length=180, required=False, allow_blank=True, default="")
    details = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    unit_price = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, allow_null=True,
                                          default=None)
    billing = serializers.ChoiceField(choices=ProposalItem.Billing.choices, default=ProposalItem.Billing.ONCE)
    optional = serializers.BooleanField(default=False)
    selected = serializers.BooleanField(default=True)
    quantity_editable = serializers.BooleanField(default=False)
    max_quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"), required=False,
                                            allow_null=True, default=None)

    def validate(self, attrs):
        attrs["section"] = " ".join(attrs.get("section", "").split())
        if attrs.get("variant") is None:  # item livre: o nome e o valor vêm daqui
            if not attrs.get("description", "").strip():
                raise serializers.ValidationError({"description": "Item livre precisa de um nome."})
            if attrs.get("unit_price") is None:
                raise serializers.ValidationError({"unit_price": "Item livre precisa de um valor."})
        if attrs.get("max_quantity") is not None and attrs["max_quantity"] < attrs["quantity"]:
            raise serializers.ValidationError({"max_quantity": "O máximo é menor que a quantidade."})
        return attrs


class ProposalOptionInput(WholeRow, serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)
    is_recommended = serializers.BooleanField(default=False)
    items = ProposalItemInput(many=True)

    def validate_items(self, value):
        if not value:
            raise serializers.ValidationError("Adicione ao menos um item.")
        if len(value) > MAX_ITEMS:
            raise serializers.ValidationError(f"Até {MAX_ITEMS} itens por opção.")
        return value


class ProposalSerializer(TenantSerializer):
    """Orçamento COM as opções e os itens dentro (`options`, lista completa: o que sai da lista é excluído)."""

    options = ProposalOptionInput(many=True, required=False, write_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    seller_name = serializers.CharField(source="seller.get_full_name", read_only=True, default=None)
    affiliate_name = serializers.CharField(source="affiliate.name", read_only=True, default=None)
    once_total = serializers.SerializerMethodField()
    monthly_total = serializers.SerializerMethodField()
    expired = serializers.SerializerMethodField()

    class Meta:
        model = Proposal
        exclude = ["password_hash", "password_secret"]
        read_only_fields = ["number", "status", "seller", "token", "sent_at", "viewed_at", "accepted_option", "accepted_at",
                            "accepted_name", "accepted_document", "accepted_ip", "accepted_snapshot", "declined_at",
                            "decline_reason", "billed_at", "billed_by"]

    def _shown(self, obj):
        """Aceito: o que o cliente escolheu. Antes disso: a opção recomendada (ou a 1ª) com os opcionais de fábrica."""
        if obj.accepted_snapshot:
            return obj.accepted_snapshot
        options = proposals._options(obj)
        best = next((o for o in options if o.is_recommended), options[0] if options else None)
        return proposals.option_totals(best) if best else {"once_total": "0.00", "monthly_total": "0.00"}

    def get_once_total(self, obj):
        return self._shown(obj).get("once_total")

    def get_monthly_total(self, obj):
        return self._shown(obj).get("monthly_total")

    def get_expired(self, obj):
        return obj.status in proposals.OPEN and proposals.expired(obj)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if self.parent is not None:  # lista: sem as opções (só os totais)
            return data
        data["url"] = proposals.link_url(instance)
        data["options"] = [{
            "id": str(o.pk), "name": o.name, "description": o.description, "is_recommended": o.is_recommended,
            **proposals.option_totals(o),
            "items": [{"id": str(i.pk), "variant": str(i.variant_id) if i.variant_id else None,
                       "variant_name": i.variant.display_name if i.variant_id else None,
                       "product_type": i.variant.product.type if i.variant_id else None, "section": i.section,
                       "description": i.description, "details": i.details,
                       "quantity": str(i.quantity), "unit_price": str(i.unit_price), "billing": i.billing,
                       "optional": i.optional, "selected": i.selected, "quantity_editable": i.quantity_editable,
                       "max_quantity": None if i.max_quantity is None else str(i.max_quantity)}
                      for i in proposals._items(o)],
        } for o in proposals._options(instance)]
        data["billing"] = proposals.billing_rows(instance)
        return data

    def validate_installments(self, value):
        if not 1 <= value <= 60:
            raise serializers.ValidationError("De 1 a 60 parcelas.")
        return value

    def validate_first_due_days(self, value):
        if value > 365:
            raise serializers.ValidationError("No máximo 365 dias.")
        return value

    def validate_options(self, value):
        if len(value) > MAX_OPTIONS:
            raise serializers.ValidationError(f"Até {MAX_OPTIONS} opções por orçamento.")
        return value

    def check_locked(self, instance, validated_data):
        if instance.status not in proposals.EDITABLE:
            raise StateConflict(f"Orçamento {instance.get_status_display().lower()} não se edita. "
                                "Recusado ou cancelado: use \"Reabrir\".")

    def create(self, validated_data):
        rows = validated_data.pop("options", None)
        validated_data["seller"] = self.context["request"].user
        proposal = super().create(validated_data)
        proposals.assign_number(proposal)
        self._sync(proposal, rows or [])
        return proposal

    def update(self, instance, validated_data):
        rows = validated_data.pop("options", None)
        proposal = super().update(instance, validated_data)
        if rows is not None:
            self._sync(proposal, rows)
        return proposal

    def _sync(self, proposal, rows):
        user = self.context["request"].user
        current = {o.pk: o for o in proposal.options.filter(deleted_at__isnull=True)}
        keep = {row.get("id") for row in rows if row.get("id") in current}
        for option in [o for pk, o in current.items() if pk not in keep]:
            option.delete()
        for position, row in enumerate(rows, start=1):
            row = dict(row)
            items = row.pop("items")
            option = current.get(row.pop("id", None)) or ProposalOption(account_id=proposal.account_id, proposal=proposal,
                                                                        created_by=user)
            for field, value in row.items():
                setattr(option, field, value)
            option.position, option.updated_by = position, user
            option.save()
            self._sync_items(option, items, user)

    def _sync_items(self, option, rows, user):
        current = {i.pk: i for i in option.items.filter(deleted_at__isnull=True)}
        keep = {row.get("id") for row in rows if row.get("id") in current}
        for item in [i for pk, i in current.items() if pk not in keep]:
            item.delete()
        for position, row in enumerate(rows, start=1):
            row = dict(row)
            item = current.get(row.pop("id", None)) or ProposalItem(account_id=option.account_id, option=option,
                                                                    created_by=user)
            if row.get("unit_price") is None:  # sem preço = o do catálogo
                row["unit_price"] = row["variant"].price
            for field, value in row.items():
                setattr(item, field, value)
            item.position, item.updated_by = position, user
            item.save()


class ProposalViewSet(AffiliatePortalMixin, TenantViewSet):
    """O login do afiliado usa esta mesma rota: só os orçamentos dele, para qualquer cliente da base (a mesma que ele vê
    em clientes; o serializer já confere que é da conta) — core/affiliate_portal."""
    model = Proposal
    portal_actions = ("link", "send", "cancel", "reopen")
    serializer_class = ProposalSerializer
    permission_code = "sales"
    required_module = Module.PROPOSALS
    select_related = ("customer", "seller", "store")
    prefetch_related = ("options__items__variant__product",)
    filterset_fields = ["status", "customer", "seller", "affiliate"]
    search_fields = ["title", "customer__name", "customer__document"]
    action_permissions = {"link": "sales.update", "send": "sales.update", "cancel": "sales.update", "reopen": "sales.update",
                          "bill": "sales.update"}

    @action(detail=True, methods=["get"])
    def link(self, request, pk=None):
        return Response(decimals_as_text(proposals.link_info(self.get_object()) or {}))  # {} = ainda não enviado

    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        proposal = self.get_object()
        self.check_writable(proposal)
        password = request.data.get("password")
        return Response(decimals_as_text(proposals.send(proposal, request.user, request.data.get("days"),
                                                        password=str(password) if password else None)))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        proposal = self.get_object()
        self.check_writable(proposal)
        return Response(self.get_serializer(proposals.cancel(proposal, request.user)).data)

    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        proposal = self.get_object()
        self.check_writable(proposal)
        return Response(self.get_serializer(proposals.reopen(proposal, request.user)).data)

    @action(detail=True, methods=["post"])
    def bill(self, request, pk=None):
        if not request.account.has_module("finance"):
            raise PermissionDenied("Ligue o módulo Financeiro para gerar as cobranças.")
        if not has_permission_code(request.user, "finance.create"):
            raise PermissionDenied("Gerar cobranças exige permissão de criar no financeiro.")
        proposal = self.get_object()
        self.check_writable(proposal)
        body = BillInput(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(proposals.bill(proposal, request.user, **body.validated_data), status=201)


class BillInput(serializers.Serializer):
    first_due = serializers.DateField()
    installments = serializers.IntegerField(min_value=1, max_value=60, default=1)
    due_day = serializers.IntegerField(min_value=1, max_value=31, required=False, allow_null=True, default=None)
    monthly_start = serializers.DateField(required=False, allow_null=True, default=None)


class PublicProposalThrottle(AnonRateThrottle):
    scope = "anon"


class PublicProposalView(APIView):
    """O cliente abre pelo link (sem login). Tudo depois da senha vai por POST (a senha e o acesso não ficam na URL)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicProposalThrottle]

    def get(self, request, token):
        return Response(proposals.public_head(token))

    def post(self, request, token):
        data = request.data if isinstance(request.data, dict) else {}
        what = str(data.get("action") or "")
        if what == "open":
            body = proposals.open_with_password(token, data.get("password"), client_ip(request))
        elif what == "view":
            body = proposals.view_with_access(token, data.get("access"))
        elif what == "accept":
            body = proposals.accept(token, data.get("access"), option_id=data.get("option"),
                                    choices=data.get("choices") or {}, name=data.get("name"),
                                    document=data.get("document") or "", ip=client_ip(request))
        elif what == "decline":
            body = proposals.decline(token, data.get("access"), data.get("reason") or "")
        else:
            raise BusinessError("Ação inválida.", code="invalid_action")
        return Response(decimals_as_text(body))
