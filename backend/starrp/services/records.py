"""Documentos e compartilhamento de QUALQUER registro (abas do formulário).

- Documentos: arquivos anexados ao registro, no armazenamento PRIVADO (só saem pela API, para quem vê o registro).
  Mesmas regras dos anexos de título (`services/attachments.py`): só documento/imagem/planilha (nada de HTML/SVG/
  script), conteúdo conferido com a extensão e até 10 MB. Excluir é lógico (o arquivo fica para a auditoria).
- Compartilhamento: quem criou e quem alterou por último, um responsável e quem acompanha. Quem entra é avisado
  nas notificações. NÃO muda quem pode ver o registro (isso é do cargo). Registro com responsável próprio
  (`assignee`, ex.: título a pagar/receber) usa o dele: um só responsável por registro.
- Tags (chips ao lado do título): nos cadastros que têm tags (produto, cliente, título), salvas na hora.
Tudo que muda vai para o histórico (auditoria) do próprio registro.
"""
from pathlib import Path

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.exceptions import NotFound

from starrp.core.audit import record_audit
from starrp.core.errors import BusinessError
from starrp.models import AuditLog, RecordAttachment, RecordFollower, UserProfile
from starrp.services import notifications
from starrp.services.attachments import ALLOWED, INLINE, _check_file, extension
from starrp.services.tags import set_tags

MAX_PER_RECORD = 60
MAX_FOLLOWERS = 20
MAX_TAGS = 30
# Quem tem tags e de que "família" (as sugestões de um não aparecem no outro).
TAG_SCOPES = {"product": "product", "customer": "customer", "financialtitle": "finance"}


def target(instance):
    return {"entity": instance._meta.model_name, "object_id": str(instance.pk)}


def _user(user):
    return (user.get_full_name() or user.username) if user else None


# ── Documentos ─────────────────────────────────────────────────────────────────────────────────────────────────


def documents(instance):
    return RecordAttachment.all_objects.filter(account_id=instance.account_id, deleted_at__isnull=True,
                                               **target(instance)).select_related("created_by")


def serialize_document(row):
    return {"id": str(row.pk), "name": row.name, "size": row.size, "content_type": row.content_type, "note": row.note,
            "inline": extension(row.name) in INLINE, "created_at": row.created_at.isoformat(), "by": _user(row.created_by)}


@transaction.atomic
def add_document(instance, upload, user, note=""):
    if upload is None:
        raise BusinessError("Escolha o arquivo.", code="attachment_empty")
    ext = _check_file(upload)
    if documents(instance).count() >= MAX_PER_RECORD:
        raise BusinessError(f"Limite de {MAX_PER_RECORD} documentos por registro.", code="attachment_limit")
    name = Path(upload.name).name[:200]
    row = RecordAttachment(account_id=instance.account_id, name=name, content_type=ALLOWED[ext], size=upload.size,
                           note=str(note or "").strip()[:255], created_by=user, **target(instance))
    row.file.save(name, upload, save=False)
    row.save()
    record_audit(action=AuditLog.Action.UPDATED, instance=instance, actor=user, reason=f"Documento anexado: {name}",
                 changes={"fields": [{"key": "documents", "field": "Documentos", "from": "—", "to": name}]})
    return row


def document(instance, pk):
    row = documents(instance).filter(pk=pk).first()
    if row is None:
        raise NotFound("Documento não encontrado.")
    return row


@transaction.atomic
def remove_document(instance, row, user):
    row.delete()
    record_audit(action=AuditLog.Action.UPDATED, instance=instance, actor=user, reason=f"Documento removido: {row.name}",
                 changes={"fields": [{"key": "documents", "field": "Documentos", "from": row.name, "to": "—"}]})


# ── Compartilhamento ───────────────────────────────────────────────────────────────────────────────────────────


def _people(account_id):
    """Usuários ativos da conta (quem pode ser responsável ou acompanhar)."""
    return get_user_model().objects.filter(
        is_active=True, is_superuser=False,
        pk__in=UserProfile.all_objects.filter(account_id=account_id, deleted_at__isnull=True, is_active=True)
        .values("user_id"))


def _followers(instance):
    return RecordFollower.all_objects.filter(account_id=instance.account_id, deleted_at__isnull=True,
                                             **target(instance)).select_related("user")


def sharing(instance):
    rows = list(_followers(instance))
    if _has_assignee(instance):
        responsible = instance.assignee
    else:
        responsible = next((r.user for r in rows if r.role == RecordFollower.Role.RESPONSIBLE and r.user), None)
    created_by, updated_by = getattr(instance, "created_by", None), getattr(instance, "updated_by", None)
    created_at, updated_at = getattr(instance, "created_at", None), getattr(instance, "updated_at", None)
    return {
        "created_by": _user(created_by), "created_at": created_at.isoformat() if created_at else None,
        "updated_by": _user(updated_by or created_by), "updated_at": updated_at.isoformat() if updated_at else None,
        "responsible": {"id": str(responsible.pk), "name": _user(responsible)} if responsible else None,
        "followers": [{"id": str(r.user.pk), "name": _user(r.user)} for r in rows
                      if r.role == RecordFollower.Role.FOLLOWER and r.user],
        "people": [{"id": str(u.pk), "name": _user(u)} for u in _people(instance.account_id).order_by("first_name", "username")],
        "tags": _tags(instance),
        "tag_scope": TAG_SCOPES.get(instance._meta.model_name),
    }


