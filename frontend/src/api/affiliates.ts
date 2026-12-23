/** Afiliados: resumo e pagamento (equipe) e o painel do próprio afiliado. */
import { http } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type AffiliateSummary = {
  affiliate: { id: string; name: string; code: string; sale_percent: string; recurring_percent: string;
               recurring_months: number; customer_days: number; hold_days: number };
  /** Na garantia (ainda não entra no pagamento). */
  to_release: string;
  /** Liberada: entra no próximo pagamento. */
  available: string;
  paid: string;
  month_commission: string;
  month_sales: number;
  month_sales_total: string;
  customers: number;
  active_recurring: number;
  payouts: { date: string; total: string; count: number }[];
  /** Só no painel do afiliado: a conta tem orçamentos. */
  proposals?: boolean;
};

export type AffiliatePayout = { affiliate: string; count: number; total: string; transaction: string };

export const affiliatesApi = {
  summary: (id: string) => data(http.get<AffiliateSummary>(`/affiliates/${id}/summary/`)),
  payout: (id: string, body: { financial_account: string; until?: string }) =>
    data(http.post<AffiliatePayout>(`/affiliates/${id}/payout/`, body)),
  portal: () => data(http.get<AffiliateSummary>("/affiliate-portal/summary/")),
};

/** "a liberar" (na garantia), "liberada", "paga", "cancelada". */
export const commissionSituation: Record<string, string> = {
  holding: "A liberar", available: "Liberada", paid: "Paga", cancelled: "Cancelada",
};
export const commissionTones = { holding: "warning", available: "info", paid: "success", cancelled: "neutral" } as const;
export const commissionKinds: Record<string, string> = { sale: "Venda", recurring: "Mensalidade", proposal: "Orçamento" };

/** Pedido do afiliado: ele monta para um cliente dele, a loja recebe no PDV (preço do catálogo, sem desconto). */
export type AffiliateOrder = {
  id: string; number: number; status: "draft" | "open" | "completed" | "cancelled"; situation: string; mine: boolean;
  created_at: string; completed_at: string | null; customer: string | null; customer_name: string; customer_document: string;
  subtotal: string; discount: string; freight: string; total: string; notes: string; cancel_reason: string; store_name: string;
  delivery: { kind: "pickup" | "delivery"; label: string; address?: string; lead_days?: number | null; table_name?: string };
  items: { id: string; description: string; sku: string; quantity: string; unit_price: string; total: string }[];
};
/** `delivery` vazio = retirada na loja (o padrão). */
export type AffiliateOrderInput = { customer: string; notes?: string; items: { variant: string; quantity: string }[];
                                    delivery?: { address: string; table: string } | null };

export const affiliateOrdersApi = {
  create: (body: AffiliateOrderInput) => data(http.post<AffiliateOrder>("/affiliate-portal/orders/", body)),
  cancel: (id: string, reason = "") => data(http.post<AffiliateOrder>(`/affiliate-portal/orders/${id}/cancel/`, { reason })),
};
export const orderStatus: Record<string, string> = {
  draft: "Aguardando a loja", open: "Em atendimento na loja", completed: "Concluído", cancelled: "Cancelado",
};
export const orderTones = { draft: "warning", open: "info", completed: "success", cancelled: "neutral" } as const;
