/**
 * RH — gestão de pessoas (módulo `hr`).
 *
 * - CARGO aqui é a função na EMPRESA (Vendedor, Estoquista...). O que cada login pode fazer no sistema é o PERFIL DE
 *   ACESSO (Configurações → Perfis de acesso): são coisas diferentes.
 * - Funcionário: dados pessoais, documentos (os números aqui; os arquivos na aba Documentos), contrato, salário,
 *   benefícios e o custo do mês. Salário e custo só para quem tem "ver salários" (`hr.view_salaries`).
 * - Encargos e benefícios: o padrão da empresa (FGTS, provisões de 13º e férias...), por tipo de contrato.
 * - Férias e faltas (CLT): férias por período aquisitivo (saldo, partes, abono, prazo; vencida = em dobro) e faltas,
 *   atrasos, atestados, licenças e afastamentos. A situação do funcionário (Em férias / Afastado) acompanha sozinha.
 *   A regra é do backend (`services/leave.py`); a tela mostra o saldo e avisa antes.
 * - Recrutamento: o formulário montado como um Google Forms, com link público ("Trabalhe conosco"); cada envio vira
 *   uma candidatura, que o RH analisa e, aprovada, contrata (vira funcionário já com o currículo).
 */
import { defineAsyncComponent } from "vue";

import { hrApi } from "@/api/hr";

import { type ColumnDef, choices, defineResource, UFS, yesNo } from "./types";

const EmployeeCostPanel = defineAsyncComponent(() => import("@/components/hr/EmployeeCostPanel.vue"));
const RecruitmentFormPanel = defineAsyncComponent(() => import("@/components/hr/RecruitmentFormPanel.vue"));
const ApplicationPanel = defineAsyncComponent(() => import("@/components/hr/ApplicationPanel.vue"));
const EmployeeLeaveView = defineAsyncComponent(() => import("@/components/hr/EmployeeLeaveView.vue"));

const SALARIES = "hr.view_salaries";

export const employeeStatus = choices({ active: "Ativo", vacation: "Em férias", leave: "Afastado", terminated: "Desligado" });
const statusTones = { active: "success", vacation: "info", leave: "warning", terminated: "neutral" } as const;
export const contractType = choices({
  clt: "CLT", intern: "Estágio", apprentice: "Jovem aprendiz", temporary: "Temporário", pj: "PJ (prestador)",
  freelancer: "Autônomo",
});
const maritalStatus = choices({
  single: "Solteiro(a)", married: "Casado(a)", union: "União estável", divorced: "Divorciado(a)", widowed: "Viúvo(a)",
});
export const payItemKind = choices({ charge: "Encargo", benefit: "Benefício" });
export const payItemCalc = choices({ percent: "% do salário", fixed: "Valor fixo por mês" });
export const applicationStatus = choices({
  new: "Nova", review: "Em análise", interview: "Entrevista", approved: "Aprovada", rejected: "Reprovada", hired: "Contratada",
});
const applicationTones = { new: "info", review: "brand", interview: "warning", approved: "success", rejected: "neutral",
                           hired: "success" } as const;

const positionRelation = { endpoint: "/hr/positions/", params: { is_active: "true" } };
const departmentRelation = { endpoint: "/hr/departments/", params: { is_active: "true" } };

