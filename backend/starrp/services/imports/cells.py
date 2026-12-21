"""Uma célula da planilha: do texto que a pessoa vê ("R$ 1.234,50", "02/11/2026", "Sim") ao valor que a API recebe.

`read` devolve (texto arrumado, valor da API). O texto arrumado volta para a tela: quem confere vê como o sistema
entendeu. O que não dá para entender levanta `CellError` com o motivo, e a célula fica em vermelho.
"""
import re
import unicodedata
from datetime import date, datetime, time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email

from starrp.core.documents import is_valid_cnpj, is_valid_cpf
from starrp.core.text import only_digits

MAX_CHARS = 4000
MAX_NUMBER = Decimal(10) ** 11
YES = {"sim", "s", "true", "verdadeiro", "1", "x", "yes", "ativo", "ativa"}
NO = {"nao", "n", "false", "falso", "0", "no", "inativo", "inativa"}


class CellError(ValueError):
    pass


def plain(text):
    """Sem acento, pontuação nem maiúscula: "Código de Barras*" → "codigo de barras"."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def as_text(value):
    """O que veio do Excel em texto do jeito brasileiro: 12.5 → "12,5", data → "02/11/2026"."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    if isinstance(value, datetime):
        return f"{value:%d/%m/%Y}" if value.time() == time(0) else f"{value:%d/%m/%Y %H:%M}"
    if isinstance(value, date):
        return f"{value:%d/%m/%Y}"
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return ""
        return str(int(value)) if value.is_integer() else f"{round(value, 6):f}".rstrip("0").replace(".", ",")
    return str(value).replace("\x00", "").strip()[:MAX_CHARS]


def number_of(text):
    raw = re.sub(r"R\$|[\s%]", "", text)
    if "," in raw and "." in raw and raw.rfind(".") > raw.rfind(","):  # 1,234.56 (planilha em inglês)
        raw = raw.replace(",", "")
    elif "," in raw:  # 1.234,56
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", raw):  # 1.234 é mil duzentos e trinta e quatro
        raw = raw.replace(".", "")
    if not re.fullmatch(r"-?\d+(\.\d+)?", raw):
        raise CellError("Número inválido.")
    number = Decimal(raw)
    if number < 0:
        raise CellError("O valor não pode ser negativo.")
    if number >= MAX_NUMBER:
        raise CellError("Número grande demais.")
    return number


def _br(number, places):
    return f"{number:,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _money(field, text):
    value = number_of(text).quantize(Decimal("0.01"))
    return _br(value, 2), str(value)


def _cost(field, text):
    value = number_of(text).quantize(Decimal("0.0001"))
    return _br(value, 2 if value == value.quantize(Decimal("0.01")) else 4), str(value)


def _quantity(field, text):
    value = number_of(text).quantize(Decimal("0.001"))
    return _br(value, 3).rstrip("0").rstrip(","), str(value)


def _integer(field, text):
    value = number_of(text)
    if value != value.to_integral_value() or value > 2_000_000_000:
        raise CellError("Use um número inteiro.")
    return str(int(value)), int(value)


def _boolean(field, text):
    word = plain(text)
    if word in YES:
        return "Sim", True
    if word in NO:
        return "Não", False
    raise CellError("Use Sim ou Não.")


def _date(field, text):
    for pattern, size in (("%d/%m/%Y", 10), ("%Y-%m-%d", 10), ("%d-%m-%Y", 10), ("%d/%m/%y", 8)):
        try:
            value = datetime.strptime(text[:size].strip(), pattern).date()
        except ValueError:
            continue
        if value.year >= 1900:
            return f"{value:%d/%m/%Y}", value.isoformat()
    raise CellError("Data inválida: use dia/mês/ano.")


def _choice(field, text):
    word = plain(text)
    for value, label in field.choices.items():
        if word in (plain(value), plain(label)):
            return label, value
    if word in field.words:
        return field.choices[field.words[word]], field.words[word]
    raise CellError(f"Use: {', '.join(field.choices.values())}.")


def _text(field, text):
    if field.max_length and len(text) > field.max_length:
        raise CellError(f"Passa de {field.max_length} letras ({len(text)}).")
    return text, text


def _document(field, text):
    digits = only_digits(text)
    # O Excel trata CPF como número e come os zeros da frente: devolve os que fecham o dígito verificador.
    if 8 <= len(digits) < 11 and is_valid_cpf(digits.zfill(11)):
        digits = digits.zfill(11)
    elif 11 <= len(digits) < 14 and not is_valid_cpf(digits) and is_valid_cnpj(digits.zfill(14)):
        digits = digits.zfill(14)
    if len(digits) == 11:
        if not is_valid_cpf(digits):
            raise CellError("CPF inválido.")
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}", digits
    if len(digits) == 14:
        if not is_valid_cnpj(digits):
            raise CellError("CNPJ inválido.")
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}", digits
    raise CellError("CPF tem 11 dígitos e CNPJ tem 14.")


def _phone(field, text):
    digits = only_digits(text)
    if len(digits) in (12, 13) and digits.startswith("55"):
        digits = digits[2:]
    if len(digits) not in (10, 11):
        raise CellError("Telefone com DDD: 10 ou 11 números.")
    return f"({digits[:2]}) {digits[2:-4]}-{digits[-4:]}", digits


def _email(field, text):
    try:
        validate_email(text)
    except ValidationError:
        raise CellError("E-mail inválido.") from None
    return _text(field, text)


def _url(field, text):
    try:
        URLValidator(schemes=["http", "https"])(text)
    except ValidationError:
        raise CellError("Link inválido: comece com https://.") from None
    return _text(field, text)


def _digits(field, text):
    """Código de tamanho fixo (NCM, CEST, CEP): completa o zero que o Excel comeu."""
    digits = only_digits(text)
    if len(digits) == field.size - 1:
        digits = digits.zfill(field.size)
    if len(digits) != field.size:
        raise CellError(f"São {field.size} números.")
    return digits, digits


def _barcode(field, text):
    from starrp.services.barcodes import ean_check_digit_ok

    code = re.sub(r"\s", "", text)
    if re.fullmatch(r"\d+([.,]\d+)?[eE]\+?\d+", code):
        raise CellError("O Excel encurtou este código: formate a coluna como texto e copie de novo.")
    if len(code) > 32:
        raise CellError("Código de barras com mais de 32 letras.")
    if code.isdigit() and len(code) in (8, 12, 13, 14) and not code.startswith("2") and not ean_check_digit_ok(code):
        raise CellError("Dígito verificador do código de barras inválido.")
    return code, code


#: As 27 UFs (as mesmas de `services/sefaz.UF_CODES`): "ZZ" não passa só por ter duas letras.
STATES = frozenset("AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split())


def _state(field, text):
    value = text.strip().upper()
    if value not in STATES:
        raise CellError("Use a sigla de um estado: SP, RJ...")
    return value, value


READERS = {
    "text": _text, "long": _text, "money": _money, "cost": _cost, "quantity": _quantity, "integer": _integer,
    "boolean": _boolean, "date": _date, "choice": _choice, "document": _document, "phone": _phone, "email": _email, "url": _url,
    "digits": _digits, "barcode": _barcode, "state": _state, "relation": _text, "variant": _text,
}


def read(field, text):
    return READERS[field.kind](field, text)
