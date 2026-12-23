"""Orçamentos com planos: montar, enviar por link com senha, o cliente escolher e aceitar, e gerar as cobranças.

Fluxo:
1. A equipe monta o orçamento (opções com itens do catálogo) e clica em "Enviar": nasce um link
   (`/orcamento/<token>`) e uma SENHA (gerada ou digitada). Confere-se pelo hash; a cópia cifrada deixa a equipe
   ver de novo o que mandou. Gerar de novo troca os DOIS: o link antigo morre na hora.
2. O cliente abre o link, digita a senha (tentativas limitadas por IP e por orçamento, `services.attempts`) e
   recebe um acesso assinado que vale algumas horas. Abrir pela 1ª vez marca "Visto" e avisa a equipe.
3. Escolhe a opção, marca os opcionais, ajusta a quantidade (quando o item deixa) e aceita com o nome.
   Os valores são SEMPRE recalculados aqui, pelos preços do orçamento: o que vem do navegador é só a escolha.
   O aceite vira uma foto (`accepted_snapshot`) e o orçamento trava.
4. No aceite, o financeiro nasce sozinho (`_auto_bill`), pelas condições do orçamento (parcelas, dias até o 1º
   vencimento): o que é cobrado uma vez vira uma conta a receber e o mensal, uma conta recorrente. Sem boleto.
   Não deu (sem o módulo Financeiro, erro) → a equipe é avisada e gera pelo botão "Gerar contas".
"""
import logging
import secrets
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.db import transaction
from django.utils import timezone

from starrp.core.audit import record_audit
from starrp.core.errors import BusinessError, StateConflict
from starrp.models import AuditLog, Notification, Proposal, ProposalItem, RecurringTitle
from starrp.services import affiliates, attempts, finance, media, notifications, numbering, recurring
from starrp.services.reviews import public_name

logger = logging.getLogger(__name__)
CENTS = Decimal("0.01")
LINK_DAYS = 15
ACCESS_HOURS = 6
PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem 0/O, 1/I/L: o cliente lê e digita
PASSWORD_LENGTH = 8
ACCESS_SALT = "starrp.proposal.access"
OPEN = (Proposal.Status.SENT, Proposal.Status.VIEWED)
EDITABLE = (Proposal.Status.DRAFT, Proposal.Status.SENT, Proposal.Status.VIEWED)


# ── Valores ────────────────────────────────────────────────────────────────

def _money(value):
    return Decimal(value).quantize(CENTS, rounding=ROUND_HALF_UP)


def item_name(item):
    return item.description or (item.variant.display_name if item.variant_id else "Item")


def _items(option):
    return [i for i in option.items.all() if i.deleted_at is None]


def _options(proposal):
    return sorted((o for o in proposal.options.all() if o.deleted_at is None), key=lambda o: (o.position, o.created_at))


def lines(option, choices=None):
    """As linhas que valem na opção. `choices` = {item_id: {"selected": bool, "quantity": "2"}} (a escolha do
    cliente); sem ela, o padrão do orçamento (opcionais marcados de fábrica). Devolve (linhas, uma vez, mensal)."""
    out, once, monthly = [], Decimal("0"), Decimal("0")
    for item in _items(option):
        choice = (choices or {}).get(str(item.pk), {})
        # Só o opcional obedece ao checkbox; sem escolha para ele, vale o padrão do orçamento.
        selected = bool(choice.get("selected", item.selected)) if item.optional else True
        if not selected:
            continue
        quantity = item.quantity
        if item.quantity_editable and "quantity" in choice:
            quantity = _quantity(choice.get("quantity"), item)
        total = _money(quantity * item.unit_price)
        out.append({"item": str(item.pk), "variant": str(item.variant_id) if item.variant_id else None,
                    "section": item.section, "name": item_name(item), "details": item.details,
                    "quantity": str(quantity), "unit_price": str(item.unit_price), "billing": item.billing,
                    "optional": item.optional, "total": str(total)})
        if item.billing == ProposalItem.Billing.MONTHLY:
            monthly += total
        else:
            once += total
    return out, _money(once), _money(monthly)


