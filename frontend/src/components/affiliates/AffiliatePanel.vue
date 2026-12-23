<script setup lang="ts">
/** Resumo do afiliado no cadastro (acima dos campos): os números, o código e os últimos pagamentos. */
import { onMounted, ref, watch } from "vue";

import { type AffiliateSummary, affiliatesApi } from "@/api/affiliates";
import type { FormActionContext } from "@/resources/types";
import { date, money } from "@/utils/format";

import AffiliateStats from "./AffiliateStats.vue";

const props = defineProps<{ ctx: FormActionContext }>();
const summary = ref<AffiliateSummary | null>(null);

async function load() {
  summary.value = props.ctx.id ? await affiliatesApi.summary(props.ctx.id).catch(() => null) : null;
}
onMounted(load);
watch(() => [props.ctx.id, props.ctx.values.updated_at], load);
</script>

<template>
  <section v-if="summary" class="panel">
    <AffiliateStats :summary="summary" />
    <p v-if="summary.payouts.length" class="payouts">
      <b>Últimos pagamentos:</b>
      <span v-for="p in summary.payouts.slice(0, 5)" :key="p.date + p.total">{{ date(p.date) }} · {{ money(p.total) }}</span>
    </p>
  </section>
</template>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 10px; margin-bottom: 16px; }
.payouts { display: flex; flex-wrap: wrap; gap: 6px 14px; margin: 0; font-size: 13px; color: var(--text-muted); }
</style>
