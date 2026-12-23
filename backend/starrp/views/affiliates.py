"""Afiliados: o cadastro e o pagamento (equipe, área `affiliates`) e o painel do próprio afiliado (`affiliate_portal`).

Os orçamentos e clientes do afiliado usam as rotas de sempre (`/proposals/`, `/customers/`), limitadas a ele
(core/affiliate_portal.py). Aqui ficam o resumo, o extrato das comissões e os pedidos dele: o afiliado monta o pedido
de um cliente dele e a loja recebe no PDV (`/affiliate-portal/orders/`, sem acesso às rotas de venda).
"""
import uuid

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from starrp.core.documents import clean as clean_document, is_valid_cnpj, is_valid_cpf
from starrp.core.errors import BusinessError
from starrp.core.serializers import TenantSerializer
from starrp.core.text import decimals_as_text
from starrp.core.viewsets import ReadOnlyTenantViewSet, TenantViewSet
from starrp.models import Affiliate, AffiliateCommission, Customer, FinancialAccount, Sale, SaleItem
from starrp.models.partners import PersonType
from starrp.models.platform import Module
from starrp.services import affiliates
from starrp.views.finance import check_network_account


class AffiliateSerializer(TenantSerializer):
    # Login do afiliado: informe o usuário (e a senha inicial) para criar; senha nova troca. Nunca volta na resposta.
    username = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=150)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=128)
    login = serializers.SerializerMethodField()
    store_name = serializers.CharField(source="store.name", read_only=True)

    class Meta:
        model = Affiliate
        fields = "__all__"
        read_only_fields = ["user"]

    def get_login(self, obj) -> str:
        return obj.user.username if obj.user_id else ""

    def validate_code(self, value):
        code = affiliates.normalize_code(value)
        if len(code) < 3:
            raise serializers.ValidationError("Use de 3 a 20 letras ou números (ex.: JOAO10).")
        taken = Affiliate.objects.filter(code=code)
        if self.instance is not None:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError("Este código já é de outro afiliado.")
        return code

    def validate(self, attrs):
        attrs = super().validate(attrs)
        kind = attrs.get("person_type", getattr(self.instance, "person_type", PersonType.INDIVIDUAL))
        raw = attrs.get("document", getattr(self.instance, "document", ""))
        digits = clean_document(raw)  # CNPJ pode ter letras (o alfanumérico)
        if digits:
            if kind == PersonType.INDIVIDUAL and not is_valid_cpf(digits):
                raise serializers.ValidationError({"document": "CPF inválido."})
            if kind == PersonType.COMPANY and not is_valid_cnpj(digits):
                raise serializers.ValidationError({"document": "CNPJ inválido."})
        if "document" in attrs or "person_type" in attrs:
            attrs["document"] = digits
        if kind == PersonType.COMPANY and not attrs.get("legal_name", getattr(self.instance, "legal_name", "")):
            raise serializers.ValidationError({"legal_name": "Informe a razão social da empresa."})
        return attrs

    def create(self, validated_data):
        login = validated_data.pop("username", ""), validated_data.pop("password", "")
        affiliate = super().create(validated_data)
        self._login(affiliate, *login)
        return affiliate

    def update(self, instance, validated_data):
        login = validated_data.pop("username", ""), validated_data.pop("password", "")
        affiliate = super().update(instance, validated_data)
        self._login(affiliate, *login)
        return affiliate

    def _login(self, affiliate, username, password):
        if username or password:
            affiliates.set_login(affiliate, username=username, password=password, by=self.context["request"].user)
        affiliates.sync_login(affiliate)


class CommissionRowSerializer(TenantSerializer):
    affiliate_name = serializers.CharField(source="affiliate.name", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True, default="")
    sale_number = serializers.IntegerField(source="sale.number", read_only=True, default=None)
    situation = serializers.SerializerMethodField(help_text="holding (a liberar), available, paid ou cancelled.")

    class Meta:
        model = AffiliateCommission
        fields = ["id", "affiliate", "affiliate_name", "kind", "description", "customer", "customer_name", "sale",
                  "sale_number", "base_amount", "rate", "amount", "available_on", "status", "situation", "paid_at",
                  "store", "created_at"]
        read_only_fields = fields

    def get_situation(self, obj) -> str:
        return affiliates.status_of(obj)


