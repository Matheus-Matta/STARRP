<script setup lang="ts">
/**
 * Variantes do produto — o que se vende e se estoca (SKU, preço, códigos, caixas).
 *
 * - Simples, kit e serviço: UMA variante, editada aqui mesmo como se fosse o produto.
 * - Com variação: tabela com uma linha por combinação da grade; cada linha
 *   abre os detalhes (códigos de barras, estoque mínimo, medidas e volumes).
 */
import Button from "primevue/button";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import Message from "primevue/message";
import Tag from "primevue/tag";
import ToggleSwitch from "primevue/toggleswitch";
import { computed, ref, watch } from "vue";

import type { FieldDef } from "@/resources/types";

import FormField from "./FormField.vue";

type Option = { attribute: string; value: string; value_id: string };
export type VariantRow = Record<string, unknown> & {
  id?: string; name?: string; sku?: string; price?: string | null; promotional_price?: string | null;
  is_default?: boolean; is_active?: boolean; options?: Option[];
};

const props = defineProps<{ context?: Record<string, unknown>; errors?: string }>();
const model = defineModel<VariantRow[]>({ default: () => [] });
const open = ref<Set<number>>(new Set());

const variable = computed(() => props.context?.type === "variable");

/**
 * Grade dinâmica: cada mudança na grade (`context.grid`) remonta as linhas NA HORA — uma por combinação, já com SKU, EAN
 * e preço editáveis antes de salvar. Cada linha leva a combinação em texto (`combo`) e o servidor liga aos valores.
 *
 * Mesmas regras do servidor (services/variant_grid.py):
 * - variante que fica e não tem um eixo novo ganha o 1º valor dele (a linha sem grade vira a 1ª combinação);
 * - variante com um valor que saiu da grade sai; tirar um eixo junta as que ficam iguais (fica a padrão);
 * - o que sai vai para a gaveta (`stash`): se a combinação voltar antes de salvar, volta com o que tinha (id, SKU,
 *   EAN e preço), e o estoque dela não se perde.
 */
type Grid = Record<string, string[]>;
const grid = computed(() => props.context?.grid as Grid | null | undefined);
const norm = (text: string) => text.trim().toLowerCase();
const code = (text: string) => text.normalize("NFD").replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 3) || "X";
const base = computed(() => String(props.context?.reference || model.value.find((r) => r.is_default)?.sku
  || String(props.context?.name ?? "").replace(/\W/g, "").toUpperCase().slice(0, 8)));
/** O SKU que a linha ganha se ficar vazio (o servidor gera igual): CAM-P-AZU. */
const suggestedSku = (row: VariantRow) => (row.options?.length
  ? `${base.value}-${row.options.map((o) => code(o.value)).join("-")}` : "Gerado ao salvar");

const stash = new Map<string, VariantRow>();
const stashKey = (options: { attribute: string; value: string }[]) =>
  options.map((o) => `${norm(o.attribute)}=${norm(o.value)}`).sort().join(";");

