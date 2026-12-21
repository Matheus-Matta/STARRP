<script setup lang="ts">
/**
 * Carteira do cliente em uma linha: crédito, pontos, o que vence primeiro e a troca de pontos. Na ficha do cliente
 * (`summary`, recebe `ctx`) e no pagamento do PDV (`customer`). Some quando a conta não usa nada disso.
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import { computed, ref } from "vue";

import { loyaltyApi } from "@/api/loyalty";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { date, money } from "@/utils/format";

const props = defineProps<{ ctx?: FormActionContext; customer?: string; compact?: boolean }>();
const emit = defineEmits<{ changed: [] }>();
const notify = useNotify();
const client = useQueryClient();
const id = computed(() => props.customer ?? props.ctx?.id ?? "");
const key = computed(() => ["customer-wallet", id.value, props.ctx?.values.credit_balance ?? ""]);
const query = useQuery({ queryKey: key, queryFn: () => loyaltyApi.wallet(id.value), enabled: computed(() => Boolean(id.value)), staleTime: 0 });
const wallet = computed(() => query.data.value);
/** No caixa (`compact`) só aparece com saldo; na ficha, também zerada enquanto o programa estiver ligado. */
const shown = computed(() => wallet.value && (Number(wallet.value.credit) > 0 || wallet.value.points > 0
  || (!props.compact && (wallet.value.cashback_enabled || wallet.value.points_enabled))));

const busy = ref(false);
async function redeem() {
  if (!wallet.value) return;
  busy.value = true;
  try {
    const value = wallet.value.redeemable_value;
    await loyaltyApi.redeem(id.value, wallet.value.redeemable_points);
    notify.success("Pontos trocados", `${money(value)} entrou na carteira do cliente.`);
    emit("changed");
    await Promise.all([client.invalidateQueries({ queryKey: ["customer-wallet", id.value] }), props.ctx?.reload()]);
  } catch (error) {
    notify.error(error, "Pontos não trocados");
    void query.refetch();
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section v-if="shown && wallet" class="wallet" :class="{ 'wallet--compact': compact }" aria-label="Carteira do cliente">
    <div><span>Crédito</span><strong>{{ money(wallet.credit) }}</strong></div>
    <div v-if="wallet.points_enabled || wallet.points > 0"><span>Pontos</span><strong>{{ wallet.points.toLocaleString("pt-BR") }}</strong></div>
    <div v-if="wallet.expiring.length" class="soon"><span>Vence primeiro</span>
      <strong>{{ money(wallet.expiring[0]!.amount) }} em {{ date(wallet.expiring[0]!.date) }}</strong></div>
    <Button v-if="wallet.redeemable_points > 0 && Number(wallet.redeemable_value) > 0" size="small" severity="secondary" outlined icon="pi pi-star"
            :label="`Trocar ${wallet.redeemable_points.toLocaleString('pt-BR')} pontos por ${money(wallet.redeemable_value)}`"
            :loading="busy" @click="redeem" />
  </section>
</template>

<style scoped>
.wallet { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 28px; padding: 14px 18px; border: 1px solid var(--border);
  border-radius: var(--radius-lg); background: var(--surface-card); }
.wallet div { display: flex; flex-direction: column; gap: 2px; }
.wallet span { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.wallet strong { font-size: 18px; color: var(--text-strong); font-variant-numeric: tabular-nums; }
.wallet .soon strong { font-size: 14px; color: var(--warning-text); }
.wallet > :deep(.p-button) { margin-left: auto; }
.wallet--compact { padding: 10px 14px; border-radius: 10px; gap: 8px 20px; }
.wallet--compact strong { font-size: 15px; }
</style>