def _quantity(raw, item):
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        raise BusinessError(f'Quantidade inválida em "{item_name(item)}".', code="proposal_quantity") from None
    if not value.is_finite() or value <= 0 or value != value.quantize(Decimal("0.001")):
        raise BusinessError(f'Quantidade inválida em "{item_name(item)}".', code="proposal_quantity")
    if item.max_quantity and value > item.max_quantity:
        raise BusinessError(f'"{item_name(item)}" vai até {item.max_quantity.normalize():f}.', code="proposal_quantity")
    return value


def option_totals(option):
    _rows, once, monthly = lines(option)
    return {"once_total": str(once), "monthly_total": str(monthly)}


def check_ready(proposal):
    options = _options(proposal)
    if not options:
        raise BusinessError("Adicione ao menos uma opção ao orçamento.", code="proposal_empty")
    for option in options:
        if not _items(option):
            raise BusinessError(f'A opção "{option.name}" não tem itens.', code="proposal_empty")
    return options


# ── Link e senha ───────────────────────────────────────────────────────────

def _normalize(password):
    return "".join(ch for ch in str(password or "").upper() if ch.isalnum())[:40]


def new_password():
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))


def link_url(proposal):
    from django.conf import settings

    return f"{settings.FRONTEND_URL.rstrip('/')}/orcamento/{proposal.token}" if proposal.token else ""


def message(proposal, password):
    first = public_name(proposal.customer.name).split(" ")[0]
    greeting = f"Olá{', ' + first if first != 'Cliente' else ''}!"
    if proposal.status == Proposal.Status.ACCEPTED:
        return (f"{greeting} Segue o link do orçamento \"{proposal.title}\" que você aceitou com a {proposal.store.name}, "
                f"para consultar quando quiser: {link_url(proposal)} — senha: {password}.")
    until = f" Vale até {proposal.valid_until:%d/%m/%Y}." if proposal.valid_until else ""
    return (f"{greeting} Segue o orçamento \"{proposal.title}\" da {proposal.store.name}. Abra o link, escolha a opção "
            f"que mais combina com você e aceite por lá: {link_url(proposal)} — senha: {password}.{until}")


PASSWORD_MIN, PASSWORD_MAX = 4, 20


def _manual_password(raw):
    """Senha digitada pela equipe: só letras e números (o cliente digita sem se preocupar com maiúsculas)."""
    clean = _normalize(raw)
    if not PASSWORD_MIN <= len(clean) <= PASSWORD_MAX:
        raise BusinessError(f"A senha precisa de {PASSWORD_MIN} a {PASSWORD_MAX} letras ou números.", code="proposal_password")
    return clean


def link_info(proposal, password=None):
    """O link valendo, com a senha (para mostrar de novo). Sem link: None."""
    if not proposal.token or not proposal.password_hash:
        return None
    password = password or proposal.password_secret
    phone = "".join(ch for ch in proposal.customer.phone or "" if ch.isdigit())
    return {"url": link_url(proposal), "password": password, "text": message(proposal, password) if password else "",
            "phone": phone, "email": proposal.customer.email or "", "valid_until": proposal.valid_until,
            "sent_at": proposal.sent_at, "viewed_at": proposal.viewed_at, "status": proposal.status,
            "accepted_at": proposal.accepted_at}


