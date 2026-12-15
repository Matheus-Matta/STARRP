<script setup lang="ts">
/**
 * Opções (planos) do orçamento, dentro do próprio orçamento: um cartão por opção ("PDV + equipamentos",
 * "Só o PDV"...). Em cada cartão, de cima para baixo:
 * 1. a opção: nome, "Recomendar" e as ferramentas (subir, descer, duplicar, excluir);
 * 2. os itens, em SEÇÕES (os principais e, se quiser, "Adicionais", "Suporte"...): cada um do catálogo ou LIVRE
 *    (nome e valor digitados, sem produto: "+1 mês de suporte"). O essencial numa linha (item, quantidade, preço,
 *    uma vez/mensal, total) e, embaixo, o que o cliente pode mudar (opcional, quantidade) e o texto que ele vê;
 * 3. quanto fica. Os totais são prévia: quem calcula o valor é o servidor.
 */
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import SelectButton from "primevue/selectbutton";
import Textarea from "primevue/textarea";
import { ref } from "vue";

import { http } from "@/api/http";
import type { ProposalBilling } from "@/api/proposals";
import RelationSelect from "@/components/resource/RelationSelect.vue";
import { money } from "@/utils/format";

export type DraftItem = {
  /** `free`: item livre (sem catálogo). Só da tela: o servidor ignora e decide pelo `variant` vazio. */
  id?: string; variant: string | null; variant_name?: string; product_type?: string; free?: boolean; section?: string;
  description: string; details: string;
  quantity: string; unit_price: string | null; billing: ProposalBilling; optional: boolean; selected: boolean;
  quantity_editable: boolean; max_quantity: string | null;
};
export type DraftOption = { id?: string; name: string; description: string; is_recommended: boolean; items: DraftItem[] };

const model = defineModel<DraftOption[]>({ default: () => [] });
defineProps<{ disabled?: boolean }>();

const BILLING = [{ label: "Uma vez", value: "once" }, { label: "Mensal", value: "monthly" }];
const variantRelation = { endpoint: "/catalog/variants/", labelKey: "display_name", params: { is_active: "true" } };
/** Itens com o "Texto para o cliente" aberto. Já abre sozinho quando o item tem texto próprio. */
const texts = ref<Record<string, boolean>>({});
const textKey = (i: number, j: number) => `${i}:${j}`;
const textOpen = (i: number, j: number, it: DraftItem) => texts.value[textKey(i, j)] ?? Boolean(it.description || it.details);
function toggleText(i: number, j: number, it: DraftItem) {
  texts.value = { ...texts.value, [textKey(i, j)]: !textOpen(i, j, it) };
}

const blankItem = (section = "", free = false): DraftItem => ({
  variant: null, free, section, description: "", details: "", quantity: "1.000", unit_price: null, billing: "once",
  optional: Boolean(section), selected: !section, quantity_editable: false, max_quantity: null,
});
/** Item salvo sem produto é livre. */
const isFree = (it: DraftItem) => it.free ?? (!it.variant && Boolean(it.id));
const sectionOf = (it: DraftItem) => (it.section ?? "").trim();

/** Seções da opção, na ordem: os principais (sem seção) primeiro, depois as outras na ordem em que aparecem. */
function groups(option: DraftOption) {
  const names = ["", ...new Set(option.items.map(sectionOf).filter(Boolean))];
  return names.map((name) => ({ name, rows: option.items.map((it, j) => ({ it, j })).filter(({ it }) => sectionOf(it) === name) }))
    .filter((g) => g.name || g.rows.length);
}
/** Deixa os itens de cada seção juntos (a ordem que o cliente vê). */
function ordered(items: DraftItem[]) {
  const names = ["", ...new Set(items.map(sectionOf).filter(Boolean))];
  return names.flatMap((name) => items.filter((it) => sectionOf(it) === name));
}