class AffiliateViewSet(TenantViewSet):
    model = Affiliate
    serializer_class = AffiliateSerializer
    permission_code = "affiliates"
    required_module = Module.AFFILIATES
    select_related = ("store", "user")
    filterset_fields = ["is_active", "store", "person_type"]
    search_fields = ["name", "legal_name", "code", "document", "email"]
    action_permissions = {"payout": "affiliates.manage", "summary": "affiliates.view"}

    @transaction.atomic
    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        affiliates.sync_login(instance)  # o login para de entrar
        instance.delete()

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        return Response(decimals_as_text(affiliates.summary(self.get_object())))

    @action(detail=True, methods=["post"])
    def payout(self, request, pk=None):
        """Paga as comissões liberadas até `until` (padrão: hoje): uma saída na conta, categoria Comissões."""
        affiliate = self.get_object()
        account = get_object_or_404(FinancialAccount.objects, pk=request.data.get("financial_account"))
        check_network_account(request, account)
        until = parse_date(str(request.data.get("until") or "")) or None
        result = affiliates.pay(request.account, affiliate, account, request.user, until=until, store=request.store)
        return Response(decimals_as_text(result), status=201)


class AffiliateCommissionViewSet(ReadOnlyTenantViewSet):
    """Extrato das comissões de afiliados (nascem da venda e da baixa; nunca à mão)."""
    model = AffiliateCommission
    serializer_class = CommissionRowSerializer
    permission_code = "affiliates"
    required_module = Module.AFFILIATES
    select_related = ("affiliate", "customer", "sale")
    filterset_fields = {"affiliate": ["exact"], "status": ["exact"], "kind": ["exact"], "created_at": ["gte", "lte"],
                        "available_on": ["lte", "gt"]}
    search_fields = ["description", "affiliate__name", "customer__name"]


# ── Painel do afiliado ─────────────────────────────────────────────────────────────────────────────────────────

def _me(request):
    found = affiliates.portal_affiliate(request.user)
    if found is None:
        raise PermissionDenied("Este login não é de um afiliado ativo.")
    return found


class AffiliatePortalSummaryView(APIView):
    permission_code = "affiliate_portal"
    required_module = Module.AFFILIATES

    def get(self, request):
        data = affiliates.summary(_me(request))
        data["proposals"] = request.account.has_module(Module.PROPOSALS)
        return Response(decimals_as_text(data))


class AffiliatePortalCommissionViewSet(ReadOnlyTenantViewSet):
    """O extrato do próprio afiliado: só as linhas dele, de todas as filiais (a comissão é dele, não da loja)."""
    model = AffiliateCommission
    serializer_class = CommissionRowSerializer
    permission_code = "affiliate_portal"
    required_module = Module.AFFILIATES
    select_related = ("affiliate", "customer", "sale")
    filterset_fields = {"status": ["exact"], "kind": ["exact"], "created_at": ["gte", "lte"]}
    search_fields = ["description", "customer__name"]

    def get_queryset(self):
        me = _me(self.request)
        return (AffiliateCommission.all_objects.filter(account=self.request.account, affiliate=me, deleted_at__isnull=True)
                .select_related(*self.select_related).order_by("-created_at"))


# ── Pedidos do afiliado: ele monta, a loja recebe ─────────────────────────────────────────────────────────────────

class OrderItemInput(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3)


class OrderDeliveryInput(serializers.Serializer):
    address = serializers.UUIDField()
    table = serializers.UUIDField()


class OrderInput(serializers.Serializer):
    customer = serializers.UUIDField()
    items = OrderItemInput(many=True, allow_empty=False, max_length=affiliates.ORDER_MAX_ITEMS)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=500)
    # Vazio = retirada na loja (o padrão).
    delivery = OrderDeliveryInput(required=False, allow_null=True)


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleItem
        fields = ["id", "description", "sku", "quantity", "unit_price", "total"]


ORDER_SITUATION = {Sale.Status.DRAFT: "Aguardando a loja", Sale.Status.OPEN: "Em atendimento na loja",
                   Sale.Status.COMPLETED: "Concluído", Sale.Status.CANCELLED: "Cancelado"}