function rebuild(rows: VariantRow[], g: Grid): VariantRow[] {
  const axes = Object.entries(g).map(([name, values]) => [name.trim(), values] as const).filter(([, values]) => values.length);
  const keep = (row: VariantRow) => row.options?.length && stash.set(stashKey(row.options), row);
  if (!axes.length) {  // tirou todos os eixos: as variantes viram uma só (fica a padrão)
    const main = rows.find((r) => r.is_default) ?? rows[0];
    rows.filter((r) => r !== main).forEach(keep);
    return [main ? { ...main, options: [], combo: {}, is_default: true } : blank(true)];
  }
  const byKey = new Map<string, VariantRow>();
  const ordered = [...rows].sort((x, y) => Number(Boolean(y.is_default)) - Number(Boolean(x.is_default)));
  for (const row of ordered) {
    const mine = new Map((row.options ?? []).map((o) => [norm(o.attribute), o]));
    const lost = axes.some(([axis, values]) => mine.has(norm(axis))
      && !values.some((v) => norm(v) === norm(mine.get(norm(axis))!.value)));
    const values = axes.map(([axis, options]) => {
      const own = mine.get(norm(axis));
      return own ? options.find((v) => norm(v) === norm(own.value)) ?? own.value : options[0]!;
    });
    const key = values.map(norm).join("|");
    if (lost || byKey.has(key)) {
      keep(row);
      continue;
    }
    byKey.set(key, withCombo(row, axes.map(([axis]) => axis), values));
  }
  const defaultPrice = (rows.find((r) => r.is_default) ?? rows[0])?.price ?? null;
  const combos = axes.reduce<string[][]>((acc, [, values]) => acc.flatMap((c) => values.map((v) => [...c, v])), [[]]);
  const out = combos.map((combo) => {
    const found = byKey.get(combo.map(norm).join("|"));
    if (found) return found;
    const options = axes.map(([axis], i) => ({ attribute: axis, value: combo[i]! }));
    const back = stash.get(stashKey(options));
    if (back) stash.delete(stashKey(options));
    return withCombo(back ?? { ...blank(false), price: defaultPrice }, axes.map(([axis]) => axis), combo);
  });
  const main = Math.max(0, out.findIndex((r) => r.is_default));  // uma padrão só (sem nenhuma, a 1ª)
  return out.map((r, i) => (Boolean(r.is_default) === (i === main) ? r : { ...r, is_default: i === main }));
}
/** A linha com a combinação da grade: `options` (o que a tela mostra) e `combo` (o que vai para o servidor). */
function withCombo(row: VariantRow, axes: string[], values: string[]): VariantRow {
  const previous = row.options ?? [];
  const options = axes.map((attribute, i) => ({
    attribute, value: values[i]!,
    value_id: previous.find((o) => norm(o.attribute) === norm(attribute) && norm(o.value) === norm(values[i]!))?.value_id ?? "",
  }));
  return { ...row, options, combo: Object.fromEntries(axes.map((a, i) => [a, values[i]!])) };
}

const byWeight = computed(() => props.context?.sale_method === "weight");
const keepsStock = computed(() => !["kit", "service"].includes(String(props.context?.type ?? "")));

function blank(isDefault: boolean): VariantRow {
  return { sku: "", price: null, promotional_price: null, is_default: isDefault, is_active: true, barcodes: [], volumes: [] };
}

watch(variable, (isVariable) => {
  if (!isVariable && model.value.length === 0) model.value = [blank(true)];
}, { immediate: true });
// Grade mexida (ou virou "Com variação" com a grade já montada): as linhas acompanham na hora.
watch([grid, variable], ([g, isVariable]) => {
  if (isVariable && g) model.value = rebuild(model.value, g);
}, { deep: true });

const DETAIL: FieldDef[] = [
  { name: "images", label: "Fotos desta variação", type: "images", full: true,
    hint: "Ex.: a camiseta azul de frente e de costas. A 1ª aparece no PDV quando esta variação é escolhida." },
  { name: "barcodes", label: "Código de barras (EAN/GTIN)", type: "barcodes", full: true,
    hint: "Cadastre o EAN e o GTIN: a pesquisa de preço usa todos, o principal primeiro. O principal vai na etiqueta." },
  { name: "scale_code", label: "PLU da balança", type: "text", format: "digits6", hint: "Código do item na balança etiquetadora." },
  { name: "min_stock", label: "Estoque mínimo", type: "quantity" },
  { name: "max_stock", label: "Estoque máximo", type: "quantity" },
  { name: "gross_weight", label: "Peso bruto (kg)", type: "quantity" },
  { name: "net_weight", label: "Peso líquido (kg)", type: "quantity" },
  { name: "height_cm", label: "Altura (cm)", type: "measure" },
  { name: "width_cm", label: "Largura (cm)", type: "measure" },
  { name: "length_cm", label: "Comprimento (cm)", type: "measure" },
  { name: "volumes", label: "Volumes (caixas da unidade)", type: "volumes", full: true },
];
const MAIN: FieldDef[] = [
  { name: "sku", label: "SKU (código interno)", type: "text", maxLength: 60, placeholder: "Gerado pela referência", hint: "Vazio = gerado pela referência." },
  { name: "price", label: "Preço de venda", type: "money", required: true },
  { name: "promotional_price", label: "Preço promocional fixo", type: "money", placeholder: "Sem promoção",
    hint: "Sem data. Promoção com período fica nas tabelas de desconto." },
];

