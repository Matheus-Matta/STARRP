"""Cobrança das parcelas a receber por uma integração (Stripe; Asaas quando implementar `create_charge`).

- `create`: gera a cobrança da parcela (valor = saldo atual) e guarda o link de pagamento;
- `cancel`: cancela no serviço a cobrança pendente;
- `apply_event`: o webhook do serviço (já autenticado) marca a cobrança paga/cancelada e, com a baixa automática
  ligada, dá a baixa da parcela na conta financeira da integração. O valor vem do evento ASSINADO pelo serviço,
  nunca da tela; o mesmo evento repetido não baixa duas vezes (o evento é único e a cobrança guarda `settled`).
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from starrp.core.errors import BusinessError, StateConflict
from starrp.models import FinancialAccount, FinancialTitle, Installment, InstallmentCharge, Integration, TitleStatus
from starrp.services import finance, integrations
from starrp.services.integrations import rules as integration_rules

PURPOSE = "receivable_boleto"


def options(account):
    """Integrações ativas que geram cobrança (para o botão da parcela). `pending`: ação ligada mas sem regras
    salvas (não gera até salvar as regras)."""
    rows = Integration.all_objects.filter(account=account, is_active=True, deleted_at__isnull=True)
    out = []
    for row in rows:
        cls = integrations.REGISTRY.get(row.kind)
        if cls and cls.charges and PURPOSE in (row.purposes or []):
            out.append({"id": str(row.pk), "name": row.name, "kind": row.kind, "label": cls.label,
                        "is_default": row.is_default, "pending": PURPOSE not in (row.rules or {})})
    return out


def _refused(rows):
    lines = "; ".join(f"{row.name}: {', '.join(reasons)}" for row, reasons in rows)
    return BusinessError(f"Nenhuma integração de cobrança aceita esta parcela pelas regras ({lines}).",
                         code="charge_rules")


def _integration(account, pk=None, ctx=None):
    """A integração da cobrança: a escolhida (que precisa passar nas regras) ou, sem escolha, a que as regras
    aceitam — a padrão entre elas, ou a única."""
    choices = options(account)
    if pk:
        chosen = next((c for c in choices if c["id"] == str(pk)), None)
        if chosen is None:
            raise BusinessError("Integração de cobrança não encontrada ou desligada.", code="charge_integration")
        choices = [chosen]
    if not choices:
        raise BusinessError("Nenhuma integração de cobrança ativa (Integrações → Stripe → \"Gerar cobrança das contas "
                            "a receber\").", code="charge_integration")
    rows = {str(r.pk): r for r in Integration.all_objects.filter(pk__in=[c["id"] for c in choices])}
    allowed, refused = [], []
    for choice in choices:
        row = rows[choice["id"]]
        reasons = integration_rules.failures(row, PURPOSE, ctx or {})
        (refused.append((row, reasons)) if reasons else allowed.append(row))
    if not allowed:
        raise _refused(refused)
    chosen = next((r for r in allowed if r.is_default), None) or (allowed[0] if len(allowed) == 1 else None)
    if chosen is None:
        raise BusinessError("Mais de uma integração aceita esta parcela: escolha qual.", code="charge_integration")
    return chosen


@transaction.atomic
def create(installment, user, integration_pk=None):
    part = Installment.all_objects.select_for_update().select_related("title__customer").get(pk=installment.pk)
    title = part.title
    if title.kind != FinancialTitle.Kind.RECEIVABLE:
        raise StateConflict("Só parcela a receber gera cobrança.", code="charge_not_receivable")
    if title.status == TitleStatus.CANCELLED or part.status not in (TitleStatus.OPEN, TitleStatus.PARTIAL):
        raise StateConflict("Parcela quitada ou cancelada não gera cobrança.", code="charge_closed")
    if part.balance <= 0:
        raise StateConflict("A parcela não tem saldo a cobrar.", code="charge_closed")
    if InstallmentCharge.all_objects.filter(installment=part, status=InstallmentCharge.Status.PENDING,
                                            deleted_at__isnull=True).exists():
        raise StateConflict("Esta parcela já tem uma cobrança aguardando pagamento. Cancele-a para gerar outra.",
                            code="charge_exists")
    customer = title.customer
    if customer is None:
        raise BusinessError("Informe o cliente do título para gerar a cobrança.", code="charge_customer")
    integration = _integration(title.account, integration_pk, integration_rules.title_context(title, part.balance))
    service = integrations.handler(integration)
    previous = (InstallmentCharge.all_objects.filter(integration=integration, installment__title__customer=customer)
                .exclude(customer_ref="").order_by("-created_at").values_list("customer_ref", flat=True).first())
    charge = InstallmentCharge.all_objects.create(
        account_id=part.account_id, installment=part, integration=integration, provider=integration.kind,
        amount=part.balance, due_date=max(part.due_date, timezone.localdate() + timedelta(days=1)),
        customer_ref=previous or "", created_by=user)
    # Falhou no serviço: o BusinessError desfaz a linha (transação) e a mensagem do serviço vai para a tela.
    result = service.create_charge(charge, customer)
    charge.external_id = result["external_id"]
    charge.url, charge.pdf_url = result.get("url", ""), result.get("pdf_url", "")
    charge.customer_ref = result.get("customer_ref") or charge.customer_ref
    charge.save()
    return charge


@transaction.atomic
def cancel(charge, user):
    charge = InstallmentCharge.all_objects.select_for_update().get(pk=charge.pk)
    if charge.status != InstallmentCharge.Status.PENDING:
        raise StateConflict("Só a cobrança aguardando pagamento pode ser cancelada.", code="charge_not_pending")
    integrations.handler(charge.integration).cancel_charge(charge)
    charge.status, charge.updated_by = InstallmentCharge.Status.CANCELLED, user
    charge.note = "Cancelada no sistema."
    charge.save()
    return charge


def _financial_account(integration):
    pk = integrations.handler(integration).get("financial_account")
    if not pk:
        return None
    return FinancialAccount.all_objects.filter(pk=pk, account=integration.account, deleted_at__isnull=True).first()


@transaction.atomic
def apply_event(integration, payload):
    """Aplica a entrega do webhook. Devolve "processed" ou "ignored" (evento que não é de cobrança nossa)."""
    service = integrations.handler(integration)
    info = service.charge_event(payload)
    if not info:
        return "ignored"
    charge = (InstallmentCharge.all_objects.select_for_update()
              .filter(integration=integration, external_id=info["external_id"], deleted_at__isnull=True).first())
    if charge is None:
        return "ignored"
    if info["status"] == "cancelled":
        if charge.status == InstallmentCharge.Status.PENDING:
            charge.status, charge.note = InstallmentCharge.Status.CANCELLED, "Cancelada no serviço."
            charge.save()
        return "processed"
    if charge.settled:
        return "processed"  # já baixada por esta cobrança
    amount = Decimal(info["amount"])
    charge.status, charge.paid_amount, charge.paid_at = InstallmentCharge.Status.PAID, amount, info["date"]
    part = charge.installment
    refused = service.refusals("auto_settle", integration_rules.title_context(part.title, amount))
    if refused:
        charge.note = f"Paga no serviço; sem baixa automática ({', '.join(refused)}): dê a baixa manualmente."[:255]
    elif part.status not in (TitleStatus.OPEN, TitleStatus.PARTIAL) or amount <= 0:
        charge.note = "Paga no serviço, mas a parcela já estava quitada ou cancelada: confira (pode ser devolução)."
    else:
        account = _financial_account(integration)
        if account is None:
            charge.note = "Paga no serviço; falta a conta financeira na integração: dê a baixa manualmente."
        else:
            party = finance._party(part.title)
            finance.settle(part, account, amount, None, date=info["date"], allow_excess=bool(party))
            charge.settled, charge.note = True, "Baixa automática pelo aviso do serviço."
    charge.save()
    return "processed"