export const employees = defineResource({
  name: "funcionarios",
  title: "Funcionários",
  singular: "funcionário",
  endpoint: "/hr/employees/",
  permission: "hr",
  module: "hr",
  storePicker: true,
  icon: "pi pi-id-card",
  group: "RH",
  searchable: true,
  ordering: "name",
  columns: [
    { key: "number", label: "Matrícula", width: "90px" },
    { key: "name", label: "Nome", title: true },
    { key: "position_name", label: "Cargo", sortable: false },
    { key: "department_name", label: "Setor", sortable: false },
    { key: "store_name", label: "Filial", sortable: false },
    { key: "contract_type", label: "Contrato", type: "tag", map: contractType.map },
    { key: "hire_date", label: "Admissão", type: "date" },
    { key: "status", label: "Situação", type: "tag", map: employeeStatus.map, tones: statusTones },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: employeeStatus.options },
    { name: "contract_type", label: "Contrato", type: "select", options: contractType.options },
    { name: "position", label: "Cargo", type: "relation", relation: { endpoint: "/hr/positions/" } },
    { name: "department", label: "Setor", type: "relation", relation: { endpoint: "/hr/departments/" } },
    { name: "hire_date", label: "Admissão", type: "daterange" },
  ],
  sections: {
    "Dados pessoais": { icon: "pi pi-user", description: "Quem é. Fotos dos documentos (RG, CPF, comprovante de residência, "
      + "carteira de trabalho, ASO, contrato) vão na aba Documentos." },
    Documentos: { icon: "pi pi-id-card", description: "Os números dos documentos. CNH com validade: o relatório do quadro "
      + "avisa antes de vencer." },
    Endereço: { icon: "pi pi-map-marker", description: "Digite o CEP: o resto se preenche." },
    Contrato: { icon: "pi pi-briefcase", description: "Cargo, setor e o vínculo. Preencher o desligamento muda a situação "
      + "para Desligado." },
    Remuneração: { icon: "pi pi-wallet", description: "Salário e o que é só dele (vale-transporte, plano de saúde...). "
      + "FGTS e provisões entram sozinhos, pelo tipo de contrato (RH → Encargos e benefícios)." },
    Pagamento: { icon: "pi pi-building-columns", description: "Onde ele recebe." },
  },
  fields: [
    { name: "name", label: "Nome completo", type: "text", required: true, section: "Dados pessoais", span: 4 },
    { name: "social_name", label: "Nome social", type: "text", section: "Dados pessoais", span: 2 },
    { name: "cpf", label: "CPF", type: "text", mask: "999.999.999-99", section: "Dados pessoais", span: 2 },
    { name: "birth_date", label: "Nascimento", type: "date", section: "Dados pessoais", span: 2 },
    { name: "marital_status", label: "Estado civil", type: "select", options: maritalStatus.options, section: "Dados pessoais",
      span: 2 },
    { name: "email", label: "E-mail", type: "email", section: "Dados pessoais", span: 2 },
    { name: "phone", label: "Telefone", type: "phone", section: "Dados pessoais", span: 2 },
    { name: "emergency_contact", label: "Contato de emergência", type: "text", section: "Dados pessoais", span: 2,
      placeholder: "Nome e parentesco" },
    { name: "emergency_phone", label: "Telefone de emergência", type: "phone", section: "Dados pessoais", span: 2 },
    { name: "rg", label: "RG", type: "text", section: "Documentos", span: 2 },
    { name: "rg_issuer", label: "Órgão emissor", type: "text", section: "Documentos", span: 2, placeholder: "SSP/RJ" },
    { name: "pis", label: "PIS/PASEP/NIS", type: "text", section: "Documentos", span: 2 },
    { name: "ctps_number", label: "Carteira de trabalho (nº)", type: "text", section: "Documentos", span: 2,
      hint: "Na carteira digital, o nº é o CPF." },
    { name: "ctps_series", label: "Série / UF", type: "text", section: "Documentos", span: 2 },
    { name: "voter_id", label: "Título de eleitor", type: "text", section: "Documentos", span: 2 },
    { name: "cnh_number", label: "CNH", type: "text", section: "Documentos", span: 2 },
    { name: "cnh_category", label: "Categoria da CNH", type: "text", section: "Documentos", span: 2, placeholder: "AB" },
    { name: "cnh_expires_at", label: "Validade da CNH", type: "date", section: "Documentos", span: 2 },
    { name: "zip_code", label: "CEP", type: "cep", section: "Endereço", span: 2 },
    { name: "street", label: "Logradouro", type: "text", section: "Endereço", span: 4 },
    { name: "address_number", label: "Número", type: "text", section: "Endereço", span: 1 },
    { name: "complement", label: "Complemento", type: "text", section: "Endereço", span: 2 },
    { name: "district", label: "Bairro", type: "text", section: "Endereço", span: 3 },
    { name: "city", label: "Cidade", type: "text", section: "Endereço", span: 4 },
    { name: "state", label: "UF", type: "select", options: UFS, section: "Endereço", span: 2 },
    { name: "position", label: "Cargo", type: "relation", relation: positionRelation, creatable: true, section: "Contrato", span: 3 },
    { name: "department", label: "Setor", type: "relation", relation: departmentRelation, creatable: true, section: "Contrato",
      span: 3, hint: "Vazio = o setor do cargo." },
    { name: "contract_type", label: "Tipo de contrato", type: "select", options: contractType.options, default: "clt",
      required: true, section: "Contrato", span: 2 },
    { name: "hire_date", label: "Admissão", type: "date", required: true, section: "Contrato", span: 2 },
    { name: "experience_ends_at", label: "Fim da experiência", type: "date", section: "Contrato", span: 2,
      hint: "Contrato de experiência (até 90 dias)." },
    { name: "work_schedule", label: "Jornada", type: "text", section: "Contrato", span: 4, placeholder: "Seg a sex, 8h às 17h" },
    { name: "weekly_hours", label: "Horas por semana", type: "number", default: 44, max: 60, section: "Contrato", span: 2 },
    { name: "status", label: "Situação", type: "select", options: employeeStatus.options, default: "active", section: "Contrato",
      span: 2 },
    { name: "termination_date", label: "Desligamento", type: "date", section: "Contrato", span: 2 },
    { name: "termination_reason", label: "Motivo do desligamento", type: "text", section: "Contrato", span: 2,
      visible: (v) => Boolean(v.termination_date) },
    { name: "user", label: "Usuário do sistema", type: "relation", section: "Contrato", span: 3, permission: "users.view",
      relation: { endpoint: "/users/", valueKey: "user_id", labelKey: "full_name", params: { is_active: "true" } },
      hint: "Se ele também entra no sistema. O que pode fazer lá é o perfil de acesso do usuário." },
    { name: "notes", label: "Observações", type: "textarea", section: "Contrato", full: true },
    { name: "salary", label: "Salário", type: "money", section: "Remuneração", span: 2, permission: SALARIES },
    { name: "pay_items", label: "Benefícios e encargos só dele", type: "pay-items", default: [], section: "Remuneração",
      permission: SALARIES },
    { name: "bank_name", label: "Banco", type: "text", section: "Pagamento", span: 2 },
    { name: "bank_agency", label: "Agência", type: "text", section: "Pagamento", span: 1 },
    { name: "bank_account", label: "Conta", type: "text", section: "Pagamento", span: 2 },
    { name: "pix_key", label: "Chave PIX", type: "text", section: "Pagamento", span: 3 },
  ],
  summary: EmployeeCostPanel,
  views: [
    { name: "ferias-e-faltas", label: "Férias e faltas", icon: "pi pi-sun", component: EmployeeLeaveView,
      description: "O saldo de férias de cada período aquisitivo, o que vence, e as faltas e afastamentos." },
    { name: "eventos", label: "Eventos", icon: "pi pi-calendar",
      description: "Exames, treinamentos, entrevistas e outros eventos do RH ligados a ele (os que você criou ou em que foi marcado).",
      list: { endpoint: "/agenda/events/", params: (id) => ({ employee: id }), ordering: "-start_at", searchable: false,
              columns: [{ key: "start_at", label: "Quando", type: "datetime" }, { key: "title", label: "Evento", title: true },
                        { key: "category_label", label: "Tipo", sortable: false },
                        { key: "owner_name", label: "Criado por", sortable: false }],
              rowLink: (row) => `/cadastros/eventos/${row.id}` } },
  ],
});

