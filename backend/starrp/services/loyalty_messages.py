"""Mensagens de fidelidade e o comprovante da compra, pelos mesmos canais das cobranças (`customer_messages`).

- `cashback_earned` e `sale_receipt`: ao concluir a venda (tarefa `starrp.sale_messages`, depois do commit);
- `cashback_expiring`: nos dias de `LoyaltyProgram.reminder_days` antes do vencimento de cada crédito;
- `winback`: uma vez, quando o cliente completa `LoyaltyProgram.winback_days` sem comprar.

No e-mail, quais vão é escolha da regra da filial (`StoreRule.email_<ação>`); no WhatsApp, da integração.
Fidelidade respeita `Customer.accepts_marketing`; o comprovante é da compra e não depende dele. A chave única de cada
envio automático impede repetir a mesma mensagem (a tarefa que roda de novo, dois workers).
"""
from datetime import timedelta

from django.db.models import Max
from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.models import Account, Customer, CustomerCredit, LoyaltyProgram, Payment, Sale, SaleItem, Store
from starrp.services import integrations, loyalty, message_templates, wallet
from starrp.services.customer_messages import _channel_of, _messaging, dispatch, does, email_rule, money
from starrp.services.integrations import rules as integration_rules
from starrp.services.integrations.starchats import phone_number
from starrp.services.message_templates import CASHBACK_EARNED, CASHBACK_EXPIRING, SALE_RECEIPT, WINBACK

NO_EXPIRY = "sem vencimento"


def _day(value):
    return f"{value:%d/%m/%Y}" if value else NO_EXPIRY


def _quantity(value):
    return f"{value.normalize():f}".replace(".", ",")


def _customer(customer, store):
    full = (customer.name if customer else "").strip()
    return {"cliente": full.split(" ")[0] if full else "cliente", "cliente_nome": full, "loja": store.name}


def _balances(customer):
    return {"saldo": money(max(wallet.credit_balance(customer), 0)), "saldo_pontos": str(max(wallet.points_balance(customer), 0))}


def sale_values(sale):
    """As variáveis de uma venda concluída."""
    items = sale.items.filter(status=SaleItem.Status.ACTIVE, deleted_at__isnull=True)
    payments = sale.payments.filter(status=Payment.Status.APPROVED, deleted_at__isnull=True).select_related("method")
    cashback, points = loyalty.earned(sale)
    won = [text for text, value in ((f"{money(cashback)} de cashback", cashback), (f"{points} pontos", points)) if value > 0]
    first = sale.cashbacks.filter(amount__gt=0).order_by("created_at").first() or sale.loyalty_points.filter(
        amount__gt=0).order_by("created_at").first()
    values = {
        **_customer(sale.customer, sale.store), "numero": str(sale.number), "valor": money(sale.total),
        "data": f"{timezone.localtime(sale.completed_at or sale.created_at):%d/%m/%Y %H:%M}",
        "itens": "\n".join(f"{_quantity(i.quantity)}x {i.description}: {money(i.total)}" for i in items),
        "pagamento": ", ".join(f"{p.method.name}{f' {p.installments}x' if p.installments > 1 else ''}" for p in payments),
        "cashback": money(cashback), "pontos": str(points), "ganhou": " e ".join(won) or "-",
        "validade": _day(first.expires_at if first else None), "saldo": money(0), "saldo_pontos": "0",
    }
    if sale.customer_id:
        values.update(_balances(sale.customer))
    until = f", válido até {values['validade']}" if first and first.expires_at else ""
    values["fidelidade"] = (f"Você ganhou {values['ganhou']}{until}. Saldo de crédito: {values['saldo']}." if won else "")
    return values


def _allowed(integration, purpose, customer, store_id, amount=None):
    by_store = email_rule(integration, purpose, store_id, customer.account_id)
    if by_store is not None:
        return by_store
    ctx = integration_rules.customer_context(customer, store_id, amount)
    return integrations.handler(integration).allows(purpose, ctx)


def sale_completed(sale_id):
    """A venda foi concluída: o cashback ganho e o comprovante, por cada integração com a ação ligada."""
    sale = (Sale.all_objects.select_related("customer", "store").filter(pk=sale_id, status=Sale.Status.COMPLETED,
                                                                       customer__isnull=False).first())
    if sale is None:
        return 0
    channels = _messaging(sale.account_id)
    if not channels:
        return 0
    cashback, points = loyalty.earned(sale)
    won = (cashback > 0 or points > 0) and sale.customer.accepts_marketing
    values, sent = sale_values(sale), 0
    for integration in channels:
        for purpose in (*((CASHBACK_EARNED,) if won else ()), SALE_RECEIPT):
            if _allowed(integration, purpose, sale.customer, sale.store_id, sale.total):
                sent += bool(dispatch(integration, purpose, values, customer=sale.customer, store_id=sale.store_id,
                                      sale=sale, key=f"{purpose}:{sale.pk}"))
    return sent


