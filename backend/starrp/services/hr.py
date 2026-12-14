"""RH: custo mensal de cada funcionário, encargos padrão da conta e contratação a partir de uma candidatura.

CUSTO MENSAL = salário + encargos + benefícios.
- Encargos e benefícios PADRÃO (`PayrollCharge`, Configurações do RH) valem para todo funcionário cujo tipo de contrato
  está marcado neles (vazio = todos). Ex.: FGTS 8% só para CLT.
- Os do PRÓPRIO funcionário (`EmployeePayItem`) somam: vale-transporte, plano de saúde, insalubridade...
- "% do salário" é sobre o salário cadastrado; "valor fixo" é por mês.
Exemplo: salário R$ 2.000, FGTS 8% (R$ 160), provisão de 13º 8,33% (R$ 166,60), férias + 1/3 11,11% (R$ 222,20) e
vale-transporte R$ 180 → encargos R$ 548,80, benefícios R$ 180, custo R$ 2.728,80 por mês.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from starrp.core.audit import record_audit
from starrp.core.errors import BusinessError, StateConflict
from starrp.models import (
    AuditLog, Employee, JobApplication, NumberSequence, PayItemCalc, PayItemKind, PayrollCharge, RecordAttachment,
)

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
# Salário, encargos e custo: só quem tem esta (serializers em views/hr.py, histórico em services/history.py e o
# relatório da folha).
SALARIES = "hr.view_salaries"

# O padrão que toda conta recebe (ajustável). Regime do Simples Nacional: INSS patronal, RAT e terceiros já estão no
# DAS, por isso nascem desligados — a empresa do Lucro Presumido/Real liga.
DEFAULT_CHARGES = [
    ("FGTS", PayItemKind.CHARGE, Decimal("8.00"), ["clt", "apprentice", "temporary"], True,
     "Depósito mensal do FGTS (aprendiz: 2% — ajuste no funcionário se precisar)."),
    ("Provisão de 13º salário", PayItemKind.CHARGE, Decimal("8.33"), ["clt", "apprentice", "temporary"], True,
     "1/12 do salário por mês, guardado para o 13º."),
    ("Provisão de férias + 1/3", PayItemKind.CHARGE, Decimal("11.11"), ["clt", "apprentice", "temporary"], True,
     "1/12 do salário + o terço constitucional, por mês."),
    ("INSS patronal", PayItemKind.CHARGE, Decimal("20.00"), ["clt", "apprentice", "temporary"], False,
     "Lucro Presumido/Real. No Simples Nacional (anexos I a III) já está no DAS: deixe desligado."),
    ("RAT/SAT", PayItemKind.CHARGE, Decimal("2.00"), ["clt", "apprentice", "temporary"], False,
     "Risco de acidente de trabalho (1% a 3%, conforme a atividade). Fora do Simples."),
    ("Terceiros (Sistema S)", PayItemKind.CHARGE, Decimal("5.80"), ["clt", "apprentice", "temporary"], False,
     "Sesc, Senac, Sebrae, Incra, salário-educação. Fora do Simples."),
]


def ensure_defaults(account):
    """Cria os encargos padrão na conta que ainda não tem nenhum (idempotente; nunca desfaz ajuste)."""
    if PayrollCharge.all_objects.filter(account=account).exists():
        return
    PayrollCharge.all_objects.bulk_create([
        PayrollCharge(account=account, name=name, kind=kind, calc=PayItemCalc.PERCENT, value=value,
                      contract_types=types, is_active=active, description=note, position=index)
        for index, (name, kind, value, types, active, note) in enumerate(DEFAULT_CHARGES)])


def _amount(salary, calc, value):
    value = Decimal(value or 0)
    if calc == PayItemCalc.PERCENT:
        return (Decimal(salary or 0) * value / 100).quantize(CENT, ROUND_HALF_UP)
    return value.quantize(CENT, ROUND_HALF_UP)


def active_charges(account_id):
    return list(PayrollCharge.all_objects.filter(account_id=account_id, deleted_at__isnull=True, is_active=True))


def monthly_cost(employee, charges=None, items=None):
    """{salary, lines: [{name, kind, origin, amount}], charges, benefits, total} do funcionário, por mês."""
    charges = active_charges(employee.account_id) if charges is None else charges
    if items is None:
        items = [i for i in employee.pay_items.all() if i.deleted_at is None]
    salary = Decimal(employee.salary or 0)
    lines = []
    for c in charges:
        if c.contract_types and employee.contract_type not in c.contract_types:
            continue
        lines.append({"name": c.name, "kind": c.kind, "origin": "default", "amount": _amount(salary, c.calc, c.value)})
    for i in items:
        lines.append({"name": i.name, "kind": i.kind, "origin": "employee", "amount": _amount(salary, i.calc, i.value)})
    total_charges = sum((x["amount"] for x in lines if x["kind"] == PayItemKind.CHARGE), ZERO)
    total_benefits = sum((x["amount"] for x in lines if x["kind"] == PayItemKind.BENEFIT), ZERO)
    return {"salary": salary.quantize(CENT), "lines": lines, "charges": total_charges, "benefits": total_benefits,
            "total": (salary + total_charges + total_benefits).quantize(CENT)}


@transaction.atomic
def next_registration(account_id):
    """Matrícula: sequência da CONTA (não da filial), travada como toda numeração."""
    seq, _ = NumberSequence.objects.select_for_update().get_or_create(account_id=account_id, store=None, key="employee")
    seq.last_value += 1
    seq.save(update_fields=["last_value"])
    return seq.last_value


def apply_status(employee):
    """Data de desligamento preenchida = desligado; tirou a data de quem estava desligado = volta a ativo."""
    if employee.termination_date and employee.status != Employee.Status.TERMINATED:
        employee.status = Employee.Status.TERMINATED
    elif not employee.termination_date and employee.status == Employee.Status.TERMINATED:
        raise BusinessError("Informe a data de desligamento.", code="termination_date")


@transaction.atomic
def hire(application, user, store):
    """Candidatura aprovada vira funcionário: nome, CPF, contato, cargo e os arquivos (currículo) já vêm dela.
    O RH completa o resto (salário, documentos) no cadastro do funcionário. CPF que já está noutro funcionário da
    conta (recontratação) não entra: o cadastro avisa nas observações."""
    application = JobApplication.all_objects.select_for_update(of=("self",)).select_related("form", "form__position").get(
        pk=application.pk)
    if application.status == JobApplication.Status.HIRED and application.employee_id:
        raise StateConflict("Esta candidatura já virou funcionário.", code="already_hired")
    store = application.form.store or store
    if store is None:
        raise BusinessError("Selecione a filial onde ele vai trabalhar.", code="store_required")
    position = application.form.position
    employee = Employee(account_id=application.account_id, store=store, name=application.name, email=application.email,
                        phone=application.phone, position=position, department_id=position.department_id if position else None,
                        hire_date=timezone.localdate(), created_by=user, updated_by=user,
                        notes=f"Contratado pela candidatura ao formulário \"{application.form.title}\".")
    if application.cpf:
        other = Employee.all_objects.filter(account_id=application.account_id, cpf=application.cpf,
                                            deleted_at__isnull=True).first()
        if other is None:
            employee.cpf = application.cpf
        else:
            employee.notes += f" O CPF da candidatura já está no cadastro de {other.name} (nº {other.number})."
    if position is not None and position.salary_min:
        employee.salary = position.salary_min
    employee.number = next_registration(application.account_id)
    employee.save()
    # Os arquivos da candidatura passam a ser documentos do funcionário (o mesmo arquivo; excluir é lógico).
    for doc in RecordAttachment.all_objects.filter(account_id=application.account_id, entity="jobapplication",
                                                   object_id=str(application.pk), deleted_at__isnull=True):
        RecordAttachment.all_objects.create(account_id=application.account_id, entity="employee",
                                            object_id=str(employee.pk), file=doc.file.name, name=doc.name,
                                            content_type=doc.content_type, size=doc.size, created_by=user,
                                            note=doc.note or "Da candidatura")
    application.status, application.employee, application.updated_by = JobApplication.Status.HIRED, employee, user
    application.save(update_fields=["status", "employee", "updated_by", "updated_at"])
    record_audit(action=AuditLog.Action.CREATED, instance=employee, actor=user,
                 reason=f"Contratado pela candidatura de {application.name}")
    record_audit(action=AuditLog.Action.UPDATED, instance=application, actor=user, reason="Contratado",
                 changes={"fields": [{"key": "status", "field": "Situação", "from": "—", "to": "Contratada"}]})
    return employee