/** CARGO da empresa: a função de trabalho. Não confundir com o perfil de acesso do sistema. */
export const jobPositions = defineResource({
  name: "cargos",
  title: "Cargos",
  singular: "cargo",
  endpoint: "/hr/positions/",
  permission: "hr",
  module: "hr",
  icon: "pi pi-briefcase",
  group: "RH",
  searchable: true,
  ordering: "name",
  columns: [
    { key: "name", label: "Cargo", title: true },
    { key: "department_name", label: "Setor", sortable: false },
    { key: "cbo", label: "CBO" },
    { key: "employee_count", label: "Funcionários", sortable: false },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  filters: [
    { name: "department", label: "Setor", type: "relation", relation: { endpoint: "/hr/departments/" } },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  sections: {
    Cargo: { icon: "pi pi-briefcase", description: "A função na empresa (Vendedor, Estoquista, Gerente...). O que a pessoa "
      + "pode fazer no SISTEMA é outra coisa: o perfil de acesso do usuário." },
    "Faixa salarial": { icon: "pi pi-wallet", description: "Referência para contratar e reajustar. Ao contratar pela "
      + "candidatura, o salário começa no mínimo da faixa." },
  },
  fields: [
    { name: "name", label: "Nome do cargo", type: "text", required: true, section: "Cargo", span: 3,
      placeholder: "Ex.: Vendedor(a)" },
    { name: "department", label: "Setor", type: "relation", relation: departmentRelation, creatable: true, section: "Cargo", span: 2 },
    { name: "cbo", label: "CBO", type: "text", section: "Cargo", span: 1, placeholder: "5211-10",
      hint: "Código Brasileiro de Ocupações (vai na carteira)." },
    { name: "description", label: "Atribuições", type: "textarea", section: "Cargo", span: 3, rows: 4 },
    { name: "requirements", label: "Requisitos", type: "textarea", section: "Cargo", span: 3, rows: 4 },
    { name: "is_active", label: "Ativo", type: "boolean", default: true, section: "Cargo" },
    { name: "salary_min", label: "Salário inicial (mínimo)", type: "money", section: "Faixa salarial", permission: SALARIES },
    { name: "salary_max", label: "Salário máximo", type: "money", section: "Faixa salarial", permission: SALARIES },
  ],
});

export const departments = defineResource({
  name: "setores",
  title: "Setores",
  singular: "setor",
  endpoint: "/hr/departments/",
  permission: "hr",
  module: "hr",
  icon: "pi pi-sitemap",
  group: "RH",
  searchable: true,
  ordering: "name",
  columns: [
    { key: "name", label: "Setor", title: true },
    { key: "description", label: "Descrição", sortable: false },
    { key: "employee_count", label: "Funcionários", sortable: false },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  filters: [{ name: "is_active", label: "Ativo", type: "boolean", options: yesNo }],
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, placeholder: "Ex.: Vendas, Estoque, Administrativo" },
    { name: "description", label: "Descrição", type: "text" },
    { name: "is_active", label: "Ativo", type: "boolean", default: true },
  ],
});

/** Encargos e benefícios PADRÃO da empresa: entram sozinhos no custo de quem tem o tipo de contrato marcado. */
export const payrollCharges = defineResource({
  name: "encargos-e-beneficios",
  title: "Encargos e benefícios",
  singular: "encargo ou benefício",
  endpoint: "/hr/charges/",
  permission: "hr",
  requires: SALARIES,
  module: "hr",
  icon: "pi pi-percentage",
  group: "RH",
  searchable: true,
  ordering: "position",
  columns: [
    { key: "name", label: "Nome", title: true },
    { key: "kind", label: "Tipo", type: "tag", map: payItemKind.map, tones: { charge: "warning", benefit: "info" } },
    { key: "calc", label: "Cálculo", type: "tag", map: payItemCalc.map },
    { key: "value", label: "Valor" },
    { key: "description", label: "Quando usar", sortable: false, width: "320px" },
    { key: "is_active", label: "Ligado", type: "boolean" },
  ],
  filters: [
    { name: "kind", label: "Tipo", type: "select", options: payItemKind.options },
    { name: "is_active", label: "Ligado", type: "boolean", options: yesNo },
  ],
  sections: {
    "Encargo ou benefício": { icon: "pi pi-percentage", description: "Vale para todo funcionário com o tipo de contrato "
      + "marcado. Simples Nacional: INSS patronal, RAT e terceiros já estão no DAS — deixe desligados." },
  },
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, section: "Encargo ou benefício", span: 3 },
    { name: "kind", label: "Tipo", type: "segmented", options: payItemKind.options, default: "charge",
      section: "Encargo ou benefício", span: 3 },
    { name: "calc", label: "Cálculo", type: "segmented", options: payItemCalc.options, default: "percent",
      section: "Encargo ou benefício", span: 3 },
    { name: "value", label: "Porcentagem do salário", type: "percent", section: "Encargo ou benefício", span: 3,
      visible: (v) => v.calc !== "fixed" },
    { name: "value", label: "Valor por mês", type: "money", section: "Encargo ou benefício", span: 3,
      visible: (v) => v.calc === "fixed" },
    { name: "contract_types", label: "Tipos de contrato", type: "multiselect", options: contractType.options,
      default: ["clt", "apprentice", "temporary"], section: "Encargo ou benefício", full: true, hint: "Vazio = todos." },
    { name: "description", label: "Quando usar", type: "text", section: "Encargo ou benefício", full: true },
    { name: "position", label: "Ordem", type: "number", default: 0, section: "Encargo ou benefício", span: 1 },
    { name: "is_active", label: "Ligado", type: "boolean", default: true, section: "Encargo ou benefício", span: 2 },
  ],
});

