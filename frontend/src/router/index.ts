/**
 * Rotas. Toda rota fora de `/login` exige sessão; as de cadastro exigem
 * `<área>.view` do cadastro. A guarda só melhora a navegação — quem barra
 * de verdade é o backend.
 */
import { createRouter, createWebHistory } from "vue-router";

import AppLayout from "@/components/layout/AppLayout.vue";
import { viewPermission } from "@/components/layout/navigation";
import { findReport, visibleGroups } from "@/reports/catalog";
import { findResource } from "@/resources";
import { useSession } from "@/stores/session";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", component: () => import("@/pages/auth/LoginPage.vue"), meta: { public: true } },
    // Esqueci minha senha e o link do e-mail (#token=...).
    { path: "/cadastro", component: () => import("@/pages/auth/RegisterPage.vue"),
      meta: { public: true, title: "Criar conta" } },
    { path: "/redefinir-senha", component: () => import("@/pages/auth/ResetPasswordPage.vue"),
      meta: { public: true, title: "Redefinir senha" } },
    // Link que o cliente recebe para avaliar a compra (sem login, fora do layout do sistema).
    { path: "/avaliar/:token", component: () => import("@/pages/public/ReviewPage.vue"), meta: { public: true, title: "Avaliar compra" } },
    { path: "/orcamento/:token", component: () => import("@/pages/public/ProposalPage.vue"), meta: { public: true, title: "Orçamento" } },
    // "Trabalhe conosco": as vagas abertas da empresa e o formulário de candidatura (sem login).
    { path: "/trabalhe-conosco/:slug", component: () => import("@/pages/public/CareersPage.vue"),
      meta: { public: true, title: "Trabalhe conosco" } },
    { path: "/vaga/:token", component: () => import("@/pages/public/JobFormPage.vue"),
      meta: { public: true, title: "Trabalhe conosco" } },
    { path: "/vaga/:token/enviada", component: () => import("@/pages/public/JobFormDonePage.vue"),
      meta: { public: true, title: "Candidatura enviada" } },
    { path: "/pdv", component: () => import("@/pages/pdv/PdvPage.vue"), meta: { permission: "sales.manage" } },
    // Documentos para imprimir/salvar PDF: fora do layout (só o papel e a barrinha de ações).
    { path: "/imprimir/:doc/:id?", component: () => import("@/pages/PrintPage.vue") },
    {
      path: "/",
      component: AppLayout,
      children: [
        { path: "", component: () => import("@/pages/DashboardPage.vue"), meta: { title: "Painel" } },
        { path: "estoque", component: () => import("@/pages/StockOverviewPage.vue"),
          meta: { title: "Painel de estoque", permission: "stock.view", module: "stock" } },
        { path: "financeiro", component: () => import("@/pages/FinanceOverviewPage.vue"),
          meta: { title: "Painel financeiro", permission: "finance.view", module: "finance" } },
        { path: "relatorios", component: () => import("@/pages/ReportsHomePage.vue"), meta: { title: "Relatórios" } },
        { path: "afiliado", component: () => import("@/pages/AffiliatePortalPage.vue"),
          meta: { title: "Painel do afiliado", permission: "affiliate_portal.view", module: "affiliates" } },
        { path: "afiliado/novo-pedido", component: () => import("@/pages/AffiliateOrderPage.vue"),
          meta: { title: "Novo pedido", permission: "affiliate_portal.create", module: "affiliates" } },
        { path: "tarefas", component: () => import("@/pages/boards/BoardsPage.vue"), meta: { title: "Tarefas", module: "boards" } },
        { path: "tarefas/:id", component: () => import("@/pages/boards/BoardPage.vue"),
          meta: { title: "Quadro", module: "boards" } },
        { path: "relatorios/:slug", component: () => import("@/pages/ReportPage.vue"), meta: { title: "Relatório" } },
        { path: "configuracoes", component: () => import("@/pages/AccountSettingsPage.vue"),
          meta: { title: "Configurações da conta", permission: "account.admin", hideCosmos: true } },
        { path: "assinantes", component: () => import("@/pages/PlatformAccountsPage.vue"),
          meta: { title: "Assinantes", permission: "account.admin", module: "master" } },
        { path: "fidelidade", component: () => import("@/pages/LoyaltyPage.vue"),
          meta: { title: "Fidelidade e cashback", permission: "account.admin" } },
        { path: "modelos-de-mensagem", component: () => import("@/pages/MessageTemplatesPage.vue"),
          meta: { title: "Modelos de mensagem", permission: "account.admin" } },
        { path: "integracoes", component: () => import("@/pages/IntegrationsPage.vue"),
          meta: { title: "Integrações", permission: "account.admin" } },
        // Endereços antigos (Lojas → Filiais, documentos de estoque → entradas e saídas): links salvos continuam abrindo.
        { path: "cadastros/lojas/:rest(.*)*",
          redirect: (to) => ({ path: ["/cadastros/filiais", ...[to.params.rest ?? []].flat()].join("/"), query: to.query }) },
        { path: "cadastros/documentos-de-estoque/:rest(.*)*",
          redirect: (to) => ({ path: ["/cadastros/entradas-e-saidas", ...[to.params.rest ?? []].flat()].join("/"),
                               query: to.query }) },
        { path: "cadastros/:resource", component: () => import("@/pages/ResourceListPage.vue") },
        { path: "cadastros/:resource/:id", component: () => import("@/pages/ResourceFormPage.vue") },
        { path: "cadastros/:resource/:id/:view", component: () => import("@/pages/ResourceViewPage.vue") },
        { path: "sem-acesso", component: () => import("@/pages/NoAccessPage.vue"), meta: { title: "Sem acesso" } },
        { path: ":pathMatch(.*)*", component: () => import("@/pages/NoAccessPage.vue"), meta: { notFound: true, title: "Não encontrada" } },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  const session = useSession();
  if (to.meta.public) return true;
  if (!session.loaded || !session.isAuthenticated) await session.load();
  if (!session.isAuthenticated) return { path: "/login", query: { next: to.fullPath } };
  // Vendedor e caixa: o "início" deles é o PDV (não o painel da retaguarda).
  if (to.path === "/" && session.pdvFirst) return { path: "/pdv" };
  // Afiliado: o "início" dele é o painel dele (o painel da loja não é para ele).
  if (to.path === "/" && session.me?.affiliate) return { path: "/afiliado" };
  // O livro e cada relatório respeitam a permissão específica da área.
  if (to.path === "/relatorios" && !visibleGroups(session.can, session.hasModule).length) return { path: "/sem-acesso" };
  if (typeof to.params.slug === "string") {
    const report = findReport(to.params.slug);
    if (!report || !session.can(report.permission) || !session.hasModule(report.module)) return { path: "/sem-acesso" };
  }

  const resourceName = to.params.resource as string | undefined;
  if (resourceName) {
    const resource = findResource(resourceName);
    if (!resource) return { path: "/sem-acesso" };
    if (!session.can(viewPermission(resource)) || !session.hasModule(resource.module)) return { path: "/sem-acesso" };
  }
  const permission = to.meta.permission as string | undefined;
  if (permission && !session.can(permission)) return { path: "/sem-acesso" };
  if (to.meta.module && !session.hasModule(to.meta.module as string)) return { path: "/sem-acesso" };
  return true;
});
