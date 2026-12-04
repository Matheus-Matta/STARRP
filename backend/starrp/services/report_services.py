"""Relatórios das ordens de serviço (livro de relatórios, grupo Serviços), no formato padrão de `report_book`.

- Ordens de serviço: o que entrou e o que saiu da bancada no período, quanto tem conserto, quanto o cliente aprova,
  quanto tempo leva e a fila de hoje.
- Técnicos: quem resolve mais, mais rápido e com mais aprovação.
- Retiradas e descartes: o que está pronto (ou sem conserto) esperando o dono, os prazos vencidos e o que foi descartado.

Datas: ENTRADA conta pela data de entrada (`created_at`); CONCLUSÃO pelo dia em que ficou pronta ou foi encerrada sem
conserto (`finished_at`); FATURADO pelo valor das OS com serviço feito entregues no período (`delivered_at`).
"""
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from starrp.models import ServiceOrder, ServiceOrderEntry, ServiceOrderItem
from starrp.services import report_book as rb

ZERO = Decimal("0")
S = ServiceOrder.Status
O = ServiceOrder.Outcome
OPEN = (S.RECEIVED, S.BENCH, S.WAITING, S.APPROVED)
WAITING_OWNER = (S.READY, S.PICKUP)
VALUE = ExpressionWrapper(F("quantity") * F("unit_price"), output_field=DecimalField(max_digits=18, decimal_places=2))
STATUS_LABEL = dict(S.choices)
OUTCOME_LABEL = dict(O.choices)


def _orders(account, store):
    return rb._scoped(ServiceOrder.all_objects.filter(account=account, deleted_at__isnull=True), store)


def _values(orders):
    """{os_id: valor do orçamento} (peças + mão de obra)."""
    rows = (ServiceOrderItem.all_objects.filter(order__in=orders, deleted_at__isnull=True).values("order")
            .annotate(v=Sum(VALUE)))
    return {r["order"]: r["v"] or ZERO for r in rows}


def _days(start, end):
    return (end - start).total_seconds() / 86400 if start and end else None


def _avg(values):
    values = [v for v in values if v is not None]
    return Decimal(str(round(sum(values) / len(values), 1))) if values else None


def _name(user):
    return (user.get_full_name() or user.username) if user else "Sem técnico"


def _filters(account, store, params):
    """Filtros próprios: técnico (só quem já teve OS) e desfecho."""
    techs = (_orders(account, store).filter(assignee__isnull=False)
             .values_list("assignee_id", "assignee__first_name", "assignee__last_name", "assignee__username").distinct())
    seen = {}
    for pk, first, last, username in techs:
        seen[pk] = " ".join(p for p in (first, last) if p) or username
    return [rb._choice("tecnico", "Técnico", sorted(seen.items(), key=lambda kv: kv[1])),
            rb._choice("desfecho", "Desfecho", O.choices)]


def _filtered(account, store, params):
    qs = _orders(account, store)
    if params.get("tecnico"):
        qs = qs.filter(assignee_id=rb.reports.int_or_zero(params["tecnico"]))
    if params.get("desfecho") in O.values:
        qs = qs.filter(outcome=params["desfecho"])
    return qs


