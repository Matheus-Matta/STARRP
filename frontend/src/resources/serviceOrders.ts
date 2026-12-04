import { defineComponent, h } from "vue";

import { serviceOrdersApi } from "@/api/serviceOrders";
import ServiceOrderDialog, { type ServiceOrderDialogMode } from "@/components/serviceOrders/ServiceOrderDialog.vue";
import ServiceOrderPanel from "@/components/serviceOrders/ServiceOrderPanel.vue";
import { openPrint } from "@/utils/print";

import { choices, defineResource, type FormActionContext } from "./types";

export const serviceOrderStatus = choices({
  received: "Entrada", bench: "Em bancada", waiting: "Aguardando aprovação", approved: "Em execução",
  ready: "Pronto para retirada", pickup: "Aguardando retirada", delivered: "Entregue", discarded: "Descartado",
  cancelled: "Cancelado",
});
const tones = { received: "info", bench: "brand", waiting: "warning", approved: "brand", ready: "success", pickup: "warning",
                delivered: "neutral", discarded: "danger", cancelled: "neutral" } as const;
export const serviceOrderOutcome = choices({ repaired: "Serviço feito", no_repair: "Sem conserto", declined: "Orçamento recusado" });

type Values = Record<string, unknown>;
const is = (...statuses: string[]) => (v: Values) => statuses.includes(String(v.status));
const hasItems = (v: Values) => Array.isArray(v.items) && v.items.length > 0;
/** Um diálogo para cada decisão (o mesmo componente, no modo da ação). */
const dialog = (mode: ServiceOrderDialogMode) => defineComponent({
  props: { ctx: { type: Object as () => FormActionContext, required: true } },
  emits: ["done"],
  setup: (props, { emit }) => () => h(ServiceOrderDialog, { ctx: props.ctx, mode, onDone: () => emit("done") }),
});

/**
 * Ordens de serviço (assistência técnica, oficina, costura, manutenção — qualquer serviço em que o cliente deixa algo):
 * ENTRADA (o que é, defeito relatado, acessórios, estado, quem recebeu) → BANCADA (histórico do técnico, arquivado e
 * pesquisável) → ORÇAMENTO (peças e mão de obra do catálogo; aprovação pelo link do Orçamento ou no balcão) → SAÍDA
 * (pronto e retirado, ou sem conserto aguardando o dono até o prazo, e descarte só com autorização).
 */
