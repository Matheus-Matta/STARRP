"""Afiliados: de quem é a venda, quanto ele ganha, quando libera e como se paga (ver models/affiliates.py).

De quem é a venda (na conclusão, `sale_completed`), nesta ordem:
1. o afiliado gravado na venda — escolhido pela loja, pelo código digitado no PDV ou vindo do orçamento;
2. o afiliado que indicou o cliente (`Customer.affiliate`), se ainda está no prazo dele (`customer_days`).
Venda com afiliado e cliente sem indicação: o cliente passa a ser indicado dele (as próximas compras também contam).

Mensalidade e orçamento: a comissão nasce na BAIXA da parcela (`installment_settled`), sobre o principal recebido
(sem juros e multa): recorrência com afiliado → % de mensalidade (pelas `recurring_months` primeiras); título do
orçamento aceito → % de venda. Título que nasceu de venda fica de fora (a venda já gerou a dela).

Tudo nasce "a liberar" até `available_on` = hoje + garantia (`hold_days`). O que ainda não foi pago e é desfeito
(venda cancelada, baixa desfeita) se cancela; o já pago vira linha negativa, descontada no próximo pagamento.
Devolução parcial gera a linha negativa proporcional na mesma data de liberação (no prazo, as duas se anulam).
"""
import re
import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.models import Affiliate, AffiliateCommission, Customer, RecurringTitle, Role, Sale, UserProfile
from starrp.services.access_catalog import AFFILIATE_ROLE

MODULE = "affiliates"
ZERO = Decimal("0")
CODE = re.compile(r"[^A-Z0-9]")
Status = AffiliateCommission.Status
Kind = AffiliateCommission.Kind


def cents(value):
    return Decimal(value).quantize(Decimal("0.01"))


def normalize_code(value):
    return CODE.sub("", str(value or "").upper())[:20]


def _active(affiliate):
    return affiliate is not None and affiliate.is_active and affiliate.deleted_at is None


def _on(account):
    return account is not None and account.has_module(MODULE)


def by_code(account_id, code):
    code = normalize_code(code)
    if not code:
        return None
    found = Affiliate.all_objects.filter(account_id=account_id, code=code, deleted_at__isnull=True).first()
    return found if _active(found) else None


# ── O login do afiliado ────────────────────────────────────────────────────────────────────────────────────────

def is_affiliate_user(user):
    """O login é de afiliado (perfil de acesso principal `affiliate`)? Só esse login é limitado ao que é dele:
    alguém da equipe que também indica clientes continua com o acesso do cargo dele."""
    profile = getattr(user, "profile", None) if getattr(user, "is_authenticated", False) else None
    return profile is not None and profile.role.code == AFFILIATE_ROLE


def portal_affiliate(user):
    """O afiliado do login (ativo). Login de afiliado sem cadastro ativo = nenhum (e nada aparece)."""
    if not is_affiliate_user(user):
        return None
    found = Affiliate.all_objects.filter(user=user, deleted_at__isnull=True).first()
    return found if _active(found) else None


def _affiliate_role(account):
    """O perfil fixo Afiliado da conta. Conta que ainda não passou pelo `sync_permissions` depois do módulo
    (banco local, deploy sem o comando) ganha o perfil e as permissões dele aqui, em vez de quebrar o cadastro."""
    role = Role.all_objects.filter(account=account, code=AFFILIATE_ROLE, deleted_at__isnull=True).first()
    if role is None:
        from starrp.services.provisioning import ensure_system_roles, sync_permissions

        sync_permissions()
        role = ensure_system_roles(account)[AFFILIATE_ROLE]
    return role


