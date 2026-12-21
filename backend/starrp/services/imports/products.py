"""Importação de produtos. A linha acha o produto pelo SKU, depois pelo código de barras e, sem nenhum dos dois na
planilha, pelo nome (só quando há um produto com ele). Categoria e marca que não existem são criadas ao aprovar."""
from decimal import Decimal
from html import escape

from starrp.models import Module, Product, ProductBarcode, ProductVariant
from starrp.models.catalog import Unit
from starrp.services.imports.base import Field, Importer, unique_name
from starrp.services.imports.cells import plain

ACTIVE = Field("is_active", "Ativo", "boolean", ("situacao", "status"), hint="Sim ou Não")
VARIABLE, KIT, SERVICE = Product.Type.VARIABLE, Product.Type.KIT, Product.Type.SERVICE


def find_variant(code):
    """A variante pelo SKU ou pelo código de barras."""
    found = (ProductVariant.objects.filter(sku__iexact=code, product__deleted_at__isnull=True)
             .select_related("product").first())
    return found or variant_by_barcode(code)


def variant_by_barcode(code):
    row = (ProductBarcode.objects.filter(code=code, variant__deleted_at__isnull=True, variant__product__deleted_at__isnull=True)
           .select_related("variant__product").first())
    return row.variant if row else None


