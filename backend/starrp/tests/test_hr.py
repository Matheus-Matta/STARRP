"""RH: funcionários, cargos, salários e encargos (só com `hr.view_salaries`), relatórios e o recrutamento público
("Trabalhe conosco") com arquivos seguros."""
import io
import json
import zipfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from starrp.models import Employee, JobApplication, Notification, PayrollCharge, RecordAttachment
from starrp.services import hr
from starrp.services.provisioning import create_store

EMP = "/api/v1/hr/employees/"
POS = "/api/v1/hr/positions/"
CHARGES = "/api/v1/hr/charges/"
FORMS = "/api/v1/hr/recruitment-forms/"
APPS = "/api/v1/hr/applications/"
PUB = "/api/v1/public/careers/forms/"
CPF = "52998224725"  # válido


def _on(ctx):
    ctx.account.extra_modules = ["hr"]
    ctx.account.save()


def _position(ctx, api=None, **extra):
    r = (api or ctx.client()).post(POS, {"name": "Vendedor", "cbo": "5211-10", "salary_min": "1800.00",
                                         "salary_max": "2600.00", **extra}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _employee(ctx, api=None, **extra):
    body = {"name": "João da Silva", "cpf": "529.982.247-25", "hire_date": "2026-01-10", "salary": "2000.00",
            "contract_type": "clt", **extra}
    r = (api or ctx.client()).post(EMP, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


# ── Cadastro e custo ───────────────────────────────────────────────────────────────────────────────────────────


def test_modulo_desligado_bloqueia(ctx):
    assert ctx.client().get(EMP).status_code == 403
    _on(ctx)
    assert ctx.client().get(EMP).status_code == 200


def test_funcionario_com_matricula_cargo_setor_e_custo_do_mes(ctx):
    _on(ctx)
    api = ctx.client()
    dep = api.post("/api/v1/hr/departments/", {"name": "Vendas"}, format="json").json()
    pos = _position(ctx, department=dep["id"])
    data = _employee(ctx, position=pos["id"], pay_items=[
        {"name": "Vale-transporte", "kind": "benefit", "calc": "fixed", "value": "180.00"}])
    assert data["number"] == 1 and data["cpf"] == CPF and data["status"] == "active"
    assert data["department"] == dep["id"] and data["position_name"] == "Vendedor"
    cost = data["monthly_cost"]
    # Padrão da conta: FGTS 8% + 13º 8,33% + férias 11,11% (INSS patronal, RAT e terceiros nascem desligados).
    assert cost["charges"] == "548.80" and cost["benefits"] == "180.00" and cost["total"] == "2728.80"
    assert _employee(ctx, name="Ana", cpf="", hire_date="2026-02-01")["number"] == 2


def test_funcionario_como_a_tela_envia_e_erro_da_linha_do_beneficio(ctx):
    """A tela manda todo campo do formulário (vazio = null) e a lista inteira de benefícios. Erro numa linha volta
    NA linha (`pay_items.1.value`), para a tela dizer "Linha 2: ..."."""
    _on(ctx)
    texts = ["social_name", "birth_date", "marital_status", "email", "phone", "emergency_contact", "emergency_phone", "rg",
             "rg_issuer", "pis", "ctps_number", "ctps_series", "voter_id", "cnh_number", "cnh_category", "cnh_expires_at",
             "zip_code", "street", "address_number", "complement", "district", "city", "state", "position", "department",
             "experience_ends_at", "work_schedule", "termination_date", "termination_reason", "user", "notes",
             "bank_name", "bank_agency", "bank_account", "pix_key"]
    body = {**dict.fromkeys(texts), "name": "Carla Souza", "cpf": "", "contract_type": "clt", "hire_date": "2026-12-07",
            "weekly_hours": 44, "status": "active", "salary": "1400.00",
            "pay_items": [{"name": "Vale-transporte", "kind": "benefit", "calc": "fixed", "value": "220.00"},
                          {"name": "Plano de saúde", "kind": "benefit", "calc": "percent", "value": "150.00"}]}
    api = ctx.client()

    wrong = api.post(EMP, body, format="json")
    body["pay_items"][1]["value"] = "10.00"
    ok = api.post(EMP, body, format="json")

    assert wrong.status_code == 400
    assert wrong.json()["error"]["message"] == {"pay_items": {"1": {"value": ["Porcentagem até 100%."]}}}
    assert ok.status_code == 201, ok.json()
    assert ok.json()["monthly_cost"]["benefits"] == "360.00"  # 220 + 10% de 1.400


def test_encargo_padrao_so_no_tipo_de_contrato_marcado(ctx):
    _on(ctx)
    data = _employee(ctx, contract_type="pj", salary="5000.00")
    assert data["monthly_cost"]["charges"] == "0.00" and data["monthly_cost"]["total"] == "5000.00"


def test_cpf_invalido_e_cpf_repetido(ctx):
    _on(ctx)
    r = ctx.client().post(EMP, {"name": "X", "cpf": "111.111.111-11", "hire_date": "2026-01-01"}, format="json")
    assert r.status_code == 400 and "cpf" in str(r.json())
    _employee(ctx)
    r = ctx.client().post(EMP, {"name": "Y", "cpf": CPF, "hire_date": "2026-01-01"}, format="json")
    assert r.status_code == 409


def test_desligamento_muda_a_situacao(ctx):
    _on(ctx)
    data = _employee(ctx)
    r = ctx.client().patch(f"{EMP}{data['id']}/", {"termination_date": "2026-06-30", "termination_reason": "Pedido"},
                           format="json")
    assert r.json()["status"] == "terminated"
    r = ctx.client().patch(f"{EMP}{data['id']}/", {"termination_date": "2026-01-01"}, format="json")
    assert r.status_code == 400  # antes da admissão
    r = ctx.client().patch(f"{EMP}{data['id']}/", {"termination_date": None}, format="json")
    assert r.status_code == 422  # desligado sem data
    r = ctx.client().patch(f"{EMP}{data['id']}/", {"termination_date": None, "status": "active"}, format="json")
    assert r.json()["status"] == "active"


def test_funcionario_de_outra_filial_nao_aparece_para_o_gerente(ctx):
    _on(ctx)
    other_store = create_store(ctx.account, "Filial 2")
    _employee(ctx, api=ctx.client(store=other_store))
    manager = ctx.user("gerente", "manager")
    assert ctx.client(manager).get(EMP).json()["count"] == 0
    assert ctx.client(store=other_store).get(EMP).json()["count"] == 1


# ── Salário só com hr.view_salaries ────────────────────────────────────────────────────────────────────────────


def test_sem_ver_salarios_nao_ve_nem_grava_salario(ctx):
    _on(ctx)
    data = _employee(ctx, pay_items=[{"name": "Plano de saúde", "kind": "benefit", "calc": "fixed", "value": "300"}])
    ctx.client().patch(f"{EMP}{data['id']}/", {"salary": "2200.00"}, format="json")
    assistant = ctx.user("assistente", "hr_assistant")
    api = ctx.client(assistant)
    seen = api.get(f"{EMP}{data['id']}/").json()
    assert "salary" not in seen and "monthly_cost" not in seen and "pay_items" not in seen
    r = api.patch(f"{EMP}{data['id']}/", {"salary": "1.00", "pay_items": [], "phone": "(21) 99999-0000"}, format="json")
    assert r.status_code == 200
    employee = Employee.all_objects.get(pk=data["id"])
    assert employee.salary == Decimal("2200.00") and employee.phone == "(21) 99999-0000"
    assert employee.pay_items.filter(deleted_at__isnull=True).count() == 1
    # O histórico não mostra "Salário: 2000 → 2200" para quem não vê salários.
    keys = {c["key"] for row in api.get(f"{EMP}{data['id']}/history/").json()["results"] for c in row["changes"]}
    assert "salary" not in keys
    keys = {c["key"] for row in ctx.client().get(f"{EMP}{data['id']}/history/").json()["results"] for c in row["changes"]}
    assert "salary" in keys
    # Encargos e o relatório da folha: nem abrem.
    assert api.get(CHARGES).status_code == 403
    assert "salary_min" not in api.get(f"{POS}{_position(ctx)['id']}/").json()


def test_gerente_cuida_da_equipe_mas_nao_ve_salario(ctx):
    _on(ctx)
    data = _employee(ctx)
    manager = ctx.user("gerente", "manager")
    seen = ctx.client(manager).get(f"{EMP}{data['id']}/").json()
    assert seen["name"] == "João da Silva" and "salary" not in seen


def test_encargos_padrao_da_conta_e_ajuste(ctx):
    _on(ctx)
    rows = ctx.client().get(CHARGES).json()["results"]
    assert {r["name"] for r in rows} >= {"FGTS", "INSS patronal"}
    inss = next(r for r in rows if r["name"] == "INSS patronal")
    assert inss["is_active"] is False
    ctx.client().patch(f"{CHARGES}{inss['id']}/", {"is_active": True}, format="json")
    assert _employee(ctx)["monthly_cost"]["charges"] == "948.80"  # + 20% de 2000
    r = ctx.client().post(CHARGES, {"name": "X", "calc": "percent", "value": "150"}, format="json")
    assert r.status_code == 400


# ── Relatórios ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_relatorios_do_rh(ctx):
    _on(ctx)
    _employee(ctx, hire_date=str(timezone.localdate()))
    _employee(ctx, name="Ana", cpf="", hire_date="2025-01-01", termination_date=str(timezone.localdate()),
              termination_reason="Pedido")
    api = ctx.client()
    folha = api.get("/api/v1/reports/book/folha-de-pagamento/").json()
    kpis = {k["label"]: k["value"] for k in folha["kpis"]}
    assert kpis["Funcionários"] == 2 and Decimal(str(kpis["Folha total por mês"])) == Decimal("5097.60")
    quadro = api.get("/api/v1/reports/book/quadro-de-pessoal/").json()
    kpis = {k["label"]: k["value"] for k in quadro["kpis"]}
    assert kpis["Admissões"] == 1 and kpis["Desligamentos"] == 1
    assert api.get("/api/v1/reports/book/recrutamento/").status_code == 200
    assistant = ctx.user("assistente", "hr_assistant")
    assert ctx.client(assistant).get("/api/v1/reports/book/folha-de-pagamento/").status_code == 403


# ── Recrutamento ───────────────────────────────────────────────────────────────────────────────────────────────


QUESTIONS = [
    {"type": "long_text", "label": "Conte sua experiência", "required": True},
    {"type": "select", "label": "Disponibilidade", "options": ["Manhã", "Tarde", "Integral"], "required": True},
    {"type": "checkboxes", "label": "Já trabalhou com", "options": ["Caixa", "Estoque"]},
    {"id": "cv", "type": "file", "label": "Currículo", "required": True, "accept": [".pdf", ".docx", ".exe"]},
]


def _form(ctx, **extra):
    _on(ctx)
    pos = _position(ctx)
    r = ctx.client().post(FORMS, {"title": "Vendedor(a) — Loja Centro", "position": pos["id"], "questions": QUESTIONS,
                                  **extra}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _pdf(body=b"conteudo"):
    return SimpleUploadedFile("curriculo.pdf", b"%PDF-1.4\n" + body + b"\n%%EOF", content_type="application/pdf")


def _docx(macro=False):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("[Content_Types].xml", "<Types></Types>")
        z.writestr("word/document.xml", "<w:document/>")
        if macro:
            z.writestr("word/vbaProject.bin", b"\x00" * 10)
    return SimpleUploadedFile("cv.docx", buffer.getvalue())


def _send(token, file=None, **extra):
    from rest_framework.test import APIClient

    q = {f["label"]: f["id"] for f in extra.pop("questions")}
    data = {"name": "Carla Mendes", "cpf": "529.982.247-25", "email": "carla@example.com", "phone": "(21) 98888-7777",
            "answers": {q["Conte sua experiência"]: "3 anos em loja", q["Disponibilidade"]: "Tarde",
                        q["Já trabalhou com"]: ["Caixa", "Outra coisa"]}}
    data.update(extra)
    body = {"data": json.dumps(data)}
    if file is not None:
        body["file_cv"] = file
    return APIClient().post(f"{PUB}{token}/", body, format="multipart")


def test_formulario_limpa_as_perguntas(ctx):
    form = _form(ctx)
    qs = form["questions"]
    assert [q["type"] for q in qs] == ["long_text", "select", "checkboxes", "file"]
    assert all(q["id"] for q in qs) and qs[3]["id"] == "cv" and qs[3]["accept"] == [".pdf", ".docx"]  # .exe fora
    r = ctx.client().post(FORMS, {"title": "X", "questions": [{"type": "select", "label": "Sem opções"}]}, format="json")
    assert r.status_code == 400  # no campo `questions`: a tela mostra embaixo do montador e marca a pergunta
    assert r.json()["error"]["message"] == {"questions": ['Pergunta 1 ("Sem opções"): escreva as opções.']}


def test_candidatura_publica_com_curriculo(ctx):
    form = _form(ctx)
    from rest_framework.test import APIClient

    head = APIClient().get(f"{PUB}{form['token']}/").json()
    assert head["company"] == ctx.account.name and head["open"] and head["position"] == "Vendedor"
    r = _send(form["token"], _pdf(), questions=form["questions"])
    assert r.status_code == 201, r.json()
    app = JobApplication.all_objects.get()
    assert app.status == "new" and app.email == "carla@example.com"
    answers = {a["label"]: a["value"] for a in app.answers}
    assert answers["Já trabalhou com"] == ["Caixa"]  # opção que não existe é ignorada
    assert answers["Currículo"] == "curriculo.pdf"
    doc = RecordAttachment.all_objects.get(entity="jobapplication", object_id=str(app.pk))
    assert doc.name == "curriculo.pdf" and "curriculo" not in doc.file.name  # nome aleatório no disco
    assert Notification.all_objects.filter(entity="jobapplication").exists()
    # Mesma pessoa de novo no mesmo dia: recusado.
    assert _send(form["token"], _pdf(), questions=form["questions"]).status_code == 422
    # O RH baixa pela aba Documentos da candidatura.
    docs = ctx.client().get(f"{APPS}{app.pk}/documents/").json()
    assert docs[0]["name"] == "curriculo.pdf"


def test_arquivos_perigosos_sao_recusados(ctx):
    form = _form(ctx)
    q = form["questions"]
    cases = [
        SimpleUploadedFile("cv.pdf", b"MZ\x90\x00 programa"),                      # .exe renomeado
        _pdf(b"<< /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>"),           # PDF com script
        _pdf(b"<< /S /J#61vaScript >>"),                                              # nome disfarçado
        _pdf(b"<< /Type /Action /S /Launch /F (cmd.exe) >>"),                         # abrir programa
        _docx(macro=True),                                                            # Word com macro
        SimpleUploadedFile("cv.exe", b"MZ"),                                          # extensão proibida
        SimpleUploadedFile("cv.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "Macros".encode("utf-16-le")),  # fora do accept
        SimpleUploadedFile("cv.pdf", b"%PDF-" + b"x" * (5 * 1024 * 1024)),            # maior que 5 MB
    ]
    for index, upload in enumerate(cases):
        r = _send(form["token"], upload, questions=q, email=f"c{index}@example.com")
        assert r.status_code == 422, (index, r.json())
    assert not JobApplication.all_objects.exists()
    assert _send(form["token"], _docx(), questions=q, email="ok@example.com").status_code == 201


def test_arquivos_juntos_tem_limite(ctx, monkeypatch):
    """Vários arquivos de 5 MB passariam do limite do nginx (10 MB) sem explicação: o servidor avisa antes."""
    from rest_framework.test import APIClient

    from starrp.services import recruitment

    form = _form(ctx)
    head = APIClient().get(f"{PUB}{form['token']}/").json()
    assert head["max_total_mb"] == 9
    monkeypatch.setattr(recruitment, "MAX_TOTAL_SIZE", 100)
    r = _send(form["token"], _pdf(b"x" * 200), questions=form["questions"])
    assert r.status_code == 422 and "juntos" in str(r.json())
    assert not JobApplication.all_objects.exists()


def test_erro_do_envio_vem_no_campo_certo(ctx):
    """Todos os erros de uma vez, cada um no seu campo: a página marca o campo e põe o cursor nele."""
    form = _form(ctx, questions=[*QUESTIONS, {"id": "fone", "type": "phone", "label": "Outro telefone", "placeholder": "Recado"},
                                 {"id": "nasc", "type": "date", "label": "Nascimento"}])
    q = {f["label"]: f["id"] for f in form["questions"]}
    assert next(f for f in form["questions"] if f["id"] == "fone")["placeholder"] == "Recado"

    r = _send(form["token"], SimpleUploadedFile("cv.pdf", b"MZ programa"), questions=form["questions"], name="Carla",
              email="carla@", phone="(21) 88887-7777", answers={q["Disponibilidade"]: "Noite", "fone": "(01) 98888-7777",
                                                               "nasc": "2026-02-31"})

    assert r.status_code == 422
    message = r.json()["error"]["message"]
    assert message["name"] == "Informe nome e sobrenome."
    assert message["email"] == "Informe um e-mail válido (ex.: nome@email.com)."
    assert message["phone"] == "Celular começa com 9 depois do DDD."
    answers = message["answers"]
    assert answers[q["Conte sua experiência"]] == "Responda esta pergunta."
    assert answers[q["Disponibilidade"]] == "Escolha uma das opções."
    assert answers["fone"] == "DDD inválido."
    assert answers["nasc"] == "Data inválida."
    assert "documento" in answers["cv"]
    assert not JobApplication.all_objects.exists()


def test_obrigatorios_isca_e_formulario_fechado(ctx):
    form = _form(ctx)
    q = form["questions"]
    assert _send(form["token"], None, questions=q).status_code == 422  # sem currículo
    assert _send(form["token"], _pdf(), questions=q, phone="123").status_code == 422
    r = _send(form["token"], _pdf(), questions=q, website="http://spam")  # isca: finge que deu certo
    assert r.status_code == 201 and not JobApplication.all_objects.exists()
    ctx.client().patch(f"{FORMS}{form['id']}/", {"is_open": False}, format="json")
    assert _send(form["token"], _pdf(), questions=q).status_code == 422
    assert ctx.client().get(f"/api/v1/public/careers/company/{ctx.account.slug}/").json()["forms"] == []


def test_link_novo_e_modulo_desligado(ctx):
    form = _form(ctx)
    new = ctx.client().post(f"{FORMS}{form['id']}/new-link/").json()
    assert new["token"] != form["token"]
    from rest_framework.test import APIClient

    assert APIClient().get(f"{PUB}{form['token']}/").status_code == 404
    listing = APIClient().get(f"/api/v1/public/careers/company/{ctx.account.slug}/").json()
    assert listing["forms"][0]["token"] == new["token"]
    ctx.account.extra_modules = []
    ctx.account.save()
    assert APIClient().get(f"{PUB}{new['token']}/").status_code == 404


def test_contratar_vira_funcionario_com_o_curriculo(ctx):
    form = _form(ctx)
    _send(form["token"], _pdf(), questions=form["questions"])
    app = JobApplication.all_objects.get()
    api = ctx.client()
    assert api.post(APPS, {"name": "x"}, format="json").status_code == 405
    assert api.patch(f"{APPS}{app.pk}/", {"status": "hired"}, format="json").status_code == 400
    assert api.patch(f"{APPS}{app.pk}/", {"status": "interview", "notes": "Boa conversa"}, format="json").status_code == 200
    r = api.post(f"{APPS}{app.pk}/hire/")
    assert r.status_code == 201, r.json()
    employee = Employee.all_objects.get(pk=r.json()["employee"])
    assert employee.name == "Carla Mendes" and employee.position.name == "Vendedor"
    assert employee.salary == Decimal("1800.00") and employee.store_id == ctx.store.pk and employee.number == 1
    assert RecordAttachment.all_objects.filter(entity="employee", object_id=str(employee.pk)).count() == 1
    app.refresh_from_db()
    assert app.status == "hired" and app.employee_id == employee.pk
    assert api.post(f"{APPS}{app.pk}/hire/").status_code == 409


def test_encargos_padrao_nascem_com_a_conta(ctx):
    assert PayrollCharge.all_objects.filter(account=ctx.account).count() == len(hr.DEFAULT_CHARGES)
