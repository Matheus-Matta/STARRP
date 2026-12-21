<script setup lang="ts">
/**
 * A planilha em conferência, como no Excel: setas andam, digitar ou F2 edita, Enter desce, Tab vai para o lado, Delete
 * limpa e colar preenche várias células. Só as linhas à vista existem na página (são até 5.000).
 *
 * No topo de cada coluna, a pessoa diz o que ela é; a que fica em "Ignorar" não entra. Cada coluna edita do jeito do campo:
 * lista de opções (tipo, unidade, Sim/Não, UF), número, data ou texto. Célula com erro fica vermelha com um balão: o
 * motivo aparece ao passar o mouse e no rodapé ao selecionar.
 */
import Button from "primevue/button";
import Tooltip from "primevue/tooltip";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import type { ImportColumn, ImportField, ImportRow } from "@/api/imports";
import { REPEATED } from "@/api/imports";
import { type CellEditor, columnWidth, editorOf, fromEditor, hasError, parseClipboard, rowProblems, toEditor } from "@/utils/importGrid";

const vTooltip = Tooltip;

const props = defineProps<{
  rows: ImportRow[];
  columns: ImportColumn[];
  fields: ImportField[];
  editable: boolean;
  valueOf: (row: ImportRow, field: string) => string;
  drafts: Record<string, Record<string, string>>;
}>();
const emit = defineEmits<{
  edit: [changes: { id: string; field: string; text: string }[]];
  column: [index: number | null, field: string];
  remove: [row: ImportRow];
  /** Colaram mais linhas do que existem abaixo: quantas ficaram de fora. */
  overflow: [count: number];
}>();

const ROW = 33;
const HEAD = 52;
const FIRST = 148;
const ADD = 170;
const OVERSCAN = 12;

const byName = computed(() => new Map(props.fields.map((f) => [f.name, f])));
const cols = computed(() => props.columns.map((c) => ({ ...c, def: byName.value.get(c.field), editor: editorOf(byName.value.get(c.field)) })));
const unused = computed(() => props.fields.filter((f) => !props.columns.some((c) => c.field === f.name)));
const template = computed(() => [`${FIRST}px`, ...cols.value.map((c) => `${columnWidth(c.def)}px`),
                                 ...(props.editable && unused.value.length ? [`${ADD}px`] : [])].join(" "));

// ── só as linhas à vista ─────────────────────────────────────────────────────
const box = ref<HTMLElement>();
const top = ref(0);
const height = ref(600);
const from = computed(() => Math.max(0, Math.floor(top.value / ROW) - OVERSCAN));
const to = computed(() => Math.min(props.rows.length, Math.ceil((top.value + height.value) / ROW) + OVERSCAN));
const visible = computed(() => props.rows.slice(from.value, to.value));
const onScroll = () => (top.value = box.value?.scrollTop ?? 0);
let observer: ResizeObserver | undefined;
onMounted(() => {
  observer = new ResizeObserver(() => (height.value = box.value?.clientHeight ?? 600));
  if (box.value) observer.observe(box.value);
});
onBeforeUnmount(() => observer?.disconnect());

// ── célula ativa e edição ────────────────────────────────────────────────────
const active = ref<{ id: string; col: number } | null>(null);
const editing = ref(false);
const draft = ref<string | number>(""); // número quando o editor é <input type="number">
/** Começou digitando (a seta sai da célula) ou entrou com F2/duplo clique (a seta anda no texto)? */
const typed = ref(false);
const indexOf = computed(() => new Map(props.rows.map((row, index) => [row.id, index])));
const activeRow = computed(() => (active.value ? props.rows[indexOf.value.get(active.value.id) ?? -1] : undefined));
const activeCol = computed(() => (active.value ? cols.value[active.value.col] : undefined));
const isActive = (row: ImportRow, col: number) => active.value?.id === row.id && active.value.col === col;
watch(() => props.editable, () => (editing.value = false));

