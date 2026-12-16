"""Mensagens ao cliente pelas integrações de comunicação: e-mail (SMTP da própria conta) e WhatsApp (StarChats).

Três AÇÕES, iguais nos dois canais, cada uma com as regras de título (Integrações → Regras: filial, valor, cliente...):
- `send_charge`: a cobrança (boleto/fatura) acabou de ser gerada → manda ao cliente, com o link e, no e-mail, o PDF;
- `due_reminder`: lembrete N dias antes do vencimento (campo "Lembrar quantos dias antes");
- `overdue_notice`: aviso N dias depois do vencimento sem pagamento.

Cada envio vira um `OutboundMessage` (aparece na linha do tempo do título). A chave única do envio automático
(`<ação>:<parcela>:<vencimento>` ou `send_charge:<cobrança>`) impede mandar o mesmo aviso duas vezes. O texto é
montado aqui, com os dados do banco; nada vem da tela. "Enviar ao cliente" (manual) manda na hora, sem chave.
"""
import logging
from dataclasses import dataclass, field as dc_field
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.html import escape

from starrp.core.errors import BusinessError
from starrp.models import (FinancialTitle, Installment, InstallmentCharge, Integration, OutboundMessage, TitleAttachment,
                           TitleStatus)
from starrp.services import integrations
from starrp.services.integrations import rules as integration_rules

logger = logging.getLogger(__name__)

SEND_CHARGE, DUE_REMINDER, OVERDUE_NOTICE = "send_charge", "due_reminder", "overdue_notice"
OPEN = (TitleStatus.OPEN, TitleStatus.PARTIAL)
#: Anexo maior que isto não vai no e-mail (o link continua no texto).
MAX_ATTACHMENT = 8 * 1024 * 1024

#: Assunto e texto de cada ação. {cliente}, {descricao}, {parcela}, {valor}, {vencimento}, {loja}.
TEXTS = {
    SEND_CHARGE: ("Cobrança: {descricao} — vence em {vencimento}",
                  "Olá, {cliente}!\n\nSegue a cobrança de {valor} referente a {descricao} (parcela {parcela}), com "
                  "vencimento em {vencimento}."),
    DUE_REMINDER: ("Lembrete: {descricao} vence em {vencimento}",
                   "Olá, {cliente}!\n\nPassando para lembrar que a parcela {parcela} de {descricao}, no valor de {valor}, "
                   "vence em {vencimento}. Se já pagou, desconsidere esta mensagem."),
    OVERDUE_NOTICE: ("Parcela em aberto: {descricao}",
                     "Olá, {cliente}!\n\nAinda não identificamos o pagamento da parcela {parcela} de {descricao}, no valor "
                     "de {valor}, vencida em {vencimento}. Se já pagou, desconsidere esta mensagem."),
}
LABELS = {SEND_CHARGE: "Cobrança enviada", DUE_REMINDER: "Lembrete de vencimento", OVERDUE_NOTICE: "Aviso de atraso"}


@dataclass
class Message:
    """O que o canal manda: texto pronto (e-mail e conteúdo do WhatsApp) e as variáveis (parâmetros do modelo)."""
    purpose: str
    to: str
    subject: str
    text: str
    html: str
    variables: dict
    customer: object = None
    attachments: list = dc_field(default_factory=list)  # [(nome, bytes, tipo)]


def money(value):
    text = f"{Decimal(value or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


def _pending_charge(installment):
    return (InstallmentCharge.all_objects.filter(installment=installment, status=InstallmentCharge.Status.PENDING,
                                                 deleted_at__isnull=True).order_by("-created_at").first())


def variables(installment, charge=None):
    title = installment.title
    customer = title.customer
    total = title.installments.filter(deleted_at__isnull=True).count()
    full = (customer.name if customer else "").strip()
    amount = charge.amount if charge is not None else installment.balance
    return {
        "cliente": full.split(" ")[0] if full else "cliente", "cliente_nome": full,
        "descricao": title.description, "parcela": f"{installment.number}/{total}", "valor": money(amount),
        "vencimento": f"{(charge.due_date if charge is not None else installment.due_date):%d/%m/%Y}",
        "link": (charge.url if charge is not None else "") or "", "loja": title.store.name,
        "documento": title.document_number or "",
    }


def _attachments(charge):
    if charge is None:
        return []
    out = []
    for att in TitleAttachment.all_objects.filter(charge=charge, deleted_at__isnull=True)[:2]:
        try:
            if att.file.size > MAX_ATTACHMENT:
                continue
            with att.file.open("rb") as handle:
                out.append((att.name, handle.read(), att.content_type or "application/pdf"))
        except Exception as error:  # noqa: BLE001 — sem o anexo o e-mail vai igual (o link está no texto)
            logger.warning("Anexo %s fora do e-mail: %s", att.pk, error)
    return out


