"""Financeiro: títulos a pagar/receber, parcelas e baixas.

Status de título e parcela são DERIVADOS do pago; só este módulo os grava.

Crédito de cliente/fornecedor: o que ele pagou além do devido (baixa acima do saldo, ou um
lançamento avulso com a parte) fica como crédito; a baixa seguinte pode usá-lo (`use_credit`),
sem dinheiro novo em conta nenhuma. `party_credit` diz quanto há.
"""
import calendar
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Min, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from starrp.core.errors import BusinessError, StateConflict
from starrp.models import (
    FinancialTitle, FinancialTransaction, Installment, InstallmentCharge, InstallmentSettlement, PaymentMethod, TitleStatus,
)

ZERO = Decimal("0")

CENTS = Decimal("0.01")

#: O saldo da parcela no banco: a MESMA conta de `Installment.balance` (juros, multa e desconto entram, R5-11).
OPEN_BALANCE = ExpressionWrapper(F("amount") + F("interest") + F("fine") - F("discount") - F("paid_amount"),
                                 output_field=DecimalField(max_digits=18, decimal_places=2))


def add_months(day, months):
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def due_dates(start, *, frequency="monthly", due_day=None, due_weekday=None):
    """Vencimentos a partir de `start` (inclusive), sem fim: todo mês no `due_day` (31 = último dia;
    vazio = o dia de `start`), toda semana no `due_weekday` (vazio = o de `start`) ou todo dia.
    Passa de um ano para o outro sozinho (10/11, 10/12, 10/01...)."""
    if frequency == "daily":
        day = start
        while True:
            yield day
            day += timedelta(days=1)
    if frequency == "weekly":
        weekday = start.weekday() if due_weekday is None else int(due_weekday)
        day = start + timedelta(days=(weekday - start.weekday()) % 7)
        while True:
            yield day
            day += timedelta(days=7)
    wanted = int(due_day or start.day)
    month = start.replace(day=1)
    while True:
        day = month.replace(day=min(wanted, calendar.monthrange(month.year, month.month)[1]))
        if day >= start:
            yield day
        month = add_months(month, 1)


def late_charges(part, on=None):
    """Multa (uma vez) e juros (% ao mês ÷ 30 por dia de atraso, sobre o principal em aberto) de uma
    parcela vencida, pelos percentuais do título. O que já foi lançado na parcela não se repete."""
    on = on or timezone.localdate()
    title = part.title
    open_principal = max(part.amount - part.discount - (part.paid_amount - part.interest - part.fine), ZERO)
    late = (on - part.due_date).days
    if late <= 0 or open_principal <= 0 or part.status in (TitleStatus.PAID, TitleStatus.CANCELLED):
        return {"days_late": max(late, 0), "fine": ZERO, "interest": ZERO}
    fine = ZERO if part.fine > 0 else (open_principal * title.fine_percent / 100).quantize(CENTS)
    interest = (open_principal * title.interest_percent / 100 / 30 * late).quantize(CENTS) - part.interest
    return {"days_late": late, "fine": fine, "interest": max(interest, ZERO)}


def split(total, count):
    """Parcelas que somam exatamente o total (o centavo que sobra vai na 1ª)."""
    base = (Decimal(total) / count).quantize(CENTS, rounding=ROUND_DOWN)  # p/ cima, R$ 0,15 em 10x dava parcela negativa
    parts = [base] * count
    parts[0] += Decimal(total) - base * count
    return parts


MAX_INSTALLMENTS = 420  # 35 anos por mês