def receipt(sale):
    """O comprovante pronto para o botão "Enviar comprovante": o texto, o telefone (wa.me) e as integrações ligadas."""
    _check_receipt(sale)
    _subject, text, _html = message_templates.render(sale.account, SALE_RECEIPT, sale_values(sale))
    customer = sale.customer
    return {"text": text, "phone": phone_number(customer.phone) if customer else "",
            "email": customer.email if customer else "",
            "channels": [{"id": str(row.pk), "name": row.name, "channel": _channel_of(row)}
                         for row in _messaging(sale.account_id)]}


def send_receipt(sale, user, integration_pk=None):
    """Manda agora o comprovante pelas integrações de mensagem (ou pela escolhida)."""
    _check_receipt(sale)
    if sale.customer is None:
        raise BusinessError("Identifique o cliente na venda para mandar o comprovante.", code="message_customer")
    rows = _messaging(sale.account_id, integration_pk)
    if not rows:
        raise BusinessError("Canal de mensagem não encontrado.", code="message_integration")
    values = sale_values(sale)
    return [dispatch(row, SALE_RECEIPT, values, customer=sale.customer, store_id=sale.store_id, sale=sale, user=user)
            for row in rows]


def _check_receipt(sale):
    if sale.status != Sale.Status.COMPLETED:
        raise BusinessError("Só a venda concluída tem comprovante.", code="sale_not_completed")


# ── Todo dia ───────────────────────────────────────────────────────────────

def daily(today=None):
    """Os lembretes de crédito a vencer e os convites para voltar do dia, em todas as contas."""
    today = today or timezone.localdate()
    sent = 0
    for account in Account.objects.filter(status=Account.Status.ACTIVE):
        rules = loyalty.existing(account.pk)
        if rules is None:
            continue
        for channel in _messaging(account):
            if does(channel, CASHBACK_EXPIRING):
                sent += _remind_expiring(channel, rules, today)
            if does(channel, WINBACK):
                sent += _win_back(channel, rules, today)
    return sent


def _stores(account_id, customer_ids):
    """{cliente: filial da última compra}; quem nunca comprou fica com a filial mais antiga da conta."""
    fallback = Store.all_objects.filter(account_id=account_id, deleted_at__isnull=True).order_by("created_at").first()
    found = {}
    for sale in (Sale.all_objects.filter(account_id=account_id, customer_id__in=customer_ids, status=Sale.Status.COMPLETED,
                                         deleted_at__isnull=True).select_related("store").order_by("completed_at")):
        found[sale.customer_id] = sale.store
    return lambda pk: found.get(pk) or fallback


def _reachable(account_id, ids):
    return list(Customer.all_objects.filter(account_id=account_id, pk__in=ids, deleted_at__isnull=True, is_active=True,
                                            accepts_marketing=True))


def _remind_expiring(integration, rules, today):
    days = {today + timedelta(days=int(d)): int(d) for d in rules.reminder_days or []}
    if not days:
        return 0
    ids = set(CustomerCredit.all_objects.filter(account_id=integration.account_id, expires_at__in=list(days), amount__gt=0,
                                                deleted_at__isnull=True).values_list("customer_id", flat=True))
    customers = _reachable(integration.account_id, ids)
    store_of, sent = _stores(integration.account_id, [c.pk for c in customers]), 0
    for customer in customers:
        store = store_of(customer.pk)
        for day, value in wallet.expiring(CustomerCredit, customer.pk):
            if day not in days or store is None or not _allowed(integration, CASHBACK_EXPIRING, customer, store.pk):
                continue
            values = {**_customer(customer, store), **_balances(customer), "valor": money(value), "validade": _day(day),
                      "dias": str(days[day])}
            sent += bool(dispatch(integration, CASHBACK_EXPIRING, values, customer=customer, store_id=store.pk,
                                  key=f"{CASHBACK_EXPIRING}:{customer.pk}:{day:%Y-%m-%d}:{days[day]}"))
    return sent


def _win_back(integration, rules: LoyaltyProgram, today):
    last_day = today - timedelta(days=rules.winback_days)
    rows = (Sale.all_objects.filter(account_id=integration.account_id, status=Sale.Status.COMPLETED,
                                    customer__isnull=False, deleted_at__isnull=True)
            .order_by().values("customer_id").annotate(last=Max("completed_at")).filter(last__date=last_day))
    ids = [row["customer_id"] for row in rows]
    customers = _reachable(integration.account_id, ids)
    store_of, sent = _stores(integration.account_id, [c.pk for c in customers]), 0
    for customer in customers:
        store = store_of(customer.pk)
        if not _allowed(integration, WINBACK, customer, store.pk):
            continue
        values = {**_customer(customer, store), **_balances(customer), "dias": str(rules.winback_days),
                  "ultima_compra": _day(last_day)}
        sent += bool(dispatch(integration, WINBACK, values, customer=customer, store_id=store.pk,
                              key=f"{WINBACK}:{customer.pk}:{last_day:%Y-%m-%d}"))
    return sent
