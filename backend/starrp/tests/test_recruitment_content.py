"""Trabalhe conosco: blocos de conteúdo (título, parágrafo, descrição, aviso, imagem), o topo editável (subtítulo,
capa, logo) e o CPF obrigatório — uma candidatura por CPF em cada formulário."""
import json
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image as Pillow
from rest_framework.test import APIClient

from starrp.models import Employee, JobApplication

FORMS = "/api/v1/hr/recruitment-forms/"
APPS = "/api/v1/hr/applications/"
PUB = "/api/v1/public/careers/forms/"
CPF = "529.982.247-25"  # válido
OTHER_CPF = "111.444.777-35"  # válido


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _on(ctx):
    ctx.account.extra_modules = ["hr"]
    ctx.account.save()


def _png(color="red"):
    out = BytesIO()
    Pillow.new("RGB", (60, 30), color).save(out, format="PNG")
    return SimpleUploadedFile("capa.png", out.getvalue(), content_type="image/png")


def _image(api, color="red"):
    r = api.post(f"{FORMS}images/", {"file": _png(color)}, format="multipart")
    assert r.status_code == 201, r.json()
    return r.json()


def _form(ctx, questions, **extra):
    _on(ctx)
    r = ctx.client().post(FORMS, {"title": "Vendedor(a)", "description": "Vaga para a loja do centro.",
                                  "questions": questions, **extra}, format="json")
    return r


def _send(token, **extra):
    data = {"name": "Carla Mendes", "cpf": CPF, "email": "carla@example.com", "phone": "(21) 98888-7777",
            "answers": {}, **extra}
    return APIClient().post(f"{PUB}{token}/", {"data": json.dumps(data)}, format="multipart")


def test_blocos_de_conteudo_sao_limpos_e_ficam_fora_das_respostas(ctx):
    api = ctx.client()
    _on(ctx)
    image = _image(api)
    blocks = [
        {"type": "heading", "label": "  Venha   trabalhar com a gente  "},
        {"type": "paragraph", "text": "Linha 1\r\n\r\n\r\n\r\nLinha 2"},
        {"type": "description"},
        {"type": "notice", "text": "Vagas limitadas", "tone": "nada"},
        {"type": "image", "image": image["id"], "size": "lg", "label": "Equipe"},
        {"id": "exp", "type": "short_text", "label": "Experiência", "required": True},
    ]
    r = _form(ctx, blocks, subtitle="Loja Centro · Rio de Janeiro", cover=image["id"])
    assert r.status_code == 201, r.json()
    qs = r.json()["questions"]
    assert qs[0] == {"id": qs[0]["id"], "type": "heading", "label": "Venha trabalhar com a gente"}
    assert qs[1]["text"] == "Linha 1\n\nLinha 2"
    assert qs[3]["tone"] == "info"  # tom desconhecido vira o padrão
    assert qs[4]["url"] == image["url"] and qs[4]["size"] == "lg"
    assert r.json()["cover_url"] == image["url"]

    head = APIClient().get(f"{PUB}{r.json()['token']}/").json()
    assert head["subtitle"] == "Loja Centro · Rio de Janeiro" and head["cover_url"] == image["url"]
    assert [q["type"] for q in head["questions"]] == ["heading", "paragraph", "description", "notice", "image",
                                                      "short_text"]
    assert head["success_message"]

    sent = _send(r.json()["token"], answers={"exp": "2 anos"})
    assert sent.status_code == 201, sent.json()
    assert [a["id"] for a in JobApplication.all_objects.get().answers] == ["exp"]  # bloco não vira resposta