def check_plan(plan, total, fixed=ZERO):
    """Parcelas editadas à mão: [{"due_date", "amount", "discount"}]. Somadas às que já têm baixa (`fixed`) fecham o
    total do título; o desconto da parcela não passa do valor dela. Devolve o plano normalizado."""
    rows = []
    for index, item in enumerate(plan, start=1):
        amount = Decimal(str(item.get("amount") or 0)).quantize(CENTS)
        discount = Decimal(str(item.get("discount") or 0)).quantize(CENTS)
        if not item.get("due_date"):
            raise BusinessError(f"Parcela {index}: informe o vencimento.", code="plan_due_required")
        if amount <= 0:
            raise BusinessError(f"Parcela {index}: o valor precisa ser maior que zero.", code="plan_amount")
        if discount < 0 or discount >= amount:
            raise BusinessError(f"Parcela {index}: o desconto precisa ser menor que o valor da parcela.",
                                code="plan_discount")
        rows.append({"id": item.get("id"), "due_date": item["due_date"], "amount": amount, "discount": discount})
    if not rows and fixed <= 0:
        raise BusinessError("O título precisa de pelo menos uma parcela.", code="plan_empty")
    if len(rows) > MAX_INSTALLMENTS:
        raise BusinessError(f"No máximo {MAX_INSTALLMENTS} parcelas.", code="plan_too_long")
    planned = sum((r["amount"] for r in rows), ZERO) + fixed
    if planned != Decimal(total).quantize(CENTS):
        raise BusinessError(f"As parcelas somam {planned:.2f}, mas o título é de {Decimal(total):.2f}.",
                            code="plan_total_mismatch")
    return rows


@transaction.atomic
def create_title(*, store, kind, description, total, installments=1, first_due=None, interval_days=None,
                 customer=None, supplier=None, user=None, category_key=None, issue_date=None, frequency=None,
                 due_day=None, due_weekday=None, plan=None, **origin):
    """Título com as parcelas. Vencimentos: `interval_days` (a cada N dias, legado), ou a frequência
    (todo mês no `due_day`, toda semana no `due_weekday`, todo dia) a partir de `first_due`.
    `plan`: as parcelas já editadas (vencimento, valor e desconto de cada uma), no lugar da divisão igual."""
    today = timezone.localdate()
    if category_key and "category" not in origin:
        from starrp.services.ledger import category

        origin["category"] = category(store.account_id, category_key)
    first_due = first_due or today
    title = FinancialTitle.all_objects.create(
        account_id=store.account_id, store=store, kind=kind, description=description, total=total,
        issue_date=issue_date or today, customer=customer, supplier=supplier, created_by=user,
        frequency=frequency or "monthly", due_day=due_day, due_weekday=due_weekday, **origin,
    )
    if plan is not None:
        rows = sorted(check_plan(plan, total), key=lambda r: r["due_date"])
        for number, row in enumerate(rows, start=1):
            Installment.all_objects.create(
                account_id=store.account_id, title=title, number=number, due_date=row["due_date"], amount=row["amount"],
                discount=row["discount"], planned_discount=row["discount"], created_by=user)
        return title
    dates =due_dates(first_due, frequency=frequency, due_day=due_day, due_weekday=due_weekday) if frequency else None
    for number, amount in enumerate(split(total, installments), start=1):
        if dates is not None:
            due = next(dates)
        elif interval_days:
            due = first_due + timedelta(days=interval_days * (number - 1))
        else:
            due = add_months(first_due, number - 1)
        Installment.all_objects.create(
            account_id=store.account_id, title=title, number=number, due_date=due, amount=amount, created_by=user
        )
    return title


