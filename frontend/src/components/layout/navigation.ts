/**
 * Menu da retaguarda. Os cadastros entram sozinhos (de `resources/`), agrupados
 * pelo `group` deles; telas especiais (painel, PDV) são declaradas aqui.
 * Item sem permissão ou de módulo fora do plano nem aparece.
 */
import { visibleGroups } from "@/reports/catalog";
import { resources } from "@/resources";
import type { ResourceDef } from "@/resources/types";

/** Ver o cadastro: `<área>.view` e, se ele pede, a permissão a mais (`requires`). */
export const viewPermission = (r: ResourceDef) => `${r.permission}.view${r.requires ? `&${r.requires}` : ""}`;

/** `children`: o item abre um submenu em grupos (o livro de relatórios). `section`: o item é de um bloco dentro
 *  da categoria (Promoções dentro de Catálogo), que o menu separa com um título. */
export type NavItem = { label: string; icon: string; to: string; permission?: string; module?: string; section?: string;
                        children?: { label: string; icon: string; items: NavItem[] }[] };
/** `icon`: o ícone da categoria na barra principal; `reports`: os relatórios dela (abaixo dos itens, no menu). */
export type NavGroup = { label: string; icon: string; items: NavItem[]; reports?: NavItem[] };

/** Pelo processo: vender → o que se vende → comprar → guardar → entregar → receber/pagar → fiscal → ajustes. */
const GROUP_ORDER = ["Afiliado", "Vendas", "Afiliação", "Catálogo", "Estoque", "Logística", "Financeiro", "Fiscal", "RH",
                     "Configurações"];

/** Cadastros que entram em OUTRA categoria, como um bloco separado no fim dela (o grupo deles some do menu). */
const MERGED: Record<string, string> = { Promoções: "Catálogo", Compras: "Financeiro", Serviços: "Vendas" };

/** Ícone de cada categoria na barra principal (só ícone, com o nome no tooltip). */
export const GROUP_ICONS: Record<string, string> = {
  Operação: "pi pi-th-large", Vendas: "pi pi-shopping-bag", Serviços: "pi pi-wrench", Catálogo: "pi pi-box", Promoções: "pi pi-percentage",
  Compras: "pi pi-cart-plus", Estoque: "pi pi-warehouse", Logística: "pi pi-truck", Financeiro: "pi pi-wallet",
  Fiscal: "pi pi-file", RH: "pi pi-users", Configurações: "pi pi-cog", Afiliado: "pi pi-share-alt",
  Afiliação: "pi pi-share-alt",
};

/** Em que categoria do menu cada relatório aparece (o assunto dele). Sem entrada aqui, vale a do grupo do livro. */
const REPORT_HOME_BY_GROUP: Record<string, string> = {
  Movimento: "Vendas", Mercadorias: "Catálogo", Promoções: "Catálogo", Contábil: "Financeiro", Logística: "Logística",
  Relacionamento: "Vendas", Cruzamentos: "Vendas", Serviços: "Vendas", RH: "RH", Afiliação: "Afiliação",
};
const REPORT_HOME: Record<string, string> = {
  "posicao-de-estoque": "Estoque", "entradas-e-saidas": "Estoque", "erros-de-entrada": "Estoque",
  "cruzamento-entregas": "Logística", "cruzamento-produtos": "Catálogo", "cruzamento-descontos": "Catálogo",
};
export const reportHome = (slug: string, bookGroup: string) => REPORT_HOME[slug] ?? REPORT_HOME_BY_GROUP[bookGroup] ?? "Vendas";

/** Telas especiais que FECHAM o grupo (depois dos cadastros). `account.admin` só o administrador tem. */
const FOOTERS: Record<string, NavItem[]> = {
  Vendas: [
    { label: "Fidelidade e cashback", icon: "pi pi-heart", to: "/fidelidade", permission: "account.admin" },
  ],
  Configurações: [
    { label: "Integrações", icon: "pi pi-link", to: "/integracoes", permission: "account.admin" },
    { label: "Modelos de mensagem", icon: "pi pi-envelope", to: "/modelos-de-mensagem", permission: "account.admin" },
    { label: "Configurações da conta", icon: "pi pi-cog", to: "/configuracoes", permission: "account.admin" },
    // Só na conta master (o "módulo" master vem só para ela): a gestão das contas que usam o sistema.
    { label: "Assinantes", icon: "pi pi-building", to: "/assinantes", permission: "account.admin", module: "master" },
  ],
};

