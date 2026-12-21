<script setup lang="ts">
/**
 * "Exportar" das listas: abre a escolha do formato (PDF, Excel ou CSV) e das colunas. Vêm marcadas as colunas da tela;
 * os outros campos do cadastro ficam à mão para marcar. Vale para o que a tela mostra (busca, filtros e ordem) ou para
 * os marcados.
 *
 * Exportação salva (`presets`): o nome, o formato, as colunas e os FILTROS daquele momento, da pessoa. Escolher uma
 * depois exporta com os filtros dela, não com os da tela (a não ser que haja registros marcados).
 * O PDF é a página de impressão (imprimir ou salvar como PDF); Excel e CSV saem do backend, com todos os registros.
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import Dialog from "primevue/dialog";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import SelectButton from "primevue/selectbutton";
import { computed, ref, watch } from "vue";

import { bulkApi, type BulkTarget } from "@/api/bulk";
import { type ExportPreset, exportPresetsApi, type PresetFormat } from "@/api/exportPresets";
import type { ListParams } from "@/api/http";
import { useNotify } from "@/composables/useNotify";
import type { ColumnDef, FieldDef } from "@/resources/types";
import { type ExportChoice, exportChoices, sheetColumns } from "@/utils/exportFields";
import { openPrint, rememberPrintIds } from "@/utils/print";

const props = defineProps<{
  endpoint: string;
  columns: ColumnDef[];
  /** Campos do cadastro: os que não estão na lista ficam como opção (desmarcados). */
  fields?: FieldDef[];
  title: string;
  /** Lido na hora: os filtros e os marcados daquele momento. */
  target: () => BulkTarget;
  /** Todos os filtros da tela, inclusive os fixos do cadastro (a pagar × a receber): é o que a exportação salva guarda. */
  filters?: () => ListParams;
  /** Cadastro e parâmetros da página de impressão (`/imprimir/lista/<cadastro>`). */
  print: { resource?: string; query: () => Record<string, string | null | undefined> };
  /** Onde guardar as exportações salvas (o nome da lista). Sem ele, não há o que salvar (lista dentro de um registro). */
  presets?: string;
  disabled?: boolean;
  /** Só o ícone (barra da lista). */
  iconOnly?: boolean;
}>();
const notify = useNotify();
const client = useQueryClient();

const open = ref(false);
const busy = ref(false);
const format = ref<PresetFormat>("xlsx");
const FORMATS = [{ label: "PDF", value: "pdf", icon: "pi pi-file-pdf" }, { label: "Excel", value: "xlsx", icon: "pi pi-file-excel" },
                 { label: "CSV", value: "csv", icon: "pi pi-file" }];
const choices = computed<ExportChoice[]>(() => exportChoices(props.columns, props.fields));
const checked = ref<string[]>([]);
const standard = () => choices.value.filter((c) => c.standard).map((c) => c.key);

// ── exportações salvas ───────────────────────────────────────────────────────
const KEY = computed(() => ["export-presets", props.presets]);
const saved = useQuery({ queryKey: KEY, queryFn: () => exportPresetsApi.list(props.presets!), enabled: computed(() => open.value && Boolean(props.presets)) });
const presetId = ref<string | null>(null);
const preset = computed(() => saved.data.value?.find((p) => p.id === presetId.value) ?? null);
function apply(item: ExportPreset | null) {
  if (!item) {
    checked.value = standard();
    return;
  }
  format.value = item.format;
  // Coluna que saiu do cadastro desde que foi salva simplesmente não vem.
  const known = new Set(choices.value.map((c) => c.key));
  checked.value = item.columns.map((c) => c.key).filter((key) => known.has(key));
}
watch(preset, apply);

