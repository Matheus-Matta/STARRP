"""Base das integrações: cada TIPO (Asaas, Shopify...) é uma classe que herda `IntegrationType`.

O tipo declara, uma vez:
- `fields`: as configurações que ele usa, com NOME FIXO (o código lê por ele), rótulo, se é obrigatória,
  se é segredo (nunca volta para a tela) e o tipo do campo no formulário;
- `purposes`: o que a integração pode fazer ("Gerar boleto das contas a receber"...) — a conta liga o que quer;
- `test()`: a conferência da conexão (opcional);
- em cada `Purpose`, as `rules` (requisitos: filial, valor, cliente...) que a conta configura em Integrações →
  Regras. Tudo livre por padrão, mas a ação só funciona depois que as regras dela forem salvas (ver `rules.py`).

A linha da conta (`Integration`) guarda só os valores (`fields`) e o que foi ligado (`purposes`): dá para ter
várias do mesmo tipo (duas contas do Asaas, duas lojas Shopify), cada uma com o seu nome.

Para criar um tipo novo: uma subclasse com `@register` num módulo deste pacote, importado em `__init__.py`.
"""
import ipaddress
import socket
import time
from dataclasses import dataclass, field as dc_field
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

import requests
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from starrp.core.errors import BusinessError

#: Tipos de campo que o formulário sabe desenhar.
FIELD_TYPES = {"text", "secret", "url", "email", "number", "boolean", "select", "relation"}
#: Valor que a tela recebe no lugar de um segredo já guardado.
MASK = "••••••••"


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    type: str = "text"
    required: bool = False
    default: object = None
    help: str = ""
    placeholder: str = ""
    #: select: [(valor, rótulo)]
    options: tuple = ()
    #: relation: endpoint da API para escolher o registro (ex.: "/finance/accounts/").
    relation: str = ""
    #: Só vale/aparece quando outro campo tem um destes valores: {"environment": ["production"]}.
    when: dict = dc_field(default_factory=dict)

    def __post_init__(self):
        if self.type not in FIELD_TYPES:
            raise ValueError(f"Tipo de campo desconhecido: {self.type}")

    @property
    def secret(self):
        return self.type == "secret"

    def applies(self, values):
        return all(values.get(name) in allowed for name, allowed in self.when.items())

    def as_dict(self):
        return {"name": self.name, "label": self.label, "type": self.type, "required": self.required,
                "default": self.default, "help": self.help, "placeholder": self.placeholder,
                "options": [{"value": v, "label": label} for v, label in self.options],
                "relation": self.relation or None, "when": self.when or None}


@dataclass(frozen=True)
class Purpose:
    """Uma coisa que a integração faz por conta: a etapa "O que vai fazer?"."""
    key: str
    label: str
    description: str = ""
    default: bool = False
    #: Regras (chaves de `rules.CATALOG`) que a conta configura para esta ação: filial, valor, cliente...
    rules: tuple = ()

    def as_dict(self):
        from .rules import rules_of

        return {"key": self.key, "label": self.label, "description": self.description, "default": self.default,
                "rules": [r.as_dict() for r in rules_of(self)]}


@dataclass
class CheckResult:
    ok: bool
    message: str
    data: dict = dc_field(default_factory=dict)


