"""Férias e faltas (CLT), num lugar só: o saldo de férias, as regras ao programar e a situação do funcionário.

Férias (arts. 129 a 145 da CLT):
- PERÍODO AQUISITIVO: a cada 12 meses de casa (contados da admissão) o funcionário ganha férias. O PRAZO para tirar
  (período concessivo) é de 12 meses depois que o período fecha; passou com saldo = VENCIDA (a empresa paga em dobro).
- DIAS DE DIREITO caem com as faltas injustificadas do período (art. 130): até 5 = 30 dias; 6 a 14 = 24; 15 a 23 = 18;
  24 a 32 = 12; mais de 32 = nenhum. Mais de 6 meses afastado pelo INSS no período também tira o direito (art. 133).
- DIVISÃO: em até 3 partes, uma com pelo menos 14 dias e nenhuma com menos de 5 (art. 134 §1º).
- ABONO: pode vender até 1/3 dos dias (art. 143).
- INÍCIO: não nos 2 dias antes do descanso semanal (art. 134 §3º) — com descanso no domingo, nem sexta nem sábado.
- O servidor escolhe o período que as férias consomem: o mais antigo com saldo e já completo no dia em que elas começam.

Faltas e afastamentos: não podem cair por cima de férias nem de outra falta. Descontam do salário a falta injustificada,
o atraso e a suspensão (`DISCOUNTS`).

Situação do funcionário (`sync_status`): "Em férias" nas datas das férias, "Afastado" em licença, INSS ou atestado
longo; volta a "Ativo" depois. Roda ao gravar e todo dia de madrugada (tarefa `starrp.hr_daily`).
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.models import Absence, Employee, Vacation

K = Absence.Kind
DISCOUNTS = {K.UNJUSTIFIED, K.LATE, K.SUSPENSION}
# Tipos que deixam o funcionário "Afastado" enquanto duram (atestado só a partir de 3 dias: um dia de atestado não
# muda a situação dele).
AWAY = {K.LEAVE, K.INSS, K.SUSPENSION}
MEDICAL_AWAY_DAYS = 3
MIN_PART, MIN_LONG_PART, MAX_PARTS = 5, 14, 3


class Problem(BusinessError):
    """Recusa de férias/falta COM o campo: o formulário mostra o motivo embaixo dele."""

    def __init__(self, field, message):
        super().__init__({field: [message]}, code="leave_rule")


def add_years(day, years):
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29/02 em ano que não é bissexto
        return day.replace(year=day.year + years, day=28)


def entitled_days(unjustified):
    """Dias de férias pelas faltas injustificadas do período (art. 130)."""
    for limit, days in ((5, 30), (14, 24), (23, 18), (32, 12)):
        if unjustified <= limit:
            return days
    return 0


def _overlap_days(start, end, rows):
    """Quantos dias de `rows` (com start_date/end_date) caem entre `start` e `end`."""
    total = 0
    for row in rows:
        first, last = max(start, row.start_date), min(end, row.end_date)
        if first <= last:
            total += (last - first).days + 1
    return total


def periods(employee, today=None, *, exclude=None):
    """Os períodos aquisitivos do funcionário, do mais antigo ao atual, com o saldo de cada um.

    Cada item: start, end, deadline (prazo para tirar), unjustified (faltas injustificadas), inss_days, entitled
    (dias de direito), used (dias tirados + vendidos), sold, parts (quantas partes), longest (maior parte), remaining,
    state: "acquiring" (em aquisição), "available" (pode tirar), "expiring" (vence em até 60 dias), "expired" (vencida),
    "done" (tirada) ou "lost" (perdeu o direito). `exclude`: id de férias a não contar (a que está sendo editada).
    """
    today = today or timezone.localdate()
    if not employee.hire_date:
        return []
    absences = list(Absence.all_objects.filter(employee=employee, deleted_at__isnull=True,
                                               kind__in=(K.UNJUSTIFIED, K.INSS)))
    vacations = [v for v in Vacation.all_objects.filter(employee=employee, deleted_at__isnull=True)
                 .exclude(status=Vacation.Status.CANCELED) if not exclude or str(v.pk) != str(exclude)]
    # Até hoje (ou o desligamento); com férias programadas mais à frente, até elas (o período delas aparece).
    stop = employee.termination_date or max([today, *(v.start_date for v in vacations)])
    out, start = [], employee.hire_date
    while start <= stop:
        end = add_years(start, 1) - timedelta(days=1)
        deadline = add_years(end, 1)
        unjustified = _overlap_days(start, end, [a for a in absences if a.kind == K.UNJUSTIFIED])
        inss_days = _overlap_days(start, end, [a for a in absences if a.kind == K.INSS])
        entitled = 0 if inss_days > 180 else entitled_days(unjustified)
        mine = [v for v in vacations if v.period_start == start]
        used = sum(v.days + v.sold_days for v in mine)
        remaining = max(entitled - used, 0)
        if end >= today:
            state = "acquiring"
        elif not entitled:
            state = "lost"
        elif not remaining:
            state = "done"
        elif deadline < today:
            state = "expired"
        elif deadline <= today + timedelta(days=60):
            state = "expiring"
        else:
            state = "available"
        out.append({"start": start, "end": end, "deadline": deadline, "unjustified": unjustified, "inss_days": inss_days,
                    "entitled": entitled, "used": used, "sold": sum(v.sold_days for v in mine), "parts": len(mine),
                    "longest": max((v.days for v in mine), default=0), "remaining": remaining, "state": state})
        start = end + timedelta(days=1)
    return out


STATE_LABEL = {"acquiring": "Em aquisição", "available": "Disponível", "expiring": "Vence em breve",
               "expired": "Vencida (pagar em dobro)", "done": "Tirada", "lost": "Sem direito"}


def summary(employee, today=None):
    """O que a aba "Férias e faltas" do funcionário mostra: os períodos, as próximas férias e as faltas do ano."""
    today = today or timezone.localdate()
    rows = periods(employee, today)
    year_ago = today - timedelta(days=365)
    recent = Absence.all_objects.filter(employee=employee, deleted_at__isnull=True, end_date__gte=year_ago)
    by_kind = {}
    for a in recent:
        days = _overlap_days(year_ago, today, [a])
        if days:
            by_kind.setdefault(a.kind, {"kind": a.kind, "label": a.get_kind_display(), "count": 0, "days": 0, "hours": 0})
            by_kind[a.kind]["count"] += 1
            by_kind[a.kind]["days"] += days
            by_kind[a.kind]["hours"] += float(a.hours or 0)
    upcoming = Vacation.all_objects.filter(employee=employee, deleted_at__isnull=True, end_date__gte=today) \
        .exclude(status=Vacation.Status.CANCELED).order_by("start_date").first()
    first_vacation = add_years(employee.hire_date, 1) if employee.hire_date else None
    return {
        "periods": [{**p, "state_label": STATE_LABEL[p["state"]]} for p in rows],
        "available_days": sum(p["remaining"] for p in rows if p["state"] in ("available", "expiring", "expired")),
        "expired": sum(1 for p in rows if p["state"] == "expired"),
        "next": ({"id": str(upcoming.pk), "start_date": upcoming.start_date, "end_date": upcoming.end_date,
                  "days": upcoming.days} if upcoming else None),
        "first_vacation_from": first_vacation,
        "absences_12m": sorted(by_kind.values(), key=lambda r: -r["days"]),
    }


# ── Conferência ao gravar ────────────────────────────────────────────────────────────────────────────────────────


def _clash(employee, start, end, *, vacation=None, absence=None):
    """Outra férias ou falta do funcionário que cai nas mesmas datas (mensagem pronta), ou None."""
    vacations = Vacation.all_objects.filter(employee=employee, deleted_at__isnull=True, start_date__lte=end,
                                            end_date__gte=start).exclude(status=Vacation.Status.CANCELED)
    if vacation is not None and vacation.pk:
        vacations = vacations.exclude(pk=vacation.pk)
    if other := vacations.first():
        return f"Já tem férias de {other.start_date:%d/%m/%Y} a {other.end_date:%d/%m/%Y} nessas datas."
    absences = Absence.all_objects.filter(employee=employee, deleted_at__isnull=True, start_date__lte=end, end_date__gte=start)
    if absence is not None and absence.pk:
        absences = absences.exclude(pk=absence.pk)
    if other := absences.first():
        return f"Já tem {other.get_kind_display().lower()} em {other.start_date:%d/%m/%Y} nessas datas."
    return None


def _employment(employee, start, field="start_date"):
    if employee.hire_date and start < employee.hire_date:
        raise Problem(field, f"Antes da admissão ({employee.hire_date:%d/%m/%Y}).")
    if employee.termination_date and start > employee.termination_date:
        raise Problem(field, f"Depois do desligamento ({employee.termination_date:%d/%m/%Y}).")


def check_vacation(vacation):
    """Confere as férias pela CLT e preenche `end_date` e `period_start`. Recusa com o campo do problema."""
    employee, start = vacation.employee, vacation.start_date
    if employee.status == Employee.Status.TERMINATED and not employee.termination_date:
        raise Problem("employee", "Funcionário desligado.")
    _employment(employee, start)
    if vacation.days < MIN_PART or vacation.days > 30:
        raise Problem("days", f"De {MIN_PART} a 30 dias (nenhuma parte pode ter menos de {MIN_PART}).")
    if start.weekday() in (4, 5):
        raise Problem("start_date", "Férias não começam na sexta nem no sábado: são os 2 dias antes do descanso "
                                    "semanal (CLT, art. 134).")
    vacation.end_date = start + timedelta(days=vacation.days - 1)
    if vacation.status == Vacation.Status.CANCELED:
        return
    if clash := _clash(employee, start, vacation.end_date, vacation=vacation):
        raise Problem("start_date", clash)

    rows = periods(employee, max(start, timezone.localdate()), exclude=vacation.pk)
    complete = [p for p in rows if p["end"] < start]
    if not complete:
        first = add_years(employee.hire_date, 1)
        raise Problem("start_date", f"Ainda não completou 12 meses de casa: as primeiras férias podem começar a partir "
                                    f"de {first:%d/%m/%Y}.")
    period = next((p for p in complete if p["remaining"] > 0), None)
    if period is None:
        raise Problem("days", "Sem saldo de férias nos períodos completos até essa data.")
    if period["parts"] >= MAX_PARTS:
        raise Problem("days", f"As férias do período {period['start']:%d/%m/%Y} a {period['end']:%d/%m/%Y} já estão "
                              f"divididas em {MAX_PARTS} partes (o máximo).")
    asked = vacation.days + vacation.sold_days
    if asked > period["remaining"]:
        raise Problem("days", f"Saldo do período {period['start']:%d/%m/%Y} a {period['end']:%d/%m/%Y}: "
                              f"{period['remaining']} dias (pedidos {vacation.days} + {vacation.sold_days} vendidos).")
    sell_limit = period["entitled"] // 3
    if vacation.sold_days and period["sold"] + vacation.sold_days > sell_limit:
        already = f" (já vendeu {period['sold']})" if period["sold"] else ""
        raise Problem("sold_days", f"Pode vender até 1/3 dos dias: {sell_limit} neste período{already}.")
    left = period["remaining"] - asked
    if period["parts"] == MAX_PARTS - 1 and left > 0:
        raise Problem("days", f"Esta é a {MAX_PARTS}ª parte (a última): ela precisa fechar o saldo de "
                              f"{period['remaining'] - vacation.sold_days} dias.")
    if max(period["longest"], vacation.days) < MIN_LONG_PART and left < MIN_LONG_PART:
        raise Problem("days", f"Uma das partes precisa ter pelo menos {MIN_LONG_PART} dias. Sobrariam {left} dias "
                              f"neste período: aumente esta parte para {MIN_LONG_PART} ou mais.")
    if 0 < left < MIN_PART:
        raise Problem("days", f"Sobrariam {left} dias no período, e nenhuma parte pode ter menos de {MIN_PART}. "
                              f"Tire {period['remaining'] - vacation.sold_days} dias ou deixe pelo menos {MIN_PART}.")
    vacation.period_start = period["start"]


def check_absence(absence):
    """Confere a falta/afastamento: datas, horas do atraso e se não cai por cima de férias ou de outra falta."""
    if absence.kind == K.LATE:
        absence.end_date = absence.start_date
        if not absence.hours or absence.hours <= 0:
            raise Problem("hours", "Informe quantas horas (ex.: 0,5 para meia hora).")
        if absence.hours > 24:
            raise Problem("hours", "Até 24 horas.")
    else:
        absence.hours = None
        absence.end_date = absence.end_date or absence.start_date
    if absence.end_date < absence.start_date:
        raise Problem("end_date", "O fim vem antes do início.")
    _employment(absence.employee, absence.start_date)
    if clash := _clash(absence.employee, absence.start_date, absence.end_date, absence=absence):
        raise Problem("start_date", clash)


# ── Situação do funcionário ──────────────────────────────────────────────────────────────────────────────────────


def current_status(employee, today=None):
    """Em férias / Afastado / Ativo pelas datas de hoje (desligado continua desligado)."""
    today = today or timezone.localdate()
    if employee.status == Employee.Status.TERMINATED:
        return employee.status
    on_vacation = Vacation.all_objects.filter(employee=employee, deleted_at__isnull=True, start_date__lte=today,
                                              end_date__gte=today).exclude(status=Vacation.Status.CANCELED).exists()
    if on_vacation:
        return Employee.Status.VACATION
    for a in Absence.all_objects.filter(employee=employee, deleted_at__isnull=True, start_date__lte=today, end_date__gte=today):
        if a.kind in AWAY or (a.kind == K.MEDICAL and a.days >= MEDICAL_AWAY_DAYS):
            return Employee.Status.LEAVE
    return Employee.Status.ACTIVE


def sync_status(employee, today=None):
    status = current_status(employee, today)
    if status != employee.status:
        employee.status = status
        employee.save(update_fields=["status", "updated_at"])
    return status


@transaction.atomic
def sync_all(today=None):
    """Tarefa diária: acerta a situação de quem começa ou termina férias/afastamento hoje (e de quem ficou para trás)."""
    today = today or timezone.localdate()
    changed = 0
    for employee in Employee.all_objects.filter(deleted_at__isnull=True).exclude(status=Employee.Status.TERMINATED):
        before = employee.status
        if sync_status(employee, today) != before:
            changed += 1
    return changed
