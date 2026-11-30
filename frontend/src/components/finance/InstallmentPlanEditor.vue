<script setup lang="ts">
/**
 * Parcelas editáveis do título: vencimento, valor e desconto de cada uma, incluir e tirar parcela.
 * Atalhos: "Dividir igual" (reparte o que falta entre as parcelas) e "Desconto em X parcelas"
 * (um valor em R$ ou % aplicado de uma vez nas parcelas escolhidas). A soma precisa fechar `target`.
 */
import Button from "primevue/button";
import DatePicker from "primevue/datepicker";
import InputNumber from "primevue/inputnumber";
import SelectButton from "primevue/selectbutton";
import { computed, ref } from "vue";

import { money } from "@/utils/format";
import { type EditableRow, fromCents, splitCents, toCents } from "@/utils/installmentPlan";

const props = defineProps<{ target: number; disabled?: boolean; firstNumber?: number }>();
const rows = defineModel<EditableRow[]>({ required: true });

const parse = (text: string) => (text ? new Date(`${text}T00:00:00`) : null);
const iso = (d: Date | null) => (d ? d.toLocaleDateString("sv-SE") : "");

const sum = computed(() => rows.value.reduce((acc, r) => acc + toCents(r.amount), 0));
const discounts = computed(() => rows.value.reduce((acc, r) => acc + toCents(r.discount), 0));
const diff = computed(() => toCents(props.target) - sum.value);
const badDiscount = (row: EditableRow) => toCents(row.discount) >= toCents(row.amount) && toCents(row.discount) > 0;

function update(index: number, patch: Partial<EditableRow>) {
  rows.value = rows.value.map((r, i) => (i === index ? { ...r, ...patch } : r));
}

function addRow() {
  const last = rows.value.at(-1);
  const next = last ? parse(last.due_date) ?? new Date() : new Date();
  if (last) next.setMonth(next.getMonth() + 1);
  rows.value = [...rows.value, { due_date: iso(next), amount: Math.max(diff.value, 0) / 100, discount: 0 }];
}

function removeRow(index: number) {
  rows.value = rows.value.filter((_, i) => i !== index);
}

/** Reparte o total entre as parcelas atuais (o centavo que sobra vai na 1ª), mantendo datas e descontos. */
function splitEqually() {
  const parts = splitCents(toCents(props.target), rows.value.length);
  rows.value = rows.value.map((r, i) => ({ ...r, amount: (parts[i] ?? 0) / 100 }));
}

/* Desconto em X parcelas, a partir da N-ésima. */
const discountMode = ref<"value" | "percent">("value");
const discountValue = ref<number | null>(null);
const discountCount = ref<number | null>(null);
const discountFrom = ref<number | null>(1);
function applyDiscount() {
  const from = Math.max(1, discountFrom.value ?? 1) - 1;
  const count = Math.max(1, discountCount.value ?? rows.value.length);
  const value = discountValue.value ?? 0;
  rows.value = rows.value.map((r, i) => {
    if (i < from || i >= from + count) return r;
    const cents = discountMode.value === "percent" ? Math.round(toCents(r.amount) * value / 100) : Math.round(value * 100);
    return { ...r, discount: Math.min(cents, toCents(r.amount) - 1) / 100 };
  });
}
function clearDiscounts() {
  rows.value = rows.value.map((r) => ({ ...r, discount: 0 }));
}

defineExpose({ valid: computed(() => diff.value === 0 && rows.value.length > 0 && rows.value.every(
  (r) => r.due_date && toCents(r.amount) > 0 && !badDiscount(r))) });
</script>