class Products(Importer):
    resource, label, area, path = "products", "Produtos", "catalog", "/catalog/products/"
    fields = (
        Field("name", "Nome", aliases=("produto", "nome do produto", "item", "titulo"), required=True, max_length=180),
        Field("sku", "SKU", aliases=("codigo", "cod", "codigo interno", "codigo do produto", "cod produto"), max_length=60,
              hint="Código interno. Se já existir, a linha altera o produto."),
        Field("barcode", "Código de barras", "barcode", ("ean", "gtin", "ean gtin", "codigo ean", "cod barras", "barras")),
        Field("price", "Preço", "money", ("preco de venda", "valor", "venda", "preco venda", "valor de venda")),
        Field("promotional_price", "Preço promocional", "money", ("promocao", "preco de promocao", "promocional")),
        Field("category", "Categoria", "relation", ("departamento", "grupo", "secao"),
              hint="Nome ou caminho (Calçados > Tênis). A que não existir é criada."),
        Field("brand", "Marca", "relation", ("fabricante",), max_length=120, hint="A que não existir é criada."),
        Field("reference", "Referência", aliases=("ref",), max_length=60),
        Field("model_name", "Modelo", max_length=80),
        Field("type", "Tipo", "choice", choices=dict(Product.Type.choices), words={
            "com variacao": VARIABLE, "com grade": VARIABLE, "grade": VARIABLE, "kit": KIT, "combo": KIT,
            "produto": Product.Type.SIMPLE, "produto simples": Product.Type.SIMPLE}),
        Field("unit", "Unidade", "choice", ("un", "unid", "unidade de medida", "medida"), choices=dict(Unit.choices),
              words={"und": "UN", "unid": "UN", "pc": "UN", "pca": "UN", "peca": "UN", "kilo": "KG", "lt": "L", "mt": "M"}),
        Field("ncm", "NCM", "digits", size=8),
        Field("cest", "CEST", "digits", size=7),
        Field("description", "Descrição", "long", ("descricao completa", "detalhes")),
        Field("min_stock", "Estoque mínimo", "quantity", ("minimo",)),
        Field("gross_weight", "Peso bruto", "quantity", ("peso", "peso kg"), hint="Em quilos."),
        Field("initial_stock", "Estoque inicial", "quantity", ("estoque", "quantidade", "qtd", "saldo"),
              hint="Só em produto novo."),
        Field("initial_cost", "Custo", "cost", ("custo unitario", "preco de custo", "valor de custo", "custo inicial"),
              hint="Custo do estoque inicial."),
        ACTIVE,
    )
    # O que é da variação e o que é do produto (a API os separa; na planilha é tudo uma linha só).
    VARIANT = ("sku", "price", "promotional_price", "min_stock", "gross_weight")
    PRODUCT = ("name", "reference", "model_name", "type", "unit", "ncm", "cest")

    def match(self, headers):
        columns = super().match(headers)
        if "name" not in {column["field"] for column in columns}:  # planilha que chama o nome de "Descrição"
            for column in columns:
                if column["field"] == "description":
                    column["field"] = "name"
        return columns

    def find(self, scope, out):
        sku, code, name = out.parsed.get("sku"), out.parsed.get("barcode"), out.parsed.get("name")
        by_sku = (ProductVariant.objects.filter(sku__iexact=sku, product__deleted_at__isnull=True)
                  .select_related("product").first()) if sku else None
        by_code = variant_by_barcode(code) if code else None
        if by_sku and by_code and by_sku.pk != by_code.pk:
            out.errors["barcode"] = f"Este código é de outro produto: {by_code.display_name}."
        out.target = by_sku or by_code
        if out.target is None and name:
            self._by_name(out, name, alone=not out.values.get("sku") and not out.values.get("barcode"))
        if out.target is not None:
            out.key = f"id:{out.target.pk}"
            if sku and out.target.sku != sku:
                out.notes["sku"] = f"O SKU muda: era {out.target.sku}."
        elif sku:
            out.key = f"sku:{sku.lower()}"
        elif code:
            out.key = f"barcode:{code}"
        elif name:
            out.key = f"name:{plain(name)}"

    def _by_name(self, out, name, alone):
        same = Product.objects.filter(name__iexact=name)
        if not alone:
            if same.exists():
                out.notes["name"] = "Já existe um produto com este nome: entra como outro."
            return
        product = unique_name(Product.objects, name)
        if product is None:
            if same.exists():
                out.errors["name"] = "Há mais de um produto com este nome: informe o SKU ou o código de barras."
        elif product.type == VARIABLE:
            out.errors["name"] = "Este produto tem grade: informe o SKU ou o código de barras da variação."
        else:
            out.target = product.default_variant

    def review(self, scope, out):
        self.relation(out, "category", scope.category, "Categoria nova: será criada.")
        self.relation(out, "brand", scope.brand, "Marca nova: será criada.")
        kind = out.parsed.get("type")
        if out.target is None:
            if kind == VARIABLE:
                out.errors["type"] = "Produto com grade se cadastra na tela de Produtos."
            elif kind == KIT:
                out.errors["type"] = "Kit se cadastra na tela de Produtos, com os itens dele."
            if "price" not in out.values:
                out.notes["price"] = "Sem preço: entra com R$ 0,00."
            self._stock(scope, out, kind)
            return
        product = out.target.product
        for name in ("initial_stock", "initial_cost"):
            out.ignore(name, "Só vale em produto novo: ignorado.")
        if product.type == VARIABLE:  # cada linha é uma variação: o que é do produto fica como está
            for name in (*self.PRODUCT, "category", "brand", "description"):
                out.ignore(name, "Produto com grade: a linha altera só a variação.")
        elif kind and kind != product.type and (KIT in (kind, product.type) or kind == VARIABLE):
            out.errors["type"] = "Mude o tipo deste produto na tela de Produtos."

    def _stock(self, scope, out, kind):
        if not Decimal(out.parsed.get("initial_stock") or 0):
            out.parsed.pop("initial_stock", None)
            if "initial_stock" not in out.errors:
                out.ignore("initial_cost", "Sem estoque inicial: o custo é ignorado.")
            return
        if kind == SERVICE:
            why = "Serviço não tem estoque: ignorado."
        elif not scope.account.has_module(Module.STOCK):
            why = "O módulo de estoque está desligado: ignorado."
        else:
            if not scope.can("stock.manage"):
                out.errors["initial_stock"] = "Você não tem permissão para lançar estoque."
            elif scope.store is None:
                out.errors["initial_stock"] = "Escolha a filial no topo da tela e importe de novo, ou apague este valor."
            return
        out.ignore("initial_stock", why)
        out.ignore("initial_cost", why)

    def target_id(self, out):
        return out.target.product_id

    def body(self, scope, out):
        parsed, target = out.parsed, out.target
        body = {name: parsed[name] for name in self.PRODUCT if name in parsed}
        if "category" in parsed:
            body["category"] = scope.category(parsed["category"], create=True)
        if "brand" in parsed:
            body["brand"] = scope.brand(parsed["brand"], create=True)
        if "description" in parsed:
            body["description"] = "<p>" + escape(parsed["description"]).replace("\n", "<br>") + "</p>"
        variant = {name: parsed[name] for name in self.VARIANT if name in parsed}
        if "is_active" in parsed:
            grid = target is not None and target.product.type == VARIABLE
            (variant if grid else body)["is_active"] = parsed["is_active"]
        code = parsed.get("barcode")
        if target is None:
            body.update({name: parsed[name] for name in ("initial_stock", "initial_cost") if name in parsed})
            barcodes = {"barcodes": [{"code": code, "is_primary": True}]} if code else {}
            return {**body, "variants": [{**variant, **barcodes, "is_default": True}]}
        current = list(target.barcodes.filter(deleted_at__isnull=True))
        if code and code not in {row.code for row in current}:
            variant["barcodes"] = [*({"code": row.code, "is_primary": row.is_primary} for row in current),
                                   {"code": code, "is_primary": not any(row.is_primary for row in current)}]
        if variant:  # a lista de variantes vai sempre COMPLETA: a que faltasse seria excluída
            siblings = target.product.variants.filter(deleted_at__isnull=True).order_by("position", "created_at")
            body["variants"] = [{"id": str(row.pk), "is_default": row.is_default, **(variant if row.pk == target.pk else {})}
                                for row in siblings]
        return body
