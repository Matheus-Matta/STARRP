/** Orçamentos com planos: envio por link com senha, cobranças do aceite e a página pública do cliente. */
import { http } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type ProposalBilling = "once" | "monthly";

/** O link valendo e a senha (a equipe vê de novo para reenviar). */
export type ProposalSent = { url: string; password: string; text: string; phone: string; email: string; valid_until: string; status?: string; accepted_at?: string | null;
  sent_at: string | null; viewed_at: string | null };

export type AcceptedLine = { item: string; section?: string; name: string; details: string; quantity: string; unit_price: string;
  billing: ProposalBilling; optional: boolean; total: string };
export type AcceptedSnapshot = { option: { id: string; name: string }; items: AcceptedLine[]; once_total: string;
  monthly_total: string; name: string; accepted_at: string };

export type PublicItem = { id: string; section?: string; name: string; details: string; quantity: string; unit_price: string;
  billing: ProposalBilling; optional: boolean; selected: boolean; quantity_editable: boolean; max_quantity: string | null;
  unit: string; image: string | null };
export type PublicOption = { id: string; name: string; description: string; recommended: boolean; once_total: string;
  monthly_total: string; items: PublicItem[] };
export type PublicProposal = {
  access?: string; number: number; title: string; status: string; store: string; logo_url: string | null;
  customer: string; intro: string; terms: string; valid_until: string | null; expired: boolean; installments?: number; first_due_days?: number;
  options: PublicOption[]; accepted: AcceptedSnapshot | null; declined_at: string | null;
};
export type PublicHead = { store: string; logo_url: string | null; number: number };
export type Choices = Record<string, { selected?: boolean; quantity?: string }>;

const pub = (token: string, body: Record<string, unknown>) =>
  data(http.post<PublicProposal>(`/public/proposals/${encodeURIComponent(token)}/`, body));

export const proposalsApi = {
  /** O link atual (`{}` = ainda não enviado). */
  link: (id: string) => data(http.get<Partial<ProposalSent>>(`/proposals/${id}/link/`)),
  /** Gera ou troca o link e a senha (vazia = gerada). O link anterior para de abrir. */
  send: (id: string, body: { days?: number; password?: string }) => data(http.post<ProposalSent>(`/proposals/${id}/send/`, body)),
  cancel: (id: string) => data(http.post(`/proposals/${id}/cancel/`, {})),
  reopen: (id: string) => data(http.post(`/proposals/${id}/reopen/`, {})),
  bill: (id: string, body: { first_due: string; installments: number; due_day?: number | null; monthly_start?: string | null }) =>
    data(http.post<{ title: string | null; recurring: string | null }>(`/proposals/${id}/bill/`, body)),

  head: (token: string) => data(http.get<PublicHead>(`/public/proposals/${encodeURIComponent(token)}/`)),
  open: (token: string, password: string) => pub(token, { action: "open", password }),
  view: (token: string, access: string) => pub(token, { action: "view", access }),
  accept: (token: string, access: string, body: { option: string; choices: Choices; name: string; document?: string }) =>
    pub(token, { action: "accept", access, ...body }),
  decline: (token: string, access: string, reason: string) => pub(token, { action: "decline", access, reason }),
};

/** Total de uma opção com a escolha do cliente (só para mostrar: quem decide o valor é o servidor). */
export function optionTotals(option: PublicOption, choices: Choices) {
  let once = 0;
  let monthly = 0;
  for (const item of option.items) {
    const choice = choices[item.id] ?? {};
    if (item.optional && !(choice.selected ?? item.selected)) continue;
    const qty = item.quantity_editable && choice.quantity ? Number(choice.quantity) : Number(item.quantity);
    const total = Math.round(qty * Number(item.unit_price) * 100) / 100;
    if (item.billing === "monthly") monthly += total;
    else once += total;
  }
  return { once, monthly };
}
