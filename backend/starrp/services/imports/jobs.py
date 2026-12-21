"""A importação do começo ao fim (ver models/imports.py).

    enviar → READING (o worker lê em blocos; a tela vai enchendo) → REVIEW (a pessoa confere e corrige)
           → aprovar: SAVING (o worker grava linha a linha) → DONE, ou REVIEW de novo com o que não passou
           → recusar: REJECTED, sem gravar nada

As linhas ficam no banco, e o WebSocket (`feed.py`) lê de lá: o aviso pelo grupo é só "tem novidade". Assim a tela que
cai e volta, ou que abre no meio, recebe tudo. As linhas somem de verdade ao serem gravadas ou recusadas.
"""
import logging
import threading
import time
from datetime import timedelta
from functools import partial

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.db import connections, models, transaction
from django.db.models import F, Max
from django.utils import timezone

from starrp.core.audit import record_audit
from starrp.core.errors import BusinessError, StateConflict
from starrp.core.permissions import has_permission_code, is_account_admin
from starrp.core.tenant import tenant_context
from starrp.models import AuditLog, ImportJob, ImportRow, Notification
from starrp.services.cosmos.bridge import CosmosDenied
from starrp.services.imports import reader
from starrp.services.imports.importers import IMPORTERS
from starrp.services.imports.scope import SaveError, Scope

logger = logging.getLogger(__name__)
Status, RowStatus = ImportJob.Status, ImportRow.Status

CHUNK = 20  # linhas lidas por vez: pequeno, para a tela encher aos poucos
MAX_EDITS = 2000  # células coladas de uma vez
STALE = timedelta(minutes=10)  # sem andar há mais tempo que isto: o worker caiu
KEEP = timedelta(days=30)  # planilha esquecida sem aprovar
REPEATED = "_repeated"  # o erro de linha repetida fica à parte dos erros da própria linha
QUEUE_DOWN = "A fila de tarefas está fora do ar. Tente de novo em alguns minutos."
BROKEN = "A importação falhou. Envie de novo; se repetir, fale com o suporte."


# ── quem pode ────────────────────────────────────────────────────────────────
def can_import(user, account, importer):
    return account.has_module(importer.module) and has_permission_code(user, f"{importer.area}.create")


def allowed(user, account):
    return [item for item in IMPORTERS.values() if can_import(user, account, item)]


def importer_for(resource, user, account):
    importer = IMPORTERS.get(str(resource or ""))
    if importer is None:
        raise BusinessError("Este cadastro não aceita planilha.", code="import_resource")
    if not can_import(user, account, importer):
        raise BusinessError("Você não tem permissão para importar este cadastro.", code="import_denied")
    return importer


def visible(user):
    """As importações da própria pessoa; o administrador da conta vê todas. Use no contexto da conta."""
    rows = ImportJob.objects.defer("source").select_related("created_by", "approved_by")
    return rows if is_account_admin(user) else rows.filter(created_by=user)


# ── aviso à tela e envio ao worker ───────────────────────────────────────────
def group(job_id):
    return f"import_{job_id}"


def nudge(job_id):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(group(job_id), {"type": "import.changed"})
    except Exception:  # noqa: BLE001 — sem o aviso, a tela pega na próxima volta do laço
        logger.warning("Importação %s: não foi possível avisar a tela", job_id, exc_info=True)


def _queue(task, job_id):
    """Manda para o worker depois que a transação fechar. Sem Redis não há worker: roda numa thread."""
    from starrp.core.dry_run import guard

    guard("importação de planilha")

    def send():
        nudge(job_id)
        if settings.PRICE_READ_IN_THREAD:
            threading.Thread(target=_thread, args=(task, str(job_id)), daemon=True).start()
            return
        try:
            task.delay(str(job_id))
        except Exception as error:  # noqa: BLE001 — broker fora do ar (kombu) ou a própria tarefa, quando roda na hora
            logger.exception("Importação %s: não entrou na fila", job_id)
            _fail(job_id, QUEUE_DOWN)
            raise BusinessError(QUEUE_DOWN, code="queue_down") from error

    transaction.on_commit(send)


def _thread(task, job_id):
    try:
        task(job_id)
    finally:
        connections.close_all()  # a thread não devolve a conexão sozinha