class IntegrationType:
    """Um tipo de integração. Subclasse = um serviço externo."""

    key = ""
    label = ""
    description = ""
    category = "Outros"
    icon = "pi pi-link"
    #: Marca do serviço (arquivo em frontend/public/integrations/). Sem ela, o `icon`.
    logo = ""
    docs_url = ""
    fields: tuple[Field, ...] = ()
    purposes: tuple[Purpose, ...] = ()
    #: Dá para ter mais de uma por conta (duas contas do Asaas)?
    multiple = True
    #: Já faz algo no sistema ou só guarda a configuração (o trabalho vem depois)?
    available = True
    #: O tipo possui endpoint público para receber eventos.
    supports_webhooks = False
    #: Campo secreto usado para autenticar as entregas.
    webhook_secret_field = ""
    #: Gera cobrança das parcelas a receber (implementa `create_charge`/`cancel_charge`/`charge_event`).
    charges = False
    #: Manda mensagens ao cliente (implementa `deliver`): "email" ou "whatsapp". Vazio = não manda.
    messaging = ""
    #: Valores que o SISTEMA grava em `fields` (token de acesso renovado, validade, id da loja conectada): não
    #: aparecem no formulário nem voltam para a tela, e o salvar da tela os mantém.
    state_fields: tuple[str, ...] = ()
    #: Mudou um destes campos na tela (outro app, outra loja, código novo): o estado guardado é descartado.
    state_resets: tuple[str, ...] = ()

    def __init__(self, integration=None, values=None):
        self.integration = integration
        self.values = dict(values if values is not None else (integration.fields if integration else {}))

    # --- leitura -----------------------------------------------------------------------------------
    def get(self, name, default=None):
        value = self.values.get(name)
        if value in (None, ""):
            spec = self.field(name)
            return spec.default if spec and spec.default is not None else default
        return value

    def does(self, purpose):
        """A ação está ligada E as regras dela foram salvas (sem regras salvas a ação fica pendente)."""
        return bool(self.integration and purpose in (self.integration.purposes or [])
                    and purpose in (self.integration.rules or {}))

    def refusals(self, purpose, ctx):
        """Por que a integração não age nesta ação com este contexto (vazio = age). Ver `rules.py`."""
        from .rules import failures

        if self.integration is None:
            return ["integração não salva"]
        return failures(self.integration, purpose, ctx)

    def allows(self, purpose, ctx):
        return not self.refusals(purpose, ctx)

    @property
    def webhook_ready(self):
        return bool(self.supports_webhooks and self.webhook_secret_field and self.get(self.webhook_secret_field))

    def verify_webhook(self, raw_body, headers, payload):
        """Valida a origem da entrega. Cada provedor implementa sua assinatura/token."""
        return False

    def webhook_event_id(self, headers, payload, raw_body=b""):
        return ""

    def webhook_event_type(self, headers, payload):
        return ""

    def webhook_headers(self, headers):
        """Metadados seguros para auditoria; nunca persiste o segredo recebido."""
        return {}

    @classmethod
    def field(cls, name):
        return next((f for f in cls.fields if f.name == name), None)

    @classmethod
    def describe(cls):
        return {"key": cls.key, "label": cls.label, "description": cls.description, "category": cls.category,
                "icon": cls.icon, "logo": cls.logo or None, "docs_url": cls.docs_url, "multiple": cls.multiple, "available": cls.available,
                "testable": cls.test is not IntegrationType.test, "charges": cls.charges, "messaging": cls.messaging or None,
                "webhooks": cls.supports_webhooks,
                "fields": [f.as_dict() for f in cls.fields], "purposes": [p.as_dict() for p in cls.purposes]}

    # --- gravação ----------------------------------------------------------------------------------
    @classmethod
    def clean(cls, incoming, current=None):
        """Os valores que vão para o banco. Segredo em branco (ou a máscara) mantém o guardado; campo que
        não é do tipo é descartado; obrigatório que vale (`when`) e está vazio vira erro com o rótulo."""
        current = current or {}
        incoming = incoming if isinstance(incoming, dict) else {}
        out, errors = {}, {}
        for spec in cls.fields:
            raw = incoming.get(spec.name, current.get(spec.name) if spec.name not in incoming else None)
            if spec.secret and raw in (None, "", MASK):
                raw = current.get(spec.name, "")
            try:
                out[spec.name] = cls._coerce(spec, raw)
            except ValueError as error:
                errors[spec.name] = str(error)
        for spec in cls.fields:
            if spec.required and spec.applies(out) and out.get(spec.name) in (None, "") and spec.name not in errors:
                errors[spec.name] = f"Informe {spec.label}."
        if errors:
            raise ValidationError(errors)
        if not any(out.get(name) != current.get(name) for name in cls.state_resets):
            out.update({name: current[name] for name in cls.state_fields if current.get(name) not in (None, "")})
        return cls.normalize(out)

    @staticmethod
    def _coerce(spec, raw):
        if raw is None or raw == "":
            if spec.type == "boolean":
                return bool(spec.default)
            return "" if spec.default is None else spec.default
        if spec.type == "boolean":
            return raw in (True, "true", "1", 1, "on")
        if spec.type == "number":
            try:
                return str(Decimal(str(raw)))
            except InvalidOperation:
                raise ValueError(f"{spec.label}: número inválido.") from None
        value = str(raw).strip()
        if spec.type == "select" and spec.options and value not in {v for v, _ in spec.options}:
            raise ValueError(f"{spec.label}: opção inválida.")
        if spec.type == "url" and not value.startswith(("http://", "https://")):
            raise ValueError(f"{spec.label}: o endereço começa com https://.")
        return value

    @classmethod
    def normalize(cls, values):
        """Ajuste final do tipo (ex.: o domínio da Shopify sem https://). Padrão: nada."""
        return values

    @classmethod
    def clean_purposes(cls, purposes):
        allowed = {p.key for p in cls.purposes}
        return [p for p in dict.fromkeys(purposes or []) if p in allowed]

    @classmethod
    def public(cls, values):
        """O que a tela recebe: segredo guardado vira a máscara (nunca o valor)."""
        values = values or {}
        out = {}
        for spec in cls.fields:
            value = values.get(spec.name, "")
            out[spec.name] = (MASK if value else "") if spec.secret else value
        return out

    # --- conexão -----------------------------------------------------------------------------------
    def test(self) -> CheckResult:
        """Confere a conexão com o serviço. Sem teste: a configuração só é guardada."""
        return CheckResult(True, "Configuração guardada (este tipo não tem teste de conexão).")

    # --- cobrança (tipos com `charges = True`) ------------------------------------------------------
    def create_charge(self, charge, customer) -> dict:
        """Cria a cobrança no serviço. `charge` (InstallmentCharge ainda sem external_id) traz valor, vencimento e a
        parcela; `customer` é o cliente do título. Devolve {"external_id", "url", "pdf_url", "customer_ref"}.
        Falha do serviço: `BusinessError` com a mensagem para a tela."""
        raise NotImplementedError

    def cancel_charge(self, charge):
        raise NotImplementedError

    def charge_document(self, charge):
        """O PDF do boleto/fatura da cobrança, para anexar ao título: (nome do arquivo, bytes) ou None se o serviço
        não tem. Só busca em endereços do próprio serviço (nunca um endereço qualquer vindo da resposta)."""
        return None

    def charge_event(self, payload):
        """O que a entrega do webhook diz da cobrança: {"external_id", "status": "paid"|"cancelled", "amount",
        "date"} ou None quando o evento não é de cobrança."""
        return None

    # --- mensagens ao cliente (tipos com `messaging`) -----------------------------------------------
    def recipient(self, customer):
        """Para onde vai a mensagem deste cliente (e-mail ou telefone). Vazio = não dá para mandar."""
        return ""

    def deliver(self, message) -> str:
        """Manda a mensagem (`services.customer_messages.Message`). Devolve o id no serviço (ou "").
        Falha: `BusinessError` com o motivo (vai para o registro do envio)."""
        raise NotImplementedError


