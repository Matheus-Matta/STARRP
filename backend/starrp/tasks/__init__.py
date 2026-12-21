"""Tarefas Celery. Importadas aqui para o autodiscover registrar."""
from starrp.tasks.accounts import send_password_reset  # noqa: F401
from starrp.tasks.batches import batch_step  # noqa: F401
from starrp.tasks.dfe import sync_dfe  # noqa: F401
from starrp.tasks.cosmos import (  # noqa: F401
    cosmos_daily_digest, cosmos_supervision, cosmos_task_advance, cosmos_tasks_tick,
)
from starrp.tasks.market import price_read, price_tracking  # noqa: F401
from starrp.tasks.seo import seo_read  # noqa: F401
from starrp.tasks.finance import recurring_titles  # noqa: F401
from starrp.tasks.housekeeping import housekeeping_task, integration_tokens_task  # noqa: F401
from starrp.tasks.hr import hr_daily_task  # noqa: F401
from starrp.tasks.agenda import agenda_reminders_task  # noqa: F401
from starrp.tasks.imports import import_read, import_recheck, import_save  # noqa: F401
from starrp.tasks.messaging import (  # noqa: F401
    charge_messages, customer_reminders, expire_loyalty, notification_emails, sale_messages,
)