# ── apoio ────────────────────────────────────────────────────────────────────
def _touch(job_id, **fields):
    ImportJob.all_objects.filter(pk=job_id).update(updated_at=timezone.now(), **fields)


class Stopped(Exception):
    """A importação saiu deste estado no meio da tarefa (recusaram, ou venceu o prazo): pare sem gravar mais nada."""


def _advance(job, expected, **fields):
    """Como `_touch`, mas só se a importação ainda está em `expected`. Dentro de uma transação, trava a linha."""
    if not ImportJob.all_objects.filter(pk=job.pk, status=expected).update(updated_at=timezone.now(), **fields):
        raise Stopped


def _purge_rows(rows):
    models.QuerySet.delete(rows)  # de verdade: a exclusão lógica guardaria os dados recusados


def _rows(job):
    return ImportRow.all_objects.filter(job_id=job.pk)


def _locked(job, *statuses):
    """A importação travada e no estado que a ação exige (duas abas, ou clique repetido)."""
    row = ImportJob.all_objects.select_for_update(of=("self",)).defer("source").get(pk=job.pk)
    if row.status not in statuses:
        raise StateConflict(f"Esta importação está em: {row.get_status_display().lower()}.")
    return row


def _scope(job, user):
    try:
        return Scope(user, job.store_id)
    except CosmosDenied as error:
        raise BusinessError(str(error), code="import_denied") from error


def _apply(row, checked):
    """Põe na linha o resultado da conferência. O erro de repetida é acertado depois, em `_mark_repeated`."""
    row.values, row.errors, row.notes, row.key = checked.values, checked.errors, checked.notes, checked.key
    row.has_error, row.status = bool(checked.errors), RowStatus.PENDING
    row.action = ImportRow.Action.UPDATE if checked.target is not None else ImportRow.Action.CREATE
    row.updated_at = timezone.now()
    return row


ROW_FIELDS = ["values", "raw", "errors", "notes", "key", "has_error", "status", "action", "updated_at"]


def _mark_repeated(job, keys):
    """A primeira linha de cada identificação vale; as outras ficam com erro. Devolve as que mudaram."""
    changed = []
    wanted = sorted({key for key in keys if key})
    for start in range(0, len(wanted), 500):
        first = {}
        for row in _rows(job).filter(key__in=wanted[start:start + 500]).order_by("position"):
            original = first.setdefault(row.key, row)
            text = "" if original is row else f"Repetida: é o mesmo cadastro da linha {original.position}."
            if row.errors.get(REPEATED, "") == text:
                continue
            row.errors = {name: error for name, error in row.errors.items() if name != REPEATED}
            if text:
                row.errors[REPEATED] = text
            row.has_error, row.updated_at = bool(row.errors), timezone.now()
            changed.append(row)
    if changed:
        ImportRow.all_objects.bulk_update(changed, ["errors", "has_error", "updated_at"], batch_size=200)
    return changed


def _recount(job):
    rows = _rows(job)
    job.total, job.error_count = rows.count(), rows.filter(has_error=True).count()
    _touch(job.pk, total=job.total, error_count=job.error_count)


# ── enviar e ler ─────────────────────────────────────────────────────────────
def start(user, account, store, resource, upload):
    """Guarda a planilha e manda o worker ler. Só o nome e o tamanho são conferidos aqui."""
    from starrp.tasks.imports import import_read

    importer = importer_for(resource, user, account)
    if upload is None:
        raise BusinessError("Envie a planilha no campo `file`.", code="file_required")
    try:
        reader.check_name(upload.name)
    except reader.SheetError as error:
        raise BusinessError(str(error), code="import_file") from error
    if upload.size > reader.MAX_BYTES:
        raise BusinessError("Planilha grande demais: o limite é 8 MB.", code="file_too_large")
    with transaction.atomic():
        job = ImportJob.all_objects.create(account=account, store=store, resource=importer.resource, created_by=user,
                                           file_name=upload.name[-200:], source=upload.read())
        _queue(import_read, job.pk)
    job.refresh_from_db(fields=["status", "error", "total", "done", "cursor", "error_count"])  # a fila pode ter rodado na hora
    return job


