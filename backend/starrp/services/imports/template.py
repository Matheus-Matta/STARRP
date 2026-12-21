"""A planilha modelo de um cadastro: uma aba só com o cabeçalho, para preencher, e outra explicando cada coluna."""
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from starrp.services.report_export import BOLD, HEAD_FILL

# Em colunas de código o Excel come os zeros da frente e encurta os números longos: já nascem como texto.
AS_TEXT = {"text", "barcode", "document", "phone", "digits", "variant"}
HOW = {
    "money": "Valor: 1234,50", "cost": "Valor: 12,50", "quantity": "Quantidade: 10 ou 1,5", "integer": "Número inteiro",
    "boolean": "Sim ou Não", "date": "Data: 31/12/2026", "document": "CPF ou CNPJ, com ou sem pontos",
    "phone": "Com DDD: (11) 98765-4321", "email": "nome@empresa.com.br", "url": "https://...", "state": "Sigla: SP",
}


def build(importer):
    book = Workbook()
    sheet, help_sheet = book.active, book.create_sheet("Como preencher")
    sheet.title = importer.label[:31]
    for index, field in enumerate(importer.fields, start=1):
        cell = sheet.cell(row=1, column=index, value=field.label)
        cell.font, cell.fill = BOLD, HEAD_FILL
        column = sheet.column_dimensions[get_column_letter(index)]
        column.width = max(14, len(field.label) + 4)
        if field.kind in AS_TEXT:
            column.number_format = "@"
    sheet.freeze_panes = "A2"

    for index, title in enumerate(("Coluna", "Obrigatória", "O que escrever"), start=1):
        cell = help_sheet.cell(row=1, column=index, value=title)
        cell.font, cell.fill = BOLD, HEAD_FILL
    for line, field in enumerate(importer.fields, start=2):
        how = HOW.get(field.kind) or (f"{field.size} números" if field.size else "") or ", ".join(field.choices.values())
        help_sheet.cell(row=line, column=1, value=field.label)
        help_sheet.cell(row=line, column=2, value="Sim, em cadastro novo" if field.required else "")
        text = ". ".join(dict.fromkeys(part.rstrip(".") for part in (how, field.hint) if part))
        help_sheet.cell(row=line, column=3, value=text).alignment = Alignment(wrap_text=True)
    note = help_sheet.cell(row=len(importer.fields) + 3, column=1,
                           value="Nada é gravado ao enviar: você confere e corrige as linhas na tela antes de aprovar. "
                                 "Célula vazia não altera o que já está cadastrado.")
    note.font = Font(italic=True)
    for letter, width in zip("ABC", (24, 22, 70), strict=True):
        help_sheet.column_dimensions[letter].width = width
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
