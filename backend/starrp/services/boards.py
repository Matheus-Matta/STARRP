"""Tarefas (módulo `boards`): quem vê o quê, a ordem dos cartões, concluir pela coluna e os avisos.

- Só os MEMBROS do quadro veem o quadro, as colunas, as tarefas, os comentários e os anexos (`visible_*`).
- O dono (quem criou) nunca sai dos membros; só ele arquiva ou exclui o quadro e só ele escolhe os membros e quem mais
  gerencia (`managers`). Gerenciar (`can_manage`) = mudar nome, cor, etiquetas e as colunas; membro mexe nos cartões.
- Responsável de tarefa precisa ser membro do quadro; membro precisa ser usuário ativo da conta.
- Ordem: `position` com casas — o cartão solto entre dois fica no meio deles (`move`); quando o espaço acaba, a coluna
  é renumerada.
- Coluna "concluída" (`is_done`): a tarefa que entra nela fica concluída; a que sai, reaberta.
- Avisos (notificação): tarefa atribuída, comentário novo e o prazo chegando (`due_reminders`, na tarefa periódica).
"""
import secrets
from datetime import timedelta

from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.models import BoardColumn, Module, Notification, Task
from starrp.models.boards import COLORS
from starrp.services import notifications
from starrp.services.records import _people, _user

DEFAULT_COLUMNS = (("A fazer", False), ("Fazendo", False), ("Feito", True))
MAX_LABELS, MAX_CHECKLIST, MAX_COMMENT = 30, 100, 5000
GAP = 1024.0


def board_url(board_id, task_id=None):
    return f"/tarefas/{board_id}" + (f"?cartao={task_id}" if task_id else "")


def is_owner(board, user):
    return board.created_by_id == user.pk


def can_manage(board, user):
    return is_owner(board, user) or board.managers.filter(pk=user.pk).exists()


def visible_boards(qs, user):
    return qs.filter(members=user).distinct()


def visible_columns(qs, user):
    return qs.filter(board__members=user, board__deleted_at__isnull=True).distinct()


def visible_tasks(qs, user):
    return qs.filter(board__members=user, board__deleted_at__isnull=True).distinct()


# ── Conferência dos campos livres ────────────────────────────────────────────────────────────────────────────


def clean_labels(raw):
    if not isinstance(raw, list):
        raise BusinessError({"labels": ["Lista de etiquetas inválida."]})
    if len(raw) > MAX_LABELS:
        raise BusinessError({"labels": [f"Até {MAX_LABELS} etiquetas por quadro."]})
    out, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise BusinessError({"labels": ["Etiqueta inválida."]})
        name = str(item.get("name") or "").strip()[:40]
        color = item.get("color") if item.get("color") in COLORS else "gray"
        label_id = str(item.get("id") or "").strip()[:16] or secrets.token_hex(4)
        if label_id in seen:
            label_id = secrets.token_hex(4)
        seen.add(label_id)
        out.append({"id": label_id, "name": name, "color": color})
    return out


def clean_checklist(raw):
    if not isinstance(raw, list):
        raise BusinessError({"checklist": ["Checklist inválido."]})
    if len(raw) > MAX_CHECKLIST:
        raise BusinessError({"checklist": [f"Até {MAX_CHECKLIST} itens no checklist."]})
    out = []
    for index, item in enumerate(raw):
        text = str((item or {}).get("text") or "").strip() if isinstance(item, dict) else ""
        if not text:
            raise BusinessError({"checklist": [f"Item {index + 1} do checklist está vazio: escreva ou tire."]})
        if len(text) > 300:
            raise BusinessError({"checklist": [f"Item {index + 1} do checklist: até 300 caracteres."]})
        out.append({"id": str(item.get("id") or "")[:16] or secrets.token_hex(4), "text": text,
                    "done": bool(item.get("done"))})
    return out


def clean_task_labels(board, raw):
    if not isinstance(raw, list):
        raise BusinessError({"labels": ["Etiquetas inválidas."]})
    known = {label["id"] for label in board.labels or []}
    return [str(i) for i in dict.fromkeys(raw) if str(i) in known]


# ── Quadro e colunas ─────────────────────────────────────────────────────────────────────────────────────────


def setup_board(board, user):
    """Quadro novo: o dono entra nos membros e ganha as colunas A fazer / Fazendo / Feito."""
    board.members.add(user)
    for position, (name, done) in enumerate(DEFAULT_COLUMNS):
        BoardColumn.all_objects.create(account_id=board.account_id, board=board, name=name, position=position,
                                       is_done=done, created_by=user, updated_by=user)


def reorder_columns(board, ids, user):
    columns = {str(c.pk): c for c in BoardColumn.all_objects.filter(board=board, deleted_at__isnull=True)}
    if sorted(str(i) for i in ids) != sorted(columns):
        raise BusinessError("Mande todas as colunas do quadro, na ordem nova.", code="invalid_order")
    for position, column_id in enumerate(ids):
        column = columns[str(column_id)]
        if column.position != position:
            column.position = position
            column.updated_by = user
            column.save(update_fields=["position", "updated_by", "updated_at"])


