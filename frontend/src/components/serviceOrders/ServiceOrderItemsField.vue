<script setup lang="ts">
/**
 * Itens do orçamento da OS: peças e mão de obra do catálogo, com quantidade e preço (vazio = o do catálogo).
 * O nome pode ser trocado pelo que o cliente entende ("Troca da tela" no lugar do código da peça).
 */
import Button from "primevue/button";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import { computed } from "vue";

import { http } from "@/api/http";
import type { ServiceOrderItemRow } from "@/api/serviceOrders";
import RelationSelect from "@/components/resource/RelationSelect.vue";
import { money } from "@/utils/format";

const model = defineModel<ServiceOrderItemRow[]>({ default: () => [] });
defineProps<{ disabled?: boolean }>();

const variantRelation = { endpoint: "/catalog/variants/", labelKey: "display_name", params: { is_active: "true" } };
const blank = (): ServiceOrderItemRow => ({ variant: null, description: "", quantity: "1.000", unit_price: null });
const num = (v: string | null | undefined) => (v === null || v === undefined || v === "" ? null : Number(v));
const lineTotal = (it: ServiceOrderItemRow) => (num(it.quantity) ?? 0) * (num(it.unit_price) ?? 0);
const total = computed(() => model.value.reduce((sum, it) => sum + lineTotal(it), 0));

function update(i: number, patch: Partial<ServiceOrderItemRow>) {
  model.value = model.value.map((it, k) => (k === i ? { ...it, ...patch } : it));
}
const add = () => { model.value = [...model.value, blank()]; };
const remove = (i: number) => { model.value = model.value.filter((_, k) => k !== i); };

/** Escolheu no catálogo: traz o preço e o tipo (peça ou mão de obra). */
async function pick(i: number, id: string | null) {
  update(i, { variant: id });
  if (!id) return;
  try {
    const { data } = await http.get<{ display_name: string; price: string; product_type: string }>(`/catalog/variants/${id}/`);
    if (model.value[i]?.variant !== id) return;
    update(i, { variant_name: data.display_name, product_type: data.product_type, unit_price: data.price });
  } catch {
    // Sem o preço do catálogo: fica para digitar.
  }
}
</script>

<template>
  <div class="items">
    <p v-if="!model.length" class="empty">
      <i class="pi pi-info-circle" />
      <span>Diga se tem conserto e quanto é: adicione as <b>peças</b> e a <b>mão de obra</b> (produtos e serviços do catálogo).</span>
    </p>
    <div v-else class="cols cols--head" aria-hidden="true">
      <span>Peça ou serviço</span><span>Nome para o cliente</span><span>Qtd.</span><span>Preço</span><span class="r">Total</span><span />
    </div>
    <div v-for="(it, i) in model" :key="it.id ?? i" class="cols">
      <span class="pick">
        <RelationSelect :model-value="it.variant" :relation="variantRelation" placeholder="Buscar no catálogo" :disabled="disabled"
                        @update:model-value="pick(i, ($event ?? null) as string | null)" />
        <small v-if="it.product_type">{{ it.product_type === "service" ? "Mão de obra" : "Peça" }}</small>
      </span>
      <InputText :model-value="it.description" maxlength="180" :disabled="disabled" fluid
                 :placeholder="it.variant_name ?? 'O nome do catálogo'" aria-label="Nome para o cliente"
                 @update:model-value="update(i, { description: String($event ?? '') })" />
      <InputNumber :model-value="num(it.quantity)" :min="0.001" :max-fraction-digits="3" locale="pt-BR" fluid aria-label="Quantidade"
                   :disabled="disabled" @update:model-value="update(i, { quantity: Number($event ?? 1).toFixed(3) })" />
      <InputNumber :model-value="num(it.unit_price)" mode="currency" currency="BRL" locale="pt-BR" :min="0" fluid aria-label="Preço"
                   placeholder="Do catálogo" :disabled="disabled"
                   @update:model-value="update(i, { unit_price: $event === null ? null : Number($event).toFixed(2) })" />
      <span class="r total">{{ money(lineTotal(it)) }}</span>
      <Button icon="pi pi-times" text rounded size="small" severity="secondary" aria-label="Tirar item" title="Tirar item"
              :disabled="disabled" @click="remove(i)" />
    </div>
    <footer class="foot">
      <Button label="Adicionar peça ou serviço" icon="pi pi-plus" text size="small" :disabled="disabled" @click="add" />
      <span v-if="model.length">Total <b>{{ money(total) }}</b></span>
    </footer>
  </div>
</template>

<style scoped>
.items { display: flex; flex-direction: column; gap: 8px; }
.empty { margin: 0; display: flex; gap: 8px; align-items: flex-start; padding: 12px 14px; border-radius: 10px;
         background: var(--surface-sunken); color: var(--text-body); font-size: 13px; line-height: 1.5; }
.empty i { color: var(--text-brand); margin-top: 2px; }
/* Alinhado pelo TOPO: o que aparece embaixo de um campo (tipo da peça, aviso) não desce os outros da linha. */
.cols { display: grid; grid-template-columns: minmax(180px, 2fr) minmax(140px, 1.6fr) 90px 130px 100px 36px; gap: 8px;
        align-items: start; }
.cols--head { align-items: end; }
.cols > :deep(*) { min-width: 0; }
/* Total e botão de tirar: centrados na altura de um campo. */
.total, .cols > .p-button { min-height: 34px; display: flex; align-items: center; justify-content: flex-end; }
.cols--head { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.pick { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.pick small { font-size: 11px; color: var(--text-muted); padding-left: 2px; }
.r { text-align: right; }
.total { font-weight: 600; color: var(--text-strong); }
.foot { display: flex; justify-content: space-between; align-items: center; border-top: 1px solid var(--border-subtle);
        padding-top: 8px; font-size: 14px; }
.foot b { font-size: 16px; color: var(--text-strong); }
@media (max-width: 760px) {
  .cols { grid-template-columns: 1fr 1fr; }
  .cols--head { display: none; }
  .pick { grid-column: 1 / -1; }
}
</style>