def receivable_from_payment(payment, user=None):
    """Crediário/boleto: o cliente deve. Cartão D+N: a adquirente deve."""
    method = payment.method
    sale = payment.sale
    if method.kind in (PaymentMethod.Kind.INSTALLMENT_PLAN, PaymentMethod.Kind.BANK_SLIP):
        if sale.customer_id is None:
            raise BusinessError("Venda a prazo exige cliente identificado.", code="customer_required")
        # O crediário da loja segue a regra da filial (1º vencimento, multa e juros); boleto não é fiado.
        own, terms, today = method.kind == PaymentMethod.Kind.INSTALLMENT_PLAN, sale.store.rule, timezone.localdate()
        first_due = (today + timedelta(days=terms.credit_first_due_days) if own and terms.credit_first_due_days
                     else add_months(today, 1))
        return create_title(
            store=sale.store, kind=FinancialTitle.Kind.RECEIVABLE, description=f"Venda {sale.number} - {method.name}",
            total=payment.amount, installments=payment.installments or 1,
            first_due=first_due, customer=sale.customer, user=user, sale=sale, payment=payment, category_key="sales",
            fine_percent=terms.credit_fine_percent if own else ZERO,
            interest_percent=terms.credit_interest_percent if own else ZERO,
        )
    if method.settlement_days:
        net = (payment.amount * (100 - payment.fee_rate) / 100).quantize(CENTS)
        return create_title(
            store=sale.store, kind=FinancialTitle.Kind.RECEIVABLE, description=f"Venda {sale.number} - {method.name}",
            total=net, installments=payment.installments or 1,
            first_due=timezone.localdate() + timedelta(days=method.settlement_days),
            interval_days=30, user=user, sale=sale, payment=payment, category_key="sales",
        )
    return None


def open_receivables(customer):
    total = Installment.all_objects.filter(
        title__customer=customer, title__kind=FinancialTitle.Kind.RECEIVABLE, deleted_at__isnull=True,
        status__in=[TitleStatus.OPEN, TitleStatus.PARTIAL],
    ).aggregate(t=Sum(OPEN_BALANCE))
    return total["t"] or Decimal("0")


def overdue_since(customer):
    """O vencimento mais antigo em aberto já passado (None = em dia)."""
    return Installment.all_objects.filter(
        title__customer=customer, title__kind=FinancialTitle.Kind.RECEIVABLE, title__deleted_at__isnull=True,
        deleted_at__isnull=True, status__in=[TitleStatus.OPEN, TitleStatus.PARTIAL], due_date__lt=timezone.localdate(),
    ).aggregate(d=Min("due_date"))["d"]


def _refresh_title(title):
    parts = list(title.installments.filter(deleted_at__isnull=True))
    if all(p.status == TitleStatus.CANCELLED for p in parts):
        title.status = TitleStatus.CANCELLED
    elif all(p.status in (TitleStatus.PAID, TitleStatus.CANCELLED) for p in parts):
        title.status = TitleStatus.PAID
    elif any(p.paid_amount > 0 for p in parts):
        title.status = TitleStatus.PARTIAL
    else:
        title.status = TitleStatus.OPEN
    title.save(update_fields=["status", "updated_at"])


def _party(title):
    return {"customer": title.customer} if title.customer_id else {"supplier": title.supplier} if title.supplier_id else None


def party_credit(*, customer=None, supplier=None):
    """Crédito da parte: o que ela pagou (cliente) ou recebeu adiantado (fornecedor) sem título,
    menos o que já foi usado em baixas. Cliente: entradas avulsas; fornecedor: saídas avulsas. Só lançamento SEM
    categoria: com categoria ele já é receita/despesa na DRE, e contar de novo quitaria outra dívida (R5-04)."""
    if customer is None and supplier is None:
        return ZERO
    if customer is not None:
        txs, kind, parts = Q(customer=customer), FinancialTransaction.Kind.IN, Q(title__customer=customer)
    else:
        txs, kind, parts = Q(supplier=supplier), FinancialTransaction.Kind.OUT, Q(title__supplier=supplier)
    moved = FinancialTransaction.all_objects.filter(txs, installment__isnull=True, category__isnull=True,
                                                       deleted_at__isnull=True).aggregate(
        given=Coalesce(Sum("amount", filter=Q(kind=kind)), ZERO),
        back=Coalesce(Sum("amount", filter=~Q(kind=kind)), ZERO))
    used = Installment.all_objects.filter(parts, deleted_at__isnull=True).aggregate(t=Coalesce(Sum("credit_used"), ZERO))["t"]
    return moved["given"] - moved["back"] - used


