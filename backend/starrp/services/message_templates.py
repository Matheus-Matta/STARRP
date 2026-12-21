"""Textos das mensagens ao cliente: o padrão de cada uma e o que a conta editou (`MessageTemplate`).

O texto usa variáveis entre chaves ({cliente}, {valor}...). A troca é literal, por uma lista fechada por mensagem
(`Spec.variables`): nunca `str.format`, que deixaria o texto da conta alcançar atributos do servidor.

O e-mail é o HTML + CSS do modelo (o da conta ou o padrão), onde o texto entra em {mensagem}, o botão do link em {botao}
e o rodapé em {rodape}. O logo vai em TODO e-mail: o da empresa ou, sem ele, o do Starrp; o HTML que não disser onde
({logo}) o recebe no topo. O resultado passa por limpeza (`_clean`): nada que execute chega ao cliente.

O texto pode vir formatado (o editor da tela, o mesmo da descrição do produto): no e-mail ele entra limpo, com as variáveis
trocadas por valores ESCAPADOS; no WhatsApp e na versão sem formatação vai convertido em texto (`as_text`).

No WhatsApp oficial quem manda é o modelo APROVADO na Meta (Integrações → StarChats); o texto (sem HTML) fica como o
conteúdo na conversa, no registro do envio e na versão sem formatação do e-mail.
"""
import html as entities
import re
from dataclasses import dataclass

from django.conf import settings
from django.utils.html import escape
from rest_framework.exceptions import ValidationError

from starrp.models import MessageTemplate

SEND_CHARGE, DUE_REMINDER, OVERDUE_NOTICE = "send_charge", "due_reminder", "overdue_notice"
SALE_RECEIPT, CASHBACK_EARNED = "sale_receipt", "cashback_earned"
CASHBACK_EXPIRING, WINBACK = "cashback_expiring", "winback"

FOOTER = "Qualquer dúvida, fale com a gente.\n{loja}"
VARIABLE = re.compile(r"\{(\w+)\}")
PARAGRAPHS = re.compile(r"\n{2,}")
STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)

#: Só no HTML: as partes prontas do e-mail.
LAYOUT = {"logo": "logo da empresa (sem ele, o do Starrp)", "mensagem": "o texto da aba Texto", "botao": "botão do link (some sem link)",
          "rodape": "o rodapé da aba Texto", "logo_url": "endereço da imagem do logo, para usar em <img>"}
# Com <tbody> (como a limpeza do nh3 escreve): limpar o padrão devolve ele mesmo.
HTML = """<table class="fundo" role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tbody><tr>
    <td class="margem" align="center">
      <table class="cartao" role="presentation" width="560" cellpadding="0" cellspacing="0">
        <tbody><tr><td class="topo" align="center">{logo}</td></tr>
        <tr><td class="conteudo">{mensagem}{botao}</td></tr>
        <tr><td class="final">{rodape}</td></tr>
      </tbody></table>
    </td>
  </tr>
</tbody></table>"""
# Cores do Starrp: o azul da marca (#2563eb) e os cinzas da interface (slate).
CSS = """.fundo { background: #eff6ff; }
.margem { padding: 24px 12px; }
.cartao { width: 100%; max-width: 560px; background: #ffffff; border-radius: 12px; font-family: Arial, sans-serif; }
.topo { padding: 28px 28px 0; }
.logo { border-radius: 10px; }
.conteudo { padding: 20px 28px 8px; font-size: 15px; line-height: 1.6; color: #334155; }
.conteudo p { margin: 0 0 16px; }
.mensagem--rica p { margin: 0; }
.conteudo a { color: #2563eb; }
.conteudo p.acao { margin: 28px 0 12px; text-align: center; }
.conteudo a.botao, a.botao { display: inline-block; padding: 12px 24px; border-radius: 8px; background: #2563eb; color: #ffffff; font-weight: bold; text-decoration: none; }
.final { padding: 0 28px 24px; font-size: 13px; line-height: 1.5; color: #64748b; }
.rodape p { margin: 0; padding-top: 16px; border-top: 1px solid #dbeafe; }"""

