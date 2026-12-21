"""Lê a planilha (.xlsx ou .csv) linha a linha, sem carregar tudo na memória: quem chama grava em blocos e a tela vai
enchendo. O cabeçalho é a linha com mais colunas reconhecidas entre as primeiras (muita planilha tem um título antes)."""
import csv
import io
import itertools

from starrp.services.cosmos.attachments import AttachmentError, _decode, check_zip
from starrp.services.imports.cells import as_text

MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 60
HEADER_SEARCH = 10  # linhas do começo onde o cabeçalho pode estar
MAX_BLANKS = 1000  # planilha "vazia" até a linha um milhão: para de procurar
EXCEL = (".xlsx", ".xlsm")
TEXT = (".csv", ".tsv", ".txt")
BROKEN = "Não consegui abrir a planilha. Salve como .xlsx ou .csv e envie de novo."


class SheetError(Exception):
    """O arquivo não dá para ler; a mensagem vai para a tela."""


def check_name(name):
    lower = (name or "").lower()
    if lower.endswith(".xls"):
        raise SheetError("Planilha .xls (Excel antigo) não é lida: salve como .xlsx ou .csv.")
    if not lower.endswith(EXCEL + TEXT):
        raise SheetError("Envie uma planilha .xlsx ou .csv.")


def _excel(raw):
    from openpyxl import load_workbook

    try:
        check_zip(raw)
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except AttachmentError as error:
        raise SheetError(str(error)) from error
    except Exception as error:  # noqa: BLE001 — arquivo corrompido ou que não é xlsx de verdade
        raise SheetError(BROKEN) from error
    try:
        for sheet in book.worksheets:  # a primeira aba com conteúdo
            sheet.reset_dimensions()  # alguns sistemas gravam um tamanho errado e as linhas sumiriam
            found = False
            for line, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                cells = [as_text(value) for value in row[:MAX_COLUMNS]]
                found = found or any(cells)
                yield line, cells
            if found:
                return
    finally:
        book.close()


def _csv(raw):
    text = _decode(raw)
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:  # uma coluna só, ou amostra ambígua: o separador mais frequente
        delimiter = max(";,\t", key=sample.count)
    lines = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    for row in lines:
        yield lines.line_num, [as_text(value) for value in row[:MAX_COLUMNS]]


def _filled(rows):
    blanks = 0
    for line, cells in rows:
        if any(cells):
            blanks = 0
            yield line, cells
        else:
            blanks += 1
            if blanks > MAX_BLANKS:
                return


def open_sheet(name, raw, score):
    """(cabeçalhos, linhas). `score(cabeçalhos)`: quantas colunas o cadastro reconhece naquela linha."""
    check_name(name)
    rows = _filled(_excel(raw) if name.lower().endswith(EXCEL) else _csv(raw))
    try:
        first = list(itertools.islice(rows, HEADER_SEARCH))
    except SheetError:
        raise
    except Exception as error:  # noqa: BLE001 — erro do openpyxl/csv no meio do arquivo
        raise SheetError(BROKEN) from error
    if not first:
        raise SheetError("A planilha está vazia.")
    best = max(range(len(first)), key=lambda i: (score(first[i][1]), -i))
    headers = list(first[best][1])
    while headers and not headers[-1]:
        headers.pop()
    return headers, _body(itertools.chain(first[best + 1:], rows))


def _body(rows):
    try:
        yield from rows
    except Exception as error:  # noqa: BLE001
        raise SheetError(BROKEN) from error