def build(purpose, installment, charge=None, to=""):
    values = variables(installment, charge)
    subject, body = TEXTS[purpose]
    subject, body = subject.format(**values), body.format(**values)
    lines = [body]
    if values["link"]:
        lines.append(f"Pague por este link: {values['link']}")
    lines.append(f"Qualquer dúvida, fale com a gente.\n{values['loja']}")
    text = "\n\n".join(lines)
    button = (f'<p><a href="{escape(values["link"])}" style="display:inline-block;padding:10px 18px;border-radius:8px;'
              f'background:#4f46e5;color:#fff;text-decoration:none;font-weight:600">Pagar agora</a></p>'
              if values["link"] else "")
    html = (f'<div style="font-family:Arial,sans-serif;font-size:15px;color:#1f2937;line-height:1.55">'
            f'{"".join(f"<p>{escape(p)}</p>" for p in body.split(chr(10) + chr(10)))}{button}'
            f'<p style="color:#6b7280">Qualquer dúvida, fale com a gente.<br>{escape(values["loja"])}</p></div>')
    return Message(purpose=purpose, to=to, subject=subject[:200], text=text, html=html, variables=values,
                   customer=installment.title.customer, attachments=[])


# ── Envio ──────────────────────────────────────────────────────────────────

def _messaging(account, pk=None):
    rows = Integration.all_objects.filter(account=account, is_active=True, deleted_at__isnull=True)
    out = [row for row in rows if getattr(integrations.REGISTRY.get(row.kind), "messaging", "")]
    return [row for row in out if not pk or str(row.pk) == str(pk)]


def options(account):
    """Integrações que mandam mensagem ao cliente (o botão "Enviar ao cliente" só aparece se houver alguma)."""
    return [{"id": str(row.pk), "name": row.name, "kind": row.kind,
             "channel": integrations.REGISTRY[row.kind].messaging} for row in _messaging(account)]


def send(integration, purpose, installment, *, charge=None, key="", user=None):
    """Manda UMA mensagem por UMA integração e registra. Devolve o `OutboundMessage` (ou None: já mandada)."""
    service = integrations.handler(integration)
    title = installment.title
    customer = title.customer
    to = service.recipient(customer) if customer is not None else ""
    message = build(purpose, installment, charge, to)
    row = OutboundMessage(account_id=installment.account_id, store_id=title.store_id, integration=integration,
                          channel=service.messaging, purpose=purpose, customer=customer, installment=installment,
                          charge=charge, to=to[:254], subject=message.subject, body=message.text, key=key,
                          status=OutboundMessage.Status.PENDING, sent_by=user, created_by=user)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        return None  # outro worker (ou a rodada de ontem) já mandou este aviso
    if not to:
        what = "e-mail" if service.messaging == "email" else "telefone"
        return _finish(row, OutboundMessage.Status.SKIPPED, error=f"cliente sem {what}")
    if service.messaging == "email":
        message.attachments = _attachments(charge or _pending_charge(installment))
    try:
        external = service.deliver(message)
    except BusinessError as error:
        return _finish(row, OutboundMessage.Status.FAILED, error=str(error.detail))
    except Exception as error:  # noqa: BLE001 — o motivo fica no registro e no log; nunca derruba quem chamou
        logger.exception("Falha ao mandar mensagem por %s", integration.name)
        return _finish(row, OutboundMessage.Status.FAILED, error=f"erro inesperado ({type(error).__name__})")
    return _finish(row, OutboundMessage.Status.SENT, external=str(external or ""))


def _finish(row, status, *, error="", external=""):
    row.status, row.error, row.external_id = status, str(error)[:500], external[:120]
    OutboundMessage.all_objects.filter(pk=row.pk).update(status=row.status, error=row.error,
                                                         external_id=row.external_id, updated_at=timezone.now())
    return row


def _allowed(integration, purpose, installment, amount):
    ctx = integration_rules.title_context(installment.title, amount)
    return integrations.handler(integration).allows(purpose, ctx)


