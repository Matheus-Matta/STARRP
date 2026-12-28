"""Conta master: a dona do sistema e as ações personalizadas dela.

O superusuário marca UMA conta como master no admin do Django e escolhe a filial padrão e as ações. A partir daí:
- a conta master gerencia os assinantes pela própria tela do Starrp (`views/platform.py`), sem entrar no admin;
- `SUBSCRIPTION_RECEIVABLE`: quem assina um plano pago vira cliente da master e ganha a mensalidade (conta a
  receber recorrente) na filial padrão. Troca de plano corrige o valor; cancelar, voltar ao teste ou plano grátis
  encerra a recorrência (o que já foi gerado fica). O id da recorrência fica em `Subscription.metadata`.
- `LEAD_EMAIL`: lead ou inscrição nova do site vai por e-mail, com os dados do formulário, para os e-mails do admin
  (`master_lead_emails`) ou, sem eles, para os administradores da master. Não precisa de filial.
"""
import logging

from django.db import transaction
from django.utils import timezone

from starrp.models import Account, Customer, MasterAction, RecurringTitle, Subscription

logger = logging.getLogger(__name__)
PAYING = (Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE)
META_KEY = "master_recurring"


def master_account():
    return Account.objects.filter(is_master=True).select_related("master_store").first()


def acting(action):
    """A conta master, quando a ação está ligada e a filial padrão escolhida (sem filial, não há onde lançar)."""
    master = master_account()
    if master is None or action not in (master.master_actions or []) or master.master_store_id is None:
        return None
    return master


def _digits(value):
    return "".join(ch for ch in value or "" if ch.isdigit())


def _customer(master, account):
    """O assinante como cliente da master: pelo CPF/CNPJ, senão pelo nome; cria se não houver."""
    document = _digits(account.document)
    alive = Customer.all_objects.filter(account=master, deleted_at__isnull=True)
    found = (alive.filter(document=document).first() if document else None) or alive.filter(name=account.name).first()
    if found:
        return found
    return Customer.all_objects.create(
        account=master, name=account.name[:180], document=document, email=account.email, phone=account.phone,
        person_type="J" if len(document) == 14 else "F",
        notes=f"Assinante do Starrp (conta {account.slug}).")


def subscription_changed(subscription):
    """Chamada a cada gravação da assinatura (sinal). Nunca derruba a troca de plano: o erro vai para o log."""
    if acting(MasterAction.SUBSCRIPTION_RECEIVABLE) is None:
        return None
    try:
        with transaction.atomic():
            return _sync_receivable(subscription)
    except Exception:  # noqa: BLE001
        logger.exception("Mensalidade do assinante %s não lançada na conta master", subscription.account_id)
        return None


def _sync_receivable(subscription):
    from starrp.services import recurring

    master = acting(MasterAction.SUBSCRIPTION_RECEIVABLE)
    if master is None or subscription.account_id == master.pk:
        return None
    plan, account = subscription.plan, subscription.account
    rec_id = (subscription.metadata or {}).get(META_KEY)
    rec = RecurringTitle.all_objects.filter(pk=rec_id, account=master, deleted_at__isnull=True).first() if rec_id else None
    today = timezone.localdate()
    if subscription.status not in PAYING or not plan.monthly_price or plan.monthly_price <= 0:
        if rec is not None and rec.is_active:
            rec.is_active, rec.end_date = False, today
            rec.save(update_fields=["is_active", "end_date", "updated_at"])
        return rec
    description = f"Mensalidade {plan.name} - {account.name}"[:255]
    if rec is not None:
        rec.amount, rec.description, rec.is_active, rec.end_date = plan.monthly_price, description, True, None
        rec.save(update_fields=["amount", "description", "is_active", "end_date", "updated_at"])
    else:
        start = timezone.localdate(subscription.current_period_start) if subscription.current_period_start else today
        rec = RecurringTitle.all_objects.create(
            account=master, store=master.master_store, kind="receivable", description=description,
            customer=_customer(master, account), amount=plan.monthly_price, start_date=start, frequency="monthly",
            due_day=start.day, notes=f"Assinatura da conta {account.name} ({account.slug}). Lançada sozinha pela conta master.")
        # Direto no banco: gravar a assinatura de novo dispararia o sinal outra vez.
        Subscription.objects.filter(pk=subscription.pk).update(metadata={**(subscription.metadata or {}), META_KEY: str(rec.pk)})
        subscription.metadata = {**(subscription.metadata or {}), META_KEY: str(rec.pk)}
    recurring.generate_one(rec)
    return rec