def _has_assignee(instance):
    return any(f.name == "assignee" for f in instance._meta.fields)


def _tags(instance):
    """Os nomes das tags; `None` = este cadastro não tem tags."""
    if instance._meta.model_name not in TAG_SCOPES:
        return None
    return sorted(t.name for t in instance.tags.all() if t.deleted_at is None)


def _pick(account_id, ids):
    ids = [str(i) for i in ids if i]
    found = {str(u.pk): u for u in _people(account_id).filter(pk__in=ids)}
    missing = [i for i in ids if i not in found]
    if missing:
        raise BusinessError("Usuário não encontrado nesta conta.", code="sharing_user")
    return [found[i] for i in dict.fromkeys(ids)]


@transaction.atomic
def share(instance, user, *, responsible=None, followers=None, tags=None, label="", url=""):
    """Troca o responsável, quem acompanha e/ou as tags (o que não vier fica como está). Avisa quem entrou."""
    rows = list(_followers(instance).select_for_update(of=("self",)))
    current = {r.role: [] for r in rows}
    for r in rows:
        current[r.role].append(r)
    changes, added = [], []

    if responsible is not None:
        new = _pick(instance.account_id, [responsible["id"]])[0] if responsible.get("id") else None
        old_rows = current.get(RecordFollower.Role.RESPONSIBLE, [])
        own = _has_assignee(instance)
        if own:
            type(instance).all_objects.filter(pk=instance.pk).select_for_update().first()
            instance.refresh_from_db(fields=["assignee"])
        old = instance.assignee if own else (old_rows[0].user if old_rows else None)
        if (old.pk if old else None) != (new.pk if new else None):
            if own:
                type(instance).all_objects.filter(pk=instance.pk).update(assignee=new, updated_by=user)
                instance.assignee = new
                if new is not None:
                    added.append((new, "responsável"))
            for r in old_rows:
                r.delete()
            if new is not None and not own:
                RecordFollower.all_objects.create(account_id=instance.account_id, user=new, created_by=user,
                                                  role=RecordFollower.Role.RESPONSIBLE, **target(instance))
                added.append((new, "responsável"))
            changes.append({"key": "responsible", "field": "Responsável", "from": _user(old) or "—", "to": _user(new) or "—"})

    if followers is not None:
        if not isinstance(followers, list) or len(followers) > MAX_FOLLOWERS:
            raise BusinessError(f"Até {MAX_FOLLOWERS} pessoas acompanhando.", code="sharing_followers")
        wanted = _pick(instance.account_id, followers)
        old_rows = current.get(RecordFollower.Role.FOLLOWER, [])
        old_ids = {r.user_id for r in old_rows}
        new_ids = {u.pk for u in wanted}
        if old_ids != new_ids:
            for r in old_rows:
                if r.user_id not in new_ids:
                    r.delete()
            for u in wanted:
                if u.pk not in old_ids:
                    RecordFollower.all_objects.create(account_id=instance.account_id, user=u, created_by=user,
                                                      role=RecordFollower.Role.FOLLOWER, **target(instance))
                    added.append((u, "acompanhando"))
            changes.append({"key": "followers", "field": "Acompanham",
                            "from": ", ".join(sorted(_user(r.user) or "—" for r in old_rows)) or "—",
                            "to": ", ".join(sorted(_user(u) for u in wanted)) or "—"})

    if tags is not None:
        scope = TAG_SCOPES.get(instance._meta.model_name)
        if scope is None:
            raise BusinessError("Este cadastro não tem tags.", code="tags_invalid")
        if not isinstance(tags, list) or len(tags) > MAX_TAGS or not all(isinstance(t, str) for t in tags):
            raise BusinessError(f"Até {MAX_TAGS} tags.", code="tags_invalid")
        before = _tags(instance)
        set_tags(instance, tags, scope, user)
        after = _tags(instance)
        if before != after:
            changes.append({"key": "tags", "field": "Tags", "from": ", ".join(before) or "—", "to": ", ".join(after) or "—"})

    if changes:
        record_audit(action=AuditLog.Action.UPDATED, instance=instance, actor=user, changes={"fields": changes})
    for person, how in added:
        if person.pk == user.pk:
            continue  # quem se incluiu não precisa de aviso
        notifications.send(account=instance.account, recipient=person, title=f"Você está {how}: {label or instance}",
                           body=f"{_user(user)} incluiu você.", url=url, entity=instance._meta.model_name,
                           object_id=instance.pk)
    return sharing(instance)
