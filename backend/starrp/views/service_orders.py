"""Ordens de serviço (services/service_orders.py).

    GET/POST /service-orders/                    lista e cria (com os itens dentro: `items`); a busca acha também o
                                                 histórico de bancada, o defeito e o nº de série
    GET/POST /service-orders/{id}/entries/       histórico de bancada {kind, text}
    POST     /service-orders/{id}/start/         leva para a bancada
    POST     /service-orders/{id}/send-quote/    orçamento pelo link com senha {days?, password?, installments?}
    POST     /service-orders/{id}/approve/       aprovado fora do link {name, channel}
    POST     /service-orders/{id}/revise/        volta a mexer no orçamento (o link deixa de valer)
    POST     /service-orders/{id}/finish/        serviço feito: pronto para retirada {note?}
    POST     /service-orders/{id}/close/         sem conserto ou recusado no balcão {outcome, reason}
    POST     /service-orders/{id}/deliver/       retirada {to, document?, bill?}
    POST     /service-orders/{id}/discard/       descarte depois do prazo {reason, approval: {username, password}}
    POST     /service-orders/{id}/cancel/        cancela (antes da decisão) {reason?}
"""
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from starrp.core.errors import StateConflict
from starrp.core.serializers import TenantPrimaryKeyField, TenantSerializer, WholeRow
from starrp.core.text import decimals_as_text
from starrp.core.viewsets import TenantViewSet
from starrp.models import ProductVariant, ServiceOrder, ServiceOrderEntry, ServiceOrderItem
from starrp.models.platform import Module
from starrp.services import service_orders

MAX_ITEMS = 60
MAX_ACCESSORIES = 30


class ServiceOrderItemInput(WholeRow, serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    variant = TenantPrimaryKeyField(ProductVariant)
    description = serializers.CharField(max_length=180, required=False, allow_blank=True, default="")
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    unit_price = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, allow_null=True,
                                          default=None)


def _user_name(user):
    return (user.get_full_name() or user.username) if user else None


class ServiceOrderSerializer(TenantSerializer):
    """OS COM os itens dentro (`items`, lista completa: o que sai da lista é excluído)."""

    items = ServiceOrderItemInput(many=True, required=False, write_only=True)
    accessories = serializers.ListField(child=serializers.CharField(max_length=80), required=False)
    total = serializers.SerializerMethodField()
    overdue = serializers.SerializerMethodField()

    class Meta:
        model = ServiceOrder
        fields = "__all__"
        read_only_fields = ["number", "status", "outcome", "received_by", "proposal", "approved_at", "approved_name",
                            "approved_channel", "finished_at", "pickup_deadline", "delivered_at", "delivered_by",
                            "delivered_to", "delivered_document", "billed_at", "discarded_at", "discard_authorized_by",
                            "discard_reason", "sale", "sale_item"]

    def get_total(self, obj):
        return str(service_orders.total(obj))

    def get_overdue(self, obj):
        """Passou do prazo de retirada (pode ser descartado, com autorização)."""
        return bool(obj.status in (ServiceOrder.Status.READY, ServiceOrder.Status.PICKUP) and obj.pickup_deadline
                    and obj.pickup_deadline < timezone.localdate())

    def validate_accessories(self, value):
        clean = [" ".join(v.split()) for v in value if v and v.strip()]
        if len(clean) > MAX_ACCESSORIES:
            raise serializers.ValidationError(f"Até {MAX_ACCESSORIES} acessórios.")
        return clean

    def validate_items(self, value):
        if len(value) > MAX_ITEMS:
            raise serializers.ValidationError(f"Até {MAX_ITEMS} itens.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["customer_name"] = instance.customer.name if instance.customer_id else ""
        data["assignee_name"] = _user_name(instance.assignee)
        data["received_by_name"] = _user_name(instance.received_by)
        if self.parent is not None:  # lista: sem itens nem histórico
            return data
        data["customer_phone"] = instance.customer.phone if instance.customer_id else ""
        data["items"] = [{"id": str(i.pk), "variant": str(i.variant_id), "variant_name": i.variant.display_name,
                          "product_type": i.variant.product.type, "description": i.description,
                          "quantity": str(i.quantity), "unit_price": str(i.unit_price), "from_sale": bool(i.sale_item_id)}
                         for i in service_orders._items(instance)]
        data["entries"] = [{"id": str(e.pk), "kind": e.kind, "kind_label": e.get_kind_display(), "text": e.text,
                            "at": e.created_at, "author": _user_name(e.created_by)}
                           for e in instance.entries.filter(deleted_at__isnull=True).select_related("created_by")]
        proposal = instance.proposal
        data["proposal_info"] = ({"id": str(proposal.pk), "number": proposal.number, "status": proposal.status,
                                  "status_label": proposal.get_status_display()} if proposal else None)
        data["titles"] = [{"id": str(t.pk), "description": t.description, "total": str(t.total)}
                          for t in instance.titles.filter(deleted_at__isnull=True)]
        if proposal is not None:
            data["titles"] += [{"id": str(t.pk), "description": t.description, "total": str(t.total)}
                               for t in proposal.titles.filter(deleted_at__isnull=True)]
        sale = instance.sale
        data["sale_info"] = ({"id": str(sale.pk), "number": sale.number, "status": sale.status,
                              "status_label": sale.get_status_display()} if sale else None)
        data["discard_authorized_by_name"] = _user_name(instance.discard_authorized_by)
        data["delivered_by_name"] = _user_name(instance.delivered_by)
        return data

    def check_locked(self, instance, validated_data):
        if instance.status not in service_orders.QUOTING:
            raise StateConflict(f"OS {instance.get_status_display().lower()} não se edita. Para mudar o orçamento, use "
                                "\"Revisar orçamento\"; para o resto, registre no histórico de bancada.")

    def create(self, validated_data):
        rows = validated_data.pop("items", None)
        user = self.context["request"].user
        validated_data["received_by"] = user
        order = super().create(validated_data)
        service_orders.received(order, user)
        self._sync(order, rows or [])
        return order

    def update(self, instance, validated_data):
        rows = validated_data.pop("items", None)
        order = super().update(instance, validated_data)
        if rows is not None:
            self._sync(order, rows)
        return order

    def _sync(self, order, rows):
        user = self.context["request"].user
        current = {i.pk: i for i in order.items.filter(deleted_at__isnull=True)}
        keep = {row.get("id") for row in rows if row.get("id") in current}
        for item in [i for pk, i in current.items() if pk not in keep]:
            item.delete()
        for position, row in enumerate(rows, start=1):
            row = dict(row)
            item = current.get(row.pop("id", None)) or ServiceOrderItem(account_id=order.account_id, order=order,
                                                                        created_by=user)
            if row.get("unit_price") is None:  # sem preço = o do catálogo
                row["unit_price"] = row["variant"].price
            for field, value in row.items():
                setattr(item, field, value)
            item.position, item.updated_by = position, user
            item.save()


class EntryInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=[c for c in ServiceOrderEntry.Kind.choices if c[0] != "status"],
                                   default=ServiceOrderEntry.Kind.NOTE)
    text = serializers.CharField(max_length=5000)