<template>
  <div class="plan">
    <div class="table" role="table">
      <div class="row head" role="row">
        <span>Nº</span><span>Vencimento</span><span class="right">Valor</span><span class="right">Desconto</span>
        <span class="right">A pagar</span><span />
      </div>
      <div v-for="(row, index) in rows" :key="index" class="row" role="row">
        <span class="num">{{ (firstNumber ?? 1) + index }}</span>
        <DatePicker :model-value="parse(row.due_date)" date-format="dd/mm/yy" :disabled="disabled" fluid
                    @update:model-value="(d) => update(index, { due_date: iso(d as Date | null) })" />
        <InputNumber :model-value="row.amount" mode="currency" currency="BRL" locale="pt-BR" :min="0" highlight-on-focus
                     :disabled="disabled" fluid @update:model-value="(v) => update(index, { amount: Number(v ?? 0) })" />
        <InputNumber :model-value="row.discount" mode="currency" currency="BRL" locale="pt-BR" :min="0" highlight-on-focus
                     :invalid="badDiscount(row)" :disabled="disabled" fluid
                     @update:model-value="(v) => update(index, { discount: Number(v ?? 0) })" />
        <strong class="right">{{ money(fromCents(toCents(row.amount) - toCents(row.discount))) }}</strong>
        <Button icon="pi pi-trash" severity="danger" text size="small" aria-label="Tirar parcela"
                :disabled="disabled || rows.length <= 1" @click="removeRow(index)" />
      </div>
    </div>

    <div class="tools">
      <Button label="Parcela" icon="pi pi-plus" size="small" severity="secondary" outlined :disabled="disabled" @click="addRow" />
      <Button label="Dividir igual" icon="pi pi-equals" size="small" severity="secondary" outlined :disabled="disabled"
              @click="splitEqually" />
    </div>

    <fieldset class="discount" :disabled="disabled">
      <legend>Desconto em várias parcelas</legend>
      <SelectButton v-model="discountMode" :options="[{ label: 'R$', value: 'value' }, { label: '%', value: 'percent' }]"
                    option-label="label" option-value="value" :allow-empty="false" size="small" />
      <InputNumber v-model="discountValue" :min="0" :max-fraction-digits="2" :min-fraction-digits="2"
                   :placeholder="discountMode === 'percent' ? '% por parcela' : 'R$ por parcela'" class="small" />
      <span>em</span>
      <InputNumber v-model="discountCount" :min="1" :max="rows.length" placeholder="todas" class="tiny" />
      <span>parcelas a partir da</span>
      <InputNumber v-model="discountFrom" :min="1" :max="rows.length" class="tiny" />
      <span>ª</span>
      <Button label="Aplicar" icon="pi pi-percentage" size="small" :disabled="!discountValue" @click="applyDiscount" />
      <Button v-if="discounts > 0" label="Limpar" size="small" severity="secondary" text @click="clearDiscounts" />
    </fieldset>

    <p class="summary" :class="{ wrong: diff !== 0 }">
      Parcelas somam {{ money(fromCents(sum)) }} de {{ money(target) }}
      <template v-if="diff > 0"> · faltam {{ money(fromCents(diff)) }}</template>
      <template v-else-if="diff < 0"> · passaram {{ money(fromCents(-diff)) }}</template>
      <template v-if="discounts > 0"> · descontos {{ money(fromCents(discounts)) }}
        · a pagar {{ money(fromCents(sum - discounts)) }}</template>
    </p>
  </div>
</template>

<style scoped>
.plan { display: flex; flex-direction: column; gap: 0.6rem; }
.table { border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }
.row { display: grid; grid-template-columns: 36px 1.3fr 1fr 1fr 0.9fr 40px; gap: 0.5rem; align-items: center;
       padding: 6px 10px; border-top: 1px solid var(--border-subtle); font-size: 13.5px; }
.head { border-top: 0; background: var(--surface-sunken); font: 650 11.5px/1.3 var(--font-sans); letter-spacing: 0.04em;
        text-transform: uppercase; color: var(--text-muted); padding: 8px 10px; }
.right { text-align: right; }
.num { font-weight: 600; color: var(--text-strong); }
.tools { display: flex; gap: 0.4rem; flex-wrap: wrap; }
.discount { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; border: 1px solid var(--border-subtle);
            border-radius: 8px; padding: 8px 10px; margin: 0; font-size: 13px; }
.discount legend { padding: 0 4px; font-weight: 600; color: var(--text-muted); font-size: 12px; }
.small :deep(input) { width: 8rem; }
.tiny :deep(input) { width: 4.5rem; }
.summary { margin: 0; font-size: 12.5px; color: var(--text-muted); }
.summary.wrong { color: var(--danger-text); font-weight: 600; }
@media (max-width: 760px) { .table { overflow-x: auto; } .row { min-width: 560px; } }
</style>