# Tags e atributos que os programas de e-mail entendem. Fora daqui (script, form, iframe, eventos) sai na limpeza.
TAGS = {"a", "b", "blockquote", "br", "center", "code", "div", "em", "font", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "li",
        "ol", "p", "pre", "s", "small", "span", "strong", "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul"}
# Sem "background" (endereço de imagem fora do filtro de URL do nh3: aceitaria "javascript:"); a cor é "bgcolor".
BOX = {"align", "valign", "width", "height", "bgcolor"}
ATTRIBUTES = {"*": {"style", "class", "id", "title", "role", "dir", "lang"}, "a": {"href", "target", "name"},
              "img": {"src", "alt", "width", "height", "border", "align"}, "table": BOX | {"border", "cellpadding", "cellspacing"},
              "tr": BOX, "td": BOX | {"colspan", "rowspan"}, "th": BOX | {"colspan", "rowspan"}, "div": {"align"}, "p": {"align"},
              "h1": {"align"}, "h2": {"align"}, "h3": {"align"}, "font": {"color", "face", "size"}, "hr": {"width", "align", "color", "size"}}
UNSAFE_STYLE = re.compile(r"javascript\s*:|vbscript\s*:|expression\s*\(|behavior\s*:|-moz-binding|@import[^;]*;?", re.IGNORECASE)

# ── CSS seguro ────────────────────────────────────────────────────────────────
# O CSS é conferido DEPOIS de desfeitos os disfarces: escape ("java\73 cript:", "expr\65ssion"), comentário no meio
# ("expr/**/ession(") e espaço ("java script :"). Nada de script, expression, binding, @import, e url() só http(s).
CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", re.DOTALL)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
CSS_FORBIDDEN = re.compile(r"javascript:|vbscript:|livescript:|data:(?!image/(png|jpe?g|gif|webp);)|expression\(|behavior:|"
                           r"-moz-binding|@import|@namespace|@charset|</?style", re.IGNORECASE)
CSS_URL = re.compile(r"url\(([^)]*)\)", re.IGNORECASE)


def _css_probe(css):
    """O CSS como o navegador o leria: escapes desfeitos, sem comentários e sem espaços."""
    def unescape(m):
        if m[1]:
            try:
                return chr(int(m[1], 16))
            except (ValueError, OverflowError):
                return ""
        return m[2]
    return re.sub(r"\s+", "", CSS_COMMENT.sub("", CSS_ESCAPE.sub(unescape, css or ""))).lower()


def css_problem(css):
    """Por que este CSS não serve (texto para a tela) ou None. Vale para o estilo do modelo e para o atributo style."""
    if "<" in (css or ""):
        return "O estilo não pode ter o sinal \"<\"."
    probe = _css_probe(css)
    if CSS_FORBIDDEN.search(probe):
        return "O estilo tem algo que não é permitido em e-mail (script, expression, @import ou endereço javascript:/data:)."
    for target in CSS_URL.findall(probe):
        if not target.strip("'\"").startswith(("https://", "http://")):
            return "Imagem no estilo só com endereço http:// ou https:// em url(...)."
    return None

#: O que cada variável é (a tela mostra ao lado do texto).
MEANING = {
    "cliente": "primeiro nome do cliente", "cliente_nome": "nome completo", "loja": "nome da filial",
    "descricao": "descrição do título", "parcela": "parcela (2/5)", "valor": "valor", "vencimento": "vencimento",
    "link": "link para pagar", "documento": "número do documento", "numero": "número da venda", "data": "data da compra",
    "itens": "itens comprados", "pagamento": "formas de pagamento", "cashback": "cashback desta compra",
    "ganhou": "tudo que a compra deu (cashback e pontos)",
    "fidelidade": "frase com o que ganhou, validade e saldo (some se não ganhou nada)",
    "pontos": "pontos desta compra", "saldo": "saldo de crédito do cliente", "saldo_pontos": "saldo de pontos",
    "validade": "até quando o crédito vale", "dias": "quantos dias", "ultima_compra": "data da última compra",
}
TITLE_VARS = ("cliente", "cliente_nome", "descricao", "parcela", "valor", "vencimento", "link", "loja", "documento")
SALE_VARS = ("cliente", "cliente_nome", "numero", "data", "valor", "itens", "pagamento", "fidelidade", "ganhou", "cashback", "validade",
             "saldo", "pontos", "saldo_pontos", "loja")