# ── Lead do site por e-mail ────────────────────────────────────────────────────────────────────────────────────────
def lead_email_on(account=None):
    """A ação "lead por e-mail" ligada na conta master (não precisa de filial: não lança nada)."""
    master = account if account is not None and account.is_master else master_account()
    return master is not None and MasterAction.LEAD_EMAIL in (master.master_actions or [])


def lead_recipients(master):
    """Os e-mails escritos no admin; sem nenhum, os administradores da conta master."""
    import re

    from django.core.validators import validate_email

    from starrp.services import notifications

    typed = [part.strip() for part in re.split(r"[\s,;]+", master.master_lead_emails or "") if part.strip()]
    valid = []
    for address in typed:
        try:
            validate_email(address)
            valid.append(address)
        except Exception:  # noqa: BLE001 — o admin já recusa; aqui só não quebra
            continue
    if not valid:
        valid = [user.email for user in notifications.recipients(master, "account.admin") if user.email]
    return list(dict.fromkeys(address.lower() for address in valid))


def _lead_text(lead):
    from starrp.models import PublicLead

    rows = [
        ("Tipo", lead.get_kind_display()), ("Nome", lead.name), ("E-mail", lead.email), ("Telefone", lead.phone),
        ("Empresa", lead.company), ("CPF/CNPJ", lead.document), ("Plano de interesse", lead.plan.name if lead.plan else ""),
        ("Formulário", lead.form), ("Mensagem", lead.message),
        *((str(key), "" if value is None else str(value)) for key, value in (lead.extra or {}).items()),
        ("Aceitou receber contato (LGPD)", "sim" if lead.consent else "não"),
        ("Site", lead.origin), ("Página", lead.page_url),
        ("Campanha", " / ".join(x for x in (lead.utm_source, lead.utm_medium, lead.utm_campaign) if x)),
        ("Recebido em", timezone.localtime(lead.created_at).strftime("%d/%m/%Y %H:%M")),
    ]
    body = "\n".join(f"{label}: {value}" for label, value in rows if value)
    what = "Nova inscrição" if lead.kind == PublicLead.Kind.SIGNUP else "Novo lead"
    return f"[Starrp] {what} pelo site: {lead.name}"[:200], (
        f"{body}\n\nResponder este e-mail fala direto com a pessoa." if lead.email else body)


def lead_received(lead_id):
    """Manda o lead por e-mail (SMTP da plataforma). Falhar o e-mail não perde o lead: ele já está gravado."""
    from django.core.mail import EmailMessage

    from starrp.models import PublicLead

    master = master_account()
    lead = PublicLead.objects.select_related("plan").filter(pk=lead_id).first()
    if lead is None or not lead_email_on(master):
        return 0
    to = lead_recipients(master)
    if not to:
        logger.warning("Lead %s sem e-mail: a conta master não tem destinatário", lead_id)
        return 0
    subject, body = _lead_text(lead)
    try:
        EmailMessage(subject, body, None, to, reply_to=[lead.email] if lead.email else None).send()
    except Exception as error:  # noqa: BLE001 — SMTP fora do ar: o lead continua no sino e no admin
        logger.warning("Lead %s sem e-mail: %s", lead_id, error)
        return 0
    return len(to)
