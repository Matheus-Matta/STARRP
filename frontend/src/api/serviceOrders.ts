/** Ordens de serviço: histórico de bancada, orçamento (pelo link do Orçamento ou no balcão) e saída. */
import { http } from "./http";
import type { ProposalSent } from "./proposals";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);
type Row = Record<string, unknown>;

export type ServiceOrderEntryKind = "note" | "diagnosis" | "test" | "part" | "contact" | "status";
export type ServiceOrderEntry = { id: string; kind: ServiceOrderEntryKind; kind_label: string; text: string; at: string;
  author: string | null };
export type ServiceOrderItemRow = { id?: string; variant: string | null; variant_name?: string; product_type?: string;
  description: string; quantity: string; unit_price: string | null };

const post = (id: string, path: string, body: Row = {}) => data(http.post<Row>(`/service-orders/${id}/${path}/`, body));

export const serviceOrdersApi = {
  addEntry: (id: string, kind: ServiceOrderEntryKind, text: string) => post(id, "entries", { kind, text }),
  start: (id: string) => post(id, "start"),
  /** Monta o Orçamento com os itens da OS e devolve o link e a senha para mandar ao cliente. */
  sendQuote: (id: string, body: { days?: number; password?: string; installments?: number }) =>
    data(http.post<ProposalSent & { proposal: string }>(`/service-orders/${id}/send-quote/`, body)),
  approve: (id: string, name: string, channel: string) => post(id, "approve", { name, channel }),
  revise: (id: string) => post(id, "revise"),
  finish: (id: string, note = "") => post(id, "finish", { note }),
  close: (id: string, outcome: "no_repair" | "declined", reason: string) => post(id, "close", { outcome, reason }),
  deliver: (id: string, body: { to: string; document?: string; bill?: boolean }) => post(id, "deliver", body),
  discard: (id: string, reason: string, approval: { username: string; password: string }) =>
    post(id, "discard", { reason, approval }),
  cancel: (id: string, reason = "") => post(id, "cancel", { reason }),
};