def _run(job_id, work):
    """O corpo das tarefas: no contexto da conta, e qualquer falha vira um motivo na tela."""
    job = ImportJob.all_objects.select_related("account", "created_by", "approved_by").filter(pk=job_id).first()
    if job is None or job.status not in ImportJob.BUSY:
        return
    with tenant_context(job.account):
        try:
            work(job)
        except Stopped:
            return
        except (reader.SheetError, BusinessError) as error:
            _fail(job_id, str(error))
        except Exception:
            logger.exception("Importação %s falhou", job_id)
            _fail(job_id, BROKEN)


def _fail(job_id, reason):
    """Lendo: a importação não serve. Gravando: o que já foi gravado fica, e o resto volta para conferência."""
    job = ImportJob.all_objects.select_related("account", "created_by").get(pk=job_id)
    if job.status == Status.SAVING:
        _settle(job, reason)
        return
    if job.status != Status.READING:
        return
    if job.source is None:  # já tinha lido tudo (só conferia de novo): as linhas continuam boas
        _touch(job_id, status=Status.REVIEW, error=reason[:300], revision=F("revision") + 1)
    else:
        with transaction.atomic():
            _purge_rows(_rows(job))
            _touch(job_id, status=Status.FAILED, error=reason[:300], source=None, finished_at=timezone.now(),
                   revision=F("revision") + 1)
    nudge(job_id)


def read(job_id):
    """Tarefa `import_read`."""
    _run(job_id, _read)


def _read(job):
    began = time.monotonic()
    importer, scope = IMPORTERS[job.resource], _scope(job, job.created_by)
    headers, lines = reader.open_sheet(job.file_name, bytes(job.source or b""), importer.score)
    columns = importer.match(headers)
    with transaction.atomic():
        _advance(job, Status.READING, columns=columns, cursor=0, total=0, error_count=0, revision=F("revision") + 1)
        _purge_rows(_rows(job))  # a tarefa pode ter sido reentregue
    nudge(job.pk)
    fields = {column["index"]: column["field"] for column in columns}
    seen, total, errors, chunk, note = {}, 0, 0, [], ""
    for line, texts in lines:
        if total + len(chunk) >= reader.MAX_ROWS:
            note = f"Só as primeiras {reader.MAX_ROWS} linhas entraram: divida a planilha e importe o resto depois."
            break
        values, raw = {}, {}
        for index, text in enumerate(texts):
            if text and index in fields:
                if fields[index]:
                    values[fields[index]] = text
                else:
                    raw[str(index)] = text
        row = _apply(ImportRow(account_id=job.account_id, job_id=job.pk, position=line, raw=raw, created_by=job.created_by),
                     importer.check(scope, values))
        if row.key and row.key in seen:
            row.errors[REPEATED] = f"Repetida: é o mesmo cadastro da linha {seen[row.key]}."
            row.has_error = True
        elif row.key:
            seen[row.key] = line
        chunk.append(row)
        if len(chunk) == CHUNK:
            total, errors = _store(job, chunk, total, errors)
            chunk = []
    total, errors = _store(job, chunk, total, errors)
    if not total:
        raise reader.SheetError("A planilha só tem o cabeçalho: nenhuma linha para importar.")
    _advance(job, Status.READING, status=Status.REVIEW, source=None, error=note)
    nudge(job.pk)
    if _slow(began):
        _notify(job, "Planilha pronta para conferir", f"{job}: {total} linha(s), {errors} com erro.", Notification.Level.INFO)


def _store(job, chunk, total, errors):
    if not chunk:
        return total, errors
    total, errors = total + len(chunk), errors + sum(row.has_error for row in chunk)
    with transaction.atomic():
        _advance(job, Status.READING, cursor=chunk[-1].position, total=total, done=total, error_count=errors)
        ImportRow.all_objects.bulk_create(chunk)
    nudge(job.pk)
    return total, errors


# ── conferir ─────────────────────────────────────────────────────────────────
def _changed(job, rows, keys):
    """Grava as linhas mexidas, acerta as repetidas e devolve tudo o que mudou, na ordem da planilha."""
    ImportRow.all_objects.bulk_update(rows, ROW_FIELDS, batch_size=200)
    touched = {row.pk: row for row in rows}
    touched.update({row.pk: row for row in _mark_repeated(job, keys)})
    _recount(job)
    return sorted(touched.values(), key=lambda row: row.position)