@dataclass(frozen=True)
class Spec:
    key: str
    label: str
    help: str
    subject: str
    body: str
    variables: tuple
    button: str = ""
    footer: str = FOOTER


SPECS = {s.key: s for s in (
    Spec(CASHBACK_EARNED, "Cashback da compra", "Ao concluir a venda: quanto o cliente ganhou e o saldo dele.",
         "Você ganhou {ganhou}",
         "Olá, {cliente}!\n\nObrigado pela compra. Você ganhou {ganhou}.\n\nSaldo de crédito: {saldo}\nValidade: "
         "{validade}\n\nPara usar, é só avisar no caixa na próxima compra.", SALE_VARS),
    Spec(CASHBACK_EXPIRING, "Crédito perto de vencer", "Nos dias escolhidos em Fidelidade (ex.: 7, 5 e 3 dias antes).",
         "Seu crédito de {valor} vence em {dias} dias",
         "Olá, {cliente}!\n\nVocê tem {valor} de crédito que vence em {validade} (faltam {dias} dias). Passe na loja e "
         "aproveite antes que expire.",
         ("cliente", "cliente_nome", "valor", "validade", "dias", "saldo", "saldo_pontos", "loja")),
    Spec(WINBACK, "Convite para voltar", "Uma vez, quando o cliente completa os dias sem comprar definidos em Fidelidade.",
         "{cliente}, sentimos a sua falta",
         "Olá, {cliente}!\n\nFaz {dias} dias desde a sua última compra. Temos novidades esperando por você, e o seu saldo "
         "de crédito é de {saldo}.",
         ("cliente", "cliente_nome", "dias", "ultima_compra", "saldo", "saldo_pontos", "loja")),
    Spec(SALE_RECEIPT, "Comprovante da compra", "Ao concluir a venda, ou pelo botão Enviar comprovante. Não é nota fiscal.",
         "Comprovante da compra nº {numero}",
         "Olá, {cliente}!\n\nSegue o comprovante da sua compra nº {numero}, de {data}:\n\n{itens}\n\nTotal: {valor}\n"
         "Pagamento: {pagamento}\n\n{fidelidade}\n\nComprovante sem valor fiscal.", SALE_VARS),
    Spec(SEND_CHARGE, "Cobrança", "Quando o boleto ou a fatura é gerado, ou pelo botão Enviar ao cliente.",
         "Cobrança: {descricao} — vence em {vencimento}",
         "Olá, {cliente}!\n\nSegue a cobrança de {valor} referente a {descricao} (parcela {parcela}), com vencimento em "
         "{vencimento}.", TITLE_VARS, button="Pagar agora"),
    Spec(DUE_REMINDER, "Lembrete de vencimento da parcela", "Alguns dias antes do vencimento (Integrações).",
         "Lembrete: {descricao} vence em {vencimento}",
         "Olá, {cliente}!\n\nPassando para lembrar que a parcela {parcela} de {descricao}, no valor de {valor}, vence em "
         "{vencimento}. Se já pagou, desconsidere esta mensagem.", TITLE_VARS, button="Pagar agora"),
    Spec(OVERDUE_NOTICE, "Aviso de atraso", "Alguns dias depois do vencimento sem pagamento (Integrações).",
         "Parcela em aberto: {descricao}",
         "Olá, {cliente}!\n\nAinda não identificamos o pagamento da parcela {parcela} de {descricao}, no valor de "
         "{valor}, vencida em {vencimento}. Se já pagou, desconsidere esta mensagem.", TITLE_VARS, button="Pagar agora"),
)}
#: Valores de exemplo da prévia e do e-mail de teste.
SAMPLE = {
    "cliente": "Maria", "cliente_nome": "Maria Souza", "descricao": "Venda 1042 - Crediário", "parcela": "1/3",
    "valor": "R$ 100,00", "vencimento": "10/02/2027", "link": "https://exemplo.com/pagar", "documento": "1042",
    "numero": "1042", "data": "10/01/2027", "itens": "1x Perfume Floral 100 ml: R$ 80,00\n1x Hidratante 200 ml: R$ 20,00",
    "pagamento": "PIX", "cashback": "R$ 5,00", "ganhou": "R$ 5,00 de cashback e 100 pontos", "pontos": "100", "saldo": "R$ 23,50",
    "fidelidade": "Você ganhou R$ 5,00 de cashback e 100 pontos, válido até 11/03/2027. Saldo de crédito: R$ 23,50.", "saldo_pontos": "340",
    "validade": "11/03/2027", "dias": "7", "ultima_compra": "26/11/2026",
}
FIELDS = ("subject", "body", "button", "footer", "html", "css")
DESIGN = {"html": HTML, "css": CSS}  # vazio na conta = este


