"""Fidelidade: a configuração do programa, o extrato de pontos e o registro das mensagens ao cliente."""
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

from starrp.core.serializers import TenantSerializer, tenant_serializer
from starrp.models import CustomerPoints, LoyaltyProgram, OutboundMessage, PaymentMethod

Percent = {"max_digits": 5, "decimal_places": 2, "min_value": Decimal("0"), "max_value": Decimal("100")}

CustomerPointsSerializer = tenant_serializer(CustomerPoints)


class TierSerializer(serializers.Serializer):
    min = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    percent = serializers.DecimalField(**Percent)


class LoyaltyProgramSerializer(TenantSerializer):
    """O programa da conta. As formas de pagamento precisam ser da conta; os JSON saem sempre no mesmo formato."""

    cashback_percent = serializers.DecimalField(**Percent, required=False)
    cashback_tiers = TierSerializer(many=True, required=False)
    cashback_methods = serializers.DictField(child=serializers.DecimalField(**Percent), required=False)
    points_skip_methods = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=200)
    reminder_days = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=365), required=False,
                                          max_length=10)

    class Meta:
        model = LoyaltyProgram
        exclude = ["account", "deleted_at", "created_by", "updated_by"]
        read_only_fields = ["cashback_since", "points_since"]
        extra_kwargs = {name: {"min_value": Decimal("0")} for name in (
            "cashback_min_sale", "cashback_max_amount", "points_value")}

    def validate_cashback_tiers(self, rows):
        mins = [row["min"] for row in rows]
        if len(mins) != len(set(mins)):
            raise serializers.ValidationError("Há duas faixas com o mesmo valor de compra.")
        if len(rows) > 20:
            raise serializers.ValidationError("No máximo 20 faixas.")
        return [{"min": str(r["min"]), "percent": str(r["percent"])} for r in sorted(rows, key=lambda r: r["min"])]

    def _methods(self, ids):
        ids = {str(pk) for pk in ids}
        try:
            found = {str(pk) for pk in PaymentMethod.all_objects.filter(
                account=self.context["request"].account, pk__in=ids, deleted_at__isnull=True).values_list("pk", flat=True)}
        except (ValueError, DjangoValidationError):
            found = set()
        if ids - found:
            raise serializers.ValidationError("Forma de pagamento não encontrada nesta conta.")

    def validate_cashback_methods(self, values):
        self._methods(values)
        return {str(pk): str(percent) for pk, percent in values.items()}

    def validate_points_skip_methods(self, values):
        self._methods(values)
        return sorted({str(pk) for pk in values})

    def validate_reminder_days(self, values):
        return sorted(set(values), reverse=True)

    def update(self, instance, validated_data):
        # Desde quando vale: religar começa de novo (venda do período desligado não ganha depois).
        for kind in ("cashback", "points"):
            on = validated_data.get(f"{kind}_enabled", getattr(instance, f"{kind}_enabled"))
            if on and not getattr(instance, f"{kind}_enabled"):
                validated_data[f"{kind}_since"] = timezone.now()
        return super().update(instance, validated_data)


class OutboundMessageSerializer(TenantSerializer):
    purpose_label = serializers.SerializerMethodField()
    channel_label = serializers.CharField(source="get_channel_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True, default="")

    class Meta:
        model = OutboundMessage
        fields = ["id", "created_at", "channel", "channel_label", "purpose", "purpose_label", "customer", "customer_name",
                  "sale", "to", "subject", "body", "status", "status_label", "error"]
        read_only_fields = fields

    def get_purpose_label(self, obj) -> str:
        from starrp.services.message_templates import SPECS

        return SPECS[obj.purpose].label if obj.purpose in SPECS else obj.purpose