export const recruitmentForms = defineResource({
  name: "formularios-de-recrutamento",
  title: "Trabalhe conosco",
  singular: "formulário de recrutamento",
  endpoint: "/hr/recruitment-forms/",
  permission: "hr",
  module: "hr",
  icon: "pi pi-megaphone",
  group: "RH",
  searchable: true,
  columns: [
    { key: "title", label: "Formulário", title: true },
    { key: "position_name", label: "Cargo", sortable: false },
    { key: "store_name", label: "Filial", sortable: false },
    { key: "application_count", label: "Candidaturas", sortable: false },
    { key: "new_count", label: "Novas", sortable: false },
    { key: "accepting", label: "Recebendo", type: "boolean", sortable: false },
    { key: "closes_at", label: "Recebe até", type: "date" },
  ],
  filters: [
    { name: "is_open", label: "Aberto", type: "boolean", options: yesNo },
    { name: "position", label: "Cargo", type: "relation", relation: { endpoint: "/hr/positions/" } },
  ],
  // Novo formulário em 3 etapas (a vaga → o texto para o candidato → as perguntas), com rascunho automático.
  wizard: { finish: "Salvar formulário" },
  sections: {
    Vaga: { icon: "pi pi-megaphone", description: "Qual é a vaga e até quando recebe candidaturas." },
    Apresentação: { icon: "pi pi-align-left", description: "O que o candidato lê antes de responder e a mensagem que "
      + "aparece depois que ele envia." },
    Perguntas: { icon: "pi pi-list", description: "Arraste os tipos de pergunta para o formulário e edite no próprio "
      + "lugar: é exatamente o que o candidato vai ver. Depois de salvar, mande o link (site, WhatsApp, Instagram)." },
  },
  fields: [
    { name: "title", label: "Título", type: "text", required: true, section: "Vaga", span: 4,
      placeholder: "Ex.: Vendedor(a) — Loja Centro" },
    { name: "position", label: "Cargo", type: "relation", relation: positionRelation, creatable: true, section: "Vaga", span: 2 },
    { name: "store", label: "Filial", type: "relation", relation: { endpoint: "/stores/" }, section: "Vaga", span: 2,
      hint: "Vazio = todas. Na contratação, o funcionário entra nesta filial." },
    { name: "closes_at", label: "Recebe até", type: "date", section: "Vaga", span: 2, hint: "Vazio = sem data para fechar." },
    { name: "is_open", label: "Recebendo candidaturas", type: "boolean", default: true, section: "Vaga", span: 2 },
    { name: "description", label: "Sobre a vaga", type: "textarea", section: "Apresentação", full: true, rows: 7,
      placeholder: "Atividades, horário, benefícios, requisitos…" },
    { name: "success_message", label: "Mensagem depois do envio", type: "text", section: "Apresentação", full: true,
      placeholder: "Recebemos a sua candidatura. Obrigado!",
      hint: "Aparece na página de confirmação, para onde o candidato vai depois de enviar." },
    // O topo da página do candidato (subtítulo, capa e logo) se edita no próprio montador, na etapa Perguntas.
    { name: "subtitle", label: "Subtítulo", type: "text", section: "Perguntas", visible: () => false },
    { name: "cover", label: "Imagem de capa", type: "text", section: "Perguntas", visible: () => false },
    { name: "show_logo", label: "Mostrar o logo", type: "boolean", default: true, section: "Perguntas", visible: () => false },
    { name: "questions", label: "Perguntas", type: "form-builder", default: [], full: true, section: "Perguntas" },
  ],
  summary: RecruitmentFormPanel,
  formActions: [
    { label: "Gerar link novo", icon: "pi pi-refresh", severity: "secondary", permission: "hr.update",
      confirm: "Trocar o link? O link atual para de funcionar (use quando ele foi parar onde não devia).",
      success: "Link novo gerado.", run: ({ id }) => hrApi.newLink(id) },
  ],
});

