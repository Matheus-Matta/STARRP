"""Histórico de alterações em TODAS as models (django-simple-history), como no StarHub.

Cada `save()` — pela API, pelos serviços (venda, estoque, caixa), pelo admin, por uma
tarefa ou pelo shell — grava uma linha em `Historical<Model>` com o retrato do registro,
quem fez (`history_user`) e quando. A exclusão lógica (`deleted_at`) também entra.

Em vez de `HistoricalRecords(inherit=True)` no modelo base (que não deixa uma model
ficar de fora), `track_history` registra toda subclasse concreta de `TimeStampedModel`
menos as de SKIP — model nova ganha histórico sozinha. Ficam de fora o que já é log ou
razão (nunca muda depois de gravado) e o que muda a cada venda/movimento (saldo,
contador): histórico ali só multiplicaria o banco sem dizer nada novo.

Não passa pelo histórico: `QuerySet.update()` e `bulk_create` (não chamam `save()`).
"""
from simple_history import register

from starrp.core.secrets import is_secret_field

SKIP = {
    # Já são registro de acontecimento (imutáveis).
    "AuditLog", "StockMovement", "ScaleReading", "Notification", "PrintJob",
    "IdempotencyRecord", "NFeEvent",
    # Conversa com a Cosmos: as falas e os relatórios nunca mudam depois de gravados.
    "CosmosMessage", "CosmosReport", "CosmosAttachment",
    # Tarefas da Cosmos: o histórico delas é o CosmosTaskEvent (imutável); a tarefa muda a cada etapa.
    "CosmosTask", "CosmosTaskRun", "CosmosTaskStep", "CosmosTaskEvent",
    # Contador de consumo: muda a cada resposta da Cosmos.
    "CosmosUsage",
    # Ofertas do mercado: trocadas a cada leitura (o histórico da referência está no PriceCheck).
    "MarketOffer",
    # Contador de consultas; e a chave própria da conta, que não deve ficar copiada.
    "PriceUsage", "PriceSourceToken",
    # Integrações: os valores incluem chaves de API e tokens.
    "Integration", "IntegrationWebhookEvent",
    # O mesmo no SEO; e o volume de busca, que é dado público trocado todo mês.
    "SeoUsage", "SeoCredential", "KeywordMetric",
    # A própria tarefa já é o registro: muda a cada lote. As linhas da planilha somem ao aprovar.
    "BackgroundTask", "ImportJob", "ImportRow", "ExportPreset",
    # Mudam a cada venda/movimento/sincronização: o histórico está nos movimentos.
    "StockBalance", "BinBalance", "NumberSequence", "DFeSyncState",
    # Sincronização (fila e controle técnico) e cache público de CEP.
    "SyncEvent", "SyncRun", "SyncConflict", "SyncDiscard", "SyncDirty", "SyncFileTransfer", "SyncEnrollmentTicket",
    "SyncNode", "ZipCoordinate", "ZipDistance",
    # Segurança: o token de redefinição de senha não deve ficar copiado.
    "PasswordResetRequest", "FirstAccessState",
}


def history_user(instance=None, request=None, **kwargs):
    """Quem fez: o usuário da requisição; fora dela (tarefa, shell), o `updated_by` do registro."""
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return user
    return getattr(instance, "updated_by", None) or getattr(instance, "created_by", None)


def _concrete(base):
    for sub in base.__subclasses__():
        yield from _concrete(sub)
        meta = getattr(sub, "_meta", None)
        if meta is not None and not meta.abstract and not meta.proxy:
            yield sub


def track_history(base):
    tracked = []
    for model in dict.fromkeys(_concrete(base)):
        if model.__name__ in SKIP or model.__name__.startswith("Historical") or hasattr(model, "history"):
            continue
        # Segredo (CSC, senha do certificado, tokens, hash de senha) não vira coluna no histórico.
        secrets = [f.name for f in model._meta.concrete_fields if is_secret_field(f)]
        register(model, app="starrp", get_user=history_user, cascade_delete_history=False, excluded_fields=secrets)
        tracked.append(model.__name__)
    return tracked