/** Telas especiais que abrem o grupo (painéis), antes dos cadastros dele. */
const PANELS: Record<string, NavItem | NavItem[]> = {
  // O login do afiliado: só ele tem `affiliate_portal` (nenhum cargo da equipe recebe). O pedido novo é uma tela
  // própria (ele monta, a loja recebe no PDV).
  Afiliado: [
    { label: "Painel do afiliado", icon: "pi pi-share-alt", to: "/afiliado", permission: "affiliate_portal.view",
      module: "affiliates" },
    { label: "Novo pedido", icon: "pi pi-plus", to: "/afiliado/novo-pedido", permission: "affiliate_portal.create",
      module: "affiliates" },
  ],
  Estoque: { label: "Painel de estoque", icon: "pi pi-warehouse", to: "/estoque", permission: "stock.view", module: "stock" },
  Financeiro: { label: "Painel financeiro", icon: "pi pi-chart-line", to: "/financeiro", permission: "finance.view",
                module: "finance" },
};

export function buildNavigation(can: (code?: string) => boolean, hasModule: (m?: string) => boolean): NavGroup[] {
  const groups: NavGroup[] = [
    {
      label: "Operação",
      icon: GROUP_ICONS.Operação!,
      items: [
        { label: "Painel", icon: "pi pi-th-large", to: "/" },
        { label: "PDV", icon: "pi pi-shopping-cart", to: "/pdv", permission: "sales.manage" },
      ],
    },
  ];
  for (const name of GROUP_ORDER) {
    const items = resources
      .filter((r) => r.group === name)
      .map((r) => ({ label: r.title, icon: r.icon, to: `/cadastros/${r.name}`, permission: viewPermission(r),
                     module: r.module }));
    const merged = Object.entries(MERGED).filter(([, into]) => into === name).flatMap(([from]) => resources
      .filter((r) => r.group === from)
      .map((r) => ({ label: r.title, icon: r.icon, to: `/cadastros/${r.name}`, permission: viewPermission(r),
                     module: r.module, section: from })));
    groups.push({ label: name, icon: GROUP_ICONS[name] ?? "pi pi-folder", items: [...[PANELS[name] ?? []].flat(), ...items,
                                       ...(FOOTERS[name] ?? []), ...merged] });
  }
  // Relatórios: cada um na categoria do assunto dele (abaixo dos itens). Em Operação fica também o item
  // "Relatórios" com o livro inteiro, para a busca rápida, o painel e o app.
  const book = visibleGroups(can, hasModule);
  for (const g of book) {
    for (const r of g.reports) {
      const home = groups.find((x) => x.label === reportHome(r.slug, g.label));
      if (home) (home.reports ??= []).push({ label: r.title, icon: r.icon, to: `/relatorios/${r.slug}` });
    }
  }
  if (book.length) {
    groups[0]!.items.splice(1, 0, {
      label: "Relatórios", icon: "pi pi-chart-pie", to: "/relatorios",
      children: book.map((g) => ({ label: g.label, icon: g.icon, items: g.reports.map((r) => ({
        label: r.title, icon: r.icon, to: `/relatorios/${r.slug}` })) })),
    });
  }
  // Login do afiliado (só ele tem `affiliate_portal`): só o grupo dele. O catálogo que ele vê (para montar orçamento)
  // não vira menu de Catálogo, Estoque e Configurações.
  const affiliate = can("affiliate_portal.view");
  return groups
    .filter((g) => !affiliate || g.label === "Afiliado")
    .map((g) => ({ ...g, items: g.items.filter((i) => can(i.permission) && hasModule(i.module)) }))
    .filter((g) => g.items.length || g.reports?.length);
}
