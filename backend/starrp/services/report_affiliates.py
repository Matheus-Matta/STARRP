"""Relatórios de afiliação (livro de relatórios, grupo Afiliação), no formato padrão de `report_book`.

- Desempenho de afiliados: quanto cada um trouxe em vendas no período, a comissão gerada e os clientes que indicou.
- Comissões e pagamentos: o que nasceu no período (por origem), o que está a liberar e liberado para pagar AGORA, e
  os pagamentos feitos no período.
- Clientes indicados: quem foi indicado no período, por qual afiliado, e quanto os indicados compraram.

Vendas: os mesmos recortes do resto do livro (`report_book._sales`). Comissões e pagamentos: por filial da comissão.
Clientes são da conta (sem filial).
"""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from starrp.models import Affiliate, AffiliateCommission, Customer
from starrp.services import reports
from starrp.services import report_book as rb
from starrp.services.store_access import scope_to_allowed

ZERO = Decimal("0.00")
Status = AffiliateCommission.Status
KIND_LABEL = dict(AffiliateCommission.Kind.choices)


def _affiliates(account):
    return Affiliate.all_objects.filter(account=account, deleted_at__isnull=True)


def _filters(account):
    return [rb._choice("affiliate", "Afiliado", _affiliates(account).order_by("name").values_list("pk", "name"))]


def _chosen(account, params):
    """O afiliado do filtro, se for desta conta (id inválido ou de outra conta = sem filtro)."""
    value = str(params.get("affiliate") or "")
    return _affiliates(account).filter(pk=value).values_list("pk", flat=True).first() if value else None


def _commissions(account, store, affiliate=None):
    qs = AffiliateCommission.all_objects.filter(account=account, deleted_at__isnull=True)
    qs = qs.filter(store=store) if store is not None else scope_to_allowed(qs)
    return qs.filter(affiliate_id=affiliate) if affiliate else qs


def _sales(account, store, params, affiliate=None):
    qs = rb._sales(account, store, params).filter(affiliate__isnull=False)
    return qs.filter(affiliate_id=affiliate) if affiliate else qs


def _sum(qs, field="amount"):
    return qs.aggregate(v=Coalesce(Sum(field), ZERO))["v"]


def _names(account):
    return dict(_affiliates(account).values_list("pk", "name"))


# ── Desempenho de afiliados ──────────────────────────────────────────────────
def performance(account, store, params):
    start, end = reports.period(params)
    chosen = _chosen(account, params)
    names = _names(account)
    sales = _sales(account, store, params, chosen)
    prev_sales = _sales(account, store, rb._previous(params), chosen)
    all_revenue = _sum(rb._sales(account, store, params), "total")
    by = {r["affiliate_id"]: r for r in sales.values("affiliate_id").annotate(count=Count("id"), revenue=Sum("total"))}
    prev = dict(prev_sales.values("affiliate_id").annotate(v=Sum("total")).values_list("affiliate_id", "v"))
    made = _commissions(account, store, chosen).filter(created_at__range=(start, end)).exclude(status=Status.CANCELLED)
    earned = dict(made.values("affiliate_id").annotate(v=Sum("amount")).values_list("affiliate_id", "v"))
    referred = Customer.all_objects.filter(account=account, deleted_at__isnull=True, affiliate__isnull=False,
                                           affiliated_at__range=(start.date(), end.date()))
    if chosen:
        referred = referred.filter(affiliate_id=chosen)
    new = dict(referred.values("affiliate_id").annotate(n=Count("id")).values_list("affiliate_id", "n"))
    rows = []
    for pk in set(by) | set(earned) | set(new):
        s = by.get(pk, {})
        revenue = s.get("revenue") or ZERO
        rows.append({"name": names.get(pk, "—"), "count": s.get("count", 0), "revenue": revenue,
                     "ticket": rb._ticket(revenue, s.get("count", 0)), "commission": earned.get(pk, ZERO),
                     "customers": new.get(pk, 0), "growth": rb._delta(revenue, prev.get(pk)) or ZERO})
    rows.sort(key=lambda r: -r["revenue"])
    total, count = _sum(sales, "total"), sales.count()
    keys, labels = rb._buckets(params)
    grain = rb._grain(params)
    daily = sales.annotate(day=TruncDate("completed_at")).values("day").annotate(total=Sum("total"))
    best = rows[0] if rows and rows[0]["revenue"] else None
    return rb._report(
        "Desempenho de afiliados", "Quanto cada afiliado trouxe em vendas, quanto gerou de comissão e quantos clientes indicou.",
        params, [
            rb.kpi("Vendido por afiliados", total, previous=_sum(prev_sales, "total")),
            rb.kpi("Parte do faturamento", rb._pct(total, all_revenue), "percent", hint="das vendas do período"),
            rb.kpi("Vendas com afiliado", count, "number", previous=prev_sales.count()),
            rb.kpi("Comissões geradas", sum((r["commission"] for r in rows), ZERO), good="down",
                   hint=f"{rb.pt(rb._pct(sum((r['commission'] for r in rows), ZERO), total))}% do vendido" if total else ""),
            rb.kpi("Clientes indicados", sum(new.values()), "number", hint="novos no período"),
            rb.kpi("Destaque", best["name"] if best else "—", "text",
                   hint=f"{rb.pt(rb._pct(best['revenue'], total))}% do vendido por afiliados" if best else ""),
        ], [
            {"type": "line", "title": f"Vendas de afiliados {rb.GRAIN_WORD[grain]}", "span": "full", "format": "money",
             "grain": grain, "x": labels, "series": [{"name": "Vendido", "values": rb._series(daily, keys, grain, "total")}]},
            {"type": "ranking", "title": "Vendido por afiliado", "span": "half", "format": "money",
             "rows": [{"label": r["name"], "value": r["revenue"], "sub": f"{r['count']} venda(s)"} for r in rows]},
            {"type": "ranking", "title": "Comissão gerada por afiliado", "span": "half", "format": "money",
             "description": "Venda, mensalidade e orçamento; estornos já descontados.",
             "rows": sorted(({"label": r["name"], "value": r["commission"]} for r in rows), key=lambda r: -r["value"])},
            {"type": "table", "title": "Afiliados", "span": "full", "columns": [
                {"key": "name", "label": "Afiliado"}, {"key": "count", "label": "Vendas", "format": "number"},
                {"key": "revenue", "label": "Vendido", "format": "money"},
                {"key": "ticket", "label": "Ticket médio", "format": "money"},
                {"key": "growth", "label": "Crescimento", "format": "percent"},
                {"key": "commission", "label": "Comissão gerada", "format": "money"},
                {"key": "customers", "label": "Clientes indicados", "format": "number"}], "rows": rows},
        ], _filters(account))


