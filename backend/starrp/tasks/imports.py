"""Importação de planilha no worker: ler, conferir de novo e gravar (ver services/imports/jobs.py).

A falha vira um motivo na tela da importação, nunca uma exceção perdida no worker."""
from celery import shared_task

from starrp.services.imports import jobs


@shared_task(name="starrp.import_read", ignore_result=True)
def import_read(job_id):
    jobs.read(job_id)


@shared_task(name="starrp.import_recheck", ignore_result=True)
def import_recheck(job_id):
    jobs.recheck(job_id)


@shared_task(name="starrp.import_save", ignore_result=True)
def import_save(job_id):
    jobs.save(job_id)
