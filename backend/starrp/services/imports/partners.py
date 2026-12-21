"""Importação de clientes e fornecedores. A linha acha o cadastro pelo CPF/CNPJ, depois pelo e-mail e depois por nome e
telefone juntos. Só o nome igual não basta: entra como outro, com aviso (homônimos existem)."""
from decimal import Decimal

from starrp.core import ownership
from starrp.core.text import only_digits
from starrp.models import Customer, Supplier
from starrp.models.partners import PersonType
from starrp.services.imports.base import Field, Importer
from starrp.services.imports.cells import plain
from starrp.services.imports.products import ACTIVE

ADDRESS = (
    Field("zip_code", "CEP", "digits", size=8),
    Field("street", "Endereço", aliases=("rua", "logradouro", "avenida"), max_length=180),
    Field("number", "Número", aliases=("num", "nro", "n"), max_length=20),
    Field("complement", "Complemento", max_length=120),
    Field("district", "Bairro", max_length=120),
    Field("city", "Cidade", aliases=("municipio",), max_length=120),
    Field("state", "Estado", "state", ("uf",), hint="Sigla: SP, RJ..."),
)
ADDRESS_NAMES = tuple(item.name for item in ADDRESS)
PERSON = Field("person_type", "Tipo de pessoa", "choice", ("tipo", "pessoa"), choices=dict(PersonType.choices), words={
    "fisica": "F", "pf": "F", "cpf": "F", "juridica": "J", "pj": "J", "cnpj": "J", "empresa": "J"},
    hint="Com CPF ou CNPJ, ele decide.")
DOCUMENT = Field("document", "CPF/CNPJ", "document", ("cpf", "cnpj", "documento", "cpf ou cnpj"),
                 hint="Se já existir, a linha altera o cadastro.")
PHONE = Field("phone", "Telefone", "phone", ("celular", "whatsapp", "fone"), hint="Com DDD.")
EMAIL = Field("email", "E-mail", "email", ("email",), max_length=254)
LEGAL = Field("legal_name", "Razão social", max_length=180)
REGISTRATION = Field("state_registration", "Inscrição estadual", aliases=("ie",), max_length=20)
NOTES = Field("notes", "Observações", "long", ("observacao", "obs", "anotacoes"))


class Party(Importer):
    area, model = "partners", None
    default_type = PersonType.INDIVIDUAL

    def find(self, scope, out):
        document, email = out.parsed.get("document"), out.parsed.get("email")
        phone, name = out.parsed.get("phone"), out.parsed.get("name")
        rows = ownership.scope(self.model.objects.all(), scope.user, self.area)
        target = rows.filter(document=document).first() if document else None
        if document and target is None and self.model.objects.filter(document=document).exists():
            out.errors["document"] = "Este CPF/CNPJ já está em um cadastro que não é vinculado a você."
        free = rows.filter(document="") if document else rows  # com outro documento é outra pessoa
        if target is None and email:
            found = list(free.filter(email__iexact=email)[:2])
            target = found[0] if len(found) == 1 else None
        if target is None and phone and name:
            target = next((row for row in free.filter(name__iexact=name)[:50] if only_digits(row.phone) == phone), None)
        if target is None and name and not document and rows.filter(name__iexact=name).exists():
            out.notes["name"] = "Já existe um cadastro com este nome: entra como outro."
        out.target = target
        if target is not None:
            out.key = f"id:{target.pk}"
        elif document:
            out.key = f"doc:{document}"
        elif email:
            out.key = f"email:{email.lower()}"
        elif name and phone:
            out.key = f"phone:{phone}:{plain(name)}"

    def review(self, scope, out):
        document = out.parsed.get("document")
        if document:
            out.parsed["person_type"] = PersonType.COMPANY if len(document) == 14 else PersonType.INDIVIDUAL
        elif out.target is None:
            out.parsed.setdefault("person_type", self.default_type)


class Customers(Party):
    resource, label, path, model = "customers", "Clientes", "/customers/", Customer
    fields = (
        Field("name", "Nome", aliases=("cliente", "nome do cliente", "nome completo", "nome fantasia"), required=True,
              max_length=180),
        DOCUMENT, PHONE, EMAIL,
        Field("birth_date", "Nascimento", "date", ("data de nascimento", "aniversario", "data nascimento")),
        PERSON, LEGAL, REGISTRATION, *ADDRESS,
        Field("credit_limit", "Limite do crediário", "money", ("limite de credito", "limite")),
        Field("accepts_marketing", "Recebe mensagens", "boolean", ("aceita marketing", "marketing"), hint="Sim ou Não"),
        NOTES, ACTIVE,
    )

    def review(self, scope, out):
        super().review(scope, out)
        if "credit_limit" not in out.parsed:
            return
        current = out.target.credit_limit if out.target is not None else 0
        if Decimal(out.parsed["credit_limit"]) != current and not (
                scope.can("finance.manage") or scope.can("partners.credit")):
            out.errors["credit_limit"] = "Só quem gerencia o financeiro muda o limite do crediário."

    def body(self, scope, out):
        body = {name: value for name, value in out.parsed.items() if name not in ADDRESS_NAMES}
        address = {name: out.parsed[name] for name in ADDRESS_NAMES if name in out.parsed}
        if address:  # a lista de endereços vai COMPLETA: o que faltasse seria apagado
            rows = list(out.target.addresses.filter(deleted_at__isnull=True)) if out.target is not None else []
            main = next((row for row in rows if row.is_default), rows[0] if rows else None)
            body["addresses"] = [{"id": str(row.pk), "is_default": row is main, "is_billing": row.is_billing,
                                  "label": row.label, **(address if row is main else {})} for row in rows
                                 ] or [{**address, "is_default": True}]
        return body


class Suppliers(Party):
    resource, label, path, model = "suppliers", "Fornecedores", "/suppliers/", Supplier
    default_type = PersonType.COMPANY
    fields = (
        Field("name", "Nome", aliases=("fornecedor", "nome fantasia", "nome do fornecedor"), required=True, max_length=180),
        DOCUMENT, LEGAL, REGISTRATION,
        Field("contact_name", "Contato", aliases=("nome do contato", "representante", "vendedor"), max_length=120),
        PHONE, EMAIL, PERSON, *ADDRESS, NOTES, ACTIVE,
    )