def party_credits(customer_ids=(), supplier_ids=()):
    """`party_credit` de várias partes de uma vez: {("c", id_cliente) | ("s", id_fornecedor): crédito}.
    Duas consultas agrupadas por tipo de parte, em vez de duas por parte (relatórios com muitas)."""
    result = {}
    for tag, ids, field, kind in (("c", customer_ids, "customer", FinancialTransaction.Kind.IN),
                                  ("s", supplier_ids, "supplier", FinancialTransaction.Kind.OUT)):
        ids = [i for i in ids if i]
        if not ids:
            continue
        credit = dict.fromkeys(ids, ZERO)
        for row in (FinancialTransaction.all_objects.filter(**{f"{field}_id__in": ids}, installment__isnull=True,
                                                             category__isnull=True, deleted_at__isnull=True)
                    .order_by().values(f"{field}_id")
                    .annotate(given=Coalesce(Sum("amount", filter=Q(kind=kind)), ZERO),
                              back=Coalesce(Sum("amount", filter=~Q(kind=kind)), ZERO))):
            credit[row[f"{field}_id"]] += row["given"] - row["back"]
        for row in (Installment.all_objects.filter(**{f"title__{field}_id__in": ids}, deleted_at__isnull=True)
                    .order_by().values(f"title__{field}_id").annotate(t=Coalesce(Sum("credit_used"), ZERO))):
            credit[row[f"title__{field}_id"]] -= row["t"]
        result.update({(tag, pk): value for pk, value in credit.items()})
    return result


@transaction.atomic
def settle(installment, financial_account, amount, user, *, interest=0, fine=0, discount=0, date=None,
           use_credit=False, allow_excess=False, excess_to_next=False):
    """Baixa da parcela.

    - `use_credit`: paga (até o saldo) com o crédito da parte; o resto, se houver, sai/entra na conta;
    - `allow_excess`: valor acima do saldo quita a parcela e o que passou vira crédito da parte
      (lançamento avulso com o cliente/fornecedor, sem categoria: não é receita nem despesa);
    - `excess_to_next`: antes de virar crédito, o que passou abate as próximas parcelas do MESMO título, na ordem do
      vencimento (3 × R$ 100, paga R$ 150 na 1ª: a 2ª fica em R$ 50). Parcela com cobrança aguardando (boleto) fica de
      fora: o boleto continuaria valendo pelo valor cheio.
    """
    part = Installment.all_objects.select_for_update().get(pk=installment.pk)
    if part.status in (TitleStatus.PAID, TitleStatus.CANCELLED):
        raise StateConflict("Parcela já quitada ou cancelada.")
    part.interest += Decimal(interest)
    part.fine += Decimal(fine)
    part.discount += Decimal(discount)
    if part.balance < 0:
        # Desconto maior que o saldo: o saldo negativo virava lançamento de valor NEGATIVO na conta.
        raise BusinessError("O desconto não pode ser maior que o saldo da parcela.", code="discount_exceeds_balance")
    title = part.title
    party = _party(title)
    amount = Decimal(amount or 0)
    paid_at = date or timezone.localdate()
    credit = ZERO
    if use_credit:
        if not party:
            raise BusinessError("Este título não tem cliente/fornecedor: não há crédito a usar.")
        # Trava a parte: duas baixas com o MESMO crédito ao mesmo tempo liam o mesmo saldo e as duas usavam.
        (party_obj,) = party.values()
        type(party_obj).all_objects.select_for_update().filter(pk=party_obj.pk).first()
        credit = min(max(party_credit(**party), ZERO), part.balance)
        if credit <= 0:
            raise BusinessError("Não há crédito disponível para esta parte.", code="no_credit")
        part.credit_used += credit
        part.paid_amount += credit
    excess = ZERO
    following = []
    if amount > part.balance:
        excess = amount - part.balance
        left = excess
        for other in _next_installments(part) if excess_to_next else ():
            if left <= 0:
                break
            following.append((other, min(left, other.balance)))
            left -= following[-1][1]
        if left > 0 and not (allow_excess and party):
            owed = part.balance + excess - left
            raise BusinessError(f"Valor deve estar entre 0,01 e {owed}.")
    if amount < 0 or (amount == 0 and credit == 0):
        raise BusinessError(f"Valor deve estar entre 0,01 e {part.balance}.")
    if amount > 0 and financial_account is None:
        raise BusinessError("Escolha a conta.")
    in_out = FinancialTransaction.Kind.IN if title.kind == FinancialTitle.Kind.RECEIVABLE else FinancialTransaction.Kind.OUT
    settled = amount - excess
    part.paid_amount += settled
    part.paid_at = paid_at
    part.status = TitleStatus.PAID if part.balance <= 0 else TitleStatus.PARTIAL
    part.save()
    settlement = InstallmentSettlement.all_objects.create(
        account_id=part.account_id, installment=part, date=paid_at, amount=settled, interest=Decimal(interest),
        fine=Decimal(fine), discount=Decimal(discount), credit=credit, created_by=user)
    if settled > 0:
        from starrp.services import affiliates

        affiliates.installment_settled(settlement)  # mensalidade/orçamento de afiliado: a comissão dele
    if settled > 0:
        FinancialTransaction.all_objects.create(
            account_id=part.account_id, financial_account=financial_account, kind=in_out,
            amount=settled, date=paid_at, description=f"Baixa: {title.description} ({part.number})",
            category=title.category, installment=part, operator=user, created_by=user,
        )
    for other, value in following:
        settle(other, financial_account, value, user, date=paid_at)
        excess -= value
    if excess > 0:
        FinancialTransaction.all_objects.create(
            account_id=part.account_id, financial_account=financial_account, kind=in_out, amount=excess, date=paid_at,
            description=f"Pago a mais (crédito): {title.description} ({part.number})"[:255], operator=user,
            created_by=user, **party,
        )
    _refresh_title(title)
    return part