/** Some com o que não se aplica: PLU só na balança; estoque e caixas só em quem estoca. */
const details = computed(() => DETAIL.filter((f) => {
  if (f.name === "scale_code") return byWeight.value;
  if (f.name === "images") return variable.value;
  if (["min_stock", "max_stock", "volumes"].includes(f.name)) return keepsStock.value;
  return true;
}));

/** 1ª foto da variante (miniatura na linha). */
const photoOf = (row: VariantRow) => (row.images as { url: string }[] | undefined)?.[0]?.url;

function update(index: number, patch: Partial<VariantRow>) {
  model.value = model.value.map((row, i) => (i === index ? { ...row, ...patch } : row));
}

type Barcode = { code: string; is_primary: boolean };
const barcodesOf = (row: VariantRow) => (row.barcodes as Barcode[] | undefined) ?? [];
const mainCode = (row: VariantRow) => (barcodesOf(row).find((b) => b.is_primary) ?? barcodesOf(row)[0])?.code ?? "";

/** O EAN na própria linha da grade: troca o principal. Os outros códigos ficam nos detalhes. */
function setMainCode(index: number, code: string) {
  const row = model.value[index]!;
  const typed = code.trim();
  const others = barcodesOf(row).filter((b) => b.code !== mainCode(row) && b.code !== typed)
    .map((b) => ({ ...b, is_primary: false }));
  if (typed) return update(index, { barcodes: [{ code: typed, is_primary: true }, ...others] });
  update(index, { barcodes: others.map((b, i) => ({ ...b, is_primary: i === 0 })) });
}

function setDefault(index: number) {
  model.value = model.value.map((row, i) => ({ ...row, is_default: i === index }));
}

function remove(index: number) {
  const rest = model.value.filter((_, i) => i !== index);
  if (rest.length && !rest.some((r) => r.is_default)) rest[0] = { ...rest[0]!, is_default: true };
  model.value = rest;
  open.value = new Set();
}

function toggle(index: number) {
  const next = new Set(open.value);
  if (next.has(index)) next.delete(index);
  else next.add(index);
  open.value = next;
}

const num = (v: unknown) => (v === null || v === undefined || v === "" ? null : Number(v));
const money = (v: number | null) => (v === null ? null : v.toFixed(2));
</script>

<template>
  <div class="variants">
    <Message v-if="errors" severity="error" :closable="false">{{ errors }}</Message>

    <!-- Uma variante só: os campos aparecem como se fossem do produto. -->
    <template v-if="!variable">
      <Message v-if="model.length > 1" severity="warn" :closable="false">
        Este produto tem {{ model.length }} variantes. Para manter todas, use o tipo “Com variação”.
      </Message>
      <div v-if="model[0]" class="grid-form">
        <FormField v-for="field in [...MAIN, ...details]" :key="field.name" :field="field"
                   :model-value="model[0][field.name]" @update:model-value="update(0, { [field.name]: $event })" />
      </div>
    </template>

    <!-- Com grade: uma linha por combinação. -->
    <template v-else>
      <p v-if="!model.length" class="muted empty">
        Nenhuma variante ainda. Monte a grade acima (ex.: Tamanho P, M, G): cada combinação aparece aqui na hora, já para
        editar SKU, EAN e preço.
      </p>
      <div v-if="model.length" class="table" role="table">
        <div class="row head" role="row">
          <span>Variação</span><span>SKU</span><span>EAN</span><span>Preço</span><span>Promocional</span><span>Ativa</span><span />
        </div>
        <template v-for="(row, index) in model" :key="row.id ?? index">
          <div class="row" :class="{ 'row--open': open.has(index), 'row--off': row.is_active === false }" role="row">
            <span class="name">
              <button type="button" class="star" :class="{ on: row.is_default }" :title="row.is_default ? 'Variante padrão' : 'Tornar padrão'"
                      @click="setDefault(index)"><i :class="row.is_default ? 'pi pi-star-fill' : 'pi pi-star'" /></button>
              <span class="chips">
                <Tag v-for="o in row.options ?? []" :key="`${o.attribute}=${o.value}`" :value="o.value" severity="secondary" />
                <img v-if="photoOf(row)" :src="photoOf(row)" alt="" class="variant-thumb" />
                <span v-if="!row.options?.length">{{ row.name || "Sem grade" }}</span>
                <span v-if="!row.id" class="new-pill" title="Criada ao salvar, com o que você digitar aqui">nova</span>
              </span>
            </span>
            <InputText :model-value="row.sku" size="small" fluid aria-label="SKU" :placeholder="suggestedSku(row)"
                       :title="row.sku ? undefined : `Vazio = ${suggestedSku(row)}`"
                       @update:model-value="update(index, { sku: String($event ?? '') })" />
            <InputText :model-value="mainCode(row)" size="small" fluid aria-label="EAN" placeholder="Código de barras"
                       @update:model-value="setMainCode(index, String($event ?? ''))" />
            <InputNumber :model-value="num(row.price)" mode="currency" currency="BRL" locale="pt-BR" size="small" fluid
                         :min="0" highlight-on-focus placeholder="R$ 0,00" aria-label="Preço" @update:model-value="update(index, { price: money($event) })" />
            <InputNumber :model-value="num(row.promotional_price)" mode="currency" currency="BRL" locale="pt-BR" size="small"
                         fluid :min="0" highlight-on-focus placeholder="Sem promoção" aria-label="Promocional" @update:model-value="update(index, { promotional_price: money($event) })" />
            <ToggleSwitch :model-value="row.is_active !== false" aria-label="Ativa"
                          @update:model-value="update(index, { is_active: $event })" />
            <span class="actions">
              <Button :icon="open.has(index) ? 'pi pi-chevron-up' : 'pi pi-sliders-h'" text size="small" label="Detalhes"
                      :aria-label="open.has(index) ? 'Fechar detalhes' : 'Abrir detalhes: códigos, estoque mínimo, medidas e volumes'"
                      @click="toggle(index)" />
              <Button icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir variante"
                      @click="remove(index)" />
            </span>
          </div>
          <div v-if="open.has(index)" class="detail grid-form">
            <FormField v-for="field in details" :key="field.name" :field="field" :model-value="row[field.name]"
                       @update:model-value="update(index, { [field.name]: $event })" />
          </div>
        </template>
      </div>
      <p v-if="variable && model.length" class="muted preview-note">
        <i class="pi pi-info-circle" /> As linhas seguem a grade na hora. Combinação que sai da grade sai ao salvar
        (variante com estoque não sai: zere antes).
      </p>
    </template>
  </div>