@transaction.atomic
def set_login(affiliate, *, username, password, by):
    """Cria (ou troca a senha d)o login do afiliado: perfil fixo Afiliado, só a filial dele."""
    User = get_user_model()
    username = str(username or "").strip()
    if affiliate.user_id:
        user = affiliate.user
        if username and username != user.username:
            if User.objects.filter(username=username).exclude(pk=user.pk).exists():
                raise BusinessError("Nome de usuário já em uso.", code="username_taken")
            user.username = username
    else:
        if not username:
            raise BusinessError("Informe o usuário do login.", code="username_required")
        if User.objects.filter(username=username).exists():
            raise BusinessError("Nome de usuário já em uso.", code="username_taken")
        if not password:
            raise BusinessError("Informe a senha inicial.", code="password_required")
        user = User(username=username)
    if password:
        try:
            validate_password(password, user=user)
        except DjangoValidationError as error:
            raise BusinessError(" ".join(error.messages), code="password_invalid") from error
        user.set_password(password)
    user.email = affiliate.email or user.email
    user.first_name = affiliate.name[:150]
    user.is_active = affiliate.is_active
    user.save()
    role = _affiliate_role(affiliate.account)
    profile = UserProfile.all_objects.filter(user=user).first()
    if profile is None:  # conta como usuário do plano, como qualquer login (o sinal de criação confere o limite)
        profile = UserProfile.all_objects.create(account_id=affiliate.account_id, user=user, role=role,
                                                 default_store=affiliate.store, created_by=by)
    elif profile.account_id != affiliate.account_id or profile.role.code != AFFILIATE_ROLE:
        raise BusinessError("Este usuário já é da equipe: use outro nome de usuário.", code="username_taken")
    profile.role, profile.default_store, profile.all_stores = role, affiliate.store, False
    profile.is_active, profile.updated_by = affiliate.is_active, by
    if password:
        profile.sessions_revoked_at = timezone.now()  # senha nova: os tokens de antes param de valer
    profile.save()
    profile.stores.set([affiliate.store])
    profile.extra_roles.clear()
    profile.extra_permissions.clear()
    if not affiliate.user_id:
        affiliate.user = user
        affiliate.save(update_fields=["user", "updated_at"])
    return user


def sync_login(affiliate):
    """Desativou o afiliado (ou trocou a filial): o login acompanha."""
    if not affiliate.user_id:
        return
    user = affiliate.user
    if user.is_active != affiliate.is_active:
        user.is_active = affiliate.is_active
        user.save(update_fields=["is_active"])
    profile = UserProfile.all_objects.filter(user=user, role__code=AFFILIATE_ROLE).first()
    if profile is not None:
        profile.is_active, profile.default_store = affiliate.is_active, affiliate.store
        if not affiliate.is_active:
            profile.sessions_revoked_at = timezone.now()
        profile.save()
        profile.stores.set([affiliate.store])


# ── Venda ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _in_window(affiliate, since, day):
    return not affiliate.customer_days or since is None or (day - since).days <= affiliate.customer_days


def attribute(sale, day=None):
    """De quem é a venda: o da venda; senão o que indicou o cliente, no prazo."""
    day = day or timezone.localdate()
    if sale.affiliate_id:
        return sale.affiliate if _active(sale.affiliate) else None
    customer = sale.customer
    if customer is not None and customer.affiliate_id and _active(customer.affiliate):
        if _in_window(customer.affiliate, customer.affiliated_at, day):
            return customer.affiliate
    return None


def _row(affiliate, *, store_id, kind, description, base, rate, available_on, **links):
    amount = cents(base * rate / 100)
    if not amount:
        return None
    return AffiliateCommission.all_objects.create(
        account_id=affiliate.account_id, store_id=store_id, affiliate=affiliate, kind=kind, description=description[:255],
        base_amount=cents(base), rate=rate, amount=amount, available_on=available_on, **links)


def sale_completed(sale):
    from starrp.models import SaleItem
    from starrp.services.sales import net_total

    if not _on(sale.account):
        return None
    today = timezone.localdate()
    affiliate = attribute(sale, today)
    if affiliate is None:
        return None
    customer = sale.customer
    if customer is not None and not customer.affiliate_id:
        Customer.all_objects.filter(pk=customer.pk).update(affiliate=affiliate, affiliated_at=today)
    if sale.affiliate_id != affiliate.pk:  # veio pelo cliente: a venda mostra de quem ficou
        Sale.all_objects.filter(pk=sale.pk).update(affiliate=affiliate)
        sale.affiliate = affiliate
    if AffiliateCommission.all_objects.filter(sale=sale, kind=Kind.SALE, sale_return__isnull=True,
                                              reversal_of__isnull=True).exists():
        return None
    base = sum((net_total(i, i.quantity) for i in sale.items.filter(status=SaleItem.Status.ACTIVE)), ZERO)
    return _row(affiliate, store_id=sale.store_id, kind=Kind.SALE, description=f"Venda {sale.number}", base=base,
                rate=affiliate.sale_percent, available_on=today + timedelta(days=affiliate.hold_days), sale=sale,
                customer=customer)


