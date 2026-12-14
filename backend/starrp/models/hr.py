"""RH: gestão de pessoas (funcionários, cargos, setores, salários, encargos) e recrutamento ("Trabalhe conosco").

- CARGO (`JobPosition`) é a função na EMPRESA (Vendedor, Estoquista, Gerente...). Não tem nada a ver com o
  PERFIL DE ACESSO do sistema (`Role`, em models/users.py), que diz o que cada login pode fazer.
- FUNCIONÁRIO (`Employee`): dados pessoais, documentos (números aqui; os arquivos na aba Documentos, a mesma de todo
  cadastro), contrato, salário e dados de pagamento. Pode estar ligado a um usuário do sistema, mas não precisa.
- ENCARGOS E BENEFÍCIOS (`PayrollCharge`): o padrão da empresa (FGTS, provisão de 13º e férias, vale-transporte...),
  em % do salário ou valor fixo, por tipo de contrato. Cada funcionário pode ter os seus a mais (`EmployeePayItem`).
  O custo mensal de cada um (salário + encargos + benefícios) sai de `services/hr.py`.
- RECRUTAMENTO: o formulário (`RecruitmentForm`) é montado na tela, como um Google Forms, e ganha um link público;
  cada envio vira uma CANDIDATURA (`JobApplication`), com os arquivos (currículo) na aba Documentos dela.
- FÉRIAS (`Vacation`) e FALTAS/AFASTAMENTOS (`Absence`): as regras da CLT (período aquisitivo, dias por faltas,
  divisão em partes, abono, vencidas) ficam em `services/leave.py`; o atestado vai na aba Documentos da falta.
Salário, encargos e custo só aparecem para quem tem `hr.view_salaries`.
"""
from django.db import models

from starrp.models.base import MoneyField, StoreModel, TenantModel, alive, optional_store_fk, user_fk


class Department(TenantModel):
    """Setor da empresa (Vendas, Estoque, Administrativo...)."""

    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["account", "name"], condition=alive(), name="uniq_department_name")]

    def __str__(self):
        return self.name


class JobPosition(TenantModel):
    """Cargo da empresa (função de trabalho), com a faixa salarial de referência."""

    name = models.CharField(max_length=120)
    department = models.ForeignKey(Department, null=True, blank=True, related_name="positions", on_delete=models.SET_NULL)
    cbo = models.CharField("CBO", max_length=10, blank=True, help_text="Código Brasileiro de Ocupações (ex.: 5211-10).")
    description = models.TextField("Atribuições", blank=True)
    requirements = models.TextField("Requisitos", blank=True)
    salary_min = MoneyField("Salário mínimo da faixa", null=True, blank=True, default=None)
    salary_max = MoneyField("Salário máximo da faixa", null=True, blank=True, default=None)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["account", "name"], condition=alive(), name="uniq_job_position_name")]

    def __str__(self):
        return self.name


class ContractType(models.TextChoices):
    CLT = "clt", "CLT"
    INTERN = "intern", "Estágio"
    APPRENTICE = "apprentice", "Jovem aprendiz"
    TEMPORARY = "temporary", "Temporário"
    PJ = "pj", "PJ (prestador)"
    FREELANCER = "freelancer", "Autônomo"