export const jobApplications = defineResource({
  name: "candidaturas",
  title: "Candidaturas",
  singular: "candidatura",
  feminine: true,
  endpoint: "/hr/applications/",
  permission: "hr",
  module: "hr",
  creatable: false,
  icon: "pi pi-inbox",
  group: "RH",
  searchable: true,
  columns: [
    { key: "created_at", label: "Recebida", type: "datetime" },
    { key: "name", label: "Candidato", title: true },
    { key: "cpf_text", label: "CPF", sortable: false },
    { key: "form_title", label: "Formulário", sortable: false },
    { key: "email", label: "E-mail" },
    { key: "phone", label: "Telefone" },
    { key: "status", label: "Situação", type: "tag", map: applicationStatus.map, tones: applicationTones },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: applicationStatus.options },
    { name: "form", label: "Formulário", type: "relation", relation: { endpoint: "/hr/recruitment-forms/", labelKey: "title" } },
  ],
  sections: {
    Análise: { icon: "pi pi-check-square", description: "Mova a situação conforme o processo e anote o que importa. "
      + "O currículo e os arquivos estão na aba Documentos." },
  },
  fields: [
    { name: "status", label: "Situação", type: "select", section: "Análise", span: 2,
      options: applicationStatus.options.filter((o) => o.value !== "hired") },
    { name: "notes", label: "Anotações do RH", type: "textarea", section: "Análise", full: true, rows: 5,
      placeholder: "Entrevista, impressões, pretensão salarial…" },
  ],
  lockedWhen: (v) => v.status === "hired",
  summary: ApplicationPanel,
  formActions: [
    { label: "Contratar", icon: "pi pi-user-plus", severity: "success", permission: "hr.create",
      visible: (v) => v.status !== "hired",
      confirm: "Contratar? Ele vira funcionário com nome, contato, cargo e o currículo; complete o cadastro em seguida.",
      success: "Contratado. Abra o funcionário pelo link no painel e complete o cadastro (CPF, salário, documentos).",
      run: ({ id }) => hrApi.hire(id) },
  ],
});

