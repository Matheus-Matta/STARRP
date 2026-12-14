"""RH, todo dia de madrugada: a situação de quem começa ou termina férias/afastamento hoje (services/leave.py)."""
from celery import shared_task

from starrp.services import leave


@shared_task(name="starrp.hr_daily")
def hr_daily_task():
    return {"status_changed": leave.sync_all()}