@transaction.atomic
def send(proposal, user, days=None, password=None):
    """Gera (ou troca) o link e a senha. O link anterior para de abrir na hora (token novo).

    Aceito também: o cliente consulta o que aceitou (só leitura) e a equipe recria o link perdido. Nesse caso nada do
    aceite muda (situação, validade, valores): só o link e a senha. Vencido sem resposta: ganha validade nova."""
    proposal = Proposal.all_objects.select_for_update(of=("self",)).select_related("customer", "store").get(pk=proposal.pk)
    accepted = proposal.status == Proposal.Status.ACCEPTED
    if proposal.status not in EDITABLE and not accepted:
        raise StateConflict(f"Orçamento {proposal.get_status_display().lower()} não se envia de novo.")
    today = timezone.localdate()
    if not accepted:
        check_ready(proposal)
        if days:
            proposal.valid_until = today + timedelta(days=max(1, min(int(days), 365)))
        elif not proposal.valid_until or proposal.valid_until < today:
            proposal.valid_until = today + timedelta(days=LINK_DAYS)
    replaced = bool(proposal.token)
    password = _manual_password(password) if password else new_password()
    proposal.token = f"{proposal.number or 0}-{secrets.token_hex(16)}"
    proposal.password_hash = make_password(password)
    proposal.password_secret = password
    proposal.sent_at = timezone.now()
    if proposal.status == Proposal.Status.DRAFT:
        proposal.status = Proposal.Status.SENT
    proposal.updated_by = user
    proposal.save(update_fields=["token", "password_hash", "password_secret", "sent_at", "status", "valid_until",
                                 "updated_by", "updated_at"])
    until = "orçamento já aceito" if accepted else f"vale até {proposal.valid_until:%d/%m/%Y}"
    record_audit(action=AuditLog.Action.UPDATED, instance=proposal, actor=user,
                 reason=f"Link e senha {'trocados' if replaced else 'enviados ao cliente'} ({until})")
    return link_info(proposal, password)


def expired(proposal, today=None):
    return bool(proposal.valid_until and proposal.valid_until < (today or timezone.localdate()))


def _by_token(token, lock=False):
    rows = Proposal.all_objects.select_related("store__account", "customer")
    if lock:
        rows = rows.select_for_update(of=("self",))
    proposal = rows.filter(token=str(token or "")[:80], deleted_at__isnull=True).first()
    # Módulo desligado na conta: o link para de abrir (sem dizer por quê ao cliente).
    if (proposal is None or not proposal.password_hash or proposal.status == Proposal.Status.DRAFT
            or not proposal.store.account.has_module("proposals")):
        raise BusinessError("Link de orçamento inválido.", code="link_invalid")
    return proposal


def _access(proposal):
    # O acesso cai junto quando a senha é trocada (um novo "Enviar"): leva um pedaço do hash atual.
    return signing.dumps({"p": str(proposal.pk), "h": proposal.password_hash[-16:]}, salt=ACCESS_SALT)


def _check_access(proposal, access):
    try:
        data = signing.loads(str(access or ""), salt=ACCESS_SALT, max_age=ACCESS_HOURS * 3600)
    except signing.BadSignature:
        raise BusinessError("Acesso expirado. Digite a senha de novo.", code="access_expired") from None
    if data.get("p") != str(proposal.pk) or data.get("h") != proposal.password_hash[-16:]:
        raise BusinessError("Acesso expirado. Digite a senha de novo.", code="access_expired")


def public_head(token):
    """Antes da senha: só a loja e o número (nada de valor nem do cliente)."""
    proposal = _by_token(token)
    account = proposal.store.account
    return {"store": proposal.store.name, "logo_url": account.logo.file.url if account.logo_id else None,
            "number": proposal.number}


def open_with_password(token, password, ip):
    actor = f"ip:{ip or '-'}"
    target = ("proposal", str(token or "")[:80])
    attempts.check(actor, target)
    proposal = _by_token(token)
    if not check_password(_normalize(password), proposal.password_hash):
        attempts.failed(actor, target)
        raise BusinessError("Senha incorreta.", code="wrong_password")
    attempts.succeeded(target, actor)
    if proposal.status == Proposal.Status.SENT:
        _mark_viewed(proposal)
    return {"access": _access(proposal), **public_view(proposal)}


@transaction.atomic
def _mark_viewed(proposal):
    updated = Proposal.all_objects.filter(pk=proposal.pk, status=Proposal.Status.SENT).update(
        status=Proposal.Status.VIEWED, viewed_at=timezone.now())
    if not updated:
        return  # outra aba abriu ao mesmo tempo
    proposal.refresh_from_db()
    record_audit(action=AuditLog.Action.UPDATED, instance=proposal, reason="O cliente abriu o orçamento")
    _notify(proposal, f"{proposal.customer.name} abriu o orçamento {proposal.number}", proposal.title)


def view_with_access(token, access):
    proposal = _by_token(token)
    _check_access(proposal, access)
    return public_view(proposal)


