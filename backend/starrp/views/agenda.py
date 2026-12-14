"""Agenda (do sistema todo, sem módulo). Regras em services/agenda.py.

    /agenda/events/          eventos que a pessoa criou ou em que foi marcada; só quem criou altera ou exclui
    GET /agenda/feed/?start=AAAA-MM-DD&end=AAAA-MM-DD
                             o calendário: eventos + prazo das tarefas (módulo boards) + férias (RH, quem vê o RH)
"""
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from starrp.core.permissions import has_permission_code
from starrp.core.serializers import TenantSerializer
from starrp.core.viewsets import TenantViewSet
from starrp.models import CalendarEvent, Module
from starrp.services import agenda
from starrp.services.records import _user
from starrp.views.hr import _merged


class CalendarEventSerializer(TenantSerializer):
    attendee_list = serializers.SerializerMethodField()
    owner_name = serializers.SerializerMethodField()
    mine = serializers.SerializerMethodField()
    category_label = serializers.CharField(source="get_category_display", read_only=True)
    color = serializers.SerializerMethodField()
    employee_name = serializers.CharField(source="employee.name", read_only=True, default=None)
    end_at = serializers.DateTimeField(required=False, allow_null=True)

    class Meta:
        model = CalendarEvent
        fields = "__all__"

    def get_attendee_list(self, obj):
        return [{"id": u.pk, "name": _user(u)} for u in obj.attendees.all()]

    def get_owner_name(self, obj):
        return _user(obj.created_by)

    def get_mine(self, obj):
        request = self.context.get("request")
        return bool(request and obj.created_by_id == request.user.pk) or obj.pk is None

    def get_color(self, obj):
        return agenda.CATEGORY_COLOR.get(obj.category, "blue")

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Escreva o título do evento.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context["request"]
        if attrs.get("employee") and not (request.account.has_module(Module.HR)
                                          and has_permission_code(request.user, "hr.view")):
            raise serializers.ValidationError({"employee": "Ligar o evento a um funcionário é do RH."})
        if "remind_minutes" in attrs and attrs["remind_minutes"] is not None and attrs["remind_minutes"] > 60 * 24 * 7:
            raise serializers.ValidationError({"remind_minutes": "Lembrete de até 7 dias antes."})
        event = _merged(CalendarEvent, self.instance, {k: v for k, v in attrs.items() if k != "attendees"})
        if event.start_at is None:
            raise serializers.ValidationError({"start_at": "Escolha quando começa."})
        if self.instance is not None and "end_at" in attrs and attrs["end_at"] is None:
            event.end_at = None
        agenda.check(event)
        attrs["start_at"], attrs["end_at"] = event.start_at, event.end_at
        if self.instance is None or event.start_at != self.instance.start_at or (
                event.remind_minutes != self.instance.remind_minutes):
            attrs["reminded_at"] = None  # início ou aviso novo: lembrete novo
        return attrs


class CalendarEventViewSet(TenantViewSet):
    model = CalendarEvent
    serializer_class = CalendarEventSerializer
    open_to_account = True  # cada um vê os seus (criou ou foi marcado): conferido no queryset
    filterset_fields = {"category": ["exact"], "employee": ["exact"], "start_at": ["gte", "lte"]}
    search_fields = ["title", "description", "location"]
    ordering_fields = ["start_at", "title", "category"]
    bulk_disabled = ("delete",)

    def get_queryset(self):
        qs = CalendarEvent.objects.select_related("created_by", "employee").prefetch_related("attendees")
        return agenda.visible_events(qs, self.request.user)

    def perform_create(self, serializer):
        super().perform_create(serializer)
        event = serializer.instance
        agenda.notify_invited(event, [u.pk for u in event.attendees.all()], self.request.user)

    def perform_update(self, serializer):
        event = serializer.instance
        if event.created_by_id != self.request.user.pk:
            raise PermissionDenied("Só quem criou o evento altera.")
        before = set(event.attendees.values_list("pk", flat=True))
        super().perform_update(serializer)
        added = set(serializer.instance.attendees.values_list("pk", flat=True)) - before
        agenda.notify_invited(serializer.instance, added, self.request.user)

    def perform_destroy(self, instance):
        if instance.created_by_id != self.request.user.pk:
            raise PermissionDenied("Só quem criou o evento exclui.")
        super().perform_destroy(instance)

    def _record(self):
        raise PermissionDenied("Evento não tem documentos nem compartilhamento.")


class AgendaFeedView(APIView):
    open_to_account = True  # o feed só junta o que a pessoa já pode ver

    def get(self, request):
        return Response(agenda.feed(request.user, request.account, request.query_params))