const naming = ref(false);
const name = ref("");
const saving = ref(false);
const currentFilters = (): Record<string, string> => {
  const source = preset.value?.filters ?? props.filters?.() ?? {};
  return Object.fromEntries(Object.entries(source).filter(([key, value]) => value !== "" && value !== null && value !== undefined
    && key !== "page" && key !== "page_size").map(([key, value]) => [key, String(value)]));
};
async function savePreset() {
  if (!props.presets || !name.value.trim() || !picked.value.length) return;
  saving.value = true;
  try {
    const item = await exportPresetsApi.save({ resource: props.presets, name: name.value.trim(), format: format.value,
                                              columns: sheetColumns(picked.value), filters: currentFilters() });
    await client.invalidateQueries({ queryKey: KEY.value });
    presetId.value = item.id;
    naming.value = false;
    notify.success("Exportação salva", `Da próxima vez, escolha "${item.name}" e exporte com estas colunas e filtros.`);
  } catch (error) {
    notify.error(error, "Não foi possível salvar");
  } finally {
    saving.value = false;
  }
}
async function removePreset() {
  if (!preset.value) return;
  try {
    await exportPresetsApi.remove(preset.value.id);
    presetId.value = null;
    await client.invalidateQueries({ queryKey: KEY.value });
  } catch (error) {
    notify.error(error, "Não foi possível excluir");
  }
}

// ── exportar ─────────────────────────────────────────────────────────────────
function show() {
  open.value = true;
  naming.value = false;
  name.value = "";
  if (!preset.value) checked.value = standard();
}
/** Na ordem da lista, não na ordem em que foram marcadas. */
const picked = computed(() => choices.value.filter((c) => checked.value.includes(c.key)));
const marked = computed(() => (open.value ? "ids" in props.target() : false));
const scope = computed(() => {
  if (!open.value) return "";
  const target = props.target();
  if ("ids" in target) return `${target.ids.length.toLocaleString("pt-BR")} registro(s) marcado(s).`;
  if (preset.value) return `Todos os registros com os filtros salvos em "${preset.value.name}"${describe(preset.value.filters)}.`;
  return `Todos os registros com a busca e os filtros da tela${describe(currentFilters())}.`;
});
const NAMES: Record<string, string> = { search: "busca", ordering: "ordem" };
function describe(filters: Record<string, string>) {
  const used = Object.entries(filters).filter(([key]) => key !== "ordering");
  return used.length ? `: ${used.map(([key, value]) => `${NAMES[key] ?? key.replace(/__/g, " ").replace(/_/g, " ")} ${value}`).join(", ")}` : "";
}
/** "Produtos 20-12-2026.xlsx": quem baixa duas vezes no dia ganha um "(1)" do navegador, não um arquivo trocado. */
const fileName = (kind: string) => `${props.title} ${new Date().toLocaleDateString("pt-BR").replace(/\//g, "-")}.${kind}`;