export const serviceOrders = defineResource({
  name: "ordens-de-servico",
  title: "Ordens de serviço",
  singular: "ordem de serviço",
  endpoint: "/service-orders/",
  permission: "service_orders",
  module: "service_orders",
  storePicker: true,
  icon: "pi pi-wrench",
  group: "Serviços",
  searchable: true,
  ordering: "-created_at",
  columns: [
    { key: "number", label: "OS", width: "70px" },
    { key: "item", label: "Equipamento", title: true },
    { key: "customer_name", label: "Cliente" },
    { key: "status", label: "Situação", type: "tag", map: serviceOrderStatus.map, tones },
    { key: "assignee_name", label: "Técnico", sortable: false },
    { key: "total", label: "Orçamento", type: "money", sortable: false },
    { key: "created_at", label: "Entrada", type: "date" },
    { key: "pickup_deadline", label: "Retirar até", type: "date" },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: serviceOrderStatus.options },
    { name: "outcome", label: "Desfecho", type: "select", options: serviceOrderOutcome.options },
    { name: "overdue", label: "Prazo de retirada vencido", type: "boolean" },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" } },
  ],
  sections: {
    "Cliente e equipamento": { icon: "pi pi-sign-in", description: "Quem deixou, o que deixou e até quando." },
    "Defeito e estado": { icon: "pi pi-exclamation-circle", description: "O que o cliente relatou, como chegou e o que veio junto." },
    Orçamento: { icon: "pi pi-file-edit", description: "Diga se tem conserto e quanto é: o diagnóstico e as peças e a mão de obra do catálogo." },
  },
  fields: [
    // O técnico responsável é o da aba Compartilhamento (ou quem leva para a bancada).
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" }, required: true, creatable: true,
      section: "Cliente e equipamento", span: 3 },
    { name: "item", label: "Equipamento / objeto", type: "text", required: true, section: "Cliente e equipamento", span: 3,
      placeholder: "Ex.: Notebook, Celular, Relógio, Vestido" },
    { name: "brand", label: "Marca", type: "text", section: "Cliente e equipamento", span: 2 },
    { name: "model_name", label: "Modelo", type: "text", section: "Cliente e equipamento", span: 2 },
    { name: "serial", label: "Nº de série / identificação", type: "text", section: "Cliente e equipamento", span: 2 },
    { name: "expected_at", label: "Previsão de entrega", type: "date", section: "Cliente e equipamento", span: 2 },
    { name: "pickup_days", label: "Prazo para retirada (dias)", type: "number", default: 90, min: 0, max: 3650,
      section: "Cliente e equipamento", span: 2, hint: "Depois de pronto ou sem conserto." },
    { name: "reported_problem", label: "Defeito relatado pelo cliente", type: "textarea", required: true, section: "Defeito e estado",
      span: 3, rows: 5, placeholder: "Nas palavras do cliente: o que acontece, desde quando, se caiu ou molhou…" },
    { name: "condition", label: "Estado na entrada", type: "textarea", section: "Defeito e estado", span: 3, rows: 5,
      placeholder: "Riscos, trincas, marcas, peças faltando, se liga ou não…" },
    { name: "accessories", label: "Acessórios que vieram junto", type: "tags", section: "Defeito e estado", full: true,
      hint: "Digite e tecle Enter: carregador, cabo, capa, chip, cartão de memória…" },
    { name: "diagnosis", label: "Diagnóstico", type: "textarea", section: "Orçamento", full: true, rows: 4,
      hint: "O que o cliente lê no orçamento. Os detalhes da bancada vão no histórico." },
    { name: "items", label: "Peças e mão de obra", type: "service-order-items", default: [], section: "Orçamento" },
  ],
  // Orçada em diante, só pelas ações (e pelo histórico de bancada): o que o cliente aprovou não muda por baixo.
  lockedWhen: (v) => Boolean(v.status) && !["received", "bench"].includes(String(v.status)),
  summary: ServiceOrderPanel,
  formActions: [
    { label: "Comprovante de entrada", icon: "pi pi-print", severity: "secondary", run: async ({ id }) => openPrint("os", id) },
    { label: "Levar para a bancada", icon: "pi pi-wrench", permission: "service_orders.update", visible: is("received"),
      success: "Na bancada.", run: ({ id }) => serviceOrdersApi.start(id) },
    { label: "Enviar orçamento", icon: "pi pi-send", permission: "service_orders.update", module: "proposals",
      visible: (v) => is("received", "bench")(v) && hasItems(v), dialog: dialog("quote") },
    { label: "Aprovado pelo cliente", icon: "pi pi-check", severity: "success", permission: "service_orders.update",
      visible: (v) => is("received", "bench", "waiting")(v) && hasItems(v), dialog: dialog("approve") },
    { label: "Revisar orçamento", icon: "pi pi-pencil", severity: "secondary", permission: "service_orders.update",
      visible: is("waiting"), confirm: "Voltar a mexer no orçamento? O link enviado ao cliente deixa de valer.",
      success: "Orçamento em revisão.", run: ({ id }) => serviceOrdersApi.revise(id) },
    { label: "Serviço pronto", icon: "pi pi-check-circle", severity: "success", permission: "service_orders.update",
      visible: is("approved"), confirm: "Serviço concluído? O cliente passa a ter o prazo para retirar.",
      success: "Pronto para retirada.", run: ({ id }) => serviceOrdersApi.finish(id) },
    { label: "Sem conserto / recusado", icon: "pi pi-times-circle", severity: "secondary", permission: "service_orders.update",
      visible: is("received", "bench", "waiting"), dialog: dialog("close") },
    { label: "Registrar retirada", icon: "pi pi-sign-out", permission: "service_orders.update", visible: is("ready", "pickup"),
      dialog: dialog("deliver") },
    { label: "Comprovante de saída", icon: "pi pi-print", severity: "secondary", visible: is("ready", "pickup", "delivered"),
      run: async ({ id }) => openPrint("os", id, { via: "saida" }) },
    { label: "Descartar", icon: "pi pi-trash", severity: "danger", permission: "service_orders.update",
      visible: (v) => is("ready", "pickup")(v) && Boolean(v.overdue), dialog: dialog("discard") },
    { label: "Cancelar OS", icon: "pi pi-ban", severity: "danger", permission: "service_orders.update",
      visible: is("received", "bench", "waiting"), dialog: dialog("cancel") },
  ],
});
