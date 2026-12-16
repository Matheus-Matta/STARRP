"""Anexos, organização e linha do tempo do título a pagar/receber.

- `add`: guarda o arquivo (comprovante, boleto, nota...) no armazenamento PRIVADO, do título inteiro, de uma
  parcela ou de um pagamento (baixa). Só tipos de documento/imagem (nada de HTML/SVG/script) e até 10 MB;
- `remove`: tira o anexo (exclusão lógica: o arquivo continua guardado para a auditoria);
- `organize`: responsável e tags do título;
- `attach_charge`: o PDF do boleto/fatura da cobrança gerada (baixado do serviço) vira anexo "Boleto" da parcela;
- `activity`: a linha do tempo do painel — pagamentos (com os comprovantes deles), cobranças e anexos.
Tudo que muda vai para o histórico (auditoria) do título.
"""
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction

from starrp.core.audit import record_audit
from starrp.core.errors import BusinessError
from starrp.models import (
    AuditLog, FinancialTitle, Installment, InstallmentCharge, InstallmentSettlement, TitleAttachment, UserProfile,
)
from starrp.services.tags import set_tags

MAX_SIZE = 10 * 1024 * 1024
MAX_PER_TITLE = 60
#: Extensão → tipo servido. Fora desta lista, recusado (HTML/SVG/JS abririam código no navegador).
ALLOWED = {
    ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".heic": "image/heic", ".xml": "application/xml",
    ".txt": "text/plain", ".csv": "text/csv", ".ofx": "application/x-ofx",
    ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".odt": "application/vnd.oasis.opendocument.text", ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".zip": "application/zip",
}
#: Abrem no navegador (visualizar); o resto sempre baixa.
INLINE = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
#: Começo do arquivo de cada tipo que dá para conferir (extensão trocada não passa).
MAGIC = {".pdf": [b"%PDF"], ".png": [b"\x89PNG"], ".jpg": [b"\xff\xd8\xff"], ".jpeg": [b"\xff\xd8\xff"],
         ".gif": [b"GIF8"], ".webp": [b"RIFF"], ".zip": [b"PK"], ".xlsx": [b"PK"], ".docx": [b"PK"], ".odt": [b"PK"],
         ".ods": [b"PK"]}


def extension(name):
    return Path(str(name or "")).suffix.lower()


def _check_file(upload):
    ext = extension(upload.name)
    if ext not in ALLOWED:
        raise BusinessError("Tipo de arquivo não aceito. Envie PDF, imagem, XML, planilha, texto ou documento.",
                            code="attachment_type")
    if not upload.size:
        raise BusinessError("O arquivo está vazio.", code="attachment_empty")
    if upload.size > MAX_SIZE:
        raise BusinessError("Arquivo maior que 10 MB.", code="attachment_size")
    head = upload.read(8)
    upload.seek(0)
    if ext in MAGIC and not any(head.startswith(sig) for sig in MAGIC[ext]):
        raise BusinessError("O conteúdo do arquivo não confere com a extensão.", code="attachment_type")
    return ext


@transaction.atomic
def add(title, upload, user, *, installment=None, settlement=None, kind=TitleAttachment.Kind.OTHER, note="", charge=None):
    title = FinancialTitle.all_objects.select_for_update().get(pk=title.pk)
    if upload is None:
        raise BusinessError("Escolha o arquivo.", code="attachment_empty")
    ext = _check_file(upload)
    if kind not in TitleAttachment.Kind.values:
        raise BusinessError("Tipo de anexo inválido.", code="attachment_kind")
    if title.attachments.filter(deleted_at__isnull=True).count() >= MAX_PER_TITLE:
        raise BusinessError(f"Limite de {MAX_PER_TITLE} anexos por título.", code="attachment_limit")
    if installment is not None:
        installment = Installment.all_objects.filter(pk=installment, title=title, deleted_at__isnull=True).first()
        if installment is None:
            raise BusinessError("Parcela não é deste título.", code="attachment_target")
    if settlement is not None:
        settlement = (InstallmentSettlement.all_objects.select_related("installment")
                      .filter(pk=settlement, installment__title=title, deleted_at__isnull=True).first())
        if settlement is None:
            raise BusinessError("Pagamento não é deste título.", code="attachment_target")
        installment = settlement.installment
    name = Path(upload.name).name[:200]
    row = TitleAttachment(account_id=title.account_id, title=title, installment=installment, settlement=settlement,
                          charge=charge, kind=kind, name=name, content_type=ALLOWED[ext], size=upload.size,
                          note=str(note or "").strip()[:255], created_by=user)
    row.file.save(name, upload, save=False)
    row.save()
    record_audit(action=AuditLog.Action.UPDATED, instance=title, actor=user, reason=f"Anexo incluído: {name}",
                 changes={"fields": [{"key": "attachments", "field": "Anexos", "from": "—", "to": _where(row)}]})
    return row


