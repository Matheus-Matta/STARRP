"""Tarefas das mensagens: e-mail dos avisos aos usuários (SMTP da plataforma) e mensagens ao cliente."""
from celery import shared_task

from starrp.services import customer_messages, notifications


@shared_task(name="starrp.notification_emails", ignore_result=True)
def notification_emails(ids):
    return notifications.email(ids)


@shared_task(name="starrp.charge_messages", ignore_result=True)
def charge_messages(charge_id):
    return customer_messages.charge_created(charge_id)


@shared_task(name="starrp.customer_reminders")
def customer_reminders():
    return {"sent": customer_messages.daily()}
