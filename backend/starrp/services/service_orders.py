"""Ordens de serviço (models/service_orders.py): entrada → bancada → orçamento → saída.

Usa o que o sistema já tem, sem nada paralelo:
- o ORÇAMENTO (services/proposals.py) para o cliente aprovar pelo link com senha — o aceite já gera a conta a receber;
  aceito ou recusado lá, a OS anda sozinha (`proposal_answered`);
- o ESTOQUE (services/stock.py) para as peças saírem na entrega, com chave única (não baixa duas vezes);
- o FINANCEIRO (services/finance.py) para a conta a receber da OS aprovada no balcão;
- a AUTORIZAÇÃO por usuário e senha (services/approvals.py) para descartar o que o dono não buscou;
- documentos, responsável, seguidores e etiquetas: as abas de todo cadastro (services/records.py).

Cada passo deixa uma linha no histórico (`ServiceOrderEntry`) e na auditoria.

Aberta pela VENDA (`from_sale`): o serviço com "abre ordem de serviço na venda" (Product.creates_service_order), vendido
sozinho ou ligado a um produto (regra de serviço), abre a OS ao concluir a venda — já paga e aprovada ("Em execução"),
com o produto ligado como o equipamento. A OS segue a venda: cancelar a venda ou devolver o serviço cancela a OS
(`sale_cancelled`, `sale_returned`). O que veio da venda não é cobrado nem baixado de novo; peça que o técnico
acrescentar depois é cobrada na retirada.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from starrp.core.audit import record_audit
from starrp.core.errors import BusinessError, StateConflict
from starrp.models import AuditLog, Notification, Proposal, ProposalItem, ProposalOption, ServiceOrder, ServiceOrderEntry
from starrp.models.stock import StockMovement
from starrp.services import approvals, notifications, numbering

S = ServiceOrder.Status
O = ServiceOrder.Outcome
Kind = ServiceOrderEntry.Kind
CENTS = Decimal("0.01")
DISCARD = "service_orders.discard"
# Onde o orçamento (os itens) ainda se monta e muda.
QUOTING = (S.RECEIVED, S.BENCH)
# Ainda sem decisão: dá para dizer que não tem conserto ou cancelar.
UNDECIDED = (S.RECEIVED, S.BENCH, S.WAITING)
CLOSED = (S.DELIVERED, S.DISCARDED, S.CANCELLED)


def _money(value):
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _items(order):
    return [i for i in order.items.all() if i.deleted_at is None]


def total(order):
    return sum((i.quantity * i.unit_price for i in _items(order)), Decimal("0")).quantize(CENTS)


def log(order, user, text, kind=Kind.STATUS):
    return ServiceOrderEntry.all_objects.create(account_id=order.account_id, order=order, kind=kind, text=text[:5000],
                                                created_by=user, updated_by=user)


def _lock(order):
    return (ServiceOrder.all_objects.select_for_update(of=("self",)).select_related("store", "customer", "account")
            .get(pk=order.pk))


def _expect(order, allowed, what):
    if order.status not in allowed:
        raise StateConflict(f"OS {order.get_status_display().lower()}: não dá para {what}.", code="service_order_state")


def _save(order, user, *fields):
    order.updated_by = user
    order.save(update_fields=[*fields, "updated_by", "updated_at"])


def _set_deadline(order):
    order.finished_at = timezone.now()
    order.pickup_deadline = timezone.localdate() + timedelta(days=order.pickup_days or 0)


def _notify(order, title, body="", level=Notification.Level.INFO):
    """Avisa o técnico e quem recebeu (o que importa a eles: aprovado, recusado)."""
    people = {u.pk: u for u in (order.assignee, order.received_by) if u is not None and u.is_active}
    for user in people.values():
        notifications.send(account=order.account, recipient=user, title=title[:200], body=body[:500],
                           category=Notification.Category.SALES, level=level,
                           url=f"/cadastros/ordens-de-servico/{order.pk}", entity="serviceorder", object_id=order.pk)


# ── Entrada e bancada ──────────────────────────────────────────────────────

def received(order, user):
    """Logo depois de gravar a entrada: número da filial, quem recebeu e a 1ª linha do histórico."""
    order.number = order.number or numbering.next_number(order.store, "service_order")
    order.received_by = order.received_by or user
    order.save(update_fields=["number", "received_by"])
    things = ", ".join(order.accessories or []) or "nenhum acessório"
    log(order, user, f"Entrada: {order.item}. Defeito relatado: {order.reported_problem}. Acessórios: {things}.")


def add_entry(order, user, kind, text):
    text = " ".join(str(text or "").split()) if kind != Kind.NOTE else str(text or "").strip()
    if len(text) < 2:
        raise BusinessError("Escreva o que foi feito.", code="service_order_entry")
    if kind not in Kind.values or kind == Kind.STATUS:
        raise BusinessError("Tipo de registro inválido.", code="service_order_entry")
    if order.status == S.RECEIVED:  # o técnico começou a mexer: está na bancada
        with transaction.atomic():
            order = _lock(order)
            if order.status == S.RECEIVED:
                order.status = S.BENCH
                _save(order, user, "status")
    return log(order, user, text, kind)


@transaction.atomic
def start_bench(order, user):
    order = _lock(order)
    _expect(order, (S.RECEIVED,), "levar para a bancada")
    order.status = S.BENCH
    order.assignee = order.assignee or user
    _save(order, user, "status", "assignee")
    log(order, user, f"Na bancada com {user.get_full_name() or user.username}.")
    return order


# ── Orçamento e aprovação ──────────────────────────────────────────────────

def _check_quote(order, written=True):
    """`written`: o diagnóstico escrito é obrigatório no link (o cliente lê); no balcão o cliente ouve do técnico."""
    if not _items(order):
        raise BusinessError("Adicione as peças e a mão de obra (itens) antes de orçar.", code="service_order_items")
    if written and not order.diagnosis.strip():
        raise BusinessError("Escreva o diagnóstico: é o que o cliente lê no orçamento.", code="service_order_diagnosis")


def _close_proposal(order, user):
    """O orçamento do link que ainda está em aberto deixa de valer (aprovado no balcão, revisado, cancelado)."""
    from starrp.services import proposals

    if order.proposal_id and order.proposal.status in proposals.OPEN + (Proposal.Status.DRAFT,):
        proposals.cancel(order.proposal, user)


@transaction.atomic
def send_quote(order, user, *, days=None, password=None, installments=1):
    """Monta o ORÇAMENTO do sistema com os itens da OS e gera o link com senha. Aceito ou recusado lá, a OS anda sozinha
    (e o aceite já gera a conta a receber)."""
    from starrp.services import proposals

    order = _lock(order)
    if not order.account.has_module("proposals"):
        raise BusinessError("Ligue o módulo Orçamentos para mandar o link ao cliente, ou use \"Aprovado pelo cliente\".",
                            code="service_order_no_proposals")
    _expect(order, QUOTING + (S.WAITING,), "mandar o orçamento")
    _check_quote(order)
    _close_proposal(order, user)
    proposal = Proposal.all_objects.create(
        account_id=order.account_id, store=order.store, customer=order.customer, seller=user, created_by=user,
        title=f"OS {order.number} - {order.item}"[:160], intro=order.diagnosis, installments=installments or 1,
        terms=f"Equipamento: {order.item} {order.brand} {order.model_name}".strip()
              + (f" · nº de série {order.serial}" if order.serial else ""))
    proposals.assign_number(proposal)
    option = ProposalOption.all_objects.create(account_id=order.account_id, proposal=proposal, name="Conserto",
                                               description=order.diagnosis[:2000], is_recommended=True, created_by=user)
    for position, item in enumerate(_items(order), start=1):
        ProposalItem.all_objects.create(account_id=order.account_id, option=option, variant=item.variant,
                                        description=item.description, quantity=item.quantity, unit_price=item.unit_price,
                                        position=position, created_by=user)
    link = proposals.send(proposal, user, days, password=password)
    order.proposal, order.status = proposal, S.WAITING
    _save(order, user, "proposal", "status")
    log(order, user, f"Orçamento de {_money(total(order))} enviado ao cliente pelo link (orçamento nº {proposal.number}).")
    return {**link, "proposal": str(proposal.pk)}


@transaction.atomic
def approve(order, user, *, name, channel="Balcão"):
    """O cliente aprovou fora do link (no balcão, por telefone, WhatsApp)."""
    order = _lock(order)
    _expect(order, UNDECIDED, "aprovar")
    _check_quote(order, written=False)
    name = " ".join(str(name or "").split())[:120]
    if len(name) < 3:
        raise BusinessError("Quem aprovou? Digite o nome do cliente.", code="service_order_approver")
    _close_proposal(order, user)
    order.status, order.approved_at, order.approved_name = S.APPROVED, timezone.now(), name
    order.approved_channel = str(channel or "Balcão")[:40]
    _save(order, user, "status", "approved_at", "approved_name", "approved_channel")
    log(order, user, f"Orçamento de {_money(total(order))} aprovado por {name} ({order.approved_channel}).")
    record_audit(action=AuditLog.Action.APPROVED, instance=order, actor=user, reason=f"Aprovado por {name}")
    return order


@transaction.atomic
def revise(order, user):
    """Voltar a mexer no orçamento: o link mandado deixa de valer."""
    order = _lock(order)
    _expect(order, (S.WAITING,), "revisar o orçamento")
    _close_proposal(order, user)
    order.status = S.BENCH
    _save(order, user, "status")
    log(order, user, "Orçamento em revisão: o link enviado deixou de valer.")
    return order


def proposal_answered(proposal):
    """O cliente respondeu o orçamento da OS pelo link (chamado por services/proposals.accept/decline)."""
    for order in ServiceOrder.all_objects.filter(proposal=proposal, status=S.WAITING, deleted_at__isnull=True):
        order = _lock(order)
        if proposal.status == Proposal.Status.ACCEPTED:
            order.status, order.approved_at = S.APPROVED, proposal.accepted_at
            order.approved_name, order.approved_channel = proposal.accepted_name, "Link"
            order.billed_at = proposal.billed_at
            _save(order, None, "status", "approved_at", "approved_name", "approved_channel", "billed_at")
            log(order, None, f"Orçamento aprovado pelo cliente no link ({proposal.accepted_name})."
                + (" Conta a receber gerada." if proposal.billed_at else ""))
            _notify(order, f"OS {order.number} aprovada: pode executar", order.item, Notification.Level.SUCCESS)
        elif proposal.status == Proposal.Status.DECLINED:
            order.status, order.outcome = S.PICKUP, O.DECLINED
            _set_deadline(order)
            _save(order, None, "status", "outcome", "finished_at", "pickup_deadline")
            reason = f" Motivo: {proposal.decline_reason}" if proposal.decline_reason else ""
            log(order, None, f"Orçamento recusado pelo cliente no link.{reason} Aguardando retirada até "
                             f"{order.pickup_deadline:%d/%m/%Y}.")
            _notify(order, f"OS {order.number}: orçamento recusado", order.item, Notification.Level.WARNING)


# ── Desfecho ───────────────────────────────────────────────────────────────

@transaction.atomic
def finish(order, user, note=""):
    """Serviço feito: pronto para o cliente retirar."""
    order = _lock(order)
    _expect(order, (S.APPROVED,), "marcar como pronto")
    order.status, order.outcome = S.READY, O.REPAIRED
    _set_deadline(order)
    _save(order, user, "status", "outcome", "finished_at", "pickup_deadline")
    log(order, user, "Serviço concluído: pronto para retirada." + (f" {note.strip()}" if note and note.strip() else ""))
    return order


@transaction.atomic
def close_without_service(order, user, *, outcome, reason):
    """Sem conserto (o técnico) ou recusado no balcão (o cliente): o objeto aguarda o dono buscar até o prazo."""
    order = _lock(order)
    _expect(order, UNDECIDED, "encerrar")
    if outcome not in (O.NO_REPAIR, O.DECLINED):
        raise BusinessError("Desfecho inválido.", code="service_order_outcome")
    reason = " ".join(str(reason or "").split())[:500]
    if len(reason) < 3:
        raise BusinessError("Diga o motivo (fica no histórico).", code="service_order_reason")
    _close_proposal(order, user)
    order.status, order.outcome = S.PICKUP, outcome
    _set_deadline(order)
    _save(order, user, "status", "outcome", "finished_at", "pickup_deadline")
    label = "Sem conserto" if outcome == O.NO_REPAIR else "Orçamento recusado pelo cliente"
    log(order, user, f"{label}: {reason}. Aguardando retirada até {order.pickup_deadline:%d/%m/%Y}.")
    return order


def _take_parts(order, user):
    """As peças do catálogo que têm estoque saem do depósito padrão da filial (uma vez: chave por item)."""
    from starrp.services import stock

    if not order.account.has_module("stock"):
        return 0
    warehouse = stock.default_warehouse(order.store)
    if warehouse is None:
        return 0
    moved = 0
    for item in _items(order):
        if item.sale_item_id:  # veio da venda: já saiu do estoque nela
            continue
        if item.variant.product.keeps_stock or item.variant.is_kit:
            stock.move_with_components(item.variant, warehouse, -item.quantity, StockMovement.Kind.SALE,
                                       source_key=f"service_order_item:{item.pk}", operator=user,
                                       reason=f"OS {order.number} - {order.item}"[:200])
            moved += 1
    return moved


def _bill(order, user):
    """Conta a receber da OS aprovada no balcão. A aprovada pelo link já foi cobrada pelo orçamento."""
    from starrp.services import finance

    if order.billed_at or (order.proposal_id and order.proposal.billed_at) or not order.account.has_module("finance"):
        return None
    # O que veio da venda já foi pago nela: só o que o técnico acrescentou depois.
    amount = sum((i.quantity * i.unit_price for i in _items(order) if not i.sale_item_id), Decimal("0")).quantize(CENTS)
    if amount <= 0:
        return None
    title = finance.create_title(store=order.store, kind="receivable", description=f"OS {order.number} - {order.item}"[:255],
                                 total=amount, customer=order.customer, user=user, service_order=order,
                                 document_number=f"OS-{order.number}"[:60])
    order.billed_at = timezone.now()
    return title


@transaction.atomic
def deliver(order, user, *, to, document="", bill=True):
    """O cliente (ou alguém por ele) retirou. Feito o serviço: as peças saem do estoque e a conta a receber nasce."""
    order = _lock(order)
    _expect(order, (S.READY, S.PICKUP), "entregar")
    to = " ".join(str(to or "").split())[:120]
    if len(to) < 3:
        raise BusinessError("Quem retirou? Digite o nome.", code="service_order_delivered_to")
    parts = title = None
    if order.outcome == O.REPAIRED:
        parts = _take_parts(order, user)
        title = _bill(order, user) if bill else None
    order.status, order.delivered_at, order.delivered_by, order.delivered_to = S.DELIVERED, timezone.now(), user, to
    order.delivered_document = "".join(ch for ch in str(document or "") if ch.isdigit())[:20]
    _save(order, user, "status", "delivered_at", "delivered_by", "delivered_to", "delivered_document", "billed_at")
    extra = []
    if parts:
        extra.append(f"{parts} peça(s) baixada(s) do estoque")
    if title is not None:
        extra.append(f"conta a receber de {_money(title.total)} gerada")
    log(order, user, f"Retirado por {to}." + (f" {'; '.join(extra).capitalize()}." if extra else ""))
    return order


@transaction.atomic
def discard(order, user, *, reason, approval=None):
    """O dono não buscou até o prazo: descarte com a autorização (usuário e senha) de quem tem `service_orders.discard`."""
    order = _lock(order)
    _expect(order, (S.READY, S.PICKUP), "descartar")
    if not order.pickup_deadline or order.pickup_deadline >= timezone.localdate():
        when = f" (prazo até {order.pickup_deadline:%d/%m/%Y})" if order.pickup_deadline else ""
        raise StateConflict(f"Ainda está no prazo de retirada{when}.", code="service_order_in_deadline")
    reason = " ".join(str(reason or "").split())[:500]
    if len(reason) < 3:
        raise BusinessError("Diga o motivo e o destino do descarte.", code="service_order_reason")
    approver = approvals.authorize_with_password(user, order.account, DISCARD, approval,
                                                 "Descartar exige usuário e senha de quem autoriza.")
    order.status, order.discarded_at, order.discard_authorized_by, order.discard_reason = (
        S.DISCARDED, timezone.now(), approver, reason)
    _save(order, user, "status", "discarded_at", "discard_authorized_by", "discard_reason")
    who = approver.get_full_name() or approver.username
    log(order, user, f"Descartado (não retirado até {order.pickup_deadline:%d/%m/%Y}), autorizado por {who}: {reason}.")
    record_audit(action=AuditLog.Action.APPROVED, instance=order, actor=user,
                 reason=f"Descarte autorizado por {who}: {reason}", metadata={"approver": approver.pk})
    return order


@transaction.atomic
def cancel(order, user, reason=""):
    order = _lock(order)
    _expect(order, UNDECIDED, "cancelar")
    _close_proposal(order, user)
    order.status = S.CANCELLED
    _save(order, user, "status")
    log(order, user, "OS cancelada." + (f" {reason.strip()}" if reason and reason.strip() else ""))
    return order


# ── Aberta pela venda ──────────────────────────────────────────────────────

def _sale_items(sale):
    """Os serviços da venda que abrem OS (com o módulo ligado). Item cancelado na venda não abre."""
    from starrp.models import Module, Product, SaleItem

    if not sale.account.has_module(Module.SERVICE_ORDERS):
        return []
    return list(sale.items.filter(status=SaleItem.Status.ACTIVE, variant__product__creates_service_order=True,
                                  variant__product__type=Product.Type.SERVICE)
                .select_related("variant__product", "parent_item__variant__product__brand"))


def _sale_customer(sale, imported):
    """O dono da OS: o cliente da venda; sem ele, o nome/CPF digitado vira cadastro. Venda do PDV offline (já feita)
    nunca trava: sem nada, fica no "Consumidor não identificado"."""
    from starrp.models import Customer

    if sale.customer_id:
        return sale.customer
    document = "".join(ch for ch in sale.customer_document or "" if ch.isdigit())
    name = " ".join((sale.customer_name or "").split())
    alive = Customer.all_objects.filter(account_id=sale.account_id, deleted_at__isnull=True)
    found = alive.filter(document=document).first() if document else None
    if found:
        return found
    if name or document:
        return Customer.all_objects.create(account_id=sale.account_id, name=(name or f"Cliente {document}")[:180],
                                           document=document, person_type="J" if len(document) == 14 else "F")
    if not imported:
        raise BusinessError("Informe o cliente: um serviço desta venda abre ordem de serviço, que precisa do dono.",
                            code="service_order_customer")
    return alive.filter(name="Consumidor não identificado").first() or Customer.all_objects.create(
        account_id=sale.account_id, name="Consumidor não identificado")


def check_sale(sale, imported=False):
    """Antes de concluir: a venda que abre OS precisa de quem é o serviço (falha antes de mexer no estoque)."""
    if _sale_items(sale) and not imported and not sale.customer_id and not (sale.customer_name or "").strip() \
            and not (sale.customer_document or "").strip():
        _sale_customer(sale, imported)  # levanta o aviso


def from_sale(sale, user, imported=False):
    """Venda concluída: uma OS por item de serviço marcado, já paga e aprovada (não abre duas vezes o mesmo item)."""
    items = _sale_items(sale)
    if not items:
        return []
    customer, now, created = _sale_customer(sale, imported), timezone.now(), []
    for line in items:
        if ServiceOrder.all_objects.filter(sale_item=line, deleted_at__isnull=True).exists():
            continue
        parent = line.parent_item
        product = parent.variant.product if parent else None
        quantity = f" ({line.quantity.normalize():f}x)" if line.quantity != 1 else ""
        order = ServiceOrder.all_objects.create(
            account_id=sale.account_id, store=sale.store, customer=customer, status=S.APPROVED,
            item=(parent.description if parent else line.description)[:160],
            brand=(product.brand.name if product and product.brand_id else "")[:80],
            model_name=(product.model_name if product else "")[:120],
            reported_problem=f"{line.description}{quantity}: serviço vendido na venda {sale.number}.",
            approved_at=now, approved_name=customer.name[:120], approved_channel=f"Venda {sale.number}"[:40],
            sale=sale, sale_item=line, received_by=user, created_by=user, updated_by=user)
        unit = (line.total / line.quantity).quantize(CENTS) if line.quantity else line.unit_price
        order.items.model.all_objects.create(account_id=sale.account_id, order=order, variant=line.variant,
                                             description=line.description[:180], quantity=line.quantity, unit_price=unit,
                                             sale_item=line, created_by=user, updated_by=user)
        order.number = numbering.next_number(order.store, "service_order")
        order.save(update_fields=["number"])
        log(order, user, f"Aberta pela venda {sale.number} (paga): {line.description}"
                         + (f" para {parent.description}" if parent else "") + ". Já aprovada: pode executar.")
        created.append(order)
    return created


def _drop(order, user, text):
    """A venda (ou o serviço dela) foi desfeita: a OS em aberto é cancelada; a já encerrada só ganha o registro."""
    order = _lock(order)
    if order.status in CLOSED:
        log(order, user, f"{text} A OS já estava {order.get_status_display().lower()}: nada mudou nela.")
        return order
    _close_proposal(order, user)
    order.status = S.CANCELLED
    _save(order, user, "status")
    log(order, user, f"OS cancelada: {text}")
    _notify(order, f"OS {order.number} cancelada", text, Notification.Level.WARNING)
    return order


def sale_cancelled(sale, user, reason=""):
    reason = f" Motivo: {reason.strip()}" if reason and reason.strip() else ""
    return [_drop(o, user, f"a venda {sale.number} foi cancelada.{reason}")
            for o in ServiceOrder.all_objects.filter(sale=sale, deleted_at__isnull=True)]


def sale_returned(sale_return, user):
    """Devolução concluída: o serviço devolvido POR INTEIRO cancela a OS dele; parte devolvida fica registrada."""
    from starrp.services.returns import returned_quantity

    done, given = [], {}
    for row in sale_return.items.select_related("sale_item"):
        given.setdefault(row.sale_item_id, [row.sale_item, Decimal("0")])[1] += row.quantity
    for sale_item, quantity in given.values():
        for order in ServiceOrder.all_objects.filter(sale_item=sale_item, deleted_at__isnull=True):
            if sale_item.quantity - returned_quantity(sale_item) <= 0:
                done.append(_drop(order, user, f"o serviço foi devolvido/reembolsado na devolução {sale_return.number}."))
            else:
                log(order, user, f"Devolução {sale_return.number}: {quantity.normalize():f} de "
                                 f"{sale_item.quantity.normalize():f} devolvido(s); a OS segue com o restante.")
    return done
