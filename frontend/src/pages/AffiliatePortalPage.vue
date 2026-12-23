<script setup lang="ts">
/**
 * Painel do afiliado (o login dele abre aqui): quanto tem a liberar, liberado e pago, o mês, os clientes indicados e
 * o extrato das comissões. Atalhos para montar pedido (a loja recebe), os clientes e, com o módulo, os orçamentos dele.
 * Tudo vem do servidor já limitado a ele (`/affiliate-portal/`).
 */
import Button from "primevue/button";
import { computed, onMounted, ref } from "vue";

import { type AffiliateSummary, affiliatesApi, commissionKinds, commissionSituation, commissionTones } from "@/api/affiliates";
import AffiliateStats from "@/components/affiliates/AffiliateStats.vue";
import EmbeddedList from "@/components/resource/EmbeddedList.vue";
import { useNotify } from "@/composables/useNotify";
import type { ListViewDef } from "@/resources/types";
import { useSession } from "@/stores/session";
import { date, money, percent } from "@/utils/format";

const session = useSession();
const notify = useNotify();
const summary = ref<AffiliateSummary | null>(null);
const failed = ref(false);

const extract: ListViewDef = {
  endpoint: "/affiliate-portal/commissions/",
  params: () => ({}),
  ordering: "-created_at",
  columns: [
    { key: "created_at", label: "Quando", type: "datetime" },
    { key: "kind", label: "Origem", type: "tag", map: commissionKinds },
    { key: "description", label: "Descrição", title: true },
    { key: "customer_name", label: "Cliente" },
    { key: "base_amount", label: "Base", type: "money" },
    { key: "rate", label: "%", type: "percent" },
    { key: "amount", label: "Comissão", type: "money" },
    { key: "available_on", label: "Libera em", type: "date" },
    { key: "situation", label: "Situação", type: "tag", map: commissionSituation, tones: commissionTones, sortable: false },
  ],
};

const rules = computed(() => {
  const a = summary.value?.affiliate;
  if (!a) return [];
  return [
    `${percent(a.sale_percent)} sobre as vendas de produtos`,
    `${percent(a.recurring_percent)} sobre cada mensalidade${a.recurring_months ? ` (as ${a.recurring_months} primeiras)` : ""}`,
    a.customer_days ? `Cliente indicado conta por ${a.customer_days} dias` : "Cliente indicado conta sempre",
    `Garantia de ${a.hold_days} dia(s) até liberar`,
  ];
});

async function copyCode() {
  try {
    await navigator.clipboard.writeText(summary.value?.affiliate.code ?? "");
    notify.success("Código copiado");
  } catch {
    notify.warn("Não deu para copiar", summary.value?.affiliate.code);
  }
}

onMounted(async () => {
  try {
    summary.value = await affiliatesApi.portal();
  } catch {
    failed.value = true;
  }
});
</script>

<template>
  <div class="page portal">
    <header class="head">
      <div>
        <h1>Olá, {{ summary?.affiliate.name ?? session.me?.name }}</h1>
        <p v-if="summary" class="muted">Seu código: <button type="button" class="code" @click="copyCode">{{ summary.affiliate.code }}
          <i class="pi pi-copy" /></button> — o cliente diz no caixa e a compra fica sua.</p>
      </div>
      <div v-if="summary" class="links">
        <RouterLink to="/afiliado/novo-pedido"><Button label="Novo pedido" icon="pi pi-shopping-cart" /></RouterLink>
        <RouterLink to="/cadastros/meus-pedidos"><Button label="Meus pedidos" icon="pi pi-list" outlined /></RouterLink>
        <template v-if="summary.proposals">
          <RouterLink to="/cadastros/meus-orcamentos/novo"><Button label="Novo orçamento" icon="pi pi-plus" outlined /></RouterLink>
          <RouterLink to="/cadastros/meus-orcamentos"><Button label="Meus orçamentos" icon="pi pi-file-edit" outlined /></RouterLink>
        </template>
        <RouterLink to="/cadastros/meus-clientes"><Button label="Clientes" icon="pi pi-users" outlined /></RouterLink>
      </div>
    </header>

    <p v-if="failed" class="empty">Seu cadastro de afiliado está inativo. Fale com a loja.</p>
    <template v-else-if="summary">
      <AffiliateStats :summary="summary" />
      <section class="cols">
        <div class="box">
          <h2>Como você ganha</h2>
          <ul><li v-for="r in rules" :key="r">{{ r }}</li></ul>
        </div>
        <div class="box">
          <h2>Pagamentos recebidos</h2>
          <ul v-if="summary.payouts.length">
            <li v-for="p in summary.payouts" :key="p.date + p.total">{{ date(p.date) }} · <b>{{ money(p.total) }}</b>
              <small class="muted">({{ p.count }} comissão(ões))</small></li>
          </ul>
          <p v-else class="muted">Nenhum pagamento ainda.</p>
        </div>
      </section>
      <EmbeddedList :view="extract" id="me" :values="{}" title="Minhas comissões" pick compact />
    </template>
  </div>
</template>

<style scoped>
.portal { gap: 16px; }
.head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 12px; }
.head h1 { margin: 0; font-size: 22px; color: var(--text-strong); }
.muted { margin: 4px 0 0; color: var(--text-muted); font-size: 13px; }
.code { font: 700 14px var(--font-mono, monospace); color: var(--brand); background: var(--brand-subtle); border: 0;
        border-radius: 6px; padding: 2px 8px; cursor: pointer; }
.links { display: flex; flex-wrap: wrap; gap: 8px; }
.cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.box { padding: 14px 16px; background: var(--surface-card); border: 1px solid var(--border); border-radius: var(--radius-lg); }
.box h2 { margin: 0 0 8px; font-size: 14px; color: var(--text-strong); }
.box ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; font-size: 13px; }
.empty { padding: 24px; text-align: center; color: var(--text-muted); }
</style>
