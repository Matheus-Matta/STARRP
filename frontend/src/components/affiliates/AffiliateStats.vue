<script setup lang="ts">
/** Os números do afiliado: a liberar (garantia), liberado, pago, o mês e os clientes. Serve ao cadastro e ao painel. */
import type { AffiliateSummary } from "@/api/affiliates";
import StatCard from "@/components/common/StatCard.vue";
import { money } from "@/utils/format";

defineProps<{ summary: AffiliateSummary }>();
</script>

<template>
  <div class="stats">
    <StatCard label="A liberar" :value="money(summary.to_release)" icon="pi pi-hourglass" tone="warning"
              :caption="`Na garantia de ${summary.affiliate.hold_days} dia(s)`" />
    <StatCard label="Liberado para pagar" :value="money(summary.available)" icon="pi pi-check-circle" tone="info"
              caption="Entra no próximo pagamento" />
    <StatCard label="Já pago" :value="money(summary.paid)" icon="pi pi-wallet" tone="success" />
    <StatCard label="Comissão no mês" :value="money(summary.month_commission)" icon="pi pi-chart-line"
              :caption="`${summary.month_sales} venda(s) · ${money(summary.month_sales_total)}`" />
    <StatCard label="Clientes indicados" :value="String(summary.customers)" icon="pi pi-users"
              :caption="`${summary.active_recurring} mensalidade(s) ativa(s)`" />
  </div>
</template>

<style scoped>
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }
</style>