function set(next: DraftOption[]) {
  model.value = next;
}
function updateOption(i: number, patch: Partial<DraftOption>) {
  if (patch.items) patch = { ...patch, items: ordered(patch.items) };
  set(model.value.map((o, k) => (k === i ? { ...o, ...patch } : o)));
}
function updateItem(i: number, j: number, patch: Partial<DraftItem>) {
  const option = model.value[i]!;
  updateOption(i, { items: option.items.map((it, k) => (k === j ? { ...it, ...patch } : it)) });
}
function addOption() {
  set([...model.value, { name: model.value.length ? `Opção ${model.value.length + 1}` : "Completo", description: "",
                          is_recommended: !model.value.length, items: [blankItem()] }]);
}
/** Copia a opção (para montar a "versão menor" a partir da completa). */
function copyOption(i: number) {
  const source = model.value[i]!;
  const copy: DraftOption = { ...source, id: undefined, name: `${source.name} (cópia)`, is_recommended: false,
                              items: source.items.map((it) => ({ ...it, id: undefined })) };
  set([...model.value.slice(0, i + 1), copy, ...model.value.slice(i + 1)]);
}
function removeOption(i: number) {
  set(model.value.filter((_, k) => k !== i));
}
function moveOption(i: number, by: number) {
  const next = [...model.value];
  const [row] = next.splice(i, 1);
  next.splice(i + by, 0, row!);
  set(next);
}
/** Uma só recomendada: marcar uma desmarca as outras. */
function recommend(i: number, on: boolean) {
  set(model.value.map((o, k) => ({ ...o, is_recommended: k === i ? on : on ? false : o.is_recommended })));
}
function addItem(i: number, section = "", free = false) {
  updateOption(i, { items: [...model.value[i]!.items, blankItem(section, free)] });
}
/** Seção nova ("Adicionais"), já com um item livre opcional para preencher. */
function addSection(i: number) {
  const taken = new Set(model.value[i]!.items.map(sectionOf));
  let name = "Adicionais";
  for (let n = 2; taken.has(name); n++) name = `Seção ${n}`;
  addItem(i, name, true);
}
function renameSection(i: number, from: string, to: string) {
  const name = to.trim().replace(/\s+/g, " ").slice(0, 80);
  if (!name || name === from) return;
  updateOption(i, { items: model.value[i]!.items.map((it) => (sectionOf(it) === from ? { ...it, section: name } : it)) });
}
function removeSection(i: number, name: string) {
  updateOption(i, { items: model.value[i]!.items.filter((it) => sectionOf(it) !== name) });
}
/** Troca entre catálogo e livre: o livre fica com o nome do produto como ponto de partida. */
function switchKind(i: number, j: number, it: DraftItem) {
  if (isFree(it)) updateItem(i, j, { free: false });
  else updateItem(i, j, { free: true, variant: null, description: it.description || it.variant_name || "" });
}
function removeItem(i: number, j: number) {
  updateOption(i, { items: model.value[i]!.items.filter((_, k) => k !== j) });
}

/** Escolheu o produto/serviço: traz o preço do catálogo e sugere "Mensal" para serviço. */
async function pickVariant(i: number, j: number, id: string | null) {
  updateItem(i, j, { variant: id });
  if (!id) return;
  try {
    const { data } = await http.get<{ display_name: string; price: string; product_type: string }>(`/catalog/variants/${id}/`);
    const current = model.value[i]?.items[j];
    if (!current || current.variant !== id) return;
    updateItem(i, j, { variant_name: data.display_name, product_type: data.product_type, unit_price: data.price,
                       billing: data.product_type === "service" ? "monthly" : current.billing });
  } catch {
    // Sem o preço do catálogo: o campo fica para digitar.
  }
}

const num = (v: string | null | undefined) => (v === null || v === undefined || v === "" ? null : Number(v));
const lineTotal = (it: DraftItem) => (num(it.quantity) ?? 0) * (num(it.unit_price) ?? 0);
function totals(option: DraftOption) {
  let once = 0;
  let monthly = 0;
  for (const it of option.items) {
    if (it.optional && !it.selected) continue;
    if (it.billing === "monthly") monthly += lineTotal(it);
    else once += lineTotal(it);
  }
  return { once, monthly };
}
</script>

