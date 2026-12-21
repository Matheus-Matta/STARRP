"""Os cadastros que aceitam planilha: produtos, clientes e fornecedores (arquivos próprios), categorias, marcas e preços
de concorrentes. Cadastro novo: uma classe `Importer` e uma linha em `IMPORTERS`."""
from decimal import Decimal

from starrp.models import Brand, Category, Module
from starrp.services.imports.base import Field, Importer, unique_name
from starrp.services.imports.cells import CellError, plain
from starrp.services.imports.partners import Customers, Suppliers
from starrp.services.imports.products import ACTIVE, Products, find_variant


class Categories(Importer):
    resource, label, area, path = "categories", "Categorias", "catalog", "/catalog/categories/"
    fields = (
        Field("name", "Nome", aliases=("categoria", "nome da categoria"), required=True, max_length=120),
        Field("parent", "Categoria acima", "relation", ("categoria pai", "pai", "dentro de"),
              hint="Vazio = categoria principal. A que não existir é criada."),
        Field("position", "Ordem", "integer", ("posicao",)),
        ACTIVE,
    )

    def find(self, scope, out):
        name, parent = out.parsed.get("name"), out.parsed.get("parent")
        if not name:
            return
        if ">" in name:
            out.errors["name"] = "Escreva só o nome e use a coluna Categoria acima."
            return
        try:
            above = scope.category(parent) if parent else None
        except CellError:
            return  # `review` explica na coluna da categoria acima
        if above or not parent:
            found = Category.objects.filter(name__iexact=name, parent_id=above).first()
            # Sem a categoria acima na planilha, o nome basta quando há uma só com ele.
            out.target = found or (None if parent else unique_name(Category.objects, name))
        out.key = f"id:{out.target.pk}" if out.target else f"{plain(parent or '')}>{plain(name)}"

    def review(self, scope, out):
        self.relation(out, "parent", scope.category, "Categoria nova: será criada.")

    def body(self, scope, out):
        body = dict(out.parsed)
        if "parent" in body:
            body["parent"] = scope.category(body["parent"], create=True)
        return body

    def save(self, scope, out):
        super().save(scope, out)
        scope.forget()  # a próxima linha pode ficar dentro desta


class Brands(Importer):
    resource, label, area, path = "brands", "Marcas", "catalog", "/catalog/brands/"
    fields = (
        Field("name", "Nome", aliases=("marca", "nome da marca"), required=True, max_length=120),
        Field("supplier", "Fornecedor", "relation", hint="Precisa já estar cadastrado."),
        ACTIVE,
    )

    def find(self, scope, out):
        name = out.parsed.get("name")
        if name:
            out.target = Brand.objects.filter(name__iexact=name).first()
            out.key = f"id:{out.target.pk}" if out.target else f"name:{plain(name)}"

    def review(self, scope, out):
        self.relation(out, "supplier", scope.supplier, "")

    def body(self, scope, out):
        body = dict(out.parsed)
        if "supplier" in body:
            body["supplier"] = scope.supplier(body["supplier"])
        return body


class CompetitorPrices(Importer):
    """Cada linha é uma pesquisa nova: não altera nem confere repetição."""

    resource, label, area, path = "competitor_prices", "Preços de concorrentes", "pricing", "/competitor-prices/"
    module = Module.PRICING
    fields = (
        Field("variant", "Produto", "variant", ("sku", "codigo", "codigo de barras", "ean", "gtin"), required=True,
              hint="SKU ou código de barras."),
        Field("competitor", "Concorrente", aliases=("loja", "site"), required=True, max_length=120),
        Field("price", "Preço", "money", ("valor", "preco do concorrente"), required=True),
        Field("observed_on", "Visto em", "date", ("data", "dia"), hint="Vazio = hoje."),
        Field("url", "Link", "url", ("endereco",), max_length=500),
        Field("notes", "Observação", aliases=("observacoes", "obs"), max_length=200),
    )

    def review(self, scope, out):
        if "variant" in out.parsed:
            variant = find_variant(out.parsed["variant"])
            if variant is None:
                out.errors["variant"] = "Nenhum produto com este SKU ou código de barras."
            else:
                out.parsed["variant"] = str(variant.pk)
                out.notes["variant"] = variant.display_name
        if "price" in out.parsed and not Decimal(out.parsed["price"]):
            out.errors["price"] = "Informe um preço maior que zero."


IMPORTERS = {kind.resource: kind() for kind in (Products, Customers, Suppliers, Categories, Brands, CompetitorPrices)}