#: Tag de verdade, fechada (`<p>`, `</li>`, `<a href="...">`): "A < B" num texto puro não é marcação.
RICH = re.compile(r"</?(p|br|div|h[1-6]|ul|ol|li|strong|em|b|i|u|s|a|span|blockquote)(\s[^<>]*)?/?>", re.IGNORECASE)
EMPTY_LINE = re.compile(r"<p[^>]*>\s*<br\s*/?>\s*</p>", re.IGNORECASE)
BREAK = re.compile(r"<br\s*/?>|</(p|div|h[1-6]|li|blockquote)\s*>", re.IGNORECASE)
ITEM = re.compile(r"<li\b[^>]*>", re.IGNORECASE)
ANY_TAG = re.compile(r"<[^>]+>")
NBSP = re.compile(r"&nbsp;|&#160;|\xa0", re.IGNORECASE)
#: O editor (Quill 2) grava toda lista como <ol>, com o tipo em cada item: no e-mail, a de marcadores volta a ser <ul>.
BULLETS = re.compile(r"<ol>((?:(?!</ol>).)*?data-list=\"bullet\"(?:(?!</ol>).)*?)</ol>", re.IGNORECASE | re.DOTALL)


def is_rich(text):
    """O texto veio do editor (tem marcação) ou é texto puro (o padrão e o que já estava salvo)?"""
    return bool(RICH.search(text or ""))