def public_view(proposal):
    """O que o cliente vê depois da senha."""
    account = proposal.store.account
    options = [] if proposal.status == Proposal.Status.CANCELLED else _options(proposal)
    return {
        "number": proposal.number, "title": proposal.title, "status": proposal.status,
        "store": proposal.store.name, "logo_url": account.logo.file.url if account.logo_id else None,
        "customer": public_name(proposal.customer.name), "intro": proposal.intro, "terms": proposal.terms,
        "valid_until": proposal.valid_until, "expired": expired(proposal),
        "installments": proposal.installments, "first_due_days": proposal.first_due_days,
        "options": [{
            "id": str(o.pk), "name": o.name, "description": o.description, "recommended": o.is_recommended,
            **option_totals(o),
            "items": [{"id": str(i.pk), "section": i.section, "name": item_name(i), "details": i.details,
                       "quantity": str(i.quantity),
                       "unit_price": str(i.unit_price), "billing": i.billing, "optional": i.optional,
                       "selected": i.selected, "quantity_editable": i.quantity_editable,
                       "max_quantity": None if i.max_quantity is None else str(i.max_quantity),
                       "unit": i.variant.unit if i.variant_id else "", "image": _image(i)} for i in _items(o)],
        } for o in options],
        "accepted": proposal.accepted_snapshot or None,
        "declined_at": proposal.declined_at,
    }


def _image(item):
    if not item.variant_id:
        return None
    try:
        return media.cover(item.variant.product)
    except Exception:  # noqa: BLE001 — foto é enfeite: sem ela o orçamento abre igual
        return None


def _answerable(proposal):
    if proposal.status == Proposal.Status.ACCEPTED:
        raise StateConflict("Este orçamento já foi aceito.", code="already_accepted")
    if proposal.status not in OPEN:
        raise StateConflict("Este orçamento não está mais disponível.", code="proposal_closed")
    if expired(proposal):
        raise StateConflict("Este orçamento venceu. Peça um novo à loja.", code="proposal_expired")


@transaction.atomic
def accept(token, access, *, option_id, choices, name, document="", ip=None):
    proposal = _by_token(token, lock=True)
    _check_access(proposal, access)
    _answerable(proposal)
    name = " ".join(str(name or "").split())[:120]
    if len(name) < 3:
        raise BusinessError("Digite seu nome para aceitar.", code="accept_name")
    option = next((o for o in _options(proposal) if str(o.pk) == str(option_id)), None)
    if option is None:
        raise BusinessError("Escolha uma das opções do orçamento.", code="proposal_option")
    if not isinstance(choices, dict):
        raise BusinessError("Escolha inválida.", code="proposal_option")
    rows, once, monthly = lines(option, {str(k): v if isinstance(v, dict) else {} for k, v in choices.items()})
    if not rows:
        raise BusinessError("Marque ao menos um item para aceitar.", code="proposal_option")
    now = timezone.now()
    proposal.status = Proposal.Status.ACCEPTED
    proposal.accepted_option = option
    proposal.accepted_at = now
    proposal.accepted_name = name
    proposal.accepted_document = "".join(ch for ch in str(document or "") if ch.isdigit())[:14]
    proposal.accepted_ip = ip or None
    proposal.accepted_snapshot = {"option": {"id": str(option.pk), "name": option.name}, "items": rows,
                                  "once_total": str(once), "monthly_total": str(monthly), "name": name,
                                  "accepted_at": now.isoformat()}
    proposal.save(update_fields=["status", "accepted_option", "accepted_at", "accepted_name", "accepted_document",
                                 "accepted_ip", "accepted_snapshot", "updated_at"])
    record_audit(action=AuditLog.Action.APPROVED, instance=proposal,
                 reason=f"Aceito pelo cliente ({name}): {option.name}", metadata={"ip": ip or ""})
    problem = _auto_bill(proposal)
    _answered(proposal)
    body = f"{proposal.customer.name} · uma vez R$ {once:.2f} · mensal R$ {monthly:.2f}".replace(".", ",")
    _notify(proposal, f"Orçamento {proposal.number} aceito: {option.name}",
            body + (f". Contas NÃO geradas: {problem}" if problem else ". Contas geradas no financeiro."),
            level=Notification.Level.WARNING if problem else Notification.Level.SUCCESS)
    return public_view(proposal)