class SendQuoteInput(serializers.Serializer):
    days = serializers.IntegerField(min_value=1, max_value=365, required=False, allow_null=True, default=None)
    password = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    installments = serializers.IntegerField(min_value=1, max_value=60, default=1)


class ServiceOrderViewSet(TenantViewSet):
    model = ServiceOrder
    serializer_class = ServiceOrderSerializer
    permission_code = "service_orders"
    required_module = Module.SERVICE_ORDERS
    select_related = ("customer", "assignee", "received_by", "store", "proposal", "delivered_by", "discard_authorized_by")
    prefetch_related = ("items__variant__product",)
    filterset_fields = ["status", "outcome", "customer", "assignee", "sale"]
    # A busca acha a OS pelo que foi escrito na bancada também (pesquisa de casos parecidos).
    search_fields = ["item", "brand", "model_name", "serial", "reported_problem", "diagnosis", "customer__name",
                     "customer__document", "entries__text"]
    action_permissions = {"entries": "service_orders.update", "start": "service_orders.update",
                          "send_quote": "service_orders.update", "approve": "service_orders.update",
                          "revise": "service_orders.update", "finish": "service_orders.update",
                          "close": "service_orders.update", "deliver": "service_orders.update",
                          "discard": "service_orders.update", "cancel": "service_orders.update"}

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("overdue") in ("1", "true"):
            qs = qs.filter(status__in=[ServiceOrder.Status.READY, ServiceOrder.Status.PICKUP],
                           pickup_deadline__lt=timezone.localdate())
        if self.request.query_params.get("search"):
            qs = qs.distinct()
        return qs

    def get_permissions(self):
        if self.action == "entries" and self.request.method == "GET":
            self.action_permissions = {**self.action_permissions, "entries": "service_orders.view"}
        return super().get_permissions()

    def _done(self, order, status=200):
        order = self.get_queryset().get(pk=order.pk)
        return Response(self.get_serializer(order).data, status=status)

    def _order(self):
        order = self.get_object()
        self.check_writable(order)
        return order

    @action(detail=True, methods=["get", "post"])
    def entries(self, request, pk=None):
        order = self.get_object()
        if request.method == "GET":
            return Response(self.get_serializer(order).data["entries"])
        self.check_writable(order)
        body = EntryInput(data=request.data)
        body.is_valid(raise_exception=True)
        service_orders.add_entry(order, request.user, **body.validated_data)
        return self._done(order, 201)

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        return self._done(service_orders.start_bench(self._order(), request.user))

    @action(detail=True, methods=["post"], url_path="send-quote")
    def send_quote(self, request, pk=None):
        body = SendQuoteInput(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        link = service_orders.send_quote(self._order(), request.user, days=data["days"],
                                         password=data["password"] or None, installments=data["installments"])
        return Response(decimals_as_text(link))

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._done(service_orders.approve(self._order(), request.user, name=request.data.get("name"),
                                                 channel=request.data.get("channel") or "Balcão"))

    @action(detail=True, methods=["post"])
    def revise(self, request, pk=None):
        return self._done(service_orders.revise(self._order(), request.user))

    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        return self._done(service_orders.finish(self._order(), request.user, str(request.data.get("note") or "")))

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        return self._done(service_orders.close_without_service(
            self._order(), request.user, outcome=request.data.get("outcome"), reason=request.data.get("reason")))

    @action(detail=True, methods=["post"])
    def deliver(self, request, pk=None):
        bill = request.data.get("bill", True) not in (False, "false", "0", 0)
        return self._done(service_orders.deliver(self._order(), request.user, to=request.data.get("to"),
                                                 document=request.data.get("document") or "", bill=bill))

    @action(detail=True, methods=["post"])
    def discard(self, request, pk=None):
        approval = request.data.get("approval")
        return self._done(service_orders.discard(self._order(), request.user, reason=request.data.get("reason"),
                                                 approval=approval if isinstance(approval, dict) else None))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._done(service_orders.cancel(self._order(), request.user, str(request.data.get("reason") or "")))
