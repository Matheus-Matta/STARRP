"""Confirmação e cancelamento de documentos de estoque.

Rascunho pode tudo; confirmado vira imutável e só se desfaz por estorno
(movimento inverso). O documento confirmado é a prova do que moveu.

Entrada de NF-e tem duas etapas antes de mover o estoque:
  1. conferência (`check`): o que foi contado vira a quantidade do item;
  2. aprovação (`post`): só depois da conferência. A diferença conferida (faltou,
     avariado...) entra ajustada e fica registrada em `ReceivingDivergence`.
"""
import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from starrp.core.errors import BusinessError, StateConflict
from starrp.models import (
    BinBalance, ConferenceMode, DivergenceReason, ReceivingDivergence, StockDocument, StockLot, StockMovement,
)
from starrp.services import stock

Kind = StockDocument.Kind
EXIT_KINDS = {
    StockDocument.ExitReason.CONSUMPTION: StockMovement.Kind.CONSUMPTION,
    StockDocument.ExitReason.DAMAGE: StockMovement.Kind.DAMAGE,
    StockDocument.ExitReason.LOSS: StockMovement.Kind.LOSS,
    StockDocument.ExitReason.EXPIRATION: StockMovement.Kind.EXPIRATION,
}


def _new_lot(item, warehouse, quantity_hint, received_at=None):
    return StockLot.all_objects.create(
        account_id=item.account_id,
        variant=item.variant,
        warehouse=warehouse,
        code=f"L{uuid.uuid4().hex[:8].upper()}",
        lot_number=item.lot_number,
        manufactured_at=item.manufactured_at,
        expires_at=item.expires_at,
        initial_quantity=quantity_hint,
        quantity=Decimal("0"),
        unit_cost=item.unit_cost,
        received_at=received_at or timezone.localdate(),
    )


def validate_lot_dates(item, today=None):
    """Datas do lote que chegam erradas viram erro de estoque depois: barra na entrada."""
    today = today or timezone.localdate()
    name = item.variant.display_name
    if item.expires_at and item.expires_at < today:
        raise BusinessError(f"{name}: validade {item.expires_at:%d/%m/%Y} já passou. Produto vencido não entra no "
                            "estoque: devolva ao fornecedor ou lance como perda.", code="lot_expired")
    if item.manufactured_at and item.manufactured_at > today:
        raise BusinessError(f"{name}: fabricação {item.manufactured_at:%d/%m/%Y} está no futuro.",
                            code="lot_manufactured_future")
    if item.manufactured_at and item.expires_at and item.manufactured_at > item.expires_at:
        raise BusinessError(f"{name}: a fabricação é depois da validade. Confira as datas.", code="lot_dates_inverted")


def _rule(doc, warehouse):
    """Regra de estoque da filial do depósito, buscada UMA vez por documento (não por item)."""
    cache = doc.__dict__.setdefault("_stock_rules", {})
    if warehouse.store_id not in cache:
        cache[warehouse.store_id] = stock.settings_for(doc.account_id, warehouse.store_id)
    return cache[warehouse.store_id]


def _entry(item, doc, kind, user):
    lot = None
    settings = _rule(doc, doc.warehouse)
    if item.variant.track_lots and not item.expires_at and not item.lot_number:
        raise BusinessError(f"{item.variant.display_name} exige lote ou validade na entrada.", code="lot_required")
    validate_lot_dates(item)
    # Lote = a etiqueta da entrada: validade (produto com lote) ou só a data de entrada (FIFO).
    if item.variant.track_stock and stock.uses_lots(item.variant, settings) and item.quantity > 0:
        lot = _new_lot(item, doc.warehouse, item.quantity, received_at=doc.effective_date)
    stock.move(item.variant, doc.warehouse, item.quantity, kind, lot=lot, bin=item.bin, unit_cost=item.unit_cost,
               source_key=f"doc:{item.pk}", document_item=item, operator=user, rule=settings)