class RenewableToken:
    """Mistura para tipos com token de acesso que vence (Mercado Livre, Shopee, Amazon).

    O tipo implementa `renew_token(values) -> dict` (troca o código de autorização ou o token de renovação e devolve
    os valores a gravar: `access_token`, `token_expires_at` em segundos epoch e, quando o serviço gira, o novo
    `refresh_token`). A troca acontece só com a integração SALVA e com a linha travada: no Mercado Livre e na Shopee o
    código e o token de renovação valem uma vez — trocar sem poder gravar (teste antes de salvar) ou em dois workers
    ao mesmo tempo perderia a conexão."""

    #: Renova antes de vencer (segundos).
    token_margin = 300
    #: Renova mesmo com o acesso válido quando a última renovação passou disto (o token de renovação da Shopee
    #: morre com 30 dias sem uso). None = só quando o acesso vence.
    keep_alive_days = None

    def token_valid(self, values):
        try:
            expires = float(values.get("token_expires_at") or 0)
        except (TypeError, ValueError):
            expires = 0
        return bool(values.get("access_token")) and expires - self.token_margin > time.time()

    def renew_token(self, values) -> dict:
        raise NotImplementedError

    def access_token(self, force=False):
        if not force and self.token_valid(self.values):
            return self.values["access_token"]
        if self.integration is None or not self.integration.pk:
            raise BusinessError(f"{self.label}: salve a integração para conectar — o código/token de renovação vale "
                                "uma vez e o novo precisa ficar guardado.", code="integration_token")
        from starrp.models import Integration

        with transaction.atomic():
            row = Integration.all_objects.select_for_update().only("pk", "fields").get(pk=self.integration.pk)
            values = dict(row.fields or {})
            if force or not self.token_valid(values):  # outro worker pode ter acabado de renovar
                values.update(self.renew_token(values), token_renewed_at=int(time.time()))
                Integration.all_objects.filter(pk=row.pk).update(fields=values, updated_at=timezone.now())
        self.values = values
        self.integration.fields = values
        return values["access_token"]

    def remember(self, **state):
        """Grava valores de estado (ex.: o vendedor conectado) relendo a linha travada: nunca regrava um token de
        renovação antigo por cima do que outro worker acabou de girar."""
        if self.integration is None or not self.integration.pk:
            self.values.update(state)
            return
        from starrp.models import Integration

        with transaction.atomic():
            row = Integration.all_objects.select_for_update().only("pk", "fields").get(pk=self.integration.pk)
            values = {**(row.fields or {}), **state}
            Integration.all_objects.filter(pk=row.pk).update(fields=values)
        self.values = values
        self.integration.fields = values

    def keep_alive(self):
        """Tarefa diária: renova quem está perto de perder o token de renovação. True se renovou."""
        if not self.keep_alive_days:
            return False
        try:
            last = float(self.values.get("token_renewed_at") or 0)
        except (TypeError, ValueError):
            last = 0
        if time.time() - last < self.keep_alive_days * 86400:
            return False
        self.access_token(force=True)
        return True


