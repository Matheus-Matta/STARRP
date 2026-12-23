import { defineAsyncComponent } from "vue";

import {
  affiliateOrdersApi, commissionKinds, commissionSituation, commissionTones, orderStatus, orderTones,
} from "@/api/affiliates";

import { customers, personType } from "./partners";
import { proposals } from "./proposals";
import { defineResource, type FieldDef, yesNo } from "./types";

const AffiliatePanel = defineAsyncComponent(() => import("@/components/affiliates/AffiliatePanel.vue"));
const AffiliatePayoutDialog = defineAsyncComponent(() => import("@/components/affiliates/AffiliatePayoutDialog.vue"));
const AffiliateAddressDialog = defineAsyncComponent(() => import("@/components/affiliates/AffiliateAddressDialog.vue"));

const isCompany = (v: Record<string, unknown>) => v.person_type === "J";

const commissionColumns = [
  { key: "created_at", label: "Quando", type: "datetime" as const },
  { key: "kind", label: "Origem", type: "tag" as const, map: commissionKinds },
  { key: "description", label: "Descrição", title: true },
  { key: "customer_name", label: "Cliente" },
  { key: "base_amount", label: "Base", type: "money" as const },
  { key: "rate", label: "%", type: "percent" as const },
  { key: "amount", label: "Comissão", type: "money" as const, total: true },
  { key: "available_on", label: "Libera em", type: "date" as const },
  { key: "situation", label: "Situação", type: "tag" as const, map: commissionSituation, tones: commissionTones, sortable: false },
];

/**
 * Afiliados (equipe): quem indica clientes e ganha comissão. O código vai no PDV; o login (opcional) abre o painel
 * do afiliado, onde ele acompanha as comissões e, com o módulo de orçamentos, faz orçamentos para os clientes dele.
 */