<template>
  <div class="opts">
    <p v-if="!model.length" class="empty">
      <i class="pi pi-info-circle" />
      <span>Monte as opções que o cliente vai comparar. Ex.: <b>PDV + equipamentos</b>, <b>Só o PDV</b> e <b>Só os equipamentos</b>.</span>
    </p>

    <article v-for="(o, i) in model" :key="o.id ?? i" class="opt" :class="{ 'opt--star': o.is_recommended }">
      <!-- 1. A opção -->
      <header class="opt__head">
        <span class="opt__n">{{ i + 1 }}</span>
        <InputText :model-value="o.name" class="opt__name" placeholder="Nome da opção (ex.: PDV + equipamentos)"
                   maxlength="120" :disabled="disabled" @update:model-value="updateOption(i, { name: String($event ?? '') })" />
        <Button :icon="o.is_recommended ? 'pi pi-star-fill' : 'pi pi-star'" :label="o.is_recommended ? 'Recomendada' : 'Recomendar'"
                size="small" :text="!o.is_recommended" :severity="o.is_recommended ? undefined : 'secondary'" :disabled="disabled"
                @click="recommend(i, !o.is_recommended)" />
        <span class="opt__tools">
          <Button icon="pi pi-arrow-up" text rounded size="small" severity="secondary" aria-label="Subir" title="Subir"
                  :disabled="disabled || i === 0" @click="moveOption(i, -1)" />
          <Button icon="pi pi-arrow-down" text rounded size="small" severity="secondary" aria-label="Descer" title="Descer"
                  :disabled="disabled || i === model.length - 1" @click="moveOption(i, 1)" />
          <Button icon="pi pi-copy" text rounded size="small" severity="secondary" aria-label="Duplicar opção"
                  title="Duplicar opção" :disabled="disabled" @click="copyOption(i)" />
          <Button icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir opção"
                  title="Excluir opção" :disabled="disabled" @click="removeOption(i)" />
        </span>
      </header>
      <Textarea :model-value="o.description" rows="1" auto-resize maxlength="2000" class="opt__desc" :disabled="disabled"
                placeholder="Para quem é esta opção, em uma frase (o cliente lê)"
                @update:model-value="updateOption(i, { description: String($event ?? '') })" />

      <!-- 2. Os itens, por seção -->
      <div class="items">
        <div class="cols cols--head" aria-hidden="true">
          <span>Item</span><span>Qtd.</span><span>Preço</span><span>Cobrança</span><span class="r">Total</span><span />
        </div>
        <section v-for="(g, gi) in groups(o)" :key="gi" class="group" :class="{ 'group--extra': g.name }">
          <header v-if="g.name" class="group__head">
            <i class="pi pi-folder-open" />
            <InputText :value="g.name" maxlength="80" class="group__name" aria-label="Nome da seção" :disabled="disabled"
                       @change="renameSection(i, g.name, ($event.target as HTMLInputElement).value)" />
            <small>{{ g.rows.length }} {{ g.rows.length === 1 ? "item" : "itens" }} · o cliente vê com este título</small>
            <Button icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir seção"
                    title="Excluir a seção e os itens dela" :disabled="disabled" @click="removeSection(i, g.name)" />
          </header>
          <p v-else-if="groups(o).length > 1" class="group__main">Itens principais</p>

          <div v-for="{ it, j } in g.rows" :key="it.id ?? j" class="item" :class="{ 'item--opt': it.optional }">
            <div class="cols">
              <InputText v-if="isFree(it)" :model-value="it.description" maxlength="180" fluid :disabled="disabled"
                         placeholder="Ex.: +1 mês de suporte, Módulo fiscal"
                         @update:model-value="updateItem(i, j, { description: String($event ?? '') })" />
              <RelationSelect v-else :model-value="it.variant" :relation="variantRelation" placeholder="Buscar no catálogo"
                              :disabled="disabled" @update:model-value="pickVariant(i, j, ($event ?? null) as string | null)" />
              <InputNumber :model-value="num(it.quantity)" :min="0.001" :max-fraction-digits="3" locale="pt-BR" fluid
                           aria-label="Quantidade" :disabled="disabled"
                           @update:model-value="updateItem(i, j, { quantity: Number($event ?? 1).toFixed(3) })" />
              <InputNumber :model-value="num(it.unit_price)" mode="currency" currency="BRL" locale="pt-BR" :min="0" fluid
                           aria-label="Preço" :placeholder="isFree(it) ? 'R$ 0,00' : 'Do catálogo'" :disabled="disabled"
                           @update:model-value="updateItem(i, j, { unit_price: $event === null ? null : Number($event).toFixed(2) })" />
              <SelectButton :model-value="it.billing" :options="BILLING" option-label="label" option-value="value" :allow-empty="false"
                            size="small" :disabled="disabled" aria-label="Cobrança" class="billing"
                            @update:model-value="updateItem(i, j, { billing: $event })" />
              <span class="r total">{{ money(lineTotal(it)) }}<small v-if="it.billing === 'monthly'">/mês</small></span>
              <Button icon="pi pi-times" text rounded size="small" severity="secondary" aria-label="Tirar item" title="Tirar item"
                      :disabled="disabled" @click="removeItem(i, j)" />
            </div>

            <div class="flags">
              <span class="kind" :title="isFree(it) ? 'Nome e valor digitados, sem produto do catálogo' : 'Produto ou serviço do catálogo'">
                <i :class="isFree(it) ? 'pi pi-pencil' : 'pi pi-box'" /> {{ isFree(it) ? "Item livre" : "Catálogo" }}
                <button type="button" class="link link--inline" :disabled="disabled" @click="switchKind(i, j, it)">
                  {{ isFree(it) ? "usar do catálogo" : "digitar livre" }}</button>
              </span>
              <label class="flag" :class="{ on: it.optional }">
                <Checkbox :model-value="it.optional" binary :disabled="disabled" @update:model-value="updateItem(i, j, { optional: $event })" />
                Opcional <small>o cliente marca se quer</small>
              </label>
              <label v-if="it.optional" class="flag" :class="{ on: it.selected }">
                <Checkbox :model-value="it.selected" binary :disabled="disabled" @update:model-value="updateItem(i, j, { selected: $event })" />
                Já vem marcado
              </label>
              <label class="flag" :class="{ on: it.quantity_editable }">
                <Checkbox :model-value="it.quantity_editable" binary :disabled="disabled"
                          @update:model-value="updateItem(i, j, { quantity_editable: $event })" />
                Cliente escolhe a quantidade
              </label>
              <span v-if="it.quantity_editable" class="flag flag--max">até
                <InputNumber :model-value="num(it.max_quantity)" :min="0.001" :max-fraction-digits="3" locale="pt-BR"
                             placeholder="sem limite" :disabled="disabled" input-class="max__in" aria-label="Quantidade máxima"
                             @update:model-value="updateItem(i, j, { max_quantity: $event === null ? null : Number($event).toFixed(3) })" />
              </span>
              <button type="button" class="link" @click="toggleText(i, j, it)">
                <i :class="textOpen(i, j, it) ? 'pi pi-chevron-up' : 'pi pi-pencil'" /> Texto para o cliente
              </button>
            </div>

            <div v-if="textOpen(i, j, it)" class="texts" :class="{ 'texts--one': isFree(it) }">
              <label v-if="!isFree(it)">Nome que o cliente vê
                <InputText :model-value="it.description" maxlength="180" :disabled="disabled" fluid
                           :placeholder="it.variant_name ?? 'O nome do catálogo'"
                           @update:model-value="updateItem(i, j, { description: String($event ?? '') })" />
              </label>
              <label>Detalhe
                <InputText :model-value="it.details" maxlength="500" :disabled="disabled" fluid
                           placeholder="O que inclui, garantia, instalação…"
                           @update:model-value="updateItem(i, j, { details: String($event ?? '') })" />
              </label>
            </div>
          </div>
          <div class="items__add">
            <Button label="Do catálogo" icon="pi pi-box" text size="small" :disabled="disabled" @click="addItem(i, g.name)" />
            <Button label="Item livre" icon="pi pi-pencil" text size="small" :disabled="disabled" @click="addItem(i, g.name, true)" />
          </div>
        </section>
        <Button label="Adicionar seção" icon="pi pi-folder-plus" severity="secondary" outlined size="small" class="items__section"
                title="Agrupe adicionais para o cliente marcar: suporte extra, módulos, instalação…" :disabled="disabled"
                @click="addSection(i)" />
      </div>

      <!-- 3. Quanto fica -->
      <footer class="opt__foot">
        <small>Com os opcionais que já vêm marcados</small>
        <span>Uma vez <b>{{ money(totals(o).once) }}</b></span>
        <span>Mensal <b>{{ money(totals(o).monthly) }}</b></span>
      </footer>
    </article>

    <Button label="Adicionar opção" icon="pi pi-plus" severity="secondary" outlined class="add" :disabled="disabled"
            @click="addOption" />
  </div>