# ── Comissões e pagamentos ───────────────────────────────────────────────────
def commissions(account, store, params):
    start, end = reports.period(params)
    today = timezone.localdate()
    chosen = _chosen(account, params)
    names = _names(account)
    base = _commissions(account, store, chosen)
    made = base.filter(created_at__range=(start, end))
    live = made.exclude(status=Status.CANCELLED)
    pending = base.filter(status=Status.PENDING)
    holding, ready = pending.filter(available_on__gt=today), pending.filter(available_on__lte=today)
    paid = base.filter(status=Status.PAID, paid_at__range=(start, end))
    keys, labels = rb._buckets(params)
    grain = rb._grain(params)
    daily = live.annotate(day=TruncDate("created_at")).values("day").annotate(total=Sum("amount"))
    by_kind = live.values("kind").annotate(v=Sum("amount"))
    to_pay = ready.values("affiliate_id").annotate(v=Sum("amount"))
    payouts = (paid.values("payout_id", "affiliate_id").annotate(day=TruncDate("paid_at"), n=Count("id"), total=Sum("amount"))
               .order_by("-day"))
    return rb._report(
        "Comissões e pagamentos", "O que nasceu no período, o que ainda está na garantia, o que já pode ser pago e o que foi pago.",
        params, [
            rb.kpi("Geradas no período", _sum(live), good="down"),
            rb.kpi("A liberar (hoje)", _sum(holding), good="down", hint="ainda no prazo de garantia"),
            rb.kpi("Liberado para pagar (hoje)", _sum(ready), good="down", hint="já passou da garantia"),
            rb.kpi("Pago no período", _sum(paid), good="down"),
            rb.kpi("Canceladas no período", _sum(made.filter(status=Status.CANCELLED)), good="down",
                   hint="venda cancelada, devolução ou baixa desfeita antes do pagamento"),
        ], [
            {"type": "bars", "title": f"Comissões geradas {rb.GRAIN_WORD[grain]}", "span": "full", "format": "money",
             "grain": grain, "x": labels, "series": [{"name": "Geradas", "values": rb._series(daily, keys, grain, "total")}]},
            {"type": "share", "title": "Por origem", "span": "half", "format": "money",
             "rows": [{"label": KIND_LABEL.get(r["kind"], r["kind"]), "value": r["v"]} for r in by_kind]},
            {"type": "ranking", "title": "Liberado para pagar, por afiliado", "span": "half", "format": "money",
             "description": "O que o botão \"Pagar comissões\" do cadastro do afiliado pagaria hoje.",
             "rows": sorted(({"label": names.get(r["affiliate_id"], "—"), "value": r["v"]} for r in to_pay),
                            key=lambda r: -r["value"])},
            {"type": "table", "title": "Pagamentos feitos no período", "span": "full", "columns": [
                {"key": "day", "label": "Data", "format": "date"}, {"key": "affiliate", "label": "Afiliado"},
                {"key": "count", "label": "Comissões", "format": "number"},
                {"key": "total", "label": "Pago", "format": "money"}],
             "rows": [{"day": r["day"], "affiliate": names.get(r["affiliate_id"], "—"), "count": r["n"], "total": r["total"]}
                      for r in payouts[:rb.TABLE_MAX]]},
            {"type": "table", "title": "Comissões do período", "span": "full", "columns": [
                {"key": "date", "label": "Quando", "format": "date"}, {"key": "affiliate", "label": "Afiliado"},
                {"key": "kind", "label": "Origem"}, {"key": "description", "label": "Descrição"},
                {"key": "base", "label": "Base", "format": "money"}, {"key": "amount", "label": "Comissão", "format": "money"},
                {"key": "available_on", "label": "Libera em", "format": "date"}, {"key": "status", "label": "Situação"}],
             "rows": [{"date": timezone.localtime(c.created_at).date(), "affiliate": names.get(c.affiliate_id, "—"),
                       "kind": KIND_LABEL.get(c.kind, c.kind), "description": c.description, "base": c.base_amount,
                       "amount": c.amount, "available_on": c.available_on, "status": _status_label(c, today)}
                      for c in made.order_by("-created_at")[:rb.TABLE_MAX]]},
        ], _filters(account))