@transaction.atomic
def edit(job, user, changes):
    """`changes`: [{"id": linha, "values": {campo: texto}}]. Cada linha mexida é conferida de novo."""
    job = _locked(job, Status.REVIEW)
    importer, scope = IMPORTERS[job.resource], _scope(job, user)
    wanted, cells = {}, 0
    for change in changes:
        values = {name: str(text if text is not None else "")[:4000] for name, text in change["values"].items()
                  if name in importer.by_name}
        wanted.setdefault(str(change["id"]), {}).update(values)
        cells += len(values)
    if cells > MAX_EDITS:
        raise BusinessError(f"São {cells} células: o limite por vez é {MAX_EDITS}.", code="import_too_many")
    rows, keys = list(_rows(job).filter(pk__in=list(wanted))), set()
    for row in rows:
        keys.add(row.key)
        _apply(row, importer.check(scope, {**row.values, **wanted[str(row.pk)]}))
        keys.add(row.key)
    return job, _changed(job, rows, keys)


@transaction.atomic
def add_row(job, user):
    job = _locked(job, Status.REVIEW)
    if job.total >= reader.MAX_ROWS:
        raise BusinessError(f"O limite é {reader.MAX_ROWS} linhas por importação.", code="import_too_many")
    last = _rows(job).aggregate(last=Max("position"))["last"] or 0
    row = ImportRow(account_id=job.account_id, job_id=job.pk, position=last + 1, created_by=user)
    _apply(row, IMPORTERS[job.resource].check(_scope(job, user), {}))
    row.save()
    _recount(job)
    return job, [row]


@transaction.atomic
def remove_rows(job, user, ids):
    job = _locked(job, Status.REVIEW)
    rows = _rows(job).filter(pk__in=ids)
    keys = set(rows.values_list("key", flat=True))
    _purge_rows(rows)
    changed = _mark_repeated(job, keys)
    _recount(job)
    return job, changed


@transaction.atomic
def set_column(job, user, field, index=None):
    """Diz o que é uma coluna da planilha (`field` vazio = ignorar). Sem `index`: abre uma coluna nova, vazia.

    Os textos trocam de lugar aqui, de uma vez; quem confere as linhas de novo é o worker."""
    from starrp.tasks.imports import import_recheck

    job = _locked(job, Status.REVIEW)
    importer = IMPORTERS[job.resource]
    if field and field not in importer.by_name:
        raise BusinessError("Este campo não existe neste cadastro.", code="import_column")
    columns = [dict(column) for column in job.columns]
    before = {column["index"]: column["field"] for column in columns}
    if index is None:
        if not field or field in before.values():
            raise BusinessError("Este campo já tem uma coluna.", code="import_column")
        columns.append({"index": max(before, default=-1) + 1, "header": importer.by_name[field].label, "field": field})
        _touch(job.pk, columns=columns)
        job.columns = columns
        transaction.on_commit(partial(nudge, job.pk))
        return job
    if index not in before:
        raise BusinessError("Coluna inexistente.", code="import_column")
    if before[index] == field:
        return job
    for column in columns:  # o campo só pode estar numa coluna: a que o tinha passa a ser ignorada
        if column["index"] == index:
            column["field"] = field
        elif field and column["field"] == field:
            column["field"] = ""
    after = {column["index"]: column["field"] for column in columns}
    moved = [i for i in after if after[i] != before[i]]
    rows = list(_rows(job).only("pk", "values", "raw"))
    for row in rows:
        texts = {i: row.values.pop(before[i], "") if before[i] else row.raw.pop(str(i), "") for i in moved}
        for i, text in texts.items():
            if text and after[i]:
                row.values[after[i]] = text
            elif text:
                row.raw[str(i)] = text
    ImportRow.all_objects.bulk_update(rows, ["values", "raw"], batch_size=500)
    _touch(job.pk, columns=columns, status=Status.READING, cursor=0, done=0, error="", revision=F("revision") + 1)
    _queue(import_recheck, job.pk)
    job.refresh_from_db(fields=["columns", "status", "cursor", "done", "revision", "error"])
    return job