def _exit(item, doc, kind, user, warehouse=None):
    warehouse = warehouse or doc.warehouse
    return stock.move(item.variant, warehouse, -item.quantity, kind, lot=item.lot, bin=item.bin,
                      source_key=f"doc:{item.pk}", document_item=item, operator=user, rule=_rule(doc, warehouse))


def _transfer(item, doc, user):
    if doc.destination_id is None or doc.destination_id == doc.warehouse_id:
        raise BusinessError("Transferência exige um depósito de destino diferente da origem.")
    for index, out in enumerate(_exit(item, doc, StockMovement.Kind.TRANSFER_OUT, user)):
        lot = None
        if out.lot_id:
            # O lote no destino guarda a validade e a DATA DE ENTRADA original: a idade não zera.
            lot = _new_lot(item, doc.destination, -out.quantity, received_at=out.lot.received_at)
            lot.lot_number, lot.expires_at = out.lot.lot_number, out.lot.expires_at
            lot.manufactured_at = out.lot.manufactured_at
            lot.save(update_fields=["lot_number", "expires_at", "manufactured_at"])
        stock.move(item.variant, doc.destination, -out.quantity, StockMovement.Kind.TRANSFER_IN, lot=lot,
                   bin=item.destination_bin, unit_cost=out.unit_cost, source_key=f"doc:{item.pk}:in{index}",
                   document_item=item, operator=user, rule=_rule(doc, doc.destination))


def _relocation(item, doc, user):
    """Mesmo depósito, outro endereço: sai de `bin` e entra em `destination_bin`.
    O saldo do depósito não muda; o kardex registra as duas pontas."""
    if not doc.warehouse.uses_bins:
        raise BusinessError("Movimentação entre endereços exige depósito com WMS.")
    if not item.bin or not item.destination_bin or item.bin_id == item.destination_bin_id:
        raise BusinessError(f"{item.variant.display_name}: informe endereço de origem e de destino diferentes.")
    rule = _rule(doc, doc.warehouse)
    outs = stock.move(item.variant, doc.warehouse, -item.quantity, StockMovement.Kind.RELOCATION, lot=item.lot,
                      bin=item.bin, source_key=f"doc:{item.pk}", document_item=item, operator=user, rule=rule)
    for index, out in enumerate(outs):
        stock.move(item.variant, doc.warehouse, -out.quantity, StockMovement.Kind.RELOCATION, lot=out.lot,
                   bin=item.destination_bin, unit_cost=out.unit_cost, source_key=f"doc:{item.pk}:in{index}",
                   document_item=item, operator=user, rule=rule)


def _check_bins(item, doc):
    """O endereço precisa ser do depósito do documento (o de destino, na transferência)."""
    if item.bin_id and item.bin.warehouse_id != doc.warehouse_id:
        raise BusinessError(f"Endereço {item.bin.code} não pertence ao depósito {doc.warehouse}.")
    target = doc.destination_id if doc.kind == Kind.TRANSFER else doc.warehouse_id
    if item.destination_bin_id and item.destination_bin.warehouse_id != target:
        raise BusinessError(f"Endereço {item.destination_bin.code} não pertence ao depósito de destino.")


def _surplus_lot(item, doc, quantity):
    """Sobra de produto com lote entra num lote (sem ele não se venderia): o informado, o do endereço ou o mais novo."""
    if item.lot_id or quantity <= 0 or not item.variant.track_lots or not item.variant.track_stock:
        return item.lot
    lots = StockLot.all_objects.filter(variant=item.variant, warehouse=doc.warehouse, deleted_at__isnull=True)
    if item.bin_id:
        here = lots.filter(pk__in=BinBalance.all_objects.filter(bin=item.bin, variant=item.variant, quantity__gt=0).values("lot"))
        lots = here if here.exists() else lots
    today = timezone.localdate()
    valid = [lot for lot in lots.order_by("-received_at", "-created_at") if not lot.expires_at or lot.expires_at >= today]
    if not valid:
        raise BusinessError(f"{item.variant.display_name} exige lote: informe o lote da sobra (ou lance uma entrada).",
                            code="lot_required")
    return valid[0]