def next_column_position(board):
    last = BoardColumn.all_objects.filter(board=board, deleted_at__isnull=True).order_by("-position").first()
    return last.position + 1 if last else 0


# ── Tarefas ──────────────────────────────────────────────────────────────────────────────────────────────────


def _alive_in(column, exclude=None):
    qs = Task.all_objects.filter(column=column, deleted_at__isnull=True, is_archived=False)
    return qs.exclude(pk=exclude.pk) if exclude is not None and exclude.pk else qs


def end_position(column):
    last = _alive_in(column).order_by("-position").first()
    return (last.position + GAP) if last else GAP


def sync_done(task):
    """Concluída pela coluna: entrou na "concluída", ganha a data; saiu, volta a aberta."""
    if task.column.is_done and not task.completed_at:
        task.completed_at = timezone.now()
    elif not task.column.is_done:
        task.completed_at = None


def move(task, column, index, user):
    """Põe a tarefa na coluna, na posição `index` (0 = topo). Devolve a tarefa salva."""
    if column.board_id != task.board_id:
        raise BusinessError({"column": ["A coluna é de outro quadro."]}, code="invalid_column")
    others = list(_alive_in(column, exclude=task).order_by("position", "created_at"))
    index = max(0, min(int(index), len(others)))
    before = others[index - 1].position if index > 0 else None
    after = others[index].position if index < len(others) else None
    if before is None and after is None:
        position = GAP
    elif before is None:
        position = after / 2
    elif after is None:
        position = before + GAP
    else:
        position = (before + after) / 2
    if (before is not None and position - before < 1e-6) or (after is not None and after - position < 1e-6):
        for n, other in enumerate(others, start=1):  # sem espaço entre os dois: renumera a coluna
            Task.all_objects.filter(pk=other.pk).update(position=n * GAP)
        position = index * GAP + GAP / 2
    task.column, task.position, task.updated_by = column, position, user
    sync_done(task)
    task.save()
    return task


def notify_assigned(task, user_ids, actor):
    for person in _people(task.account_id).filter(pk__in=user_ids).exclude(pk=actor.pk):
        notifications.send(account=task.account, recipient=person, category=Notification.Category.TASKS,
                           title=f"{_user(actor)} atribuiu uma tarefa a você", body=f"{task.title} — {task.board.name}",
                           url=board_url(task.board_id, task.pk), entity="task", object_id=task.pk)


def notify_comment(comment, actor):
    task = comment.task
    people = {u.pk: u for u in task.assignees.all()}
    if task.created_by_id:
        people.setdefault(task.created_by_id, task.created_by)
    people.pop(actor.pk, None)
    members = set(task.board.members.values_list("pk", flat=True))
    for person in people.values():
        if person.pk in members and person.is_active:
            notifications.send(account=task.account, recipient=person, category=Notification.Category.TASKS,
                               title=f"{_user(actor)} comentou numa tarefa", body=f"{task.title}: {comment.text[:140]}",
                               url=board_url(task.board_id, task.pk), entity="task", object_id=task.pk)


def due_reminders(now=None):
    """Prazo chegando (vence hoje ou amanhã) ou já vencido: um aviso para cada responsável (sem responsável, quem
    criou). Um só por prazo: mudar o prazo libera um aviso novo."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    tomorrow = today + timedelta(days=1)
    sent = 0
    due = Task.all_objects.filter(deleted_at__isnull=True, is_archived=False, completed_at__isnull=True,
                                  reminded_at__isnull=True, due_date__isnull=False, due_date__lte=tomorrow,
                                  board__deleted_at__isnull=True, board__is_archived=False) \
        .select_related("board", "account", "created_by")
    allowed = {}  # conta -> pode receber: ativa, no teste ou assinante, e com o módulo no plano
    for task in due:
        if task.account_id not in allowed:
            account = task.account
            allowed[task.account_id] = (account.is_active and not account.trial_expired(now)
                                        and account.has_module(Module.BOARDS))
        if not allowed[task.account_id]:
            continue  # sem marcar: se o módulo voltar, o aviso sai
        when = "vence hoje" if task.due_date == today else "vence amanhã" if task.due_date == tomorrow else "está atrasada"
        members = set(task.board.members.values_list("pk", flat=True))
        people = [u for u in task.assignees.all() if u.pk in members] or (
            [task.created_by] if task.created_by_id in members else [])
        for person in people:
            if person.is_active:
                notifications.send(account=task.account, recipient=person, category=Notification.Category.TASKS,
                                   level=Notification.Level.WARNING if when == "está atrasada" else Notification.Level.INFO,
                                   title=f"Tarefa {when}", body=f"{task.title} — {task.board.name}",
                                   url=board_url(task.board_id, task.pk), entity="task", object_id=task.pk)
                sent += 1
        Task.all_objects.filter(pk=task.pk).update(reminded_at=now)
    return sent
