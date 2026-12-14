"""RH (services/hr.py e services/recruitment.py). Módulo `hr`; salário, encargos e custo só com `hr.view_salaries`.

    /hr/departments/                       setores
    /hr/positions/                         cargos da empresa (faixa salarial só com hr.view_salaries)
    /hr/employees/                         funcionários, com os benefícios dele dentro (`pay_items`) e o custo do mês
    /hr/charges/                           encargos e benefícios padrão (só com hr.view_salaries)
    /hr/recruitment-forms/                 formulários de recrutamento; POST {id}/new-link/ troca o link público
    /hr/applications/                      candidaturas (só chegam pelo link); POST {id}/hire/ vira funcionário
    /hr/vacations/                         férias (regras da CLT em services/leave.py)
    /hr/absences/                          faltas, atrasos, atestados, licenças e afastamentos
    GET /hr/employees/{id}/leave-summary/  saldo de férias por período e as faltas dos últimos 12 meses

    GET      /public/careers/company/<slug>/   os formulários abertos da empresa (página "Trabalhe conosco")
    GET/POST /public/careers/forms/<token>/    o formulário e o envio (multipart: data=JSON, file_<id>=arquivo)
"""
import json
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from starrp.core.audit import client_ip
from starrp.core.documents import is_valid_cpf
from starrp.core.errors import BusinessError
from starrp.core.parsers import ObjectJSONParser
from starrp.core.permissions import has_permission_code
from starrp.core.serializers import TenantSerializer, WholeRow
from starrp.core.text import decimals_as_text
from starrp.core.throttling import AnonScopedRateThrottle
from starrp.core.viewsets import TenantViewSet
from starrp.models import (
    Absence, ContractType, Department, Employee, EmployeePayItem, JobApplication, JobPosition, PayItemCalc, PayItemKind,
    PayrollCharge, RecruitmentForm, Vacation,
)
from starrp.models.platform import Module
from starrp.services import hr, leave, media, recruitment

MAX_PAY_ITEMS = 30


def _name(user):
    return (user.get_full_name() or user.username) if user else None


class SalaryGuardMixin:
    """Sem `hr.view_salaries`, os campos de `salary_fields` não saem na resposta e são ignorados na gravação."""

    salary_fields = ()

    def sees_salaries(self):
        request = self.context.get("request") if isinstance(self.context, dict) else None
        if request is None:
            return True
        memo = self.context.setdefault("_sees_salaries", {})
        if request.user.pk not in memo:
            memo[request.user.pk] = has_permission_code(request.user, hr.SALARIES)
        return memo[request.user.pk]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.sees_salaries():
            for name in self.salary_fields:
                data.pop(name, None)
        return data

    def to_internal_value(self, data):
        if not self.sees_salaries() and hasattr(data, "items"):
            data = {k: v for k, v in data.items() if k not in self.salary_fields}
        return super().to_internal_value(data)


# ── Setores e cargos ───────────────────────────────────────────────────────────────────────────────────────────


class DepartmentSerializer(TenantSerializer):
    employee_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = Department
        fields = "__all__"


class DepartmentViewSet(TenantViewSet):
    model = Department
    serializer_class = DepartmentSerializer
    permission_code = "hr"
    required_module = Module.HR
    filterset_fields = ["is_active"]
    search_fields = ["name", "description"]

    def get_queryset(self):
        return super().get_queryset().annotate(employee_count=Count(
            "employees", filter=Q(employees__deleted_at__isnull=True) & ~Q(employees__status=Employee.Status.TERMINATED)))


class JobPositionSerializer(SalaryGuardMixin, TenantSerializer):
    salary_fields = ("salary_min", "salary_max")
    employee_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = JobPosition
        fields = "__all__"

    def validate(self, attrs):
        attrs = super().validate(attrs)
        low = attrs.get("salary_min", getattr(self.instance, "salary_min", None))
        high = attrs.get("salary_max", getattr(self.instance, "salary_max", None))
        if low is not None and high is not None and high < low:
            raise serializers.ValidationError({"salary_max": "O máximo da faixa não pode ser menor que o mínimo."})
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["department_name"] = instance.department.name if instance.department_id else ""
        return data


