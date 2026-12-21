"""Mensagens ao cliente: e-mail e WhatsApp (StarChats).

O e-mail sai pela integração E-mail (SMTP) da conta; sem ela ativa, pelo e-mail do sistema (`SystemEmail`, o SMTP do
.env), com o nome da loja e a resposta para o e-mail da conta. Quais e-mails vão é escolha da REGRA DA FILIAL
(`StoreRule.email_<ação>`, Configurações → Regras das filiais). O WhatsApp liga as ações na própria integração, com as
regras de título (Integrações → Regras: filial, valor, cliente...).

Três ações de cobrança:
- `send_charge`: a cobrança (boleto/fatura) acabou de ser gerada → manda ao cliente, com o link e, no e-mail, o PDF;
- `due_reminder`: lembrete N dias antes do vencimento (campo "Lembrar quantos dias antes");
- `overdue_notice`: aviso N dias depois do vencimento sem pagamento.

Cada envio vira um `OutboundMessage` (aparece na linha do tempo do título). A chave única do envio automático
(`<ação>:<parcela>:<vencimento>` ou `send_charge:<cobrança>`) impede mandar o mesmo aviso duas vezes. O texto é o
que a conta editou (`message_templates`), com os dados do banco; nada vem da tela. "Enviar ao cliente" (manual) manda na hora, sem chave.
"""
import logging
from dataclasses import dataclass, field as dc_field
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.mail.message import sanitize_address
from django.db import IntegrityError, transaction
from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.models import (Account, FinancialTitle, Installment, InstallmentCharge, Integration, OutboundMessage, StoreRule,
                           TitleAttachment, TitleStatus)
from starrp.services import integrations, message_templates
from starrp.services import rules as store_rules
from starrp.services.integrations import rules as integration_rules

logger = logging.getLogger(__name__)

SEND_CHARGE, DUE_REMINDER, OVERDUE_NOTICE = (
    message_templates.SEND_CHARGE, message_templates.DUE_REMINDER, message_templates.OVERDUE_NOTICE)
OPEN = (TitleStatus.OPEN, TitleStatus.PARTIAL)
#: Anexo maior que isto não vai no e-mail (o link continua no texto).
MAX_ATTACHMENT = 8 * 1024 * 1024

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


def build(purpose, account, values, *, to="", customer=None):
    """A mensagem com o texto da conta (ou o padrão) e as variáveis trocadas."""
    subject, text, html = message_templates.render(account, purpose, values)
    return Message(purpose=purpose, to=to, subject=subject, text=text, html=html, variables=values, customer=customer)


# ── Canais ─────────────────────────────────────────────────────────────────

class SystemEmail:
    """O e-mail do sistema (SMTP do .env) no lugar da integração E-mail (SMTP), para a conta que não tem a dela.

    Faz o papel da integração e do serviço dela (`dispatch` só usa `recipient` e `deliver`). O remetente é o endereço
    do sistema com o nome da loja; a resposta vai para o e-mail da conta (vazio: não há para onde responder)."""

    pk = id = SYSTEM = "system"
    kind = "system_email"
    messaging = "email"
    name = "E-mail do sistema"
    is_system = True

    def __init__(self, account):
        self.account, self.account_id = account, account.pk

    def recipient(self, customer):
        return (customer.email or "").strip()

    def sender(self):
        address = sanitize_address(settings.DEFAULT_FROM_EMAIL, "utf-8")
        address = address.rsplit("<", 1)[-1].rstrip(">").strip()
        name = " ".join(str(self.account.name or "").replace('"', "").split())[:80]
        return f'"{name}" <{address}>' if name else address

    def deliver(self, message):
        reply = (self.account.email or "").strip()
        email = EmailMultiAlternatives(subject=message.subject, body=message.text, from_email=self.sender(),
                                       to=[message.to], reply_to=[reply] if reply else None)
        email.attach_alternative(message.html, "text/html")
        for name, content, mime in message.attachments:
            email.attach(name, content, mime)
        try:
            email.send(fail_silently=False)
        except Exception as error:  # noqa: BLE001 — o motivo fica no registro do envio
            raise BusinessError(f"E-mail do sistema indisponível ({type(error).__name__}).", code="smtp_down") from None
        return ""


def _account(account):
    return account if isinstance(account, Account) else Account.objects.get(pk=account)


def _messaging(account, pk=None):
    """Os canais da conta: as integrações de mensagem ativas e, sem uma de e-mail, o e-mail do sistema."""
    account = _account(account)
    rows = Integration.all_objects.filter(account=account, is_active=True, deleted_at__isnull=True)
    out = [row for row in rows if getattr(integrations.REGISTRY.get(row.kind), "messaging", "")]
    if not any(_channel_of(row) == "email" for row in out):
        out.append(SystemEmail(account))
    return [row for row in out if not pk or str(row.pk) == str(pk)]


def _channel_of(channel):
    return channel.messaging if isinstance(channel, SystemEmail) else integrations.REGISTRY[channel.kind].messaging


def _service(channel):
    return channel if isinstance(channel, SystemEmail) else integrations.handler(channel)


def email_rule(channel, purpose, store_id, account_id):
    """No e-mail, a ação vale se a regra da filial a liga (None: o canal não é e-mail, decide a integração)."""
    if _channel_of(channel) != "email":
        return None
    rule = store_rules.of_store("rule", store_id, account_id)
    return bool(getattr(rule, f"email_{purpose}", False))


