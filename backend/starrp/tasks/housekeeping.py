"""Limpeza diária das tabelas que só crescem (ver `services/housekeeping.py`)."""
from celery import shared_task

from starrp.services import housekeeping


@shared_task(name="starrp.housekeeping")
def housekeeping_task():
    return housekeeping.run()


@shared_task(name="starrp.integration_tokens")
def integration_tokens_task():
    """Renova os tokens dos marketplaces que morrem parados (ver `integrations.keep_tokens_alive`)."""
    from starrp.services import integrations

    return integrations.keep_tokens_alive()