def as_text(text):
    """Texto formatado → texto puro: parágrafo vira quebra de linha, item de lista ganha "• ", o resto das tags some."""
    if not is_rich(text):
        return text or ""
    out = EMPTY_LINE.sub("\n", text)
    out = ITEM.sub("• ", out)
    out = ANY_TAG.sub("", BREAK.sub("\n", out))
    lines = [line.rstrip() for line in entities.unescape(out).replace("\xa0", " ").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def fill(text, values):
    """Troca as variáveis conhecidas; o resto do texto fica como está."""
    return VARIABLE.sub(lambda m: str(values[m[1]]) if m[1] in values else m[0], text or "")


def custom(account_id, purpose):
    return MessageTemplate.all_objects.filter(account_id=account_id, purpose=purpose, deleted_at__isnull=True).first()


def _own(row, spec):
    """{campo: texto}: o da conta, com o desenho padrão onde ela não mudou."""
    return {f: (getattr(row, f, "") or DESIGN[f]) if f in DESIGN else getattr(row or spec, f) for f in FIELDS}


def texts(account_id, purpose):
    """{subject, body, button, footer, html, css} que valem para a conta."""
    return _own(custom(account_id, purpose), SPECS[purpose])


def render(account, purpose, values, source=None):
    """(assunto, texto, html) com as variáveis trocadas. Os valores e o texto entram escapados: nunca viram marcação."""
    own = source or texts(account.pk, purpose)
    subject = " ".join(fill(own["subject"], values).split())
    # Variável que veio vazia não deixa um buraco no meio do texto.
    body, footer = ("\n\n".join(p for p in PARAGRAPHS.split(fill(as_text(own[f]), values).strip()) if p.strip())
                    for f in ("body", "footer"))
    link = values.get("link") or ""
    lines = [body]
    if link and link not in body:
        lines.append(f"Pague por este link: {link}")
    if footer:
        lines.append(footer)
    return subject[:200], "\n\n".join(lines), _document(account, own, values, body, footer)


def _lines(text):
    return "<br>".join(escape(line) for line in str(text).split("\n"))


def _paragraphs(text):
    return "".join(f"<p>{_lines(p)}</p>" for p in PARAGRAPHS.split(text))


def _document(account, own, values, body, footer):
    link = values.get("link") or ""
    link = link if link.startswith(("https://", "http://")) else ""
    source, (logo_url, logo_width) = own["html"], logo(account)
    if is_rich(own["body"]):  # do editor: a marcação da conta, com os valores escapados (nunca viram marcação)
        # O editor (Quill 2) grava cada espaço como &nbsp;: no e-mail isso não deixa a linha quebrar.
        body_html = NBSP.sub(" ", BULLETS.sub(r"<ul>\1</ul>", own["body"]))
        rich = fill(body_html, {name: _lines(value) for name, value in values.items()})
        message = f'<div class="mensagem mensagem--rica">{rich}</div>'
    else:
        message = f'<div class="mensagem">{_paragraphs(body)}</div>'
    parts = {
        "logo": f'<img class="logo" src="{escape(logo_url)}" alt="{escape(account.name)}" width="{logo_width}">',
        "logo_url": escape(logo_url), "mensagem": message,
        "botao": f'<p class="acao"><a class="botao" href="{escape(link)}" target="_blank">{escape(own["button"] or "Abrir")}</a></p>' if link else "",
        "rodape": f'<div class="rodape">{_paragraphs(footer)}</div>' if footer else "",
    }
    if "{logo}" not in source and "{logo_url}" not in source:
        source = '<div align="center">{logo}</div>' + source
    # `fill` troca tudo numa passada só: um valor com chaves não é lido de novo como variável.
    content = fill(source, {**{name: _lines(value) for name, value in values.items()}, "link": escape(link), **parts})
    if link and escape(link) not in content:
        content += parts["botao"]  # cobrança sem o link não serve para pagar
    return ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
            f'initial-scale=1"><style>{_clean_css(own["css"])}</style></head><body style="margin:0">{_clean(content)}</body></html>')


#: O comentário do editor visual no começo do HTML (só JSON sem "<" nem ">": não abre nem fecha tag).
HTML_MARK = re.compile(r"<!-- starrp:visual \{[^<>]*?\} -->\n")


def _style_attribute(_tag, name, value):
    """Atributo style com algo proibido sai inteiro (não dá para "consertar" um CSS disfarçado)."""
    if name == "style":
        return None if css_problem(value) else value
    return value


def _clean(content, keep=None):
    """Só tags e atributos de e-mail; links e imagens só http(s)/mailto/tel; links com rel="noopener noreferrer"."""
    import nh3

    attributes = {tag: set(names) for tag, names in ATTRIBUTES.items()}
    for tag, names in (keep or {}).items():
        attributes[tag] = attributes.get(tag, set()) | names
    return nh3.clean(content, tags=TAGS, attributes=attributes, clean_content_tags={"script", "style", "title"},
                     url_schemes={"http", "https", "mailto", "tel"}, link_rel="noopener noreferrer",
                     attribute_filter=_style_attribute)