def _undo(rows, today):
    """A não paga se cancela; a paga vira linha negativa a descontar no próximo pagamento."""
    for row in rows:
        if row.status == Status.PENDING:
            row.status = Status.CANCELLED
            row.save(update_fields=["status", "updated_at"])
        elif row.status == Status.PAID and not row.reversals.exists():
            AffiliateCommission.all_objects.create(
                account_id=row.account_id, store_id=row.store_id, affiliate=row.affiliate, kind=row.kind,
                description=f"Estorno: {row.description}"[:255], customer=row.customer, sale=row.sale,
                settlement=row.settlement, reversal_of=row, base_amount=-row.base_amount, rate=row.rate,
                amount=-row.amount, available_on=today)


def sale_cancelled(sale):
    rows = AffiliateCommission.all_objects.select_for_update().filter(
        sale=sale, reversal_of__isnull=True, amount__gt=0).exclude(status=Status.CANCELLED)
    _undo(list(rows), timezone.localdate())


def sale_returned(sale_return, rows):
    """Devolução: a parte devolvida sai da comissão (linha negativa, liberada junto com a original)."""
    from starrp.services.sales import net_total

    original = AffiliateCommission.all_objects.filter(
        sale_id=sale_return.sale_id, kind=Kind.SALE, sale_return__isnull=True, reversal_of__isnull=True,
    ).exclude(status=Status.CANCELLED).select_related("affiliate").first()
    if original is None:
        return None
    base = sum((net_total(r.sale_item, r.quantity) for r in rows), ZERO)
    amount = min(cents(base * original.rate / 100), original.amount)
    if amount <= 0:
        return None
    return AffiliateCommission.all_objects.create(
        account_id=original.account_id, store_id=original.store_id, affiliate=original.affiliate, kind=Kind.SALE,
        description=f"Devolução: {original.description}"[:255], customer=original.customer, sale=original.sale,
        sale_return=sale_return, base_amount=-cents(base), rate=original.rate, amount=-amount,
        available_on=max(original.available_on, timezone.localdate()))


# ── Mensalidade e orçamento (na baixa) ────────────────────────────────────────────────────────────────────────

def installment_settled(settlement):
    """Baixa de parcela a receber: a comissão da mensalidade ou do orçamento do afiliado."""
    part = settlement.installment
    title = part.title
    if title.kind != "receivable" or title.sale_id or not _on(title.account):
        return None
    base = settlement.amount - settlement.interest - settlement.fine
    if base <= 0:
        return None
    rec = title.recurring
    if rec is not None and rec.affiliate_id and _active(rec.affiliate):
        affiliate, kind, rate = rec.affiliate, Kind.RECURRING, rec.affiliate.recurring_percent
        if affiliate.recurring_months and title.recurring_period and rec.titles.filter(
                recurring_period__lt=title.recurring_period, deleted_at__isnull=True).count() >= affiliate.recurring_months:
            return None  # passou das N primeiras mensalidades
    elif title.proposal_id and title.proposal.affiliate_id and _active(title.proposal.affiliate):
        affiliate, kind, rate = title.proposal.affiliate, Kind.PROPOSAL, title.proposal.affiliate.sale_percent
    else:
        return None
    today = timezone.localdate()
    return _row(affiliate, store_id=title.store_id, kind=kind, description=f"{title.description} ({part.number})",
                base=base, rate=rate, available_on=today + timedelta(days=affiliate.hold_days), settlement=settlement,
                customer=title.customer)


def installment_unsettled(part):
    rows = AffiliateCommission.all_objects.select_for_update().filter(
        settlement__installment=part, reversal_of__isnull=True, amount__gt=0).exclude(status=Status.CANCELLED)
    _undo(list(rows), timezone.localdate())


def recurring_affiliate(customer, day=None):
    """Recorrência nova para o cliente indicado: herda o afiliado dele, no prazo."""
    if customer is None or not customer.affiliate_id or not _active(customer.affiliate):
        return None
    return customer.affiliate if _in_window(customer.affiliate, customer.affiliated_at,
                                            day or timezone.localdate()) else None


# ── Pagamento e painel ─────────────────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def pay(account, affiliate, financial_account, user, *, until=None, store=None):
    from starrp.services import ledger
    from starrp.services.store_access import scope_to_allowed

    until = until or timezone.localdate()
    rows = AffiliateCommission.all_objects.select_for_update().filter(
        account=account, affiliate=affiliate, status=Status.PENDING, available_on__lte=until)
    rows = rows.filter(store=store) if store is not None else scope_to_allowed(rows)
    picked = list(rows.order_by("pk").values_list("pk", "amount"))
    total = sum((amount for _pk, amount in picked), ZERO)
    if total <= 0:
        raise BusinessError("Não há comissão liberada para pagar a este afiliado.", code="nothing_to_pay")
    tx = ledger.post(financial_account, ledger.OUT, total, category_key="commissions", user=user,
                     description=f"Comissões do afiliado {affiliate.name} até {until:%d/%m/%Y}"[:255],
                     source_key=f"affiliate_payout:{affiliate.pk}:{uuid.uuid4()}")
    ids = [pk for pk, _amount in picked]
    AffiliateCommission.all_objects.filter(pk__in=ids).update(status=Status.PAID, paid_at=timezone.now(), payout=tx)
    return {"affiliate": affiliate.name, "count": len(ids), "total": total, "transaction": str(tx.pk)}


