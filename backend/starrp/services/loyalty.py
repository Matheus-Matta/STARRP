"""Programa de fidelidade: quanto cada compra dá de cashback e de pontos, o estorno e a troca de pontos.

A conta de uma venda concluída, pagamento a pagamento:
- base = o valor pago naquela forma, sem a parte do frete. O que foi pago com crédito da carteira nunca gera benefício
  (senão o cashback renderia cashback);
- % do cashback = o próprio da forma de pagamento (0 = não gera) ou, sem ele, o da FAIXA do valor da compra, ou o padrão;
- compra abaixo do mínimo não gera cashback; o total respeita o teto por compra;
- pontos = base ÷ "R$ por ponto", para baixo, nas formas que pontuam.

`sync` deixa o extrato igual ao que a venda vale agora: concluiu (dá), cancelou (tira tudo), devolveu parte (tira a
proporção), trocou a forma de pagamento (recalcula). Chamar de novo não muda nada.
"""
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.models import Customer, CustomerCredit, CustomerPoints, LoyaltyProgram, Payment, PaymentMethod, Sale
from starrp.services import wallet
from starrp.services.sales import cents, header_discount

ZERO, HUNDRED = Decimal("0"), Decimal("100")
Kind = PaymentMethod.Kind


def program(account_id):
    """O programa da conta. Nasce desligado, com o crediário sem cashback: a venda ainda não foi paga."""
    found = LoyaltyProgram.all_objects.filter(account_id=account_id, deleted_at__isnull=True).first()
    if found is not None:
        return found
    later = PaymentMethod.all_objects.filter(account_id=account_id, kind=Kind.INSTALLMENT_PLAN, deleted_at__isnull=True)
    ids = [str(pk) for pk in later.values_list("pk", flat=True)]
    with transaction.atomic():
        # Duas telas abrindo juntas: a 2ª espera a conta e lê o que a 1ª criou.
        from starrp.models import Account

        Account.objects.select_for_update().get(pk=account_id)
        found = LoyaltyProgram.all_objects.filter(account_id=account_id, deleted_at__isnull=True).first()
        return found or LoyaltyProgram.all_objects.create(
            account_id=account_id, cashback_methods=dict.fromkeys(ids, "0.00"), points_skip_methods=ids)


def existing(account_id):
    """O programa só se já foi configurado (o caminho da venda não cria nada)."""
    return LoyaltyProgram.all_objects.filter(account_id=account_id, deleted_at__isnull=True).first()


def expiry(days, today=None):
    return (today or timezone.localdate()) + timedelta(days=days) if days else None


def default_credit_expiry(account_id):
    """Validade padrão do crédito de devolução e do concedido à mão."""
    found = existing(account_id)
    return expiry(found.credit_days) if found else None


def percent_for(rules, total):
    """A faixa do valor da compra: a de maior mínimo que a compra alcança; nenhuma = o % padrão."""
    reached = [t for t in rules.cashback_tiers or [] if Decimal(t["min"]) <= total]
    return Decimal(max(reached, key=lambda t: Decimal(t["min"]))["percent"]) if reached else rules.cashback_percent


def _goods(sale):
    return max(sale.subtotal - header_discount(sale), ZERO)


def _bases(sale):
    """[(id da forma de pagamento, base)] sem crédito da carteira e sem a parte do frete."""
    goods = _goods(sale)
    if sale.total <= 0 or goods <= 0:
        return []
    goods = min(goods, sale.total)  # multiplica antes de dividir: 110 × 100 ÷ 110 tem de dar 100, não 99,99…
    rows = sale.payments.filter(status=Payment.Status.APPROVED, deleted_at__isnull=True).select_related("method")
    return [(str(p.method_id), p.amount * goods / sale.total) for p in rows if p.method.kind != Kind.STORE_CREDIT]


