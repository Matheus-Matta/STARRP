"""Contas a pagar/receber: parcelas editadas à mão (vencimento, valor e desconto de cada uma) e a exclusão do título
cancelado, que exige usuário e senha de quem pode excluir no financeiro."""
from decimal import Decimal

import pytest

from starrp.models import AuditLog, FinancialAccount, FinancialTitle, Installment
from starrp.services import dre

T = "/api/v1/finance/titles/"


@pytest.fixture
def fin(ctx):
    ctx.account.extra_modules = ["finance"]
    ctx.account.save()
    ctx.bank = FinancialAccount.all_objects.get(account=ctx.account, name="Banco principal")
    return ctx


def _plan(*rows):
    return [{"due_date": d, "amount": a, "discount": x} for d, a, x in rows]


def _create(api, **extra):
    body = {"kind": "payable", "description": "Fornecedor X", "total": "300.00", "issue_date": "2026-11-05",
            "payment_mode": "installments", "installment_count": 3, "first_due": "2026-12-10", **extra}
    return api.post(T, body, format="json")


def test_cria_com_as_parcelas_editadas_e_desconto_em_algumas(fin):
    api = fin.client()
    r = _create(api, installment_plan=_plan(("2027-01-10", "120.00", "0"), ("2026-12-10", "90.00", "10.00"),
                                            ("2027-02-10", "90.00", "10.00")))

    assert r.status_code == 201, r.json()
    parts = r.json()["installments"]
    # Numeradas pela ordem de vencimento; o desconto já abate o saldo.
    assert [(p["number"], p["due_date"], p["amount"], p["discount"], p["balance"]) for p in parts] == [
        (1, "2026-12-10", "90.00", "10.00", "80.00"), (2, "2027-01-10", "120.00", "0.00", "120.00"),
        (3, "2027-02-10", "90.00", "10.00", "80.00")]
    assert r.json()["open_amount"] == "280.00"


@pytest.mark.parametrize(("rows", "message"), [
    ((("2026-12-10", "100.00", "0"), ("2027-01-10", "100.00", "0")), "somam"),
    ((("2026-12-10", "300.00", "300.00"),), "desconto"),
])
def test_plano_que_nao_fecha_o_total_ou_desconto_do_tamanho_da_parcela_e_recusado(fin, rows, message):
    r = _create(fin.client(), installment_plan=_plan(*rows))

    assert r.status_code == 422 and message in str(r.json())
    assert not FinancialTitle.all_objects.filter(account=fin.account).exists()


def test_edita_as_parcelas_sem_baixa_e_mantem_a_paga(fin):
    api = fin.client()
    title = _create(api).json()
    first, second, third = title["installments"]
    api.post(f"/api/v1/finance/installments/{first['id']}/settle/",
             {"financial_account": str(fin.bank.pk), "amount": "100.00"}, format="json")

    # A 2ª muda de data e ganha desconto; a 3ª sai; entram duas novas.
    r = api.post(f"{T}{title['id']}/replan/", {"installments": [
        {"id": second["id"], "due_date": "2026-12-20", "amount": "100.00", "discount": "5.00"},
        {"due_date": "2027-02-20", "amount": "50.00"}, {"due_date": "2027-01-20", "amount": "50.00"}]}, format="json")

    assert r.status_code == 200, r.json()
    parts = r.json()["installments"]
    assert [(p["number"], p["due_date"], p["amount"], p["discount"], p["status"]) for p in parts] == [
        (1, "2026-12-10", "100.00", "0.00", "paid"), (2, "2026-12-20", "100.00", "5.00", "open"),
        (3, "2027-01-20", "50.00", "0.00", "open"), (4, "2027-02-20", "50.00", "0.00", "open")]
    assert parts[1]["id"] == second["id"]
    assert Installment.all_objects.get(pk=third["id"]).deleted_at is not None
    assert r.json()["open_amount"] == "195.00" and r.json()["total"] == "300.00"
    log = AuditLog.all_objects.filter(object_id=title["id"], reason="Parcelas editadas").get()
    assert "(-5.00)" in log.changes["fields"][0]["to"]