class OrderSerializer(serializers.ModelSerializer):
    """O que o afiliado vê do pedido: sem custo, pagamento, operador ou dados da loja."""
    items = serializers.SerializerMethodField()
    situation = serializers.SerializerMethodField()
    mine = serializers.SerializerMethodField()
    store_name = serializers.CharField(source="store.name", read_only=True)
    delivery = serializers.SerializerMethodField()

    class Meta:
        model = Sale
        fields = ["id", "number", "status", "situation", "mine", "created_at", "completed_at", "customer", "customer_name",
                  "customer_document", "subtotal", "discount", "freight", "total", "notes", "cancel_reason", "store_name",
                  "delivery", "items"]

    def get_delivery(self, obj) -> dict:
        """Retirada na loja ou a entrega: o endereço do pedido, a tabela e o prazo."""
        from starrp.services import sale_addresses

        info = (obj.metafields or {}).get("_entrega")
        if not obj.shipping_address_id or not isinstance(info, dict):
            return {"kind": "pickup", "label": "Retirada na loja"}
        address = (sale_addresses.as_dict(obj).get("delivery") or {})
        return {"kind": "delivery", "label": f"Entrega · {info.get('table_name', '')}", "address": address.get("text", ""),
                "lead_days": info.get("lead_days"), "table_name": info.get("table_name", "")}

    def get_items(self, obj) -> list:
        rows = [i for i in obj.items.all() if i.status == SaleItem.Status.ACTIVE]
        return OrderItemSerializer(rows, many=True).data

    def get_situation(self, obj) -> str:
        return ORDER_SITUATION.get(obj.status, obj.status)

    def get_mine(self, obj) -> bool:
        """Montado por ele (o que ele pode cancelar enquanto a loja não retomou)."""
        return obj.created_by_id == self.context["request"].user.pk


class AffiliatePortalOrderViewSet(TenantViewSet):
    """As vendas e pedidos do afiliado (todas as com o afiliado dele, inclusive as do código no caixa); `POST` monta
    um pedido novo para a loja receber; `cancel` desiste do pedido que ele montou e a loja ainda não retomou."""
    model = Sale
    serializer_class = OrderSerializer
    permission_code = "affiliate_portal"
    required_module = Module.AFFILIATES
    http_method_names = ["get", "post", "head", "options"]
    action_permissions = {"cancel": "affiliate_portal.update", "quote": "affiliate_portal.create"}
    filterset_fields = {"status": ["exact", "in"], "created_at": ["gte", "lte"]}
    search_fields = ["customer_name"]
    ordering_fields = ["created_at", "number", "total"]
    # Só isto: o histórico, os anexos e o compartilhamento da base (TenantViewSet) mostrariam/mexeriam na venda da loja.
    ACTIONS = {"list", "retrieve", "create", "cancel", "quote"}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.action not in self.ACTIONS:
            raise PermissionDenied("Ação não disponível para o afiliado.")

    def get_queryset(self):
        me = _me(self.request)
        # Aberta e sem itens (pedido que não chegou a ser guardado) não aparece.
        return (Sale.all_objects.filter(account=self.request.account, affiliate=me)
                .exclude(status=Sale.Status.OPEN, parked_at__isnull=True)
                .select_related("store").prefetch_related("items").order_by("-created_at"))

    def create(self, request, *args, **kwargs):
        me = _me(request)
        body = OrderInput(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        customer = Customer.all_objects.filter(account=request.account, pk=data["customer"]).first()
        sale = affiliates.place_order(me, request.user, customer=customer, items=data["items"], notes=data.get("notes", ""),
                                      delivery=data.get("delivery"))
        return Response(OrderSerializer(self.get_queryset().get(pk=sale.pk), context=self.get_serializer_context()).data,
                        status=201)

    @action(detail=False, methods=["get"])
    def quote(self, request):
        """GET ?customer=&address= → o frete de cada tabela da filial do afiliado para o endereço do cliente."""
        me = _me(request)
        ids = {}
        for key in ("customer", "address"):
            try:
                ids[key] = uuid.UUID(str(request.query_params.get(key, "")))
            except ValueError:
                raise BusinessError("Informe o cliente e o endereço.", code="address_required") from None
        customer = Customer.all_objects.filter(account=request.account, pk=ids["customer"], deleted_at__isnull=True).first()
        if customer is None:
            raise BusinessError("Cliente não encontrado.", code="customer_required")
        return Response(affiliates.order_quotes(me, customer, ids["address"]))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        sale = affiliates.cancel_order(_me(request), self.get_object(), request.user, request.data.get("reason", ""))
        return Response(OrderSerializer(self.get_queryset().get(pk=sale.pk), context=self.get_serializer_context()).data)
