/**
 * Financeiro: contas a receber/pagar (com parcelas e baixa), vencimentos,
 * lançamentos (com estorno), categorias e turnos de caixa (fechamento).
 */
import { defineAsyncComponent } from "vue";

import { ApiError } from "@/api/errors";
import { financeApi } from "@/api/operations";
import { resourceApi } from "@/api/resource";
import { openPrint } from "@/utils/print";
import { money } from "@/utils/format";

import { saleColumns } from "./sales";
import { choices, type ColumnDef, defineResource, type FieldDef, linkTo, type ResourceDef, rowsOf, type Tone, yesNo } from "./types";

const CashApprovalDialog = defineAsyncComponent(() => import("@/components/finance/CashApprovalDialog.vue"));
const CashReportDialog = defineAsyncComponent(() => import("@/components/finance/CashReportDialog.vue"));
const CashStatementView = defineAsyncComponent(() => import("@/components/finance/CashStatementView.vue"));
const TitleRemoveDialog = defineAsyncComponent(() => import("@/components/finance/TitleRemoveDialog.vue"));
const TitleOrganizer = defineAsyncComponent(() => import("@/components/finance/TitleOrganizer.vue"));

export const titleStatus = choices({ open: "Em aberto", partial: "Parcial", paid: "Pago", cancelled: "Cancelado" });
export const titleKind = choices({ receivable: "A receber", payable: "A pagar" });
/** Gerar boletos: se alguma parcela falhar, a mensagem diz quais e por quê (as outras já saíram). */
async function chargeAll(id: string) {
  const result = await financeApi.chargeAll(id);
  if (result.errors.length) {
    const lines = result.errors.map((e) => `parcela ${e.number}: ${e.message}`).join(" · ");
    throw new ApiError(207, "charge_partial", `${result.created} boleto(s) gerado(s), mas falhou — ${lines}`);
  }
  return result;
}

/** Marca da conta a receber: o boleto de cada parcela em aberto já foi gerado e vinculado? */
const boletoMark = choices({ generated: "Gerado", partial: "Parcial", missing: "Sem boleto" });
const boletoTones: Record<string, Tone> = { generated: "success", partial: "warning", missing: "danger" };
const txKind = choices({ in: "Entrada", out: "Saída" });
const categoryKind = choices({ income: "Receita", expense: "Despesa" });
const sessionStatus = choices({
  open: "Aberto", pending_opening: "Abertura aguardando gerente", pending_approval: "Aguardando gerente", closed: "Fechado",
  cancelled: "Cancelado",
});
/** Turno com algo esperando o gerente: abertura/fechamento com diferença ou sangria/suprimento pendente. */
const awaiting = (v: Record<string, unknown>) =>
  ["pending_opening", "pending_approval"].includes(String(v.status)) || Number(v.pending_movements) > 0;

const FINANCE = { permission: "finance", module: "finance", group: "Financeiro" } as const;

/* Vencimentos: frequência + dia do mês (mensal) ou da semana (semanal), horário e encargos de atraso. */
export const frequency = choices({ monthly: "Todo mês", weekly: "Toda semana", daily: "Todo dia" });
export const weekdays = [
  { label: "Segunda", value: 0 }, { label: "Terça", value: 1 }, { label: "Quarta", value: 2 }, { label: "Quinta", value: 3 },
  { label: "Sexta", value: 4 }, { label: "Sábado", value: 5 }, { label: "Domingo", value: 6 },
];
const paymentMode = [{ label: "Pagamento único", value: "single" }, { label: "Parcelado", value: "installments" }];
const parceled = (v: Record<string, unknown>) => v.payment_mode === "installments";
/** Campos de agenda e encargos, iguais no título (parcelas) e na recorrência. */
function scheduleFields(section: string, show: (v: Record<string, unknown>) => boolean, createOnly: boolean): FieldDef[] {
  return [
    { name: "frequency", label: "Vence", type: "segmented", options: frequency.options, default: "monthly", section,
      createOnly, visible: show },
    { name: "due_day", label: "Dia do mês", type: "number", section, createOnly, placeholder: "Ex.: 10",
      hint: "31 = último dia do mês. Vazio = o dia do 1º vencimento.",
      visible: (v) => show(v) && (v.frequency ?? "monthly") === "monthly" },
    { name: "due_weekday", label: "Dia da semana", type: "select", options: weekdays, section, createOnly,
      visible: (v) => show(v) && v.frequency === "weekly" },
    { name: "due_time", label: "Horário", type: "time", placeholder: "14:00", section,
      hint: "Opcional." },
    { name: "fine_percent", label: "Multa por atraso (%)", type: "percent", section,
      hint: "Uma vez, sobre a parcela vencida." },
    { name: "interest_percent", label: "Juros por atraso (% ao mês)", type: "percent", section,
      hint: "Proporcional aos dias de atraso." },
  ];
}

