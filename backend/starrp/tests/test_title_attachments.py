"""Painel do título a pagar/receber: anexos (comprovantes) do título, da parcela ou do pagamento, responsável, tags e
a linha do tempo. O arquivo fica na pasta privada e só sai pela API para quem vê o financeiro."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from starrp.models import AuditLog, FinancialAccount, TitleAttachment
from starrp.services import attachments

T = "/api/v1/finance/titles/"
PDF = b"%PDF-1.4\n%comprovante\n"


@pytest.fixture
def fin(ctx):
    ctx.account.extra_modules = ["finance"]
    ctx.account.save()
    ctx.bank = FinancialAccount.all_objects.get(account=ctx.account, name="Banco principal")
    return ctx


def _title(api):
    body = {"kind": "payable", "description": "Aluguel", "total": "200.00", "issue_date": "2026-11-05",
            "payment_mode": "installments", "installment_count": 2, "first_due": "2027-01-10"}
    r = api.post(T, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _upload(api, title_id, name="comprovante.pdf", content=PDF, **extra):
    return api.post(f"{T}{title_id}/attachments/", {"file": SimpleUploadedFile(name, content), **extra},
                    format="multipart")


def test_anexa_ao_pagamento_e_aparece_na_linha_do_tempo(fin):
    api = fin.client()
    title = _title(api)
    part = title["installments"][0]
    api.post(f"/api/v1/finance/installments/{part['id']}/settle/",
             {"financial_account": str(fin.bank.pk), "amount": "100.00"}, format="json")
    payment = next(e for e in api.get(f"{T}{title['id']}/activity/").json()["events"] if e["kind"] == "payment")

    r = _upload(api, title["id"], settlement=payment["settlement"], kind="receipt", note="Pix do banco")
    general = _upload(api, title["id"], name="contrato.docx", content=b"PK\x03\x04docx", kind="contract")

    assert r.status_code == 201, r.json()
    assert r.json()["installment_number"] == 1 and r.json()["kind_label"] == "Comprovante"
    assert general.status_code == 201, general.json()
    events = api.get(f"{T}{title['id']}/activity/").json()["events"]
    paid = next(e for e in events if e["kind"] == "payment")
    assert [a["name"] for a in paid["attachments"]] == ["comprovante.pdf"]
    assert [e["kind"] for e in events].count("attachment") == 1  # o do pagamento vai dentro do pagamento
    history = AuditLog.all_objects.filter(object_id=title["id"], reason__startswith="Anexo incluído")
    assert history.count() == 2


def test_arquivo_so_sai_pela_api_e_fica_na_pasta_privada(fin, settings):
    api = fin.client()
    title = _title(api)
    att = _upload(api, title["id"]).json()
    row = TitleAttachment.all_objects.get(pk=att["id"])

    assert str(settings.PRIVATE_MEDIA_ROOT) in row.file.path and "comprovante" not in row.file.name
    with pytest.raises(ValueError):
        row.file.url  # noqa: B018 — arquivo privado não tem endereço público
    r = api.get(f"{T}{title['id']}/attachments/{att['id']}/")
    assert r.status_code == 200 and b"".join(r.streaming_content) == PDF
    assert r["Content-Type"] == "application/pdf" and r["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in r["Content-Security-Policy"]
    download = api.get(f"{T}{title['id']}/attachments/{att['id']}/?download=1")
    assert download["Content-Disposition"].startswith("attachment")


@pytest.mark.parametrize(("name", "content", "code"), [
    ("pagina.html", b"<script>alert(1)</script>", "attachment_type"),
    ("imagem.svg", b"<svg onload=alert(1)>", "attachment_type"),
    ("falso.pdf", b"<html>nao e pdf</html>", "attachment_type"),
    ("vazio.pdf", b"", "attachment_empty"),
])
def test_recusa_tipo_perigoso_extensao_trocada_e_vazio(fin, name, content, code):
    api = fin.client()
    title = _title(api)
    r = _upload(api, title["id"], name=name, content=content)
    assert r.status_code in (400, 422)
    if r.status_code == 422:
        assert r.json()["error"]["code"] == code
    assert not TitleAttachment.all_objects.filter(title_id=title["id"]).exists()


def test_recusa_mais_de_10_mb(fin):
    api = fin.client()
    title = _title(api)
    with override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=None):
        r = _upload(api, title["id"], content=PDF + b"0" * attachments.MAX_SIZE)
    assert r.status_code == 422 and r.json()["error"]["code"] == "attachment_size"


def test_parcela_de_outro_titulo_e_recusada(fin):
    api = fin.client()
    a, b = _title(api), _title(api)
    r = _upload(api, a["id"], installment=b["installments"][0]["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "attachment_target"


def test_outro_titulo_nao_serve_o_anexo(fin):
    api = fin.client()
    a, b = _title(api), _title(api)
    att = _upload(api, a["id"]).json()
    assert api.get(f"{T}{b['id']}/attachments/{att['id']}/").status_code == 404


def test_remover_tira_da_lista_e_vai_para_o_historico(fin):
    api = fin.client()
    title = _title(api)
    att = _upload(api, title["id"]).json()
    assert api.post(f"{T}{title['id']}/attachments/{att['id']}/remove/").status_code == 204
    assert api.get(f"{T}{title['id']}/activity/").json()["attachments"] == []
    assert api.get(f"{T}{title['id']}/attachments/{att['id']}/").status_code == 404
    assert AuditLog.all_objects.filter(object_id=title["id"], reason__startswith="Anexo removido").exists()


def test_quem_so_ve_baixa_mas_nao_anexa_nem_remove(fin):
    api = fin.client()
    title = _title(api)
    att = _upload(api, title["id"]).json()
    buyer = fin.client(fin.user("compras", "comprador"))  # vê o financeiro, não altera
    assert buyer.get(f"{T}{title['id']}/attachments/{att['id']}/").status_code == 200
    assert _upload(buyer, title["id"]).status_code == 403
    assert buyer.post(f"{T}{title['id']}/attachments/{att['id']}/remove/").status_code == 403
    assert buyer.post(f"{T}{title['id']}/organize/", {"tags": ["x"]}, format="json").status_code == 403


def test_responsavel_e_tags_salvos_na_hora_com_historico(fin):
    api = fin.client()
    title = _title(api)
    boss = fin.user("chefe", "financeiro")
    users = {u["name"]: u["id"] for u in api.get(f"{T}assignees/").json()}
    assert "Chefe" in users

    r = api.post(f"{T}{title['id']}/organize/", {"assignee": users["Chefe"], "tags": ["Aluguel", "aluguel ", "Fixo"]},
                 format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["assignee"] == str(boss.pk) and r.json()["tags"] == ["Aluguel", "Fixo"]
    assert api.get(f"{T}{title['id']}/").json()["tags"] == ["Aluguel", "Fixo"]
    log = AuditLog.all_objects.filter(object_id=title["id"], action=AuditLog.Action.UPDATED).latest("created_at")
    assert {c["field"] for c in log.changes["fields"]} == {"Responsável", "Tags"}
    # O PATCH comum não troca o responsável (só o painel confere o usuário).
    api.patch(f"{T}{title['id']}/", {"assignee": None}, format="json")
    assert api.get(f"{T}{title['id']}/activity/").json()["assignee"] == str(boss.pk)


def test_responsavel_de_outra_conta_e_recusado(fin):
    from starrp.tests.conftest import Ctx

    other = Ctx("Outra loja").user("intruso", "financeiro")
    api = fin.client()
    title = _title(api)
    r = api.post(f"{T}{title['id']}/organize/", {"assignee": str(other.pk)}, format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "assignee_invalid"