def _next_installments(part):
    """As outras parcelas em aberto do título, na ordem do vencimento: primeiro as que vencem depois desta."""
    rows = (Installment.all_objects.select_for_update(of=("self",))
            .filter(title_id=part.title_id, deleted_at__isnull=True, status__in=[TitleStatus.OPEN, TitleStatus.PARTIAL])
            .exclude(pk=part.pk).exclude(pk__in=InstallmentCharge.all_objects.filter(
                installment__title_id=part.title_id, status=InstallmentCharge.Status.PENDING,
                deleted_at__isnull=True).values("installment")))
    key = (part.due_date, part.number)
    return sorted((r for r in rows if r.balance > 0), key=lambda r: ((r.due_date, r.number) < key, r.due_date, r.number))


@transaction.atomic
def unsettle(installment, user, reason):
    """Desfaz a baixa lançada por engano (R5-09): o dinheiro volta por lançamento inverso (nada se apaga), o crédito
    usado volta à parte e a parcela fica em aberto, sem os juros/multa/desconto daquela baixa. O que foi pago a
    mais continua como crédito (lançamento avulso próprio)."""
    from starrp.services import ledger

    if not str(reason or "").strip():
        raise BusinessError("Escreva o motivo de desfazer a baixa.", code="reason_required")
    part = Installment.all_objects.select_for_update().get(pk=installment.pk)
    if part.paid_amount <= 0:
        raise StateConflict("Esta parcela não tem baixa.", code="installment_not_paid")
    for tx in part.transactions.filter(reversal_of__isnull=True, reversals__isnull=True,
                                       deleted_at__isnull=True).select_related("financial_account"):
        if tx.financial_account.deleted_at is not None:
            raise StateConflict(f"A conta {tx.financial_account.name} foi excluída: o dinheiro voltaria para uma conta "
                                "que não aparece. Lance o acerto à mão.", code="account_deleted")
        ledger.reverse(tx, description=f"Baixa desfeita: {reason}", user=user)
    done = part.settlements.filter(deleted_at__isnull=True).aggregate(
        a=Sum("amount"), i=Sum("interest"), f=Sum("fine"), d=Sum("discount"), c=Sum("credit"))
    InstallmentSettlement.all_objects.create(
        account_id=part.account_id, installment=part, date=timezone.localdate(), created_by=user,
        amount=-(done["a"] or ZERO), interest=-(done["i"] or ZERO), fine=-(done["f"] or ZERO),
        discount=-(done["d"] or ZERO), credit=-(done["c"] or ZERO))
    part.paid_amount = part.credit_used = part.interest = part.fine = ZERO
    part.discount = part.planned_discount  # o desconto combinado no lançamento continua; o da baixa sai
    part.paid_at, part.status = None, TitleStatus.OPEN
    part.save()
    from starrp.services import affiliates

    affiliates.installment_unsettled(part)
    _refresh_title(part.title)
    return part