def overview(account, store, params):
    start, end = rb._window(params)
    prev_start, prev_end = rb._window(rb._previous(params))
    orders = _filtered(account, store, params)
    entered = orders.filter(created_at__date__range=(start, end))
    entered_before = orders.filter(created_at__date__range=(prev_start, prev_end)).count()
    finished = orders.filter(finished_at__date__range=(start, end)).exclude(status=S.CANCELLED)
    finished_before = orders.filter(finished_at__date__range=(prev_start, prev_end)).exclude(status=S.CANCELLED).count()
    outcomes = Counter(finished.values_list("outcome", flat=True))
    repaired = outcomes.get(O.REPAIRED, 0)
    decided = sum(outcomes.values())
    # Aprovação: das OS que tiveram orçamento decidido no período, quantas o cliente aprovou.
    quoted = finished.exclude(outcome=O.NO_REPAIR)
    approved = quoted.filter(outcome=O.REPAIRED).count()
    delivered = orders.filter(delivered_at__date__range=(start, end), outcome=O.REPAIRED)
    values = _values(delivered)
    billed = sum(values.values(), ZERO)
    turnaround = _avg([_days(c, f) for c, f in finished.filter(outcome=O.REPAIRED).values_list("created_at", "finished_at")])
    open_now = orders.filter(status__in=OPEN)
    today = timezone.localdate()
    overdue = orders.filter(status__in=WAITING_OWNER, pickup_deadline__lt=today).count()

    grain, (keys, labels) = rb._grain(params), rb._buckets(params)
    in_series = rb._series(entered.annotate(day=TruncDate("created_at")).values("day").annotate(v=rb.Count("id")), keys, grain, "v")
    out_series = rb._series(finished.annotate(day=TruncDate("finished_at")).values("day").annotate(v=rb.Count("id")), keys, grain, "v")
    items = Counter()
    for item, brand in entered.values_list("item", "brand"):
        items[" ".join(p for p in (item.strip().capitalize(), brand.strip()) if p)] += 1
    status_now = Counter(open_now.values_list("status", flat=True))
    queue = sorted(open_now.select_related("customer", "assignee"), key=lambda o: o.created_at)
    queue_values = _values(open_now)

    return rb._report("Ordens de serviço", "O que entrou e saiu da bancada, quanto tem conserto, quanto o cliente aprova e a fila de hoje.",
                      params, [
                          rb.kpi("Entradas", entered.count(), "number", previous=entered_before),
                          rb.kpi("Concluídas", decided, "number", previous=finished_before,
                                 hint="prontas ou encerradas sem conserto no período"),
                          rb.kpi("Com conserto", rb._pct(repaired, decided), "percent", hint="das concluídas, quantas tiveram o serviço feito"),
                          rb.kpi("Orçamentos aprovados", rb._pct(approved, quoted.count()), "percent",
                                 hint="dos orçamentos que o cliente respondeu"),
                          rb.kpi("Faturado", billed, hint="OS com serviço feito retiradas no período"),
                          rb.kpi("Tempo até ficar pronta", turnaround, "decimal", good="down", hint="dias, da entrada ao pronto"),
                          rb.kpi("Em aberto agora", open_now.count(), "number", good="down"),
                          rb.kpi("Retirada vencida", overdue, "number", good="down", hint="prontas ou sem conserto, fora do prazo"),
                      ], [
                          {"type": "bars", "title": f"Entradas e conclusões {rb.GRAIN_WORD[grain]}", "span": "full", "format": "number",
                           "grain": grain, "x": labels,
                           "series": [{"name": "Entradas", "values": in_series}, {"name": "Concluídas", "values": out_series}]},
                          {"type": "share", "title": "Desfecho das concluídas", "span": "half", "format": "number",
                           "rows": [{"label": OUTCOME_LABEL.get(k, "—"), "value": v} for k, v in outcomes.most_common()]},
                          {"type": "share", "title": "Onde está a fila agora", "span": "half", "format": "number",
                           "rows": [{"label": STATUS_LABEL[k], "value": v} for k, v in status_now.most_common()]},
                          {"type": "ranking", "title": "O que mais entra", "span": "half", "format": "number", "limit": 8,
                           "description": "Equipamento e marca das entradas do período.",
                           "rows": [{"label": k, "value": v} for k, v in items.most_common()]},
                          {"type": "table", "title": "Fila em aberto (mais antigas primeiro)", "span": "full", "columns": [
                              {"key": "number", "label": "OS", "format": "number"}, {"key": "date", "label": "Entrada", "format": "date"},
                              {"key": "age", "label": "Dias", "format": "number"}, {"key": "item", "label": "Equipamento"},
                              {"key": "customer", "label": "Cliente"}, {"key": "status", "label": "Situação"},
                              {"key": "tech", "label": "Técnico"}, {"key": "value", "label": "Orçamento", "format": "money"}],
                           "rows": [{"number": o.number, "date": timezone.localtime(o.created_at).date(),
                                     "age": (today - timezone.localtime(o.created_at).date()).days,
                                     "item": " ".join(p for p in (o.item, o.brand, o.model_name) if p), "customer": o.customer.name,
                                     "status": STATUS_LABEL[o.status], "tech": _name(o.assignee),
                                     "value": queue_values.get(o.pk, ZERO)} for o in queue[:rb.TABLE_MAX]]},
                      ], _filters(account, store, params))


