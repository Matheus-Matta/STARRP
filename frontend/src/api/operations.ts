/** Estoque e financeiro: ações e relatórios que não são CRUD simples. */
import { cleanParams, http, type ListParams } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

// ── Estoque ──────────────────────────────────────────────────────────────────
export type PickingLine = {
  bin: string; variant: string; description: string; sku: string; lot: string; expires_at: string | null; quantity: string;
};
export type Picking = {
  document: number; warehouse: string; lines: PickingLine[];
  shortages: { variant: string; description: string; missing_quantity: string }[];
  load: { box_count: number; gross_weight: string; cubic_meters: string;
          boxes: { description: string; label: string; contents: string; barcode: string; quantity: number }[] };
};
export type ConferenceRow = {
  variant: string; description: string; sku: string; expected_quantity: string; counted_quantity: string;
  difference_quantity: string; loose_volumes: string[]; missing_volumes: string[]; unexpected: boolean;
};
export type Conference = { document: number; ok: boolean; rows: ConferenceRow[]; unknown_codes: string[] };
/** Conferência manual: item correto, ou a diferença (motivo, quantos chegaram, quantos entram). */
export type ManualLine = { item: string; ok: true }
  | { item: string; ok: false; arrived: string; accepted: string; reason: string; notes: string };
export type StockAlert = { id: string; product: string; product_name: string; name: string; sku: string; min_stock: string; stock: string };

export const stockApi = {
  post: (id: string) => data(http.post(`/stock/documents/${id}/post/`, {})),
  cancel: (id: string, reason = "") => data(http.post(`/stock/documents/${id}/cancel/`, { reason })),
  picking: (id: string) => data(http.get<Picking>(`/stock/documents/${id}/picking-list/`)),
  conference: (id: string, codes: string[]) => data(http.post<Conference>(`/stock/documents/${id}/conference/`, { codes })),
  /** Conclui a conferência: `codes` (leituras) grava o contado; `lines` é a manual (se a Logística permitir). */
  check: (id: string, body: { codes?: string[]; lines?: ManualLine[] } = {}) =>
    data(http.post(`/stock/documents/${id}/check/`, body)),
  alerts: () => data(http.get<StockAlert[]>("/stock/balances/alerts/")),
  /** HTML das etiquetas do documento com o modelo escolhido (sem modelo = o padrão). */
  labelsHtml: (id: string, template?: string | null) =>
    http.get<string>(`/stock/documents/${id}/labels/`, { params: template ? { template } : {}, responseType: "text" })
      .then((r) => r.data),
  /** Etiquetas da etapa com o modelo da regra de logística (HTML); `null` quando não há o que etiquetar. */
  stageLabels: (id: string, stage: LabelStage) =>
    http.get<string>(`/stock/documents/${id}/labels/`, { params: { stage }, responseType: "text" })
      .then((r) => (r.status === 204 || !r.data ? null : r.data)),
  /** O que a entrada/transferência confirmada tem para etiquetar e o modelo padrão sugerido. */
  labelOptions: (id: string) => data(http.get<LabelOptions>(`/stock/documents/${id}/label-options/`)),
  /** Etiquetas avulsas (lote, produto...): sem `template`, o padrão do `subject`. Devolve o HTML. */
  printLabels: (body: { subject?: string; template?: string; items: { id: string; copies?: number }[] }) =>
    data(http.post<string>("/stock/labels/print/", body, { responseType: "text" })),
};
export type LabelStage = "entry" | "conference";
/** Como a regra de logística da filial trata a etapa: imprime sozinho, pergunta ou não imprime. */
export type StageLabels = { mode: "auto" | "ask" | "off"; template: string | null; template_name: string | null };
export type LabelOptions = { lots: number; items: number; received_at: string; suggested: string | null }
  & Record<LabelStage, StageLabels>;