def _count_groups(items):
    """{id da 1ª linha: quanto as outras linhas do mesmo produto/endereço/lote contaram} e as linhas já somadas."""
    groups, others, skip = {}, {}, set()
    for item in items:
        groups.setdefault((item.variant_id, item.bin_id, item.lot_id), []).append(item)
    for (variant, bin, lot), rows in groups.items():
        mixed = any(k[0] == variant and k != (variant, bin, lot) and (
            (not bin and not lot) or (bin and not lot and (k[1] == bin or not k[1]))) for k in groups)
        if mixed:
            raise BusinessError(f"{rows[0].variant.display_name}: conte por endereço/lote OU o total, não os dois.",
                                code="inventory_mixed")
        others[rows[0].pk] = sum((r.quantity for r in rows[1:]), Decimal("0"))
        skip.update(r.pk for r in rows[1:])
    return others, skip


def _inventory(item, doc, user, others=Decimal("0")):
    """Contagem: grava o saldo do sistema como esperado e move só a diferença.
    Com endereço, a contagem é DAQUELE endereço (e lote, se informado)."""
    if item.bin_id:
        # Sem lote informado, conta o endereço INTEIRO (todos os lotes de entrada dele).
        rows = BinBalance.all_objects.filter(bin=item.bin, variant=item.variant)
        if item.lot_id:
            rows = rows.filter(lot=item.lot)
        current = sum((r.quantity for r in rows), Decimal("0"))
    elif item.lot_id:
        current = StockLot.all_objects.get(pk=item.lot_id).quantity
    else:
        current = stock.available(item.variant, doc.warehouse)
    current -= others  # o mesmo produto em mais de uma linha: o contado é a SOMA delas
    item.expected_quantity = current
    item.save(update_fields=["expected_quantity", "updated_at"])
    delta = item.quantity - current
    if delta:
        stock.move(item.variant, doc.warehouse, delta, StockMovement.Kind.ADJUSTMENT, allow_negative=True,
                   lot=_surplus_lot(item, doc, delta), bin=item.bin, source_key=f"doc:{item.pk}", document_item=item, operator=user,
                   rule=_rule(doc, doc.warehouse))


def _spread(lines, counted):
    """Divide o contado de uma variante entre as linhas dela (lotes), na ordem,
    até o esperado de cada uma; a sobra vai para a última."""
    for index, line in enumerate(lines):
        expected = line.expected_quantity if line.expected_quantity is not None else line.quantity
        line.quantity = counted if index == len(lines) - 1 else min(expected, counted)
        counted -= line.quantity
    return lines


def _manual_allowed(doc):
    from starrp.services import rules

    if not rules.of_store("logistics_rule", doc.store_id, doc.account_id).allow_manual_conference:
        raise BusinessError("A conferência manual está desligada nesta filial (Logística › Configurações de "
                            "logística): leia os códigos.", code="manual_conference_disabled")


def _manual(doc, lines):
    """Conferência manual: cada linha esperada vem marcada `ok` (bateu) ou com a diferença
    (`arrived` chegaram, `accepted` entram no estoque, `reason` obrigatório)."""
    answers = {str(line.get("item")): line for line in lines}
    items = list(doc.items.filter(deleted_at__isnull=True, expected_quantity__isnull=False))
    missing = [i.variant.display_name for i in items if str(i.pk) not in answers]
    if missing:
        raise BusinessError("Marque todos os itens: " + ", ".join(missing[:10]), code="conference_incomplete")
    for item in items:
        line = answers[str(item.pk)]
        if line.get("ok"):
            item.quantity = item.arrived_quantity = item.expected_quantity
            item.divergence_reason, item.divergence_notes = "", ""
        else:
            reason = str(line.get("reason") or "")
            if reason not in DivergenceReason.values:
                raise BusinessError(f"Informe o motivo da diferença em {item.variant.display_name}.",
                                    code="divergence_reason_required")
            try:
                arrived, accepted = Decimal(str(line["arrived"])), Decimal(str(line["accepted"]))
            except (KeyError, InvalidOperation):
                raise BusinessError(f"Informe quantos chegaram e quantos entram em {item.variant.display_name}.",
                                    code="divergence_quantity_required") from None
            if arrived < 0 or accepted < 0:
                raise BusinessError("Quantidade não pode ser negativa.")
            item.arrived_quantity, item.quantity = arrived, accepted
            item.divergence_reason, item.divergence_notes = reason, str(line.get("notes") or "")[:255]
        item.total_cost = (item.quantity * (item.unit_cost or 0)).quantize(Decimal("0.01"))
        item.save(update_fields=["quantity", "arrived_quantity", "divergence_reason", "divergence_notes",
                                 "total_cost", "updated_at"])


