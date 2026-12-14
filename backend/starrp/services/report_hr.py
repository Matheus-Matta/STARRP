"""Relatórios do RH (livro de relatórios, grupo RH), no formato padrão de `report_book`.

- Folha de pagamento: salário + encargos + benefícios de cada funcionário, por setor, filial e encargo (só com
  `hr.view_salaries`). É o custo MENSAL de quem estava na empresa no fim do período.
- Quadro de pessoal: quantos são, onde estão, quem entrou e quem saiu (rotatividade), férias, afastamentos,
  experiência e CNH vencendo.
- Recrutamento: candidaturas recebidas, por formulário e situação, e quantas viraram contratação.
- Férias: períodos vencidos e vencendo (pagar em dobro), quem está e quem vai sair de férias.
- Faltas e afastamentos: dias por tipo e por funcionário, horas de atraso e o absenteísmo do período.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from starrp.models import Absence, ContractType, Employee, JobApplication, PayItemKind, Vacation
from starrp.services import hr, leave
from starrp.services import report_book as rb
from starrp.core.tenant import get_allowed_store_ids
from starrp.services.store_access import scope_to_allowed

ZERO = Decimal("0.00")
S = Employee.Status
CONTRACT_LABEL = dict(ContractType.choices)
STATUS_LABEL = dict(S.choices)
APP_LABEL = dict(JobApplication.Status.choices)


def _employees(account, store):
    qs = Employee.all_objects.filter(account=account, deleted_at__isnull=True)
    qs = qs.filter(store=store) if store is not None else scope_to_allowed(qs)
    return qs.select_related("position", "position__department", "department", "store")


def _department(e):
    d = e.department or (e.position.department if e.position_id else None)
    return d.name if d else "Sem setor"


def _filters(account, store):
    rows = _employees(account, store)
    departments = sorted({(str(d.pk), d.name) for e in rows for d in [e.department or (e.position.department if e.position_id else None)] if d},
                         key=lambda kv: kv[1])
    positions = sorted({(str(e.position_id), e.position.name) for e in rows if e.position_id}, key=lambda kv: kv[1])
    return [rb._choice("setor", "Setor", departments), rb._choice("cargo", "Cargo", positions),
            rb._choice("contrato", "Tipo de contrato", ContractType.choices)]


def _filtered(account, store, params):
    qs = _employees(account, store)
    if params.get("setor"):
        qs = qs.filter(Q(department_id=params["setor"]) | Q(department__isnull=True, position__department_id=params["setor"]))
    if params.get("cargo"):
        qs = qs.filter(position_id=params["cargo"])
    if params.get("contrato") in ContractType.values:
        qs = qs.filter(contract_type=params["contrato"])
    return qs


def _on_staff(qs, day):
    """Quem estava na empresa no dia: admitido até ele e não desligado antes dele."""
    return qs.filter(hire_date__lte=day).filter(Q(termination_date__isnull=True) | Q(termination_date__gte=day))


def _clean_ids(params):
    """Filtros que chegam como texto: id inválido vira "sem filtro" (o relatório não quebra)."""
    import uuid

    out = dict(params)
    for key in ("setor", "cargo"):
        try:
            uuid.UUID(str(out.get(key) or ""))
        except ValueError:
            out[key] = ""
    return out


def payroll(account, store, params):
    params = _clean_ids(params)
    start, end = rb._window(params)
    staff = list(_on_staff(_filtered(account, store, params), end).prefetch_related("pay_items"))
    charges = hr.active_charges(account.pk)
    rows, by_department, by_store, by_line = [], defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    totals = {"salary": ZERO, "charges": ZERO, "benefits": ZERO, "total": ZERO}
    for e in staff:
        cost = hr.monthly_cost(e, charges=charges)
        for key in totals:
            totals[key] += cost[key]
        by_department[_department(e)] += cost["total"]
        by_store[e.store.name] += cost["total"]
        for line in cost["lines"]:
            by_line[(line["name"], line["kind"])] += line["amount"]
        rows.append({"number": e.number, "name": str(e), "position": e.position.name if e.position_id else "—",
                     "department": _department(e), "store": e.store.name,
                     "contract": CONTRACT_LABEL.get(e.contract_type, e.contract_type), "salary": cost["salary"],
                     "charges": cost["charges"], "benefits": cost["benefits"], "total": cost["total"]})
    rows.sort(key=lambda r: -r["total"])
    count = len(staff)
    charge_lines = [(k, v) for k, v in by_line.items() if k[1] == PayItemKind.CHARGE]
    benefit_lines = [(k, v) for k, v in by_line.items() if k[1] == PayItemKind.BENEFIT]
    return rb._report(
        "Folha de pagamento", f"Quanto a equipe custa por mês: salário, encargos e benefícios de quem estava na empresa em "
        f"{end.strftime('%d/%m/%Y')}.", params, [
            rb.kpi("Funcionários", count, "number"),
            rb.kpi("Salários", totals["salary"], good="down"),
            rb.kpi("Encargos", totals["charges"], good="down", hint="FGTS, provisões de 13º e férias, INSS..."),
            rb.kpi("Benefícios", totals["benefits"], good="down", hint="vale-transporte, alimentação, plano de saúde..."),
            rb.kpi("Folha total por mês", totals["total"], good="down", hint="salários + encargos + benefícios"),
            rb.kpi("Média por pessoa", (totals["total"] / count).quantize(Decimal("0.01")) if count else ZERO, good="down"),
            rb.kpi("Encargos e benefícios sobre o salário", rb._pct(totals["charges"] + totals["benefits"], totals["salary"]),
                   "percent", good="down", hint="quanto a mais a empresa paga além do salário"),
        ], [
            {"type": "share", "title": "Folha por setor", "span": "half", "format": "money",
             "rows": [{"label": k, "value": v} for k, v in sorted(by_department.items(), key=lambda kv: -kv[1])]},
            {"type": "share", "title": "Folha por filial", "span": "half", "format": "money",
             "rows": [{"label": k, "value": v} for k, v in sorted(by_store.items(), key=lambda kv: -kv[1])]},
            {"type": "ranking", "title": "Encargos", "span": "half", "format": "money", "limit": 12,
             "description": "O que a empresa paga além do salário, por encargo (padrão e dos funcionários).",
             "rows": [{"label": k[0], "value": v} for k, v in sorted(charge_lines, key=lambda kv: -kv[1])]},
            {"type": "ranking", "title": "Benefícios", "span": "half", "format": "money", "limit": 12,
             "rows": [{"label": k[0], "value": v} for k, v in sorted(benefit_lines, key=lambda kv: -kv[1])]},
            {"type": "table", "title": "Quanto cada funcionário custa por mês", "span": "full", "columns": [
                {"key": "number", "label": "Matrícula", "format": "number"}, {"key": "name", "label": "Funcionário"},
                {"key": "position", "label": "Cargo"}, {"key": "department", "label": "Setor"},
                {"key": "store", "label": "Filial"}, {"key": "contract", "label": "Contrato"},
                {"key": "salary", "label": "Salário", "format": "money"},
                {"key": "charges", "label": "Encargos", "format": "money"},
                {"key": "benefits", "label": "Benefícios", "format": "money"},
                {"key": "total", "label": "Total", "format": "money"}],
             "rows": rows[:rb.TABLE_MAX]},
        ], _filters(account, store))


def headcount(account, store, params):
    params = _clean_ids(params)
    start, end = rb._window(params)
    today = timezone.localdate()
    everyone = _filtered(account, store, params)
    now = list(_on_staff(everyone, end))
    at_start = _on_staff(everyone, start).count()
    hired = everyone.filter(hire_date__range=(start, end))
    left = everyone.filter(termination_date__range=(start, end))
    prev_start, prev_end = rb._window(rb._previous(params))
    hired_before = everyone.filter(hire_date__range=(prev_start, prev_end)).count()
    left_before = everyone.filter(termination_date__range=(prev_start, prev_end)).count()
    average = (at_start + len(now)) / 2
    turnover = rb._pct((hired.count() + left.count()) / 2, average) if average else ZERO
    tenure = [((end - e.hire_date).days / 365.25) for e in now]
    tenure_avg = Decimal(str(round(sum(tenure) / len(tenure), 1))) if tenure else None
    status_now = Counter(e.status for e in now)

    grain, (keys, labels) = rb._grain(params), rb._buckets(params)
    in_series = rb._series([{"day": d, "v": 1} for d in hired.values_list("hire_date", flat=True)], keys, grain, "v")
    out_series = rb._series([{"day": d, "v": 1} for d in left.values_list("termination_date", flat=True)], keys, grain, "v")
    soon = today + timedelta(days=30)
    alerts = []
    for e in now:
        if e.experience_ends_at and today <= e.experience_ends_at <= soon:
            alerts.append({"name": str(e), "what": "Fim do contrato de experiência", "date": e.experience_ends_at})
        if e.cnh_expires_at and e.cnh_expires_at <= soon:
            alerts.append({"name": str(e), "what": "CNH vencida" if e.cnh_expires_at < today else "CNH vencendo",
                           "date": e.cnh_expires_at})
        if e.birth_date and e.birth_date.month == today.month:
            alerts.append({"name": str(e), "what": "Aniversário no mês", "date": e.birth_date.replace(year=today.year)})
    alerts.sort(key=lambda a: a["date"])
    moves = ([{"date": e.hire_date, "name": str(e), "what": "Admissão", "position": e.position.name if e.position_id else "—",
               "reason": ""} for e in hired]
             + [{"date": e.termination_date, "name": str(e), "what": "Desligamento",
                 "position": e.position.name if e.position_id else "—", "reason": e.termination_reason} for e in left])
    moves.sort(key=lambda m: m["date"], reverse=True)

    return rb._report("Quadro de pessoal", "Quantos são, onde estão, quem entrou e quem saiu no período.", params, [
        rb.kpi("Na empresa", len(now), "number", hint=f"em {end.strftime('%d/%m/%Y')}"),
        rb.kpi("Admissões", hired.count(), "number", previous=hired_before),
        rb.kpi("Desligamentos", left.count(), "number", previous=left_before, good="down"),
        rb.kpi("Rotatividade", turnover, "percent", good="down", hint="média de admissões e desligamentos sobre o quadro médio"),
        rb.kpi("Em férias", status_now.get(S.VACATION, 0), "number"),
        rb.kpi("Afastados", status_now.get(S.LEAVE, 0), "number", good="down"),
        rb.kpi("Tempo médio de casa", tenure_avg, "decimal", hint="anos"),
    ], [
        {"type": "bars", "title": f"Admissões e desligamentos {rb.GRAIN_WORD[grain]}", "span": "full", "format": "number",
         "grain": grain, "x": labels,
         "series": [{"name": "Admissões", "values": in_series}, {"name": "Desligamentos", "values": out_series}]},
        {"type": "share", "title": "Por setor", "span": "half", "format": "number",
         "rows": [{"label": k, "value": v} for k, v in Counter(_department(e) for e in now).most_common()]},
        {"type": "share", "title": "Por tipo de contrato", "span": "half", "format": "number",
         "rows": [{"label": CONTRACT_LABEL.get(k, k), "value": v} for k, v in Counter(e.contract_type for e in now).most_common()]},
        {"type": "ranking", "title": "Por cargo", "span": "half", "format": "number", "limit": 12,
         "rows": [{"label": k, "value": v} for k, v in
                  Counter(e.position.name if e.position_id else "Sem cargo" for e in now).most_common()]},
        {"type": "share", "title": "Por filial", "span": "half", "format": "number",
         "rows": [{"label": k, "value": v} for k, v in Counter(e.store.name for e in now).most_common()]},
        {"type": "table", "title": "Atenção nos próximos 30 dias", "span": "full", "columns": [
            {"key": "date", "label": "Data", "format": "date"}, {"key": "name", "label": "Funcionário"},
            {"key": "what", "label": "O quê"}],
         "rows": alerts[:rb.TABLE_MAX]},
        {"type": "table", "title": "Admissões e desligamentos do período", "span": "full", "columns": [
            {"key": "date", "label": "Data", "format": "date"}, {"key": "what", "label": "Movimento"},
            {"key": "name", "label": "Funcionário"}, {"key": "position", "label": "Cargo"},
            {"key": "reason", "label": "Motivo"}],
         "rows": moves[:rb.TABLE_MAX]},
    ], _filters(account, store))


def recruiting(account, store, params):
    start, end = rb._window(params)
    qs = JobApplication.all_objects.filter(account=account, deleted_at__isnull=True).select_related("form")
    allowed = get_allowed_store_ids()
    if store is not None:
        qs = qs.filter(Q(form__store=store) | Q(form__store__isnull=True))
    elif allowed is not None:
        qs = qs.filter(Q(form__store__in=allowed) | Q(form__store__isnull=True))
    if params.get("formulario"):
        try:
            import uuid

            qs = qs.filter(form_id=uuid.UUID(str(params["formulario"])))
        except ValueError:
            pass
    forms = sorted({(str(a.form_id), a.form.title) for a in qs}, key=lambda kv: kv[1])
    period = qs.filter(created_at__date__range=(start, end))
    prev_start, prev_end = rb._window(rb._previous(params))
    before = qs.filter(created_at__date__range=(prev_start, prev_end)).count()
    total = period.count()
    status = Counter(period.values_list("status", flat=True))
    hired = status.get(JobApplication.Status.HIRED, 0)
    waiting = qs.filter(status=JobApplication.Status.NEW).count()
    grain, (keys, labels) = rb._grain(params), rb._buckets(params)
    series = rb._series(period.annotate(day=TruncDate("created_at")).values("day").annotate(v=Count("id")), keys, grain, "v")
    per_form = Counter(a.form.title for a in period)
    return rb._report("Recrutamento", "Candidaturas recebidas pelo \"Trabalhe conosco\" e quantas viraram contratação.", params, [
        rb.kpi("Candidaturas", total, "number", previous=before),
        rb.kpi("Contratados", hired, "number"),
        rb.kpi("Aproveitamento", rb._pct(hired, total), "percent", hint="das candidaturas do período, quantas contratadas"),
        rb.kpi("Esperando análise", waiting, "number", good="down", hint="novas, de qualquer data"),
    ], [
        {"type": "bars", "title": f"Candidaturas {rb.GRAIN_WORD[grain]}", "span": "full", "format": "number", "grain": grain,
         "x": labels, "series": [{"name": "Candidaturas", "values": series}]},
        {"type": "share", "title": "Situação", "span": "half", "format": "number",
         "rows": [{"label": APP_LABEL.get(k, k), "value": v} for k, v in status.most_common()]},
        {"type": "ranking", "title": "Por formulário", "span": "half", "format": "number", "limit": 12,
         "rows": [{"label": k, "value": v} for k, v in per_form.most_common()]},
        {"type": "table", "title": "Candidaturas do período", "span": "full", "columns": [
            {"key": "date", "label": "Recebida", "format": "date"}, {"key": "name", "label": "Candidato"},
            {"key": "form", "label": "Formulário"}, {"key": "status", "label": "Situação"}],
         "rows": [{"date": timezone.localtime(a.created_at).date(), "name": a.name, "form": a.form.title,
                   "status": APP_LABEL.get(a.status, a.status)} for a in period.order_by("-created_at")[:rb.TABLE_MAX]]},
    ], [rb._choice("formulario", "Formulário", forms)])


def vacations(account, store, params):
    """Férias: o que vence (e já venceu), quem está e quem vai sair de férias. Os prazos são de hoje; as férias
    listadas, as que caem no período escolhido."""
    params = _clean_ids(params)
    start, end = rb._window(params)
    today = timezone.localdate()
    staff = list(_on_staff(_filtered(account, store, params), today))
    due, available = [], 0
    for e in staff:
        for p in leave.periods(e, today):
            if p["state"] in ("available", "expiring", "expired"):
                available += p["remaining"]
                due.append({"name": str(e), "period": f"{p['start']:%d/%m/%Y} a {p['end']:%d/%m/%Y}",
                            "deadline": p["deadline"], "remaining": p["remaining"],
                            "state": leave.STATE_LABEL[p["state"]], "_state": p["state"]})
    due.sort(key=lambda r: r["deadline"])
    ids = [e.pk for e in staff]
    alive = Vacation.all_objects.filter(account=account, employee_id__in=ids, deleted_at__isnull=True) \
        .exclude(status=Vacation.Status.CANCELED).select_related("employee")
    in_window = alive.filter(start_date__lte=end, end_date__gte=start).order_by("start_date")
    now = alive.filter(start_date__lte=today, end_date__gte=today).count()
    soon = alive.filter(start_date__gt=today, start_date__lte=today + timedelta(days=30)).count()
    grain, (keys, labels) = rb._grain(params), rb._buckets(params)
    days_rows = []
    for v in in_window:  # dias de férias que caem em cada pedaço do período
        day = max(v.start_date, start)
        while day <= min(v.end_date, end):
            days_rows.append({"day": day, "v": 1})
            day += timedelta(days=1)
    return rb._report("Férias", "O que vence, quem está e quem vai sair de férias.", params, [
        rb.kpi("Vencidas", sum(1 for r in due if r["_state"] == "expired"), "number", good="down",
               hint="períodos com o prazo passado: a empresa paga em dobro"),
        rb.kpi("Vencem em 60 dias", sum(1 for r in due if r["_state"] == "expiring"), "number", good="down"),
        rb.kpi("Dias a tirar", available, "number", good="down", hint="saldo dos períodos completos de quem está na empresa"),
        rb.kpi("Em férias hoje", now, "number"),
        rb.kpi("Saem nos próximos 30 dias", soon, "number"),
        rb.kpi("Férias no período", in_window.count(), "number"),
    ], [
        {"type": "bars", "title": f"Pessoas em férias {rb.GRAIN_WORD[grain]} (dias)", "span": "full", "format": "number",
         "grain": grain, "x": labels, "series": [{"name": "Dias de férias", "values": rb._series(days_rows, keys, grain, "v")}]},
        {"type": "table", "title": "Prazos: vencidas e a tirar", "span": "full", "columns": [
            {"key": "deadline", "label": "Prazo", "format": "date"}, {"key": "name", "label": "Funcionário"},
            {"key": "period", "label": "Período aquisitivo"}, {"key": "remaining", "label": "Dias", "format": "number"},
            {"key": "state", "label": "Situação"}],
         "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in due][:rb.TABLE_MAX]},
        {"type": "table", "title": "Férias no período", "span": "full", "columns": [
            {"key": "start", "label": "Início", "format": "date"}, {"key": "end", "label": "Fim", "format": "date"},
            {"key": "name", "label": "Funcionário"}, {"key": "days", "label": "Dias", "format": "number"},
            {"key": "sold", "label": "Vendidos", "format": "number"}],
         "rows": [{"start": v.start_date, "end": v.end_date, "name": str(v.employee), "days": v.days, "sold": v.sold_days}
                  for v in in_window[:rb.TABLE_MAX]]},
    ], _filters(account, store))


def absences(account, store, params):
    """Faltas e afastamentos do período: dias por tipo e por pessoa, horas de atraso e o absenteísmo."""
    params = _clean_ids(params)
    start, end = rb._window(params)
    everyone = _filtered(account, store, params)
    rows = list(Absence.all_objects.filter(account=account, employee__in=everyone, deleted_at__isnull=True,
                                           start_date__lte=end, end_date__gte=start).select_related("employee"))
    prev_start, prev_end = rb._window(rb._previous(params))
    before = Absence.all_objects.filter(account=account, employee__in=everyone, deleted_at__isnull=True,
                                        start_date__lte=prev_end, end_date__gte=prev_start)
    K = Absence.Kind

    def days_in(a, first=start, last=end):
        return max((min(a.end_date, last) - max(a.start_date, first)).days + 1, 0)

    by_kind, by_person, day_rows = Counter(), Counter(), []
    for a in rows:
        if a.kind == K.LATE:
            continue
        n = days_in(a)
        by_kind[a.get_kind_display()] += n
        by_person[str(a.employee)] += n
        day = max(a.start_date, start)
        while day <= min(a.end_date, end):
            day_rows.append({"day": day, "v": 1})
            day += timedelta(days=1)
    unjustified = sum(days_in(a) for a in rows if a.kind == K.UNJUSTIFIED)
    unjustified_before = sum(days_in(a, prev_start, prev_end) for a in before if a.kind == K.UNJUSTIFIED)
    medical = sum(days_in(a) for a in rows if a.kind == K.MEDICAL)
    late_hours = sum((a.hours or 0) for a in rows if a.kind == K.LATE)
    staff = _on_staff(everyone, end).count()
    span = (end - start).days + 1
    absent = sum(by_kind.values())
    grain, (keys, labels) = rb._grain(params), rb._buckets(params)
    return rb._report("Faltas e afastamentos", "Quem faltou, por quê, e quanto isso pesa na equipe.", params, [
        rb.kpi("Faltas injustificadas", unjustified, "number", previous=unjustified_before, good="down", hint="dias"),
        rb.kpi("Atestados", medical, "number", good="down", hint="dias"),
        rb.kpi("Atrasos", Decimal(str(late_hours)).quantize(Decimal("0.1")), "decimal", good="down", hint="horas"),
        rb.kpi("Dias fora no total", absent, "number", good="down", hint="faltas, atestados, licenças e afastamentos"),
        rb.kpi("Absenteísmo", rb._pct(absent, staff * span) if staff else ZERO, "percent", good="down",
               hint="dias fora sobre os dias do período de quem está na empresa"),
    ], [
        {"type": "bars", "title": f"Dias fora {rb.GRAIN_WORD[grain]}", "span": "full", "format": "number", "grain": grain,
         "x": labels, "series": [{"name": "Dias fora", "values": rb._series(day_rows, keys, grain, "v")}]},
        {"type": "share", "title": "Por tipo (dias)", "span": "half", "format": "number",
         "rows": [{"label": k, "value": v} for k, v in by_kind.most_common()]},
        {"type": "ranking", "title": "Por funcionário (dias)", "span": "half", "format": "number", "limit": 12,
         "rows": [{"label": k, "value": v} for k, v in by_person.most_common()]},
        {"type": "table", "title": "Lançamentos do período", "span": "full", "columns": [
            {"key": "start", "label": "Início", "format": "date"}, {"key": "end", "label": "Fim", "format": "date"},
            {"key": "name", "label": "Funcionário"}, {"key": "kind", "label": "Tipo"},
            {"key": "amount", "label": "Dias/horas"}, {"key": "reason", "label": "Motivo"}],
         "rows": [{"start": a.start_date, "end": a.end_date, "name": str(a.employee), "kind": a.get_kind_display(),
                   "amount": f"{a.hours} h" if a.kind == K.LATE else f"{a.days} dia(s)", "reason": a.reason}
                  for a in sorted(rows, key=lambda a: a.start_date, reverse=True)][:rb.TABLE_MAX]},
    ], _filters(account, store))