def reopen_payout(tx):
    """Estornou o pagamento: as comissões voltam a ficar a pagar."""
    AffiliateCommission.all_objects.filter(payout=tx, status=Status.PAID).update(
        status=Status.PENDING, paid_at=None, payout=None)


def summary(affiliate, today=None):
    today = today or timezone.localdate()
    rows = AffiliateCommission.all_objects.filter(affiliate=affiliate, deleted_at__isnull=True)
    pending = rows.filter(status=Status.PENDING)
    month = rows.exclude(status=Status.CANCELLED).filter(created_at__date__gte=today.replace(day=1))

    def total(qs):
        return qs.aggregate(t=Sum("amount"))["t"] or ZERO

    sales = Sale.all_objects.filter(affiliate=affiliate, status=Sale.Status.COMPLETED, deleted_at__isnull=True)
    month_sales = sales.filter(completed_at__date__gte=today.replace(day=1)).aggregate(n=Count("pk"), t=Sum("total"))
    payouts = (rows.filter(status=Status.PAID, payout__isnull=False).values("payout", "payout__date")
               .annotate(total=Sum("amount"), count=Count("pk")).order_by("-payout__date")[:12])
    return {
        "affiliate": {"id": str(affiliate.pk), "name": affiliate.name, "code": affiliate.code,
                      "sale_percent": affiliate.sale_percent, "recurring_percent": affiliate.recurring_percent,
                      "recurring_months": affiliate.recurring_months, "customer_days": affiliate.customer_days,
                      "hold_days": affiliate.hold_days},
        "to_release": total(pending.filter(available_on__gt=today)),
        "available": total(pending.filter(available_on__lte=today)),
        "paid": total(rows.filter(status=Status.PAID)),
        "month_commission": total(month),
        "month_sales": month_sales["n"] or 0,
        "month_sales_total": month_sales["t"] or ZERO,
        "customers": Customer.all_objects.filter(affiliate=affiliate, deleted_at__isnull=True).count(),
        "active_recurring": RecurringTitle.all_objects.filter(
            affiliate=affiliate, is_active=True, deleted_at__isnull=True).count(),
        "payouts": [{"date": p["payout__date"], "total": p["total"], "count": p["count"]} for p in payouts],
    }


def status_of(row, today=None):
    """A pagar se divide em 'a liberar' (na garantia) e 'liberada'."""
    if row.status != Status.PENDING:
        return row.status
    return "available" if row.available_on <= (today or timezone.localdate()) else "holding"


STATUS_LABELS = {"holding": "A liberar", "available": "Liberada", "paid": "Paga", "cancelled": "Cancelada"}


def portal_filter(qs, affiliate):
    """Os registros do afiliado (orçamentos e clientes): só os ligados a ele."""
    return qs.filter(Q(affiliate=affiliate)) if affiliate is not None else qs.none()


# ── Pedido montado pelo afiliado (a loja recebe) ─────────────────────────────────────────────────────────────────
ORDER_MAX_ITEMS = 100
ORDER_MAX_QUANTITY = Decimal("9999")


