"""Modelos de mensagem: nada que execute entra no banco nem chega ao cliente (HTML, texto formatado, CSS e atributo
style), sem injeção de variável nem de cabeçalho, e o e-mail de teste tem limite."""
import pytest
from django.core import mail
from django.core.cache import cache

from starrp.models import MessageTemplate
from starrp.services import message_templates as mt

URL = "/api/v1/message-templates/"
WINBACK, CHARGE = mt.WINBACK, mt.SEND_CHARGE


def _put(ctx, purpose=WINBACK, **fields):
    return ctx.client().put(f"{URL}{purpose}/", {"subject": "Oi", "body": "Volte, {cliente}", **fields}, format="json")


def _saved(ctx, purpose=WINBACK):
    return MessageTemplate.all_objects.get(account=ctx.account, purpose=purpose)


@pytest.mark.parametrize("css", [
    "a { background: url(javascript:alert(1)); }",
    "a { background: url(java\\73 cript:alert(1)); }",          # escape CSS
    "a { width: expr/**/ession(alert(1)); }",                   # comentário no meio
    "a { width: EXPRESSION (alert(1)); }",
    "@import url(https://evil.example/x.css);",
    "@im\\port 'https://evil.example/x.css';",
    "a { -moz-binding: url(https://evil.example/x.xml#x); }",
    "a { behavior: url(x.htc); }",
    "a { background: url('data:text/html,<b>x</b>'); }",
    "a { background: url(//evil.example/x.png); }",             # sem esquema
    "a { color: red; } </style><script>alert(1)</script>",
])
def test_css_disfarcado_e_recusado(ctx, css):
    r = _put(ctx, css=css)
    assert r.status_code == 400 and "css" in str(r.json()), r.json()
    assert not MessageTemplate.all_objects.exists()


def test_css_normal_e_imagem_https_passam(ctx):
    css = ".botao { background: #c03366 url(https://cdn.example.com/f.png) no-repeat; } /* meu */"
    assert _put(ctx, css=css).status_code == 200
    assert _saved(ctx).css == css


def test_html_gravado_ja_limpo_e_marcacao_do_editor_visual_mantida(ctx):
    evil = ('<!-- starrp:visual {"modelo":"faixa"} -->\n<table background="javascript:alert(1)"><tbody><tr>'
            '<td onclick="alert(1)">{logo}<script>alert(1)</script><iframe src="https://evil.example"></iframe>'
            '<form action="https://evil.example"><input name="senha"></form>{mensagem}'
            '<a href="javascript:alert(1)">x</a><img src="x" onerror="alert(1)"><svg onload="alert(1)"></svg>'
            '<p style="width: expr/**/ession(alert(1))">a</p><p style="color: red">b</p></td></tr></tbody></table>')
    assert _put(ctx, html=evil).status_code == 200
    html = _saved(ctx).html
    assert html.startswith('<!-- starrp:visual {"modelo":"faixa"} -->\n')
    for bad in ("<script", "iframe", "<form", "<input", "onclick", "onerror", "onload", "<svg", "javascript:", "background=",
                "expr"):
        assert bad not in html.lower(), bad
    assert '<p style="color: red">b</p>' in html and "{mensagem}" in html and 'rel="noopener noreferrer"' in html


def test_comentario_falso_do_editor_nao_abre_tag(ctx):
    assert _put(ctx, html='<!-- starrp:visual {"a":"--><script>alert(1)</script>"} -->\n{mensagem}').status_code == 200
    assert "<script" not in _saved(ctx).html


def test_texto_formatado_gravado_limpo(ctx):
    body = ('<p onclick="x()">Oi {cliente}<script>alert(1)</script><img src=x onerror=alert(1)>'
            '<a href="javascript:alert(1)">l</a></p><ol><li data-list="bullet">item</li></ol>')
    assert _put(ctx, body=body).status_code == 200
    saved = _saved(ctx).body
    assert "script" not in saved and "onerror" not in saved and "onclick" not in saved and "javascript" not in saved
    assert 'data-list="bullet"' in saved  # a lista de marcadores continua sendo reconhecida


def test_padrao_continua_vazio_no_banco(ctx):
    assert _put(ctx, html=mt.HTML, css=mt.CSS).status_code == 200
    row = _saved(ctx)
    assert row.html == "" and row.css == ""  # a limpeza não muda o padrão: a conta segue recebendo as melhorias dele


def test_estilo_gravado_antes_da_conferencia_nao_vai_no_envio(ctx):
    MessageTemplate.all_objects.create(account=ctx.account, purpose=WINBACK, subject="Oi", body="Volte",
                                       css="a { width: expr\\65 ssion(alert(1)); }",
                                       html='{mensagem}<p style="background: url(java\\73 cript:x)">p</p>')
    values = {k: "x" for k in mt.SPECS[WINBACK].variables}
    _s, _t, html = mt.render(ctx.account, WINBACK, values)
    assert "expr" not in html and "java" not in html and ".fundo { background: #eff6ff; }" in html


def test_valor_do_cliente_nao_vira_marcacao_variavel_nem_cabecalho(ctx):
    values = {k: "x" for k in mt.SPECS[CHARGE].variables}
    values.update(cliente="<script>alert(1)</script>{link}", descricao="Venda\r\nBcc: todos@example.com",
                  link="javascript:alert(1)")
    subject, text, html = mt.render(ctx.account, CHARGE, values)
    assert "<script" not in html and "&lt;script&gt;" in html
    assert "{link}" in html  # o valor com chaves não é lido de novo como variável
    assert "\n" not in subject and "\r" not in subject
    assert "javascript:" not in html and 'class="botao"' not in html  # link que não é http(s) não vira botão


def test_variavel_desconhecida_e_caminho_estranho(ctx):
    assert _put(ctx, body="Oi {senha_do_banco}").status_code == 400
    assert ctx.client().put(f"{URL}winback' OR '1'='1/", {"subject": "a", "body": "b"}, format="json").status_code == 404
    sql = "Robert'); DROP TABLE starrp_customer;--"
    assert _put(ctx, subject=sql, body=sql).status_code == 200
    assert _saved(ctx).subject == sql  # gravado como texto (ORM com parâmetros); o e-mail o escapa


def test_so_admin_da_conta_edita_e_cada_conta_ve_o_seu(ctx, other):
    seller = ctx.user("vendedora2", "seller")
    assert ctx.client(seller).put(f"{URL}{WINBACK}/", {"subject": "a", "body": "b"}, format="json").status_code == 403
    assert _put(ctx, subject="Só nosso").status_code == 200
    theirs = {t["purpose"]: t for t in other.client().get(URL).json()}
    assert theirs[WINBACK]["subject"] != "Só nosso" and not theirs[WINBACK]["customized"]


def test_email_de_teste_tem_limite_por_usuario(ctx, settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK,
                               "DEFAULT_THROTTLE_RATES": {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "message_test": "2/hour"}}
    from rest_framework.throttling import ScopedRateThrottle

    ScopedRateThrottle.THROTTLE_RATES = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
    cache.clear()
    try:
        api, url = ctx.client(), f"{URL}{WINBACK}/test/"
        codes = [api.post(url, {"to": "eu@example.com"}, format="json").status_code for _ in range(3)]
        assert codes == [200, 200, 429] and len(mail.outbox) == 2
    finally:
        from rest_framework.settings import api_settings

        ScopedRateThrottle.THROTTLE_RATES = api_settings.DEFAULT_THROTTLE_RATES
        cache.clear()