// ── Financeiro ───────────────────────────────────────────────────────────────
export type Balances = { accounts: { id: string; name: string; kind: string; balance: string }[]; total: string };
export type Aging = Record<"receivable" | "payable", Record<"overdue" | "next_7_days" | "next_30_days" | "later", string>>;
export type CashFlow = {
  period: { from: string; to: string };
  opening_balance: string; inflow: string; outflow: string; closing_balance: string;
  by_day: { date: string; inflow: string; outflow: string }[];
  by_category: { category__name: string; kind: string; total: string }[];
  forecast: Partial<Record<"receivable" | "payable", string>>;
};
export type Dre = {
  period: { from: string; to: string };
  gross_revenue: string; freight: string; discounts: string; returns: string; net_revenue: string; cmv: string;
  other_revenue?: { category: string; amount: string }[]; other_revenue_total?: string;
  gross_profit: string; gross_margin_percent: string; card_fees: string; commissions: string; cash_differences: string;
  expenses: { category: string; amount: string }[]; expenses_total: string;
  operating_result: string; operating_margin_percent: string;
};
export type CashReport = {
  session: { register: string; terminal: string; status: string; opened_at: string; closed_at: string | null;
             opened_by: string; closed_by: string; approved_by: string };
  sales: { count: number; total: string; average_ticket: string; discounts: string; cancelled_count: number;
           cancelled_total: string;
           /** Só com `catalog.view_costs`. */
           cost?: string; gross_margin?: string };
  by_payment_method: { method__name: string; method__kind: string; count: number; total: string; change: string | null }[];
  drawer: Record<string, string | number | null>;
};
export type CashStatement = CashReport & {
  movements: { id: string; created_at: string; kind: string; kind_label: string; amount: string; status: string;
               status_label: string; reason: string; destination: string; operator: string }[];
  sales_list: { id: string; number: number; status: string; status_label: string; created_at: string; completed_at: string | null;
                customer: string; seller: string; subtotal: string; discount: string; total: string; payments: string;
                cancel_reason: string }[];
  items: { variant: string; description: string; sku: string; unit: string; quantity: string; total: string; cost?: string;
           margin?: string; sales: number }[];
  occurrences: { kind: string; tone: "warning" | "danger"; text: string }[];
};
export type AccountStatement = {
  account: string; opening_balance: string; closing_balance: string;
  lines: { date: string; description: string; kind: "in" | "out"; amount: string; category: string; balance: string }[];
};
/** Uma parcela editada à mão (título novo ou edição das parcelas sem baixa). */
export type PlanRow = { id?: string | null; due_date: string; amount: string; discount: string };
export type TitleAttachment = {
  id: string; name: string; kind: string; kind_label: string; size: number; content_type: string; note: string;
  installment: string | null; installment_number: number | null; settlement: string | null; inline: boolean;
  created_at: string; by: string;
};
export type TitleEvent = {
  id: string; kind: "payment" | "charge" | "attachment"; label: string; tone: string; icon: string; at: string; by: string;
  note: string; amount?: string; date?: string; url?: string; settlement?: string; installment?: string;
  attachments: TitleAttachment[];
};
export type TitleActivity = {
  attachments: TitleAttachment[]; events: TitleEvent[]; assignee: string | null; assignee_name: string | null; tags: string[];
};
/** `pending`: ação ligada mas as regras da integração ainda não foram salvas (não gera boleto). */
export type ChargeOption = { id: string; name: string; kind: string; label: string; is_default: boolean; pending: boolean };
export type Charge = {
  id: string; provider: string; integration_name: string; status: "pending" | "paid" | "cancelled"; status_label: string;
  amount: string; due_date: string; url: string; pdf_url: string; paid_amount: string; paid_at: string | null;
  settled: boolean; note: string; created_at: string;
  /** Anexo do título com o PDF do boleto/fatura (entra sozinho ao gerar); null = ainda não anexado. */
  document: string | null;
};
export type SettleInput = {
  financial_account: string | null; amount: string; interest?: string; fine?: string; discount?: string; date?: string;
  use_credit?: boolean; allow_excess?: boolean;
  /** O que passar do saldo abate as próximas parcelas do mesmo título. */
  excess_to_next?: boolean;
};

const report = <T>(name: string, params: ListParams = {}) =>
  data(http.get<T>(`/reports/${name}/`, { params: cleanParams(params) }));