// ── Férias e faltas ──────────────────────────────────────────────────────────────────────────────────────────────

/** Funcionário que pode ter férias/faltas lançadas: quem está na empresa (desligado fica de fora da escolha). */
const staffRelation = { endpoint: "/hr/employees/", params: { status__in: "active,vacation,leave" } };
const vacationStatus = choices({ scheduled: "Programada", canceled: "Cancelada" });
const situationTones = { Programada: "info", "Em férias": "brand", Concluída: "success", Cancelada: "neutral" } as const;
export const absenceKind = choices({
  unjustified: "Falta injustificada", justified: "Falta abonada", medical: "Atestado médico",
  late: "Atraso ou saída antecipada", leave: "Licença (maternidade, paternidade, casamento, luto...)",
  inss: "Afastamento pelo INSS", suspension: "Suspensão",
});
const absenceTones = { unjustified: "danger", justified: "neutral", medical: "info", late: "warning", leave: "brand",
                       inss: "warning", suspension: "danger" } as const;

export const vacationColumns: ColumnDef[] = [
  { key: "start_date", label: "Início", type: "date" },
  { key: "end_date", label: "Último dia", type: "date" },
  { key: "employee_name", label: "Funcionário", title: true, sortable: false },
  { key: "days", label: "Dias" },
  { key: "sold_days", label: "Vendidos" },
  { key: "return_date", label: "Volta", type: "date", sortable: false },
  { key: "situation", label: "Situação", type: "tag", tones: situationTones, sortable: false },
];

export const absenceColumns: ColumnDef[] = [
  { key: "start_date", label: "Início", type: "date" },
  { key: "end_date", label: "Fim", type: "date", sortable: false },
  { key: "employee_name", label: "Funcionário", title: true, sortable: false },
  { key: "kind", label: "Tipo", type: "tag", map: absenceKind.map, tones: absenceTones },
  { key: "days", label: "Dias", sortable: false },
  { key: "hours", label: "Horas", sortable: false },
  { key: "discounts", label: "Desconta", type: "boolean", sortable: false },
  { key: "reason", label: "Motivo", sortable: false },
];

