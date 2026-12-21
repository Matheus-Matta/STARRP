"""E-mail (SMTP) da própria conta: as cobranças, lembretes e avisos ao cliente saem do e-mail da empresa.

Quais e-mails vão não se escolhe aqui: é a regra da filial (Configurações → Regras das filiais → E-mails ao cliente).
Sem esta integração ativa, os mesmos e-mails saem pelo e-mail do sistema (`customer_messages.SystemEmail`).

É o servidor de e-mail da CONTA (Gmail/Google Workspace, Outlook, Zoho, o da hospedagem...). Os avisos do sistema aos
usuários NÃO passam por aqui: saem pelo SMTP da plataforma (.env).

O host passa por `public_host` (só endereço público, portas de e-mail): o servidor conecta nele com a senha da conta.
"""
import smtplib
import socket

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError

from starrp.core.errors import BusinessError

from .base import SMTP_PORTS, CheckResult, Field, IntegrationType, public_host, register

SECURITY = (("starttls", "STARTTLS (porta 587)"), ("ssl", "SSL/TLS (porta 465)"))


@register
class EmailSmtp(IntegrationType):
    key = "email_smtp"
    label = "E-mail (SMTP)"
    description = ("Manda os e-mails ao cliente (cobrança, lembretes, cashback, comprovante) do e-mail da sua empresa. "
                   "Quais vão: Configurações → Regras das filiais. Sem esta integração, saem pelo e-mail do sistema.")
    category = "Comunicação"
    icon = "pi pi-envelope"
    messaging = "email"
    multiple = False
    fields = (
        Field("host", "Servidor SMTP", required=True, placeholder="smtp.gmail.com",
              help="Gmail: smtp.gmail.com · Outlook: smtp.office365.com · Zoho: smtp.zoho.com."),
        Field("port", "Porta", "number", required=True, default="587", help="587 (STARTTLS) ou 465 (SSL)."),
        Field("security", "Segurança", "select", required=True, default="starttls", options=SECURITY),
        Field("username", "Usuário", required=True, placeholder="financeiro@suaempresa.com.br"),
        Field("password", "Senha", "secret", required=True,
              help="No Gmail/Outlook com verificação em duas etapas, use uma \"senha de app\". Fica guardada e não aparece de novo."),
        Field("from_email", "E-mail do remetente", "email", required=True, placeholder="financeiro@suaempresa.com.br"),
        Field("from_name", "Nome do remetente", placeholder="Financeiro - Sua Empresa"),
        Field("reply_to", "Responder para", "email", help="Vazio = o próprio remetente."),
    )

    @classmethod
    def normalize(cls, values):
        try:
            port = int(float(values.get("port") or 587))
        except ValueError:
            port = 0
        if port not in SMTP_PORTS:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"port": f"Porta: use uma de {', '.join(map(str, sorted(SMTP_PORTS)))}."})
        values["port"] = str(port)
        values["host"] = str(values.get("host") or "").strip().lower()
        for name in ("from_email", "reply_to"):
            if values.get(name):
                try:
                    validate_email(values[name])
                except DjangoValidationError:
                    from rest_framework.exceptions import ValidationError

                    raise ValidationError({name: "E-mail inválido."}) from None
        return values

    def connection(self):
        host = public_host(self.get("host"), "SMTP")
        ssl = self.get("security") == "ssl"
        return get_connection(settings.ACCOUNT_EMAIL_BACKEND, host=host, port=int(self.get("port") or 587),
                              username=self.get("username"), password=self.get("password"), use_tls=not ssl,
                              use_ssl=ssl, timeout=20, fail_silently=False)

    def sender(self):
        name, email = str(self.get("from_name") or "").replace('"', "").strip(), self.get("from_email")
        return f'"{name}" <{email}>' if name else email

    def test(self):
        try:
            with self.connection() as connection:
                if hasattr(connection, "connection") and connection.connection is not None:
                    connection.connection.noop()
        except BusinessError as error:
            return CheckResult(False, str(error.detail))
        except smtplib.SMTPAuthenticationError:
            return CheckResult(False, "Usuário ou senha recusados pelo servidor de e-mail (no Gmail/Outlook, use uma senha de app).")
        except (smtplib.SMTPException, socket.timeout, OSError) as error:
            return CheckResult(False, f"O servidor de e-mail não aceitou a conexão ({type(error).__name__}). Confira servidor, porta e segurança.")
        return CheckResult(True, f"Conectado a {self.get('host')} como {self.get('username')}.")

    def recipient(self, customer):
        return (customer.email or "").strip()

    def deliver(self, message):
        email = EmailMultiAlternatives(subject=message.subject, body=message.text, from_email=self.sender(),
                                       to=[message.to], reply_to=[self.get("reply_to") or self.get("from_email")])
        email.attach_alternative(message.html, "text/html")
        for name, content, mime in message.attachments:
            email.attach(name, content, mime)
        try:
            with self.connection() as connection:
                connection.send_messages([email])
        except smtplib.SMTPAuthenticationError:
            raise BusinessError("Usuário ou senha do e-mail recusados.", code="smtp_auth") from None
        except smtplib.SMTPRecipientsRefused:
            raise BusinessError(f"O servidor recusou o destinatário {message.to}.", code="smtp_recipient") from None
        except (smtplib.SMTPException, socket.timeout, OSError) as error:
            raise BusinessError(f"Servidor de e-mail indisponível ({type(error).__name__}).", code="smtp_down") from None
        return ""
