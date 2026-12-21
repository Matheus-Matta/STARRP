"""Regras das ações das integrações: os requisitos que o registro precisa cumprir para a integração agir.

Cada `Purpose` do tipo (ex.: "Gerar cobrança das contas a receber") declara quais regras do catálogo abaixo valem
para ele (`Purpose.rules`). A conta configura os valores em Integrações → Regras:
- por padrão tudo é LIVRE (filial vazia = todas, sem valor mínimo/máximo, cliente não exigido...);
- mas a ação só funciona depois que as regras dela foram SALVAS ao menos uma vez (`Integration.rules[purpose]`
  existe). Ação ligada sem regra salva = pendente: a integração não faz nada por ela.

O teste roda no servidor com o registro do banco (nunca com valores vindos da tela): `failures(...)` devolve os
motivos em texto para a mensagem/nota; lista vazia = pode agir.
"""
import uuid
from dataclasses import dataclass, field as dc_field
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError

#: Tipos de regra que a tela sabe desenhar.
RULE_TYPES = {"relations", "money", "boolean", "choices", "tags"}


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    type: str
    help: str = ""
    #: relations: endpoint da API e o model (para conferir que os registros são da conta).
    relation: str = ""
    model: str = ""
    #: choices: [(valor, rótulo)]
    options: tuple = ()
    #: tags: escopo das sugestões (Tag.Scope).
    scope: str = ""
    #: (valor configurado, contexto) → motivo da recusa ou "" quando passa.
    check: object = dc_field(default=None, compare=False)

    def as_dict(self):
        return {"key": self.key, "label": self.label, "type": self.type, "help": self.help,
                "relation": self.relation or None, "scope": self.scope or None,
                "options": [{"value": v, "label": label} for v, label in self.options]}

    def default(self):
        return False if self.type == "boolean" else ([] if self.type in ("relations", "choices", "tags") else "")


