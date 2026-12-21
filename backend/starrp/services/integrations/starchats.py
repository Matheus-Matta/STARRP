"""StarChats (WhatsApp oficial): cobranças, lembretes de vencimento e avisos de atraso pelo WhatsApp do cliente.

O StarChats usa a Application API compatível com Chatwoot (`/api/v1/accounts/<conta>/...`, token no cabeçalho
`api_access_token`) ligada a uma caixa de WhatsApp OFICIAL. Fora da janela de 24h a Meta só aceita MODELO APROVADO,
então cada ação manda o modelo dela, com os parâmetros na ordem configurada ("cliente,valor,vencimento,link").

Envio: contato do cliente (criado na 1ª vez, ou achado pelo telefone) → conversa na caixa → mensagem com
`template_params`. Contato e conversa ficam em `IntegrationContact` e são reusados.

O endereço do StarChats é da conta: só https e host público (`public_host`), sem seguir redirecionamento — o servidor
chama esse endereço com o token.
"""
import logging
from urllib.parse import urlsplit

import requests
from django.db import transaction
from rest_framework.exceptions import ValidationError

from starrp.core.errors import BusinessError

from .base import CheckResult, Field, IntegrationType, digits, public_host, register
from .messaging import (
    CASHBACK_EARNED, CASHBACK_EXPIRING, DUE_REMINDER, OVERDUE_NOTICE, PURPOSES, SALE_RECEIPT, SEND_CHARGE, WHEN_FIELDS,
    WINBACK,
)

logger = logging.getLogger(__name__)

#: Parâmetros padrão de cada modelo, na ordem do {{1}}, {{2}}...
DEFAULT_PARAMS = "cliente,descricao,valor,vencimento,link"
DEFAULTS = {CASHBACK_EARNED: "cliente,ganhou,saldo,validade", CASHBACK_EXPIRING: "cliente,valor,validade,dias",
            WINBACK: "cliente,dias,saldo", SALE_RECEIPT: "cliente,numero,data,valor"}
#: Convite e lembrete de crédito são "marketing" para a Meta; o resto é aviso de uma compra ou conta do cliente.
MARKETING = {CASHBACK_EXPIRING, WINBACK}


def _variables(purpose):
    """Variáveis que podem ir nos parâmetros do modelo desta mensagem (as mesmas do texto)."""
    from starrp.services.message_templates import SPECS

    return SPECS[purpose].variables


TITLE_PARAMS = ("cliente", "cliente_nome", "descricao", "parcela", "valor", "vencimento", "link", "loja", "documento")
PARAMS_HELP = ("Na ordem do {{1}}, {{2}}... do modelo, separadas por vírgula. Podem ser: " + ", ".join(TITLE_PARAMS) + ".")
TEMPLATE_FIELDS = {SEND_CHARGE: ("charge_template", "charge_params"),
                   DUE_REMINDER: ("reminder_template", "reminder_params"),
                   OVERDUE_NOTICE: ("overdue_template", "overdue_params"),
                   CASHBACK_EARNED: ("cashback_template", "cashback_params"),
                   CASHBACK_EXPIRING: ("expiring_template", "expiring_params"),
                   WINBACK: ("winback_template", "winback_params"),
                   SALE_RECEIPT: ("receipt_template", "receipt_params")}
TEMPLATE_LABELS = {SEND_CHARGE: "cobrança", DUE_REMINDER: "lembrete", OVERDUE_NOTICE: "atraso",
                   CASHBACK_EARNED: "cashback", CASHBACK_EXPIRING: "crédito a vencer", WINBACK: "convite para voltar",
                   SALE_RECEIPT: "comprovante"}


class StarChatsError(BusinessError):
    """Resposta de erro do StarChats, com o status HTTP (422 = o contato já existe)."""

    def __init__(self, detail, status):
        super().__init__(detail, code="starchats_error")
        self.status = status


