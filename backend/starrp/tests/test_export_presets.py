"""Exportações salvas (colunas + filtros) e o texto formatado dos modelos de mensagem."""
from starrp.models import ExportPreset
from starrp.services import message_templates

URL = "/api/v1/export-presets/"


def _preset(name="Ativos", resource="produtos", **extra):
    return {"resource": resource, "name": name, "format": "xlsx",
            "columns": [{"key": "name", "label": "Nome"}, {"key": "price", "label": "Preço", "type": "money"}],
            "filters": {"is_active": "true", "page": "3", "page_size": "50"}, **extra}


def test_cada_um_ve_so_as_suas_e_mesmo_nome_substitui(ctx, other):
    api = ctx.client()
    r = api.post(URL, _preset(), format="json")
    assert r.status_code == 201 and r.json()["filters"] == {"is_active": "true"}  # paginação não é filtro
    again = api.post(URL, _preset(name="ativos", format="csv"), format="json")
    assert again.status_code == 200 and again.json()["id"] == r.json()["id"] and again.json()["format"] == "csv"
    assert ExportPreset.all_objects.count() == 1

    manager = ctx.user("gerente", "manager")
    assert ctx.client(manager).get(URL, {"resource": "produtos"}).json() == []
    assert ctx.client(manager).delete(f"{URL}{r.json()['id']}/").status_code == 404
    assert other.client().get(URL).json() == []
    assert [p["name"] for p in api.get(URL, {"resource": "produtos"}).json()] == ["ativos"]
    assert api.get(URL, {"resource": "clientes"}).json() == []

    assert api.delete(f"{URL}{r.json()['id']}/").status_code == 204
    assert not ExportPreset.all_objects.exists()  # preferência pessoal: some de vez


def test_limite_por_lista_e_tamanho(ctx):
    api = ctx.client()
    for n in range(30):
        assert api.post(URL, _preset(name=f"P{n}"), format="json").status_code == 201
    assert api.post(URL, _preset(name="Mais uma"), format="json").status_code == 422
    assert api.post(URL, _preset(name="P3"), format="json").status_code == 200  # substituir continua valendo
    assert api.post(URL, _preset(name="Outra lista", resource="clientes"), format="json").status_code == 201
    assert api.post(URL, _preset(name="Sem colunas", columns=[]), format="json").status_code == 400
    many = [{"key": f"c{n}", "label": "x"} for n in range(61)]
    assert api.post(URL, _preset(name="Colunas demais", columns=many), format="json").status_code == 400


# ── Texto formatado (editor) dos modelos ─────────────────────────────────────

def test_texto_puro_com_sinal_de_menor_nao_vira_html():
    assert not message_templates.is_rich("Compre 2 < 3 b e ganhe")
    assert message_templates.as_text("A < B") == "A < B"
    assert message_templates.is_rich("<p>Oi</p>") and message_templates.is_rich('<a href="https://x.com">x</a>')


def test_texto_do_editor_vira_texto_no_whatsapp_e_html_limpo_no_email(ctx):
    body = ('<p>Olá,&nbsp;<strong>{cliente}</strong>!</p><p><br></p><ol><li data-list="bullet">Saldo: {saldo}</li></ol>'
            '<p><script>alert(1)</script></p>')
    own = {**message_templates.texts(ctx.account.pk, message_templates.WINBACK), "body": body}
    values = {**{k: "x" for k in message_templates.SPECS[message_templates.WINBACK].variables},
              "cliente": "<b>Bia</b>", "saldo": "R$ 5,00"}
    _subject, text, html = message_templates.render(ctx.account, message_templates.WINBACK, values, own)
    assert text.startswith("Olá, <b>Bia</b>!\n\n• Saldo: R$ 5,00") and "<strong>" not in text
    assert "<strong>&lt;b&gt;Bia&lt;/b&gt;</strong>" in html  # o valor nunca vira marcação
    assert "<ul>" in html and "<script" not in html and "mensagem--rica" in html
    assert "Olá, <strong>" in html  # o &nbsp; do editor vira espaço (a linha do e-mail quebra)


def test_texto_do_editor_vazio_e_recusado(ctx):
    url = f"/api/v1/message-templates/{message_templates.WINBACK}/"
    r = ctx.client().put(url, {"subject": "Oi", "body": "<p><br></p>"}, format="json")
    assert r.status_code == 400


def test_botao_da_cobranca_centralizado_com_texto_branco_e_cores_do_starrp(ctx):
    values = {k: "x" for k in message_templates.SPECS[message_templates.SEND_CHARGE].variables}
    values["link"] = "https://pagar.example.com/1"
    _subject, _text, html = message_templates.render(ctx.account, message_templates.SEND_CHARGE, values)
    assert '<p class="acao"><a class="botao" href="https://pagar.example.com/1"' in html
    assert ".conteudo p.acao { margin: 28px 0 12px; text-align: center; }" in html
    # "a.botao" vence ".conteudo a" (a cor dos links): o texto do botão fica branco, não da cor do fundo dele
    assert ".conteudo a.botao, a.botao {" in html and "background: #2563eb; color: #ffffff" in html
    assert "#4f46e5" not in html
