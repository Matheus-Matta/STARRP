"""Férias e faltas pela CLT: saldo por período aquisitivo, divisão em partes, abono, faltas que tiram dias, datas que
se cruzam, a situação do funcionário acompanhando e os relatórios."""
from datetime import timedelta

from django.utils import timezone

from starrp.models import Employee
from starrp.services import leave

EMP = "/api/v1/hr/employees/"
VAC = "/api/v1/hr/vacations/"
ABS = "/api/v1/hr/absences/"


def _on(ctx):
    ctx.account.extra_modules = ["hr"]
    ctx.account.save()


def _employee(ctx, hire, **extra):
    r = ctx.client().post(EMP, {"name": "João da Silva", "hire_date": str(hire), "salary": "2000.00",
                                "contract_type": "clt", **extra}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _monday(day):
    """A segunda-feira no dia ou depois (férias não começam na sexta nem no sábado)."""
    return day + timedelta(days=(7 - day.weekday()) % 7)


def _vacation(ctx, emp, start, days=30, **extra):
    return ctx.client().post(VAC, {"employee": emp["id"], "start_date": str(start), "days": days, **extra}, format="json")


def _why(r, field):
    """O motivo da recusa no campo (o envelope traz `{campo: [motivo]}`)."""
    assert r.status_code in (400, 422), r.json()
    body = r.json()
    detail = body.get("error", {}).get("message", body) if isinstance(body.get("error"), dict) else body
    value = detail[field]
    return value[0] if isinstance(value, list) else value


def _today():
    return timezone.localdate()


def test_ferias_do_periodo_completo_e_sem_saldo_depois(ctx):
    _on(ctx)
    today = _today()
    hire = leave.add_years(today, -1) - timedelta(days=40)
    emp = _employee(ctx, hire)
    start = _monday(today + timedelta(days=7))
    r = _vacation(ctx, emp, start)
    assert r.status_code == 201, r.json()
    data = r.json()
    assert data["period_start"] == str(hire) and data["end_date"] == str(start + timedelta(days=29))
    assert data["return_date"] == str(start + timedelta(days=30)) and data["situation"] == "Programada"
    r = _vacation(ctx, emp, _monday(start + timedelta(days=40)), days=10)
    assert "Sem saldo" in _why(r, "days")


def test_regras_de_inicio_e_primeiro_ano(ctx):
    _on(ctx)
    today = _today()
    emp = _employee(ctx, today - timedelta(days=100))
    r = _vacation(ctx, emp, _monday(today + timedelta(days=7)))
    assert "12 meses" in _why(r, "start_date")
    old = _employee(ctx, leave.add_years(today, -1) - timedelta(days=40), name="Ana Souza")
    friday = _monday(today + timedelta(days=7)) + timedelta(days=4)
    assert "sexta" in _why(_vacation(ctx, old, friday), "start_date")
    assert "5 a 30" in _why(_vacation(ctx, old, _monday(today + timedelta(days=7)), days=3), "days")
    r = _vacation(ctx, old, str(leave.add_years(today, -1) - timedelta(days=60)))
    assert "admissão" in _why(r, "start_date").lower()


def test_dividir_em_partes_e_vender_um_terco(ctx):
    _on(ctx)
    today = _today()
    emp = _employee(ctx, leave.add_years(today, -1) - timedelta(days=40))
    first = _monday(today + timedelta(days=7))
    assert _vacation(ctx, emp, first, days=10).status_code == 201
    second = _monday(first + timedelta(days=21))
    # 10 + 8 deixaria 12: nenhuma parte chegaria a 14 dias.
    assert "14 dias" in _why(_vacation(ctx, emp, second, days=8), "days")
    # 10 + 17 deixaria 3: menos de 5.
    assert "Sobrariam 3" in _why(_vacation(ctx, emp, second, days=17), "days")
    assert _vacation(ctx, emp, second, days=15).status_code == 201
    third = _monday(second + timedelta(days=28))
    assert "Saldo" in _why(_vacation(ctx, emp, third, days=6), "days")
    assert _vacation(ctx, emp, third, days=5).status_code == 201
    summary = ctx.client().get(f"{EMP}{emp['id']}/leave-summary/").json()
    assert summary["periods"][0]["parts"] == 3 and summary["periods"][0]["remaining"] == 0

    other = _employee(ctx, leave.add_years(today, -1) - timedelta(days=40), name="Ana Souza")
    assert "10" in _why(_vacation(ctx, other, first, days=19, sold_days=11), "sold_days")
    r = _vacation(ctx, other, first, days=20, sold_days=10)
    assert r.status_code == 201, r.json()
    assert ctx.client().get(f"{EMP}{other['id']}/leave-summary/").json()["periods"][0]["remaining"] == 0


def test_faltas_injustificadas_tiram_dias_de_ferias(ctx):
    _on(ctx)
    today = _today()
    hire = leave.add_years(today, -1) - timedelta(days=40)
    emp = _employee(ctx, hire)
    r = ctx.client().post(ABS, {"employee": emp["id"], "kind": "unjustified", "start_date": str(hire + timedelta(days=30)),
                                "end_date": str(hire + timedelta(days=35))}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["days"] == 6 and r.json()["discounts"] is True
    assert ctx.client().get(f"{EMP}{emp['id']}/leave-summary/").json()["periods"][0]["entitled"] == 24
    assert "24 dias" in _why(_vacation(ctx, emp, _monday(today + timedelta(days=7))), "days")
    assert _vacation(ctx, emp, _monday(today + timedelta(days=7)), days=24).status_code == 201


def test_datas_que_se_cruzam_e_atraso(ctx):
    _on(ctx)
    today = _today()
    emp = _employee(ctx, leave.add_years(today, -1) - timedelta(days=40))
    start = _monday(today + timedelta(days=7))
    assert _vacation(ctx, emp, start).status_code == 201
    r = ctx.client().post(ABS, {"employee": emp["id"], "kind": "medical", "start_date": str(start + timedelta(days=3))},
                          format="json")
    assert "férias" in _why(r, "start_date")
    r = ctx.client().post(ABS, {"employee": emp["id"], "kind": "late", "start_date": str(today)}, format="json")
    assert "horas" in _why(r, "hours")
    r = ctx.client().post(ABS, {"employee": emp["id"], "kind": "late", "start_date": str(today), "hours": "0.5",
                                "end_date": str(today + timedelta(days=3))}, format="json")
    assert r.status_code == 201 and r.json()["end_date"] == str(today)
    r = ctx.client().post(ABS, {"employee": emp["id"], "kind": "justified", "start_date": str(today - timedelta(days=5)),
                                "end_date": str(today - timedelta(days=7))}, format="json")
    assert "antes do início" in _why(r, "end_date")


def test_situacao_acompanha_ferias_e_afastamento(ctx):
    _on(ctx)
    today = _today()
    emp = _employee(ctx, leave.add_years(today, -1) - timedelta(days=40))
    r = ctx.client().post(ABS, {"employee": emp["id"], "kind": "inss", "start_date": str(today),
                                "end_date": str(today + timedelta(days=20))}, format="json")
    assert r.status_code == 201, r.json()
    assert Employee.all_objects.get(pk=emp["id"]).status == "leave"
    assert ctx.client().delete(f"{ABS}{r.json()['id']}/").status_code == 204
    assert Employee.all_objects.get(pk=emp["id"]).status == "active"

    start = _monday(today + timedelta(days=7))
    assert _vacation(ctx, emp, start, days=20).status_code == 201
    assert Employee.all_objects.get(pk=emp["id"]).status == "active"
    assert leave.sync_all(start) == 1  # a tarefa da madrugada põe em férias no primeiro dia
    assert Employee.all_objects.get(pk=emp["id"]).status == "vacation"
    assert leave.sync_all(start + timedelta(days=20)) == 1  # e devolve no dia da volta
    assert Employee.all_objects.get(pk=emp["id"]).status == "active"


def test_resumo_com_ferias_vencidas_e_relatorios(ctx):
    _on(ctx)
    today = _today()
    emp = _employee(ctx, leave.add_years(today, -2) - timedelta(days=70))
    summary = ctx.client().get(f"{EMP}{emp['id']}/leave-summary/").json()
    states = [p["state"] for p in summary["periods"]]
    assert states == ["expired", "available", "acquiring"]
    assert summary["available_days"] == 60 and summary["expired"] == 1
    assert summary["periods"][0]["state_label"] == "Vencida (pagar em dobro)"
    ctx.client().post(ABS, {"employee": emp["id"], "kind": "unjustified", "start_date": str(today - timedelta(days=2))},
                      format="json")

    api = ctx.client()
    ferias = api.get("/api/v1/reports/book/ferias/").json()
    kpis = {k["label"]: k["value"] for k in ferias["kpis"]}
    assert kpis["Vencidas"] == 1 and kpis["Dias a tirar"] == 60
    faltas = api.get("/api/v1/reports/book/faltas-e-afastamentos/").json()
    kpis = {k["label"]: k["value"] for k in faltas["kpis"]}
    assert kpis["Faltas injustificadas"] == 1
    assistant = ctx.user("assistente", "hr_assistant")
    assert ctx.client(assistant).get(f"{EMP}{emp['id']}/leave-summary/").status_code == 200


def test_ferias_e_faltas_respeitam_filial_e_modulo(ctx):
    today = _today()
    assert ctx.client().get(VAC).status_code == 403
    _on(ctx)
    emp = _employee(ctx, leave.add_years(today, -1) - timedelta(days=40))
    _vacation(ctx, emp, _monday(today + timedelta(days=7)))
    cashier = ctx.user("caixa", "cashier")
    assert ctx.client(cashier).get(VAC).status_code == 403
    assert ctx.client().get(VAC, {"employee": emp["id"]}).json()["count"] == 1