export const vacations = defineResource({
  name: "ferias",
  title: "Férias",
  singular: "período de férias",
  endpoint: "/hr/vacations/",
  permission: "hr",
  module: "hr",
  icon: "pi pi-sun",
  group: "RH",
  searchable: true,
  ordering: "-start_date",
  columns: vacationColumns,
  filters: [
    { name: "employee", label: "Funcionário", type: "relation", relation: { endpoint: "/hr/employees/" } },
    { name: "status", label: "Situação", type: "select", options: vacationStatus.options },
    { name: "start_date", label: "Início", type: "daterange" },
  ],
  sections: {
    Férias: { icon: "pi pi-sun", description: "Escolha o funcionário: o saldo de cada período aparece embaixo. As férias "
      + "saem do período mais antigo com saldo (vencido = a empresa paga em dobro). Até 3 partes: uma com 14 dias ou "
      + "mais, nenhuma com menos de 5. Não começam na sexta nem no sábado." },
  },
  fields: [
    { name: "employee", label: "Funcionário", type: "relation", relation: staffRelation, required: true, section: "Férias",
      span: 4 },
    { name: "status", label: "Situação", type: "select", options: vacationStatus.options, default: "scheduled",
      section: "Férias", span: 2, visible: (v) => Boolean(v.id), hint: "Cancelada devolve os dias ao saldo." },
    { name: "start_date", label: "Início", type: "date", required: true, section: "Férias", span: 2 },
    { name: "days", label: "Dias de férias", type: "number", unit: "dias", default: 30, min: 5, max: 30, required: true,
      section: "Férias", span: 2 },
    { name: "sold_days", label: "Dias vendidos (abono)", type: "number", unit: "dias", default: 0, max: 10, section: "Férias",
      span: 2, hint: "Até 1/3 do direito (10 de 30). O funcionário pede até 15 dias antes do fim do período." },
    { name: "advance_13th", label: "Adiantar a 1ª parcela do 13º", type: "boolean", default: false, section: "Férias", span: 3 },
    { name: "leave_balance", label: "Saldo de férias", type: "leave-balance", section: "Férias", full: true },
    { name: "notes", label: "Observações", type: "textarea", section: "Férias", full: true,
      placeholder: "Aviso de férias entregue em…, recibo assinado…" },
  ],
});

export const absences = defineResource({
  name: "faltas-e-afastamentos",
  title: "Faltas e afastamentos",
  singular: "registro de falta",
  endpoint: "/hr/absences/",
  permission: "hr",
  module: "hr",
  icon: "pi pi-calendar-times",
  group: "RH",
  searchable: true,
  ordering: "-start_date",
  columns: absenceColumns,
  filters: [
    { name: "employee", label: "Funcionário", type: "relation", relation: { endpoint: "/hr/employees/" } },
    { name: "kind", label: "Tipo", type: "select", options: absenceKind.options },
    { name: "start_date", label: "Início", type: "daterange" },
  ],
  sections: {
    Ocorrência: { icon: "pi pi-calendar-times", description: "Falta injustificada, atraso e suspensão descontam do salário; "
      + "faltas injustificadas também reduzem as férias. Licença, INSS e atestado de 3 dias ou mais deixam o funcionário "
      + "\"Afastado\" nas datas. O atestado vai na aba Documentos, depois de salvar — sem o CID (dado de saúde)." },
  },
  fields: [
    { name: "employee", label: "Funcionário", type: "relation", relation: staffRelation, required: true, section: "Ocorrência",
      span: 3 },
    { name: "kind", label: "Tipo", type: "select", options: absenceKind.options, required: true, section: "Ocorrência", span: 3 },
    { name: "start_date", label: "Dia", type: "date", required: true, section: "Ocorrência", span: 2,
      visible: (v) => v.kind === "late" },
    { name: "start_date", label: "Início", type: "date", required: true, section: "Ocorrência", span: 2,
      visible: (v) => v.kind !== "late" },
    { name: "end_date", label: "Último dia", type: "date", section: "Ocorrência", span: 2, hint: "Vazio = um dia só.",
      visible: (v) => v.kind !== "late" },
    { name: "hours", label: "Horas", type: "measure", unit: "h", max: 24, section: "Ocorrência", span: 2,
      visible: (v) => v.kind === "late", hint: "0,5 = meia hora." },
    { name: "reason", label: "Motivo", type: "text", section: "Ocorrência", full: true,
      placeholder: "Ex.: consulta médica, ônibus quebrou, licença-paternidade…" },
    { name: "notes", label: "Observações", type: "textarea", section: "Ocorrência", full: true },
  ],
});