def fetch_document(url, domains, label, max_redirects=3):
    """Baixa o PDF de uma cobrança SÓ de endereços https do próprio serviço (`domains`, ex.: ("stripe.com",)),
    conferindo cada redirecionamento: o endereço vem da resposta do serviço, mas nunca é seguido para outro host
    (rede interna, metadados da nuvem). Falha: `BusinessError` com o nome do serviço."""
    for _ in range(max_redirects + 1):
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not any(host == d or host.endswith(f".{d}") for d in domains):
            raise BusinessError(f"{label}: endereço do PDF fora do {label}.", code="charge_document")
        try:
            response = requests.request("GET", url, timeout=30, allow_redirects=False, headers={"User-Agent": "Starrp"})
        except requests.RequestException:
            raise BusinessError(f"{label}: o PDF da cobrança não respondeu.", code="charge_document") from None
        if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
            url = urljoin(url, response.headers["Location"])
            continue
        if not response.ok:
            raise BusinessError(f"{label}: o PDF da cobrança respondeu {response.status_code}.", code="charge_document")
        return response.content
    raise BusinessError(f"{label}: redirecionamentos demais no PDF da cobrança.", code="charge_document")


#: Portas de SMTP aceitas: só as de envio de e-mail (outra porta num host público ainda seria varredura).
SMTP_PORTS = {25, 465, 587, 2525}


def public_host(host, label):
    """O host resolve SÓ para endereços públicos da internet: o servidor conecta nele com a senha/token da conta, e
    um endereço interno (Redis, banco, metadados da nuvem, a própria máquina) seria SSRF. Falha: `BusinessError`.
    Confere na hora de conectar (não só ao salvar): o DNS pode mudar depois."""
    host = str(host or "").strip().lower().rstrip(".")
    if not host or any(ch in host for ch in "/@ :") or len(host) > 253:
        raise BusinessError(f"{label}: endereço inválido.", code="integration_host")
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError, OSError):
        raise BusinessError(f"{label}: o endereço {host} não foi encontrado.", code="integration_host") from None
    for raw in found:
        address = ipaddress.ip_address(raw.split("%")[0])
        if not address.is_global:
            raise BusinessError(f"{label}: {host} aponta para um endereço interno — use o endereço público do serviço.",
                                code="integration_host")
    return host


def billing_address(customer):
    """Endereço de cobrança do cliente: o marcado como cobrança (quando difere da entrega), senão o padrão."""
    rows = [a for a in customer.addresses.filter(deleted_at__isnull=True)]
    if not customer.billing_same_as_delivery:
        found = next((a for a in rows if a.is_billing), None)
        if found:
            return found
    return next((a for a in rows if a.is_default), None) or (rows[0] if rows else None)


def digits(value):
    return "".join(ch for ch in str(value or "") if ch.isdigit())


REGISTRY: dict[str, type[IntegrationType]] = {}


def register(cls):
    if not cls.key or cls.key in REGISTRY:
        raise ValueError(f"Tipo de integração sem chave ou repetido: {cls.key!r}")
    REGISTRY[cls.key] = cls
    return cls


def get_type(key):
    try:
        return REGISTRY[key]
    except KeyError:
        raise BusinessError(f"Tipo de integração desconhecido: {key}.", code="integration_kind") from None


def kind_choices():
    return [(key, cls.label) for key, cls in REGISTRY.items()]
