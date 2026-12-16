"""Cobrança das parcelas a receber por uma integração (Stripe, Asaas).

- `create`: gera a cobrança da parcela (valor = saldo atual) e guarda o link de pagamento;
- `cancel`: exclui/cancela no serviço o boleto pendente e tira o PDF dele do título (fica na auditoria);
- `redo`: exclui o boleto pendente e gera outro na mesma integração (valor = saldo atual);
- `create_all`: gera os boletos de todas as parcelas em aberto do título que ainda não têm;
- `boleto_state`: a marca do título na lista — "generated" (todas as parcelas em aberto com boleto),
  "partial", "missing" ou None (não se aplica: a pagar, cancelado, quitado);
- `apply_event`: o webhook do serviço (já autenticado) marca a cobrança paga/cancelada e, com a baixa automática
  ligada, dá a baixa da parcela na conta financeira da integração. O valor vem do evento ASSINADO pelo serviço,
  nunca da tela; o mesmo evento repetido não baixa duas vezes (o evento é único e a cobrança guarda `settled`).
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from rest_framework.exceptions import APIException

from starrp.core.errors import BusinessError, StateConflict
from starrp.models import FinancialAccount, FinancialTitle, Installment, InstallmentCharge, Integration, TitleStatus
from starrp.services import attachments, finance, integrations
from starrp.services.integrations import rules as integration_rules

PURPOSE = "receivable_boleto"
logger = logging.getLogger(__name__)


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
        raise BusinessError("Nenhuma integração de cobrança ativa (Integrações → Stripe ou Asaas → \"Gerar cobrança das contas "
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


def create(installment, user, integration_pk=None):
    """Gera a cobrança. Qualquer erro que não seja de regra vira mensagem com o motivo (nunca "erro interno")."""
    try:
        return _create(installment, user, integration_pk)
    except APIException:
        raise
    except Exception as error:  # noqa: BLE001
        raise unexpected("Boleto", error) from error


@transaction.atomic
def _create(installment, user, integration_pk=None):
    part = Installment.all_objects.select_for_update(of=("self",)).select_related("title__customer").get(pk=installment.pk)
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
    try:
        result = service.create_charge(charge, customer)
        charge.external_id = str(result["external_id"])
        charge.url, charge.pdf_url = result.get("url") or "", result.get("pdf_url") or ""
        charge.customer_ref = result.get("customer_ref") or charge.customer_ref
        charge.note = str(result.get("note") or "")[:255]
        charge.save()
    except BusinessError:
        raise
    except Exception as error:  # noqa: BLE001 — nada de "erro interno" calado: o motivo vai para a tela e o log
        raise unexpected(integration.name, error) from error
    _attach_document(charge, user)
    transaction.on_commit(lambda: _queue_messages(charge.pk))
    return charge


def _queue_messages(charge_id):
    """Cobrança gerada: o cliente recebe por e-mail/WhatsApp (as integrações com "Enviar a cobrança"), pela fila."""
    from starrp.tasks.messaging import charge_messages

    try:
        charge_messages.delay(str(charge_id))
    except Exception:  # noqa: BLE001 — sem fila a cobrança vale igual; "Enviar ao cliente" manda depois
        logger.warning("Fila indisponível: cobrança %s sem mensagem ao cliente", charge_id)


def unexpected(name, error):
    """Erro que não é regra (resposta fora do formato, banco, rede): registra o traceback no log do servidor e
    devolve uma mensagem com o motivo para a tela (sem dados sensíveis: só o tipo e o texto curto do erro)."""
    logger.exception("Falha inesperada ao gerar o boleto (%s)", name)
    detail = str(error).strip().splitlines()[0][:200] if str(error).strip() else ""
    return BusinessError(f"{name}: erro inesperado ao gerar o boleto ({type(error).__name__}{': ' + detail if detail else ''}). "
                         "O detalhe completo ficou no log do servidor.", code="charge_unexpected")


def _attach_document(charge, user):
    """O PDF do boleto/fatura vira anexo da parcela (para achar no título). A cobrança já existe no serviço:
    falhar aqui não pode desfazê-la — fica a nota e o botão "Anexar PDF" tenta de novo."""
    if not charge.pdf_url:
        return None
    try:
        with transaction.atomic():
            return attachments.attach_charge(charge, user)
    except Exception as error:  # noqa: BLE001 — qualquer falha do download só deixa a nota
        logger.warning("PDF da cobrança %s não anexado: %s", charge.pk, error)
        charge.note = "PDF do boleto não anexado: use \"Anexar PDF\" para tentar de novo."
        charge.save(update_fields=["note", "updated_at"])
        return None


@transaction.atomic
def attach_document(charge, user):
    """Anexar PDF (de novo): a cobrança pendente/paga cujo PDF não entrou no título."""
    charge = InstallmentCharge.all_objects.select_for_update(of=("self",)).select_related("installment__title", "integration").get(
        pk=charge.pk)
    if not charge.pdf_url:
        raise BusinessError("Esta cobrança não tem PDF no serviço.", code="charge_document")
    row = attachments.attach_charge(charge, user)
    if charge.note.startswith("PDF do boleto não anexado"):
        charge.note = ""
        charge.save(update_fields=["note", "updated_at"])
    return row


@transaction.atomic
def cancel(charge, user):
    charge = InstallmentCharge.all_objects.select_for_update().get(pk=charge.pk)
    if charge.status != InstallmentCharge.Status.PENDING:
        raise StateConflict("Só a cobrança aguardando pagamento pode ser cancelada.", code="charge_not_pending")
    integrations.handler(charge.integration).cancel_charge(charge)
    charge.status, charge.updated_by = InstallmentCharge.Status.CANCELLED, user
    charge.note = "Cancelada no sistema."
    charge.save()
    _drop_document(charge, user)
    return charge


def _drop_document(charge, user):
    """Boleto cancelado não pode ficar no título como se valesse: o PDF sai dos anexos (exclusão lógica + auditoria)."""
    for att in charge.attachments.filter(deleted_at__isnull=True).select_related("title", "installment"):
        attachments.remove(att, user)


def redo(installment, user):
    """Exclui o boleto aguardando pagamento e gera outro na mesma integração. Se gerar o novo falhar, o antigo
    já está excluído no serviço: a parcela fica sem boleto e o "Gerar" tenta de novo."""
    current = (InstallmentCharge.all_objects.filter(installment=installment, status=InstallmentCharge.Status.PENDING,
                                                    deleted_at__isnull=True).first())
    if current is None:
        raise StateConflict("Esta parcela não tem boleto aguardando pagamento para refazer.", code="charge_not_pending")
    cancel(current, user)
    return create(installment, user, current.integration_id)


OPEN = (TitleStatus.OPEN, TitleStatus.PARTIAL)
LIVE = (InstallmentCharge.Status.PENDING, InstallmentCharge.Status.PAID)


def _missing(title):
    """Parcelas em aberto (com saldo) sem boleto valendo (aguardando ou pago). Usa o que já veio do prefetch."""
    parts = [p for p in title.installments.all() if p.deleted_at is None and p.status in OPEN and p.balance > 0]
    return parts, [p for p in parts
                   if not any(c.deleted_at is None and c.status in LIVE for c in p.charges.all())]


def ready(account):
    """A conta tem integração de cobrança conectada (ativa, com a ação ligada e as regras salvas)?"""
    return any(not o["pending"] for o in options(account))


def boleto_state(title, active=None):
    """`active`: já se sabe se há integração conectada (a lista calcula uma vez); sem integração, None."""
    if title.kind != FinancialTitle.Kind.RECEIVABLE or title.status == TitleStatus.CANCELLED:
        return None
    if not (ready(title.account) if active is None else active):
        return None
    parts, missing = _missing(title)
    if not parts:
        return None
    if not missing:
        return "generated"
    return "partial" if len(missing) < len(parts) else "missing"


def create_all(title, user, integration_pk=None):
    """Gera os boletos que faltam no título. Cada parcela é uma cobrança própria: a que falhar não desfaz as
    outras. Devolve {"created": n, "errors": [{"number", "message"}]}."""
    if title.kind != FinancialTitle.Kind.RECEIVABLE:
        raise StateConflict("Só conta a receber gera boleto.", code="charge_not_receivable")
    _, missing = _missing(FinancialTitle.all_objects.prefetch_related("installments__charges").get(pk=title.pk))
    if not missing:
        raise StateConflict("Todas as parcelas em aberto já têm boleto.", code="charge_exists")
    created, errors = 0, []
    for part in sorted(missing, key=lambda p: p.number):
        try:
            create(part, user, integration_pk)
            created += 1
        except APIException as error:
            errors.append({"number": part.number, "message": str(error.detail)})
        except Exception as error:  # noqa: BLE001 — uma parcela com problema não derruba as outras
            errors.append({"number": part.number, "message": str(unexpected("Boleto", error).detail)})
    if not created:
        lines = "; ".join(f"parcela {e['number']}: {e['message']}" for e in errors[:5])
        raise BusinessError(f"Nenhum boleto gerado — {lines}", code="charge_all_failed")
    return {"created": created, "errors": errors}


def _financial_account(integration):
    pk = integrations.handler(integration).get("financial_account")
    if not pk:
        return None
    return FinancialAccount.all_objects.filter(pk=pk, account=integration.account, deleted_at__isnull=True).first()


@transaction.atomic
def _late_split(charge, info):
    """O que o serviço cobrou a mais por atraso (`late_fee`) separado em multa e juros: a multa é o percentual do título
    sobre o valor da cobrança (até o que veio); o resto, juros. Sem isso o excedente virava crédito do cliente."""
    late = Decimal(str(info.get("late_fee") or 0))
    if late <= 0:
        return Decimal("0"), Decimal("0")
    fine = min((charge.amount * charge.installment.title.fine_percent / 100).quantize(Decimal("0.01")), late)
    return fine, late - fine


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
            _drop_document(charge, None)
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
            fine, interest = _late_split(charge, info)
            finance.settle(part, account, amount, None, date=info["date"], fine=fine, interest=interest,
                           allow_excess=bool(party))
            charge.settled, charge.note = True, "Baixa automática pelo aviso do serviço."
    charge.save()
    return "processed"