def estimate(rules, sale):
    """(cashback, pontos) da venda como está, sem olhar devoluções."""
    cashback, points, bases = ZERO, 0, _bases(sale)
    goods = _goods(sale)
    if rules.cashback_enabled and goods >= rules.cashback_min_sale:
        base_percent = percent_for(rules, goods)
        own = rules.cashback_methods or {}
        cashback = sum((base * Decimal(own.get(method, base_percent)) / HUNDRED for method, base in bases), ZERO)
        cashback = cashback.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        if rules.cashback_max_amount > 0:
            cashback = min(cashback, rules.cashback_max_amount)
    if rules.points_enabled and rules.points_spend > 0:
        skip = set(rules.points_skip_methods or [])
        points = int(sum((base for method, base in bases if method not in skip), ZERO) / rules.points_spend)
    return cashback, points


def earned(sale):
    """(cashback, pontos) que esta venda deu, já com os estornos."""
    credit = CustomerCredit.all_objects.filter(sale=sale, kind=CustomerCredit.Kind.CASHBACK, deleted_at__isnull=True)
    points = CustomerPoints.all_objects.filter(sale=sale, kind=CustomerPoints.Kind.EARN, deleted_at__isnull=True)
    return credit.aggregate(t=Sum("amount"))["t"] or ZERO, points.aggregate(t=Sum("amount"))["t"] or 0


def _write(model, kind, sale, change, days, note):
    """A diferença vai para o extrato. A correção para cima guarda o vencimento que a compra já tinha."""
    if not change:
        return
    customer_id = sale.customer_id
    first = model.all_objects.filter(sale=sale, kind=kind, amount__gt=0, deleted_at__isnull=True).order_by("created_at").first()
    if first is not None:
        customer_id = first.customer_id  # o cliente que ganhou, mesmo que o cadastro da venda tenha mudado
    model.all_objects.create(
        account_id=sale.account_id, customer_id=customer_id, kind=kind, sale=sale, amount=change, notes=note,
        expires_at=None if change < 0 else first.expires_at if first is not None else expiry(days))
    if change < 0 and first.expires_at is not None and first.expires_at < timezone.localdate():
        wallet.record_expirations(model, first.customer)  # já tinha expirado: acerta a linha "Expirou"


def _settle(sale, cashback, points, note, rules=None):
    had_cashback, had_points = earned(sale)
    _write(CustomerCredit, CustomerCredit.Kind.CASHBACK, sale, cashback - had_cashback,
           rules.cashback_days if rules else 0, note)
    _write(CustomerPoints, CustomerPoints.Kind.EARN, sale, points - had_points, rules.points_days if rules else 0, note)


def sale_completed(sale):
    """Venda concluída com cliente: entra o cashback e os pontos, e o cliente é avisado (depois do commit)."""
    rules = existing(sale.account_id) if sale.customer_id else None
    if rules is not None:
        cashback, points = estimate(rules, sale)
        _settle(sale, cashback, points, f"Venda {sale.number}", rules)
    transaction.on_commit(lambda: _queue_messages(sale.pk))


def payment_changed(sale):
    """Trocou a forma de pagamento da venda concluída: vale o % da forma nova (só venda feita já com o programa)."""
    rules = existing(sale.account_id) if sale.customer_id else None
    if rules is None or sale.completed_at is None:
        return
    cashback, points = estimate(rules, sale)
    had_cashback, had_points = earned(sale)
    valid = lambda since: since is not None and sale.completed_at >= since  # noqa: E731
    _settle(sale, cashback if rules.cashback_enabled and valid(rules.cashback_since) else had_cashback,
            points if rules.points_enabled and valid(rules.points_since) else had_points,
            f"Venda {sale.number}: pagamento trocado", rules)


def sale_cancelled(sale):
    _settle(sale, ZERO, 0, f"Venda {sale.number} cancelada")


def sale_returned(sale_return):
    """Devolveu parte: sai a proporção do que a compra deu. `refunded_amount` da venda já inclui esta devolução."""
    sale = Sale.all_objects.get(pk=sale_return.sale_id)
    goods = _goods(sale)
    if goods <= 0:
        return
    kept = max(ZERO, min(goods, goods - sale.refunded_amount))
    first_credit = _granted(CustomerCredit, CustomerCredit.Kind.CASHBACK, sale)
    first_points = _granted(CustomerPoints, CustomerPoints.Kind.EARN, sale)
    _settle(sale, cents(first_credit * kept / goods), int(first_points * kept / goods), f"Devolução {sale_return.number}")


