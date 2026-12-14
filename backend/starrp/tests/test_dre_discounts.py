"""DRE e listas do financeiro com desconto nas parcelas: o faturamento e o "a receber" valem pelo combinado (total
cheio − desconto), e os links da DRE abrem as listas só com o que entra no relatório."""
from decimal import Decimal

import pytest
from django.utils import timezone

from starrp.models import FinancialAccount, FinancialCategory, FinancialTransaction
from starrp.services import dre, finance

D = Decimal


@pytest.fixture
def fin(ctx):
    ctx.account.extra_modules = ["finance"]
    ctx.account.save()
    ctx.bank = FinancialAccount.all_objects.get(account=ctx.account, name="Banco principal")
    ctx.services = FinancialCategory.all_objects.create(account=ctx.account, name="Serviços", kind="income")
    return ctx


def _title(ctx, total="300.00", discount="30.00", **extra):
    today = timezone.localdate()
    plan = [{"due_date": today, "amount": D("100.00"), "discount": D(discount)},
            {"due_date": today, "amount": D("200.00"), "discount": D("0")}]
    return finance.create_title(store=ctx.store, kind="receivable", description="Manutenção", total=D(total),
                                category=ctx.services, user=ctx.admin, plan=plan, **extra)


def _line(data, name):
    return next((r["amount"] for r in data["other_revenue"] if r["category"] == name), None)


def test_dre_conta_a_receber_pelo_valor_com_desconto(fin):
    _title(fin)
    data = dre.build(fin.account, fin.store, {})

    assert _line(data, "Serviços") == D("270.00")
    assert data["other_revenue_total"] == D("270.00")
    # O desconto não vira despesa: já saiu da receita (antes: receita 300 e "Descontos concedidos" 30).
    assert not any(e["category"] == "Descontos concedidos" for e in data["expenses"])


def test_desconto_dado_na_baixa_abate_a_receita_e_desfazer_volta(fin):
    title = _title(fin, discount="0")
    part = title.installments.get(number=1)
    finance.settle(part, fin.bank, D("90.00"), fin.admin, discount=D("10.00"))
    assert dre.build(fin.account, fin.store, {})["other_revenue_total"] == D("290.00")

    finance.unsettle(part, fin.admin, "lançado errado")
    assert dre.build(fin.account, fin.store, {})["other_revenue_total"] == D("300.00")


def test_lista_de_contas_a_receber_mostra_liquido_e_recebido(fin):
    title = _title(fin)
    finance.settle(title.installments.get(number=1), fin.bank, D("70.00"), fin.admin)

    row = fin.client().get(f"/api/v1/finance/titles/{title.pk}/").json()
    assert D(row["total"]) == D("300.00")
    assert D(row["discount_total"]) == D("30.00")
    assert D(row["net_total"]) == D("270.00")
    assert D(row["paid_total"]) == D("70.00")
    assert D(row["open_amount"]) == D("200.00")
    first = next(i for i in row["installments"] if i["number"] == 1)
    assert D(first["net_amount"]) == D("70.00")


def test_links_da_dre_filtram_so_o_que_entra_no_relatorio(fin):
    kept = _title(fin)
    cancelled = _title(fin)
    finance.cancel_title(cancelled, fin.admin)
    FinancialTransaction.all_objects.create(account=fin.account, financial_account=fin.bank, kind="in", amount=D("50"),
                                            description="Consultoria", category=fin.services, date=timezone.localdate())
    FinancialTransaction.all_objects.create(account=fin.account, financial_account=fin.bank, kind="in", amount=D("80"),
                                            description="Sem categoria", date=timezone.localdate())
    today = timezone.localdate().isoformat()
    api = fin.client()

    titles = api.get("/api/v1/finance/titles/", {"in_revenue": "1", "issue_date__gte": today,
                                                 "issue_date__lte": today}).json()["results"]
    assert [t["id"] for t in titles] == [str(kept.pk)]
    txs = api.get("/api/v1/finance/transactions/", {"in_revenue": "1", "date__gte": today,
                                                    "date__lte": today}).json()["results"]
    assert [t["description"] for t in txs] == ["Consultoria"]

    report = api.get("/api/v1/reports/book/dre/").json()
    blocks = {b["title"]: b for b in report["blocks"]}
    receivable = blocks["Contas a receber no período"]
    assert receivable["link"]["path"] == "/cadastros/contas-a-receber"
    assert receivable["link"]["query"]["in_revenue"] == "1"
    assert [D(r["net"]) for r in receivable["rows"]] == [D("270.00")]
    assert blocks["Vendas no período"]["link"]["query"]["status"] == "completed"
    assert [r["description"] for r in blocks["Entradas avulsas de receita"]["rows"]] == ["Consultoria"]


def test_filtro_de_periodo_das_vendas_inclui_o_ultimo_dia(fin):
    today = timezone.localdate().isoformat()
    resp = fin.client().get("/api/v1/sales/", {"completed_at__date__gte": today, "completed_at__date__lte": today})
    assert resp.status_code == 200