@transaction.atomic
def attach_charge(charge, user):
    """Anexa o PDF do boleto/fatura da cobrança à parcela (uma vez só). Falha do serviço: `BusinessError`."""
    from starrp.services import integrations

    existing = charge.attachments.filter(deleted_at__isnull=True).first()
    if existing:
        return existing
    document = integrations.handler(charge.integration).charge_document(charge)
    if not document:
        return None
    name, content = document
    upload = SimpleUploadedFile(name, content, content_type="application/pdf")
    return add(charge.installment.title, upload, user, installment=charge.installment.pk,
               kind=TitleAttachment.Kind.BILL, note=f"Cobrança {charge.integration.name}", charge=charge)


@transaction.atomic
def remove(attachment, user):
    attachment.delete()
    record_audit(action=AuditLog.Action.UPDATED, instance=attachment.title, actor=user,
                 reason=f"Anexo removido: {attachment.name}",
                 changes={"fields": [{"key": "attachments", "field": "Anexos", "from": _where(attachment), "to": "—"}]})


def _where(att):
    label = f"{att.get_kind_display()}: {att.name}"
    if att.settlement_id:
        return f"{label} (pagamento da parcela {att.installment.number})"
    if att.installment_id:
        return f"{label} (parcela {att.installment.number})"
    return label


@transaction.atomic
def organize(title, user, *, tags=None, assignee=None, set_assignee=False):
    """Responsável e tags do título (o painel salva na hora, sem o "Salvar" do formulário)."""
    title = FinancialTitle.all_objects.select_for_update().get(pk=title.pk)
    changes = []
    if set_assignee:
        new = None
        if assignee:
            new = get_user_model().objects.filter(
                pk=assignee, is_active=True,
                pk__in=UserProfile.all_objects.filter(account_id=title.account_id, deleted_at__isnull=True)
                .values("user_id")).first()
            if new is None:
                raise BusinessError("Usuário não encontrado nesta conta.", code="assignee_invalid")
        old = title.assignee
        if (old.pk if old else None) != (new.pk if new else None):
            changes.append({"key": "assignee", "field": "Responsável", "from": _user(old), "to": _user(new)})
            title.assignee, title.updated_by = new, user
            title.save(update_fields=["assignee", "updated_by", "updated_at"])
    if tags is not None:
        before = sorted(t.name for t in title.tags.filter(deleted_at__isnull=True))
        if not isinstance(tags, list) or len(tags) > 30:
            raise BusinessError("Até 30 tags.", code="tags_invalid")
        after = sorted(t.name for t in set_tags(title, tags, "finance", user))
        if before != after:
            changes.append({"key": "tags", "field": "Tags", "from": ", ".join(before) or "—",
                            "to": ", ".join(after) or "—"})
    if changes:
        record_audit(action=AuditLog.Action.UPDATED, instance=title, actor=user, changes={"fields": changes})
    return title


def _user(user):
    return (user.get_full_name() or user.username) if user else "—"