def _auto_bill(proposal):
    """No aceite, o financeiro nasce sozinho pelas condições do orçamento: "uma vez" → conta a receber (nas parcelas),
    mensal → conta recorrente. Nada de boleto. Se não der (sem o módulo financeiro, erro), o aceite vale do mesmo jeito:
    devolve o motivo, e a equipe gera pelo botão do orçamento."""
    if not proposal.account.has_module("finance"):
        return "o módulo Financeiro não está ativo na conta."
    first_due = timezone.localdate() + timedelta(days=proposal.first_due_days or 0)
    try:
        with transaction.atomic():
            bill(proposal, proposal.seller or proposal.created_by, first_due=first_due,
                 installments=proposal.installments or 1)
    except (BusinessError, StateConflict) as error:
        return str(getattr(error, "detail", error))
    except Exception:  # noqa: BLE001 — o aceite do cliente nunca se perde por causa do financeiro
        logger.exception("Orçamento %s: falha ao gerar as contas no aceite", proposal.pk)
        return "erro inesperado; gere pelo botão do orçamento."
    proposal.refresh_from_db()
    return ""


@transaction.atomic
def decline(token, access, reason=""):
    proposal = _by_token(token, lock=True)
    _check_access(proposal, access)
    _answerable(proposal)
    proposal.status = Proposal.Status.DECLINED
    proposal.declined_at = timezone.now()
    proposal.decline_reason = " ".join(str(reason or "").split())[:500]
    proposal.save(update_fields=["status", "declined_at", "decline_reason", "updated_at"])
    record_audit(action=AuditLog.Action.UPDATED, instance=proposal,
                 reason=f"Recusado pelo cliente{': ' + proposal.decline_reason if proposal.decline_reason else ''}")
    _answered(proposal)
    _notify(proposal, f"Orçamento {proposal.number} recusado", proposal.decline_reason or proposal.customer.name,
            level=Notification.Level.WARNING)
    return public_view(proposal)


def _answered(proposal):
    """Orçamento nascido de uma ordem de serviço: a OS anda junto (aprovada → execução; recusada → aguarda retirada)."""
    from starrp.services import service_orders

    service_orders.proposal_answered(proposal)


def _notify(proposal, title, body="", level=Notification.Level.INFO):
    url = f"/cadastros/orcamentos/{proposal.pk}"
    people = {u.pk: u for u in notifications.recipients(proposal.account, "sales.view", proposal.store)}
    owner = proposal.seller or proposal.created_by
    if owner is not None and owner.is_active:
        people.setdefault(owner.pk, owner)
    for user in people.values():
        notifications.send(account=proposal.account, recipient=user, title=title[:200], body=body[:500],
                           category=Notification.Category.SALES, level=level, url=url, entity="proposal",
                           object_id=proposal.pk)


# ── Retaguarda ─────────────────────────────────────────────────────────────

@transaction.atomic
def cancel(proposal, user):
    proposal = Proposal.all_objects.select_for_update(of=("self",)).get(pk=proposal.pk)
    if proposal.status in (Proposal.Status.ACCEPTED, Proposal.Status.CANCELLED):
        raise StateConflict(f"Orçamento {proposal.get_status_display().lower()} não se cancela.")
    proposal.status = Proposal.Status.CANCELLED
    proposal.updated_by = user
    proposal.save(update_fields=["status", "updated_by", "updated_at"])
    record_audit(action=AuditLog.Action.CANCELLED, instance=proposal, actor=user)
    return proposal


