import { proposalsApi } from "@/api/proposals";
import ProposalBillDialog from "@/components/proposals/ProposalBillDialog.vue";
import ProposalPanel from "@/components/proposals/ProposalPanel.vue";
import ProposalSendDialog from "@/components/proposals/ProposalSendDialog.vue";

import { choices, defineResource } from "./types";

export const proposalStatus = choices({
  draft: "Rascunho", sent: "Enviado", viewed: "Visto pelo cliente", accepted: "Aceito", declined: "Recusado",
  cancelled: "Cancelado",
});
const tones = { draft: "neutral", sent: "info", viewed: "brand", accepted: "success", declined: "danger",
                cancelled: "neutral" } as const;
const open = (v: Record<string, unknown>) => ["draft", "sent", "viewed"].includes(String(v.status));

/**
 * Orçamentos com planos: uma ou mais opções para o cliente comparar, cada uma com itens do catálogo
 * (cobrados uma vez ou todo mês, opcionais ou não). Vai por link com senha; o cliente personaliza e aceita.
 */
export const proposals = defineResource({
  name: "orcamentos",
  title: "Orçamentos",
  singular: "orçamento",
  endpoint: "/proposals/",
  permission: "sales",
  module: "proposals",
  storePicker: true,
  icon: "pi pi-file-edit",
  group: "Vendas",
  searchable: true,
  ordering: "-created_at",
  columns: [
    { key: "title", label: "Orçamento", title: true },
    { key: "customer_name", label: "Cliente" },
    { key: "status", label: "Situação", type: "tag", map: proposalStatus.map, tones },
    { key: "once_total", label: "Uma vez", type: "money", sortable: false },
    { key: "monthly_total", label: "Mensal", type: "money", sortable: false },
    { key: "valid_until", label: "Válido até", type: "date" },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: proposalStatus.options },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" } },
  ],
  sections: {
    Orçamento: { icon: "pi pi-file-edit", description: "Para quem é e até quando vale." },
    Opções: { icon: "pi pi-th-large", description: "Os planos que o cliente compara. Itens opcionais ele marca se quer levar." },
    Pagamento: { icon: "pi pi-wallet", description: "Aceito, o financeiro nasce sozinho: o pagamento único vira conta a receber nestas parcelas e a mensalidade, conta recorrente. Sem boleto." },
    Mensagem: { icon: "pi pi-comment", description: "O que o cliente lê no topo e as condições no fim." },
  },
  fields: [
    { name: "title", label: "Título", type: "text", required: true, section: "Orçamento", span: 3,
      placeholder: "Ex.: Sistema e equipamentos para a loja" },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" }, required: true,
      creatable: true, section: "Orçamento", span: 2 },
    { name: "valid_until", label: "Válido até", type: "date", section: "Orçamento", span: 1,
      hint: "Vazio = 15 dias a partir do envio." },
    { name: "affiliate", label: "Afiliado", type: "relation", relation: { endpoint: "/affiliates/" }, section: "Orçamento",
      span: 2, permission: "affiliates.view", module: "affiliates",
      hint: "Ganha sobre o que for recebido. O orçamento que o afiliado faz já vem com ele." },
    { name: "options", label: "Opções", type: "proposal-options", default: [], section: "Opções" },
    { name: "installments", label: "Parcelas do pagamento único", type: "number", default: 1, min: 1, max: 60, section: "Pagamento",
      span: 1, hint: "1 = à vista." },
    { name: "first_due_days", label: "1º vencimento (dias após o aceite)", type: "number", default: 0, min: 0, max: 365,
      section: "Pagamento", span: 2, hint: "0 = no dia do aceite. Vale também para a 1ª mensalidade." },
    { name: "intro", label: "Mensagem ao cliente", type: "textarea", section: "Mensagem", rows: 4,
      placeholder: "Ex.: Conforme conversamos, seguem as opções para a sua loja." },
    { name: "terms", label: "Condições", type: "textarea", section: "Mensagem", rows: 4,
      placeholder: "Prazo de entrega, garantia, instalação, forma de pagamento…" },
  ],
  // Novo (ainda sem situação) se edita; aceito, recusado ou cancelado, não.
  lockedWhen: (v) => Boolean(v.status) && !open(v),
  summary: ProposalPanel,
  formActions: [
    { label: "Enviar ao cliente", icon: "pi pi-send", visible: open, permission: "sales.update", dialog: ProposalSendDialog },
    // Aceito: o link continua (o cliente consulta o que aceitou) e pode ser recriado, sem mexer no aceite.
    { label: "Link do orçamento", icon: "pi pi-link", visible: (v) => v.status === "accepted", permission: "sales.update",
      dialog: ProposalSendDialog },
    // Reserva: o aceite já gera as contas; isto só aparece se não deu (ex.: módulo Financeiro ativado depois).
    { label: "Gerar contas", icon: "pi pi-wallet", severity: "success", permission: "finance.create", module: "finance",
      visible: (v) => v.status === "accepted" && !v.billed_at, dialog: ProposalBillDialog },
    { label: "Reabrir", icon: "pi pi-replay", permission: "sales.update",
      visible: (v) => ["declined", "cancelled"].includes(String(v.status)) || Boolean(v.expired),
      confirm: "Voltar a rascunho? O link atual para de funcionar; ajuste e envie de novo.",
      success: "Orçamento reaberto.", run: ({ id }) => proposalsApi.reopen(id) },
    { label: "Cancelar orçamento", icon: "pi pi-times-circle", severity: "danger", permission: "sales.update", visible: open,
      confirm: "Cancelar este orçamento? O cliente não consegue mais aceitar.", success: "Orçamento cancelado.",
      run: ({ id }) => proposalsApi.cancel(id) },
  ],
});
