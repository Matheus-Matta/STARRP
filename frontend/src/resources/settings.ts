import { defineAsyncComponent } from "vue";

import { choices, defineResource, UFS, yesNo } from "./types";

const StoreFiscalView = defineAsyncComponent(() => import("@/components/fiscal/StoreFiscalView.vue"));
const CashShiftHistory = defineAsyncComponent(() => import("@/components/finance/CashShiftHistory.vue"));

export const paymentKind = choices({
  cash: "Dinheiro", credit_card: "Crédito", debit_card: "Débito", pix: "PIX", voucher: "Vale-refeição",
  store_credit: "Vale-troca", installment_plan: "Crediário", bank_slip: "Boleto", other: "Outro",
});

const storeKind = choices({
  headquarters: "Matriz", regional: "Regional", branch: "Filial", distribution: "Centro de distribuição",
});

/** Filiais (no banco, "Store"). Em árvore: a matriz abre e mostra quem responde a ela. */
export const stores = defineResource({
  name: "filiais",
  title: "Filiais",
  singular: "filial",
  feminine: true,
  endpoint: "/stores/",
  permission: "settings",
  icon: "pi pi-building",
  group: "Configurações",
  tree: { parent: "parent" },
  columns: [
    { key: "name", label: "Nome", title: true },
    { key: "kind", label: "Tipo", type: "tag", map: storeKind.map,
      tones: { headquarters: "brand", regional: "info", branch: "neutral", distribution: "warning" } },
    { key: "parent_name", label: "Responde a" },
    { key: "cnpj", label: "CNPJ" },
    { key: "city", label: "Cidade" },
    { key: "is_active", label: "Ativa", type: "boolean" },
  ],
  filters: [
    { name: "kind", label: "Tipo", type: "select", options: storeKind.options },
    { name: "state", label: "UF", type: "select", options: UFS },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  // Três abas fixas (Filial, Empresa e endereço, Operação) + a aba Nota fiscal. Cada seção diz para que serve.
  sections: {
    Identificação: { tab: "Filial", icon: "pi pi-building", description: "Como a filial aparece no seletor do topo, "
      + "nos relatórios e no cupom." },
    Hierarquia: { tab: "Filial", icon: "pi pi-sitemap", description: "A quem esta unidade responde: a filial responde à "
      + "regional, a regional à matriz. Vazio = topo da rede." },
    Contato: { tab: "Filial", icon: "pi pi-phone", description: "Sai no cupom e nas impressões." },
    Empresa: { tab: "Empresa e endereço", icon: "pi pi-briefcase", description: "Dados da empresa desta unidade. "
      + "Ambiente, CSC e certificado ficam na aba Nota fiscal." },
    Endereço: { tab: "Empresa e endereço", icon: "pi pi-map-marker", description: "Digite o CEP: o resto se preenche. "
      + "O código IBGE é obrigatório para emitir nota." },
    Regras: { tab: "Operação", icon: "pi pi-cog", description: "Como esta filial trabalha. As regras são compartilhadas: "
      + "várias filiais usam a mesma e a filial diferente escolhe outra. Vazio = a padrão da conta." },
    Caixa: { tab: "Operação", icon: "pi pi-lock", description: "Aprova sangria, suprimento, abertura e fechamento com "
      + "diferença, desconto e cancelamento no PDV sem o gerente presente." },
  },
  fields: [
    { name: "name", label: "Nome fantasia", type: "text", required: true, section: "Identificação", span: 4,
      placeholder: "Ex.: Loja Centro" },
    { name: "is_active", label: "Ativa", type: "boolean", default: true, section: "Identificação", span: 2 },
    { name: "kind", label: "Tipo de unidade", type: "segmented", options: storeKind.options, default: "branch",
      section: "Identificação", full: true },
    { name: "parent", label: "Responde a", type: "relation", relation: { endpoint: "/stores/" }, section: "Hierarquia",
      span: 4 },
    { name: "phone", label: "Telefone", type: "phone", section: "Contato", span: 2 },
    { name: "email", label: "E-mail", type: "email", section: "Contato", span: 4 },
    { name: "legal_name", label: "Razão social", type: "text", section: "Empresa", span: 4 },
    { name: "cnpj", label: "CNPJ", type: "document", section: "Empresa", span: 2 },
    { name: "state_registration", label: "Inscrição estadual", type: "text", section: "Empresa", span: 2 },
    { name: "municipal_registration", label: "Inscrição municipal", type: "text", section: "Empresa", span: 2 },
    { name: "fiscal_config", label: "Dados fiscais (emitente)", type: "relation", relation: { endpoint: "/fiscal/configs/" },
      section: "Empresa", span: 2, hint: "Vazio: a aba Nota fiscal cria pelo CNPJ desta filial." },
    { name: "zip_code", label: "CEP", type: "cep", section: "Endereço", span: 2 },
    { name: "street", label: "Logradouro", type: "text", section: "Endereço", span: 4 },
    { name: "number", label: "Número", type: "text", section: "Endereço", span: 1 },
    { name: "complement", label: "Complemento", type: "text", section: "Endereço", span: 2 },
    { name: "district", label: "Bairro", type: "text", section: "Endereço", span: 3 },
    { name: "city", label: "Cidade", type: "text", section: "Endereço", span: 3 },
    { name: "state", label: "UF", type: "select", options: UFS, section: "Endereço", span: 1 },
    { name: "city_ibge", label: "Código IBGE", type: "text", format: "ibge", section: "Endereço", span: 2 },
    { name: "rule", label: "Regras da filial", type: "relation", relation: { endpoint: "/stores/rules/" }, section: "Regras",
      span: 2, hint: "PDV, caixa e venda." },
    { name: "logistics_rule", label: "Regras de logística", type: "relation", relation: { endpoint: "/logistics/rules/" },
      section: "Regras", span: 2, hint: "Recebimento e conferência." },
    { name: "stock_rule", label: "Regras de estoque", type: "relation", relation: { endpoint: "/stock/rules/" },
      section: "Regras", span: 2, hint: "Lotes, vencidos e saldo negativo." },
    { name: "cash_action_password", label: "Senha de aprovação do caixa", type: "password", section: "Caixa", span: 3,
      hint: "Em branco mantém a atual." },
  ],
  views: [
    { name: "nota-fiscal", label: "Nota fiscal", icon: "pi pi-receipt", permission: "fiscal.view", module: "base",
      description: "Ambiente, CSC e certificado A1 da emissão de NFC-e/NF-e, com a conferência do que falta.",
      component: StoreFiscalView },
  ],
});

export const users = defineResource({
  name: "usuarios",
  title: "Usuários",
  singular: "usuário",
  endpoint: "/users/",
  permission: "users",
  icon: "pi pi-user",
  group: "Configurações",
  searchable: true,
  columns: [
    { key: "username", label: "Usuário" },
    { key: "first_name", label: "Nome" },
    { key: "roles_label", label: "Perfis de acesso", sortable: false },
    { key: "all_stores", label: "Todas as filiais", type: "boolean" },
    { key: "is_seller", label: "Vendedor", type: "boolean" },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  // Tudo numa aba só: marcar "Acessa todas as filiais" ou "É vendedor" não troca a tela de lugar.
  sections: {
    Acesso: { icon: "pi pi-user", tab: "Dados do usuário" },
    Filiais: { icon: "pi pi-building", tab: "Dados do usuário" },
    Vendedor: { icon: "pi pi-shopping-cart", tab: "Dados do usuário" },
  },
  filters: [
    { name: "role", label: "Perfil de acesso", type: "relation", relation: { endpoint: "/roles/" } },
    { name: "is_seller", label: "Vendedor", type: "boolean", options: yesNo },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  fields: [
    { name: "username", label: "Usuário (login)", type: "text", required: true, section: "Acesso" },
    { name: "password", label: "Senha", type: "password", section: "Acesso", hint: "Na edição, em branco mantém a atual." },
    { name: "first_name", label: "Nome", type: "text", section: "Acesso" },
    { name: "last_name", label: "Sobrenome", type: "text", section: "Acesso" },
    { name: "email", label: "E-mail", type: "email", section: "Acesso" },
    { name: "role", label: "Perfil de acesso principal", type: "relation", required: true, relation: { endpoint: "/roles/" },
      section: "Acesso" },
    { name: "extra_roles", label: "Outros perfis de acesso (somam permissões)", type: "multirelation", default: [],
      relation: { endpoint: "/roles/", params: { is_active: "true" } }, section: "Acesso", full: true,
      hint: "Ex.: Coordenador de logística + Assistente financeiro. Vale o maior nível e o maior desconto. "
        + "Não é o cargo da empresa (esse fica no RH, no cadastro do funcionário)." },
    { name: "cosmos_enabled", label: "Exibir assistente Cosmos", type: "boolean", default: false, section: "Acesso",
      hint: "Administradores sempre veem. Para os demais, habilite aqui e dê ao perfil de acesso dele acesso normal ou total à Conversa com IA." },
    { name: "all_stores", label: "Acessa todas as filiais", type: "boolean", section: "Filiais" },
    { name: "stores", label: "Filiais que acessa", type: "multirelation", relation: { endpoint: "/stores/" },
      section: "Filiais", visible: (v) => !v.all_stores },
    { name: "default_store", label: "Filial padrão", type: "relation", relation: { endpoint: "/stores/" }, section: "Filiais" },
    { name: "is_seller", label: "É vendedor", type: "boolean", section: "Vendedor" },
    { name: "seller_code", label: "Código do vendedor", type: "text", section: "Vendedor", visible: (v) => Boolean(v.is_seller) },
    { name: "commission_percent", label: "Comissão (%)", type: "percent", section: "Vendedor", visible: (v) => Boolean(v.is_seller) },
    { name: "is_active", label: "Ativo", type: "boolean", default: true, section: "Vendedor" },
  ],
});

const ROLE_AREAS = ["Direção", "Vendas", "Estoque e compras", "Serviços", "Recursos humanos", "Logística", "Financeiro",
  "Fiscal", "Marketing", "Patrimônio", "TI", "Auditoria"].map((a) => ({ label: a, value: a }));

/**
 * Perfis de acesso (no backend, `Role`): dizem o que cada login pode fazer, por área e nível. Os do SISTEMA vêm do
 * catálogo (a conta ajusta desconto, "ativo" e a matriz); o administrador da conta também cria os PRÓPRIOS, com
 * tudo editável. Não confundir com o CARGO da empresa (RH → Cargos).
 */
export const roles = defineResource({
  name: "perfis-de-acesso",
  title: "Perfis de acesso",
  singular: "perfil de acesso",
  endpoint: "/roles/",
  permission: "users",
  icon: "pi pi-shield",
  group: "Configurações",
  accountAdminOnlyWrite: true,
  ordering: "-rank",
  searchable: true,
  columns: [
    { key: "name", label: "Perfil de acesso", title: true },
    { key: "area", label: "Área" },
    { key: "rank", label: "Nível" },
    { key: "description", label: "O que faz", sortable: false, width: "360px" },
    { key: "max_discount_percent", label: "Desconto máx.", type: "percent" },
    { key: "user_count", label: "Usuários", sortable: false },
    { key: "is_system", label: "Do sistema", type: "boolean" },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  filters: [
    { name: "area", label: "Área", type: "select", options: ROLE_AREAS },
    { name: "is_system", label: "Do sistema", type: "boolean", options: yesNo },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  sections: {
    "Perfil de acesso": { icon: "pi pi-shield", description: "O que o login pode fazer no sistema (não é o cargo da "
      + "empresa). Os do sistema só mudam desconto, ativo e permissões; para juntar áreas (ex.: logística + "
      + "financeiro), some perfis no usuário. Precisa de algo diferente? Crie um perfil novo." },
    "Ajustes da conta": { icon: "pi pi-sliders-h", description: "O que a sua empresa decide neste perfil de acesso." },
    Permissões: { icon: "pi pi-key", description: "Marque Ver, Criar, Editar e Excluir; Gerenciar liga as três permissões de escrita juntas." },
  },
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, systemLocked: true, section: "Perfil de acesso", span: 3 },
    { name: "area", label: "Área", type: "select", options: ROLE_AREAS, systemLocked: true, section: "Perfil de acesso",
      span: 2 },
    { name: "rank", label: "Nível (o maior aprova o menor)", type: "number", default: 30, required: true, min: 1, max: 95,
      systemLocked: true, section: "Perfil de acesso", span: 1,
      hint: "De 1 a 95. Referência: Vendedor 30, Operador de caixa 50, Gerente 80, Diretor 95." },
    { name: "description", label: "O que faz", type: "textarea", systemLocked: true, section: "Perfil de acesso", full: true },
    { name: "max_discount_percent", label: "Desconto máximo sem autorização (%)", type: "percent", section: "Ajustes da conta",
      span: 3 },
    { name: "is_active", label: "Ativo (pode ser atribuído)", type: "boolean", default: true, section: "Ajustes da conta", span: 3 },
    { name: "permissions", label: "Permissões", type: "permission-matrix", default: [], full: true, section: "Permissões" },
  ],
});


export const paymentMethods = defineResource({
  name: "formas-de-pagamento",
  title: "Formas de pagamento",
  singular: "forma de pagamento",
  feminine: true,
  endpoint: "/payment-methods/",
  systemData: true,
  permission: "settings",
  icon: "pi pi-credit-card",
  group: "Financeiro",
  columns: [
    { key: "name", label: "Nome" },
    { key: "kind", label: "Tipo", type: "tag", map: paymentKind.map },
    { key: "max_installments", label: "Parcelas" },
    { key: "fee_percent", label: "Taxa", type: "percent" },
    { key: "is_active", label: "Ativa", type: "boolean" },
  ],
  filters: [
    { name: "kind", label: "Tipo", type: "select", options: paymentKind.options },
    { name: "store", label: "Filial", type: "relation", relation: { endpoint: "/stores/" } },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, placeholder: "Ex.: Pix, Crédito Visa" },
    { name: "kind", label: "Tipo", type: "select", required: true, options: paymentKind.options },
    { name: "max_installments", label: "Máximo de parcelas", type: "number", default: 1 },
    { name: "fee_percent", label: "Taxa da adquirente (%)", type: "percent" },
    { name: "settlement_days", label: "Dias para receber (D+N)", type: "number", default: 0 },
    { name: "requires_reference", label: "Pede NSU/autorização", type: "boolean" },
    { name: "opens_drawer", label: "Abre a gaveta", type: "boolean" },
    { name: "position", label: "Ordem no PDV", type: "number", default: 0 },
    { name: "is_active", label: "Ativa", type: "boolean", default: true },
  ],
});

export const cashRegisters = defineResource({
  name: "caixas",
  views: [
    { name: "turnos", label: "Extratos dos turnos", icon: "pi pi-inbox", component: CashShiftHistory,
      description: "Cada abertura → fechamento do caixa, por dia. Clique para abrir o extrato do turno." },
  ],
  title: "Caixas",
  singular: "caixa",
  endpoint: "/cash/registers/",
  permission: "settings",
  icon: "pi pi-wallet",
  group: "Financeiro",
  columns: [
    { key: "code", label: "Código" },
    { key: "name", label: "Nome" },
    { key: "operator_name", label: "Operador", sortable: false },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  filters: [
    { name: "store", label: "Filial", type: "relation", relation: { endpoint: "/stores/" } },
    { name: "is_active", label: "Ativo", type: "boolean", options: yesNo },
  ],
  sections: {
    Caixa: { icon: "pi pi-wallet", description: "O caixa físico da filial (a gaveta)." },
    Operador: { icon: "pi pi-user", description: "Só ele abre, faz sangria/suprimento e fecha este caixa; o PDV já abre "
      + "nele. Um operador por caixa e um caixa por usuário. Gerente e supervisor (quem aprova) assumem qualquer caixa." },
  },
  fields: [
    { name: "code", label: "Código", type: "text", section: "Caixa", span: 2, placeholder: "Gerado pelo nome",
      hint: "Vazio = gerado pelo nome (Caixa 03 → CAIXA-03)." },
    { name: "name", label: "Nome", type: "text", required: true, section: "Caixa", span: 3, placeholder: "Ex.: Caixa 01" },
    { name: "is_active", label: "Ativo", type: "boolean", default: true, section: "Caixa", span: 2 },
    { name: "operator", label: "Operador do caixa", type: "relation", section: "Operador", span: 4,
      relation: { endpoint: "/users/", valueKey: "user_id", labelKey: "full_name", params: { is_active: "true" } },
      hint: "Quem não é o operador não vê este caixa no PDV. Quem já opera outro caixa não pode ser escolhido." },
  ],
});

export const freightKind = choices({ zip_range: "Por faixa de CEP", distance: "Por distância (km)" });

/**
 * Tabelas de frete (padrão do StarHub): por faixa de CEP (valor/prazo da faixa que contém o
 * CEP — a mais estreita ganha) ou por distância (taxa fixa + km × preço, com mínimo e
 * distância máxima; km por estrada a partir do CEP de origem). No PDV, a entrega cota
 * todas as ativas para o endereço do cliente.
 */
export const freightTables = defineResource({
  name: "tabelas-de-frete",
  title: "Tabelas de frete",
  singular: "tabela de frete",
  feminine: true,
  endpoint: "/logistics/freight-tables/",
  permission: "logistics",
  icon: "pi pi-truck",
  group: "Logística",
  searchable: true,
  columns: [
    { key: "name", label: "Nome" },
    { key: "kind", label: "Forma", type: "tag", map: freightKind.map },
    { key: "range_count", label: "Faixas" },
    { key: "price_per_km", label: "Preço/km", type: "money" },
    { key: "lead_days", label: "Prazo (dias)" },
    { key: "is_active", label: "Ativa", type: "boolean" },
  ],
  filters: [
    { name: "kind", label: "Forma", type: "select", options: freightKind.options },
    { name: "is_active", label: "Ativa", type: "boolean", options: yesNo },
  ],
  sections: {
    Tabela: { icon: "pi pi-truck", description: "Nome que o vendedor vê no PDV, a forma de cobrar e o prazo." },
    "Faixas de CEP": { icon: "pi pi-map", description: "Faixa dentro de faixa vale: a mais estreita ganha (Centro dentro de Capital)." },
    Distância: { icon: "pi pi-directions",
                 description: "Taxa fixa + km × preço, nunca abaixo do mínimo. Km por estrada a partir do CEP de origem "
                   + "(sem a rota, estimativa em linha reta × 1,3)." },
  },
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, section: "Tabela", span: 3, placeholder: "Motoboy, Caminhão…" },
    { name: "kind", label: "Forma de cobrar", type: "segmented", options: freightKind.options, default: "zip_range",
      section: "Tabela", span: 3 },
    { name: "lead_days", label: "Prazo (dias úteis)", type: "number", default: 0, section: "Tabela", span: 2 },
    { name: "store", label: "Só na filial", type: "relation", relation: { endpoint: "/stores/" }, section: "Tabela", span: 2,
      hint: "Vazio = todas as filiais." },
    { name: "position", label: "Ordem", type: "number", default: 0, section: "Tabela", span: 1 },
    { name: "is_active", label: "Ativa", type: "boolean", default: true, section: "Tabela", span: 1 },
    { name: "ranges", label: "Faixas", type: "zip-ranges", default: [], section: "Faixas de CEP", visible: (v) => v.kind !== "distance" },
    { name: "origin_zip", label: "CEP de origem", type: "cep", section: "Distância", visible: (v) => v.kind === "distance",
      hint: "De onde a entrega sai (filial ou depósito)." },
    { name: "price_per_km", label: "Preço por km", type: "money", section: "Distância", visible: (v) => v.kind === "distance" },
    { name: "fixed_fee", label: "Taxa fixa", type: "money", default: "0.00", section: "Distância", visible: (v) => v.kind === "distance" },
    { name: "min_value", label: "Valor mínimo", type: "money", default: "0.00", section: "Distância", visible: (v) => v.kind === "distance" },
    { name: "max_distance_km", label: "Distância máxima (km)", type: "measure", section: "Distância",
      visible: (v) => v.kind === "distance", hint: "Vazio = sem limite." },
  ],
});

export const metafieldOwner = choices({ product: "Produto", customer: "Cliente", sale: "Pedido" });
export const metafieldType = choices({ text: "Texto", number: "Número", boolean: "Sim/Não", select: "Lista de opções", date: "Data" });

/**
 * Campos personalizados (definições de metacampos): viram campo no formulário do produto,
 * cliente ou pedido e, no produto, linha da ficha técnica ("Tempo de montagem: 2 h").
 */
export const metafieldDefinitions = defineResource({
  name: "campos-personalizados",
  title: "Campos personalizados",
  singular: "campo personalizado",
  endpoint: "/metafield-definitions/",
  permission: "settings",
  icon: "pi pi-list-check",
  group: "Catálogo",
  searchable: true,
  columns: [
    { key: "name", label: "Campo" },
    { key: "owner", label: "Em", type: "tag", map: metafieldOwner.map },
    { key: "type", label: "Tipo", type: "tag", map: metafieldType.map },
    { key: "unit", label: "Unidade" },
    { key: "key", label: "Chave" },
    { key: "show_in_specs", label: "Ficha técnica", type: "boolean" },
    { key: "is_active", label: "Ativo", type: "boolean" },
  ],
  filters: [
    { name: "owner", label: "Em", type: "select", options: metafieldOwner.options },
    { name: "type", label: "Tipo", type: "select", options: metafieldType.options },
  ],
  sections: {
    Campo: { icon: "pi pi-list-check", description: "Nome na tela, tipo do valor e unidade (h, meses, kg)." },
    Onde: { icon: "pi pi-filter", description: "Em que cadastro aparece. No produto, dá para limitar a categorias." },
  },
  fields: [
    { name: "name", label: "Nome", type: "text", required: true, section: "Campo", span: 3, placeholder: "Tempo de montagem" },
    { name: "type", label: "Tipo", type: "select", options: metafieldType.options, default: "text", section: "Campo", span: 2 },
    { name: "unit", label: "Unidade", type: "text", section: "Campo", span: 1, placeholder: "h" },
    { name: "options", label: "Opções da lista", type: "tags", default: [], section: "Campo", full: true,
      visible: (v) => v.type === "select", placeholder: "3 meses, 12 meses… (Enter para adicionar)" },
    { name: "help_text", label: "Ajuda", type: "text", section: "Campo", full: true,
      placeholder: "Aparece embaixo do campo, para quem preenche." },
    { name: "key", label: "Chave", type: "text", section: "Campo", span: 3,
      hint: "Gerada pelo nome. É a chave em metafields (integrações)." },
    { name: "position", label: "Ordem", type: "number", default: 0, section: "Campo", span: 1 },
    { name: "owner", label: "Aparece em", type: "segmented", options: metafieldOwner.options, default: "product", section: "Onde", span: 3 },
    { name: "show_in_specs", label: "Na ficha técnica", type: "boolean", default: true, section: "Onde", span: 2,
      visible: (v) => v.owner === "product" },
    { name: "required", label: "Obrigatório", type: "boolean", default: false, section: "Onde", span: 1 },
    { name: "is_active", label: "Ativo", type: "boolean", default: true, section: "Onde", span: 1 },
    { name: "categories", label: "Só nas categorias", type: "multirelation", relation: { endpoint: "/catalog/categories/" },
      section: "Onde", full: true, visible: (v) => v.owner === "product", hint: "Vazio = todos os produtos. As de dentro entram." },
  ],
});
