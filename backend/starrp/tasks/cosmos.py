"""Tarefas da Cosmos: a varredura periódica da supervisão (cancelamentos, estoque negativo, caixa)
e o resumo diário da equipe para quem supervisiona (com a limpeza dos anexos que nunca foram enviados)."""
from celery import shared_task

from starrp.models import Account
from starrp.services.cosmos import attachments, digest, supervision


@shared_task(name="starrp.cosmos_supervision")
def cosmos_supervision(account_id=None):
    account = Account.objects.filter(pk=account_id).first() if account_id else None
    if account_id and account is None:
        return {"opened": 0}
    return {"opened": supervision.sweep(account)}


@shared_task(name="starrp.cosmos_daily_digest")
def cosmos_daily_digest():
    return {"sent": digest.run(), "attachments_purged": attachments.purge()}


@shared_task(name="starrp.cosmos_task_advance", acks_late=True)
def cosmos_task_advance(task_id):
    """Uma volta de uma tarefa da Cosmos (a próxima etapa ou o fim). `acks_late`: se o worker cair no meio, o pedido
    volta para a fila — e o relógio (`cosmos_tasks_tick`) também recupera a que ficou sem sinal."""
    from starrp.services.cosmos import work

    return work.advance(task_id)


@shared_task(name="starrp.cosmos_tasks_tick")
def cosmos_tasks_tick():
    """Todo minuto: dispara as tarefas agendadas e devolve à fila as que o worker largou."""
    from starrp.services.cosmos import work

    return work.tick()