/** Contado e diferença só existem depois do fechamento (aberto ainda não contou a gaveta). */
const counted = (v: Record<string, unknown>) => ["closed", "pending_approval"].includes(String(v.status));
const titleTone: Record<string, Tone> = { open: "info", partial: "warning", paid: "success", cancelled: "neutral" };

export const installmentColumns: ColumnDef[] = [
  { key: "due_date", label: "Vencimento", type: "date" },
  { key: "title_description", label: "Título", title: true },
  { key: "number", label: "Parcela" },
  { key: "amount", label: "Valor", type: "money", total: true },
  { key: "paid_amount", label: "Pago", type: "money", total: true },
  { key: "status", label: "Situação", type: "tag", map: titleStatus.map },
];
const accounts = { endpoint: "/finance/accounts/", params: { is_active: "true" } };

type SharedPart = { number: number; amount: string; due_date: string; status: string; charges?: { url?: string; status?: string }[] };

/** Resumo do título para mandar (WhatsApp, e-mail): total, parcelas em aberto e o link de pagamento de cada uma. */
function titleSummary(v: Record<string, unknown>, receivable: boolean) {
  const brl = (x: unknown) => Number(x ?? 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const day = (x: string) => x.split("-").reverse().join("/");
  const parts = (v.installments as SharedPart[] | undefined) ?? [];
  const open = parts.filter((p) => ["open", "partial"].includes(p.status));
  const lines = [`${receivable ? "Conta a receber" : "Conta a pagar"}: ${String(v.description ?? "")}`, `Total: ${brl(v.total)}`];
  if (open.length) lines.push(`Em aberto: ${open.map((p) => `${p.number}ª ${brl(p.amount)} vence ${day(p.due_date)}`).join("; ")}`);
  for (const p of open) {
    const link = (p.charges ?? []).find((c) => c.url && c.status !== "cancelled")?.url;
    if (link) lines.push(`Pagar a ${p.number}ª: ${link}`);
  }
  return lines.join("\n");
}

/** Contas a receber e a pagar: o mesmo cadastro, mudando cliente/fornecedor e o tipo de categoria. */
function titles(kind: "receivable" | "payable"): ResourceDef {
  const receivable = kind === "receivable";
  const party: FieldDef = receivable
    ? { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" }, section: "Título" }
    : { name: "supplier", label: "Fornecedor", type: "relation", relation: { endpoint: "/suppliers/" }, section: "Título" };
  return defineResource({
    ...FINANCE,
    name: receivable ? "contas-a-receber" : "contas-a-pagar",
    title: receivable ? "Contas a receber" : "Contas a pagar",
    singular: receivable ? "conta a receber" : "conta a pagar",
    feminine: true,
    endpoint: "/finance/titles/",
    params: { kind },
    icon: receivable ? "pi pi-arrow-down-left" : "pi pi-arrow-up-right",
    beforeHistory: TitleOrganizer,
    tagScope: "finance",
    shareText: (v) => titleSummary(v, receivable),
    formActions: [
      { label: "Imprimir", icon: "pi pi-print", run: async ({ id }) => openPrint("titulo", id) },
      ...(receivable ? [{ label: "Gerar boletos", icon: "pi pi-barcode", permission: "finance.update",
        visible: (v: Record<string, unknown>) => v.boleto === "missing" || v.boleto === "partial",
        confirm: "Gerar o boleto de cada parcela em aberto que ainda não tem? Cada um já fica anexado ao título.",
        success: "Boletos gerados e anexados", run: ({ id }: { id: string }) => chargeAll(id) }] : []),
      { label: "Cancelar título", icon: "pi pi-ban", severity: "danger",
        visible: (v) => v.status === "open" && !v.sale && !v.inbound_nfe,
        confirm: "Cancelar este título? As parcelas saem do que está em aberto.",
        success: "Título cancelado", run: ({ id }) => financeApi.cancelTitle(id) },
      // Só depois de cancelado, e com usuário e senha de quem pode excluir no financeiro.
      { label: "Excluir título", icon: "pi pi-trash", severity: "danger", permission: "finance.manage",
        visible: (v) => v.status === "cancelled" && !v.sale && !v.payment && !v.inbound_nfe, dialog: TitleRemoveDialog },
    ],
    rowActions: [
      { label: "Imprimir", icon: "pi pi-print", run: async (row) => openPrint("titulo", String(row.id)) },
      ...(receivable ? [{ label: "Gerar boletos", icon: "pi pi-barcode", permission: "finance.update",
        visible: (row: Record<string, unknown>) => row.boleto === "missing" || row.boleto === "partial",
        confirm: "Gerar o boleto de cada parcela em aberto desta conta que ainda não tem?",
        success: "Boletos gerados e anexados", run: (row: Record<string, unknown>) => chargeAll(String(row.id)) }]
        : []),
    ],
    deletable: false,
    ordering: "-issue_date",
    /** Título abre as parcelas: "Parcela 1/3" na descrição, vencimento, valor e situação. */
    tree: {
      hasChildren: () => true,
      children: async (row) => {
        const found = (await resourceApi.list("/finance/installments/", { title: String(row.id), ordering: "number", page_size: 200 })).results;
        return found.map((i) => ({ id: i.id, description: `Parcela ${i.number}/${found.length}`, next_due: i.due_date,
                                   discount_total: i.discount, net_total: i.net_amount ?? i.amount, open_amount: i.status === "cancelled" ? "0.00" : String(i.balance ?? i.amount), status: i.status }));
      },
    },
    display: {
      // Situação do boleto só com integração de cobrança conectada (sem ela o backend manda `boleto` vazio).
      badges: (v) => [{ label: titleStatus.map[String(v.status)] ?? "", tone: titleTone[String(v.status)] },
        v.boleto ? { label: `Boleto: ${boletoMark.map[String(v.boleto)]}`, tone: boletoTones[String(v.boleto)],
                     icon: "pi pi-barcode" } : null],
      stats: [
        // O total do título é o valor cheio; o que vale é ele − o desconto das parcelas (+ juros/multa das baixas).
        { label: "Valor total", icon: "pi pi-wallet", type: "money", value: (v) => v.net_total ?? v.total,
          hint: (v) => (Number(v.discount_total) ? `${money(v.total)} − ${money(v.discount_total)} de desconto` : undefined) },
        { label: receivable ? "Recebido" : "Pago", icon: "pi pi-check-circle", type: "money",
          value: (v) => v.paid_total ?? Number(v.total) - Number(v.open_amount ?? 0), tone: () => "success" },
        { label: "Em aberto", icon: "pi pi-clock", type: "money", value: (v) => v.open_amount,
          tone: (v) => (Number(v.open_amount) > 0 ? "warning" : "success") },
        { label: "Próximo vencimento", icon: "pi pi-calendar", type: "date", value: (v) => v.next_due,
          visible: (v) => Boolean(v.next_due) },
      ],
      sections: [
        { title: "Título", icon: "pi pi-file", description: receivable ? "Quem deve e de onde veio a conta." : "Para quem e de onde veio a conta.",
          items: [
            { label: "Descrição", key: "description", span: "wide" },
            { label: "Nº documento", key: "document_number" },
            receivable
              ? { label: "Cliente", key: "customer_name", link: (v) => linkTo("clientes", v.customer) }
              : { label: "Fornecedor", key: "supplier_name", link: (v) => linkTo("fornecedores", v.supplier) },
            { label: "Categoria", key: "category_name", link: (v) => linkTo("categorias-financeiras", v.category) },
            { label: "Emissão", key: "issue_date", type: "date" },
            { label: "Venda de origem", value: (v) => (v.sale ? "Ver venda" : null), link: (v) => linkTo("vendas", v.sale) },
            { label: "NF-e de origem", value: (v) => (v.inbound_nfe ? "Ver nota" : null), link: (v) => linkTo("notas-de-entrada", v.inbound_nfe) },
          ] },
        { title: "Parcelas", icon: "pi pi-calendar", description: receivable ? "O que vence e o que já foi recebido." : "O que vence e o que já foi pago.",
          table: { rows: (v) => rowsOf(v, "installments"), empty: "Sem parcelas.", columns: [
            { key: "number", label: "Parcela", title: true }, { key: "due_date", label: "Vencimento", type: "date" },
            { key: "amount", label: "Valor", type: "money", total: true },
            { key: "discount", label: "Desconto", type: "money", total: true },
            { key: "net_amount", label: "A " + (receivable ? "receber" : "pagar"), type: "money", total: true },
            { key: "paid_amount", label: "Pago", type: "money", total: true },
            { key: "paid_at", label: "Pago em", type: "date" },
            { key: "status", label: "Situação", type: "tag", map: titleStatus.map, tones: titleTone },
          ] } },
        { title: "Observações", icon: "pi pi-comment", visible: (v) => Boolean(v.notes),
          items: [{ label: "Anotações", key: "notes", type: "textarea", span: "full" }] },
      ],
      aside: [
        { title: "Resumo", icon: "pi pi-calculator", items: [
          { label: "Situação", key: "status", type: "tag", map: titleStatus.map, tones: titleTone },
          { label: "Parcelas", value: (v) => rowsOf(v, "installments").length },
          { label: "Valor cheio", key: "total", type: "money" },
          { label: "Desconto", key: "discount_total", type: "money", visible: (v) => Number(v.discount_total) > 0 },
          { label: "Valor total", key: "net_total", type: "money" },
          { label: "Em aberto", key: "open_amount", type: "money", strong: true },
        ] },
      ],
    },
    columns: [
      { key: "description", label: "Descrição", title: true },
      { key: receivable ? "customer_name" : "supplier_name", label: receivable ? "Cliente" : "Fornecedor" },
      { key: "category_name", label: "Categoria" },
      { key: "issue_date", label: "Emissão", type: "date" },
      { key: "next_due", label: "Próx. vencimento", type: "date", sortable: false },
      { key: "discount_total", label: "Desconto", type: "money", sortable: false, total: true },
      { key: "net_total", label: "Total", type: "money", sortable: false, total: true },
      { key: "open_amount", label: "Em aberto", type: "money", sortable: false, total: true },
      { key: "status", label: "Situação", type: "tag", map: titleStatus.map },
    ],
    filters: [
      { name: "status", label: "Situação", type: "select", options: titleStatus.options },
      receivable
        ? { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" } }
        : { name: "supplier", label: "Fornecedor", type: "relation", relation: { endpoint: "/suppliers/" } },
      { name: "issue_date", label: "Emissão", type: "daterange" },
    ],
    sections: {
      Título: { icon: "pi pi-file", description: receivable ? "Quem deve, quanto e em quantas vezes. As parcelas nascem ao salvar."
        : "Para quem, quanto e em quantas vezes. As parcelas nascem ao salvar." },
      Parcelas: { icon: "pi pi-calendar", description: receivable
        ? "Vencimento, valor e desconto de cada parcela. Dê baixa ao receber: o dinheiro entra na conta escolhida."
        : "Vencimento, valor e desconto de cada parcela. Dê baixa ao pagar: o dinheiro sai da conta escolhida." },
    },
    fields: [
      { name: "description", label: "Descrição", type: "text", required: true, maxLength: 255, span: 4, section: "Título", placeholder: "Ex.: Aluguel da loja - março" },
      { name: "document_number", label: "Nº documento", type: "text", maxLength: 60, section: "Título" },
      party,
      { name: "category", label: "Categoria", type: "relation", section: "Título",
        relation: { endpoint: "/finance/categories/", params: { kind: receivable ? "income" : "expense" } } },
      { name: "store", label: "Filial", type: "relation", relation: { endpoint: "/stores/" }, section: "Título" },
      { name: "total", label: "Valor total", type: "money", required: true, section: "Título" },
      { name: "issue_date", label: "Competência", type: "date", section: "Título",
        hint: "O mês em que conta no resultado (DRE). Vazio = hoje." },
      { name: "payment_mode", label: "Forma", type: "segmented", options: paymentMode, default: "single", createOnly: true,
        section: "Título" },
      { name: "installment_count", label: "Parcelas", type: "number", default: 2, createOnly: true, section: "Título",
        visible: parceled, hint: "O total é dividido igual; o centavo que sobra vai na 1ª." },
      { name: "first_due", label: "1º vencimento", type: "date", createOnly: true, section: "Título",
        hint: "As seguintes seguem a frequência (passa para o ano seguinte sozinho)." },
      ...scheduleFields("Título", parceled, true),
      { name: "notes", label: "Observações", type: "textarea", section: "Título" },
      // Título novo: as parcelas já aparecem e se editam (data, valor, desconto) antes de salvar.
      { name: "installment_plan", label: "Parcelas", type: "installment-plan", section: "Parcelas", createOnly: true,
        visible: (v) => !v.id },
      { name: "installments", label: "Parcelas", type: "installments", section: "Parcelas", visible: (v) => Boolean(v.id) },
    ],
  });
}

export const receivables = titles("receivable");
export const payables = titles("payable");

export const installments = defineResource({
  ...FINANCE,
  name: "vencimentos",
  title: "Vencimentos",
  singular: "parcela",
  feminine: true,
  endpoint: "/finance/installments/",
  icon: "pi pi-calendar",
  readOnly: true,
  creatable: false,
  ordering: "due_date",
  searchable: false,
  rowLink: (row) => `/cadastros/${row.kind === "receivable" ? "contas-a-receber" : "contas-a-pagar"}/${row.title}`,
  columns: [
    { key: "due_date", label: "Vencimento", type: "date" },
    { key: "title_description", label: "Título", title: true },
    { key: "party_name", label: "Cliente / fornecedor", sortable: false },
    { key: "kind", label: "Tipo", type: "tag", map: titleKind.map },
    { key: "number", label: "Parcela" },
    { key: "amount", label: "Valor", type: "money", total: true },
    { key: "discount", label: "Desconto", type: "money", total: true },
    { key: "net_amount", label: "A receber / pagar", type: "money", sortable: false, total: true },
    { key: "paid_amount", label: "Pago", type: "money", total: true },
    { key: "status", label: "Situação", type: "tag", map: titleStatus.map },
  ],
  filters: [
    { name: "title__kind", label: "Tipo", type: "select", options: titleKind.options },
    { name: "status", label: "Situação", type: "select", options: titleStatus.options },
    { name: "due_date", label: "Vence entre", type: "daterange" },
  ],
  fields: [],
});

export const transactions = defineResource({
  ...FINANCE,
  name: "lancamentos",
  display: {
    badges: (v) => [
      { label: txKind.map[String(v.kind)] ?? "", tone: v.kind === "in" ? "success" : "danger",
        icon: v.kind === "in" ? "pi pi-arrow-down-left" : "pi pi-arrow-up-right" },
      Boolean(v.is_reversal) && { label: "Estorno", tone: "warning", icon: "pi pi-undo" },
      Boolean(v.reconciled) && { label: "Conciliado", tone: "info", icon: "pi pi-check-square" },
    ],
    stats: [
      { label: "Valor", icon: "pi pi-wallet", type: "money", value: (v) => (v.kind === "out" ? -Number(v.amount) : v.amount),
        tone: (v) => (v.kind === "in" ? "success" : "danger"), hint: (v) => (v.kind === "in" ? "Entrou na conta" : "Saiu da conta") },
      { label: "Data", icon: "pi pi-calendar", type: "date", value: (v) => v.date },
      { label: "Conta", icon: "pi pi-building-columns", value: (v) => v.account_name },
    ],
    sections: [
      { title: "Lançamento", icon: "pi pi-wallet", description: "Lançamento não se edita: se estiver errado, estorne.", items: [
        { label: "Descrição", key: "description", span: "full" },
        { label: "Conta", key: "account_name", link: (v) => linkTo("contas-financeiras", v.financial_account) },
        { label: "Categoria", key: "category_name", link: (v) => linkTo("categorias-financeiras", v.category) },
        { label: "Tipo", key: "kind", type: "tag", map: txKind.map, tones: { in: "success", out: "danger" } },
      ] },
      { title: "Origem", icon: "pi pi-link", description: "O que gerou este lançamento.",
        visible: (v) => Boolean(v.sale || v.cash_session || v.installment || v.reversal_of || v.transfer_pair), items: [
          { label: "Venda", value: (v) => (v.sale ? "Ver venda" : null), link: (v) => linkTo("vendas", v.sale), visible: (v) => Boolean(v.sale) },
          { label: "Turno de caixa", value: (v) => (v.cash_session ? "Ver turno" : null), link: (v) => linkTo("turnos-de-caixa", v.cash_session),
            visible: (v) => Boolean(v.cash_session) },
          { label: "Estorno de", value: (v) => (v.reversal_of ? "Lançamento original" : null),
            link: (v) => linkTo("lancamentos", v.reversal_of), visible: (v) => Boolean(v.reversal_of) },
          { label: "Transferência", value: (v) => (v.transfer_pair ? "Lançamento da outra conta" : null),
            link: (v) => linkTo("lancamentos", v.transfer_pair), visible: (v) => Boolean(v.transfer_pair) },
          { label: "Baixa de parcela", value: (v) => (v.installment ? "Sim" : null), visible: (v) => Boolean(v.installment) },
        ] },
    ],
  },
  title: "Lançamentos",
  singular: "lançamento",
  endpoint: "/finance/transactions/",
  icon: "pi pi-list",
  editable: false,
  deletable: false,
  ordering: "-date",
  columns: [
    { key: "date", label: "Data", type: "date" },
    { key: "description", label: "Descrição", title: true },
    { key: "account_name", label: "Conta" },
    { key: "category_name", label: "Categoria" },
    { key: "party_name", label: "Cliente / fornecedor", sortable: false },
    { key: "kind", label: "Tipo", type: "tag", map: txKind.map },
    { key: "amount", label: "Valor", type: "money", total: true },
    { key: "is_reversal", label: "Estorno", type: "boolean", sortable: false },
  ],
  filters: [
    { name: "financial_account", label: "Conta", type: "relation", relation: accounts },
    { name: "kind", label: "Tipo", type: "select", options: txKind.options },
    { name: "category", label: "Categoria", type: "relation", relation: { endpoint: "/finance/categories/" } },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" } },
    { name: "supplier", label: "Fornecedor", type: "relation", relation: { endpoint: "/suppliers/" } },
    { name: "date", label: "Período", type: "daterange" },
  ],
  sections: {
    Lançamento: { icon: "pi pi-wallet", description: "Despesa ou receita avulsa (sem título). Lançamento não se edita: errado, estorne." },
  },
  fields: [
    { name: "kind", label: "Tipo", type: "segmented", options: txKind.options, default: "out", section: "Lançamento" },
    { name: "financial_account", label: "Conta", type: "relation", relation: accounts, required: true, section: "Lançamento" },
    { name: "date", label: "Data", type: "date", required: true, default: new Date().toLocaleDateString("sv-SE"),
      section: "Lançamento" },
    { name: "description", label: "Descrição", type: "text", required: true, maxLength: 255, span: 4, section: "Lançamento", placeholder: "Ex.: Tarifa bancária" },
    { name: "amount", label: "Valor", type: "money", required: true, section: "Lançamento" },
    { name: "category", label: "Categoria", type: "relation", relation: { endpoint: "/finance/categories/" }, creatable: false,
      section: "Lançamento", hint: "Sem categoria e com cliente/fornecedor = crédito (adiantamento, pago a mais)." },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" }, section: "Lançamento",
      visible: (v) => !v.supplier, hint: "Pagamento extra/adiantamento do cliente: vira crédito dele." },
    { name: "supplier", label: "Fornecedor", type: "relation", relation: { endpoint: "/suppliers/" }, section: "Lançamento",
      visible: (v) => !v.customer },
  ],
  formActions: [
    { label: "Estornar", icon: "pi pi-undo", severity: "danger", visible: (v) => !v.is_reversal && !v.installment,
      confirm: "Estornar este lançamento? Um lançamento inverso é criado e os dois ficam no extrato.",
      success: "Lançamento estornado", run: ({ id }) => financeApi.reverse(id) },
  ],
});

export const financialCategories = defineResource({
  ...FINANCE,
  name: "categorias-financeiras",
  tree: { parent: "parent" },
  title: "Categorias financeiras",
  singular: "categoria",
  feminine: true,
  endpoint: "/finance/categories/",
  icon: "pi pi-sitemap",
  ordering: "name",
  columns: [
    { key: "code", label: "Código" },
    { key: "name", label: "Nome" },
    { key: "kind", label: "Tipo", type: "tag", map: categoryKind.map },
    { key: "is_active", label: "Ativa", type: "boolean" },
  ],
  filters: [
    { name: "kind", label: "Tipo", type: "select", options: categoryKind.options },
    { name: "is_active", label: "Ativa", type: "boolean", options: yesNo },
  ],
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, span: 4, placeholder: "Ex.: Energia elétrica" },
    { name: "code", label: "Código", type: "text", maxLength: 20, placeholder: "Gerado pelo nome",
      hint: "Vazio = gerado pelo nome." },
    { name: "kind", label: "Tipo", type: "segmented", options: categoryKind.options, default: "expense" },
    { name: "parent", label: "Categoria pai", type: "relation", relation: { endpoint: "/finance/categories/" } },
    { name: "is_active", label: "Ativa", type: "boolean", default: true },
  ],
});