def technicians(account, store, params):
    start, end = rb._window(params)
    orders = _filtered(account, store, params)
    finished = orders.filter(finished_at__date__range=(start, end)).exclude(status=S.CANCELLED).select_related("assignee")
    values = _values(finished.filter(outcome=O.REPAIRED))
    people = defaultdict(lambda: {"done": 0, "repaired": 0, "no_repair": 0, "declined": 0, "value": ZERO, "days": []})
    names = {}
    for o in finished:
        key = o.assignee_id or 0
        names[key] = _name(o.assignee)
        row = people[key]
        row["done"] += 1
        row[o.outcome or "repaired"] += 1
        if o.outcome == O.REPAIRED:
            row["value"] += values.get(o.pk, ZERO)
            row["days"].append(_days(o.created_at, o.finished_at))
    entries = Counter(ServiceOrderEntry.all_objects.filter(
        order__in=_filtered(account, store, params), created_at__date__range=(start, end), deleted_at__isnull=True)
        .exclude(kind=ServiceOrderEntry.Kind.STATUS).values_list("created_by_id", flat=True))
    open_by = Counter(orders.filter(status__in=OPEN).values_list("assignee_id", flat=True))
    rows = []
    for key, row in people.items():
        quoted = row["repaired"] + row["declined"]
        rows.append({"tech": names[key], "done": row["done"], "repaired": row["repaired"], "no_repair": row["no_repair"],
                     "approval": rb._pct(row["repaired"], quoted), "value": row["value"], "days": _avg(row["days"]),
                     "entries": entries.get(key, 0), "open": open_by.get(key or None, 0)})
    rows.sort(key=lambda r: -r["value"])
    total_done = sum(r["done"] for r in rows)
    return rb._report("Desempenho dos técnicos", "Quem conclui mais, mais rápido e com mais orçamentos aprovados no período.",
                      params, [
                          rb.kpi("Concluídas", total_done, "number"),
                          rb.kpi("Técnicos com OS", len([r for r in rows if r["tech"] != "Sem técnico"]), "number"),
                          rb.kpi("Faturado", sum((r["value"] for r in rows), ZERO)),
                          rb.kpi("Registros de bancada", sum(entries.values()), "number", hint="diagnósticos, testes, peças e contatos"),
                      ], [
                          {"type": "ranking", "title": "Faturado por técnico", "span": "half", "format": "money", "limit": 10,
                           "rows": [{"label": r["tech"], "value": r["value"], "sub": f"{r['repaired']} com conserto"} for r in rows]},
                          {"type": "ranking", "title": "Tempo médio até ficar pronta (dias)", "span": "half", "format": "decimal",
                           "limit": 10, "description": "Menor é melhor. Conta da entrada até o serviço pronto.",
                           "rows": sorted(({"label": r["tech"], "value": r["days"]} for r in rows if r["days"] is not None),
                                          key=lambda r: r["value"])},
                          {"type": "table", "title": "Técnicos", "span": "full", "columns": [
                              {"key": "tech", "label": "Técnico"}, {"key": "done", "label": "Concluídas", "format": "number"},
                              {"key": "repaired", "label": "Com conserto", "format": "number"},
                              {"key": "no_repair", "label": "Sem conserto", "format": "number"},
                              {"key": "approval", "label": "Aprovação", "format": "percent"},
                              {"key": "days", "label": "Dias até pronto", "format": "decimal"},
                              {"key": "value", "label": "Faturado", "format": "money"},
                              {"key": "entries", "label": "Registros", "format": "number"},
                              {"key": "open", "label": "Em aberto", "format": "number"}],
                           "rows": rows},
                      ], _filters(account, store, params)[1:])


