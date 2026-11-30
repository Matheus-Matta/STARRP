<script setup lang="ts">
/**
 * Parcelas do título NOVO, já na tela antes de salvar. Enquanto ninguém mexe, elas seguem o formulário
 * (total, nº de parcelas, 1º vencimento, frequência) e nada extra vai para a API. Editou uma parcela
 * (data, valor, desconto, incluir/tirar): o valor do campo vira o plano editado (`installment_plan`).
 */
import Button from "primevue/button";
import { computed, ref, watch } from "vue";

import type { PlanRow } from "@/api/operations";
import InstallmentPlanEditor from "@/components/finance/InstallmentPlanEditor.vue";
import { defaultPlan, type EditableRow, toCents, toPlan } from "@/utils/installmentPlan";

const props = defineProps<{ context?: Record<string, unknown>; disabled?: boolean }>();
const model = defineModel<PlanRow[] | null>({ default: null });

const values = computed(() => props.context ?? {});
const automatic = computed(() => defaultPlan(values.value));
const rows = ref<EditableRow[]>(automatic.value);
const edited = ref(Boolean(model.value?.length));
const target = computed(() => toCents(values.value.total) / 100);

// Sem edição: acompanha o formulário. Com edição: fica como o usuário deixou (a soma avisa se o total mudou).
watch(automatic, (plan) => {
  if (!edited.value) rows.value = plan;
});

function change(next: EditableRow[]) {
  rows.value = next;
  edited.value = true;
  model.value = toPlan(next);
}

function reset() {
  edited.value = false;
  rows.value = automatic.value;
  model.value = null;
}
</script>

<template>
  <div class="plan-field">
    <p v-if="!target" class="muted hint">Informe o valor total para ver as parcelas.</p>
    <template v-else>
      <p class="muted hint">
        {{ edited ? "Parcelas editadas: é assim que elas serão lançadas." :
          "Assim as parcelas serão lançadas. Mude data, valor ou desconto de qualquer uma, se precisar." }}
        <Button v-if="edited" label="Recalcular pelo formulário" icon="pi pi-refresh" size="small" text @click="reset" />
      </p>
      <InstallmentPlanEditor :model-value="rows" :target="target" :disabled="disabled" @update:model-value="change" />
    </template>
  </div>
</template>

<style scoped>
.plan-field { display: flex; flex-direction: column; gap: 0.5rem; }
.hint { margin: 0; font-size: 12.5px; display: flex; align-items: center; gap: 0.25rem; flex-wrap: wrap; }
</style>
