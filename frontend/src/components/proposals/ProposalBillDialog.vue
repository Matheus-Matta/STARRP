<script setup lang="ts">
/**
 * Gerar as cobranças do orçamento aceito: o que é cobrado uma vez vira um título a receber (em parcelas) e o
 * mensal vira uma recorrência (gera a mensalidade todo mês, sozinha). Uma vez só por orçamento.
 */
import Button from "primevue/button";
import DatePicker from "primevue/datepicker";
import InputNumber from "primevue/inputnumber";
import { computed, ref } from "vue";

import { type AcceptedSnapshot, proposalsApi } from "@/api/proposals";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { money } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const emit = defineEmits<{ done: [] }>();
const notify = useNotify();

const snap = computed(() => props.ctx.values.accepted_snapshot as AcceptedSnapshot | undefined);
const once = computed(() => Number(snap.value?.once_total ?? 0));
const monthly = computed(() => Number(snap.value?.monthly_total ?? 0));
const nextWeek = new Date(Date.now() + 7 * 86_400_000);
const firstDue = ref<Date>(nextWeek);
const monthlyStart = ref<Date | null>(null);
const installments = ref(1);
const saving = ref(false);
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

async function save() {
  saving.value = true;
  try {
    await proposalsApi.bill(props.ctx.id, {
      first_due: iso(firstDue.value), installments: installments.value,
      monthly_start: monthlyStart.value ? iso(monthlyStart.value) : null,
    });
    notify.success("Cobranças geradas", "Estão em Contas a receber e Recorrências.");
    await props.ctx.reload();
    emit("done");
  } catch (error) {
    notify.error(error, "Não foi possível gerar as contas");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="bill">
    <p class="muted">Aceito por <b>{{ snap?.name }}</b> — {{ snap?.option.name }}.</p>
    <section v-if="once > 0" class="box">
      <strong>Cobrado uma vez: {{ money(once) }}</strong>
      <small>Vira uma conta a receber.</small>
      <div class="grid">
        <label>1º vencimento <DatePicker v-model="firstDue" date-format="dd/mm/yy" show-icon fluid /></label>
        <label>Parcelas <InputNumber v-model="installments" :min="1" :max="60" show-buttons fluid /></label>
      </div>
      <small v-if="installments > 1">{{ installments }}x de {{ money(once / installments) }}, todo mês no mesmo dia.</small>
    </section>
    <section v-if="monthly > 0" class="box">
      <strong>Mensal: {{ money(monthly) }}</strong>
      <small>Vira uma recorrência: a mensalidade nasce sozinha todo mês.</small>
      <div class="grid">
        <label v-if="once <= 0">1º vencimento <DatePicker v-model="firstDue" date-format="dd/mm/yy" show-icon fluid /></label>
        <label v-else>1ª mensalidade <DatePicker v-model="monthlyStart" date-format="dd/mm/yy" show-icon fluid
                                                  placeholder="Mesma data do 1º vencimento" show-clear /></label>
      </div>
    </section>
    <div class="actions">
      <Button label="Cancelar" text @click="emit('done')" />
      <Button label="Gerar contas" icon="pi pi-wallet" :loading="saving" @click="save" />
    </div>
  </div>
</template>

<style scoped>
.bill { display: flex; flex-direction: column; gap: 12px; min-width: min(480px, 86vw); }
.muted { margin: 0; color: var(--text-muted); font-size: 13px; }
.box { display: flex; flex-direction: column; gap: 6px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; }
.box strong { font-size: 14px; color: var(--text-strong); }
.box small { font-size: 12px; color: var(--text-muted); }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.grid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); }
.actions { display: flex; gap: 8px; justify-content: flex-end; }
</style>
