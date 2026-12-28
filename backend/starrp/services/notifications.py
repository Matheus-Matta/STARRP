"""Entrega de notificações já materializadas por usuário, com recorte de acesso.

Cada aviso também pode ir por E-MAIL, pelo SMTP da PLATAFORMA (.env: EMAIL_HOST...), conforme a escolha de cada
pessoa (`UserProfile.email_alerts`: nenhum, só os importantes — atenção e erro —, ou todos). O e-mail sai pela fila,
depois que a notificação foi gravada: falhar o e-mail nunca desfaz nem atrasa o aviso no sistema.
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from starrp.models import Notification, UserProfile
from starrp.services import master

logger = logging.getLogger(__name__)
IMPORTANT = (Notification.Level.WARNING, Notification.Level.ERROR)


CATEGORY_PERMISSION = {
    Notification.Category.SALES: "sales.view",
    Notification.Category.CASH: "cash.view",
    Notification.Category.STOCK: "stock.view",
    Notification.Category.FISCAL: "fiscal.view",
    Notification.Category.FINANCE: "finance.view",
}


def recipients(account, permission="", store=None):
    profiles = (UserProfile.all_objects.filter(
        account=account, deleted_at__isnull=True, is_active=True, user__is_active=True,
    ).select_related("user", "role").prefetch_related(
        "extra_roles__permissions", "role__permissions", "extra_permissions",
    ))
    users = []
    for profile in profiles:
        allowed = profile.allowed_store_ids()
        if store is not None and allowed is not None and store.pk not in allowed:
            continue  # o assunto é de outra filial
        if profile.is_account_admin or (permission and permission in profile.permission_codes()):
            users.append(profile.user)
    return users


def send(*, account, title, body="", category=Notification.Category.SYSTEM,
         level=Notification.Level.INFO, url="", entity="", object_id="", recipient=None, permission="",
         store=None):
    """Cria uma cópia por destinatário: cada pessoa tem seu próprio estado de leitura."""
    required = permission or CATEGORY_PERMISSION.get(category, "")
    targets = [recipient] if recipient is not None else recipients(account, required, store)
    rows = [Notification(
        account=account, recipient=user, category=category, permission=required, level=level,
        title=title, body=body, url=url, entity=entity, object_id=str(object_id or ""),
    ) for user in targets if user is not None and user.is_active]
    created = Notification.all_objects.bulk_create(rows)
    ids = [str(row.pk) for row in created if row.recipient is not None and row.recipient.email]
    if ids:
        transaction.on_commit(lambda: _queue_email(ids))
    return created


def _queue_email(ids):
    from starrp.tasks.messaging import notification_emails

    try:
        notification_emails.delay(ids)
    except Exception:  # noqa: BLE001 — fila fora do ar: o aviso já está no sistema, só o e-mail não vai
        logger.warning("Fila indisponível: %s aviso(s) sem e-mail", len(ids))


def wants_email(profile, level):
    choice = getattr(profile, "email_alerts", UserProfile.EmailAlerts.IMPORTANT)
    return choice == UserProfile.EmailAlerts.ALL or (choice == UserProfile.EmailAlerts.IMPORTANT and level in IMPORTANT)


def email(ids):
    """Manda por e-mail os avisos que a pessoa quer receber assim. Devolve quantos foram."""
    rows = Notification.all_objects.filter(pk__in=ids, read_at__isnull=True).select_related("recipient", "account")
    sent = 0
    for row in rows:
        user = row.recipient
        profile = UserProfile.all_objects.filter(user=user, deleted_at__isnull=True, is_active=True).first()
        if not user.is_active or not user.email or profile is None or not wants_email(profile, row.level):
            continue
        if row.entity == "public_lead" and master.lead_email_on(row.account):
            continue  # o lead já vai por e-mail com os dados todos (ação da conta master)
        link = f"{settings.FRONTEND_URL.rstrip('/')}{row.url}" if row.url.startswith("/") else ""
        body = "\n\n".join(x for x in [row.body, f"Abrir no sistema: {link}" if link else "",
                                         f"Conta: {row.account.name}. Para mudar o que chega por e-mail: Configurações "
                                         "→ Usuários → seu usuário → Avisos por e-mail."] if x)
        try:
            send_mail(f"[Starrp] {row.title}"[:200], body, None, [user.email])
            sent += 1
        except Exception as error:  # noqa: BLE001 — SMTP fora do ar: o aviso continua no sino
            logger.warning("Aviso %s sem e-mail: %s", row.pk, error)
    return sent