@transaction.atomic
def place_order(affiliate, user, *, customer, items, notes="", delivery=None):
    """O afiliado monta o pedido de um cliente (da base da conta, a mesma que ele vê) e manda para a loja: vira um
    pedido guardado na filial do afiliado, que o caixa retoma no PDV, recebe e conclui (só então nasce a comissão,
    como em toda venda com afiliado — o pedido é dele, mesmo que o cliente tenha sido indicado por outro).

    `delivery`: `{"address", "table"}` = entrega no endereço DO CLIENTE pela tabela de frete da filial (o frete entra
    no total, cotado aqui). Sem ela, retirada na loja (o padrão de toda venda).

    O preço é sempre o do catálogo (`sales.add_item` sem preço nem desconto): o afiliado não dá desconto nem mexe em
    preço, e não lança pagamento. O vendedor da venda fica vazio (a loja põe, se quiser) — a comissão dele é a de
    afiliado, sem a de vendedor."""
    from starrp.models import ProductVariant
    from starrp.models.sales import SaleChannel
    from starrp.services import sales

    if customer is None or customer.account_id != affiliate.account_id or customer.deleted_at is not None:
        raise BusinessError("Escolha o cliente do pedido.", code="customer_required")
    if not items:
        raise BusinessError("Lance ao menos um produto.", code="sale_empty")
    if len(items) > ORDER_MAX_ITEMS:
        raise BusinessError(f"No máximo {ORDER_MAX_ITEMS} itens por pedido.", code="too_many_items")
    store = affiliate.store
    if not store.is_active or store.deleted_at is not None:
        raise BusinessError(f"A filial {store.name} está desativada.", code="store_inactive")
    ids = {str(row["variant"]) for row in items}
    variants = {str(v.pk): v for v in ProductVariant.all_objects.select_related("product").filter(
        account_id=affiliate.account_id, pk__in=ids, deleted_at__isnull=True)}
    sale = sales.create(store, user, channel=SaleChannel.BACKOFFICE, customer=customer)
    sale.affiliate = affiliate
    sale.save(update_fields=["affiliate", "updated_at"])
    for row in items:
        variant = variants.get(str(row["variant"]))
        if variant is None:
            raise BusinessError("Produto não encontrado.", code="product_not_found")
        quantity = Decimal(str(row["quantity"]))
        if quantity <= 0 or quantity > ORDER_MAX_QUANTITY:
            raise BusinessError(f"Quantidade inválida em {variant.display_name}.", code="quantity_invalid")
        sales.add_item(sale, variant, quantity, user)
    if delivery:
        address, table = delivery_choice(affiliate, customer, delivery.get("address"), delivery.get("table"))
        sale = sales.set_delivery(sale, user, address, table)
    note = f"Pedido do afiliado {affiliate.name} ({affiliate.code})"
    notes = str(notes or "").strip()[:500]
    return sales.park(sale, user, f"{note}: {notes}" if notes else note)


@transaction.atomic
def cancel_order(affiliate, sale, user, reason=""):
    """O afiliado desiste do pedido que ELE montou, enquanto a loja não retomou (guardado, sem pagamento)."""
    sale = Sale.all_objects.select_for_update().get(pk=sale.pk)
    if sale.affiliate_id != affiliate.pk or sale.created_by_id != user.pk:
        raise BusinessError("Este pedido não foi montado por você.", code="order_not_yours")
    if sale.status != Sale.Status.DRAFT or sale.paid_amount > 0:
        raise BusinessError("A loja já está atendendo este pedido: peça o cancelamento a ela.", code="order_in_progress")
    sale.status, sale.cancelled_at, sale.cancelled_by = Sale.Status.CANCELLED, timezone.now(), user
    sale.cancel_reason = f"Cancelado pelo afiliado: {str(reason or '').strip()[:240] or 'sem motivo informado'}"
    sale.save(update_fields=["status", "cancelled_at", "cancelled_by", "cancel_reason", "updated_at"])
    return sale


def delivery_choice(affiliate, customer, address_id, table_id):
    """O endereço (do cliente) e a tabela de frete (ativa, da conta, da filial do afiliado ou de todas)."""
    from starrp.models import CustomerAddress, FreightTable

    address = CustomerAddress.all_objects.filter(account_id=affiliate.account_id, customer=customer, pk=address_id,
                                                 deleted_at__isnull=True).first()
    if address is None:
        raise BusinessError("Escolha um endereço do cliente para a entrega.", code="address_required")
    table = FreightTable.all_objects.filter(Q(store=affiliate.store) | Q(store__isnull=True), account_id=affiliate.account_id,
                                           pk=table_id, deleted_at__isnull=True, is_active=True).first()
    if table is None:
        raise BusinessError("Escolha como entregar (tabela de frete).", code="freight_required")
    return address, table


def order_quotes(affiliate, customer, address_id):
    """As cotações de frete da filial do afiliado para um endereço do cliente (o que a tela de pedido oferece)."""
    from starrp.models import CustomerAddress
    from starrp.services import freight

    address = CustomerAddress.all_objects.filter(account_id=affiliate.account_id, customer=customer, pk=address_id,
                                                 deleted_at__isnull=True).first()
    if address is None:
        raise BusinessError("Endereço não encontrado.", code="address_required")
    try:
        return [q.as_dict() for q in freight.quotes(affiliate.account_id, affiliate.store_id, address.zip_code)]
    except freight.FreightUnavailable as error:
        raise BusinessError(str(error), code="freight_unavailable") from error