@transaction.atomic
def cancel_title(title, user):
    """Cancela um título lançado à mão, sem baixa. O de venda, nota ou recorrência segue a origem dele."""
    title = FinancialTitle.all_objects.select_for_update().get(pk=title.pk)
    if title.sale_id or title.payment_id or title.inbound_nfe_id:
        raise StateConflict("Este título veio de uma venda ou nota: cancele por lá.", code="title_from_document")
    if title.status == TitleStatus.CANCELLED:
        raise StateConflict("Título já cancelado.")
    cancel_titles(FinancialTitle.all_objects.filter(pk=title.pk), "O título tem parcela com baixa: desfaça a baixa antes.")
    title.refresh_from_db()
    return title


@transaction.atomic
def cancel_titles(titles, paid_message):
    """Cancela as parcelas dos títulos; com algo já pago/recebido, recusa (estorne no financeiro antes)."""
    for title in titles.filter(deleted_at__isnull=True).exclude(status=TitleStatus.CANCELLED):
        if title.installments.filter(paid_amount__gt=0).exists():
            raise StateConflict(paid_message, code="title_paid")
        title.installments.update(status=TitleStatus.CANCELLED)
        _refresh_title(title)


def cancel_titles_of_sale(sale):
    cancel_titles(FinancialTitle.all_objects.filter(sale=sale),
                  "A venda tem parcelas já recebidas; estorne-as no financeiro antes.")


def _origin_locked(title):
    return bool(title.sale_id or title.payment_id or title.inbound_nfe_id)


def _plan_text(parts):
    """"1) 10/12/2026 R$ 100.00 (-10.00)": o retrato das parcelas que vai para o histórico do título."""
    return "; ".join(f"{p.number}) {p.due_date:%d/%m/%Y} {p.amount:.2f}"
                     + (f" (-{p.planned_discount:.2f})" if p.planned_discount else "") for p in parts)


