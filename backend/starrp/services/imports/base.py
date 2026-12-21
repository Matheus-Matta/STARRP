"""O que é comum a todo cadastro importável: reconhecer as colunas, conferir a linha e gravar pela API.

`check` só lê (a tela mostra o resultado antes de aprovar); `save` grava em nome de quem aprovou. A mesma conferência
roda de novo na hora de gravar: entre uma coisa e outra o cadastro pode ter mudado.

Vale para todos: célula vazia não altera o que já existe, e o obrigatório só é cobrado em registro novo.
"""
import re
from dataclasses import dataclass, field

from starrp.models import Module
from starrp.services.imports import cells
from starrp.services.imports.cells import CellError, plain

REQUIRED = "Obrigatório para cadastrar."


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"
    aliases: tuple = ()
    required: bool = False
    max_length: int = 0
    size: int = 0
    choices: dict = field(default_factory=dict)
    words: dict = field(default_factory=dict)  # outros jeitos de escrever uma opção, já sem acento
    hint: str = ""


@dataclass
class Checked:
    values: dict = field(default_factory=dict)  # {campo: texto arrumado}
    parsed: dict = field(default_factory=dict)  # {campo: valor da API}
    errors: dict = field(default_factory=dict)
    notes: dict = field(default_factory=dict)
    target: object = None  # o registro que a linha altera; `None` = novo
    key: str = ""

    def ignore(self, name, note):
        if name in self.parsed:
            self.parsed.pop(name)
            self.notes[name] = note


class Importer:
    resource = label = area = path = ""
    module = Module.BASE
    fields = ()

    def __init__(self):
        self.by_name = {f.name: f for f in self.fields}
        self._headers = {}
        for item in self.fields:
            for name in (item.label, item.name, *item.aliases):
                self._headers.setdefault(plain(name), item.name)

    # ── colunas ──────────────────────────────────────────────────────────────
    def field_of(self, header):
        return self._headers.get(plain(re.sub(r"\(.*?\)", " ", str(header))), "")

    def match(self, headers):
        """[{index, header, field}]: cada campo fica com a primeira coluna que o reconhece."""
        used, columns = set(), []
        for index, header in enumerate(headers):
            name = self.field_of(header)
            if name in used:
                name = ""
            used.add(name)
            columns.append({"index": index, "header": header[:120] or f"Coluna {index + 1}", "field": name})
        return columns

    def score(self, headers):
        return len({self.field_of(header) for header in headers if header} - {""})

    # ── conferência ──────────────────────────────────────────────────────────
    def check(self, scope, values):
        out = Checked()
        for item in self.fields:
            text = str(values.get(item.name) or "").strip()
            if not text:
                continue
            try:
                shown, value = cells.read(item, text)
            except CellError as error:
                out.values[item.name], out.errors[item.name] = text, str(error)
                continue
            out.values[item.name], out.parsed[item.name] = shown, value
        self.find(scope, out)
        if out.target is None:
            for item in self.fields:
                if item.required and not out.values.get(item.name):
                    out.errors[item.name] = REQUIRED
        elif not scope.can(f"{self.area}.update"):
            out.errors["_"] = "Já existe, e você não tem permissão para alterar este cadastro."
        self.review(scope, out)
        out.key = out.key[:200]
        return out

    def find(self, scope, out):
        """Acha o registro que a linha altera (`out.target`) e o que a identifica (`out.key`)."""

    def review(self, scope, out):
        """Regras próprias e relações: erros e avisos."""

    def relation(self, out, name, find, note):
        """Confere uma relação pelo nome. `note`: o aviso se ela vai ser criada; vazio = precisa existir."""
        if name not in out.parsed:
            return
        try:
            if find(out.parsed[name]) is None:
                (out.notes if note else out.errors)[name] = note or "Não encontrado: cadastre antes ou corrija o nome."
        except CellError as error:
            out.errors[name] = str(error)

    # ── gravação ─────────────────────────────────────────────────────────────
    def save(self, scope, out):
        """Grava a linha conferida. A API recusou: `SaveError`."""
        body = self.body(scope, out)
        if out.target is None:
            scope.send("POST", self.path, body, self.by_name)
        elif body:
            scope.send("PATCH", f"{self.path}{self.target_id(out)}/", body, self.by_name)

    def target_id(self, out):
        return out.target.pk

    def body(self, scope, out):
        return dict(out.parsed)


def unique_name(queryset, name):
    """O registro com este nome, só quando é um só."""
    rows = list(queryset.filter(name__iexact=name)[:2])
    return rows[0] if len(rows) == 1 else None