def _granted(model, kind, sale):
    """O que a compra deu antes de qualquer devolução (as correções por troca de pagamento contam)."""
    rows = model.all_objects.filter(sale=sale, kind=kind, deleted_at__isnull=True).exclude(notes__startswith="Devolução ")
    return rows.aggregate(t=Sum("amount"))["t"] or 0


def _queue_messages(sale_id):
    import logging

    from starrp.tasks.messaging import sale_messages

    try:
        sale_messages.delay(str(sale_id))
    except Exception:  # noqa: BLE001 — sem fila a venda vale igual
        logging.getLogger(__name__).warning("Fila indisponível: venda %s sem mensagem ao cliente", sale_id)


# ── Pontos ─────────────────────────────────────────────────────────────────

@transaction.atomic
def redeem(customer, user, points=None):
    """Troca pontos por crédito na carteira, em múltiplos de `points_block`. `points` vazio = tudo que dá."""
    rules = existing(customer.account_id)
    if rules is None or not rules.points_enabled:
        raise BusinessError("O programa de pontos está desligado.", code="points_disabled")
    customer = Customer.all_objects.select_for_update().get(pk=customer.pk)  # duas trocas ao mesmo tempo
    available = wallet.points_balance(customer)
    points = available // rules.points_block * rules.points_block if points is None else int(points)
    if points <= 0 or points % rules.points_block:
        raise BusinessError(f"A troca é de {rules.points_block} em {rules.points_block} pontos (o cliente tem {available}).",
                            code="points_block")
    if points > available:
        raise BusinessError(f"O cliente tem só {available} pontos.", code="points_insufficient")
    value = cents(rules.points_value * (points // rules.points_block))
    if value <= 0:
        raise BusinessError("Defina quanto vale a troca de pontos em Fidelidade.", code="points_value")
    CustomerPoints.all_objects.create(account_id=customer.account_id, customer=customer, kind=CustomerPoints.Kind.REDEEM,
                                      amount=-points, notes=f"Viraram R$ {value} de crédito", created_by=user)
    return CustomerCredit.all_objects.create(
        account_id=customer.account_id, customer=customer, kind=CustomerCredit.Kind.POINTS, amount=value,
        expires_at=expiry(rules.points_credit_days), notes=f"Troca de {points} pontos", created_by=user)


def summary(customer):
    """O que o PDV e a ficha do cliente mostram: saldos, o próximo vencimento e quanto os pontos valem."""
    rules = existing(customer.account_id)
    points = wallet.points_balance(customer)
    upcoming = wallet.expiring(CustomerCredit, customer.pk)
    on = bool(rules and rules.points_enabled)
    redeemable = max(points, 0) // rules.points_block * rules.points_block if on else 0
    return {
        "credit": str(wallet.credit_balance(customer)), "points": points, "points_enabled": on,
        "cashback_enabled": bool(rules and rules.cashback_enabled),
        "redeemable_points": redeemable,
        "redeemable_value": str(cents(rules.points_value * (redeemable // rules.points_block))) if on else "0.00",
        "expiring": [{"date": day, "amount": str(cents(value))} for day, value in upcoming[:5]],
    }


def of_sale(sale):
    """Para o comprovante: o que esta compra deu e o saldo do cliente."""
    if sale.customer_id is None or sale.status != Sale.Status.COMPLETED:
        return None
    rules = existing(sale.account_id)
    if rules is None or not (rules.cashback_enabled or rules.points_enabled):
        return None
    cashback, points = earned(sale)
    first = (CustomerCredit.all_objects.filter(sale=sale, kind=CustomerCredit.Kind.CASHBACK, amount__gt=0,
                                               deleted_at__isnull=True).order_by("created_at").first())
    return {"cashback": str(cents(cashback)), "cashback_expires_at": first.expires_at if first else None,
            "points": points, "credit_balance": str(wallet.credit_balance(sale.customer)),
            "points_balance": wallet.points_balance(sale.customer), "points_enabled": rules.points_enabled}
