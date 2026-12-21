/** Fidelidade (cashback e pontos), carteira do cliente, modelos de mensagem e o comprovante enviado ao cliente. */
import { http } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type LoyaltyTier = { min: string; percent: string };
export type LoyaltyProgram = {
  cashback_enabled: boolean; cashback_percent: string; cashback_tiers: LoyaltyTier[];
  /** % próprio por forma de pagamento {id: %}; sem a forma, vale o da compra; "0.00" = não gera. */
  cashback_methods: Record<string, string>;
  cashback_min_sale: string; cashback_max_amount: string; cashback_days: number;
  points_enabled: boolean; points_spend: string; points_skip_methods: string[]; points_days: number;
  points_block: number; points_value: string; points_credit_days: number;
  credit_days: number; reminder_days: number[]; winback_days: number;
};
export type Wallet = {
  credit: string; points: number; points_enabled: boolean; cashback_enabled: boolean;
  redeemable_points: number; redeemable_value: string; expiring: { date: string; amount: string }[]; credit_days: number;
};
/** `html` e `css`: o desenho do e-mail, onde o texto entra em {mensagem}, o logo em {logo}... */
export type TemplateText = { subject: string; body: string; button: string; footer: string; html: string; css: string };
export type MessageTemplate = TemplateText & {
  purpose: string; label: string; help: string; customized: boolean; has_link: boolean;
  /** A empresa tem logo? Sem ele o e-mail leva o do Starrp. */
  own_logo: boolean;
  defaults: TemplateText; variables: { name: string; label: string }[]; layout_variables: { name: string; label: string }[];
};
export type ReceiptMessage = {
  text: string; phone: string; email: string; channels: { id: string; name: string; channel: "email" | "whatsapp" }[];
};
export type SendResult = { integration: string; channel: "email" | "whatsapp"; status: "sent" | "failed" | "skipped";
                           to: string; error: string };

export const loyaltyApi = {
  program: () => data(http.get<LoyaltyProgram>("/loyalty/program/")),
  save: (body: Partial<LoyaltyProgram>) => data(http.patch<LoyaltyProgram>("/loyalty/program/", body)),
  wallet: (customer: string) => data(http.get<Wallet>(`/customers/${customer}/wallet/`)),
  /** Sem `points`: troca tudo que der. */
  redeem: (customer: string, points?: number) =>
    data(http.post<{ points: number; credit: string }>(`/customers/${customer}/redeem-points/`, points ? { points } : {})),
  receipt: (sale: string) => data(http.get<ReceiptMessage>(`/sales/${sale}/receipt-message/`)),
  sendReceipt: (sale: string, integration?: string) =>
    data(http.post<SendResult[]>(`/sales/${sale}/send-receipt/`, integration ? { integration } : {})),
};

export const templatesApi = {
  list: () => data(http.get<MessageTemplate[]>("/message-templates/")),
  save: (purpose: string, body: TemplateText) => data(http.put<MessageTemplate>(`/message-templates/${purpose}/`, body)),
  reset: (purpose: string) => data(http.delete<MessageTemplate>(`/message-templates/${purpose}/`)),
  preview: (purpose: string, body: TemplateText) =>
    data(http.post<{ subject: string; text: string; html: string }>(`/message-templates/${purpose}/preview/`, body)),
  test: (purpose: string, to: string, body: TemplateText) =>
    data(http.post<{ to: string }>(`/message-templates/${purpose}/test/`, { ...body, to })),
};