export const affiliates = defineResource({
  name: "afiliados",
  title: "Afiliados",
  singular: "afiliado",
  endpoint: "/affiliates/",
  permission: "affiliates",
  module: "affiliates",
  icon: "pi pi-share-alt",
  group: "Afiliação",
  searchable: true,
  ordering: "name",
  summary: AffiliatePanel,
  columns: [
    { key: "name", label: "Nome", title: true },
    { key: "code", label: "Código" },
    { key: "sale_percent", label: "% venda", type: "percent" },
    { key: "recurring_percent", label: "% mensalidade", type: "percent" },
    { key: "login", label: "Login", sortable: false },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  filters: [
    { name: "person_type", label: "Tipo", type: "select", options: personType.options },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  sections: {
    Identificação: { icon: "pi pi-id-card", description: "Pessoa física (CPF) ou jurídica (CNPJ, com razão social). O documento e o Pix servem para o pagamento." },
    Comissão: { icon: "pi pi-percentage", description: "A venda é do afiliado pelo código no PDV, pelo campo na venda, pelo orçamento dele ou porque ele indicou o cliente (pelo prazo abaixo). Na garantia a comissão fica \"a liberar\"; devolução nesse prazo anula." },
    Login: { icon: "pi pi-lock", description: "Opcional. Com login, o afiliado entra no sistema e vê só o painel dele (e os orçamentos e clientes dele, se a conta tem o módulo de orçamentos). Conta como usuário do plano." },
  },
  fields: [
    { name: "person_type", label: "Tipo", type: "segmented", options: personType.options, default: "F", section: "Identificação", span: 3 },
    { name: "document", label: "CPF / CNPJ", type: "document", section: "Identificação", span: 3 },
    { name: "name", label: "Nome / nome fantasia", type: "text", required: true, section: "Identificação", span: 4 },
    { name: "code", label: "Código", type: "text", required: true, section: "Identificação", span: 2, maxLength: 20,
      placeholder: "JOAO10", hint: "O cliente diz no caixa. Letras e números." },
    { name: "legal_name", label: "Razão social", type: "text", section: "Identificação", visible: isCompany, span: 6 },
    { name: "email", label: "E-mail", type: "email", section: "Identificação", span: 3 },
    { name: "phone", label: "Telefone", type: "phone", section: "Identificação", span: 3 },
    { name: "pix_key", label: "Chave Pix", type: "text", section: "Identificação", span: 3 },
    { name: "store", label: "Filial", type: "relation", relation: { endpoint: "/stores/" }, required: true,
      section: "Identificação", span: 3, hint: "A do login e dos orçamentos que ele faz." },
    { name: "sale_percent", label: "% sobre a venda de produtos", type: "percent", default: "5", section: "Comissão", span: 3,
      hint: "Sobre o valor líquido (sem frete)." },
    { name: "recurring_percent", label: "% sobre cada mensalidade", type: "percent", default: "10", section: "Comissão", span: 3,
      hint: "Recebida (sem juros e multa)." },
    { name: "recurring_months", label: "Por quantas mensalidades", type: "number", default: 0, min: 0, max: 600,
      section: "Comissão", span: 2, hint: "0 = enquanto durar." },
    { name: "customer_days", label: "Prazo do cliente indicado (dias)", type: "number", default: 365, min: 0, max: 3650,
      section: "Comissão", span: 2, hint: "0 = sempre." },
    { name: "hold_days", label: "Garantia (dias)", type: "number", default: 7, min: 0, max: 365, section: "Comissão", span: 2,
      hint: "Até liberar para pagar." },
    { name: "is_active", label: "Ativo", type: "boolean", default: true, section: "Comissão",
      hint: "Desligado: não ganha mais e o login para de entrar." },
    { name: "notes", label: "Observações", type: "textarea", full: true, section: "Comissão" },
    { name: "username", label: "Usuário do login", type: "text", section: "Login", span: 3,
      hint: "Preencha para criar o login (ou trocar o usuário)." },
    { name: "password", label: "Senha", type: "password", section: "Login", span: 3,
      hint: "Inicial, ou nova para trocar. Vazio = não muda." },
  ],
  formActions: [
    { label: "Pagar comissões", icon: "pi pi-wallet", severity: "success", permission: "affiliates.manage", module: "finance",
      dialog: AffiliatePayoutDialog },
  ],
  views: [
    { name: "comissoes", label: "Comissões", icon: "pi pi-percentage",
      list: { endpoint: "/affiliate-commissions/", params: (id) => ({ affiliate: id }), columns: commissionColumns,
              ordering: "-created_at", rowLink: (row) => (row.sale ? `/cadastros/vendas/${row.sale}` : "") } },
    { name: "clientes", label: "Clientes indicados", icon: "pi pi-users", permission: "partners.view",
      list: { endpoint: "/customers/", params: (id) => ({ affiliate: id }), ordering: "name",
              columns: [{ key: "name", label: "Nome" }, { key: "phone", label: "Telefone" },
                        { key: "affiliated_at", label: "Indicado em", type: "date" }],
              rowLink: (row) => `/cadastros/clientes/${row.id}` } },
  ],
});

export const affiliateCommissions = defineResource({
  name: "comissoes-de-afiliados",
  title: "Comissões de afiliados",
  singular: "comissão",
  feminine: true,
  endpoint: "/affiliate-commissions/",
  permission: "affiliates",
  module: "affiliates",
  icon: "pi pi-percentage",
  group: "Afiliação",
  readOnly: true,
  creatable: false,
  searchable: true,
  ordering: "-created_at",
  rowLink: (row) => `/cadastros/afiliados/${row.affiliate}`,
  columns: [{ key: "affiliate_name", label: "Afiliado" }, ...commissionColumns],
  filters: [
    { name: "affiliate", label: "Afiliado", type: "relation", relation: { endpoint: "/affiliates/" } },
    { name: "kind", label: "Origem", type: "select", options: Object.entries(commissionKinds).map(([value, label]) => ({ value, label })) },
    { name: "status", label: "Situação", type: "select", options: [
      { value: "pending", label: "A pagar" }, { value: "paid", label: "Paga" }, { value: "cancelled", label: "Cancelada" }] },
    { name: "created_at", label: "Quando", type: "daterange" },
  ],
  fields: [],
});

/** Menu Afiliação: as vendas que tiveram afiliado (código no PDV, campo na venda ou cliente indicado). Abre a venda. */
export const affiliateSales = defineResource({
  name: "vendas-de-afiliados",
  title: "Vendas de afiliados",
  singular: "venda",
  feminine: true,
  endpoint: "/sales/",
  permission: "sales",
  requires: "affiliates.view",
  module: "affiliates",
  icon: "pi pi-shopping-cart",
  group: "Afiliação",
  readOnly: true,
  creatable: false,
  deletable: false,
  ordering: "-completed_at",
  params: { affiliate__isnull: "false", status: "completed" },
  rowLink: (row) => `/cadastros/vendas/${row.id}`,
  columns: [
    { key: "number", label: "Nº", title: true, width: "120px" },
    { key: "completed_at", label: "Data", type: "datetime" },
    { key: "affiliate_name", label: "Afiliado" },
    { key: "customer_name", label: "Cliente" },
    { key: "seller_name", label: "Vendedor" },
    { key: "total", label: "Total", type: "money", total: true },
  ],
  filters: [
    { name: "affiliate", label: "Afiliado", type: "relation", relation: { endpoint: "/affiliates/" } },
    { name: "customer", label: "Cliente", type: "relation", relation: { endpoint: "/customers/" } },
    { name: "completed_at__date", label: "Período", type: "daterange" },
  ],
  fields: [],
});

/** Menu Afiliação: os clientes com afiliado que indicou. Abre o cadastro do cliente. */
export const referredCustomers = defineResource({
  name: "indicados",
  title: "Clientes indicados",
  singular: "cliente",
  endpoint: "/customers/",
  permission: "partners",
  requires: "affiliates.view",
  module: "affiliates",
  icon: "pi pi-users",
  group: "Afiliação",
  readOnly: true,
  creatable: false,
  deletable: false,
  searchable: true,
  ordering: "-affiliated_at",
  params: { affiliate__isnull: "false" },
  rowLink: (row) => `/cadastros/clientes/${row.id}`,
  columns: [
    { key: "name", label: "Nome", title: true, sortable: true },
    { key: "affiliate_name", label: "Afiliado que indicou", sortable: false },
    { key: "affiliated_at", label: "Indicado em", type: "date", sortable: true },
    { key: "phone", label: "Telefone" },
    { key: "email", label: "E-mail" },
  ],
  filters: [
    { name: "affiliate", label: "Afiliado", type: "relation", relation: { endpoint: "/affiliates/" } },
  ],
  fields: [],
});

// ── O login do afiliado: as mesmas rotas, só o que é dele (o servidor filtra e fixa o afiliado) ────────────────

const PORTAL = "affiliate_portal";
const portalFields: FieldDef[] = customers.fields
  .filter((f) => ["person_type", "document", "name", "legal_name", "phone", "email", "notes", "addresses",
                  "billing_same_as_delivery"].includes(f.name));

/** A base de clientes da loja, para o afiliado: vê todos, edita só os que ele cadastrou (`can_edit`, o servidor confere);
 *  nos outros, só acrescenta endereço (a entrega do pedido). */
export const myCustomers = defineResource({
  ...customers,
  name: "meus-clientes",
  title: "Clientes",
  permission: PORTAL,
  module: "affiliates",
  group: "Afiliado",
  importable: undefined,
  summary: undefined,
  tagScope: undefined,
  views: [],
  lockedWhen: (v) => v.can_edit === false,
  formActions: [
    { label: "Adicionar endereço", icon: "pi pi-map-marker", permission: `${PORTAL}.update`,
      visible: (v) => v.can_edit === false, dialog: AffiliateAddressDialog },
  ],
  deletable: false,
  columns: [
    { key: "name", label: "Nome", sortable: true },
    { key: "document", label: "CPF / CNPJ" },
    { key: "phone", label: "Telefone" },
    { key: "email", label: "E-mail" },
    { key: "can_edit", label: "Cadastrado por mim", type: "boolean", sortable: false },
  ],
  filters: [],
  fields: portalFields,
});

export const myProposals = defineResource({
  ...proposals,
  name: "meus-orcamentos",
  title: "Meus orçamentos",
  permission: PORTAL,
  group: "Afiliado",
  deletable: false,
  storePicker: false,
  // Cliente novo direto no campo: abre o cadastro "Clientes" do afiliado (o que ele pode criar).
  fields: proposals.fields.map((f) => (f.name === "customer" ? { ...f, creatable: true } : f)),
  formActions: (proposals.formActions ?? [])
    .filter((a) => a.permission === "sales.update")
    .map((a) => ({ ...a, permission: `${PORTAL}.update` })),
});

/** Os pedidos e vendas do afiliado: os que ele montou (a loja recebe no PDV) e as vendas com o código dele.
 *  Novo pedido é uma tela própria (`/afiliado/novo-pedido`); aqui ele acompanha e desiste do que a loja não retomou. */
const goNewOrder = async () => (await import("@/router")).router.push("/afiliado/novo-pedido");
const orderItems = (v: Record<string, unknown>) => (Array.isArray(v.items) ? v.items : []) as Record<string, unknown>[];

export const myOrders = defineResource({
  name: "meus-pedidos",
  title: "Meus pedidos",
  singular: "pedido",
  endpoint: "/affiliate-portal/orders/",
  permission: PORTAL,
  module: "affiliates",
  icon: "pi pi-shopping-cart",
  group: "Afiliado",
  readOnly: true,
  creatable: false,
  deletable: false,
  searchable: true,
  ordering: "-created_at",
  columns: [
    { key: "number", label: "Nº", title: true, width: "100px" },
    { key: "created_at", label: "Quando", type: "datetime" },
    { key: "customer_name", label: "Cliente", sortable: false },
    { key: "total", label: "Total", type: "money", total: true },
    { key: "status", label: "Situação", type: "tag", map: orderStatus, tones: orderTones, sortable: false },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: Object.entries(orderStatus).map(([value, label]) => ({ value, label })) },
  ],
  listActions: [
    { label: "Novo pedido", icon: "pi pi-plus", permission: `${PORTAL}.create`, run: goNewOrder },
  ],
  display: {
    badges: (v) => [{ label: orderStatus[String(v.status)] ?? "", tone: orderTones[String(v.status) as keyof typeof orderTones] }],
    stats: [
      { label: "Total", icon: "pi pi-wallet", type: "money", value: (v) => v.total },
      { label: "Itens", icon: "pi pi-list", value: (v) => orderItems(v).length },
    ],
    sections: [
      { title: "Pedido", icon: "pi pi-shopping-cart", items: [
        { label: "Cliente", key: "customer_name" },
        { label: "CPF / CNPJ", key: "customer_document", type: "document", visible: (v) => Boolean(v.customer_document) },
        { label: "Filial", key: "store_name" },
        { label: "Criado em", key: "created_at", type: "datetime" },
        { label: "Concluído em", key: "completed_at", type: "datetime", visible: (v) => Boolean(v.completed_at) },
        { label: "Observação", key: "notes", span: "full", visible: (v) => Boolean(v.notes) },
        { label: "Motivo do cancelamento", key: "cancel_reason", span: "full", visible: (v) => Boolean(v.cancel_reason) },
      ] },
      { title: "Entrega", icon: "pi pi-truck", items: [
        { label: "Como", value: (v) => (v.delivery as { label?: string } | undefined)?.label ?? null },
        { label: "Endereço", span: "full", value: (v) => (v.delivery as { address?: string } | undefined)?.address || null },
        { label: "Prazo", value: (v) => {
          const d = v.delivery as { kind?: string; lead_days?: number | null } | undefined;
          if (d?.kind !== "delivery") return null;
          return d.lead_days ? `${d.lead_days} dia(s) útil(eis)` : "no mesmo dia";
        } },
        { label: "Frete", key: "freight", type: "money", visible: (v) => Number(v.freight) > 0 },
      ] },
      { title: "Itens", icon: "pi pi-list", description: "Preço do catálogo; a loja confirma promoções no caixa.",
        table: { rows: orderItems, empty: "Pedido sem itens.", columns: [
          { key: "description", label: "Produto", title: true }, { key: "sku", label: "SKU" },
          { key: "quantity", label: "Qtd.", type: "quantity", total: true }, { key: "unit_price", label: "Preço", type: "money" },
          { key: "total", label: "Total", type: "money", total: true },
        ] } },
    ],
  },
  formActions: [
    { label: "Cancelar pedido", icon: "pi pi-times-circle", severity: "danger", permission: `${PORTAL}.update`,
      visible: (v) => v.status === "draft" && Boolean(v.mine),
      confirm: "Cancelar este pedido? A loja deixa de vê-lo para receber.", success: "Pedido cancelado.",
      run: ({ id }) => affiliateOrdersApi.cancel(id) },
  ],
  fields: [],
});