export const cashSessions = defineResource({
  name: "turnos-de-caixa",
  display: {
    badges: (v) => [{ label: sessionStatus.map[String(v.status)] ?? "",
                      tone: ({ open: "warning", pending_opening: "info", pending_approval: "info", closed: "success",
                               cancelled: "danger" } as Record<string, Tone>)[String(v.status)] },
                    ...(Number(v.pending_movements) > 0
                      ? [{ label: `${v.pending_movements} aguardando aprovação`, tone: "warning" as Tone }] : [])],
    stats: [
      { label: "Troco inicial", icon: "pi pi-wallet", type: "money", value: (v) => v.opening_amount },
      { label: "Esperado na gaveta", icon: "pi pi-calculator", type: "money", value: (v) => (counted(v) ? v.expected_amount : v.expected_now ?? v.expected_amount),
        hint: (v) => (counted(v) ? undefined : "Até agora") },
      { label: "Contado", icon: "pi pi-inbox", type: "money", value: (v) => v.counted_amount, visible: counted },
      { label: "Diferença", icon: "pi pi-sort-alt", type: "money", value: (v) => v.difference, visible: counted,
        tone: (v) => (Number(v.difference) === 0 ? "success" : "danger"),
        hint: (v) => (Number(v.difference) === 0 ? "Gaveta fechou certinho" : Number(v.difference) > 0 ? "Sobrou dinheiro" : "Faltou dinheiro") },
    ],
    sections: [
      { title: "Turno", icon: "pi pi-inbox", description: "Qual caixa, quem operou e quando.", items: [
        { label: "Caixa", key: "register_name", link: (v) => linkTo("caixas", v.register) },
        { label: "Terminal", key: "terminal_label" },
        { label: "Operador", key: "opened_by_name" },
        { label: "Abertura", key: "opened_at", type: "datetime" },
        { label: "Fechamento", key: "closed_at", type: "datetime" },
      ] },
      { title: "Fechamento", icon: "pi pi-calculator", description: "Conferência da gaveta: o que o sistema esperava e o que foi contado.",
        visible: counted, items: [
          { label: "Esperado", key: "expected_amount", type: "money" },
          { label: "Contado", key: "counted_amount", type: "money" },
          { label: "Diferença", key: "difference", type: "money", strong: true,
            tone: (v) => (Number(v.difference) === 0 ? "success" : "danger") },
          { label: "Justificativa", key: "approval_reason", span: "full", visible: (v) => Boolean(v.approval_reason) },
        ] },
      { title: "Observações", icon: "pi pi-comment", visible: (v) => Boolean(v.notes),
        items: [{ label: "Anotações", key: "notes", type: "textarea", span: "full" }] },
    ],
  },
  views: [
    { name: "extrato", label: "Extrato do turno", icon: "pi pi-file",
      description: "Tudo o que aconteceu no turno: vendas, pagamentos, gaveta, itens e ocorrências.", component: CashStatementView },
    { name: "vendas", label: "Vendas", icon: "pi pi-shopping-cart", permission: "sales.view",
      list: { endpoint: "/sales/", params: (id) => ({ cash_session: id }), columns: saleColumns, ordering: "-created_at",
              rowLink: (row) => `/cadastros/vendas/${row.id}` } },
    { name: "gaveta", label: "Movimentos da gaveta", icon: "pi pi-inbox",
      list: { endpoint: "/cash/movements/", params: (id) => ({ session: id }), ordering: "created_at", searchable: false,
              columns: [{ key: "created_at", label: "Quando", type: "datetime" },
                        { key: "kind", label: "Tipo", type: "tag", map: { sale: "Venda em dinheiro", withdrawal: "Sangria",
                          supply: "Suprimento", refund: "Devolução", adjustment: "Ajuste" } },
                        { key: "amount", label: "Valor", type: "money", total: true },
                        { key: "status", label: "Situação", type: "tag", map: { pending: "Pendente", approved: "Aprovado", cancelled: "Cancelado" } },
                        { key: "reason", label: "Motivo" }, { key: "operator_name", label: "Operador", sortable: false },
                        { key: "approved_by_name", label: "Aprovado/recusado por", sortable: false }] } },
  ],
  title: "Turnos de caixa",
  singular: "turno",
  endpoint: "/cash/sessions/",
  permission: "cash",
  group: "Financeiro",
  icon: "pi pi-inbox",
  creatable: false,
  editable: false,
  deletable: false,
  searchable: false,
  ordering: "-opened_at",
  columns: [
    { key: "opened_at", label: "Abertura", type: "datetime" },
    { key: "register_name", label: "Caixa", title: true },
    { key: "opened_by_name", label: "Operador" },
    { key: "status", label: "Situação", type: "tag", map: sessionStatus.map },
    { key: "opening_amount", label: "Troco inicial", type: "money" },
    { key: "expected_amount", label: "Esperado", type: "money" },
    { key: "counted_amount", label: "Contado", type: "money" },
    { key: "difference", label: "Diferença", type: "money" },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: sessionStatus.options },
    { name: "register", label: "Caixa", type: "relation", relation: { endpoint: "/cash/registers/" } },
    { name: "opened_at", label: "Período", type: "daterange" },
  ],
  fields: [
    { name: "register_name", label: "Caixa", type: "text" },
    { name: "opened_by_name", label: "Operador", type: "text" },
    { name: "status", label: "Situação", type: "select", options: sessionStatus.options },
    { name: "opened_at", label: "Abertura", type: "datetime" },
    { name: "closed_at", label: "Fechamento", type: "datetime" },
    { name: "opening_amount", label: "Troco inicial", type: "money" },
    { name: "expected_amount", label: "Esperado", type: "money" },
    { name: "counted_amount", label: "Contado", type: "money" },
    { name: "difference", label: "Diferença", type: "money", signed: true },
    { name: "notes", label: "Observações", type: "textarea" },
  ],
  formActions: [
    { label: "Aprovações", icon: "pi pi-verified", severity: "contrast", visible: awaiting, dialog: CashApprovalDialog },
    { label: "Fechamento", icon: "pi pi-file", dialog: CashReportDialog },
    { label: "Imprimir", icon: "pi pi-print", run: async ({ id }) => openPrint("turno", id, { formato: "a4" }) },
    { label: "Z (bobina)", icon: "pi pi-receipt", run: async ({ id }) => openPrint("turno", id, { formato: "80mm" }) },
  ],
  rowActions: [
    { label: "Imprimir fechamento", icon: "pi pi-print", run: async (row) => openPrint("turno", String(row.id), { formato: "a4" }) },
  ],
});