def _clean_css(css):
    """O estilo do envio: com algo proibido (gravado antes desta conferência), vale o padrão."""
    return CSS if css_problem(css) else css


def logo(account):
    """(endereço, largura) do logo do e-mail: o da empresa ou, sem ele, o do Starrp (PNG: e-mail não mostra SVG)."""
    if not account.logo_id:
        return f"{settings.FRONTEND_URL}/brand/logo.png", 140
    url = account.logo.file.url
    return (url if url.startswith("http") else f"{settings.API_URL}{url}"), 88


def check(purpose, data):
    """Confere o texto da conta: corpo preenchido e só variáveis desta mensagem. No HTML valem também as de `LAYOUT`."""
    spec, errors, out = SPECS[purpose], {}, {}
    limits = {f: MessageTemplate._meta.get_field(f).max_length for f in FIELDS}
    for field in FIELDS:
        default = DESIGN[field] if field in DESIGN else getattr(spec, field)
        out[field] = str(data.get(field) if data.get(field) is not None else default).replace("\r\n", "\n").strip() or DESIGN.get(field, "")
    # Colou um e-mail inteiro: o <style> dele vai para o campo do estilo, no lugar do padrão.
    pasted = "\n".join(css.strip() for css in STYLE_BLOCK.findall(out["html"]))
    if pasted:
        out["html"] = STYLE_BLOCK.sub("", out["html"]).strip() or HTML
        out["css"] = pasted if out["css"] == CSS else f"{out['css']}\n{pasted}"
    for field, value in out.items():
        allowed = (*spec.variables, *LAYOUT) if field == "html" else spec.variables
        unknown = sorted({name for name in VARIABLE.findall(value) if name not in allowed}) if field != "css" else []
        if unknown:
            errors[field] = (f"Variável que não existe nesta mensagem: {', '.join('{%s}' % n for n in unknown)}. "
                             f"Use: {', '.join('{%s}' % n for n in allowed)}.")
        elif len(value) > limits[field]:
            errors[field] = f"No máximo {limits[field]} caracteres."
        elif field in ("subject", "body") and not as_text(value).strip():  # o editor deixa "<p><br></p>" no vazio
            errors[field] = "Preencha este campo."
        elif field == "css" and (problem := css_problem(value)):
            errors[field] = problem
    if errors:
        raise ValidationError(errors)
    return sanitized(out)


def sanitized(values):
    """O que se grava: o HTML e o texto formatado já limpos (o que não é de e-mail sai), assunto e textos curtos numa
    linha só onde precisa. O envio limpa de novo (`_clean`): o banco nunca guarda nada que execute, mesmo se
    lido por outra tela."""
    out = dict(values)
    out["subject"] = " ".join(out["subject"].split())
    out["button"] = " ".join(out["button"].split())
    if is_rich(out["body"]):
        out["body"] = _clean(out["body"], keep={"li": {"data-list"}})
    marker = HTML_MARK.match(out["html"])  # as escolhas do editor visual (comentário que a limpeza tiraria)
    rest = out["html"][marker.end():] if marker else out["html"]
    out["html"] = (marker[0] if marker else "") + _clean(rest)
    return out


def stored(values):
    """O que vai para o banco: o desenho igual ao padrão fica vazio, e a conta recebe as melhorias dele."""
    return {f: "" if DESIGN.get(f) == value else value for f, value in values.items()}


def as_dict(account, purpose):
    spec, row = SPECS[purpose], custom(account.pk, purpose)
    return {"purpose": purpose, "label": spec.label, "help": spec.help, "customized": row is not None,
            **_own(row, spec), "has_link": "link" in spec.variables, "defaults": _own(None, spec), "own_logo": bool(account.logo_id),
            "variables": [{"name": name, "label": MEANING[name]} for name in spec.variables],
            "layout_variables": [{"name": name, "label": label} for name, label in LAYOUT.items()]}