def _status_label(row, today):
    if row.status == Status.PENDING:
        return "Liberada" if row.available_on <= today else "A liberar"
    return Status(row.status).label


# ── Clientes indicados ───────────────────────────────────────────────────────
def customers(account, store, params):
    start, end = reports.period(params)
    chosen = _chosen(account, params)
    names = _names(account)
    referred_all = Customer.all_objects.filter(account=account, deleted_at__isnull=True, affiliate__isnull=False)
    if chosen:
        referred_all = referred_all.filter(affiliate_id=chosen)
    new = referred_all.filter(affiliated_at__range=(start.date(), end.date()))
    # O que os clientes indicados (a carteira toda, não só os novos) compraram no período, com ou sem o código.
    bought = rb._sales(account, store, params).filter(customer__in=referred_all)
    per_customer = {r["customer_id"]: r for r in bought.values("customer_id").annotate(n=Count("id"), total=Sum("total"))}
    keys, labels = rb._buckets(params)
    grain = rb._grain(params)
    daily = defaultdict(int)
    for day in new.values_list("affiliated_at", flat=True):
        daily[rb._bucket(day, grain)] += 1
    by_affiliate = new.values("affiliate_id").annotate(n=Count("id"))
    wallet = referred_all.values("affiliate_id").annotate(n=Count("id"))
    buyers = referred_all.filter(pk__in=per_customer.keys())
    table = (referred_all.filter(Q(pk__in=new) | Q(pk__in=per_customer.keys()))
             .order_by("-affiliated_at", "name")[:rb.TABLE_MAX])
    return rb._report(
        "Clientes indicados", "Quem os afiliados trouxeram no período e quanto a carteira de indicados comprou.",
        params, [
            rb.kpi("Indicados no período", new.count(), "number"),
            rb.kpi("Carteira de indicados", referred_all.count(), "number", hint="todos os clientes com afiliado"),
            rb.kpi("Indicados que compraram", buyers.count(), "number", hint="no período"),
            rb.kpi("Compras dos indicados", _sum(bought, "total"), hint=f"{bought.count()} venda(s)"),
            rb.kpi("Ticket dos indicados", rb._ticket(_sum(bought, "total"), bought.count())),
        ], [
            {"type": "bars", "title": f"Clientes indicados {rb.GRAIN_WORD[grain]}", "span": "full", "format": "number",
             "grain": grain, "x": labels, "series": [{"name": "Indicados", "values": [daily[k] for k in keys]}]},
            {"type": "ranking", "title": "Indicados no período, por afiliado", "span": "half", "format": "number",
             "rows": sorted(({"label": names.get(r["affiliate_id"], "—"), "value": r["n"]} for r in by_affiliate),
                            key=lambda r: -r["value"])},
            {"type": "share", "title": "Carteira por afiliado", "span": "half", "format": "number",
             "rows": rb._top([{"label": names.get(r["affiliate_id"], "—"), "value": r["n"]} for r in wallet])},
            {"type": "table", "title": "Clientes", "span": "full", "columns": [
                {"key": "name", "label": "Cliente"}, {"key": "affiliate", "label": "Afiliado"},
                {"key": "affiliated_at", "label": "Indicado em", "format": "date"},
                {"key": "count", "label": "Compras no período", "format": "number"},
                {"key": "total", "label": "Valor no período", "format": "money"}],
             "rows": [{"name": c.name, "affiliate": names.get(c.affiliate_id, "—"), "affiliated_at": c.affiliated_at,
                       "count": per_customer.get(c.pk, {}).get("n", 0),
                       "total": per_customer.get(c.pk, {}).get("total") or ZERO} for c in table]},
        ], _filters(account))