def serialize(att):
    return {"id": str(att.pk), "name": att.name, "kind": att.kind, "kind_label": att.get_kind_display(),
            "size": att.size, "content_type": att.content_type, "note": att.note,
            "installment": str(att.installment_id) if att.installment_id else None,
            "installment_number": att.installment.number if att.installment_id else None,
            "settlement": str(att.settlement_id) if att.settlement_id else None,
            "charge": str(att.charge_id) if att.charge_id else None,
            "inline": extension(att.name) in INLINE, "created_at": att.created_at.isoformat(), "by": _user(att.created_by)}


def activity(title):
    """Linha do tempo do painel, do mais novo ao mais antigo: pagamentos (com os anexos de cada um),
    cobranças e anexos do título/parcela."""
    receivable = title.kind == FinancialTitle.Kind.RECEIVABLE
    atts = list(TitleAttachment.all_objects.filter(title=title, deleted_at__isnull=True)
                .select_related("installment", "created_by"))
    by_settlement, by_charge = {}, {}
    for att in atts:
        if att.settlement_id:
            by_settlement.setdefault(att.settlement_id, []).append(serialize(att))
        elif att.charge_id:
            by_charge.setdefault(att.charge_id, []).append(serialize(att))
    events = []
    settlements = (InstallmentSettlement.all_objects.filter(installment__title=title, deleted_at__isnull=True)
                   .select_related("installment", "created_by"))
    for row in settlements:
        undo = row.amount < 0
        total = row.amount + row.credit
        events.append({
            "id": f"s-{row.pk}", "kind": "payment", "settlement": str(row.pk), "installment": str(row.installment_id),
            "label": (f"Baixa desfeita — parcela {row.installment.number}" if undo else
                      f"{'Recebimento' if receivable else 'Pagamento'} da parcela {row.installment.number}"),
            "tone": "danger" if undo else "success", "icon": "pi pi-undo" if undo else "pi pi-wallet",
            "at": row.created_at.isoformat(), "date": row.date.isoformat(), "amount": str(total),
            "by": _user(row.created_by),
            "note": " · ".join(x for x in [
                f"juros {row.interest}" if row.interest else "", f"multa {row.fine}" if row.fine else "",
                f"desconto {row.discount}" if row.discount else "", f"crédito {row.credit}" if row.credit else ""] if x),
            "attachments": by_settlement.get(row.pk, []),
        })
    charges = (InstallmentCharge.all_objects.filter(installment__title=title, deleted_at__isnull=True)
               .select_related("installment", "integration"))
    for charge in charges:
        events.append({
            "id": f"c-{charge.pk}", "kind": "charge", "installment": str(charge.installment_id),
            "label": f"Cobrança {charge.integration.name} — parcela {charge.installment.number}",
            "tone": {"paid": "success", "cancelled": "neutral"}.get(charge.status, "info"), "icon": "pi pi-send",
            "at": charge.created_at.isoformat(), "amount": str(charge.amount), "by": _user(charge.created_by),
            "note": charge.get_status_display() + (f" · {charge.note}" if charge.note else ""),
            "url": charge.url if charge.status == "pending" else "", "attachments": by_charge.get(charge.pk, []),
        })
    for att in atts:
        if att.settlement_id or att.charge_id:  # vão dentro do pagamento / da cobrança
            continue
        where = f"parcela {att.installment.number}" if att.installment_id else "título"
        events.append({"id": f"a-{att.pk}", "kind": "attachment", "installment": str(att.installment_id or ""),
                       "label": f"{att.get_kind_display()} anexado — {where}", "tone": "brand", "icon": "pi pi-paperclip",
                       "at": att.created_at.isoformat(), "by": _user(att.created_by), "note": att.note,
                       "attachments": [serialize(att)]})
    from starrp.services import customer_messages

    events.extend(customer_messages.timeline(title))
    events.sort(key=lambda e: e["at"], reverse=True)
    return {"attachments": [serialize(a) for a in atts], "events": events,
            "assignee": str(title.assignee_id) if title.assignee_id else None,
            "assignee_name": _user(title.assignee) if title.assignee_id else None,
            "tags": sorted(t.name for t in title.tags.filter(deleted_at__isnull=True))}