class JobPositionViewSet(TenantViewSet):
    model = JobPosition
    serializer_class = JobPositionSerializer
    permission_code = "hr"
    required_module = Module.HR
    select_related = ("department",)
    filterset_fields = ["department", "is_active"]
    search_fields = ["name", "cbo", "description"]

    def get_queryset(self):
        return super().get_queryset().annotate(employee_count=Count(
            "employees", filter=Q(employees__deleted_at__isnull=True) & ~Q(employees__status=Employee.Status.TERMINATED)))


# ── Funcionários ───────────────────────────────────────────────────────────────────────────────────────────────


class PayItemInput(WholeRow, serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=PayItemKind.choices, default=PayItemKind.BENEFIT)
    calc = serializers.ChoiceField(choices=PayItemCalc.choices, default=PayItemCalc.FIXED)
    value = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"))

    def validate(self, attrs):
        if attrs["calc"] == PayItemCalc.PERCENT and attrs["value"] > 100:
            raise serializers.ValidationError({"value": "Porcentagem até 100%."})
        return attrs


class EmployeeSerializer(SalaryGuardMixin, TenantSerializer):
    """Funcionário COM os benefícios/encargos dele dentro (`pay_items`, lista completa) e o custo do mês."""

    salary_fields = ("salary", "pay_items", "monthly_cost")
    pay_items = PayItemInput(many=True, required=False, write_only=True)

    class Meta:
        model = Employee
        fields = "__all__"
        read_only_fields = ["number"]

    def validate_cpf(self, value):
        digits = "".join(c for c in str(value or "") if c.isdigit())
        if digits and not is_valid_cpf(digits):
            raise serializers.ValidationError("CPF inválido.")
        return digits

    def validate_pay_items(self, value):
        if len(value) > MAX_PAY_ITEMS:
            raise serializers.ValidationError(f"Até {MAX_PAY_ITEMS} itens.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        hire_date = attrs.get("hire_date", getattr(self.instance, "hire_date", None))
        end = attrs.get("termination_date", getattr(self.instance, "termination_date", None))
        if hire_date and end and end < hire_date:
            raise serializers.ValidationError({"termination_date": "O desligamento não pode ser antes da admissão."})
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["position_name"] = instance.position.name if instance.position_id else ""
        department = instance.department or (instance.position.department if instance.position_id else None)
        data["department_name"] = department.name if department else ""
        data["store_name"] = instance.store.name if instance.store_id else ""
        data["user_name"] = _name(instance.user)
        if self.parent is not None or not self.sees_salaries():  # lista: sem os itens nem o custo
            return data
        items = [i for i in instance.pay_items.all() if i.deleted_at is None]
        data["pay_items"] = [{"id": str(i.pk), "name": i.name, "kind": i.kind, "calc": i.calc, "value": str(i.value)}
                             for i in items]
        data["monthly_cost"] = decimals_as_text(hr.monthly_cost(instance, items=items))
        return data

    def create(self, validated_data):
        rows = validated_data.pop("pay_items", None)
        self._prepare(validated_data)
        employee = Employee(**validated_data)
        hr.apply_status(employee)
        validated_data["status"] = employee.status
        validated_data["number"] = hr.next_registration(validated_data["account"].pk)
        employee = super().create(validated_data)
        self._sync(employee, rows or [])
        return employee

    def update(self, instance, validated_data):
        rows = validated_data.pop("pay_items", None)
        self._prepare(validated_data, instance)
        merged = Employee(**{f.attname: getattr(instance, f.attname) for f in Employee._meta.concrete_fields})
        for key, value in validated_data.items():
            setattr(merged, key, value)
        hr.apply_status(merged)
        validated_data["status"] = merged.status
        employee = super().update(instance, validated_data)
        if rows is not None:
            self._sync(employee, rows)
        return employee

    @staticmethod
    def _prepare(data, instance=None):
        """Sem setor escolhido, vale o do cargo."""
        position = data.get("position", getattr(instance, "position", None))
        if "position" in data and not data.get("department") and position is not None:
            data["department"] = position.department

    def _sync(self, employee, rows):
        user = self.context["request"].user
        current = {i.pk: i for i in employee.pay_items.filter(deleted_at__isnull=True)}
        keep = {row.get("id") for row in rows if row.get("id") in current}
        for item in [i for pk, i in current.items() if pk not in keep]:
            item.delete()
        for position, row in enumerate(rows, start=1):
            row = dict(row)
            item = current.get(row.pop("id", None)) or EmployeePayItem(account_id=employee.account_id, employee=employee,
                                                                       created_by=user)
            for field, value in row.items():
                setattr(item, field, value)
            item.position, item.updated_by = position, user
            item.save()


class EmployeeViewSet(TenantViewSet):
    model = Employee
    serializer_class = EmployeeSerializer
    permission_code = "hr"
    required_module = Module.HR
    select_related = ("position", "position__department", "department", "store", "user")
    prefetch_related = ("pay_items",)
    filterset_fields = {"status": ["exact", "in"], "contract_type": ["exact"], "position": ["exact"], "department": ["exact"],
                        "store": ["exact"]}
    search_fields = ["name", "social_name", "cpf", "email", "phone", "position__name"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("active") in ("1", "true"):
            qs = qs.exclude(status=Employee.Status.TERMINATED)
        return qs

    @action(detail=True, methods=["get"], url_path="leave-summary")
    def leave_summary(self, request, pk=None):
        """Aba "Férias e faltas" do funcionário: os períodos aquisitivos com o saldo e as faltas do último ano."""
        return Response(leave.summary(self.get_object()))


# ── Férias e faltas ────────────────────────────────────────────────────────────────────────────────────────────


def _merged(model, instance, attrs):
    """O registro como ficaria (o que já tem + o que chegou): as regras conferem o todo, não só o que mudou."""
    merged = model(**({f.attname: getattr(instance, f.attname) for f in model._meta.concrete_fields} if instance else {}))
    for key, value in attrs.items():
        setattr(merged, key, value)
    return merged


class VacationSerializer(TenantSerializer):
    employee_name = serializers.CharField(source="employee.name", read_only=True)
    situation = serializers.SerializerMethodField(help_text="Programada, Em férias, Concluída ou Cancelada.")
    return_date = serializers.SerializerMethodField(help_text="Dia de voltar ao trabalho.")
    period_end = serializers.SerializerMethodField()
    deadline = serializers.SerializerMethodField(help_text="Prazo para tirar as férias deste período.")

    class Meta:
        model = Vacation
        fields = "__all__"
        read_only_fields = ["period_start", "end_date"]

    def get_situation(self, obj):
        today = timezone.localdate()
        if obj.status == Vacation.Status.CANCELED:
            return "Cancelada"
        return "Programada" if today < obj.start_date else "Em férias" if today <= obj.end_date else "Concluída"

    def get_return_date(self, obj):
        return obj.end_date + timedelta(days=1) if obj.end_date else None

    def get_period_end(self, obj):
        return leave.add_years(obj.period_start, 1) - timedelta(days=1) if obj.period_start else None

    def get_deadline(self, obj):
        end = self.get_period_end(obj)
        return leave.add_years(end, 1) if end else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        vacation = _merged(Vacation, self.instance, attrs)
        if vacation.employee_id is None:
            raise serializers.ValidationError({"employee": "Escolha o funcionário."})
        if vacation.sold_days > 10:
            raise serializers.ValidationError({"sold_days": "Até 10 dias (1/3 de 30)."})
        leave.check_vacation(vacation)
        attrs["end_date"] = vacation.end_date
        attrs["period_start"] = vacation.period_start or vacation.start_date
        return attrs


class AbsenceSerializer(TenantSerializer):
    employee_name = serializers.CharField(source="employee.name", read_only=True)
    days = serializers.IntegerField(read_only=True)
    discounts = serializers.SerializerMethodField(help_text="Desconta do salário (falta injustificada, atraso, suspensão).")
    end_date = serializers.DateField(required=False, allow_null=True)

    class Meta:
        model = Absence
        fields = "__all__"

    def get_discounts(self, obj):
        return obj.kind in leave.DISCOUNTS

    def validate(self, attrs):
        attrs = super().validate(attrs)
        absence = _merged(Absence, self.instance, attrs)
        if absence.employee_id is None:
            raise serializers.ValidationError({"employee": "Escolha o funcionário."})
        leave.check_absence(absence)
        attrs["end_date"], attrs["hours"] = absence.end_date, absence.hours
        return attrs


class _LeaveViewSet(TenantViewSet):
    """Gravou, excluiu: a situação do funcionário (Em férias / Afastado / Ativo) acompanha na hora."""

    permission_code = "hr"
    required_module = Module.HR
    select_related = ("employee", "employee__store")

    def perform_create(self, serializer):
        super().perform_create(serializer)
        leave.sync_status(serializer.instance.employee)

    def perform_update(self, serializer):
        before = serializer.instance.employee
        super().perform_update(serializer)
        leave.sync_status(serializer.instance.employee)
        if before.pk != serializer.instance.employee_id:
            leave.sync_status(before)

    def perform_destroy(self, instance):
        super().perform_destroy(instance)
        leave.sync_status(instance.employee)


class VacationViewSet(_LeaveViewSet):
    model = Vacation
    serializer_class = VacationSerializer
    filterset_fields = {"employee": ["exact"], "status": ["exact"], "start_date": ["gte", "lte"], "end_date": ["gte", "lte"],
                        "employee__store": ["exact"]}
    search_fields = ["employee__name", "notes"]
    ordering_fields = ["start_date", "end_date", "days", "employee__name"]


class AbsenceViewSet(_LeaveViewSet):
    model = Absence
    serializer_class = AbsenceSerializer
    filterset_fields = {"employee": ["exact"], "kind": ["exact", "in"], "start_date": ["gte", "lte"],
                        "employee__store": ["exact"]}
    search_fields = ["employee__name", "reason", "notes"]
    ordering_fields = ["start_date", "kind", "employee__name"]


# ── Encargos e benefícios padrão ───────────────────────────────────────────────────────────────────────────────


class PayrollChargeSerializer(TenantSerializer):
    contract_types = serializers.ListField(child=serializers.ChoiceField(choices=ContractType.choices), required=False)

    class Meta:
        model = PayrollCharge
        fields = "__all__"

    def validate(self, attrs):
        attrs = super().validate(attrs)
        calc = attrs.get("calc", getattr(self.instance, "calc", PayItemCalc.PERCENT))
        value = attrs.get("value", getattr(self.instance, "value", 0))
        if calc == PayItemCalc.PERCENT and value > 100:
            raise serializers.ValidationError({"value": "Porcentagem até 100%."})
        return attrs


class PayrollChargeViewSet(TenantViewSet):
    """Só quem vê salários: é daqui que sai o custo da folha."""

    model = PayrollCharge
    serializer_class = PayrollChargeSerializer
    permission_code = "hr"
    required_module = Module.HR
    filterset_fields = ["kind", "is_active"]
    search_fields = ["name", "description"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not has_permission_code(request.user, hr.SALARIES):
            raise PermissionDenied("Encargos e benefícios: só quem vê os salários.")

    def list(self, request, *args, **kwargs):
        hr.ensure_defaults(request.account)  # conta que ligou o RH agora já começa com o padrão
        return super().list(request, *args, **kwargs)


# ── Recrutamento ───────────────────────────────────────────────────────────────────────────────────────────────


class RecruitmentFormSerializer(TenantSerializer):
    questions = serializers.JSONField(required=False)
    application_count = serializers.IntegerField(read_only=True, required=False)
    new_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = RecruitmentForm
        fields = "__all__"
        read_only_fields = ["token"]

    def validate_questions(self, value):
        """O motivo vem no campo `questions` ("Pergunta 2: escreva as opções."): a tela mostra embaixo do montador."""
        try:
            return recruitment.clean_questions(value, account=self.context["request"].account)
        except BusinessError as error:
            raise serializers.ValidationError(str(error.detail)) from error

    def create(self, validated_data):
        validated_data["token"] = recruitment.new_token()
        return super().create(validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["position_name"] = instance.position.name if instance.position_id else ""
        data["store_name"] = instance.store.name if instance.store_id else "Todas as filiais"
        data["public_path"] = f"/vaga/{instance.token}"
        data["accepting"] = recruitment._accepting(instance)
        data["questions"] = recruitment.with_urls(instance.questions, instance.account_id)
        data["cover_url"] = recruitment.image_url(instance.cover) if instance.cover_id else None
        return data


class RecruitmentFormViewSet(TenantViewSet):
    model = RecruitmentForm
    serializer_class = RecruitmentFormSerializer
    permission_code = "hr"
    required_module = Module.HR
    select_related = ("position", "store", "cover")
    filterset_fields = ["is_open", "position", "store"]
    search_fields = ["title", "description"]
    # `images`: quem cria OU altera formulário (conferido dentro, porque a permissão de ação é um código só).
    action_permissions = {"new_link": "hr.update", "images": None}

    def get_queryset(self):
        alive = Q(applications__deleted_at__isnull=True)
        return super().get_queryset().annotate(
            application_count=Count("applications", filter=alive),
            new_count=Count("applications", filter=alive & Q(applications__status=JobApplication.Status.NEW)))

    @action(detail=True, methods=["post"], url_path="new-link")
    def new_link(self, request, pk=None):
        """Troca o link público (o antigo para de funcionar). Para quando o link foi parar onde não devia."""
        form = self.get_object()
        self.check_writable(form)
        RecruitmentForm.all_objects.filter(pk=form.pk).update(token=recruitment.new_token(), updated_by=request.user)
        return Response(self.get_serializer(self.get_queryset().get(pk=form.pk)).data)

    @action(detail=False, methods=["post"], parser_classes=[MultiPartParser, FormParser])
    def images(self, request):
        """Envia uma imagem (multipart `file`) para a capa ou um bloco de imagem do formulário. Vai para o acervo da
        conta (mesma conferência do catálogo: só imagem de verdade, até 8 MB, reduzida se for enorme)."""
        if not (has_permission_code(request.user, "hr.create") or has_permission_code(request.user, "hr.update")):
            raise PermissionDenied("Você não tem permissão para esta ação.")
        upload = request.FILES.get("file")
        if upload is None:
            raise BusinessError("Envie a imagem no campo `file`.", code="file_required")
        image = media.store_upload(request.account, request.user, upload, alt="Formulário de recrutamento")
        return Response({"id": str(image.pk), "url": image.file.url, "width": image.width, "height": image.height},
                        status=201)


class JobApplicationSerializer(TenantSerializer):
    class Meta:
        model = JobApplication
        fields = "__all__"
        read_only_fields = ["form", "name", "cpf", "email", "phone", "answers", "ip", "employee"]

    def validate_status(self, value):
        if value == JobApplication.Status.HIRED and (self.instance is None or self.instance.status != value):
            raise serializers.ValidationError("Use \"Contratar\": ele vira funcionário já com os dados da candidatura.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["form_title"] = instance.form.title if instance.form_id else ""
        data["position_name"] = instance.form.position.name if instance.form_id and instance.form.position_id else ""
        data["employee_name"] = instance.employee.name if instance.employee_id else None
        cpf = instance.cpf
        data["cpf_text"] = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}" if len(cpf) == 11 else ""
        return data


class JobApplicationViewSet(TenantViewSet):
    """Candidaturas: nascem só pelo link público. Aqui o RH move a situação, anota e contrata."""

    model = JobApplication
    serializer_class = JobApplicationSerializer
    permission_code = "hr"
    required_module = Module.HR
    select_related = ("form", "form__position", "employee")
    filterset_fields = ["status", "form"]
    search_fields = ["name", "cpf", "email", "phone", "form__title", "notes"]
    action_permissions = {"hire": "hr.create"}

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed("POST", detail="Candidatura chega só pelo link público do formulário.")

    @action(detail=True, methods=["post"])
    def hire(self, request, pk=None):
        application = self.get_object()
        self.check_writable(application)
        employee = hr.hire(application, request.user, getattr(request, "store", None))
        return Response({"employee": str(employee.pk), "name": employee.name}, status=201)


# ── Público ────────────────────────────────────────────────────────────────────────────────────────────────────


class CareersSubmitThrottle(AnonScopedRateThrottle):
    scope = "careers"


class _PublicCareers(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get_throttles(self):
        return [CareersSubmitThrottle()] if self.request.method == "POST" else [AnonRateThrottle()]


class PublicCareersCompanyView(_PublicCareers):
    """A página "Trabalhe conosco" da empresa: os formulários abertos."""

    def get(self, request, slug):
        return Response(recruitment.public_company(slug))


class PublicCareersFormView(_PublicCareers):
    parser_classes = [MultiPartParser, FormParser, ObjectJSONParser]

    def get(self, request, token):
        return Response(recruitment.public_form(recruitment.form_from_token(token)))

    def post(self, request, token):
        raw = request.data.get("data")
        try:
            payload = json.loads(raw) if isinstance(raw, str) else (raw if raw is not None else request.data)
        except (ValueError, RecursionError):
            raise BusinessError("Dados inválidos.", code="answer_invalid") from None
        if not isinstance(payload, dict):
            raise BusinessError("Dados inválidos.", code="answer_invalid")
        form = recruitment.form_from_token(token)
        recruitment.submit(token, payload, request.FILES, ip=client_ip(request))
        return Response({"message": form.success_message or recruitment.DEFAULT_SUCCESS}, status=201)