</template>

<style scoped>
.opts { display: flex; flex-direction: column; gap: 20px; }
.empty { margin: 0; display: flex; gap: 8px; align-items: center; padding: 14px 16px; border-radius: 10px; font-size: 13px;
         color: var(--text-muted); background: var(--surface-sunken); }
.opt { border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; background: var(--surface-card);
       display: flex; flex-direction: column; gap: 14px; }
.opt--star { border-color: var(--brand); box-shadow: 0 0 0 1px var(--brand) inset; }
.opt__head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.opt__n { width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center; flex-shrink: 0;
          background: var(--brand-subtle); color: var(--text-brand); font: 800 13px/1 var(--font-sans); }
.opt__name { flex: 1; min-width: 220px; max-width: 420px; font-weight: 600; font-size: 14px; }
.opt__tools { margin-left: auto; display: flex; gap: 2px; }
.opt__desc { width: 100%; font-size: 13px; }

.items { display: flex; flex-direction: column; gap: 10px; }
.cols { display: grid; grid-template-columns: minmax(0, 1fr) 90px 140px 172px 110px 32px; gap: 12px; align-items: center; }
.cols--head { padding: 0 14px; font-size: 11.5px; font-weight: 600; color: var(--text-muted); }
.item { display: flex; flex-direction: column; gap: 10px; padding: 12px 14px; border-radius: 10px;
        border: 1px solid var(--border-subtle); background: var(--surface-ground); }