</template>

<style scoped>
.variants { display: flex; flex-direction: column; gap: 0.75rem; }
.empty { margin: 0; font-size: 13px; }
.table { border: 1px solid var(--border); border-radius: var(--radius-md); overflow: hidden; }
.row {
  display: grid; grid-template-columns: minmax(160px, 1.3fr) 1fr 1.1fr 0.85fr 0.85fr 48px 150px; gap: 0.6rem; align-items: center;
  padding: 0.5rem 0.75rem; border-top: 1px solid var(--border); transition: background-color var(--dur-fast) ease;
}
.row:first-child { border-top: 0; }
.row:not(.head):hover { background: var(--surface-hover); }
.row--open { background: var(--brand-subtle); }
.row--off .name { opacity: 0.55; }
.head { background: var(--surface-sunken); font-size: 12px; font-weight: 500; color: var(--text-muted); }
.name { display: flex; align-items: center; gap: 0.5rem; min-width: 0; font-weight: 600; color: var(--text-strong); }
.chips { display: flex; flex-wrap: wrap; gap: 0.25rem; }
.star {
  border: 0; background: transparent; color: var(--text-muted); cursor: pointer; padding: 0.25rem; border-radius: var(--radius-sm);
  transition: color var(--dur-fast) ease, background-color var(--dur-fast) ease;
}
.star:hover { background: var(--surface-sunken); color: var(--warning); }
.star.on { color: var(--warning); }
.actions { display: flex; justify-content: flex-end; }
.detail { padding: 1rem 0.75rem 1.1rem; border-top: 1px dashed var(--border); background: var(--surface-sunken); }
.variant-thumb { width: 26px; height: 26px; border-radius: 6px; object-fit: cover; border: 1px solid var(--border-subtle); }
.new-pill { padding: 1px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; background: var(--info-subtle);
            color: var(--info-text); }
.preview-note { margin: 0; font-size: 12.5px; display: flex; gap: 0.4rem; align-items: center; }
@media (max-width: 900px) {
  .head { display: none; }
  .row { grid-template-columns: 1fr 1fr; }
  .name { grid-column: 1 / -1; }
  .actions { grid-column: 2; }
}
</style>