@transaction.atomic
def replan_installments(title, plan, user):
    """Edita as parcelas SEM baixa de um título lançado à mão: vencimento, valor e desconto de cada uma, e quantas são
    (parcela nova sem `id`; a que não vier sai). As que já têm baixa ficam como estão e entram na soma: o total do
    título não muda (R2-20). Devolve o título."""
    from starrp.core.audit import record_audit
    from starrp.models import AuditLog

    title = FinancialTitle.all_objects.select_for_update().get(pk=title.pk)
    if _origin_locked(title):
        raise StateConflict("Este título veio de uma venda ou nota: as parcelas seguem a origem.",
                            code="title_from_document")
    if title.status in (TitleStatus.CANCELLED, TitleStatus.PAID):
        raise StateConflict("Título cancelado ou quitado: as parcelas não mudam mais.", code="title_closed")
    parts = list(Installment.all_objects.select_for_update().filter(title=title, deleted_at__isnull=True)
                 .order_by("number"))
    fixed = [p for p in parts if p.paid_amount > 0 or p.status != TitleStatus.OPEN]
    editable = {str(p.pk): p for p in parts if p not in fixed}
    used = {}
    for row in plan:
        if not row.get("id"):
            continue
        key = str(row["id"])
        if key not in editable or key in used:
            raise StateConflict("Uma das parcelas já recebeu baixa ou não é deste título: recarregue a tela.",
                                code="plan_installment_locked")
        used[key] = editable[key]
    rows = check_plan(plan, title.total, fixed=sum((p.amount for p in fixed), ZERO))
    before = _plan_text(parts)
    for key, part in editable.items():
        if key not in used:
            part.delete()  # parcela que saiu do plano (sem baixa: não há dinheiro ligado a ela)
    # Números livres (os das parcelas com baixa ficam), em ordem de vencimento. Passo provisório fora da faixa para
    # o "título + número" único não bater no meio da troca.
    for offset, part in enumerate(used.values(), start=1):
        part.number = 20000 + offset
        part.save(update_fields=["number", "updated_at"])
    taken = {p.number for p in fixed}
    free = (n for n in range(1, MAX_INSTALLMENTS * 2 + 2) if n not in taken)
    for row in sorted(rows, key=lambda r: r["due_date"]):
        part = used.get(str(row["id"])) if row["id"] else None
        if part is None:
            part = Installment(account_id=title.account_id, title=title, created_by=user)
        part.number, part.due_date, part.amount = next(free), row["due_date"], row["amount"]
        part.discount = part.planned_discount = row["discount"]
        part.updated_by = user
        part.save()
    _refresh_title(title)
    after = _plan_text(Installment.all_objects.filter(title=title, deleted_at__isnull=True).order_by("number"))
    record_audit(action=AuditLog.Action.UPDATED, instance=title, actor=user, reason="Parcelas editadas",
                 changes={"fields": [{"key": "installments", "field": "Parcelas", "from": before, "to": after}]})
    return title


@transaction.atomic
def delete_cancelled_title(title, user, approval, reason):
    """Exclui um título lançado à mão, SÓ depois de cancelado e com usuário e senha de quem pode excluir no financeiro
    (pode ser a própria pessoa; a senha do caixa não vale). Exclusão lógica: título e parcelas somem das listas, e a
    auditoria guarda quem pediu, quem autorizou e o motivo."""
    from starrp.core.audit import record_audit
    from starrp.models import AuditLog
    from starrp.services.approvals import authorize_with_password

    reason = str(reason or "").strip()
    if not reason:
        raise BusinessError("Escreva o motivo da exclusão.", code="reason_required")
    title = FinancialTitle.all_objects.select_for_update().get(pk=title.pk)
    if title.status != TitleStatus.CANCELLED:
        raise StateConflict("Só um título cancelado pode ser excluído: cancele antes.", code="title_not_cancelled")
    if _origin_locked(title):
        raise StateConflict("Este título veio de uma venda ou nota: ele fica no histórico da origem.",
                            code="title_from_document")
    if title.installments.filter(deleted_at__isnull=True, paid_amount__gt=0).exists():
        raise StateConflict("O título tem parcela com baixa: desfaça a baixa antes.", code="title_paid")
    approver = authorize_with_password(user, title.account, "finance.delete", approval,
                                       message="Digite usuário e senha de quem pode excluir no financeiro.")
    title.installments.filter(deleted_at__isnull=True).update(deleted_at=timezone.now(), updated_at=timezone.now())
    title.delete()
    record_audit(action=AuditLog.Action.DELETED, instance=title, actor=user, reason=reason,
                 metadata={"approved_by": approver.pk, "approved_by_name": approver.get_full_name() or approver.username})
    return approver
