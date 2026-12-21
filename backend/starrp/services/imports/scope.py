"""O que a conta já tem, visto por quem importa: permissões, filial e as relações achadas pelo nome.

Tudo é gravado pela API em nome da pessoa (a ponte da Cosmos, que monta a mesma requisição da tela): valem o perfil de
acesso, o recorte por filial, a validação e o histórico. Use dentro de `tenant_context(conta)`.
"""
from starrp.core.permissions import has_permission_code
from starrp.models import Brand, Category, Store, Supplier
from starrp.services.cosmos import bridge
from starrp.services.imports.cells import CellError, plain

PATHS = {Category: "/catalog/categories/", Brand: "/catalog/brands/"}


class SaveError(Exception):
    """A API recusou. `errors`: {campo: motivo}; `_` é a linha toda."""

    def __init__(self, errors):
        super().__init__(str(errors))
        self.errors = errors


def _flatten(message, name="_"):
    """{"variants": [{"sku": ["Já existe."]}]} → [("sku", "Já existe.")]."""
    if isinstance(message, dict):
        for key, value in message.items():
            yield from _flatten(value, name if key in ("detail", "non_field_errors") else str(key))
    elif isinstance(message, (list, tuple)):
        for value in message:
            yield from _flatten(value, name)
    elif message not in (None, ""):
        yield name, str(message)


def api_errors(result, fields):
    """O erro da API por campo da planilha; o que não é de nenhuma coluna vai para a linha."""
    data = result.data if isinstance(result.data, dict) else {"detail": result.data}
    error = data.get("error")
    message = error.get("message") if isinstance(error, dict) else data
    found = {}
    for name, text in _flatten(message):
        key = name if name in fields else "_"
        text = text if key == name else f"{name}: {text}"
        found[key] = f"{found[key]} {text}" if key in found else text
    return {key: text[:500] for key, text in found.items()} or {"_": "Não foi possível gravar esta linha."}


class Scope:
    def __init__(self, user, store_id=None):
        self._bind(user, str(store_id) if store_id else "*")
        self.store = self.actor.store
        if self.store is None:  # "todas as filiais" numa conta de uma filial só: é ela
            stores = list(Store.objects.filter(is_active=True)[:2])
            if len(stores) == 1:
                self._bind(user, str(stores[0].pk))
                self.store = self.actor.store
        self.user, self.account = user, self.actor.account
        self._names, self._codes = {}, {}

    def _bind(self, user, store):
        self.actor = bridge.actor_for(user, store)
        self.actor.bind()

    def can(self, code):
        if code not in self._codes:
            self._codes[code] = has_permission_code(self.user, code)
        return self._codes[code]

    def send(self, method, path, body, fields=()):
        result = bridge.call(self.actor, method, path, body=body)
        if not result.ok:
            raise SaveError(api_errors(result, fields))
        return result.data

    # ── relações pelo nome ───────────────────────────────────────────────────
    def forget(self):
        """O que foi criado pode ter sido desfeito (ou nasceu fora daqui): relê na próxima consulta."""
        self._names = {}

    def _index(self, model):
        if model not in self._names:
            names = {}
            for pk, name in model.objects.order_by("created_at").values_list("pk", "name"):
                names.setdefault(plain(name), []).append(str(pk))
            self._names[model] = names
        return self._names[model]

    def named(self, model, text):
        """O id do cadastro com este nome, ou `None`."""
        found = self._index(model).get(plain(text), [])
        return found[0] if found else None

    def _tree(self):
        """{(id da categoria acima, nome): id}."""
        if "tree" not in self._names:
            self._names["tree"] = {(str(parent) if parent else None, plain(name)): str(pk)
                                   for pk, name, parent in Category.objects.values_list("pk", "name", "parent_id")}
        return self._names["tree"]

    def category(self, text, create=False):
        """"Calçados" ou o caminho "Calçados > Tênis". Devolve o id, ou `None` se ainda não existe."""
        steps = [step.strip() for step in text.split(">") if step.strip()]
        if not steps:
            raise CellError("Escreva o nome da categoria.")
        if any(len(step) > 120 for step in steps):
            raise CellError("Nome de categoria com mais de 120 letras.")
        if len(steps) == 1:
            found, top = self._index(Category).get(plain(steps[0]), []), self._tree().get((None, plain(steps[0])))
            if top is None and len(found) > 1:
                raise CellError("Há mais de uma categoria com este nome: escreva o caminho, ex.: Calçados > Tênis.")
            if top or found:
                return top or found[0]
        parent = None
        for step in steps:
            pk = self._tree().get((parent, plain(step)))
            if pk is None:
                if not create:
                    return None
                pk = str(self.send("POST", PATHS[Category], {"name": step, "parent": parent})["id"])
                self.forget()
            parent = pk
        return parent

    def brand(self, text, create=False):
        pk = self.named(Brand, text)
        if pk is None and create:
            pk = str(self.send("POST", PATHS[Brand], {"name": text})["id"])
            self.forget()
        return pk

    def supplier(self, text):
        return self.named(Supplier, text)
