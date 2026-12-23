<script setup lang="ts">
/** Pagar o afiliado: as comissões liberadas até a data viram UMA saída na conta escolhida (categoria Comissões). */
import Button from "primevue/button";
import DatePicker from "primevue/datepicker";
import { onMounted, ref } from "vue";

import { type AffiliateSummary, affiliatesApi } from "@/api/affiliates";
import RelationSelect from "@/components/resource/RelationSelect.vue";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { money } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const emit = defineEmits<{ done: [] }>();
const notify = useNotify();

const summary = ref<AffiliateSummary | null>(null);
const account = ref<string | null>(null);
const until = ref<Date>(new Date());
const saving = ref(false);
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

onMounted(async () => {
  summary.value = await affiliatesApi.summary(props.ctx.id).catch(() => null);
});

async function pay() {
  if (!account.value) {
    notify.warn("Escolha a conta de onde sai o pagamento.");
    return;
  }
  saving.value = true;
  try {
    const done = await affiliatesApi.payout(props.ctx.id, { financial_account: account.value, until: iso(until.value) });
    notify.success("Pagamento lançado", `${money(done.total)} em ${done.count} comissão(ões).`);
    await props.ctx.reload();
    emit("done");
  } catch (error) {
    notify.error(error, "Não foi possível pagar");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="pay">
    <p v-if="summary" class="muted">
      Liberado hoje: <b>{{ money(summary.available) }}</b>. Ainda na garantia: {{ money(summary.to_release) }}.
    </p>
    <label>Sai da conta
      <RelationSelect v-model="account" :relation="{ endpoint: '/finance/accounts/', params: { is_active: 'true' } }" />
    </label>
    <label>Comissões liberadas até
      <DatePicker v-model="until" date-format="dd/mm/yy" show-icon fluid />
    </label>
    <small class="muted">Estornos (devolução, cancelamento) já entram descontados. Estornar o lançamento depois devolve as
      comissões para "a pagar".</small>
    <div class="actions">
      <Button label="Cancelar" text @click="emit('done')" />
      <Button label="Pagar" icon="pi pi-wallet" :loading="saving" @click="pay" />
    </div>
  </div>
</template>

<style scoped>
.pay { display: flex; flex-direction: column; gap: 12px; min-width: min(440px, 86vw); }
.pay label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; font-weight: 600; }
.muted { margin: 0; color: var(--text-muted); font-size: 13px; font-weight: 400; }
.actions { display: flex; justify-content: flex-end; gap: 8px; }
</style>
