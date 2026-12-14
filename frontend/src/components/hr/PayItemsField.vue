<script setup lang="ts">
/**
 * Benefícios e encargos SÓ deste funcionário (os padrão da empresa entram sozinhos, pelo tipo de contrato):
 * vale-transporte, plano de saúde, insalubridade... Em valor fixo por mês ou em % do salário.
 */
import Button from "primevue/button";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import { computed } from "vue";

import type { PayItemRow } from "@/api/hr";

const model = defineModel<PayItemRow[]>({ default: () => [] });
const props = defineProps<{ disabled?: boolean; error?: string }>();
/** A linha do erro ("Linha 2 (...): ...") fica marcada em vermelho; a mensagem aparece embaixo da lista. */
const badRow = computed(() => Number(/^Linha (\d+)/.exec(props.error ?? "")?.[1] ?? 0) - 1);

const KINDS = [{ label: "Benefício", value: "benefit" }, { label: "Encargo", value: "charge" }];
const CALCS = [{ label: "R$ por mês", value: "fixed" }, { label: "% do salário", value: "percent" }];
const SUGGESTIONS = ["Vale-transporte", "Vale-refeição", "Vale-alimentação", "Plano de saúde", "Plano odontológico",
                     "Seguro de vida", "Adicional de insalubridade", "Adicional noturno"];

function update(i: number, patch: Partial<PayItemRow>) {
  model.value = model.value.map((it, k) => (k === i ? { ...it, ...patch } : it));
}
const add = (name = "") => { model.value = [...model.value, { name, kind: "benefit", calc: "fixed", value: "0.00" }]; };
const remove = (i: number) => { model.value = model.value.filter((_, k) => k !== i); };
const unused = () => SUGGESTIONS.filter((s) => !model.value.some((it) => it.name === s)).slice(0, 4);
</script>

<template>
  <div class="pay">
    <p v-if="!model.length" class="empty">
      <i class="pi pi-info-circle" />
      <span>FGTS e as provisões de 13º e férias já entram sozinhos (em <b>RH → Encargos e benefícios</b>). Aqui vai o que é
        <b>só deste funcionário</b>: vale-transporte, plano de saúde, adicionais…</span>
    </p>
    <div v-else class="cols cols--head" aria-hidden="true">
      <span>Nome</span><span>Tipo</span><span>Cálculo</span><span>Valor</span><span />
    </div>
    <div v-for="(it, i) in model" :key="it.id ?? i" class="cols" :class="{ 'cols--bad': i === badRow }">
      <InputText :model-value="it.name" maxlength="120" :disabled="disabled" fluid aria-label="Nome" :invalid="i === badRow"
                 placeholder="Ex.: Vale-transporte" @update:model-value="update(i, { name: String($event ?? '') })" />
      <Select :model-value="it.kind" :options="KINDS" option-label="label" option-value="value" :disabled="disabled" fluid
              aria-label="Tipo" @update:model-value="update(i, { kind: $event })" />
      <Select :model-value="it.calc" :options="CALCS" option-label="label" option-value="value" :disabled="disabled" fluid
              aria-label="Cálculo" @update:model-value="update(i, { calc: $event })" />
      <InputNumber v-if="it.calc === 'fixed'" :model-value="Number(it.value)" mode="currency" currency="BRL" locale="pt-BR"
                   :min="0" fluid :disabled="disabled" aria-label="Valor" :invalid="i === badRow"
                   @update:model-value="update(i, { value: Number($event ?? 0).toFixed(2) })" />
      <InputNumber v-else :model-value="Number(it.value)" suffix=" %" :min="0" :max="100" :max-fraction-digits="2" locale="pt-BR"
                   fluid :disabled="disabled" aria-label="Porcentagem" :invalid="i === badRow"
                   @update:model-value="update(i, { value: Number($event ?? 0).toFixed(2) })" />
      <Button icon="pi pi-times" text rounded size="small" severity="secondary" aria-label="Tirar" title="Tirar"
              :disabled="disabled" @click="remove(i)" />
    </div>
    <footer class="foot">
      <Button label="Adicionar" icon="pi pi-plus" text size="small" :disabled="disabled" @click="add()" />
      <span v-if="!disabled" class="chips">
        <button v-for="s in unused()" :key="s" type="button" class="chip" @click="add(s)">+ {{ s }}</button>
      </span>
    </footer>
  </div>
</template>

<style scoped>
.pay { display: flex; flex-direction: column; gap: 8px; }
.empty { margin: 0; display: flex; gap: 8px; align-items: flex-start; padding: 12px 14px; border-radius: 10px;
         background: var(--surface-sunken); color: var(--text-body); font-size: 13px; line-height: 1.5; }
.empty i { color: var(--text-brand); margin-top: 2px; }
.cols { display: grid; grid-template-columns: minmax(160px, 2fr) 130px 150px 140px 36px; gap: 8px; align-items: center; }
.cols > :deep(*) { min-width: 0; }
.cols--head { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.cols--bad { padding: 4px; margin: -4px; border-radius: 8px; background: var(--danger-subtle, color-mix(in srgb, var(--danger) 8%, transparent)); }
.foot { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
        border-top: 1px solid var(--border-subtle); padding-top: 8px; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; }
.chip { border: 1px solid var(--border); background: var(--surface-card); color: var(--text-body); border-radius: 999px;
        padding: 3px 10px; font-size: 12px; cursor: pointer; }
.chip:hover { border-color: var(--brand); color: var(--text-brand); }
@media (max-width: 760px) {
  .cols { grid-template-columns: 1fr 1fr; }
  .cols--head { display: none; }
}
</style>