def test_edicao_nao_mexe_na_parcela_paga_nem_muda_o_total(fin):
    api = fin.client()
    title = _create(api).json()
    first, second, third = title["installments"]
    api.post(f"/api/v1/finance/installments/{first['id']}/settle/",
             {"financial_account": str(fin.bank.pk), "amount": "100.00"}, format="json")

    paid = api.post(f"{T}{title['id']}/replan/", {"installments": [
        {"id": first["id"], "due_date": "2026-12-10", "amount": "100.00"},
        {"id": second["id"], "due_date": "2027-01-10", "amount": "200.00"}]}, format="json")
    total = api.post(f"{T}{title['id']}/replan/", {"installments": [
        {"id": second["id"], "due_date": "2027-01-10", "amount": "250.00"}]}, format="json")

    assert paid.status_code == 409 and total.status_code == 422
    assert Installment.all_objects.get(pk=third["id"]).deleted_at is None


def test_titulo_de_venda_nao_tem_parcelas_editadas_nem_e_excluido(fin):
    product = fin.product(price="100.00", track_stock=False)
    api = fin.client()
    sale = api.post("/api/v1/sales/", {}, format="json").json()
    api.post(f"/api/v1/sales/{sale['id']}/items/", {"variant": str(product.pk), "quantity": "1"}, format="json")
    api.post(f"/api/v1/sales/{sale['id']}/checkout/", {"payments": [
        {"nsu": "1", "method": str(fin.methods["credit_card"].pk), "amount": "100.00"}]}, format="json")
    title = FinancialTitle.all_objects.get(sale_id=sale["id"])
    part = title.installments.get()

    r = api.post(f"{T}{title.pk}/replan/", {"installments": [
        {"id": str(part.pk), "due_date": "2027-01-10", "amount": str(title.total), "discount": "10.00"}]}, format="json")

    assert r.status_code == 409 and r.json()["error"]["code"] == "title_from_document"
    part.refresh_from_db()
    assert part.discount == 0


def test_desfazer_baixa_mantem_o_desconto_combinado_e_a_dre_conta_ele(fin):
    api = fin.client()
    title = _create(api, installment_plan=_plan(("2026-12-10", "150.00", "15.00"),
                                                ("2027-01-10", "150.00", "0"))).json()
    first = title["installments"][0]
    api.post(f"/api/v1/finance/installments/{first['id']}/settle/",
             {"financial_account": str(fin.bank.pk), "amount": "130.00", "discount": "5.00"}, format="json")
    part = Installment.all_objects.get(pk=first["id"])
    assert part.discount == Decimal("20.00") and part.status == "paid"

    api.post(f"/api/v1/finance/installments/{first['id']}/unsettle/", {"reason": "errado"}, format="json")
    part.refresh_from_db()

    assert part.discount == Decimal("15.00") and part.balance == Decimal("135.00") and part.status == "open"
    # O combinado vai no mês da parcela (10/12), como o valor dela; a emissão (novembro) não leva nada.
    _, obtained = dre._settlements(fin.account, fin.store, *_month(2026, 12))[FinancialTitle.Kind.PAYABLE]
    assert obtained == Decimal("15.00")
    assert dre._settlements(fin.account, fin.store, *_month(2026, 11))[FinancialTitle.Kind.PAYABLE][1] == 0


def _month(year, month):
    from datetime import datetime

    return datetime(year, month, 1), datetime(year, month, 30, 23, 59)


# --- exclusão do título cancelado ---------------------------------------------------------------------------------

def _cancelled(fin, api):
    title = _create(api).json()
    assert api.post(f"{T}{title['id']}/cancel/", {}, format="json").status_code == 200
    return title


def test_so_exclui_depois_de_cancelar(fin):
    api = fin.client()
    title = _create(api).json()

    r = api.post(f"{T}{title['id']}/remove/", {"reason": "duplicado",
                                               "approval": {"username": fin.admin.username, "password": "senha123"}},
                 format="json")

    assert r.status_code == 409 and r.json()["error"]["code"] == "title_not_cancelled"


def test_exclusao_exige_senha_mesmo_de_quem_tem_a_permissao(fin):
    api = fin.client()
    title = _cancelled(fin, api)

    alone = api.post(f"{T}{title['id']}/remove/", {"reason": "duplicado"}, format="json")
    wrong = api.post(f"{T}{title['id']}/remove/", {"reason": "duplicado",
                                                   "approval": {"username": fin.admin.username, "password": "errada"}},
                     format="json")

    assert alone.status_code == 403 and alone.json()["error"]["code"] == "approval_required"
    assert wrong.status_code == 403 and wrong.json()["error"]["code"] == "approval_invalid"
    assert FinancialTitle.all_objects.filter(pk=title["id"], deleted_at__isnull=True).exists()