class Employee(StoreModel):
    """Funcionário. `store` = a filial onde ele trabalha (o gerente da filial vê só os dela)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Ativo"
        VACATION = "vacation", "Em férias"
        LEAVE = "leave", "Afastado"
        TERMINATED = "terminated", "Desligado"

    class MaritalStatus(models.TextChoices):
        SINGLE = "single", "Solteiro(a)"
        MARRIED = "married", "Casado(a)"
        STABLE_UNION = "union", "União estável"
        DIVORCED = "divorced", "Divorciado(a)"
        WIDOWED = "widowed", "Viúvo(a)"

    number = models.PositiveIntegerField("Matrícula", null=True, blank=True, db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    # ── Dados pessoais ──
    name = models.CharField("Nome completo", max_length=160)
    social_name = models.CharField("Nome social", max_length=160, blank=True)
    cpf = models.CharField("CPF", max_length=14, blank=True, db_index=True)
    rg = models.CharField("RG", max_length=20, blank=True)
    rg_issuer = models.CharField("Órgão emissor do RG", max_length=20, blank=True)
    birth_date = models.DateField("Nascimento", null=True, blank=True)
    marital_status = models.CharField(max_length=10, choices=MaritalStatus.choices, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    zip_code = models.CharField(max_length=9, blank=True)
    street = models.CharField(max_length=160, blank=True)
    address_number = models.CharField("Número", max_length=20, blank=True)
    complement = models.CharField(max_length=80, blank=True)
    district = models.CharField(max_length=80, blank=True)
    city = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=2, blank=True)
    emergency_contact = models.CharField("Contato de emergência", max_length=120, blank=True)
    emergency_phone = models.CharField("Telefone de emergência", max_length=32, blank=True)
    # ── Documentos (os números; os arquivos vão na aba Documentos) ──
    pis = models.CharField("PIS/PASEP/NIS", max_length=20, blank=True)
    ctps_number = models.CharField("Carteira de trabalho (nº)", max_length=20, blank=True)
    ctps_series = models.CharField("Carteira de trabalho (série/UF)", max_length=20, blank=True)
    voter_id = models.CharField("Título de eleitor", max_length=20, blank=True)
    cnh_number = models.CharField("CNH", max_length=20, blank=True)
    cnh_category = models.CharField("Categoria da CNH", max_length=5, blank=True)
    cnh_expires_at = models.DateField("Validade da CNH", null=True, blank=True)
    # ── Contrato ──
    position = models.ForeignKey(JobPosition, null=True, blank=True, related_name="employees", on_delete=models.PROTECT,
                                 verbose_name="Cargo")
    department = models.ForeignKey(Department, null=True, blank=True, related_name="employees", on_delete=models.SET_NULL,
                                   verbose_name="Setor", help_text="Vazio = o setor do cargo.")
    contract_type = models.CharField("Tipo de contrato", max_length=12, choices=ContractType.choices,
                                     default=ContractType.CLT)
    hire_date = models.DateField("Admissão")
    experience_ends_at = models.DateField("Fim da experiência", null=True, blank=True)
    termination_date = models.DateField("Desligamento", null=True, blank=True)
    termination_reason = models.CharField("Motivo do desligamento", max_length=255, blank=True)
    work_schedule = models.CharField("Jornada", max_length=120, blank=True, help_text="Ex.: Seg a sex, 8h às 17h.")
    weekly_hours = models.PositiveSmallIntegerField("Horas por semana", default=44)
    user = user_fk("+", verbose_name="Usuário do sistema", help_text="Se ele também usa o sistema (opcional).")
    notes = models.TextField("Observações", blank=True)
    # ── Remuneração (só com `hr.view_salaries`) ──
    salary = MoneyField("Salário", default=0)
    # ── Pagamento ──
    bank_name = models.CharField("Banco", max_length=80, blank=True)
    bank_agency = models.CharField("Agência", max_length=20, blank=True)
    bank_account = models.CharField("Conta", max_length=30, blank=True)
    pix_key = models.CharField("Chave PIX", max_length=120, blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["account", "status"])]
        constraints = [
            models.UniqueConstraint(fields=["account", "cpf"], condition=alive() & ~models.Q(cpf=""),
                                    name="uniq_employee_cpf"),
        ]

    def __str__(self):
        return self.social_name or self.name


class PayItemKind(models.TextChoices):
    CHARGE = "charge", "Encargo"
    BENEFIT = "benefit", "Benefício"


class PayItemCalc(models.TextChoices):
    PERCENT = "percent", "% do salário"
    FIXED = "fixed", "Valor fixo por mês"


class PayrollCharge(TenantModel):
    """Encargo ou benefício PADRÃO da empresa: vale para todo funcionário dos tipos de contrato marcados."""

    name = models.CharField(max_length=120)
    kind = models.CharField("Tipo", max_length=10, choices=PayItemKind.choices, default=PayItemKind.CHARGE)
    calc = models.CharField("Cálculo", max_length=10, choices=PayItemCalc.choices, default=PayItemCalc.PERCENT)
    value = models.DecimalField("Valor", max_digits=14, decimal_places=2, default=0,
                                help_text="Em % do salário ou em R$ por mês, conforme o cálculo.")
    contract_types = models.JSONField("Tipos de contrato", default=list, blank=True,
                                      help_text="Vazio = todos os tipos de contrato.")
    description = models.CharField(max_length=255, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "name"]

    def __str__(self):
        return self.name


class EmployeePayItem(TenantModel):
    """Benefício, adicional ou encargo só deste funcionário (vale-transporte, plano de saúde, insalubridade...)."""

    store_lookup = "employee__store"

    employee = models.ForeignKey(Employee, related_name="pay_items", on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=PayItemKind.choices, default=PayItemKind.BENEFIT)
    calc = models.CharField(max_length=10, choices=PayItemCalc.choices, default=PayItemCalc.FIXED)
    value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    position = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return self.name


class RecruitmentForm(TenantModel):
    """Formulário de recrutamento: montado na tela (`questions`) e respondido pelo link público, sem login."""

    store_lookup = "store"
    store_shared_when_null = True

    store = optional_store_fk("+")
    title = models.CharField("Título", max_length=160)
    # Topo da página do candidato: título, subtítulo, imagem de capa e o logo da empresa (editados no montador).
    subtitle = models.CharField("Subtítulo", max_length=300, blank=True)
    cover = models.ForeignKey("starrp.Image", null=True, blank=True, related_name="+", on_delete=models.SET_NULL,
                              verbose_name="Imagem de capa")
    show_logo = models.BooleanField("Mostrar o logo da empresa", default=True)
    position = models.ForeignKey(JobPosition, null=True, blank=True, related_name="recruitment_forms",
                                 on_delete=models.SET_NULL, verbose_name="Cargo")
    description = models.TextField("Sobre a vaga", blank=True)
    # As perguntas e os blocos de conteúdo (título, parágrafo, aviso, imagem...), na ordem da página:
    # [{id, type, label, ...}] — validados em services/recruitment.py.
    questions = models.JSONField(default=list, blank=True)
    is_open = models.BooleanField("Recebendo candidaturas", default=True)
    closes_at = models.DateField("Recebe até", null=True, blank=True)
    success_message = models.CharField("Mensagem depois do envio", max_length=500, blank=True)
    token = models.CharField(max_length=64, unique=True, editable=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class JobApplication(TenantModel):
    """Uma candidatura enviada pelo link público. Os arquivos ficam na aba Documentos dela."""

    class Status(models.TextChoices):
        NEW = "new", "Nova"
        REVIEW = "review", "Em análise"
        INTERVIEW = "interview", "Entrevista"
        APPROVED = "approved", "Aprovada"
        REJECTED = "rejected", "Reprovada"
        HIRED = "hired", "Contratada"

    store_lookup = "form__store"
    store_shared_when_null = True

    form = models.ForeignKey(RecruitmentForm, related_name="applications", on_delete=models.PROTECT)
    name = models.CharField(max_length=160)
    email = models.EmailField()
    phone = models.CharField(max_length=32, blank=True)
    # CPF (só dígitos): obrigatório no envio; uma candidatura por CPF em cada formulário. Vazio nas antigas.
    cpf = models.CharField("CPF", max_length=11, blank=True, db_index=True)
    # [{id, label, type, value}] — a pergunta vai junto: mudar o formulário depois não muda o que foi respondido.
    answers = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW, db_index=True)
    notes = models.TextField("Anotações do RH", blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    employee = models.ForeignKey(Employee, null=True, blank=True, related_name="+", on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["account", "status", "created_at"])]
        constraints = [
            models.UniqueConstraint(fields=["form", "cpf"], condition=alive() & ~models.Q(cpf=""),
                                    name="uniq_application_form_cpf"),
        ]

    def __str__(self):
        return f"{self.name} — {self.form}"


class Vacation(TenantModel):
    """Férias de um funcionário: uma PARTE (as férias de um período podem ser divididas em até 3).

    `period_start` é o início do período aquisitivo que estas férias consomem: o servidor escolhe (o mais antigo com
    saldo, completo até o início das férias). `end_date` = início + dias - 1. Regras em `services/leave.py`.
    """

    store_lookup = "employee__store"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Programada"
        CANCELED = "canceled", "Cancelada"

    employee = models.ForeignKey(Employee, related_name="vacations", on_delete=models.PROTECT)
    period_start = models.DateField(help_text="Início do período aquisitivo (preenchido pelo sistema).")
    start_date = models.DateField()
    end_date = models.DateField(help_text="Último dia de férias (início + dias - 1).")
    days = models.PositiveSmallIntegerField(default=30, help_text="Dias de descanso desta parte (de 5 a 30).")
    sold_days = models.PositiveSmallIntegerField(default=0, help_text="Abono pecuniário: dias vendidos (até 1/3).")
    advance_13th = models.BooleanField(default=False, help_text="Adiantar a 1ª parcela do 13º junto com as férias.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-start_date"]
        indexes = [models.Index(fields=["account", "employee", "period_start"])]

    def __str__(self):
        return f"Férias de {self.employee} ({self.start_date:%d/%m/%Y})"


class Absence(TenantModel):
    """Falta, atraso, atestado, licença ou afastamento. O atestado vai na aba Documentos (sem CID: dado de saúde)."""

    store_lookup = "employee__store"

    class Kind(models.TextChoices):
        UNJUSTIFIED = "unjustified", "Falta injustificada"
        JUSTIFIED = "justified", "Falta abonada"
        MEDICAL = "medical", "Atestado médico"
        LATE = "late", "Atraso ou saída antecipada"
        LEAVE = "leave", "Licença (maternidade, paternidade, casamento, luto...)"
        INSS = "inss", "Afastamento pelo INSS"
        SUSPENSION = "suspension", "Suspensão"

    employee = models.ForeignKey(Employee, related_name="absences", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    start_date = models.DateField()
    end_date = models.DateField(help_text="Último dia (o mesmo do início quando é um dia só).")
    hours = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                help_text="Atraso ou saída antecipada: quantas horas.")
    reason = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-start_date"]
        indexes = [models.Index(fields=["account", "employee", "start_date"])]

    def __str__(self):
        return f"{self.get_kind_display()} — {self.employee} ({self.start_date:%d/%m/%Y})"

    @property
    def days(self):
        return (self.end_date - self.start_date).days + 1