function exportTarget(): BulkTarget {
  const screen = props.target();
  return "ids" in screen || !preset.value ? screen : { all: true, filters: preset.value.filters };
}
async function run() {
  if (!picked.value.length) return;
  const chosen = exportTarget();
  if (format.value === "pdf") {
    const ids = "ids" in chosen ? { selecionados: rememberPrintIds(chosen.ids) } : {};
    const query = preset.value && !("ids" in chosen) ? preset.value.filters : props.print.query();
    openPrint("lista", props.print.resource, { ...query, ...ids, colunas: picked.value.map((c) => c.key).join(","), auto: "1" });
    open.value = false;
    return;
  }
  busy.value = true;
  try {
    await bulkApi.download(props.endpoint, chosen, { format: format.value, columns: sheetColumns(picked.value) }, fileName(format.value));
    open.value = false;
  } catch (error) {
    notify.error(error, "Não foi possível exportar");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <Button :label="iconOnly ? undefined : 'Exportar'" icon="pi pi-download" size="small" severity="secondary" text :rounded="iconOnly"
          :disabled="disabled" aria-haspopup="dialog" aria-label="Exportar" title="Exportar em PDF, Excel ou CSV" @click="show" />
  <Dialog v-model:visible="open" modal :header="`Exportar ${title.toLowerCase()}`" :style="{ width: 'min(560px, calc(100vw - 24px))' }">
    <div class="export">
      <div v-if="presets" class="presets">
        <Select v-model="presetId" :options="saved.data.value ?? []" option-label="name" option-value="id" show-clear size="small" fluid
                :loading="saved.isPending.value" placeholder="Exportações salvas" aria-label="Exportação salva"
                empty-message="Nenhuma ainda: escolha as colunas e salve." />
        <Button v-if="preset" icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir esta exportação salva"
                title="Excluir esta exportação salva" @click="removePreset" />
      </div>
      <SelectButton v-model="format" :options="FORMATS" option-label="label" option-value="value" :allow-empty="false" aria-label="Formato">
        <template #option="{ option }"><i :class="option.icon" /> {{ option.label }}</template>
      </SelectButton>
      <p class="scope"><i class="pi pi-filter" /> {{ scope }}</p>
      <div class="cols__head">
        <strong>Colunas ({{ picked.length }})</strong>
        <span>
          <button type="button" class="link" @click="checked = choices.map((c) => c.key)">Todas</button>
          <button type="button" class="link" @click="checked = standard()">As da tela</button>
        </span>
      </div>
      <ul class="cols">
        <li v-for="c in choices" :key="c.key">
          <Checkbox v-model="checked" :input-id="`exp-${c.key}`" :value="c.key" />
          <label :for="`exp-${c.key}`">{{ c.label }}</label>
          <small v-if="!c.standard">fora da lista</small>
        </li>
      </ul>
      <p v-if="!picked.length" class="warn">Marque ao menos uma coluna.</p>
      <p v-if="format === 'pdf'" class="hint">Abre a página de impressão: dá para imprimir ou salvar como PDF (até 2.000 linhas).</p>
      <form v-if="naming" class="save" @submit.prevent="savePreset">
        <InputText v-model="name" size="small" fluid autofocus maxlength="80" placeholder="Nome, ex.: Estoque para o contador"
                   aria-label="Nome da exportação salva" />
        <Button type="submit" label="Salvar" size="small" :loading="saving" :disabled="!name.trim() || !picked.length" />
        <Button label="Cancelar" size="small" severity="secondary" text @click="naming = false" />
      </form>
    </div>
    <template #footer>
      <Button v-if="presets && !naming" label="Salvar para depois" icon="pi pi-bookmark" severity="secondary" text
              :title="marked ? 'Guarda as colunas e os filtros da tela (os marcados não entram)' : 'Guarda o formato, as colunas e os filtros'"
              @click="naming = true; name = preset?.name ?? ''" />
      <Button label="Exportar" icon="pi pi-download" :loading="busy" :disabled="!picked.length" @click="run" />
    </template>
  </Dialog>
</template>

<style scoped>
.export { display: flex; flex-direction: column; gap: 12px; }
p { margin: 0; }
.presets { display: flex; gap: 6px; align-items: center; }
.scope { display: flex; gap: 8px; align-items: baseline; font-size: 13px; color: var(--text-body); }
.scope i { color: var(--text-muted); font-size: 12px; }
.cols__head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; color: var(--text-strong); }
.cols__head span { display: flex; gap: 12px; }
.link { border: 0; background: none; padding: 0; color: var(--brand); font: 500 12.5px var(--font-sans); cursor: pointer; }
.cols { list-style: none; margin: 0; padding: 4px; display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 6px 14px;
        max-height: 300px; overflow: auto; border: 1px solid var(--border); border-radius: 8px; }
.cols li { display: flex; align-items: center; gap: 8px; padding: 4px 6px; font-size: 13px; color: var(--text-body); }
.cols label { cursor: pointer; flex: 1; }
.cols small { color: var(--text-muted); font-size: 11px; }
.warn { color: var(--danger-text); font-size: 13px; }
.hint { color: var(--text-muted); font-size: 12.5px; }
.save { display: flex; gap: 6px; align-items: center; }
</style>