export const financeApi = {
  balances: () => report<Balances>("balances"),
  aging: () => report<Aging>("aging"),
  cashFlow: (params: ListParams) => report<CashFlow>("cash-flow", params),
  dre: (params: ListParams) => report<Dre>("dre", params),
  settle: (installment: string, body: SettleInput) => data(http.post(`/finance/installments/${installment}/settle/`, body)),
  unsettle: (installment: string, reason: string) => data(http.post(`/finance/installments/${installment}/unsettle/`, { reason })),
  cancelTitle: (id: string) => data(http.post(`/finance/titles/${id}/cancel/`, {})),
  /** Edita as parcelas sem baixa (vencimento, valor, desconto; sem `id` = nova; a que não vier sai). */
  replanTitle: (id: string, installments: PlanRow[]) =>
    data(http.post(`/finance/titles/${id}/replan/`, { installments })),
  /** Exclui o título JÁ cancelado: usuário e senha de quem pode excluir no financeiro + motivo. */
  removeTitle: (id: string, body: { reason: string; approval: { username: string; password: string } }) =>
    data(http.post(`/finance/titles/${id}/remove/`, body)),
  credit: (installment: string) => data(http.get<{ credit: string; party: string | null }>(`/finance/installments/${installment}/credit/`)),
  /** Integrações que geram cobrança (Stripe...) — vazio: o botão "Gerar cobrança" não aparece. */
  chargeOptions: () => data(http.get<ChargeOption[]>("/finance/installments/charge-options/")),
  /** Gera a cobrança (fatura/boleto) da parcela a receber com o saldo dela. */
  charge: (installment: string, integration?: string) =>
    data(http.post(`/finance/installments/${installment}/charge/`, integration ? { integration } : {})),
  /** Gera os boletos de todas as parcelas em aberto do título que ainda não têm. */
  chargeAll: (title: string) =>
    data(http.post<{ created: number; errors: { number: number; message: string }[] }>(
      `/finance/titles/${title}/charge-all/`, {})),
  /** Refazer o boleto: exclui o aguardando pagamento (e o PDF anexado) e gera outro na mesma integração. */
  recharge: (installment: string) => data(http.post(`/finance/installments/${installment}/recharge/`, {})),
  /** Anexa (de novo) o PDF do boleto/fatura da cobrança ao título. */
  attachChargeDocument: (installment: string, charge: string) =>
    data(http.post(`/finance/installments/${installment}/charge-document/`, { charge })),
  /** Integrações que mandam mensagem ao cliente (E-mail SMTP, StarChats) — vazio: sem "Enviar ao cliente". */
  messageOptions: () => data(http.get<{ id: string; name: string; kind: string; channel: "email" | "whatsapp" }[]>(
    "/finance/installments/message-options/")),
  /** Manda agora a cobrança (ou o aviso de atraso) ao cliente por cada integração de mensagem. */
  notifyCustomer: (installment: string) => data(http.post<{ integration: string; channel: "email" | "whatsapp";
    status: "sent" | "failed" | "skipped"; to: string; error: string }[]>(`/finance/installments/${installment}/notify/`, {})),
  cancelCharge: (installment: string, charge: string) =>
    data(http.post(`/finance/installments/${installment}/cancel-charge/`, { charge })),
  /** Painel do título: linha do tempo (pagamentos com comprovantes, cobranças, anexos), responsável e tags. */
  titleActivity: (id: string) => data(http.get<TitleActivity>(`/finance/titles/${id}/activity/`)),
  attach: (id: string, file: File, extra: { kind: string; note?: string; installment?: string | null; settlement?: string | null }) => {
    const form = new FormData();
    form.append("file", file);
    form.append("kind", extra.kind);
    if (extra.note) form.append("note", extra.note);
    if (extra.settlement) form.append("settlement", extra.settlement);
    else if (extra.installment) form.append("installment", extra.installment);
    return data(http.post<TitleAttachment>(`/finance/titles/${id}/attachments/`, form, { timeout: 120_000 }));
  },
  /** O arquivo do anexo (só pela API, com login). */
  attachmentFile: (id: string, att: string, download = false) =>
    http.get<Blob>(`/finance/titles/${id}/attachments/${att}/`, { params: download ? { download: 1 } : {},
                                                                  responseType: "blob", timeout: 120_000 }),
  removeAttachment: (id: string, att: string) => data(http.post(`/finance/titles/${id}/attachments/${att}/remove/`, {})),
  organizeTitle: (id: string, body: { assignee?: string | null; tags?: string[] }) =>
    data(http.post<TitleActivity>(`/finance/titles/${id}/organize/`, body)),
  assignees: () => data(http.get<{ id: string; name: string }[]>("/finance/titles/assignees/")),
  generateRecurring: (id: string) => data(http.post<{ created: number; next_due: string | null; next_generation: string | null }>(
    `/finance/recurring/${id}/generate/`, {})),
  transfer: (body: { source: string; target: string; amount: string; description?: string; date?: string }) =>
    data(http.post<Balances>("/finance/accounts/transfer/", body)),
  reverse: (id: string, reason = "") => data(http.post(`/finance/transactions/${id}/reverse/`, { reason })),
  cashReport: (session: string) => data(http.get<CashReport>(`/cash/sessions/${session}/report/`)),
  cashStatement: (session: string) => data(http.get<CashStatement>(`/cash/sessions/${session}/statement/`)),
  accountStatement: (account: string, params: ListParams) =>
    data(http.get<AccountStatement>(`/finance/accounts/${account}/statement/`, { params: cleanParams(params) })),
};