// ── Eventos (agenda) ─────────────────────────────────────────────────────────────────────────────────────────

const eventCategory = choices({
  hr: "RH", training: "Treinamento", interview: "Entrevista", meeting: "Reunião", appointment: "Compromisso",
  deadline: "Prazo", day_off: "Folga ou feriado",
});
const eventTones = { hr: "info", training: "warning", interview: "brand", meeting: "brand", appointment: "neutral",
                     deadline: "danger", day_off: "success" } as const;

/**
 * Eventos da AGENDA (a mesma do ícone de calendário), com a lista no RH: exames, treinamentos, entrevistas, folgas,
 * marcando quem deve ser avisado. A agenda é do sistema todo (sem módulo); aqui é o jeito do RH lançar e consultar.
 * Cada evento só aparece para quem criou e para quem foi marcado.
 */
export const hrEvents = defineResource({
  name: "eventos",
  title: "Eventos e avisos",
  singular: "evento",
  endpoint: "/agenda/events/",
  permission: "hr",
  module: "hr",
  icon: "pi pi-calendar",
  group: "RH",
  searchable: true,
  ordering: "-start_at",
  columns: [
    { key: "start_at", label: "Quando", type: "datetime" },
    { key: "title", label: "Evento", title: true },
    { key: "category", label: "Tipo", type: "tag", map: eventCategory.map, tones: eventTones },
    { key: "employee_name", label: "Funcionário", sortable: false },
    { key: "owner_name", label: "Criado por", sortable: false },
    { key: "location", label: "Local", sortable: false },
  ],
  filters: [
    { name: "category", label: "Tipo", type: "select", options: eventCategory.options },
    { name: "employee", label: "Funcionário", type: "relation", relation: { endpoint: "/hr/employees/" } },
  ],
  sections: {
    Evento: { icon: "pi pi-calendar", description: "Aparece na agenda (ícone de calendário na barra) de quem você marcar "
      + "em \"Avisar\": eles recebem a notificação na hora e o lembrete antes do início. Só você e eles veem o evento." },
  },
  fields: [
    { name: "title", label: "Título", type: "text", required: true, section: "Evento", span: 4,
      placeholder: "Ex.: Exame periódico, Treinamento de caixa, Entrevista" },
    { name: "category", label: "Tipo", type: "select", options: eventCategory.options, default: "hr", required: true,
      section: "Evento", span: 2 },
    { name: "start_at", label: "Início", type: "datetime", required: true, section: "Evento", span: 2 },
    { name: "end_at", label: "Fim", type: "datetime", section: "Evento", span: 2, hint: "Vazio = 1 hora depois do início." },
    { name: "all_day", label: "Dia inteiro", type: "boolean", default: false, section: "Evento", span: 2 },
    { name: "employee", label: "Funcionário", type: "relation", relation: staffRelation, section: "Evento", span: 3 },
    { name: "location", label: "Local", type: "text", section: "Evento", span: 3, placeholder: "Sala, clínica, endereço ou link" },
    { name: "attendees", label: "Avisar", type: "multirelation", relation: { endpoint: "/people/" }, default: [],
      section: "Evento", full: true, hint: "Quem deve ser avisado (e vê o evento)." },
    { name: "remind_minutes", label: "Lembrete", type: "select", default: 30, section: "Evento", span: 2,
      hint: "Vazio = sem lembrete.", options: [
        { label: "Na hora", value: 0 }, { label: "15 minutos antes", value: 15 }, { label: "30 minutos antes", value: 30 },
        { label: "1 hora antes", value: 60 }, { label: "1 dia antes", value: 1440 }, { label: "2 dias antes", value: 2880 },
        { label: "1 semana antes", value: 10080 }] },
    { name: "description", label: "Descrição", type: "textarea", section: "Evento", full: true },
  ],
  lockedWhen: (v) => v.mine === false,
});