def recheck(job_id):
    """Tarefa `import_recheck`: confere de novo todas as linhas, na ordem."""
    _run(job_id, _recheck)


def _recheck(job):
    importer, scope = IMPORTERS[job.resource], _scope(job, job.created_by)
    cursor, done, seen, errors = 0, 0, {}, 0
    while True:
        rows = list(_rows(job).filter(position__gt=cursor).order_by("position")[:CHUNK * 5])
        if not rows:
            break
        for row in rows:
            _apply(row, importer.check(scope, row.values))
            if row.key and row.key in seen:
                row.errors[REPEATED] = f"Repetida: é o mesmo cadastro da linha {seen[row.key]}."
                row.has_error = True
            elif row.key:
                seen[row.key] = row.position
        cursor, done, errors = rows[-1].position, done + len(rows), errors + sum(row.has_error for row in rows)
        with transaction.atomic():
            _advance(job, Status.READING, cursor=cursor, done=done, error_count=errors)
            ImportRow.all_objects.bulk_update(rows, ROW_FIELDS, batch_size=200)
        nudge(job.pk)
    _advance(job, Status.READING, status=Status.REVIEW)
    nudge(job.pk)


# ── aprovar, gravar, recusar ─────────────────────────────────────────────────
@transaction.atomic
def approve(job, user):
    """Manda gravar as linhas sem erro. As com erro ficam na lista para corrigir e aprovar depois."""
    from starrp.tasks.imports import import_save

    importer_for(job.resource, user, job.account)
    job = _locked(job, Status.REVIEW)
    ready = _rows(job).filter(has_error=False).count()
    if not ready:
        raise BusinessError("Nenhuma linha está pronta: corrija as marcadas em vermelho.", code="import_nothing")
    _touch(job.pk, status=Status.SAVING, approved_by=user, cursor=0, done=0, total=ready, error="")
    record_audit(action=AuditLog.Action.APPROVED, instance=job, actor=user,
                 reason=f"{IMPORTERS[job.resource].label}: {ready} linha(s) de {job.file_name}"[:500])
    _queue(import_save, job.pk)
    job.refresh_from_db(fields=["status", "cursor", "done", "total", "error"])
    return job


def save(job_id):
    """Tarefa `import_save`."""
    _run(job_id, _save)


def _save(job):
    """Linha a linha, cada uma na sua transação: a que a API recusa volta com o motivo e as outras entram.

    O cursor anda junto com a gravação da linha: se a tarefa for reentregue, segue de onde parou, sem duplicar."""
    importer, scope = IMPORTERS[job.resource], _scope(job, job.approved_by)
    cursor, told, began = job.cursor, 0.0, time.monotonic()
    while True:
        rows = list(_rows(job).filter(position__gt=cursor, has_error=False, status=RowStatus.PENDING).order_by("position")[:50])
        if not rows:
            break
        for row in rows:
            _save_row(job, row, importer, scope)
            cursor = row.position
            if time.monotonic() - told > 0.25:
                nudge(job.pk)
                told = time.monotonic()
    _settle(job, tell=_slow(began))


def _save_row(job, row, importer, scope):
    created = row.action == ImportRow.Action.CREATE
    try:
        with transaction.atomic():
            checked = importer.check(scope, row.values)
            if checked.errors:
                raise SaveError(checked.errors)
            created = checked.target is None
            importer.save(scope, checked)
            ImportRow.all_objects.filter(pk=row.pk).update(status=RowStatus.SAVED, updated_at=timezone.now())
            count = "created_count" if created else "updated_count"
            _advance(job, Status.SAVING, cursor=row.position, done=F("done") + 1, **{count: F(count) + 1})
        return
    except Stopped:
        raise
    except SaveError as error:
        errors = error.errors
    except Exception:  # noqa: BLE001 — uma linha ruim não derruba as outras
        logger.exception("Importação %s: linha %s", job.pk, row.position)
        errors = {"_": "Erro inesperado ao gravar esta linha."}
    scope.forget()  # a categoria criada para ela foi desfeita junto
    with transaction.atomic():
        ImportRow.all_objects.filter(pk=row.pk).update(status=RowStatus.FAILED, errors=errors, has_error=True,
                                                       updated_at=timezone.now())
        _advance(job, Status.SAVING, cursor=row.position, done=F("done") + 1)