def pickups(account, store, params):
    start, end = rb._window(params)
    orders = _orders(account, store)
    today = timezone.localdate()
    waiting = list(orders.filter(status__in=WAITING_OWNER).select_related("customer").order_by("pickup_deadline"))
    values = _values(orders.filter(status__in=WAITING_OWNER))
    late = [o for o in waiting if o.pickup_deadline and o.pickup_deadline < today]
    ready_value = sum((values.get(o.pk, ZERO) for o in waiting if o.outcome == O.REPAIRED), ZERO)
    discarded = orders.filter(status=S.DISCARDED, discarded_at__date__range=(start, end)).select_related(
        "customer", "discard_authorized_by")
    delivered = orders.filter(delivered_at__date__range=(start, end))
    waited = _avg([_days(f, d) for f, d in delivered.values_list("finished_at", "delivered_at")])
    return rb._report("Retiradas e descartes", "O que está pronto ou sem conserto esperando o dono, os prazos vencidos e o que "
                      "foi descartado.", params, [
                          rb.kpi("Aguardando retirada", len(waiting), "number", good="down"),
                          rb.kpi("Prazo vencido", len(late), "number", good="down", hint="já podem ser descartadas, com autorização"),
                          rb.kpi("Valor pronto parado", ready_value, good="down", hint="serviço feito e ainda não retirado"),
                          rb.kpi("Retiradas no período", delivered.count(), "number"),
                          rb.kpi("Espera até a retirada", waited, "decimal", good="down", hint="dias, do pronto à retirada"),
                          rb.kpi("Descartadas no período", discarded.count(), "number", good="down"),
                      ], [
                          {"type": "table", "title": "Aguardando o dono (prazo mais curto primeiro)", "span": "full", "columns": [
                              {"key": "number", "label": "OS", "format": "number"}, {"key": "item", "label": "Equipamento"},
                              {"key": "customer", "label": "Cliente"}, {"key": "phone", "label": "Telefone"},
                              {"key": "outcome", "label": "Desfecho"}, {"key": "deadline", "label": "Retirar até", "format": "date"},
                              {"key": "left", "label": "Dias restantes", "format": "number"},
                              {"key": "value", "label": "Valor", "format": "money"}],
                           "rows": [{"number": o.number, "item": " ".join(p for p in (o.item, o.brand, o.model_name) if p),
                                     "customer": o.customer.name, "phone": o.customer.phone,
                                     "outcome": OUTCOME_LABEL.get(o.outcome, "—"), "deadline": o.pickup_deadline,
                                     "left": (o.pickup_deadline - today).days if o.pickup_deadline else None,
                                     "value": values.get(o.pk, ZERO)} for o in waiting[:rb.TABLE_MAX]]},
                          {"type": "table", "title": "Descartadas no período", "span": "full", "columns": [
                              {"key": "number", "label": "OS", "format": "number"}, {"key": "date", "label": "Descartada em", "format": "date"},
                              {"key": "item", "label": "Equipamento"}, {"key": "customer", "label": "Cliente"},
                              {"key": "by", "label": "Autorizado por"}, {"key": "reason", "label": "Motivo"}],
                           "rows": [{"number": o.number, "date": timezone.localtime(o.discarded_at).date(),
                                     "item": " ".join(p for p in (o.item, o.brand, o.model_name) if p), "customer": o.customer.name,
                                     "by": _name(o.discard_authorized_by), "reason": o.discard_reason}
                                    for o in discarded.order_by("-discarded_at")[:rb.TABLE_MAX]]},
                      ])