@transaction.atomic
def reopen(proposal, user):
    """Recusado, cancelado ou vencido volta a rascunho (para ajustar e enviar de novo). O link antigo cai."""
    proposal = Proposal.all_objects.select_for_update(of=("self",)).get(pk=proposal.pk)
    if proposal.status == Proposal.Status.ACCEPTED:
        raise StateConflict("Orçamento aceito não volta a rascunho.")
    proposal.status = Proposal.Status.DRAFT
    proposal.token, proposal.password_hash, proposal.password_secret = None, "", ""
    proposal.declined_at, proposal.decline_reason = None, ""
    proposal.updated_by = user
    proposal.save(update_fields=["status", "token", "password_hash", "password_secret", "declined_at", "decline_reason", "updated_by",
                                 "updated_at"])
    record_audit(action=AuditLog.Action.UPDATED, instance=proposal, actor=user, reason="Reaberto como rascunho")
    return proposal


@transaction.atomic
def bill(proposal, user, *, first_due, installments=1, due_day=None, monthly_start=None):
    """Cobranças do aceite: o que é "uma vez" vira UM título a receber em `installments` parcelas a partir de
    `first_due`; o mensal vira uma recorrência que começa em `monthly_start` (padrão: `first_due`). Uma vez só."""
    proposal = Proposal.all_objects.select_for_update(of=("self",)).select_related("store", "customer").get(pk=proposal.pk)
    if proposal.status != Proposal.Status.ACCEPTED or not proposal.accepted_snapshot:
        raise StateConflict("Só orçamento aceito gera cobranças.")
    if proposal.billed_at:
        raise StateConflict("As cobranças deste orçamento já foram geradas.")
    installments = int(installments or 1)
    if not 1 <= installments <= 60:
        raise BusinessError("Parcelas: de 1 a 60.", code="proposal_installments")
    if due_day is not None and not 1 <= int(due_day) <= 31:
        raise BusinessError("Dia do vencimento: de 1 a 31.", code="proposal_due_day")
    snap = proposal.accepted_snapshot
    once, monthly = Decimal(snap.get("once_total") or 0), Decimal(snap.get("monthly_total") or 0)
    label = f"Orçamento {proposal.number} - {proposal.title}"
    plan = snap.get("option", {}).get("name") or proposal.title
    title = rec = None
    if once > 0:
        title = finance.create_title(
            store=proposal.store, kind="receivable", description=label[:255], total=once, installments=installments,
            first_due=first_due, customer=proposal.customer, user=user, frequency="monthly",
            due_day=due_day or first_due.day, proposal=proposal, document_number=f"ORC-{proposal.number}"[:60])
    if monthly > 0:
        start = monthly_start or first_due
        rec = RecurringTitle.all_objects.create(
            account_id=proposal.account_id, store=proposal.store, kind="receivable",
            description=f"{plan} - {proposal.customer.name}"[:255], customer=proposal.customer, amount=monthly,
            start_date=start, frequency="monthly", due_day=due_day or start.day, proposal=proposal, created_by=user,
            affiliate=proposal.affiliate if proposal.affiliate_id else affiliates.recurring_affiliate(proposal.customer),
            notes=f"Do orçamento {proposal.number} aceito por {proposal.accepted_name}.")
        recurring.generate_one(rec, user=user)
    proposal.billed_at, proposal.billed_by = timezone.now(), user
    proposal.save(update_fields=["billed_at", "billed_by", "updated_at"])
    parts = [f"título de R$ {once:.2f} em {installments}x" if title else "",
             f"mensalidade de R$ {monthly:.2f}" if rec else ""]
    record_audit(action=AuditLog.Action.UPDATED, instance=proposal, actor=user,
                 reason="Cobranças geradas: " + " e ".join(p for p in parts if p).replace(".", ","))
    return {"title": str(title.pk) if title else None, "recurring": str(rec.pk) if rec else None}


def billing_rows(proposal):
    """As cobranças que o orçamento gerou (para o painel)."""
    titles = [{"id": str(t.pk), "description": t.description, "total": str(t.total), "status": t.status}
              for t in proposal.titles.filter(deleted_at__isnull=True)]
    recs = [{"id": str(r.pk), "description": r.description, "amount": str(r.amount), "is_active": r.is_active}
            for r in proposal.recurring_titles.filter(deleted_at__isnull=True)]
    return {"titles": titles, "recurring": recs}


def assign_number(proposal):
    if proposal.number is None:
        proposal.number = numbering.next_number(proposal.store, "proposal")
        proposal.save(update_fields=["number"])
    return proposal
