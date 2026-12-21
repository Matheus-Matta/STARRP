"""Importação de planilha: ler, conferir, corrigir e só gravar depois da aprovação (services/imports/)."""
import io
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from asgiref.sync import async_to_sync
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from starrp.models import (
    AuditLog,
    Category,
    CompetitorPrice,
    Customer,
    ImportJob,
    ImportRow,
    Product,
    ProductBarcode,
    ProductVariant,
)
from starrp.services.imports import jobs
from starrp.services.imports.feed import Feed
from starrp.views.imports_socket import ImportConsumer

URL = "/api/v1/imports/"
CPF = "52998224725"
D = Decimal


def _csv(text, name="planilha.csv"):
    return SimpleUploadedFile(name, text.encode("utf-8"), content_type="text/csv")


def _xlsx(rows, name="planilha.xlsx"):
    book, out = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(out)
    return SimpleUploadedFile(name, out.getvalue())


@pytest.fixture
def run(django_capture_on_commit_callbacks):
    """Faz o POST e roda na hora o que iria para o worker."""
    def post(api, path, body=None, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return api.post(f"{URL}{path}", body or {}, format=kwargs.pop("format", "json"), **kwargs)
    return post


@pytest.fixture
def send(run):
    def upload(api, resource, file):
        response = run(api, "", {"resource": resource, "file": file}, format="multipart")
        assert response.status_code == 201, response.json()
        return api.get(f"{URL}{response.json()['id']}/").json()  # depois que o worker leu
    return upload


def _rows(job):
    return list(ImportRow.all_objects.filter(job_id=job["id"]).order_by("position"))


# ── ler e conferir ───────────────────────────────────────────────────────────
def test_enviar_le_e_confere_sem_gravar_nada(ctx, send):
    ctx.product("Arroz", sku="ARZ", price="20.00")
    before = Product.all_objects.count()

    job = send(ctx.client(), "products", _csv(
        "Produto;SKU;Preço;Categoria;Cor do mostruário\n"
        "Arroz tipo 1;ARZ;R$ 25,90;Mercearia;azul\n"
        "Feijão;FEJ;9,5;Mercearia;\n"
        "Sal;SAL;caro;;\n"
        "Feijão preto;fej;10;;\n"))

    assert job["status"] == "review" and job["total"] == 4 and job["error_count"] == 2
    assert [c["field"] for c in job["columns"]] == ["name", "sku", "price", "category", ""]
    arroz, feijao, sal, repetida = _rows(job)
    assert arroz.action == "update" and feijao.action == "create"
    assert "será criada" in feijao.notes["category"] and arroz.raw == {"4": "azul"}
    assert "price" in sal.errors and sal.values["price"] == "caro"  # o que veio errado continua na célula
    assert "linha 3" in repetida.errors[jobs.REPEATED]
    assert Product.all_objects.count() == before and not Category.all_objects.filter(name="Mercearia").exists()
    assert ImportJob.all_objects.get(pk=job["id"]).source is None  # o arquivo não fica guardado


def test_excel_com_titulo_antes_do_cabecalho_e_numeros(ctx, send):
    job = send(ctx.client(), "products", _xlsx([
        ["Tabela de produtos 2026"], [], ["Nome", "Código de barras", "Preço"], ["Café", 7891234567895, 12.5]]))

    (row,) = _rows(job)
    assert row.position == 4 and not row.errors
    assert row.values["barcode"] == "7891234567895" and "12,5" in row.values["price"]


@pytest.mark.parametrize(("name", "content"), [("a.xls", b"x"), ("a.pdf", b"%PDF"), ("a", b"x")])
def test_arquivo_que_nao_e_planilha_e_recusado_na_hora(ctx, run, name, content):
    response = run(ctx.client(), "", {"resource": "products", "file": SimpleUploadedFile(name, content)}, format="multipart")
    assert response.status_code == 422 and not ImportJob.all_objects.exists()


@pytest.mark.parametrize(("name", "content"), [("a.xlsx", b"nada disso"), ("a.csv", b" "), ("a.csv", b"Nome;SKU\n")])
def test_planilha_quebrada_ou_vazia_falha_com_motivo(ctx, send, name, content):
    job = send(ctx.client(), "products", SimpleUploadedFile(name, content))
    assert job["status"] == "failed" and job["error"]


# ── corrigir na tela ─────────────────────────────────────────────────────────
def test_corrigir_a_celula_confere_de_novo_e_libera_a_repetida(ctx, send, run):
    api = ctx.client()
    job = send(api, "products", _csv("Nome;SKU;Preço\nSal;SAL;caro\nSal grosso;SAL;4\n"))
    first, second = _rows(job)

    body = run(api, f"{job['id']}/rows/", {"rows": [{"id": str(first.pk), "values": {"sku": "SAL1", "price": "3,50"}}]}).json()

    assert body["job"]["error_count"] == 0
    assert {row["id"]: row["errors"] for row in body["rows"]} == {str(first.pk): {}, str(second.pk): {}}


def test_linha_nova_e_linha_excluida(ctx, send, run):
    api = ctx.client()
    job = send(api, "brands", _csv("Marca;Ativo\nNike;Sim\n"))

    added = run(api, f"{job['id']}/rows/add/").json()
    assert added["job"]["total"] == 2 and "name" in added["rows"][0]["errors"]  # obrigatório, ainda vazio
    removed = run(api, f"{job['id']}/rows/remove/", {"ids": [added["rows"][0]["id"]]}).json()
    assert removed["job"]["total"] == 1 and removed["job"]["error_count"] == 0


def test_dizer_o_que_e_a_coluna_leva_os_textos_dela(ctx, send, run):
    api = ctx.client()
    job = send(api, "brands", _csv("Marca;Quem fabrica de verdade\nAir;Nike\n"))

    response = run(api, f"{job['id']}/columns/", {"index": 1, "field": "name"})

    assert response.status_code == 200
    assert [c["field"] for c in response.json()["columns"]] == ["", "name"]  # o campo mudou de coluna
    (row,) = _rows(job)
    assert row.values["name"] == "Nike" and row.raw == {"0": "Air"}
    assert ImportJob.all_objects.get(pk=job["id"]).status == "review"


# ── aprovar e recusar ────────────────────────────────────────────────────────
def test_aprovar_grava_e_a_planilha_some(ctx, send, run):
    variant = ctx.product("Arroz", sku="ARZ", price="20.00", barcode="7891234567895")
    api = ctx.client()
    job = send(api, "products", _csv(
        "Nome;SKU;Preço;Categoria;Marca\nArroz tipo 1;ARZ;25,90;Mercearia > Grãos;Tio\nFeijão;FEJ;9,50;Mercearia > Grãos;Tio\n"))

    run(api, f"{job['id']}/approve/")

    done = ImportJob.all_objects.get(pk=job["id"])
    assert (done.status, done.created_count, done.updated_count, done.error_count) == ("done", 1, 1, 0)
    assert done.approved_by == ctx.admin and not _rows(job)  # as linhas somem de verdade; fica o registro
    variant.refresh_from_db()
    assert variant.price == D("25.90") and variant.product.name == "Arroz tipo 1"
    assert ProductBarcode.all_objects.filter(variant=variant, deleted_at__isnull=True, code="7891234567895").exists()
    feijao = ProductVariant.all_objects.get(sku="FEJ")
    assert feijao.price == D("9.50") and feijao.product.category.name == "Grãos"
    assert Category.all_objects.filter(account=ctx.account, name="Grãos").count() == 1
    assert AuditLog.all_objects.filter(action=AuditLog.Action.APPROVED, object_id=job["id"]).exists()


def test_aprovar_com_linha_errada_grava_as_boas_e_deixa_a_errada(ctx, send, run):
    api = ctx.client()
    job = send(api, "brands", _csv("Marca;Ativo\nNike;Sim\nAdidas;talvez\n"))

    run(api, f"{job['id']}/approve/")

    left = ImportJob.all_objects.get(pk=job["id"])
    assert (left.status, left.created_count, left.total, left.error_count) == ("review", 1, 1, 1)
    (row,) = _rows(job)
    assert row.values["name"] == "Adidas"
    run(api, f"{job['id']}/rows/", {"rows": [{"id": str(row.pk), "values": {"is_active": "Não"}}]})
    run(api, f"{job['id']}/approve/")
    left.refresh_from_db()
    assert (left.status, left.created_count) == ("done", 2)


def test_sem_linha_boa_nao_aprova_e_nao_aprova_duas_vezes(ctx, send, run):
    api = ctx.client()
    bad = send(api, "brands", _csv("Marca;Ativo\nAdidas;talvez\n"))
    assert run(api, f"{bad['id']}/approve/").status_code == 422

    good = send(api, "brands", _csv("Marca;Ativo\nNike;Sim\n"))
    assert run(api, f"{good['id']}/approve/").status_code == 200
    assert run(api, f"{good['id']}/approve/").status_code == 409


def test_recusar_apaga_as_linhas_e_nao_grava(ctx, send, run):
    api = ctx.client()
    job = send(api, "customers", _csv(f"Nome;CPF\nAna;{CPF}\n"))

    assert run(api, f"{job['id']}/reject/").json()["status"] == "rejected"

    assert not _rows(job) and not Customer.all_objects.filter(document=CPF).exists()
    assert run(api, f"{job['id']}/approve/").status_code == 409


def test_recusada_no_meio_da_gravacao_para(ctx, send):
    """A tarefa não passa por cima de quem mudou a situação enquanto ela andava."""
    job = send(ctx.client(), "brands", _csv("Marca;Ativo\nNike;Sim\n"))
    row = ImportJob.all_objects.get(pk=job["id"])

    with pytest.raises(jobs.Stopped):
        jobs._advance(row, ImportJob.Status.SAVING, done=1)


# ── cada cadastro ────────────────────────────────────────────────────────────
def test_cliente_com_o_mesmo_cpf_e_atualizado_e_celula_vazia_nao_apaga(ctx, send, run):
    customer = Customer.all_objects.create(account=ctx.account, name="Ana", document=CPF, phone="11987654321")
    api = ctx.client()
    job = send(api, "customers", _csv("Nome;CPF;Telefone;Cidade;UF\nAna Maria;529.982.247-25;;Campinas;sp\n"))
    assert _rows(job)[0].action == "update"

    run(api, f"{job['id']}/approve/")

    customer.refresh_from_db()
    assert customer.name == "Ana Maria" and customer.phone == "11987654321"
    assert customer.addresses.get().city == "Campinas"


def test_preco_de_concorrente_entra_pelo_sku_ou_codigo_de_barras(ctx, send, run):
    ctx.account.extra_modules = ["pricing"]
    ctx.account.save(update_fields=["extra_modules"])
    ctx.product("Fone", sku="FONE1", barcode="7891234567895")
    api = ctx.client()
    job = send(api, "competitor_prices", _csv(
        "SKU;Concorrente;Preço;Data;Link\n"
        "FONE1;Loja A;R$ 1.100,50;02/11/2026;https://a.com/x\n"
        "7891234567895;Loja B;1200;;\n"
        "NAOEXISTE;Loja C;10;;\n"
        "FONE1;;10;;\n"
        "FONE1;Loja D;caro;;\n"
        "FONE1;Loja E;10;ontem;\n"))
    assert [row.position for row in _rows(job) if row.has_error] == [4, 5, 6, 7]

    run(api, f"{job['id']}/approve/")

    first = CompetitorPrice.all_objects.get(competitor="Loja A")
    assert first.price == D("1100.50") and str(first.observed_on) == "2026-11-02" and first.url == "https://a.com/x"
    assert CompetitorPrice.all_objects.count() == 2


# ── quem pode ────────────────────────────────────────────────────────────────
def test_outra_conta_e_outra_pessoa_nao_veem_a_importacao(ctx, other, send, run):
    manager = ctx.user("gerente", "manager")
    job = send(ctx.client(), "brands", _csv("Marca;Ativo\nNike;Sim\n"))

    for api in (other.client(), ctx.client(manager)):
        assert api.get(f"{URL}{job['id']}/").status_code in (403, 404)
        assert run(api, f"{job['id']}/approve/").status_code in (403, 404)
        assert run(api, f"{job['id']}/reject/").status_code in (403, 404)
    assert ImportJob.all_objects.get(pk=job["id"]).status == "review"


def test_so_importa_o_cadastro_que_pode_criar(ctx, run):
    cashier = ctx.client(ctx.user("caixa", "cashier"))
    response = run(cashier, "", {"resource": "products", "file": _csv("Nome;Preço\nX;1\n")}, format="multipart")
    assert response.status_code in (403, 422) and not ImportJob.all_objects.exists()


def test_linha_de_outra_importacao_nao_e_mexida(ctx, other, send, run):
    theirs = send(other.client(), "brands", _csv("Marca;Ativo\nPuma;Sim\n"))
    mine = send(ctx.client(), "brands", _csv("Marca;Ativo\nNike;Sim\n"))
    (row,) = _rows(theirs)

    run(ctx.client(), f"{mine['id']}/rows/", {"rows": [{"id": str(row.pk), "values": {"name": "X"}}]})
    run(ctx.client(), f"{mine['id']}/rows/remove/", {"ids": [str(row.pk)]})

    assert _rows(theirs)[0].values["name"] == "Puma"


# ── o que a tela recebe, a planilha modelo e a faxina ────────────────────────
def test_a_tela_recebe_as_linhas_em_partes_e_na_ordem(ctx, send):
    job = send(ctx.client(), "brands", _csv("Marca;Ativo\n" + "".join(f"Marca {i};Sim\n" for i in range(150))))
    feed = Feed(job["id"])

    with ctx.tenant():
        events, more, busy = feed.next(ctx.admin)
        again, last, _busy = feed.next(ctx.admin)
        quiet, _more, _busy = feed.next(ctx.admin)
        nobody = Feed(job["id"]).next(ctx.user("gerente", "manager"))[0]

    first = [row["position"] for event in events if event["type"] == "rows" for row in event["rows"]]
    second = [row["position"] for event in again if event["type"] == "rows" for row in event["rows"]]
    assert more and not last and not busy
    assert first + second == list(range(2, 152)) and quiet == []
    assert nobody == [{"type": "gone"}]
    sent = [json.loads(async_to_sync(ImportConsumer.encode_json)(event)) for event in events]  # como sai no WebSocket
    assert sent[-1]["job"]["store"] == str(ctx.store.pk)


@pytest.mark.parametrize("resource", ["products", "customers", "suppliers", "categories", "brands"])
def test_a_planilha_modelo_e_reconhecida_por_inteiro(ctx, resource):
    from starrp.services.imports.importers import IMPORTERS

    response = ctx.client().get(f"{URL}template/", {"resource": resource})
    sheet = load_workbook(io.BytesIO(response.content)).worksheets[0]
    columns = IMPORTERS[resource].match([cell.value for cell in sheet[1]])
    assert len(columns) == len(IMPORTERS[resource].fields) and all(column["field"] for column in columns)


def test_esquecida_ou_parada_nao_fica_para_sempre(ctx, send):
    old = send(ctx.client(), "brands", _csv("Marca;Ativo\nNike;Sim\n"))
    ImportJob.all_objects.filter(pk=old["id"]).update(updated_at=timezone.now() - timedelta(days=31))
    stuck = ImportJob.all_objects.create(account=ctx.account, resource="brands", file_name="b.csv", source=b"x",
                                         created_by=ctx.admin)
    ImportJob.all_objects.filter(pk=stuck.pk).update(updated_at=timezone.now() - timedelta(hours=1))

    jobs.expire()
    assert jobs.purge() == 1

    stuck.refresh_from_db()
    assert stuck.status == "failed" and stuck.source is None
    assert ImportJob.all_objects.get(pk=old["id"]).status == "rejected" and not _rows(old)


def test_uf_so_as_27_siglas():
    from starrp.services.imports.cells import READERS, CellError

    assert READERS["state"](None, " sp ") == ("SP", "SP")
    for wrong in ("ZZ", "S", "São Paulo"):
        with pytest.raises(CellError):
            READERS["state"](None, wrong)