def test_senha_do_caixa_e_autorizador_sem_permissao_de_excluir_nao_valem(fin):
    fin.store.set_cash_action_password("1234")
    fin.store.save()
    fin.user("compras", "comprador")  # vê o financeiro, não exclui
    api = fin.client()
    title = _cancelled(fin, api)

    cash = api.post(f"{T}{title['id']}/remove/", {"reason": "x", "approval": {"cash_password": "1234"}}, format="json")
    buyer = api.post(f"{T}{title['id']}/remove/", {"reason": "x",
                                                   "approval": {"username": "compras", "password": "senha123"}},
                     format="json")

    assert cash.status_code == 403 and buyer.status_code == 403
    assert buyer.json()["error"]["code"] == "approval_invalid"
    assert FinancialTitle.all_objects.filter(pk=title["id"], deleted_at__isnull=True).exists()


def test_quem_so_ve_o_financeiro_nao_pede_exclusao(fin):
    title = _cancelled(fin, fin.client())
    buyer = fin.user("compras", "comprador")

    r = fin.client(buyer).post(f"{T}{title['id']}/remove/", {
        "reason": "x", "approval": {"username": fin.admin.username, "password": "senha123"}}, format="json")

    assert r.status_code == 403
    assert FinancialTitle.all_objects.filter(pk=title["id"], deleted_at__isnull=True).exists()


def test_assistente_pede_e_o_gerente_autoriza_a_exclusao(fin):
    assistant = fin.user("assistente", "finance_assistant")
    boss = fin.user("chefe", "financeiro")
    api = fin.client(assistant)
    title = _cancelled(fin, api)

    no_reason = api.post(f"{T}{title['id']}/remove/", {"approval": {"username": "chefe", "password": "senha123"}},
                         format="json")
    r = api.post(f"{T}{title['id']}/remove/", {"reason": "lançado em dobro",
                                                "approval": {"username": "chefe", "password": "senha123"}},
                 format="json")

    assert no_reason.status_code == 422
    assert r.status_code == 204
    assert not FinancialTitle.all_objects.filter(pk=title["id"], deleted_at__isnull=True).exists()
    assert not Installment.all_objects.filter(title_id=title["id"], deleted_at__isnull=True).exists()
    assert api.get(f"{T}{title['id']}/").status_code == 404
    log = AuditLog.all_objects.get(object_id=title["id"], action=AuditLog.Action.DELETED)
    assert log.actor_id == assistant.pk and log.reason == "lançado em dobro" and log.metadata["approved_by"] == boss.pk


def test_a_propria_senha_certa_diz_o_motivo_de_verdade(fin):
    """Digitando a PRÓPRIA senha não há o que esconder: sem permissão ou superusuário, a mensagem diz o motivo
    (para a senha de um colega continua a resposta única de "inválidos")."""
    import pytest as _pytest

    from starrp.core.errors import ApprovalRequired
    from starrp.services.approvals import authorize_with_password

    buyer = fin.user("compras", "comprador")  # vê o financeiro, não exclui
    with _pytest.raises(ApprovalRequired) as own:
        authorize_with_password(buyer, fin.account, "finance.delete", {"username": "compras", "password": "senha123"})
    assert own.value.detail.code == "approval_forbidden" and "não tem a permissão" in str(own.value.detail)
    with _pytest.raises(ApprovalRequired) as wrong:
        authorize_with_password(buyer, fin.account, "finance.delete", {"username": "compras", "password": "errada"})
    assert wrong.value.detail.code == "approval_invalid"
    with _pytest.raises(ApprovalRequired) as colleague:  # senha certa de OUTRO sem permissão: resposta única
        authorize_with_password(fin.admin, fin.account, "finance.delete", {"username": "compras", "password": "senha123"})
    assert colleague.value.detail.code == "approval_invalid"

    api = fin.client()
    title = _cancelled(fin, api)
    fin.admin.is_superuser = True
    fin.admin.save()
    sup = api.post(f"{T}{title['id']}/remove/", {"reason": "x",
                                                  "approval": {"username": fin.admin.username, "password": "senha123"}},
                   format="json")
    assert sup.status_code == 403 and sup.json()["error"]["code"] == "approval_superuser"
    assert FinancialTitle.all_objects.filter(pk=title["id"], deleted_at__isnull=True).exists()