@transaction.atomic
def check(document, user, codes=None, lines=None):
    """Conclui a conferência.
    - `codes` (leituras do coletor/câmera): o contado de cada produto vira a quantidade
      das linhas dele. Código desconhecido ou produto fora do documento barra.
    - `lines` (conferência manual, se a Logística permitir): item a item, correto ou
      com a diferença (motivo, quantos chegaram, quantos entram).
    - nenhum dos dois: vale o que está digitado no documento (na entrada de NF-e, só
      com a conferência manual permitida)."""
    from starrp.services import volumes

    doc = StockDocument.all_objects.select_for_update().get(pk=document.pk)
    if doc.status != StockDocument.Status.DRAFT:
        raise StateConflict("Só rascunho pode ser conferido.")
    if lines is not None:
        _manual_allowed(doc)
        _manual(doc, lines)
        mode = ConferenceMode.MANUAL
    elif codes is None:
        if doc.inbound_nfe_id:
            _manual_allowed(doc)
        mode = ConferenceMode.TYPED
    else:
        mode = ConferenceMode.SCAN
    if codes is not None:
        result = volumes.conference(doc, codes)
        if result["unknown_codes"]:
            raise BusinessError("Códigos não encontrados: " + ", ".join(result["unknown_codes"][:10]),
                                code="conference_unknown")
        extra = [row["description"] for row in result["rows"] if row["unexpected"]]
        if extra:
            raise BusinessError("Produtos fora do documento: " + ", ".join(extra[:10]), code="conference_unexpected")
        counted = {row["variant"]: row["counted_quantity"] for row in result["rows"]}
        lines = {}
        for item in doc.items.filter(deleted_at__isnull=True).order_by("created_at"):
            lines.setdefault(str(item.variant_id), []).append(item)
        for variant, group in lines.items():
            for line in _spread(group, counted.get(variant, Decimal("0"))):
                line.total_cost = (line.quantity * (line.unit_cost or 0)).quantize(Decimal("0.01"))
                line.arrived_quantity = line.quantity
                line.divergence_reason = _auto_reason(line)
                line.save(update_fields=["quantity", "arrived_quantity", "divergence_reason", "total_cost",
                                         "updated_at"])
    doc.conference_mode, doc.checked_at, doc.checked_by = mode, timezone.now(), user
    doc.save(update_fields=["conference_mode", "checked_at", "checked_by", "updated_at"])
    return doc


def _auto_reason(line):
    if line.expected_quantity is None or line.quantity == line.expected_quantity:
        return ""
    return DivergenceReason.MISSING if line.quantity < line.expected_quantity else DivergenceReason.EXTRA


def _register_divergences(doc, items, user):
    """Aprovou com diferença: cada linha vira um registro de erro de entrada."""
    for item in items:
        if item.expected_quantity is None:
            continue
        arrived = item.arrived_quantity if item.arrived_quantity is not None else item.quantity
        if item.quantity == item.expected_quantity and arrived == item.expected_quantity:
            continue
        ReceivingDivergence.all_objects.create(
            account_id=doc.account_id, store_id=doc.store_id, document=doc, document_item=item,
            inbound_nfe_id=doc.inbound_nfe_id, supplier_id=doc.supplier_id, variant_id=item.variant_id,
            expected_quantity=item.expected_quantity, arrived_quantity=arrived, accepted_quantity=item.quantity,
            reason=item.divergence_reason or _auto_reason(item) or DivergenceReason.OTHER,
            notes=item.divergence_notes, mode=doc.conference_mode, checked_by=doc.checked_by or user,
            created_by=user,
        )


