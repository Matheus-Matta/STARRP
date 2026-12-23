/** Registro de todos os cadastros. Para criar um novo, declare-o e inclua aqui. */
import { fiscalProfiles, financialAccounts, warehouses } from "./backoffice";
import { brands, categories, products, serviceRules } from "./catalog";
import { cosmosTasks } from "./cosmosTasks";
import {
  cashSessions, financialCategories, installments, payables, receivables, recurringTitles, transactions,
} from "./finance";
import { fiscalConfigs, inboundNfes, invoices } from "./fiscal";
import {
  absences, departments, employees, hrEvents, jobApplications, jobPositions, payrollCharges, recruitmentForms, vacations,
} from "./hr";
import {
  affiliateCommissions, affiliates, affiliateSales, myCustomers, myOrders, myProposals, referredCustomers,
} from "./affiliates";
import { imports } from "./imports";
import { customerGroups, customers, suppliers } from "./partners";
import { competitorPrices, priceChecks } from "./pricing";
import { proposals } from "./proposals";
import { serviceOrders } from "./serviceOrders";
import { coupons, discountTables } from "./promotions";
import { reviews } from "./reviews";
import { seoChecks } from "./seo";
import { stockAdvices } from "./stockAdvice";
import { logisticsRules, stockRules, storeRules } from "./rules";
import { sales } from "./sales";
import {
  cashRegisters, freightTables, metafieldDefinitions, paymentMethods, roles, stores, users,
} from "./settings";
import {
  labelTemplates, receivingDivergences, stockBalances, stockDocuments, stockLots, stockMovements, storageBins,
} from "./stock";
import { backgroundTasks } from "./tasks";
import { visibleResource } from "@/utils/costs";

import type { ResourceDef } from "./types";

/** A ordem aqui é a ordem dentro de cada grupo do menu (o grupo vem do `group` de cada cadastro). */
export const resources: ResourceDef[] = [
  // Vendas
  sales, proposals, priceChecks, competitorPrices, seoChecks, reviews, customers, customerGroups,
  // Afiliação (a equipe acompanha os afiliados)
  affiliates, affiliateCommissions, affiliateSales, referredCustomers,
  // Afiliado (o login do afiliado: só o que é dele)
  myOrders, myProposals, myCustomers,
  // Serviços
  serviceOrders,
  // Catálogo
  products, categories, brands, serviceRules, metafieldDefinitions,
  // Promoções
  discountTables, coupons,
  // Compras
  suppliers, inboundNfes,
  // Estoque
  stockBalances, stockMovements, stockDocuments, stockLots, stockAdvices, labelTemplates, stockRules,
  // Logística
  freightTables, warehouses, storageBins, receivingDivergences, logisticsRules,
  // Financeiro
  receivables, payables, recurringTitles, installments, transactions, cashSessions, cashRegisters, paymentMethods, financialAccounts,
  financialCategories,
  // Fiscal
  invoices, fiscalConfigs, fiscalProfiles,
  // RH
  employees, vacations, absences, hrEvents, jobPositions, departments, payrollCharges, recruitmentForms, jobApplications,
  // Configurações
  stores, storeRules, users, roles, imports, backgroundTasks, cosmosTasks,
];

const byName = new Map(resources.map((r) => [r.name, r]));

/** O cadastro pelo slug, como a pessoa logada pode ver (sem colunas de custo para quem não tem a permissão). */
export function findResource(name: string) {
  const resource = byName.get(name);
  return resource && visibleResource(resource);
}

const clean = (endpoint: string) => `/${endpoint.replace(/^\/+|\/+$/g, "")}/`;

/**
 * O cadastro que cria registros do `endpoint` de um campo de relação (cliente, fornecedor, categoria...), para
 * criar ali mesmo num diálogo. Quando vários cadastros usam o mesmo endpoint (a pagar × a receber), vale o que tem
 * os mesmos parâmetros fixos. Nenhum (ou só leitura / sem "Novo"): undefined.
 */
export function findResourceByEndpoint(endpoint: string, params?: Record<string, string>,
                                       usable: (r: ResourceDef) => boolean = () => true) {
  const wanted = clean(endpoint);
  const matches = resources.filter((r) => clean(r.endpoint) === wanted && !r.readOnly && r.creatable !== false);
  const fixed = (r: ResourceDef) => Object.entries(r.params ?? {}).every(([k, v]) => params?.[k] === v);
  // Mesma rota em mais de um cadastro (`/customers/`: Clientes da loja e Meus clientes do afiliado): o primeiro que
  // a pessoa pode usar.
  const resource = matches.filter(fixed).map((r) => visibleResource(r)).find((r) => r && usable(r));
  return resource ?? undefined;
}