async function go(row: number, col: number) {
  const target = props.rows[Math.max(0, Math.min(row, props.rows.length - 1))];
  if (!target) return;
  active.value = { id: target.id, col: Math.max(0, Math.min(col, cols.value.length - 1)) };
  const view = box.value;
  const y = indexOf.value.get(target.id)! * ROW;
  if (view && (y < view.scrollTop || y + ROW > view.scrollTop + view.clientHeight - HEAD)) {
    view.scrollTop = y < view.scrollTop ? y : y + ROW + HEAD - view.clientHeight + 14;
    onScroll();
  }
  await nextTick();
  view?.querySelector<HTMLElement>(".cell--active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}
const move = (rows: number, columns: number) =>
  active.value && void go((indexOf.value.get(active.value.id) ?? 0) + rows, active.value.col + columns);

/** Digitar já começa a editar: no número só vale algarismo; na lista e na data abre o editor com o valor atual. */
function start(text?: string) {
  const row = activeRow.value;
  const col = activeCol.value;
  if (!props.editable || !row || !col?.field) return;
  const editor = col.editor;
  if (text !== undefined && (editor.kind === "select" || editor.kind === "date" || (editor.kind === "number" && !/[\d,.-]/.test(text)))) {
    text = undefined;
  }
  typed.value = text !== undefined;
  draft.value = text ?? toEditor(editor, props.valueOf(row, col.field));
  editing.value = true;
  void nextTick(() => {
    const input = box.value?.querySelector<HTMLInputElement | HTMLSelectElement>(".cell__input");
    input?.focus();
    if (text === undefined && input instanceof HTMLInputElement && editor.kind === "text") input.select();
    if (input instanceof HTMLSelectElement) input.showPicker?.();
  });
}
function commit() {
  if (!editing.value) return;
  editing.value = false;
  const row = activeRow.value;
  const col = activeCol.value;
  if (!row || !col?.field) return;
  const current = props.valueOf(row, col.field);
  // O v-model de <input type="number"> devolve número (ou "" vazio): daqui em diante é sempre texto.
  const value = String(draft.value ?? "");
  // Abriu e saiu sem mudar: não manda (o "caro" de uma célula de número continuaria lá, mesmo com o editor vazio).
  if (value === toEditor(col.editor, current)) return;
  const text = fromEditor(col.editor, value);
  if (text !== current) emit("edit", [{ id: row.id, field: col.field, text }]);
}
/** Escolheu na lista: grava na hora. */
function picked() {
  commit();
  focusGrid();
}
const focusGrid = () => box.value?.focus({ preventScroll: true });
function pick(row: ImportRow, col: number, event?: MouseEvent) {
  if (isActive(row, col)) {
    if (!editing.value) {
      // Segundo clique na mesma célula edita (na lista, já abre as opções). Sem o preventDefault, o foco padrão do
      // clique volta para a grade depois que o editor já pegou o foco, e o editor fecha na hora.
      event?.preventDefault();
      start();
    }
    return;
  }
  commit();
  active.value = { id: row.id, col };
  focusGrid();
}

function onEditorKey(event: KeyboardEvent) {
  event.stopPropagation(); // o Esc daqui cancela a célula, não fecha a janela
  const step: Record<string, [number, number]> = { Enter: [event.shiftKey ? -1 : 1, 0], Tab: [0, event.shiftKey ? -1 : 1] };
  if (typed.value) Object.assign(step, { ArrowUp: [-1, 0], ArrowDown: [1, 0] });
  if (event.key === "Escape") editing.value = false;
  else if (step[event.key]) {
    event.preventDefault();
    commit();
    move(...step[event.key]!);
  } else return;
  focusGrid();
}
function onKey(event: KeyboardEvent) {
  if ((event.target as HTMLElement).closest("select, button")) return;
  if (!active.value) {
    if (event.key.startsWith("Arrow")) void go(0, 0);
    return;
  }
  const page = Math.max(1, Math.floor((height.value - HEAD) / ROW) - 1);
  const here = indexOf.value.get(active.value.id) ?? 0;
  const ctrl = event.ctrlKey || event.metaKey;
  const actions: Record<string, () => void> = {
    ArrowUp: () => move(-1, 0), ArrowDown: () => move(1, 0), ArrowLeft: () => move(0, -1), ArrowRight: () => move(0, 1),
    Enter: () => start(), F2: () => start(), PageUp: () => move(-page, 0), PageDown: () => move(page, 0),
    Home: () => void go(ctrl ? 0 : here, 0), End: () => void go(ctrl ? props.rows.length - 1 : here, cols.value.length - 1),
    Delete: clear, Backspace: clear,
  };
  if (actions[event.key]) {
    event.preventDefault();
    actions[event.key]!();
  } else if (event.key.length === 1 && !ctrl && !event.altKey) {
    event.preventDefault();
    start(event.key);
  }
}
function clear() {
  const row = activeRow.value;
  const field = activeCol.value?.field;
  if (props.editable && row && field && props.valueOf(row, field)) emit("edit", [{ id: row.id, field, text: "" }]);
}

function onCopy(event: ClipboardEvent) {
  const row = activeRow.value;
  if (editing.value || !row || !activeCol.value) return;
  event.preventDefault();
  event.clipboardData?.setData("text/plain", textOf(row, activeCol.value));
}
function onPaste(event: ClipboardEvent) {
  if (editing.value || !props.editable || !active.value) return;
  event.preventDefault();
  const lines = parseClipboard(event.clipboardData?.getData("text/plain") ?? "");
  const first = indexOf.value.get(active.value.id) ?? 0;
  const changes: { id: string; field: string; text: string }[] = [];
  lines.forEach((cells, r) => cells.forEach((text, c) => {
    const row = props.rows[first + r];
    const field = cols.value[active.value!.col + c]?.field;
    if (row && field && props.valueOf(row, field) !== text.trim()) changes.push({ id: row.id, field, text: text.trim() });
  }));
  if (changes.length) emit("edit", changes);
  const left = first + lines.length - props.rows.length;
  if (left > 0) emit("overflow", left);
}

// ── o que cada célula mostra ─────────────────────────────────────────────────
type Col = (typeof cols.value)[number];
const textOf = (row: ImportRow, col: Col) => (col.field ? props.valueOf(row, col.field) : row.raw[String(col.index)] ?? "");
/** Ainda não voltou do servidor: o erro que a linha guarda é do texto antigo. */
const sending = (row: ImportRow, field: string) => props.drafts[row.id]?.[field] !== undefined;
const errorOf = (row: ImportRow, col: Col) => (col.field && !sending(row, col.field) ? row.errors[col.field] : undefined);
const noteOf = (row: ImportRow, col: Col) => (col.field && !sending(row, col.field) ? row.notes[col.field] : undefined);
const problems = (row: ImportRow) => rowProblems(row, props.columns, props.fields);

function stateOf(row: ImportRow): { label: string; tone: string } {
  if (row.status === "saved") return { label: "Gravada", tone: "success" };
  if (row.errors[REPEATED]) return { label: "Repetida", tone: "danger" };
  if (hasError(row)) return { label: "Com erro", tone: "danger" };
  return row.action === "update" ? { label: "Atualiza", tone: "info" } : { label: "Novo", tone: "neutral" };
}
/** O rodapé explica a célula ativa: o erro, o aviso ou o que a coluna aceita. */
const message = computed(() => {
  const row = activeRow.value;
  const col = activeCol.value;
  if (!row || !col) return { tone: "", text: props.editable ? "Clique numa célula para corrigir. Enter desce, Tab vai para o lado, e dá para colar do Excel." : "" };
  const where = `Linha ${row.position} · ${col.def?.label ?? col.header}`;
  const error = errorOf(row, col);
  if (error) return { tone: "danger", text: `${where}: ${error}` };
  const whole = problems(row);
  if (whole.length) return { tone: "danger", text: `Linha ${row.position}: ${whole.join(" ")}` };
  const note = noteOf(row, col);
  if (note) return { tone: "warning", text: `${where}: ${note}` };
  if (!col.def) return { tone: "", text: `${where}: coluna ignorada. Escolha no topo o que ela é para usar.` };
  return { tone: "", text: [where, col.def.hint, col.def.options.length ? `Aceita: ${col.def.options.join(", ")}.` : ""].filter(Boolean).join(" · ") };
});
const kindIcon = (editor: CellEditor) => ({ select: "pi pi-chevron-down", date: "pi pi-calendar", number: "", text: "" })[editor.kind];
const choose = (index: number, event: Event) => emit("column", index, (event.target as HTMLSelectElement).value);
function addColumn(event: Event) {
  const select = event.target as HTMLSelectElement;
  if (select.value) emit("column", null, select.value);
  select.value = "";
}

/** Vai para a próxima linha com erro depois da ativa (volta ao começo no fim), na primeira célula errada dela. */
function nextError() {
  const begin = activeRow.value ? (indexOf.value.get(activeRow.value.id) ?? -1) + 1 : 0;
  for (let i = 0; i < props.rows.length; i++) {
    const index = (begin + i) % props.rows.length;
    const row = props.rows[index]!;
    if (!hasError(row)) continue;
    commit();
    void go(index, Math.max(0, cols.value.findIndex((c) => errorOf(row, c))));
    return focusGrid();
  }
}
defineExpose({ nextError, commit, goTo: (id: string) => void go(indexOf.value.get(id) ?? 0, 0) });
</script>

<template>
  <div class="grid-wrap">
    <div ref="box" class="grid" role="grid" tabindex="0" aria-label="Linhas da planilha" :aria-rowcount="rows.length"
         :aria-colcount="cols.length" @scroll.passive="onScroll" @keydown="onKey" @copy="onCopy" @paste="onPaste">
      <div class="line line--head" role="row" :style="{ gridTemplateColumns: template }">
        <div class="head head--first" role="columnheader">Linha</div>
        <div v-for="col in cols" :key="col.index" class="head" :class="{ 'head--off': !col.field }" role="columnheader">
          <select :value="col.field" :disabled="!editable" :aria-label="`O que é a coluna ${col.header}`" @change="choose(col.index, $event)">
            <option value="">Ignorar coluna</option>
            <option v-for="f in fields" :key="f.name" :value="f.name">{{ f.label }}{{ f.required ? " *" : "" }}</option>
          </select>
          <small :title="col.header">{{ col.header }}</small>
        </div>
        <div v-if="editable && unused.length" class="head head--add">
          <select aria-label="Adicionar coluna" @change="addColumn">
            <option value="">+ Coluna</option>
            <option v-for="f in unused" :key="f.name" :value="f.name">{{ f.label }}</option>
          </select>
        </div>
      </div>

      <div class="space" :style="{ height: `${rows.length * ROW}px` }">
        <div v-for="(row, offset) in visible" :key="row.id" class="line" role="row" :aria-rowindex="from + offset + 1"
             :class="{ 'line--saved': row.status === 'saved', 'line--active': active?.id === row.id }"
             :style="{ gridTemplateColumns: template, transform: `translateY(${(from + offset) * ROW}px)` }">
          <div class="cell cell--first" role="rowheader">
            <span class="num">{{ row.position }}</span>
            <i v-if="problems(row).length" v-tooltip.right="problems(row).join(' ')" class="pi pi-exclamation-triangle row-alert" tabindex="0"
               :aria-label="problems(row).join(' ')" />
            <span class="state" :class="`state--${stateOf(row).tone}`">{{ stateOf(row).label }}</span>
            <Button v-if="editable" icon="pi pi-trash" text rounded size="small" severity="secondary" class="del"
                    :aria-label="`Remover a linha ${row.position}`" title="Remover a linha" @click="emit('remove', row)" />
          </div>
          <div v-for="(col, c) in cols" :key="col.index" class="cell" role="gridcell" :aria-invalid="errorOf(row, col) ? true : undefined"
               :class="{ 'cell--active': isActive(row, c), 'cell--error': errorOf(row, col), 'cell--note': noteOf(row, col),
                         'cell--off': !col.field, 'cell--sending': col.field && sending(row, col.field),
                         'cell--number': col.editor.kind === 'number' }"
               @mousedown="pick(row, c, $event)" @dblclick="start()">
            <template v-if="editing && isActive(row, c)">
              <select v-if="col.editor.kind === 'select'" v-model="draft" class="cell__input" :aria-label="col.def?.label"
                      @mousedown.stop @keydown="onEditorKey" @change="picked" @blur="commit">
                <option value="">(vazio)</option>
                <option v-if="draft && !col.editor.options.includes(String(draft))" :value="draft">{{ draft }} (da planilha)</option>
                <option v-for="o in col.editor.options" :key="o" :value="o">{{ o }}</option>
              </select>
              <input v-else-if="col.editor.kind === 'number'" v-model="draft" class="cell__input" type="number" min="0"
                     :step="col.editor.step" :aria-label="col.def?.label" @mousedown.stop @keydown="onEditorKey" @blur="commit">
              <input v-else-if="col.editor.kind === 'date'" v-model="draft" class="cell__input" type="date" :aria-label="col.def?.label"
                     @mousedown.stop @keydown="onEditorKey" @blur="commit">
              <input v-else v-model="draft" class="cell__input" :type="col.editor.input" :aria-label="col.def?.label"
                     @mousedown.stop @keydown="onEditorKey" @blur="commit">
            </template>
            <template v-else>
              <span class="cell__text">{{ textOf(row, col) }}</span>
              <i v-if="errorOf(row, col)" v-tooltip.top="errorOf(row, col)" class="pi pi-exclamation-circle cell__alert"
                 :aria-label="errorOf(row, col)" />
              <i v-else-if="noteOf(row, col)" v-tooltip.top="noteOf(row, col)" class="pi pi-info-circle cell__alert cell__alert--note"
                 :aria-label="noteOf(row, col)" />
              <i v-else-if="col.field && editable && kindIcon(col.editor)" :class="kindIcon(col.editor)" class="cell__kind" aria-hidden="true" />
            </template>
          </div>
        </div>
      </div>
    </div>
    <footer class="foot" :class="message.tone && `foot--${message.tone}`" aria-live="polite">
      <i v-if="message.tone" :class="message.tone === 'danger' ? 'pi pi-exclamation-circle' : 'pi pi-info-circle'" />
      <span>{{ message.text }}</span>
    </footer>
  </div>
</template>

<style scoped>
.grid-wrap { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.grid { flex: 1; min-height: 0; overflow: auto; outline: none; position: relative; background: var(--surface-sunken); }
.line { display: grid; width: max-content; }
.space { position: relative; }
.space .line { position: absolute; top: 0; left: 0; height: 33px; background: var(--surface-card); }
.line--head { position: sticky; top: 0; z-index: 3; height: 52px; }
.head { display: flex; flex-direction: column; justify-content: center; gap: 1px; min-width: 0; padding: 4px 6px;
        background: var(--surface-sunken); border-right: 1px solid var(--border); border-bottom: 1px solid var(--border-strong); }
.head--first { position: sticky; left: 0; z-index: 1; padding-left: 12px; font-size: 12.5px; font-weight: 700; color: var(--text-muted); }
.head select { width: 100%; height: 24px; border: 1px solid transparent; border-radius: 6px; padding: 0 2px; cursor: pointer;
               background: transparent; font: 700 13px var(--font-sans); color: var(--text-strong); text-overflow: ellipsis; }
.head select:hover:not(:disabled), .head select:focus-visible { border-color: var(--border-strong); background: var(--surface-card); outline: none; }
.head select:disabled { cursor: default; opacity: 1; appearance: none; }
.head select option { background: var(--surface-card); color: var(--text-strong); font-weight: 400; }
.head small { padding: 0 6px; font-size: 11.5px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.head--off select { color: var(--text-muted); font-weight: 500; }
.head--add { border-right: 0; }
.head--add select { color: var(--text-brand); }
.cell { display: block; min-width: 0; height: 33px; padding: 0 8px; line-height: 32px; font-size: 13px; color: var(--text-body);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: cell; user-select: none;
        border-right: 1px solid var(--border-subtle); border-bottom: 1px solid var(--border-subtle);
        scroll-margin: 54px 20px 16px 152px; }
.cell--first { position: sticky; left: 0; z-index: 2; display: flex; align-items: center; gap: 8px; padding-left: 12px;
               background: var(--surface-card); border-right-color: var(--border); cursor: default; }
.line--active .cell--first { background: var(--surface-hover); }
.num { min-width: 28px; color: var(--text-muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.state { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.state--success { color: var(--success-text); }
.state--danger { color: var(--danger-text); }
.state--info { color: var(--info-text); }
.del { position: absolute; right: 2px; width: 26px; height: 26px; opacity: 0; background: var(--surface-card); }
.line:hover .del, .del:focus-visible { opacity: 1; }
.cell--off { color: var(--text-subtle); background: var(--surface-sunken); cursor: default; }
.cell--note { background: var(--warning-subtle); }
.cell--error { background: var(--danger-subtle); color: var(--danger-text); }
.cell--sending { color: var(--text-muted); }
.cell--active { box-shadow: inset 0 0 0 2px var(--brand); }
.cell:not(.cell--first) { display: flex; align-items: center; gap: 4px; }
.cell__text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.cell--number .cell__text { text-align: right; font-variant-numeric: tabular-nums; }
.cell__alert { flex-shrink: 0; font-size: 13px; color: var(--danger-text); cursor: help; }
.cell__alert--note { color: var(--warning-text); }
.cell__kind { flex-shrink: 0; font-size: 10px; color: var(--text-subtle); opacity: 0; }
.line:hover .cell__kind, .cell--active .cell__kind { opacity: 1; }
.row-alert { font-size: 12px; color: var(--danger-text); cursor: help; }
select.cell__input { cursor: pointer; padding: 0 4px; }
input.cell__input[type="number"] { text-align: right; }
.line--saved .cell { color: var(--text-muted); }
.cell__input { display: block; width: calc(100% + 16px); height: 32px; margin: 0 -8px; padding: 0 8px; border: 0; outline: none;
               background: var(--surface-card); box-shadow: inset 0 0 0 2px var(--brand); font: 400 13px var(--font-sans);
               color: var(--text-strong); user-select: text; }
.foot { display: flex; align-items: center; gap: 8px; min-height: 34px; padding: 6px 14px; font-size: 13px; color: var(--text-muted);
        border-top: 1px solid var(--border); background: var(--surface-card); }
.foot--danger { color: var(--danger-text); }
.foot--warning { color: var(--warning-text); }
@media (max-width: 760px) {
  .del { opacity: 1; position: static; margin-left: auto; }
}
</style>
