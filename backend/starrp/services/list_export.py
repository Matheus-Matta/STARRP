"""As linhas de uma lista em planilha (Excel ou CSV), com as colunas que a tela mostra. O PDF é a página de impressão."""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from openpyxl import Workbook
from rest_framework.exceptions import ValidationError

from starrp.core.text import spreadsheet_safe
from starrp.services.report_export import _write_table

DECIMAL_TEXT = re.compile(r"^-?\d+\.\d+$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_COLUMNS = 60
# O tipo da coluna na tela → o formato da célula no Excel. O que não está aqui sai como texto.
NUMERIC = {"money": "money", "quantity": "quantity", "percent": "percent", "number": "number"}


def clean_columns(columns):
    columns = columns or [{"key": "id", "label": "id"}]
    if not isinstance(columns, list) or len(columns) > MAX_COLUMNS or not all(
            isinstance(c, dict) and isinstance(c.get("key"), str) and isinstance(c.get("map") or {}, dict)
            for c in columns):
        raise ValidationError({"columns": "Colunas inválidas."})
    return [{"key": c["key"], "label": str(c.get("label") or c["key"]), "map": c.get("map") or {},
             "type": str(c.get("type") or "")} for c in columns]


def _moment(value):
    """Data e hora no fuso da loja, como a tela mostra."""
    moment = value if isinstance(value, datetime) else parse_datetime(str(value))
    if moment is None:
        return str(value)
    return f"{timezone.localtime(moment) if timezone.is_aware(moment) else moment:%d/%m/%Y %H:%M}"


def text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    if isinstance(value, (Decimal, float)):
        return f"{value}".replace(".", ",")
    if isinstance(value, (list, tuple)):
        return ", ".join(text(v) for v in value)
    if isinstance(value, dict):
        return str(value.get("name") or value.get("label") or value.get("id") or "")
    # Decimal vem do serializer como texto ("25.00"): no Excel BR o separador é vírgula.
    if isinstance(value, str) and DECIMAL_TEXT.match(value):
        return value.replace(".", ",")
    return str(value)


def _value(column, row):
    """(valor, é texto pronto?) da célula, já com o rótulo da tela no lugar do código."""
    value = row.get(column["key"])
    mapped = column["map"].get(str(value).lower() if isinstance(value, bool) else str(value))
    if mapped is not None:
        return text(mapped)
    if value not in (None, "") and column["type"] in ("date", "datetime") and not DAY.match(str(value)):
        return _moment(value)
    return value


def to_csv(columns, rows):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow([spreadsheet_safe(c["label"]) for c in columns])
    for row in rows:
        line = []
        for column in columns:
            value = _value(column, row)
            if column["type"] == "date" and DAY.match(str(value or "")):
                value = "/".join(reversed(str(value).split("-")))
            line.append(spreadsheet_safe(text(value)))
        writer.writerow(line)
    return ("﻿" + out.getvalue()).encode("utf-8")  # BOM: o Excel abre os acentos certos


def _cell(column, value):
    if column["type"] in NUMERIC:
        try:
            return None if value in (None, "") else Decimal(str(value))
        except InvalidOperation:  # "A combinar" numa coluna de valor
            return text(value)
    if column["type"] == "date" and DAY.match(str(value or "")):
        return value
    return text(value)


def to_xlsx(columns, rows):
    book = Workbook()
    book.active.title = "Lista"
    # Cada coluna com a sua chave (`c0`, `c1`...): duas podem mostrar o mesmo campo de jeitos diferentes.
    kinds = [NUMERIC.get(c["type"]) or ("date" if c["type"] == "date" else "text") for c in columns]
    heads = [(c["label"], f"c{i}", kinds[i]) for i, c in enumerate(columns)]
    lines = []
    for row in rows:
        cells = {}
        for i, column in enumerate(columns):
            cells[f"c{i}"] = _cell(column, _value(column, row))
        lines.append(cells)
    _write_table(book.active, heads, lines)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


FORMATS = {
    "csv": (to_csv, "text/csv; charset=utf-8"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}
