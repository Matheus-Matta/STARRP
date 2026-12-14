"""A cada 5 minutos: lembretes dos eventos da agenda e o aviso de prazo das tarefas (services/agenda.py e boards.py)."""
from celery import shared_task

from starrp.services import agenda, boards


@shared_task(name="starrp.agenda_reminders")
def agenda_reminders_task():
    return {"events": agenda.reminders(), "tasks": boards.due_reminders()}
