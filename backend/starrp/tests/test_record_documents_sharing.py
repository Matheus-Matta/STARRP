"""Abas comuns do formulário em qualquer cadastro: Documentos (arquivos anexados, na pasta privada, só pela API) e
Compartilhamento (quem criou/alterou, responsável e quem acompanha, com aviso nas notificações)."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from starrp.models import AuditLog, Customer, Notification, RecordAttachment
from starrp.services import records

C = "/api/v1/customers/"
PDF = b"%PDF-1.4\n%contrato\n"


def _customer(ctx, name="Maria"):
    with ctx.tenant():
        return Customer.objects.create(account=ctx.account, name=name, created_by=ctx.admin)


def _upload(api, pk, name="contrato.pdf", content=PDF, **extra):
    return api.post(f"{C}{pk}/documents/", {"file": SimpleUploadedFile(name, content), **extra}, format="multipart")


def test_anexa_lista_abre_e_remove_documento_com_historico(ctx):
    api = ctx.client()
    customer = _customer(ctx)

    r = _upload(api, customer.pk, note="Contrato assinado")
    assert r.status_code == 201, r.json()
    doc = r.json()
    assert doc["name"] == "contrato.pdf" and doc["inline"] and doc["by"]
    assert [d["id"] for d in api.get(f"{C}{customer.pk}/documents/").json()] == [doc["id"]]

    file = api.get(f"{C}{customer.pk}/documents/{doc['id']}/")
    assert file.status_code == 200
    assert b"".join(file.streaming_content) == PDF
    assert file["Cache-Control"] == "private, no-store" and "sandbox" in file["Content-Security-Policy"]

    assert api.post(f"{C}{customer.pk}/documents/{doc['id']}/remove/").status_code == 204
    assert api.get(f"{C}{customer.pk}/documents/").json() == []
    reasons = set(AuditLog.all_objects.filter(object_id=str(customer.pk)).values_list("reason", flat=True))
    assert {"Documento anexado: contrato.pdf", "Documento removido: contrato.pdf"} <= reasons


def test_arquivo_fica_na_pasta_privada_com_nome_aleatorio(ctx, settings):
    api = ctx.client()
    customer = _customer(ctx)
    doc = _upload(api, customer.pk).json()
    row = RecordAttachment.all_objects.get(pk=doc["id"])
    assert row.file.name.startswith("records/") and "contrato" not in row.file.name
    assert str(settings.PRIVATE_MEDIA_ROOT) in row.file.path
    with pytest.raises(ValueError):
        row.file.url  # noqa: B018 — arquivo privado não tem endereço público
    download = api.get(f"{C}{customer.pk}/documents/{doc['id']}/?download=1")
    assert download["Content-Disposition"].startswith("attachment")


def test_recusa_tipo_perigoso_e_extensao_trocada(ctx):
    api = ctx.client()
    customer = _customer(ctx)
    html = _upload(api, customer.pk, name="pagina.html", content=b"<script>alert(1)</script>")
    fake = _upload(api, customer.pk, name="foto.png", content=b"<svg onload=alert(1)>")
    assert html.status_code == 422 and html.json()["error"]["code"] == "attachment_type"
    assert fake.status_code == 422 and fake.json()["error"]["code"] == "attachment_type"


def test_documento_de_outro_registro_ou_conta_nao_sai(ctx, other):
    api = ctx.client()
    mine, second = _customer(ctx), _customer(ctx, "João")
    doc = _upload(api, mine.pk).json()
    assert api.get(f"{C}{second.pk}/documents/{doc['id']}/").status_code == 404
    stranger = _customer(other, "Fora")
    assert other.client().get(f"{C}{stranger.pk}/documents/{doc['id']}/").status_code == 404
    assert other.client().get(f"{C}{mine.pk}/documents/").status_code == 404


def test_quem_so_ve_lista_mas_nao_anexa_nem_compartilha(ctx):
    customer = _customer(ctx)
    doc = _upload(ctx.client(), customer.pk).json()
    viewer = ctx.client(ctx.user("auditora", "auditor"))
    assert viewer.get(f"{C}{customer.pk}/documents/").status_code == 200
    assert viewer.get(f"{C}{customer.pk}/sharing/").status_code == 200
    assert _upload(viewer, customer.pk).status_code == 403
    assert viewer.post(f"{C}{customer.pk}/documents/{doc['id']}/remove/").status_code == 403
    assert viewer.post(f"{C}{customer.pk}/sharing/", {"followers": []}, format="json").status_code == 403


def test_compartilha_responsavel_e_acompanhantes_e_avisa(ctx):
    api = ctx.client()
    customer = _customer(ctx)
    ana, bia = ctx.user("ana", "manager"), ctx.user("bia", "cashier")

    first = api.get(f"{C}{customer.pk}/sharing/").json()
    assert first["created_by"] and first["responsible"] is None and first["followers"] == []
    assert {p["id"] for p in first["people"]} >= {str(ana.pk), str(bia.pk)}

    r = api.post(f"{C}{customer.pk}/sharing/", {"responsible": str(ana.pk), "followers": [str(bia.pk)],
                                               "resource": "customers"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["responsible"]["id"] == str(ana.pk)
    assert [f["id"] for f in r.json()["followers"]] == [str(bia.pk)]
    notes = Notification.all_objects.filter(recipient__in=[ana, bia])
    assert notes.count() == 2
    assert {n.url for n in notes} == {f"/cadastros/customers/{customer.pk}"}

    # Trocar o responsável e tirar quem acompanhava: histórico grava, e ninguém é avisado de novo à toa.
    r = api.post(f"{C}{customer.pk}/sharing/", {"responsible": None, "followers": []}, format="json")
    assert r.json()["responsible"] is None and r.json()["followers"] == []
    assert Notification.all_objects.filter(recipient__in=[ana, bia]).count() == 2
    fields = [f["field"] for log in AuditLog.all_objects.filter(object_id=str(customer.pk))
              for f in (log.changes or {}).get("fields", [])]
    assert fields.count("Responsável") == 2 and fields.count("Acompanham") == 2


def test_nao_aceita_usuario_de_outra_conta_nem_link_estranho(ctx, other):
    api = ctx.client()
    customer = _customer(ctx)
    r = api.post(f"{C}{customer.pk}/sharing/", {"responsible": str(other.admin.pk)}, format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "sharing_user"

    ana = ctx.user("ana", "manager")
    api.post(f"{C}{customer.pk}/sharing/", {"followers": [str(ana.pk)], "resource": "https://mal.example/x"},
             format="json")
    assert Notification.all_objects.get(recipient=ana).url == ""


def test_servico_aponta_o_registro_como_a_auditoria(ctx):
    customer = _customer(ctx)
    assert records.target(customer) == {"entity": "customer", "object_id": str(customer.pk)}


def test_tags_pela_aba_comum_salvam_na_hora_com_historico(ctx):
    api = ctx.client()
    customer = _customer(ctx)
    r = api.post(f"{C}{customer.pk}/sharing/", {"tags": ["VIP", "vip ", "Atacado"], "resource": "clientes"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["tags"] == ["Atacado", "VIP"] and r.json()["tag_scope"] == "customer"
    assert sorted(t.name for t in customer.tags.all()) == ["Atacado", "VIP"]
    log = AuditLog.all_objects.filter(object_id=str(customer.pk), changes__fields__0__key="tags").first()
    assert log is not None
    assert api.post(f"{C}{customer.pk}/sharing/", {"tags": "x"}, format="json").status_code == 422


def test_cadastro_sem_tags_recusa_e_titulo_usa_o_proprio_responsavel(ctx):
    from starrp.models import FinancialTitle
    from starrp.services import finance

    ctx.account.extra_modules = ["finance"]
    ctx.account.save()
    api = ctx.client()
    group = api.post("/api/v1/customers/groups/", {"name": "Grupo"}, format="json").json()
    assert api.get(f"/api/v1/customers/groups/{group['id']}/sharing/").json()["tags"] is None
    assert api.post(f"/api/v1/customers/groups/{group['id']}/sharing/", {"tags": ["a"]}, format="json").status_code == 422

    with ctx.tenant():
        title = finance.create_title(store=ctx.store, kind="receivable", description="Mensalidade", total=100,
                                     user=ctx.admin)
    seller = ctx.user("vendedora", "seller")
    url = f"/api/v1/finance/titles/{title.pk}/sharing/"
    r = api.post(url, {"responsible": str(seller.pk)}, format="json")
    assert r.status_code == 200 and r.json()["responsible"]["id"] == str(seller.pk)
    assert FinancialTitle.all_objects.get(pk=title.pk).assignee_id == seller.pk
    assert Notification.all_objects.filter(recipient=seller, object_id=str(title.pk)).exists()
    assert api.post(url, {"tags": ["aluguel"]}, format="json").json()["tags"] == ["aluguel"]