def test_bloco_sem_texto_ou_com_imagem_de_outra_conta_e_recusado(ctx, other):
    _on(other)
    foreign = _image(other.client(), "blue")
    cases = [
        ([{"type": "heading", "label": " "}], "Bloco 1: escreva o título."),
        ([{"type": "short_text", "label": "Nome do pai"}, {"type": "notice", "text": ""}], "Bloco 2: escreva o texto."),
        ([{"type": "image", "image": foreign["id"]}], "Bloco 1: envie a imagem."),
        ([{"type": "image"}], "Bloco 1: envie a imagem."),
        ([{"type": "description"}, {"type": "description"}], "Bloco 2: a descrição da vaga já está no formulário."),
    ]
    for questions, message in cases:
        r = _form(ctx, questions)
        assert r.status_code == 400 and r.json()["error"]["message"] == {"questions": [message]}, r.json()
    # Capa de outra conta também não.
    r = _form(ctx, [], cover=foreign["id"])
    assert r.status_code == 400 and "cover" in r.json()["error"]["message"]


def test_logo_da_empresa_so_quando_ligado(ctx):
    api = ctx.client()
    _on(ctx)
    ctx.account.logo_id = _image(api)["id"]
    ctx.account.save()
    form = _form(ctx, []).json()
    assert APIClient().get(f"{PUB}{form['token']}/").json()["logo_url"]
    api.patch(f"{FORMS}{form['id']}/", {"show_logo": False}, format="json")
    assert APIClient().get(f"{PUB}{form['token']}/").json()["logo_url"] is None


def test_envio_de_imagem_pede_permissao_do_rh(ctx):
    _on(ctx)
    seller = ctx.user("vend", "seller")
    r = ctx.client(seller).post(f"{FORMS}images/", {"file": _png()}, format="multipart")
    assert r.status_code == 403
    fake = ctx.client().post(f"{FORMS}images/", {"file": SimpleUploadedFile("x.png", b"<svg onload=alert(1)>")},
                             format="multipart")
    assert fake.status_code == 422


def test_cpf_obrigatorio_valido_e_uma_vez_por_formulario(ctx):
    form = _form(ctx, []).json()
    message = _send(form["token"], cpf="").json()["error"]["message"]
    assert message == {"cpf": "Informe o seu CPF."}
    assert _send(form["token"], cpf="123.456.789-00").json()["error"]["message"] == {"cpf": "CPF inválido: confira os números."}

    assert _send(form["token"]).status_code == 201
    assert JobApplication.all_objects.get().cpf == "52998224725"
    # Mesmo CPF com outro e-mail: recusado, no campo do CPF.
    again = _send(form["token"], email="outro@example.com", cpf="52998224725")
    assert again.status_code == 422
    assert again.json()["error"]["message"]["cpf"].startswith("Já recebemos uma candidatura com este CPF")
    # Outro CPF passa; o mesmo CPF em OUTRO formulário também.
    assert _send(form["token"], email="b@example.com", cpf=OTHER_CPF).status_code == 201
    second = _form(ctx, []).json()
    assert _send(second["token"], email="c@example.com").status_code == 201
    # Candidatura excluída libera o CPF de novo.
    app = JobApplication.all_objects.get(form_id=form["id"], cpf="52998224725")
    app.delete()
    assert _send(form["token"], email="d@example.com").status_code == 201


def test_contratar_leva_o_cpf_e_nao_repete_o_de_outro_funcionario(ctx):
    form = _form(ctx, [], store=str(ctx.store.pk)).json()
    _send(form["token"])
    _send(form["token"], email="b@example.com", cpf=OTHER_CPF)
    api = ctx.client()
    first, second = JobApplication.all_objects.order_by("created_at")
    employee = Employee.all_objects.get(pk=api.post(f"{APPS}{first.pk}/hire/").json()["employee"])
    assert employee.cpf == "52998224725"
    # O CPF da segunda candidatura já está em outro funcionário: contrata sem o CPF e avisa nas observações.
    Employee.all_objects.filter(pk=employee.pk).update(cpf="11144477735")
    again = Employee.all_objects.get(pk=api.post(f"{APPS}{second.pk}/hire/").json()["employee"])
    assert again.cpf == "" and "já está no cadastro" in again.notes