def _money(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _in(ctx_key, what):
    def check(value, ctx):
        if not value:
            return ""
        current = ctx.get(ctx_key)
        values = {str(v) for v in (current if isinstance(current, (list, set, tuple)) else [current]) if v}
        return "" if values & {str(v) for v in value} else what
    return check


def _min(value, ctx):
    limit, amount = _money(value), _money(ctx.get("amount"))
    return f"valor abaixo do mínimo de R$ {limit}" if limit is not None and value != "" and amount is not None and amount < limit else ""


def _max(value, ctx):
    limit, amount = _money(value), _money(ctx.get("amount"))
    return f"valor acima do máximo de R$ {limit}" if limit is not None and value != "" and amount is not None and amount > limit else ""


def _needs(ctx_key, what):
    return lambda value, ctx: what if value and not ctx.get(ctx_key) else ""


def _tags(value, ctx):
    if not value:
        return ""
    have = {str(t).casefold() for t in ctx.get("tags") or []}
    return "" if have & {str(t).casefold() for t in value} else f"sem nenhuma das tags: {', '.join(value)}"


CATALOG = {r.key: r for r in (
    Rule("stores", "Filiais", "relations", "Só registros destas filiais. Vazio = todas.", relation="/stores/",
         model="Store", check=_in("store", "filial fora das escolhidas")),
    Rule("min_amount", "Valor mínimo", "money", "Vazio = sem mínimo.", check=_min),
    Rule("max_amount", "Valor máximo", "money", "Vazio = sem máximo.", check=_max),
    Rule("require_customer", "Exigir cliente", "boolean", "Só age quando o registro tem cliente.",
         check=_needs("customer", "sem cliente")),
    Rule("require_document", "Exigir CPF/CNPJ do cliente", "boolean",
         check=_needs("customer_document", "cliente sem CPF/CNPJ")),
    Rule("require_email", "Exigir e-mail do cliente", "boolean", check=_needs("customer_email", "cliente sem e-mail")),
    Rule("person_types", "Tipo de cliente", "choices", "Vazio = pessoa física e jurídica.",
         options=(("F", "Pessoa física"), ("J", "Pessoa jurídica")),
         check=_in("customer_person_type", "tipo de cliente fora do escolhido")),
    Rule("customer_groups", "Grupos de clientes", "relations", "Só clientes de um destes grupos. Vazio = todos.",
         relation="/customers/groups/", model="CustomerGroup",
         check=_in("customer_groups", "cliente fora dos grupos escolhidos")),
    Rule("categories", "Categorias financeiras", "relations", "Vazio = todas.", relation="/finance/categories/",
         model="FinancialCategory", check=_in("category", "categoria financeira fora das escolhidas")),
    Rule("title_tags", "Tags do título", "tags", "Só títulos com alguma destas tags. Vazio = todos.", scope="finance",
         check=_tags),
    Rule("product_categories", "Categorias de produto", "relations", "Vazio = todas.", relation="/catalog/categories/",
         model="Category", check=_in("product_categories", "categoria de produto fora das escolhidas")),
)}

#: Regras de quem age sobre um título a receber (cobrança, aviso ao cliente, baixa automática).
TITLE = ("stores", "min_amount", "max_amount", "require_customer", "require_document", "require_email",
         "person_types", "customer_groups", "categories", "title_tags")

#: Regras das mensagens de fidelidade e do comprovante (a compra, não um título).
SALE = ("stores", "min_amount", "max_amount", "person_types", "customer_groups")
LOYALTY = ("stores", "person_types", "customer_groups")


def rules_of(purpose):
    return [CATALOG[key] for key in purpose.rules if key in CATALOG]


def clean(cls, incoming, account):
    """Valores que vão para o banco: só ações do tipo, só regras da ação, registros da própria conta."""
    from starrp import models

    if not isinstance(incoming, dict):
        raise ValidationError({"rules": "Formato inválido."})
    purposes = {p.key: p for p in cls.purposes}
    out, errors = {}, {}
    for key, values in incoming.items():
        purpose = purposes.get(key)
        if purpose is None:
            errors[key] = "Ação desconhecida."
            continue
        values = values if isinstance(values, dict) else {}
        row = {}
        for rule in rules_of(purpose):
            raw = values.get(rule.key, rule.default())
            label = f"{purpose.label} → {rule.label}"
            if rule.type == "boolean":
                row[rule.key] = raw in (True, "true", 1, "1")
            elif rule.type == "money":
                if raw in (None, ""):
                    row[rule.key] = ""
                elif (amount := _money(raw)) is None or amount < 0:
                    errors[f"{key}.{rule.key}"] = f"{label}: valor inválido."
                else:
                    row[rule.key] = str(amount)
            else:
                items = [str(v).strip() for v in (raw if isinstance(raw, list) else []) if str(v).strip()]
                items = list(dict.fromkeys(items))[:200]
                if rule.type == "choices":
                    allowed = {v for v, _ in rule.options}
                    if set(items) - allowed:
                        errors[f"{key}.{rule.key}"] = f"{label}: opção inválida."
                elif rule.type == "tags":
                    items = list(dict.fromkeys(" ".join(t.split())[:40] for t in items))[:30]
                elif rule.type == "relations":
                    try:
                        ids = {uuid.UUID(v) for v in items}
                    except ValueError:
                        ids = None
                    model = getattr(models, rule.model)
                    found = (model.all_objects.filter(pk__in=ids, account=account, deleted_at__isnull=True).count()
                             if ids is not None else -1)
                    if found != len(items):
                        errors[f"{key}.{rule.key}"] = f"{label}: registro não encontrado nesta conta."
                row[rule.key] = items
        lo, hi = _money(row.get("min_amount")), _money(row.get("max_amount"))
        if row.get("min_amount") and row.get("max_amount") and lo > hi:
            errors[f"{key}.max_amount"] = f"{purpose.label}: o máximo é menor que o mínimo."
        out[key] = row
    if errors:
        raise ValidationError(errors)
    return out


def failures(integration, purpose_key, ctx):
    """Por que a integração NÃO pode agir nesta ação com este contexto. Vazio = pode."""
    from . import get_type

    cls = get_type(integration.kind)
    purpose = next((p for p in cls.purposes if p.key == purpose_key), None)
    if purpose is None or purpose_key not in (integration.purposes or []):
        return ["ação desligada na integração"]
    saved = (integration.rules or {}).get(purpose_key)
    if saved is None:
        return ["regras ainda não configuradas (Integrações → Regras → Salvar)"]
    out = []
    for rule in rules_of(purpose):
        reason = rule.check(saved.get(rule.key, rule.default()), ctx)
        if reason:
            out.append(reason)
    return out


def pending(integration):
    """Ações ligadas cujas regras ainda não foram salvas."""
    saved = integration.rules or {}
    return [p for p in integration.purposes or [] if p not in saved]


def customer_context(customer, store_id, amount=None):
    """Contexto de uma mensagem ao cliente (fidelidade, comprovante)."""
    return {"store": str(store_id) if store_id else None, "amount": amount, "customer": True,
            "customer_document": bool(customer.document), "customer_email": bool(customer.email),
            "customer_person_type": customer.person_type,
            "customer_groups": [str(pk) for pk in customer.groups.values_list("pk", flat=True)]}


def title_context(title, amount):
    """Contexto de um título (do banco) para as regras financeiras."""
    customer = title.customer
    return {
        "store": str(title.store_id) if title.store_id else None,
        "amount": amount,
        "customer": bool(customer),
        "customer_document": bool(customer and customer.document),
        "customer_email": bool(customer and customer.email),
        "customer_person_type": customer.person_type if customer else None,
        "customer_groups": [str(pk) for pk in customer.groups.values_list("pk", flat=True)] if customer else [],
        "category": str(title.category_id) if title.category_id else None,
        "tags": list(title.tags.filter(deleted_at__isnull=True).values_list("name", flat=True)),
    }
