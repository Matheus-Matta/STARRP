"""Tarefas das mensagens: e-mail dos avisos aos usuários (SMTP da plataforma) e mensagens ao cliente."""
from celery import shared_task

from starrp.services import customer_messages, loyalty_messages, notifications, wallet


@shared_task(name="starrp.notification_emails", ignore_result=True)
def notification_emails(ids):
    return notifications.email(ids)


@shared_task(name="starrp.charge_messages", ignore_result=True)
def charge_messages(charge_id):
    return customer_messages.charge_created(charge_id)


@shared_task(name="starrp.customer_reminders")
def customer_reminders():
    return {"sent": customer_messages.daily() + loyalty_messages.daily()}


@shared_task(name="starrp.sale_messages", ignore_result=True)
def sale_messages(sale_id):
    return loyalty_messages.sale_completed(sale_id)


@shared_task(name="starrp.expire_loyalty")
def expire_loyalty():
    return {"customers": wallet.expire_all()}


@shared_task(name="starrp.master_lead_email", ignore_result=True)
def master_lead_email(lead_id):
    from starrp.services import master

    return master.lead_received(lead_id)