@transaction.atomic
def post(document, user):
    doc = StockDocument.all_objects.select_for_update().get(pk=document.pk)
    if doc.status != StockDocument.Status.DRAFT:
        raise StateConflict("Só rascunho pode ser confirmado.")
    if doc.inbound_nfe_id and doc.kind != Kind.ENTRY:
        raise StateConflict("A nota de entrada só se recebe com um documento de entrada.", code="nfe_document_locked")
    if doc.inbound_nfe_id and doc.checked_at is None:
        raise BusinessError("Conclua a conferência antes de aprovar a entrada da nota.", code="conference_required")
    items = list(doc.items.select_related("variant__product", "lot", "bin", "destination_bin"))
    if not items:
        raise BusinessError("O documento não tem itens.")
    others, counted = _count_groups(items) if doc.kind == Kind.INVENTORY else ({}, set())
    for item in items:
        _check_bins(item, doc)
        if item.pk in counted:
            item.expected_quantity = item.quantity  # somada na primeira linha do produto
            item.save(update_fields=["expected_quantity", "updated_at"])
        elif doc.kind == Kind.RELOCATION:
            _relocation(item, doc, user)
        elif doc.kind == Kind.ENTRY:
            _entry(item, doc, StockMovement.Kind.PURCHASE, user)
        elif doc.kind == Kind.EXIT:
            _exit(item, doc, EXIT_KINDS.get(doc.exit_reason, StockMovement.Kind.CONSUMPTION), user)
        elif doc.kind == Kind.SUPPLIER_RETURN:
            _exit(item, doc, StockMovement.Kind.SUPPLIER_RETURN, user)
        elif doc.kind == Kind.TRANSFER:
            _transfer(item, doc, user)
        elif doc.kind == Kind.ADJUSTMENT:
            stock.move(item.variant, doc.warehouse, item.quantity, StockMovement.Kind.ADJUSTMENT,
                       allow_negative=True, source_key=f"doc:{item.pk}", document_item=item, operator=user,
                       lot=_surplus_lot(item, doc, item.quantity), bin=item.bin, rule=_rule(doc, doc.warehouse))
        elif doc.kind == Kind.INVENTORY:
            _inventory(item, doc, user, others.get(item.pk, Decimal("0")))
    _register_divergences(doc, items, user)
    doc.status, doc.posted_at, doc.posted_by = StockDocument.Status.POSTED, timezone.now(), user
    doc.save(update_fields=["status", "posted_at", "posted_by", "updated_at"])
    if doc.inbound_nfe_id:
        from starrp.services.nfe_receiving import on_entry_posted

        on_entry_posted(doc)
    return doc


@transaction.atomic
def cancel(document, user, reason=""):
    doc = StockDocument.all_objects.select_for_update().get(pk=document.pk)
    if doc.status == StockDocument.Status.CANCELLED:
        raise StateConflict("Documento já cancelado.")
    if doc.status == StockDocument.Status.POSTED:
        movements = StockMovement.all_objects.filter(document_item__document=doc, reversal_of__isnull=True)
        for movement in movements.exclude(kind=StockMovement.Kind.REVERSAL):
            stock.reverse(movement, operator=user, reason=reason or f"Cancelamento do documento {doc.number}")
    was_posted = doc.status == StockDocument.Status.POSTED
    # Desfeito o lançamento, o erro de entrada dele deixa de valer (a nova aprovação registra de novo).
    doc.divergences.filter(deleted_at__isnull=True).update(deleted_at=timezone.now())
    doc.status, doc.cancelled_at, doc.cancelled_by = StockDocument.Status.CANCELLED, timezone.now(), user
    doc.save(update_fields=["status", "cancelled_at", "cancelled_by", "updated_at"])
    if doc.inbound_nfe_id and was_posted:
        from starrp.services.nfe_receiving import on_entry_cancelled

        on_entry_cancelled(doc)
    return doc