def charge_created(charge_id):
    """A cobrança foi gerada: cada integração de mensagem com "Enviar a cobrança" (e as regras) manda ao cliente."""
    charge = (InstallmentCharge.all_objects.select_related("installment__title__customer", "installment__title__store")
              .filter(pk=charge_id, status=InstallmentCharge.Status.PENDING, deleted_at__isnull=True).first())
    if charge is None:
        return 0
    sent = 0
    for integration in _messaging(charge.account_id):
        if _allowed(integration, SEND_CHARGE, charge.installment, charge.amount):
            sent += bool(send(integration, SEND_CHARGE, charge.installment, charge=charge,
                              key=f"{SEND_CHARGE}:{charge.pk}"))
    return sent


def _days(service, name, default):
    try:
        return max(0, min(int(Decimal(str(service.get(name) or default))), 60))
    except (ArithmeticError, ValueError):
        return default


def daily(today=None):
    """Lembretes de vencimento e avisos de atraso do dia, em todas as contas (tarefa diária)."""
    today = today or timezone.localdate()
    sent = 0
    rows = Integration.all_objects.filter(is_active=True, deleted_at__isnull=True)
    for integration in rows:
        cls = integrations.REGISTRY.get(integration.kind)
        if not getattr(cls, "messaging", "") or not integration.account.is_active:
            continue
        service = integrations.handler(integration)
        plan = ((DUE_REMINDER, today + timedelta(days=_days(service, "remind_days", 3))),
                (OVERDUE_NOTICE, today - timedelta(days=max(1, _days(service, "overdue_days", 1)))))
        for purpose, due in plan:
            if not service.does(purpose):
                continue
            parts = (Installment.all_objects.filter(
                account_id=integration.account_id, due_date=due, status__in=OPEN, deleted_at__isnull=True,
                title__kind=FinancialTitle.Kind.RECEIVABLE, title__customer__isnull=False,
                title__deleted_at__isnull=True).exclude(title__status=TitleStatus.CANCELLED)
                .select_related("title__customer", "title__store"))
            for part in parts:
                if part.balance <= 0 or not _allowed(integration, purpose, part, part.balance):
                    continue
                sent += bool(send(integration, purpose, part, charge=_pending_charge(part),
                                  key=f"{purpose}:{part.pk}:{part.due_date:%Y-%m-%d}"))
    return sent


def send_manual(installment, user, integration_pk=None):
    """"Enviar ao cliente": manda agora a cobrança (ou o aviso de atraso, se venceu) por cada integração de mensagem
    (ou pela escolhida). Não passa pelas regras — é a pessoa decidindo —, mas a parcela precisa estar em aberto."""
    part = Installment.all_objects.select_related("title__customer", "title__store").get(pk=installment.pk)
    title = part.title
    if title.kind != FinancialTitle.Kind.RECEIVABLE or part.status not in OPEN or title.status == TitleStatus.CANCELLED:
        raise BusinessError("Só parcela a receber em aberto vai ao cliente.", code="message_closed")
    if title.customer is None:
        raise BusinessError("Informe o cliente do título para mandar a mensagem.", code="message_customer")
    rows = _messaging(title.account_id, integration_pk)
    if not rows:
        raise BusinessError("Nenhuma integração de mensagem ativa (Integrações → E-mail (SMTP) ou StarChats).",
                            code="message_integration")
    purpose = OVERDUE_NOTICE if part.due_date < timezone.localdate() else SEND_CHARGE
    charge = _pending_charge(part)
    return [send(row, purpose, part, charge=charge, user=user) for row in rows]


def timeline(title):
    """Os envios do título para a linha do tempo do painel."""
    rows = (OutboundMessage.all_objects.filter(installment__title=title, deleted_at__isnull=True)
            .select_related("installment", "integration", "sent_by"))
    tone = {OutboundMessage.Status.SENT: "success", OutboundMessage.Status.FAILED: "danger"}
    out = []
    for row in rows:
        how = "e-mail" if row.channel == OutboundMessage.Channel.EMAIL else "WhatsApp"
        note = f"{row.get_status_display()} · {row.to or 'sem destino'}" + (f" · {row.error}" if row.error else "")
        out.append({"id": f"m-{row.pk}", "kind": "message", "installment": str(row.installment_id or ""),
                    "label": f"{LABELS.get(row.purpose, 'Mensagem')} por {how} ({row.integration.name}) — "
                             f"parcela {row.installment.number if row.installment_id else '-'}",
                    "tone": tone.get(row.status, "neutral"),
                    "icon": "pi pi-envelope" if row.channel == OutboundMessage.Channel.EMAIL else "pi pi-whatsapp",
                    "at": row.created_at.isoformat(), "by": (row.sent_by.get_full_name() or row.sent_by.username)
                    if row.sent_by_id else "Automático", "note": note, "attachments": []})
    return out
