"""Saldo com validade: a carteira de crédito (`CustomerCredit`) e os pontos (`CustomerPoints`) do cliente.

O saldo nunca é um campo: sai das linhas do extrato, pela MESMA conta nos dois. Cada linha positiva é um lote com (ou
sem) validade; cada uso consome primeiro o lote que vence antes, entre os que ainda valiam no dia do uso, e o que sobra
de um lote vencido sai do saldo. O estorno de uma compra (venda cancelada ou devolvida) tira do lote daquela compra.

`record_expirations` escreve no extrato a linha "Expirou" do que venceu: é só o registro, a conta do saldo não a usa.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from starrp.models import Customer, CustomerCredit, CustomerPoints

EXPIRATION = "expiration"  # o mesmo valor em CustomerCredit.Kind e CustomerPoints.Kind
EARNED = (CustomerCredit.Kind.CASHBACK, CustomerPoints.Kind.EARN)
#: Depois disto o vencido já foi registrado: a varredura diária não olha para trás para sempre.
LOOK_BACK_DAYS = 60


@dataclass
class Lot:
    expires: date | None
    left: Decimal | int
    sale_id: object = None


def lots(rows):
    """(lotes com o que sobrou de cada um, quanto foi usado além do que havia). `rows`: o extrato, do mais antigo ao
    mais novo."""
    out, debt = [], 0
    for row in rows:
        if row.kind == EXPIRATION:
            continue
        if row.amount >= 0:
            out.append(Lot(row.expires_at, row.amount, row.sale_id))
            continue
        left, day = -row.amount, timezone.localdate(row.created_at)
        own = [x for x in out if row.kind in EARNED and row.sale_id and x.sale_id == row.sale_id]
        others = sorted((x for x in out if x not in own and (x.expires is None or x.expires >= day)),
                        key=lambda x: (x.expires is None, x.expires or day))
        for lot in [*own, *others]:
            used = min(left, lot.left)
            lot.left -= used
            left -= used
        debt += left
    return out, debt


def _rows(model, customer_ids):
    return (model.all_objects.filter(customer_id__in=customer_ids, deleted_at__isnull=True)
            .only("customer_id", "kind", "amount", "sale_id", "expires_at", "created_at").order_by("created_at", "pk"))


def _by_customer(model, customer_ids):
    grouped = {pk: [] for pk in customer_ids}
    for row in _rows(model, customer_ids):
        grouped[row.customer_id].append(row)
    return grouped


def _total(rows, today):
    found, debt = lots(rows)
    return sum(x.left for x in found if x.expires is None or x.expires >= today) - debt


def balances(model, customer_ids):
    """{id do cliente: saldo} de vários clientes numa consulta só (listas, PDV)."""
    today = timezone.localdate()
    return {pk: _total(rows, today) for pk, rows in _by_customer(model, list(customer_ids)).items()}


def credit_balances(customer_ids):
    return {pk: Decimal(value).quantize(Decimal("0.01")) for pk, value in balances(CustomerCredit, customer_ids).items()}


def credit_balance(customer):
    """Saldo da carteira (vale-troca, crédito concedido e cashback). O vencido não vale (M-06)."""
    return credit_balances([customer.pk])[customer.pk]


def points_balance(customer):
    return int(balances(CustomerPoints, [customer.pk])[customer.pk])


def expiring(model, customer_id, rows=None):
    """[(vencimento, quanto ainda sobra)] dos lotes que vencem, do mais próximo ao mais distante. O total nunca passa
    do saldo (quem usou além do que tinha não é avisado de um crédito que já gastou)."""
    today = timezone.localdate()
    rows = _by_customer(model, [customer_id])[customer_id] if rows is None else rows
    found, _debt = lots(rows)
    room, by_day = max(_total(rows, today), 0), {}
    for lot in found:
        if lot.expires is not None and lot.expires >= today and lot.left > 0:
            by_day[lot.expires] = by_day.get(lot.expires, 0) + lot.left
    out = []
    for day in sorted(by_day):
        value = min(by_day[day], room)
        if value > 0:
            out.append((day, value))
            room -= value
    return out


@transaction.atomic
def record_expirations(model, customer):
    """Escreve no extrato o que venceu e ainda não estava escrito (ou devolve, se o uso daquele crédito foi desfeito)."""
    customer = Customer.all_objects.select_for_update().get(pk=customer.pk)
    rows = _by_customer(model, [customer.pk])[customer.pk]
    today = timezone.localdate()
    found, _debt = lots(rows)
    expired = sum(x.left for x in found if x.expires is not None and x.expires < today)
    missing = expired + sum(r.amount for r in rows if r.kind == EXPIRATION)
    if not missing:
        return 0
    model.all_objects.create(account_id=customer.account_id, customer=customer, kind=EXPIRATION, amount=-missing,
                             notes="Validade vencida" if missing > 0 else "Vencimento corrigido: o uso foi desfeito")
    return missing


def expire_all(today=None):
    """Tarefa diária: o que venceu vira uma linha "Expirou" no extrato de cada cliente."""
    today = today or timezone.localdate()
    done = 0
    for model in (CustomerCredit, CustomerPoints):
        ids = (model.all_objects.filter(expires_at__lt=today, expires_at__gte=today - timedelta(days=LOOK_BACK_DAYS),
                                        amount__gt=0, deleted_at__isnull=True)
               .order_by().values_list("customer_id", flat=True).distinct())
        for customer in Customer.all_objects.filter(pk__in=list(ids)):
            done += bool(record_expirations(model, customer))
    return done