def phone_number(value):
    """Telefone no formato do WhatsApp (só dígitos, com 55). Vazio = não dá para mandar."""
    number = digits(value)
    if number.startswith("0"):
        number = number.lstrip("0")
    if len(number) in (10, 11):
        number = f"55{number}"
    return number if 12 <= len(number) <= 13 else ""


@register
class StarChats(IntegrationType):
    key = "starchats"
    label = "StarChats (WhatsApp)"
    description = "Manda cobranças, lembretes, cashback e comprovantes pelo WhatsApp oficial."
    category = "Comunicação"
    icon = "pi pi-whatsapp"
    logo = "/integrations/starchats.png"
    docs_url = "https://starchats.com.br"
    messaging = "whatsapp"
    multiple = False
    fields = (
        Field("base_url", "Endereço do StarChats", "url", required=True, placeholder="https://app.starchats.com.br",
              help="O endereço que você abre no navegador para usar o StarChats."),
        Field("account_id", "ID da conta", "number", required=True,
              help="O número da conta que aparece no endereço do painel (…/app/accounts/<ID>/…)."),
        Field("api_token", "Token de acesso", "secret", required=True,
              help="No StarChats: Perfil → Token de acesso. Fica guardado e não aparece de novo."),
        Field("inbox_id", "ID da caixa do WhatsApp", "number",
              help="Vazio = a única caixa de WhatsApp da conta (o teste mostra as que existem)."),
        Field("language", "Idioma dos modelos", default="pt_BR", placeholder="pt_BR"),
        Field("charge_template", "Modelo: cobrança", placeholder="cobranca_gerada",
              help="O nome do modelo APROVADO na Meta para \"Enviar a cobrança\"."),
        Field("charge_params", "Parâmetros: cobrança", default=DEFAULT_PARAMS, help=PARAMS_HELP),
        Field("reminder_template", "Modelo: lembrete de vencimento", placeholder="lembrete_vencimento"),
        Field("reminder_params", "Parâmetros: lembrete", default=DEFAULT_PARAMS, help=PARAMS_HELP),
        Field("overdue_template", "Modelo: aviso de atraso", placeholder="aviso_atraso"),
        Field("overdue_params", "Parâmetros: atraso", default=DEFAULT_PARAMS, help=PARAMS_HELP),
        Field("cashback_template", "Modelo: cashback da compra", placeholder="cashback_da_compra"),
        Field("cashback_params", "Parâmetros: cashback", default=DEFAULTS[CASHBACK_EARNED],
              help="Podem ser: cliente, ganhou, cashback, pontos, saldo, saldo_pontos, validade, numero, valor, loja."),
        Field("expiring_template", "Modelo: crédito a vencer", placeholder="credito_a_vencer"),
        Field("expiring_params", "Parâmetros: crédito a vencer", default=DEFAULTS[CASHBACK_EXPIRING],
              help="Podem ser: cliente, valor, validade, dias, saldo, saldo_pontos, loja."),
        Field("winback_template", "Modelo: convite para voltar", placeholder="sentimos_sua_falta"),
        Field("winback_params", "Parâmetros: convite", default=DEFAULTS[WINBACK],
              help="Podem ser: cliente, dias, ultima_compra, saldo, saldo_pontos, loja."),
        Field("receipt_template", "Modelo: comprovante", placeholder="comprovante_da_compra"),
        Field("receipt_params", "Parâmetros: comprovante", default=DEFAULTS[SALE_RECEIPT],
              help="Podem ser: cliente, numero, data, valor, itens, pagamento, ganhou, saldo, validade, loja."),
        *WHEN_FIELDS,
    )
    purposes = PURPOSES

    @classmethod
    def normalize(cls, values):
        parts = urlsplit(str(values.get("base_url") or ""))
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValidationError({"base_url": "Endereço do StarChats: use https://seu-endereco (sem usuário e senha)."})
        values["base_url"] = f"https://{parts.netloc}"
        for name in ("account_id", "inbox_id"):
            raw = str(values.get(name) or "").split(".")[0]
            if raw and not raw.isdigit():
                raise ValidationError({name: "Só números."})
            values[name] = raw
        for purpose, (_template, params) in TEMPLATE_FIELDS.items():
            allowed = _variables(purpose)
            names = [p.strip() for p in str(values.get(params) or "").split(",") if p.strip()]
            wrong = [p for p in names if p not in allowed]
            if wrong:
                raise ValidationError({params: f"Variável desconhecida: {', '.join(wrong)}. Use: {', '.join(allowed)}."})
            values[params] = ",".join(names)
        return values

    # --- API ------------------------------------------------------------------------------------------
    def request(self, method, path, **kwargs):
        parts = urlsplit(self.get("base_url") or "")
        public_host(parts.hostname, "StarChats")
        token = str(self.get("api_token") or "")
        headers = {"api_access_token": token, "Content-Type": "application/json", "User-Agent": "Starrp"}
        url = f"{self.get('base_url')}/api/v1/accounts/{self.get('account_id')}{path}"
        try:
            response = requests.request(method, url, headers=headers, timeout=(5, 20), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise BusinessError("O StarChats não respondeu. Tente de novo em instantes.", code="starchats_down") from None
        if response.status_code in (401, 403):
            raise BusinessError("Token do StarChats recusado (confira o token e o ID da conta).", code="starchats_auth")
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not response.ok:
            detail = body.get("message") or body.get("error") if isinstance(body, dict) else ""
            raise StarChatsError(f"O StarChats respondeu {response.status_code}{': ' + str(detail)[:200] if detail else ''}.",
                                 response.status_code)
        return body

    @staticmethod
    def _object(body):
        current = body.get("payload", body) if isinstance(body, dict) else body
        if isinstance(current, list):
            return current[0] if current else {}
        return current if isinstance(current, dict) else {}

    @staticmethod
    def _list(body):
        if isinstance(body, list):
            return body
        return body.get("payload", []) if isinstance(body, dict) else []

    def whatsapp_inboxes(self):
        out = []
        for box in self._list(self.request("GET", "/inboxes")):
            kind = " ".join(str(box.get(k, "")) for k in ("channel_type", "provider", "medium")).casefold()
            if "whatsapp" in kind:
                out.append({"id": str(box.get("id")), "name": box.get("name") or f"Caixa {box.get('id')}"})
        return out

    def inbox(self):
        chosen = str(self.get("inbox_id") or "")
        if chosen:
            return chosen
        boxes = self.whatsapp_inboxes()
        if len(boxes) != 1:
            raise BusinessError("Informe o ID da caixa do WhatsApp na integração do StarChats "
                                f"({len(boxes)} caixas de WhatsApp na conta).", code="starchats_inbox")
        return boxes[0]["id"]

    def test(self):
        try:
            boxes = self.whatsapp_inboxes()
        except BusinessError as error:
            return CheckResult(False, str(error.detail))
        if not boxes:
            return CheckResult(False, "Conectado, mas a conta não tem caixa de WhatsApp.")
        listed = ", ".join(f"{b['name']} (ID {b['id']})" for b in boxes)
        chosen = str(self.get("inbox_id") or "")
        if chosen and chosen not in {b["id"] for b in boxes}:
            return CheckResult(False, f"A caixa {chosen} não é de WhatsApp nesta conta. Caixas: {listed}.")
        missing = [label for purpose, label in TEMPLATE_LABELS.items()
                   if purpose in (getattr(self.integration, "purposes", None) or [])
                   and not self.get(TEMPLATE_FIELDS[purpose][0])]
        warn = f" Falta o nome do modelo de: {', '.join(missing)}." if missing else ""
        return CheckResult(True, f"Conectado ao StarChats. Caixas de WhatsApp: {listed}.{warn}", {"inboxes": boxes})

    # --- envio ----------------------------------------------------------------------------------------
    def recipient(self, customer):
        return phone_number(customer.phone)

    def _contact(self, customer, phone, inbox):
        """Contato e origem do cliente na caixa: cria; se o telefone já existe no StarChats, acha pela busca."""
        identifier = f"starrp-customer-{customer.pk}"
        try:
            body = self._object(self.request("POST", "/contacts", json={
                "inbox_id": int(inbox), "name": customer.name or phone, "email": customer.email or None,
                "phone_number": f"+{phone}", "identifier": identifier}))
            contact = body.get("contact", body)
        except StarChatsError as error:
            if error.status != 422:
                raise
            found = self._list(self.request("GET", "/contacts/search", params={"q": f"+{phone}"}))
            contact = next((c for c in found if digits(c.get("phone_number")) == phone), None)
            if contact is None:
                raise
            body = {}
        contact_id = contact.get("id")
        if not contact_id:
            raise BusinessError("O StarChats criou o contato sem devolver o ID.", code="starchats_contact")
        link = body.get("contact_inbox") or contact.get("contact_inbox") or next(
            (ci for ci in contact.get("contact_inboxes") or [] if str((ci.get("inbox") or {}).get("id")) == str(inbox)), {})
        source = (link or {}).get("source_id")
        if not source:
            link = self._object(self.request("POST", f"/contacts/{contact_id}/contact_inboxes",
                                             json={"inbox_id": int(inbox), "source_id": phone}))
            source = link.get("source_id")
        if not source:
            raise BusinessError("O StarChats não devolveu a origem do contato no WhatsApp.", code="starchats_contact")
        return str(contact_id), str(source)

    def _conversation(self, customer, phone):
        from starrp.models import IntegrationContact

        inbox = self.inbox()
        with transaction.atomic():
            row, _ = IntegrationContact.all_objects.get_or_create(
                integration=self.integration, customer=customer, deleted_at__isnull=True,
                defaults={"account_id": self.integration.account_id, "phone": phone})
            row = IntegrationContact.all_objects.select_for_update().get(pk=row.pk)
            if row.phone != phone:  # o cliente trocou de telefone: contato novo
                row.phone, row.contact_id, row.source_id, row.conversation_id = phone, "", "", ""
            if not row.contact_id or not row.source_id:
                row.contact_id, row.source_id = self._contact(customer, phone, inbox)
            if not row.conversation_id:
                conversation = self._object(self.request("POST", "/conversations", json={
                    "source_id": row.source_id, "inbox_id": int(inbox), "contact_id": int(row.contact_id),
                    "status": "open"}))
                if not conversation.get("id"):
                    raise BusinessError("O StarChats criou a conversa sem devolver o ID.", code="starchats_conversation")
                row.conversation_id = str(conversation["id"])
            row.save()
            return row.conversation_id

    def deliver(self, message):
        template_field, params_field = TEMPLATE_FIELDS[message.purpose]
        template = str(self.get(template_field) or "").strip()
        if not template:
            raise BusinessError("Falta o nome do modelo aprovado desta mensagem na integração do StarChats.",
                                code="starchats_template")
        names = [p for p in str(self.get(params_field) or DEFAULTS.get(message.purpose, DEFAULT_PARAMS)).split(",") if p]
        # A Meta recusa quebra de linha e espaços em sequência num parâmetro: os itens do comprovante vão numa linha só.
        params = {str(i): "; ".join(str(message.variables.get(name) or "-").split("\n"))
                  for i, name in enumerate(names, start=1)}
        conversation = self._conversation(message.customer, message.to)
        body = self._object(self.request("POST", f"/conversations/{conversation}/messages", json={
            "content": message.text, "message_type": "outgoing", "private": False, "content_type": "text",
            "template_params": {"name": template, "category": "MARKETING" if message.purpose in MARKETING else "UTILITY",
                                "language": self.get("language") or "pt_BR",
                                "processed_params": {"body": params}},
        }))
        return str(body.get("id") or "")