.item--opt { border-left: 3px solid var(--info); }
.billing { display: flex; width: 100%; }
.billing :deep(.p-togglebutton) { flex: 1; font-size: 12.5px; }

.flags { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 18px; font-size: 12.5px; color: var(--text-body); }
.flag { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
.flag small { color: var(--text-muted); }
.flag.on { color: var(--text-strong); font-weight: 500; }
.flag--max { cursor: default; color: var(--text-muted); }
.flag--max :deep(.max__in) { width: 96px; }
.link { margin-left: auto; border: 0; background: none; padding: 0; cursor: pointer; color: var(--text-brand);
        font: 500 12.5px/1 var(--font-sans); display: inline-flex; gap: 6px; align-items: center; }
.link i { font-size: 11px; }
.texts { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.texts label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); }

.r { text-align: right; }
.total { font-weight: 600; font-size: 13.5px; color: var(--text-strong); white-space: nowrap; }
.total small { font-weight: 400; color: var(--text-muted); }
.items__add { display: flex; gap: 4px; }
.items__section { align-self: flex-start; }
.group { display: flex; flex-direction: column; gap: 10px; }
.group--extra { padding: 12px; border-radius: 12px; border: 1px dashed var(--border); }
.group__head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.group__head > i { color: var(--text-brand); }
.group__name { font-weight: 600; font-size: 13.5px; width: 240px; }
.group__head small { color: var(--text-muted); font-size: 12px; margin-right: auto; }
.group__main { margin: 0; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; color: var(--text-muted); }
.kind { display: inline-flex; align-items: center; gap: 6px; color: var(--text-muted); }
.kind i { font-size: 12px; }
.link--inline { margin-left: 2px; }
.texts--one { grid-template-columns: 1fr; }
.opt__foot { display: flex; gap: 20px; align-items: baseline; justify-content: flex-end; flex-wrap: wrap; padding-top: 12px;
             border-top: 1px solid var(--border-subtle); font-size: 13px; color: var(--text-muted); }
.opt__foot b { color: var(--text-strong); font-size: 15px; margin-left: 4px; }
.opt__foot small { margin-right: auto; font-size: 12px; }
.add { align-self: flex-start; }
@media (max-width: 1000px) {
  .cols--head { display: none; }
  .cols { grid-template-columns: 1fr 1fr; }
  .cols > :first-child { grid-column: span 2; }
  .texts { grid-template-columns: 1fr; }
  .link { margin-left: 0; }
}
</style>