def _settle(job, reason="", tell=True):
    """Fim da gravação: as linhas gravadas somem; o que sobrou volta para a pessoa corrigir."""
    with transaction.atomic():
        job = ImportJob.all_objects.select_for_update(of=("self",)).select_related("account").defer("source").get(pk=job.pk)
        if job.status != Status.SAVING:
            return
        _purge_rows(_rows(job).filter(status=RowStatus.SAVED))
        left = _rows(job).count()
        # O que foi gravado saiu da lista: a que era "repetida" dele agora altera o cadastro que ele criou.
        freed = _mark_repeated(job, set(_rows(job).exclude(key="").values_list("key", flat=True)))
        _rows(job).filter(pk__in=[row.pk for row in freed if REPEATED not in row.errors]).update(
            action=ImportRow.Action.UPDATE)
        job.status = Status.REVIEW if left else Status.DONE
        errors = _rows(job).filter(has_error=True).count()
        saved = job.created_count + job.updated_count
        _touch(job.pk, status=job.status, cursor=0, done=0 if left else saved, total=left or saved, error_count=errors,
               error=reason[:300], finished_at=None if left else timezone.now(), revision=F("revision") + 1)
    nudge(job.pk)
    if not tell:
        return
    text = f"{job}: {job.created_count} criado(s), {job.updated_count} atualizado(s)"
    if left:
        _notify(job, "Importação com linhas para corrigir", f"{text}, {left} para corrigir.", Notification.Level.WARNING)
    else:
        _notify(job, "Importação concluída", f"{text}.", Notification.Level.SUCCESS)


@transaction.atomic
def reject(job, user):
    """Descarta a planilha. O que uma aprovação anterior já gravou continua gravado."""
    job = _locked(job, Status.REVIEW, Status.READING, Status.FAILED)
    _purge_rows(_rows(job))
    saved = job.created_count + job.updated_count
    _touch(job.pk, status=Status.DONE if saved else Status.REJECTED, source=None, cursor=0, total=saved, done=saved,
           error_count=0, error="", finished_at=timezone.now(), revision=F("revision") + 1)
    record_audit(action=AuditLog.Action.CANCELLED, instance=job, actor=user,
                 reason=f"{IMPORTERS[job.resource].label}: {job.file_name}"[:500])
    job.refresh_from_db(fields=["status", "cursor", "done", "total", "error", "error_count", "finished_at"])
    transaction.on_commit(partial(nudge, job.pk))
    return job


def _slow(began):
    """Demorou o bastante para a pessoa ter ido fazer outra coisa? Quem está na tela já viu."""
    return time.monotonic() - began > 20


def _notify(job, title, body, level):
    from starrp.services.notifications import send

    if job.created_by_id:
        send(account=job.account, recipient=job.created_by, title=title, body=body[:500], level=level,
             url=f"/cadastros/importacoes?importar={job.pk}", entity="importjob", object_id=job.pk)


# ── o que parou no meio ──────────────────────────────────────────────────────
def expire(account=None):
    """O worker caiu: quem parou de andar não fica "lendo" ou "gravando" para sempre."""
    rows = ImportJob.all_objects.filter(status__in=ImportJob.BUSY, updated_at__lt=timezone.now() - STALE)
    for pk in list((rows.filter(account=account) if account else rows).values_list("pk", flat=True)):
        _fail(pk, "Parou sem terminar. Tente de novo; se repetir, confira se o worker está rodando.")


def purge():
    """Planilha esquecida há 30 dias sem aprovar: as linhas (dados de clientes, por exemplo) saem do banco."""
    old = ImportJob.all_objects.filter(status=Status.REVIEW, updated_at__lt=timezone.now() - KEEP).defer("source")
    count = 0
    for job in old:
        with transaction.atomic():
            _purge_rows(_rows(job))
            _touch(job.pk, status=Status.REJECTED, error="Descartada: 30 dias sem aprovação.", total=0, error_count=0,
                   finished_at=timezone.now(), revision=F("revision") + 1)
        count += 1
    return count
