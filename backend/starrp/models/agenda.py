"""Agenda (do sistema todo, sem módulo): compromissos, reuniões, prazos, folgas e os eventos do RH.

Cada evento só aparece para quem o criou e para quem foi marcado para ser avisado (`attendees`). O lembrete vai como
notificação `remind_minutes` antes do início (tarefa `starrp.agenda_reminders`). O calendário junta os eventos, o prazo
das tarefas dos quadros (módulo `boards`) e as férias (RH, para quem vê o RH). Ver services/agenda.py.
"""
from django.conf import settings
from django.db import models

from starrp.models.base import TenantModel


class CalendarEvent(TenantModel):
    class Category(models.TextChoices):
        APPOINTMENT = "appointment", "Compromisso"
        MEETING = "meeting", "Reunião"
        DEADLINE = "deadline", "Prazo"
        DAY_OFF = "day_off", "Folga ou feriado"
        HR = "hr", "RH"
        TRAINING = "training", "Treinamento"
        INTERVIEW = "interview", "Entrevista"

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.APPOINTMENT)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    location = models.CharField(max_length=200, blank=True)
    attendees = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="calendar_events", blank=True,
                                       help_text="Quem é avisado (e vê o evento).")
    remind_minutes = models.PositiveIntegerField(null=True, blank=True, default=30,
                                                 help_text="Avisar quantos minutos antes. Vazio = sem lembrete.")
    reminded_at = models.DateTimeField(null=True, blank=True, editable=False)
    employee = models.ForeignKey("starrp.Employee", null=True, blank=True, related_name="events", on_delete=models.SET_NULL,
                                 help_text="RH: o funcionário do evento (exame, treinamento, entrevista, retorno...).")

    class Meta:
        ordering = ["start_at"]
        indexes = [models.Index(fields=["account", "start_at"])]

    def __str__(self):
        return self.title
