"""Venda aberta: criar, lançar/alterar/cancelar itens, descontos, cupom e totais.

Toda escrita trava a venda (`select_for_update`) e relê o estado depois do
lock. Totais são recalculados aqui e só aqui. Pagamento e conclusão ficam em
`services.checkout`.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone

from starrp.core.errors import BusinessError, CouponRejected, StateConflict
from starrp.models import Sale, SaleChannel, SaleItem
from starrp.services import coupons, numbering, pricing
from starrp.services.approvals import authorize, authorize_discount

CENTS = Decimal("0.01")


def cents(value):
    return Decimal(value).quantize(CENTS, rounding=ROUND_HALF_UP)


def lock_open(sale):
    sale = Sale.all_objects.select_for_update().get(pk=sale.pk)
    if sale.status != Sale.Status.OPEN:
        raise StateConflict("A venda não está aberta.", code="sale_locked")
    return sale


@transaction.atomic
def park(sale, user, note=""):
    """Guarda o pedido para terminar depois (ou para o caixa cobrar).

    Só pedido com itens e SEM pagamento: dinheiro já lançado não fica "solto" num
    pedido parado — conclua a venda ou estorne o pagamento antes.
    """
    sale = lock_open(sale)
    if not sale.items.filter(status=SaleItem.Status.ACTIVE).exists():
        raise BusinessError("Pedido vazio não é guardado: lance ao menos um item.", code="sale_empty")
    if sale.paid_amount > 0:
        raise StateConflict("Este pedido já tem pagamento lançado: conclua a venda ou estorne o pagamento.",
                            code="sale_has_payment")
    sale.status, sale.parked_at, sale.parked_by = Sale.Status.DRAFT, timezone.now(), user
    if note:
        sale.notes = f"{sale.notes}\n{note}".strip()
    sale.save(update_fields=["status", "parked_at", "parked_by", "notes", "updated_at"])
    return sale


@transaction.atomic
def resume(sale, user, cash_session=None):
    """Retoma um pedido guardado: volta a ser a venda aberta de quem retomou (no turno dele)."""
    sale = Sale.all_objects.select_for_update().get(pk=sale.pk)
    if sale.status != Sale.Status.DRAFT:
        raise StateConflict("Este pedido não está guardado (já foi retomado, concluído ou cancelado).",
                            code="sale_not_draft")
    sale.status, sale.operator, sale.updated_by = Sale.Status.OPEN, user, user
    if cash_session is not None:
        sale.cash_session = cash_session
    sale.save(update_fields=["status", "operator", "cash_session", "updated_by", "updated_at"])
    return sale


@transaction.atomic
def create(store, user, *, channel=SaleChannel.POS, terminal=None, seller=None, customer=None,
           customer_document="", customer_name="", cash_session=None):
    from starrp.services import sale_addresses

    sale = Sale.all_objects.create(
        account_id=store.account_id,
        store=store,
        number=numbering.next_number(store, "sale"),
        channel=channel,
        terminal=terminal,
        cash_session=cash_session,
        operator=user,
        seller=seller,
        customer=customer,
        customer_document=customer_document or (customer.document if customer else ""),
        customer_name=customer_name or (customer.name if customer else ""),
        # Compra no balcão é o caso comum: nasce "retirada na loja" e a entrega é a exceção que o operador escolhe
        # (o frete entra só então). A loja virtual escolhe a dela no pedido.
        metafields={} if channel == SaleChannel.ECOMMERCE else {PICKUP_KEY: True},
        created_by=user,
    )
    if customer is not None:
        sale_addresses.inherit(sale, user)  # o pedido nasce com o endereço do cliente
    return sale


def _check_sellable(variant):
    product = variant.product
    for row in (product, variant):
        if not row.is_active or row.deleted_at is not None:
            raise BusinessError(f"{variant.display_name} está inativo.", code="product_inactive")


def _discount_percent(discount, gross):
    return (Decimal(discount) / gross * 100) if gross else Decimal("0")


def _limit_of(user_id):
    from starrp.models import UserProfile
    from starrp.services.approvals import max_discount_percent

    profile = UserProfile.all_objects.select_related("user").filter(user_id=user_id, deleted_at__isnull=True).first()
    if profile is None:
        return Decimal("0")
    profile.user.profile = profile
    return max_discount_percent(profile.user)


def _granted_percent(item):
    """Até quanto o desconto deste item já foi autorizado (R4-17: o percentual pedido, não o limite de quem
    autorizou). Item antigo, sem o percentual gravado: o limite de quem autorizou."""
    meta = item.metafields or {}
    if meta.get("_discount_ok") is not None:
        return Decimal(str(meta["_discount_ok"]))
    return _limit_of(meta["_discount_by"]) if meta.get("_discount_by") else Decimal("0")


def _combined_percent(sale, header):
    """Desconto do item MAIS o do cabeçalho sobre o preço cheio: 5% no item e 5% na venda não é "5%"."""
    gross = sum((cents(i.quantity * i.unit_price) for i in sale.items.filter(status=SaleItem.Status.ACTIVE)), Decimal("0"))
    return _discount_percent(gross - (sale.subtotal - Decimal(header)), gross)


def discount_grant(sale, amount):
    """O que fica gravado na venda quando o desconto do cabeçalho é autorizado."""
    return {"percent": str(_discount_percent(amount, sale.subtotal)), "combined": str(_combined_percent(sale, amount))}


def check_discounts(sale, user, items):
    """Na conclusão, nenhum desconto pode estar acima do que foi autorizado (R2-05, R4-17): tirar ou reduzir
    itens depois do desconto mudava o percentual sem pedir ninguém."""
    from starrp.core.errors import ApprovalRequired
    from starrp.services.approvals import max_discount_percent

    own, slack = max_discount_percent(user), Decimal("0.01")

    def refuse(percent, limit):
        raise ApprovalRequired(f"Desconto de {percent:.2f}% acima do limite autorizado ({limit:.2f}%): refaça o "
                               "desconto com a autorização do gerente.", code="discount_approval_required")

    if sale.discount and sale.subtotal:
        granted = (sale.metafields or {}).get("_discount_ok")
        if granted is None:  # desconto dado antes desta regra
            limit = _limit_of(sale.discount_approved_by_id) if sale.discount_approved_by_id else Decimal("0")
            granted = {"percent": limit, "combined": max(limit, _combined_percent(sale, sale.discount))}
        for key, percent in (("percent", _discount_percent(sale.discount, sale.subtotal)),
                             ("combined", _combined_percent(sale, sale.discount))):
            limit = max(own, Decimal(str(granted[key])))
            if percent > limit + slack:
                refuse(percent, limit)
    for item in items:
        if not item.discount:
            continue
        percent = _discount_percent(item.discount, cents(item.quantity * item.unit_price))
        limit = max(own, _granted_percent(item))
        if percent > limit + slack and "_discount_ok" not in (item.metafields or {}) and item.created_by_id:
            limit = max(limit, _limit_of(item.created_by_id))  # item anterior a esta regra
            by = (item.metafields or {}).get("_approved_by")
            limit = max(limit, _limit_of(by)) if by else limit
        if percent > limit + slack:
            refuse(percent, limit)


@transaction.atomic
def add_item(sale, variant, quantity, user, *, seller=None, discount=Decimal("0"), unit_price=None,
             approval=None, metafields=None, parent_item=None, check_sellable=True, label_total=None):
    """`label_total`: o valor impresso na etiqueta da balança. O peso tem 3 casas, então peso × preço erra centavos:
    a diferença (menos de 1 g) sai como desconto da linha e o cliente paga o da etiqueta."""
    sale = lock_open(sale)
    if check_sellable:  # venda feita no PDV sem servidor já aconteceu: produto inativado depois vale
        _check_sellable(variant)
    quantity = Decimal(quantity)
    if quantity <= 0:
        raise BusinessError("Quantidade precisa ser maior que zero.", code="quantity_invalid")
    quote = pricing.quote(variant, sale.store_id)
    price = quote.unit_price
    if parent_item is not None:
        # Serviço do item: o preço é o da regra (não é "alterar preço", não pede gerente).
        price = _service_price(sale, variant, parent_item)
        unit_price = None
    elif unit_price is not None and Decimal(unit_price) != price:
        authorize(user, sale.account, sale.store, "sales.price_override", approval)
        price = Decimal(unit_price)
    gross = cents(quantity * price)
    if price > 0 and gross == 0:  # B-08: 0,001 un. saía de graça
        raise BusinessError("Quantidade pequena demais: o item sairia por R$ 0,00.", code="quantity_invalid")
    rounding = gross - cents(label_total) if label_total is not None and not discount else Decimal("0")
    # "_" é do sistema (quem autorizou o desconto): nunca vem de quem chama a API.
    metafields = {k: v for k, v in (metafields or {}).items() if not str(k).startswith("_")}
    if discount:
        percent = _discount_percent(discount, gross)
        approver = authorize_discount(user, sale.account, sale.store, percent, approval)
        metafields.update(_discount_by=approver.pk, _discount_ok=str(percent))
    elif 0 < rounding <= cents(price * Decimal("0.001")) + CENTS:
        discount = rounding
        metafields.update(_discount_by=user.pk, _discount_ok=str(_discount_percent(rounding, gross)))
    position = (sale.items.aggregate(m=Max("position"))["m"] or 0) + 1
    item = SaleItem.all_objects.create(
        account_id=sale.account_id,
        sale=sale,
        position=position,
        variant=variant,
        description=variant.display_name,
        sku=variant.sku,
        unit=variant.unit,
        quantity=quantity,
        list_price=quote.list_price,
        unit_price=price,
        discount=cents(discount),
        total=max(gross - cents(discount), Decimal("0")),
        unit_cost=unit_cost_of(variant),
        promotion=quote.promotion if unit_price is None else None,
        seller=seller,
        metafields=metafields,
        parent_item=parent_item,
        created_by=user,
    )
    recalculate(sale)
    return item


def _service_price(sale, variant, parent):
    from starrp.services.service_rules import price_for

    if parent.sale_id != sale.pk or not parent.is_active or parent.parent_item_id:
        raise BusinessError("O serviço precisa ir num item ativo desta venda.", code="service_parent_invalid")
    if variant.product.type != variant.product.Type.SERVICE:
        raise BusinessError(f"{variant.display_name} não é um serviço.", code="not_a_service")
    if parent.services.filter(variant=variant, status=SaleItem.Status.ACTIVE).exists():
        raise StateConflict(f"{variant.display_name} já está neste item.", code="service_duplicated")
    price = price_for(variant, parent.variant.product)
    if price is None:
        raise BusinessError(f"{variant.display_name} não é oferecido para {parent.description}.",
                            code="service_not_offered")
    return price


@transaction.atomic
def update_item(item, user, *, quantity=None, discount=None, approval=None):
    sale = lock_open(item.sale)
    item = SaleItem.all_objects.select_for_update().get(pk=item.pk)
    if not item.is_active:
        raise StateConflict("Item cancelado não pode ser alterado.")
    if quantity is not None:
        if Decimal(quantity) <= 0:
            raise BusinessError("Quantidade precisa ser maior que zero.")
        item.quantity = Decimal(quantity)
    gross = cents(item.quantity * item.unit_price)
    if discount is not None:
        item.discount = cents(discount)
    # Também quando só a QUANTIDADE muda (R2-05): R$ 50 em 100 un. é 5%; em 5 un. seria o item de graça.
    if item.discount and (discount is not None or quantity is not None):
        percent = _discount_percent(item.discount, gross)
        if discount is not None or percent > _granted_percent(item):
            approver = authorize_discount(user, sale.account, sale.store, percent, approval)
            item.metafields = {**(item.metafields or {}), "_discount_by": approver.pk, "_discount_ok": str(percent)}
    item.total = max(gross - item.discount, Decimal("0"))
    item.updated_by = user
    item.save()
    if quantity is not None:  # 2 guarda-roupas = 2 montagens: o serviço acompanha o item
        for service in item.services.filter(status=SaleItem.Status.ACTIVE):
            service.quantity = item.quantity
            service.total = max(cents(service.quantity * service.unit_price) - service.discount, Decimal("0"))
            service.save(update_fields=["quantity", "total", "updated_at"])
    recalculate(sale)
    return item


@transaction.atomic
def cancel_item(item, user, reason="", approval=None):
    sale = lock_open(item.sale)
    item = SaleItem.all_objects.select_for_update().get(pk=item.pk)
    if not item.is_active:
        raise StateConflict("Item já cancelado.")
    authorize(user, sale.account, sale.store, "sales.cancel_item", approval)
    item.status, item.cancelled_at, item.cancelled_by, item.cancel_reason = (
        SaleItem.Status.CANCELLED, timezone.now(), user, reason
    )
    item.save()
    # Saiu o produto, saem os serviços dele (montagem sem o guarda-roupa não existe).
    item.services.filter(status=SaleItem.Status.ACTIVE).update(
        status=SaleItem.Status.CANCELLED, cancelled_at=item.cancelled_at, cancelled_by=user,
        cancel_reason=f"Item {item.position} removido: {reason}".strip(": "))
    recalculate(sale)
    return item


FLOW = ["pending", "ready", "shipped", "delivered"]
STEP_FIELDS = {"ready": "ready", "shipped": "shipped", "delivered": "delivered"}


@transaction.atomic
def advance_fulfillment(sale, user, to, note=""):
    """Entrega da venda concluída: pendente → separado → saiu para entrega → entregue.

    Pular etapa preenche as do meio (entregou direto = separou e saiu). Voltar só uma
    etapa por vez e com motivo (marcou "Entregue" por engano); o motivo vai no histórico.
    """
    sale = Sale.all_objects.select_for_update().get(pk=sale.pk)
    if sale.status != Sale.Status.COMPLETED:
        raise StateConflict("A entrega anda depois que a venda é concluída no caixa.", code="sale_not_completed")
    if not sale.shipping_address_id:
        raise BusinessError("Esta venda é de retirada na loja: não tem entrega para acompanhar.", code="no_delivery")
    if to not in FLOW or sale.fulfillment_status not in FLOW:
        raise StateConflict(f"A entrega está '{sale.get_fulfillment_status_display()}' e não muda por aqui.",
                            code="fulfillment_locked")
    current, target = FLOW.index(sale.fulfillment_status), FLOW.index(to)
    if target == current:
        raise StateConflict(f"A entrega já está '{sale.get_fulfillment_status_display()}'.", code="fulfillment_same")
    if target < current:
        if target != current - 1 or not note.strip():
            raise BusinessError("Para voltar a entrega, volte uma etapa e diga o motivo.", code="fulfillment_back")
        for step in FLOW[target + 1:]:
            if step in STEP_FIELDS:
                setattr(sale, f"{STEP_FIELDS[step]}_at", None)
                setattr(sale, f"{STEP_FIELDS[step]}_by", None)
    else:
        now = timezone.now()
        for step in FLOW[current + 1:target + 1]:
            if step in STEP_FIELDS and getattr(sale, f"{STEP_FIELDS[step]}_at") is None:
                setattr(sale, f"{STEP_FIELDS[step]}_at", now)
                setattr(sale, f"{STEP_FIELDS[step]}_by", user)
    sale.fulfillment_status, sale.updated_by = to, user
    sale._change_reason = note.strip()  # simple_history: aparece como nota no histórico
    sale.save()
    return sale


DELIVERY_KEY = "_entrega"  # metacampo do sistema (prefixo "_": a tela de metacampos não edita)
# Retirada na loja: o padrão da venda nova (fora a loja virtual), até o operador lançar uma entrega. Venda sem nenhum
# dos dois (antiga ou da loja virtual) o PDV mostra "a escolher".
PICKUP_KEY = "_retirada"


def quote_delivery(sale, address, table):
    """Cotação da tabela para o endereço DO CLIENTE da venda (o que a entrega exige)."""
    from starrp.services import freight

    if sale.customer_id is None:
        raise BusinessError("Identifique o cliente antes de lançar a entrega.", code="customer_required")
    if address.customer_id != sale.customer_id:
        raise BusinessError("Esse endereço não é do cliente da venda.", code="address_mismatch")
    if table.account_id != sale.account_id or table.store_id not in (None, sale.store_id):  # M-05
        raise BusinessError("Esta tabela de frete é de outra filial.", code="freight_other_store")
    try:
        return freight.quote(table, address.zip_code)
    except freight.FreightUnavailable as error:
        raise BusinessError(str(error), code="freight_unavailable") from error


def apply_delivery_info(sale, user, address, table, found):
    """Endereço de entrega do pedido + o metacampo `_entrega` (sem salvar a venda)."""
    from starrp.services import sale_addresses

    sale.shipping_address = address
    sale_addresses.follow_delivery(sale, address, user)  # a entrega do pedido vai para este endereço
    others = {k: v for k, v in (sale.metafields or {}).items() if k != PICKUP_KEY}
    sale.metafields = {**others, DELIVERY_KEY: {
        "table": str(table.pk), "table_name": table.name, "lead_days": found.lead_days,
        "distance_km": None if found.distance_km is None else str(found.distance_km), "detail": found.detail,
        "zip_code": address.zip_code, "address_label": address.label}}


def mark_pickup(sale):
    """Retirada na loja escolhida (sem salvar a venda): sai o endereço e o `_entrega`."""
    sale.shipping_address = None
    sale.metafields = {**{k: v for k, v in (sale.metafields or {}).items() if k != DELIVERY_KEY}, PICKUP_KEY: True}


@transaction.atomic
def set_delivery(sale, user, address, table):
    """Entrega no endereço do cliente pela tabela escolhida: o frete entra no total."""
    sale = lock_open(sale)
    found = quote_delivery(sale, address, table)
    sale.shipping_address, sale.freight = address, found.value
    apply_delivery_info(sale, user, address, table, found)
    sale.updated_by = user
    sale.save(update_fields=["shipping_address", "freight", "metafields", "updated_by", "updated_at"])
    return recalculate(sale)


@transaction.atomic
def clear_delivery(sale, user):
    """Retirada na loja (escolhida): sem endereço e sem frete."""
    sale = lock_open(sale)
    mark_pickup(sale)
    sale.freight = Decimal("0")
    sale.updated_by = user
    sale.save(update_fields=["shipping_address", "freight", "metafields", "updated_by", "updated_at"])
    return recalculate(sale)


@transaction.atomic
def set_metafields(sale, user, values):
    """Metacampos do pedido (os do sistema, com "_", ficam como estão)."""
    from starrp.services import metafields

    if values and not isinstance(values, dict):
        raise BusinessError("Metacampos em formato inválido.", code="metafields_invalid")
    sale = Sale.all_objects.select_for_update().get(pk=sale.pk)
    clean = metafields.clean(sale.account_id, "sale", {k: v for k, v in (values or {}).items() if not k.startswith("_")})
    system = {k: v for k, v in (sale.metafields or {}).items() if k.startswith("_")}
    sale.metafields, sale.updated_by = {**system, **clean}, user
    sale.save(update_fields=["metafields", "updated_by", "updated_at"])
    return sale


@transaction.atomic
def set_discount(sale, user, amount, approval=None):
    sale = lock_open(sale)
    amount = cents(amount)
    grant = discount_grant(sale, amount)
    percent = max(Decimal(grant["percent"]), Decimal(grant["combined"])) if amount else Decimal("0")
    approver = authorize_discount(user, sale.account, sale.store, percent, approval)
    sale.discount = amount
    sale.discount_approved_by = approver if amount else None
    sale.metafields = {**{k: v for k, v in (sale.metafields or {}).items() if k != "_discount_ok"},
                       **({"_discount_ok": grant} if amount else {})}
    sale.save(update_fields=["discount", "discount_approved_by", "metafields", "updated_at"])
    return recalculate(sale)


@transaction.atomic
def apply_coupon(sale, code):
    sale = lock_open(sale)
    coupon = coupons.find(sale.account_id, code)
    sale.coupon_discount = coupons.evaluate(coupon, sale, sale.subtotal)
    sale.coupon, sale.coupon_code = coupon, coupon.code
    sale.save(update_fields=["coupon", "coupon_code", "coupon_discount", "updated_at"])
    return recalculate(sale)


@transaction.atomic
def remove_coupon(sale):
    sale = lock_open(sale)
    sale.coupon, sale.coupon_code, sale.coupon_discount = None, "", Decimal("0")
    sale.save(update_fields=["coupon", "coupon_code", "coupon_discount", "updated_at"])
    return recalculate(sale)


def recalculate(sale):
    """Subtotal, cupom (reavaliado: sai se a venda deixou de se qualificar) e total."""
    subtotal = sale.items.filter(status=SaleItem.Status.ACTIVE).aggregate(t=Sum("total"))["t"] or Decimal("0")
    sale.subtotal = cents(subtotal)
    sale.discount = min(sale.discount, sale.subtotal)
    if sale.coupon_id:
        try:
            sale.coupon_discount = coupons.evaluate(sale.coupon, sale, sale.subtotal)
        except CouponRejected:
            sale.coupon, sale.coupon_code, sale.coupon_discount = None, "", Decimal("0")
    sale.total = max(sale.subtotal - sale.discount - sale.coupon_discount + sale.freight, Decimal("0"))
    sale.save(update_fields=["subtotal", "discount", "coupon", "coupon_code", "coupon_discount", "total",
                             "updated_at"])
    return sale


def unit_cost_of(variant):
    """Custo para o CMV. Kit não tem estoque próprio: custa a soma dos componentes."""
    if not variant.is_kit:
        return variant.average_cost
    components = variant.product.components.filter(deleted_at__isnull=True).select_related("component")
    return sum((c.component.average_cost * c.quantity for c in components), Decimal("0"))


def header_discount(sale):
    """Desconto do cabeçalho que pesa nos PRODUTOS. Cupom de frete grátis abate o frete: rateado nos itens, o
    cliente que pagou R$ 100 na mercadoria receberia menos na devolução."""
    free_shipping = sale.coupon_id is not None and sale.coupon.kind == sale.coupon.Kind.FREE_SHIPPING
    return sale.discount + (Decimal("0") if free_shipping else sale.coupon_discount)


def net_total(item, quantity):
    """Quanto foi pago por `quantity` unidades deste item. Arredonda UMA vez, no fim: por unidade, 1.000 un. de
    R$ 0,045 viravam R$ 50 em vez de R$ 45."""
    if not item.quantity:
        return Decimal("0")
    return cents((item.total - header_share(item)) * Decimal(quantity) / item.quantity)


def header_share(item):
    """A parte do item no desconto do cabeçalho, em centavos, por soma acumulada: as partes somam EXATAMENTE o
    desconto (3 × R$ 10 com R$ 10 de desconto devolviam R$ 20,01 de R$ 20,00)."""
    sale = item.sale
    header = min(header_discount(sale), sale.subtotal)
    if not sale.subtotal or not header:
        return Decimal("0")
    memo = sale.__dict__.get("_header_shares")
    if memo is None or memo[0] != (header, sale.subtotal):  # uma leitura por venda (a devolução pergunta por item)
        shares, running = {}, Decimal("0")
        for pk, total in sale.items.filter(status=SaleItem.Status.ACTIVE).order_by(
                "position", "created_at", "pk").values_list("pk", "total"):
            before, running = running, running + total
            shares[pk] = cents(header * running / sale.subtotal) - cents(header * before / sale.subtotal)
        memo = sale.__dict__["_header_shares"] = ((header, sale.subtotal), shares)
    return memo[1].get(item.pk, cents(item.total / sale.subtotal * header))


def net_unit_price(item):
    """Preço pago por unidade com os descontos do cabeçalho rateados: é a base
    da devolução e da comissão (o cliente não recebe de volta o que não pagou)."""
    sale = item.sale
    return cents((item.total - header_share(item)) / item.quantity) if item.quantity and sale.subtotal else Decimal("0")