def does(channel, purpose):
    """A ação está ligada em algum lugar: no e-mail, em alguma regra de filial; no WhatsApp, na integração."""
    if _channel_of(channel) == "email":
        return StoreRule.all_objects.filter(account_id=channel.account_id, deleted_at__isnull=True,
                                            **{f"email_{purpose}": True}).exists()
    return integrations.handler(channel).does(purpose)


def options(account):
    """Canais que mandam mensagem ao cliente (o e-mail do sistema entra quando a conta não tem SMTP próprio)."""
    return [{"id": str(row.pk), "name": row.name, "kind": row.kind, "channel": _channel_of(row)}
            for row in _messaging(account)]


# ── Envio ──────────────────────────────────────────────────────────────────


def send(integration, purpose, installment, *, charge=None, key="", user=None):
    """Manda UMA mensagem de uma parcela por UMA integração. Devolve o `OutboundMessage` (ou None: já mandada)."""
    title = installment.title
    return dispatch(integration, purpose, variables(installment, charge), customer=title.customer,
                    store_id=title.store_id, key=key, user=user,
                    attachments=lambda: _attachments(charge or _pending_charge(installment)),
                    installment=installment, charge=charge)


def dispatch(integration, purpose, values, *, customer, store_id, key="", user=None, attachments=None, **links):
    """Manda e registra. `links`: de onde a mensagem nasceu (parcela, cobrança, venda). `key` repetida = já mandada."""
    service = _service(integration)
    to = service.recipient(customer) if customer is not None else ""
    message = build(purpose, integration.account, values, to=to, customer=customer)
    system = isinstance(integration, SystemEmail)
    row = OutboundMessage(account_id=integration.account_id, store_id=store_id, integration=None if system else integration,
                          channel=service.messaging, purpose=purpose, customer=customer, to=to[:254],
                          subject=message.subject, body=message.text, key=key, status=OutboundMessage.Status.PENDING,
                          sent_by=user, created_by=user, **links)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        return None  # outro worker (ou a rodada de ontem) já mandou este aviso
    if not to:
        what = "e-mail" if service.messaging == "email" else "telefone"
        return _finish(row, OutboundMessage.Status.SKIPPED, error=f"cliente sem {what}")
    if service.messaging == "email" and attachments is not None:
        message.attachments = attachments()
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
    title = installment.title
    by_store = email_rule(integration, purpose, title.store_id, title.account_id)
    if by_store is not None:
        return by_store
    return integrations.handler(integration).allows(purpose, integration_rules.title_context(title, amount))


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


def _plan(channel, today):
    """[(ação, vencimento, filtro das parcelas)] do dia. No e-mail, os dias são os da regra de cada filial."""
    if _channel_of(channel) == "email":
        out = []
        for rule in StoreRule.all_objects.filter(account_id=channel.account_id, deleted_at__isnull=True):
            only = {"title__store__rule": rule}
            if rule.email_due_reminder:
                out.append((DUE_REMINDER, today + timedelta(days=min(rule.email_remind_days, 60)), only))
            if rule.email_overdue_notice:
                out.append((OVERDUE_NOTICE, today - timedelta(days=max(1, min(rule.email_overdue_days, 60))), only))
        return out
    service = integrations.handler(channel)
    plan = ((DUE_REMINDER, today + timedelta(days=_days(service, "remind_days", 3))),
            (OVERDUE_NOTICE, today - timedelta(days=max(1, _days(service, "overdue_days", 1)))))
    return [(purpose, due, {}) for purpose, due in plan if service.does(purpose)]


def daily(today=None):
    """Lembretes de vencimento e avisos de atraso do dia, em todas as contas (tarefa diária)."""
    today = today or timezone.localdate()
    sent = 0
    for account in Account.objects.filter(status=Account.Status.ACTIVE):
        for channel in _messaging(account):
            for purpose, due, only in _plan(channel, today):
                parts = (Installment.all_objects.filter(
                    account_id=account.pk, due_date=due, status__in=OPEN, deleted_at__isnull=True,
                    title__kind=FinancialTitle.Kind.RECEIVABLE, title__customer__isnull=False,
                    title__deleted_at__isnull=True, **only).exclude(title__status=TitleStatus.CANCELLED)
                    .select_related("title__customer", "title__store"))
                for part in parts:
                    if part.balance <= 0 or not _allowed(channel, purpose, part, part.balance):
                        continue
                    sent += bool(send(channel, purpose, part, charge=_pending_charge(part),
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
        raise BusinessError("Canal de mensagem não encontrado.", code="message_integration")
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
                    "label": f"{LABELS.get(row.purpose, 'Mensagem')} por {how} "
                             f"({row.integration.name if row.integration_id else SystemEmail.name}) — "
                             f"parcela {row.installment.number if row.installment_id else '-'}",
                    "tone": tone.get(row.status, "neutral"),
                    "icon": "pi pi-envelope" if row.channel == OutboundMessage.Channel.EMAIL else "pi pi-whatsapp",
                    "at": row.created_at.isoformat(), "by": (row.sent_by.get_full_name() or row.sent_by.username)
                    if row.sent_by_id else "Automático", "note": note, "attachments": []})
    return out