export const recurringTitles = defineResource({
  ...FINANCE,
  name: "recorrentes",
  title: "Contas recorrentes",
  singular: "conta recorrente",
  feminine: true,
  endpoint: "/finance/recurring/",
  icon: "pi pi-sync",
  ordering: "description",
  columns: [
    { key: "description", label: "Descrição", title: true },
    { key: "kind", label: "Tipo", type: "tag", map: titleKind.map },
    { key: "party_name", label: "Cliente / fornecedor", sortable: false },
    { key: "frequency", label: "Vence", type: "tag", map: frequency.map },
    { key: "amount", label: "Valor", type: "money", total: true },
    { key: "next_due", label: "Próximo vencimento", type: "date", sortable: false },
    { key: "generated", label: "Títulos gerados", sortable: false },
    { key: "is_active", label: "Ativa", type: "boolean" },
  ],
  filters: [
    { name: "kind", label: "Tipo", type: "select", options: titleKind.options },
    { name: "is_active", label: "Ativa", type: "boolean", options: yesNo },
  ],
  sections: {
    Recorrência: { icon: "pi pi-sync", description: "Um título nasce sozinho a cada vencimento, alguns dias antes. "
      + "Mensalidade de cliente, aluguel, assinatura, diária fixa." },
  },
  fields: [
    { name: "kind", label: "Tipo", type: "segmented", options: titleKind.options, default: "receivable", section: "Recorrência" },
    { name: "description", label: "Descrição", type: "text", required: true, maxLength: 255, span: 4, section: "Recorrência",
      placeholder: "Ex.: Mensalidade Cliente A" },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" }, section: "Recorrência",
      visible: (v) => v.kind !== "payable" },
    { name: "supplier", label: "Fornecedor", type: "relation", relation: { endpoint: "/suppliers/" }, section: "Recorrência",
      visible: (v) => v.kind === "payable" },
    { name: "affiliate", label: "Afiliado", type: "relation", relation: { endpoint: "/affiliates/" }, section: "Recorrência",
      permission: "affiliates.view", module: "affiliates", visible: (v) => v.kind !== "payable",
      hint: "Ganha sobre cada mensalidade recebida. Vazio: vem do cliente indicado." },
    { name: "category", label: "Categoria", type: "relation", relation: { endpoint: "/finance/categories/" }, section: "Recorrência" },
    { name: "store", label: "Filial", type: "relation", relation: { endpoint: "/stores/" }, section: "Recorrência" },
    { name: "amount", label: "Valor de cada um", type: "money", required: true, section: "Recorrência" },
    { name: "start_date", label: "A partir de", type: "date", required: true, section: "Recorrência",
      default: new Date().toLocaleDateString("sv-SE") },
    { name: "end_date", label: "Até", type: "date", section: "Recorrência", hint: "Vazio = sem fim." },
    ...scheduleFields("Recorrência", () => true, false),
    { name: "lead_days", label: "Gerar com antecedência (dias)", type: "number", default: 10, section: "Recorrência" },
    { name: "is_active", label: "Ativa", type: "boolean", default: true, section: "Recorrência" },
    { name: "notes", label: "Observações", type: "textarea", section: "Recorrência" },
  ],
  formActions: [
    { label: "Gerar agora", icon: "pi pi-bolt", run: ({ id }) => financeApi.generateRecurring(id),
      success: (result) => {
        const r = result as { created: number; next_due: string | null; next_generation: string | null };
        const day = (iso: string | null) => (iso ? iso.split("-").reverse().join("/") : "");
        const next = r.next_due ? ` O próximo (vence em ${day(r.next_due)}) nasce em ${day(r.next_generation)}.` : "";
        return r.created ? `${r.created} título(s) gerado(s).${next}` : `Nada a gerar até hoje.${next}`;
      } },
  ],
});
