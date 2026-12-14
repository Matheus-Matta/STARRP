<script setup lang="ts">
/**
 * O quadro (kanban): colunas lado a lado, cartões arrastáveis entre e dentro das colunas, colunas arrastáveis pelo
 * título, tarefa nova no pé da coluna e coluna nova no fim. O cartão abre no diálogo (`?cartao=<id>` no endereço:
 * o link da notificação abre direto nele). Só os membros chegam aqui (o servidor devolve 404 para os outros).
 *
 * Arrastar só funciona com mouse; no celular, a coluna se troca dentro do cartão.
 *
 * Cada coluna tem a cor dela (escolhida ao criar; vazio = a do quadro) e os cartões são brancos. Mudar o quadro e as
 * colunas é do dono e de quem ele deixou gerenciar (`can_manage`); os outros membros mexem só nos cartões.
 *
 * As mudanças são feitas numa cópia local (sem esperar o servidor); ao sair da tela a cópia volta para o cache, senão
 * quem voltasse ao quadro em seguida veria a versão antiga (sem os cartões que acabou de criar).
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import Menu from "primevue/menu";
import { useConfirm } from "primevue/useconfirm";
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";

import { type BoardColor, type BoardColumn, boardsApi, type Task } from "@/api/boards";
import BoardSettingsDialog from "@/components/boards/BoardSettingsDialog.vue";
import TaskDialog from "@/components/boards/TaskDialog.vue";
import EmptyState from "@/components/common/EmptyState.vue";
import PersonAvatar from "@/components/common/PersonAvatar.vue";
import { useNotify } from "@/composables/useNotify";
import { useSession } from "@/stores/session";
import { COLOR_LABELS, COLOR_NAMES, colorOf } from "@/utils/palette";

const route = useRoute();
const router = useRouter();
const session = useSession();
const notify = useNotify();
const confirm = useConfirm();
const queryClient = useQueryClient();
const id = computed(() => String(route.params.id));

const query = useQuery({ queryKey: computed(() => ["board", id.value]), queryFn: () => boardsApi.full(id.value), retry: false,
                         refetchOnMount: "always" });
const board = computed(() => query.data.value?.board ?? null);
const canManage = computed(() => Boolean(board.value?.can_manage));
const laneColor = (column: BoardColumn) => colorOf(column.color || board.value?.color);
const columns = ref<BoardColumn[]>([]);
const tasks = ref<Task[]>([]);
watch(() => query.data.value, (data) => {
  if (!data || drag.value) return;
  columns.value = [...data.columns];
  tasks.value = [...data.tasks];
}, { immediate: true });
const reload = () => queryClient.invalidateQueries({ queryKey: ["board", id.value] });
onBeforeUnmount(() => {
  const data = query.data.value;
  if (data) queryClient.setQueryData(["board", id.value], { ...data, columns: [...columns.value], tasks: [...tasks.value] });
  queryClient.invalidateQueries({ queryKey: ["boards"] });  // contagem de abertas/concluídas na lista de quadros
  queryClient.invalidateQueries({ queryKey: ["agenda"] });  // prazos no calendário
});

// ── Filtros ────────────────────────────────────────────────────────────────────────────────────────────────
const search = ref("");
const mine = ref(false);
const labelOf = (labelId: string) => board.value?.labels.find((l) => l.id === labelId);
function matches(t: Task) {
  if (mine.value && !t.assignees.includes(session.me?.id ?? -1)) return false;
  const text = search.value.trim().toLocaleLowerCase("pt-BR");
  if (!text) return true;
  const labels = t.labels.map((l) => labelOf(l)?.name ?? "").join(" ");
  return `${t.title} ${t.description} ${labels} ${t.assignee_list.map((p) => p.name).join(" ")}`
    .toLocaleLowerCase("pt-BR").includes(text);
}
const byPosition = (a: Task, b: Task) => a.position - b.position || a.created_at.localeCompare(b.created_at);
const inColumn = (columnId: string) => tasks.value.filter((t) => t.column === columnId).sort(byPosition);
const shown = (columnId: string) => inColumn(columnId).filter(matches);

// ── Prazo ──────────────────────────────────────────────────────────────────────────────────────────────────
const today = new Date().toLocaleDateString("sv-SE");
const tomorrow = (() => {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toLocaleDateString("sv-SE");
})();
/** Como no Trello: concluída = verde; vencida = vermelho; vence hoje ou amanhã = amarelo. */
function dueClass(t: Task) {
  if (!t.due_date) return "";
  if (t.completed_at) return "due--done";
  return t.due_date < today ? "due--late" : t.due_date <= tomorrow ? "due--soon" : "";
}
function dueTitle(t: Task) {
  const cls = dueClass(t);
  return cls === "due--done" ? "Concluída" : cls === "due--late" ? "Prazo vencido" : cls === "due--soon" ? "Vence em breve" : "Prazo";
}
const hasBadges = (t: Task) => Boolean(t.due_date || t.completed_at || t.description || t.comment_count || t.check_total
  || t.assignee_list.length || t.priority === "high" || t.priority === "urgent");
const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const dueText = (t: Task) => `${Number(t.due_date!.slice(8, 10))} de ${MONTHS[Number(t.due_date!.slice(5, 7)) - 1]}`
  + (t.due_time ? `, ${t.due_time.slice(0, 5)}` : "");

// ── Cartão aberto ──────────────────────────────────────────────────────────────────────────────────────────
const openId = computed(() => (typeof route.query.cartao === "string" ? route.query.cartao : null));
const openTask = (taskId: string | null) => router.replace({ query: { ...route.query, cartao: taskId ?? undefined } });
function changed(task: Task) {
  const index = tasks.value.findIndex((t) => t.id === task.id);
  if (task.is_archived) tasks.value = tasks.value.filter((t) => t.id !== task.id);
  else if (index >= 0) tasks.value.splice(index, 1, task);
  else tasks.value.push(task);
  if (archivedOpen.value) loadArchived();
}
const removed = (taskId: string) => (tasks.value = tasks.value.filter((t) => t.id !== taskId));

// ── Arrastar ───────────────────────────────────────────────────────────────────────────────────────────────
type Drag = { type: "task" | "column"; id: string };
const drag = ref<Drag | null>(null);
/** Onde o cartão vai cair: na coluna, antes do cartão `before` (null = no fim). */
const dropAt = ref<{ column: string; before: string | null } | null>(null);
const columnDrop = ref<{ id: string; after: boolean } | null>(null);
const TASK_TYPE = "application/x-starrp-task";
const COLUMN_TYPE = "application/x-starrp-column";

function startTask(event: DragEvent, task: Task) {
  drag.value = { type: "task", id: task.id };
  event.dataTransfer?.setData(TASK_TYPE, task.id);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
}
function startColumn(event: DragEvent, column: BoardColumn) {
  if (!canManage.value) return event.preventDefault();
  drag.value = { type: "column", id: column.id };
  event.dataTransfer?.setData(COLUMN_TYPE, column.id);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
}
function endDrag() {
  drag.value = null;
  dropAt.value = null;
  columnDrop.value = null;
}
function overCard(event: DragEvent, task: Task, column: BoardColumn) {
  if (drag.value?.type !== "task") return;
  event.preventDefault();
  event.stopPropagation();
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
  const list = shown(column.id).filter((t) => t.id !== drag.value!.id);
  const after = event.clientY > box.top + box.height / 2;
  const at = list.findIndex((t) => t.id === task.id);
  dropAt.value = { column: column.id, before: after ? (list[at + 1]?.id ?? null) : task.id };
}
function overColumn(event: DragEvent, column: BoardColumn) {
  if (!drag.value) return;
  event.preventDefault();
  if (drag.value.type === "column") {
    if (drag.value.id === column.id) return (columnDrop.value = null);
    const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
    columnDrop.value = { id: column.id, after: event.clientX > box.left + box.width / 2 };
  } else if (dropAt.value?.column !== column.id) {
    dropAt.value = { column: column.id, before: null };
  }
}
function overListEnd(event: DragEvent, column: BoardColumn) {
  if (drag.value?.type !== "task" || event.target !== event.currentTarget) return;
  event.preventDefault();
  dropAt.value = { column: column.id, before: null };
}

async function drop() {
  const current = drag.value;
  const target = dropAt.value;
  const columnTarget = columnDrop.value;
  endDrag();
  if (current?.type === "task" && target) await moveTask(current.id, target.column, target.before);
  if (current?.type === "column" && columnTarget) await moveColumn(current.id, columnTarget.id, columnTarget.after);
}

async function moveTask(taskId: string, columnId: string, before: string | null) {
  const task = tasks.value.find((t) => t.id === taskId);
  if (!task || before === taskId) return;
  // O índice vale na coluna INTEIRA (o servidor não sabe do filtro): antes de `before`, ou depois do último visível.
  const full = inColumn(columnId).filter((t) => t.id !== taskId);
  const visible = shown(columnId).filter((t) => t.id !== taskId);
  const index = before ? full.findIndex((t) => t.id === before)
    : visible.length ? full.findIndex((t) => t.id === visible[visible.length - 1]!.id) + 1 : full.length;
  if (task.column === columnId && index === inColumn(columnId).findIndex((t) => t.id === taskId)) return;  // mesmo lugar
  const prev = full[index - 1]?.position;
  const next = full[index]?.position;
  const original = { column: task.column, position: task.position };
  task.column = columnId;
  task.position = prev === undefined ? (next ?? 1024) / 2 : next === undefined ? prev + 1024 : (prev + next) / 2;
  try {
    const saved = await boardsApi.move(taskId, columnId, Math.max(0, index));
    tasks.value.splice(tasks.value.findIndex((t) => t.id === taskId), 1, saved);
  } catch (error) {
    Object.assign(task, original);
    notify.error(error, "Não foi possível mover a tarefa");
  }
}

async function moveColumn(columnId: string, targetId: string, after: boolean) {
  const order = columns.value.map((c) => c.id).filter((c) => c !== columnId);
  const at = order.indexOf(targetId) + (after ? 1 : 0);
  order.splice(at, 0, columnId);
  const before = [...columns.value];
  columns.value = order.map((c) => columns.value.find((x) => x.id === c)!);
  try {
    columns.value = await boardsApi.columnsOrder(id.value, order);
  } catch (error) {
    columns.value = before;
    notify.error(error, "Não foi possível mudar a ordem");
  }
}

// ── Nova tarefa / nova coluna / coluna ─────────────────────────────────────────────────────────────────────
const adding = ref<string | null>(null);
const newTitle = ref("");
const addInput = ref<HTMLTextAreaElement[]>([]);
async function startAdding(columnId: string) {
  adding.value = columnId;
  newTitle.value = "";
  await nextTick();
  addInput.value[0]?.focus();
}
async function addTask(column: BoardColumn) {
  const title = newTitle.value.trim();
  if (!title) return;
  newTitle.value = "";
  try {
    tasks.value.push(await boardsApi.createTask({ column: column.id, title }));
  } catch (error) {
    newTitle.value = title;
    notify.error(error, "Não foi possível criar a tarefa");
  }
}

const addingColumn = ref(false);
const newColumn = ref("");
const newColumnColor = ref<BoardColor | "">("");
watch(addingColumn, (open) => open && (newColumnColor.value = board.value?.color ?? "blue"));
async function addColumn() {
  const name = newColumn.value.trim();
  if (!name) return;
  try {
    columns.value.push(await boardsApi.createColumn({ board: id.value, name, color: newColumnColor.value }));
    newColumn.value = "";
  } catch (error) {
    notify.error(error, "Não foi possível criar a coluna");
  }
}

const renaming = ref<string | null>(null);
const renameText = ref("");
async function startRename(column: BoardColumn) {
  if (!canManage.value) return;
  renaming.value = column.id;
  renameText.value = column.name;
  await nextTick();
  (document.getElementById(`col-${column.id}`) as HTMLInputElement | null)?.select();
}
async function saveRename(column: BoardColumn) {
  const name = renameText.value.trim();
  renaming.value = null;
  if (!name || name === column.name) return;
  await updateColumn(column, { name });
}
async function updateColumn(column: BoardColumn, body: Partial<BoardColumn>) {
  try {
    const saved = await boardsApi.updateColumn(column.id, body);
    columns.value.splice(columns.value.findIndex((c) => c.id === column.id), 1, saved);
    if ("is_done" in body) reload();  // concluiu/reabriu as tarefas da coluna
  } catch (error) {
    notify.error(error, "Não foi possível salvar a coluna");
  }
}
function removeColumn(column: BoardColumn) {
  confirm.require({
    header: "Excluir coluna", message: `Excluir a coluna "${column.name}"? Ela precisa estar vazia.`,
    acceptProps: { label: "Excluir", severity: "danger" }, rejectProps: { label: "Cancelar", text: true },
    accept: async () => {
      try {
        await boardsApi.removeColumn(column.id);
        columns.value = columns.value.filter((c) => c.id !== column.id);
      } catch (error) {
        notify.error(error, "Não foi possível excluir a coluna");
      }
    },
  });
}
/** Coluna com a fileira de cores aberta (menu "Mudar a cor"). */
const coloring = ref<string | null>(null);
async function setColor(column: BoardColumn, color: BoardColor) {
  coloring.value = null;
  if (color !== (column.color || board.value?.color)) await updateColumn(column, { color });
}
const menu = ref<InstanceType<typeof Menu>>();
const menuColumn = ref<BoardColumn | null>(null);
const menuItems = computed(() => {
  const c = menuColumn.value;
  if (!c) return [];
  return [
    { label: "Renomear", icon: "pi pi-pencil", command: () => startRename(c) },
    { label: "Mudar a cor", icon: "pi pi-palette", command: () => (coloring.value = c.id) },
    { label: c.is_done ? "Desmarcar \"concluída\"" : "Marcar como concluída", icon: "pi pi-check-circle",
      command: () => updateColumn(c, { is_done: !c.is_done }) },
    { label: "Nova tarefa aqui", icon: "pi pi-plus", command: () => startAdding(c.id) },
    { separator: true },
    { label: "Excluir coluna", icon: "pi pi-trash", class: "menu-danger", command: () => removeColumn(c) },
  ];
});
function openMenu(event: Event, column: BoardColumn) {
  menuColumn.value = column;
  menu.value?.toggle(event);
}

// ── Quadro: ajustar e arquivadas ───────────────────────────────────────────────────────────────────────────
const settingsOpen = ref(false);
const archivedOpen = ref(false);
const archived = ref<Task[]>([]);
async function loadArchived() {
  archived.value = (await boardsApi.full(id.value, true)).tasks;
}
async function showArchived() {
  archivedOpen.value = true;
  await loadArchived();
}
function boardSaved() {
  reload();
  queryClient.invalidateQueries({ queryKey: ["boards"] });
}
function boardRemoved() {
  queryClient.invalidateQueries({ queryKey: ["boards"] });
  router.push("/tarefas");
}
const missing = computed(() => query.isError.value);
</script>

<template>
  <div class="page kb" :style="board ? { '--board': colorOf(board.color) } : undefined">
    <EmptyState v-if="missing" icon="pi pi-lock" title="Quadro não encontrado"
                description="Ele não existe mais ou você não é membro dele. Peça a quem criou para adicionar você." />
    <template v-else>
      <header class="kb__head">
        <RouterLink to="/tarefas" class="kb__btn" aria-label="Voltar aos quadros" title="Todos os quadros">
          <i class="pi pi-th-large" />
        </RouterLink>
        <button type="button" class="kb__name" :disabled="!canManage" :title="canManage ? 'Ajustar o quadro' : undefined"
                @click="settingsOpen = true">
          <span class="kb__dot" />{{ board?.name ?? "Carregando…" }}
        </button>
        <span v-if="board?.is_archived" class="kb__tag"><i class="pi pi-inbox" /> Arquivado</span>
        <span class="kb__grow" />
        <div class="kb__search">
          <i class="pi pi-search" />
          <input v-model="search" type="search" placeholder="Filtrar cartões" aria-label="Filtrar cartões" />
        </div>
        <button type="button" class="kb__btn kb__btn--text" :class="{ 'kb__btn--on': mine }" :aria-pressed="mine"
                @click="mine = !mine"><i class="pi pi-user" /> Só as minhas</button>
        <span v-if="board" class="kb__people" :title="board.member_list.map((m) => m.name).join(', ')">
          <PersonAvatar v-for="m in board.member_list.slice(0, 5)" :id="m.id" :key="m.id" :name="m.name" />
          <span v-if="board.member_list.length > 5" class="kb__more">+{{ board.member_list.length - 5 }}</span>
        </span>
        <button type="button" class="kb__btn kb__btn--text" @click="showArchived"><i class="pi pi-inbox" /> Arquivados</button>
        <button v-if="canManage" type="button" class="kb__btn" aria-label="Ajustar o quadro" title="Ajustar o quadro"
                @click="settingsOpen = true"><i class="pi pi-ellipsis-h" /></button>
        <span v-else-if="board" class="kb__tag" :title="`Só ${board.owner_name ?? 'o dono'} (dono) e quem ele deixou gerenciar mudam o quadro e as colunas.`">
          <i class="pi pi-user" /> Dono: {{ board.owner_name ?? "—" }}</span>
      </header>
      <p v-if="board?.description" class="kb__desc">{{ board.description }}</p>

      <div class="kb__lanes" @dragend="endDrag">
        <section v-for="column in columns" :key="column.id" class="lane"
                 :class="{ 'lane--before': columnDrop?.id === column.id && !columnDrop.after,
                           'lane--after': columnDrop?.id === column.id && columnDrop.after,
                           'lane--dragging': drag?.type === 'column' && drag.id === column.id }"
                 :style="{ '--lane-c': laneColor(column) }"
                 :aria-label="column.name" @dragover="overColumn($event, column)" @drop.prevent="drop">
          <header class="lane__head" :draggable="canManage" :class="{ 'lane__head--fixed': !canManage }"
                  @dragstart="startColumn($event, column)">
            <input v-if="renaming === column.id" :id="`col-${column.id}`" v-model="renameText" class="lane__rename" maxlength="80"
                   aria-label="Nome da coluna" @blur="saveRename(column)" @keydown.enter.prevent="saveRename(column)"
                   @keydown.esc="renaming = null" />
            <h2 v-else class="lane__name" :title="canManage ? 'Clique para renomear' : undefined" @click="startRename(column)">
              {{ column.name }}</h2>
            <i v-if="column.is_done" class="pi pi-check-circle lane__done" title="Cartão que entra aqui fica concluído" />
            <span class="lane__count">{{ shown(column.id).length }}</span>
            <button v-if="canManage" type="button" class="lane__menu" :aria-label="`Opções da coluna ${column.name}`"
                    @click="openMenu($event, column)">
              <i class="pi pi-ellipsis-h" />
            </button>
          </header>
          <div v-if="coloring === column.id" class="lane__colors" role="radiogroup" aria-label="Cor da coluna">
            <button v-for="c in COLOR_NAMES" :key="c" type="button" class="lane__swatch" role="radio" :title="COLOR_LABELS[c]"
                    :aria-label="COLOR_LABELS[c]" :aria-checked="(column.color || board?.color) === c" :style="{ background: colorOf(c) }"
                    @click="setColor(column, c as BoardColor)">
              <i v-if="(column.color || board?.color) === c" class="pi pi-check" />
            </button>
            <button type="button" class="lane__swatch lane__swatch--x" aria-label="Fechar" @click="coloring = null">
              <i class="pi pi-times" /></button>
          </div>

          <ol class="lane__cards" @dragover="overListEnd($event, column)">
            <template v-for="task in shown(column.id)" :key="task.id">
              <li v-if="dropAt?.column === column.id && dropAt.before === task.id && drag?.id !== task.id" class="tcard-drop" />
              <li class="tcard" :class="{ 'tcard--dragging': drag?.id === task.id }"
                  draggable="true" tabindex="0" role="button" :aria-label="`Abrir ${task.title}`"
                  @dragstart="startTask($event, task)" @dragover="overCard($event, task, column)" @click="openTask(task.id)"
                  @keydown.enter="openTask(task.id)">
                <div v-if="task.labels.length" class="tcard__labels">
                  <span v-for="l in task.labels" :key="l" class="tcard__label" :style="{ background: colorOf(labelOf(l)?.color) }"
                        :title="labelOf(l)?.name">{{ labelOf(l)?.name }}</span>
                </div>
                <p class="tcard__title">{{ task.title }}</p>
                <i class="pi pi-pencil tcard__edit" aria-hidden="true" />
                <div v-if="hasBadges(task)" class="tcard__foot">
                  <div class="tcard__badges">
                    <span v-if="task.priority === 'urgent' || task.priority === 'high'" class="badge"
                          :class="task.priority === 'urgent' ? 'badge--urgent' : 'badge--high'"
                          :title="task.priority === 'urgent' ? 'Urgente' : 'Prioridade alta'">
                      <i :class="task.priority === 'urgent' ? 'pi pi-angle-double-up' : 'pi pi-angle-up'" />
                      {{ task.priority === "urgent" ? "Urgente" : "Alta" }}</span>
                    <span v-if="task.due_date" class="badge" :class="dueClass(task)" :title="dueTitle(task)">
                      <i :class="task.completed_at ? 'pi pi-check-square' : 'pi pi-clock'" /> {{ dueText(task) }}</span>
                    <span v-else-if="task.completed_at" class="badge due--done" title="Concluída"><i class="pi pi-check" /></span>
                    <span v-if="task.description" class="badge" title="Este cartão tem descrição"><i class="pi pi-align-left" /></span>
                    <span v-if="task.comment_count" class="badge" title="Comentários"><i class="pi pi-comment" /> {{ task.comment_count }}</span>
                    <span v-if="task.check_total" class="badge" :class="{ 'due--done': task.check_done === task.check_total }"
                          title="Checklist"><i class="pi pi-check-square" /> {{ task.check_done }}/{{ task.check_total }}</span>
                  </div>
                  <span v-if="task.assignee_list.length" class="tcard__people">
                    <PersonAvatar v-for="p in task.assignee_list.slice(0, 3)" :id="p.id" :key="p.id" :name="p.name" size="sm" />
                  </span>
                </div>
              </li>
            </template>
            <li v-if="dropAt?.column === column.id && dropAt.before === null && drag?.type === 'task'" class="tcard-drop" />
          </ol>

          <form v-if="adding === column.id" class="lane__add" @submit.prevent="addTask(column)">
            <textarea ref="addInput" v-model="newTitle" rows="3" maxlength="200" placeholder="Insira um título para este cartão…"
                      aria-label="Título do novo cartão" @keydown.enter.exact.prevent="addTask(column)"
                      @keydown.esc="adding = null" />
            <div>
              <Button type="submit" label="Adicionar cartão" size="small" :disabled="!newTitle.trim()" />
              <button type="button" class="lane__x" aria-label="Fechar" @click="adding = null"><i class="pi pi-times" /></button>
            </div>
          </form>
          <button v-else type="button" class="lane__new" @click="startAdding(column.id)">
            <i class="pi pi-plus" /> Adicionar um cartão
          </button>
        </section>

        <section v-if="canManage" class="lane lane--ghost" :class="{ 'lane--ghost-open': addingColumn }"
                 :style="addingColumn ? { '--lane-c': colorOf(newColumnColor) } : undefined">
          <form v-if="addingColumn" class="lane__add" @submit.prevent="addColumn">
            <input v-model="newColumn" class="lane__input" placeholder="Insira o nome da lista…" maxlength="80" autofocus
                   aria-label="Nome da nova lista" @keydown.esc="addingColumn = false" />
            <div class="lane__colors lane__colors--new" role="radiogroup" aria-label="Cor da nova lista">
              <button v-for="c in COLOR_NAMES" :key="c" type="button" class="lane__swatch" role="radio" :title="COLOR_LABELS[c]"
                      :aria-label="COLOR_LABELS[c]" :aria-checked="newColumnColor === c" :style="{ background: colorOf(c) }"
                      @click="newColumnColor = c as BoardColor">
                <i v-if="newColumnColor === c" class="pi pi-check" />
              </button>
            </div>
            <div>
              <Button type="submit" label="Adicionar lista" size="small" :disabled="!newColumn.trim()" />
              <button type="button" class="lane__x" aria-label="Fechar" @click="addingColumn = false"><i class="pi pi-times" /></button>
            </div>
          </form>
          <button v-else type="button" class="lane__newlist" :disabled="!board" @click="addingColumn = true">
            <i class="pi pi-plus" /> Adicionar outra lista
          </button>
        </section>
      </div>
    </template>

    <Menu ref="menu" :model="menuItems" popup />
    <TaskDialog v-if="board" :task-id="openId" :board="board" :columns="columns" @close="openTask(null)" @changed="changed"
                @removed="removed" />
    <BoardSettingsDialog v-if="canManage" v-model:open="settingsOpen" :board="board" @saved="boardSaved" @removed="boardRemoved" />
    <Dialog v-model:visible="archivedOpen" modal header="Cartões arquivados" :style="{ width: '520px' }"
            :breakpoints="{ '640px': '96vw' }">
      <p v-if="!archived.length" class="kb__muted">Nenhum cartão arquivado.</p>
      <ul v-else class="kb__archlist">
        <li v-for="t in archived" :key="t.id">
          <span>{{ t.title }} <small>· {{ t.column_name }}</small></span>
          <Button label="Abrir" size="small" text @click="openTask(t.id)" />
        </li>
      </ul>
    </Dialog>
  </div>
</template>

<style scoped>
/* Tons do Trello: lista cinza, cartão claro com sombra fina; no escuro, lista quase preta e cartão acinzentado. */
/*
 * Coluna na cor dela (`--lane-c`), texto branco. Cartão: branco com texto escuro no tema claro; cinza-escuro com texto
 * claro no escuro (branco ali ofusca). A cor do texto do cartão é fixada nele: o `p` global usa a cor do tema.
 */
.kb { --lane: #ebecf0; --lane-text: #172b4d; --card: #ffffff; --card-hover: #f7f8f9; --card-text: #172b4d; --card-muted: #44546f;
      --card-shadow: 0 1px 1px rgba(9, 30, 66, .22), 0 0 1px rgba(9, 30, 66, .3); --drop: rgba(9, 30, 66, .1);
      --hover: rgba(9, 30, 66, .08); --muted: #44546f;
      max-width: none; gap: 10px; height: calc(100vh - var(--topbar-h, 0px)); padding-bottom: 0; overflow: hidden; }
:global([data-theme="dark"]) .kb { --lane: #101204; --lane-text: #b6c2cf; --card: #22272b; --card-hover: #2c333a;
                                    --card-text: #dee4ea; --card-muted: #9fadbc;
                                    --card-shadow: 0 1px 1px rgba(0, 0, 0, .5), 0 0 1px rgba(0, 0, 0, .5);
                                    --drop: rgba(255, 255, 255, .08); --hover: rgba(255, 255, 255, .08); --muted: #9fadbc; }
.kb__head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; flex-shrink: 0; }
.kb__btn { display: inline-flex; align-items: center; gap: 6px; height: 32px; min-width: 32px; justify-content: center;
           padding: 0 8px; border: 0; border-radius: 6px; background: transparent; color: var(--text-body); cursor: pointer;
           font: 600 13.5px var(--font-sans); text-decoration: none; }
.kb__btn:hover:not(:disabled) { background: var(--hover); color: var(--text-strong); }
.kb__btn--on { background: var(--brand-subtle); color: var(--text-brand); }
.kb__name { display: inline-flex; align-items: center; gap: 8px; height: 34px; padding: 0 10px; border: 0; border-radius: 6px;
            background: transparent; cursor: pointer; font: 700 18px var(--font-sans); color: var(--text-strong); }
.kb__name:hover:not(:disabled) { background: var(--hover); }
.kb__dot { width: 10px; height: 10px; border-radius: 3px; background: var(--board, var(--brand)); }
.kb__tag { font-size: 12px; color: var(--text-muted); background: var(--hover); padding: 2px 8px; border-radius: 4px; }
.kb__grow { flex: 1; }
.kb__search { display: flex; align-items: center; gap: 6px; height: 32px; padding: 0 10px; border-radius: 6px;
              border: 1px solid var(--border); background: var(--surface-card); color: var(--text-muted); }
.kb__search input { border: 0; outline: 0; background: transparent; font: 13.5px var(--font-sans); color: var(--text-strong);
                    width: 160px; }
.kb__search:focus-within { border-color: var(--brand); }
.kb__people { display: flex; align-items: center; padding: 0 4px; }
.kb__people > * + * { margin-left: -4px; }
.kb__more { margin-left: 4px; font-size: 12px; color: var(--text-muted); }
.kb__desc { margin: -4px 0 0 46px; font-size: 13px; color: var(--text-muted); }
.kb__muted { color: var(--text-muted); }
.kb__archlist { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.kb__archlist li { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 4px 0;
                   border-bottom: 1px solid var(--border-subtle); }
.kb__archlist small { color: var(--text-muted); }

/* Listas */
.kb__lanes { flex: 1; min-height: 0; display: flex; gap: 12px; align-items: flex-start; overflow-x: auto; overflow-y: hidden;
             padding: 2px 2px 16px; }
.lane { flex: 0 0 272px; display: flex; flex-direction: column; max-height: 100%; border-radius: 12px;
        background: var(--lane-c, var(--lane)); color: #fff; box-shadow: var(--card-shadow); position: relative; }
/* No escuro, a cor da coluna escurece um pouco (menos brilho em volta dos cartões escuros). */
:global([data-theme="dark"]) .lane:not(.lane--ghost) { background: color-mix(in srgb, var(--lane-c, var(--lane)) 72%, #000); }
.lane--dragging { opacity: .4; }
.lane--before::before, .lane--after::after { content: ""; position: absolute; top: 0; bottom: 0; width: 4px; border-radius: 2px;
                                             background: var(--brand); }
.lane--before::before { left: -8px; }
.lane--after::after { right: -8px; }
.lane__head { display: flex; align-items: center; gap: 4px; padding: 8px 8px 4px 12px; cursor: grab; }
.lane__head--fixed { cursor: default; }
.lane__head--fixed .lane__name { cursor: default; }
.lane__name { flex: 1; min-width: 0; margin: 0; padding: 6px 0; font: 700 14px/20px var(--font-sans); color: #fff;
              overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer;
              text-shadow: 0 1px 1px rgba(0, 0, 0, .12); }
/* Editar o nome (da coluna ou da lista nova): campo translúcido sobre a cor da coluna, texto branco — não um bloco branco. */
.lane__rename { flex: 1; min-width: 0; font: 700 14px/20px var(--font-sans); padding: 4px 8px; border: 2px solid rgba(255, 255, 255, .85);
                border-radius: 6px; background: rgba(0, 0, 0, .22); color: #fff; outline: 0; }
.lane__rename::selection, .lane__input::selection { background: rgba(255, 255, 255, .35); color: #fff; }
.lane__done { color: #fff; font-size: 13px; }
.lane__count { font-size: 12px; font-weight: 700; color: #fff; padding: 1px 8px; border-radius: 10px; background: rgba(0, 0, 0, .14); }
.lane__menu { width: 32px; height: 32px; border: 0; border-radius: 8px; background: transparent; color: #fff; cursor: pointer; }
.lane__menu:hover { background: rgba(255, 255, 255, .22); }
.lane__colors { display: flex; flex-wrap: wrap; gap: 6px; padding: 4px 12px 8px; }
.lane__colors--new { padding: 0; }
.lane__swatch { width: 24px; height: 24px; display: grid; place-items: center; padding: 0; border-radius: 6px; cursor: pointer;
                color: #fff; border: 2px solid rgba(255, 255, 255, .85); font-size: 11px; line-height: 1; }
.lane__swatch i { display: block; font-size: 11px; line-height: 1; }
.lane__swatch[aria-checked="true"] { box-shadow: 0 0 0 2px rgba(0, 0, 0, .35); }
.lane__swatch--x { background: rgba(0, 0, 0, .18); }
.lane__cards { list-style: none; margin: 0; padding: 2px 8px; display: flex; flex-direction: column; gap: 8px; overflow-y: auto;
               min-height: 8px; }
.lane__new, .lane__newlist { display: flex; align-items: center; gap: 8px; margin: 4px 8px 8px; padding: 6px 8px; border: 0;
                             border-radius: 8px; background: transparent; color: rgba(255, 255, 255, .92); cursor: pointer;
                             text-align: left; font: 600 14px var(--font-sans); }
.lane__new:hover { background: rgba(255, 255, 255, .2); color: #fff; }
.lane__add { display: flex; flex-direction: column; gap: 8px; padding: 4px 8px 8px; }
.lane__add textarea, .lane__input { resize: none; border: 0; border-radius: 8px; padding: 8px 12px; outline: 0;
                                    font: 14px/20px var(--font-sans); background: var(--card); color: var(--card-text);
                                    box-shadow: var(--card-shadow); }
.lane__input { background: rgba(0, 0, 0, .22); color: #fff; box-shadow: inset 0 0 0 2px rgba(255, 255, 255, .85); font-weight: 600; }
.lane__input::placeholder { color: rgba(255, 255, 255, .75); }
.lane__add > div { display: flex; align-items: center; gap: 4px; }
.lane__x { width: 32px; height: 32px; border: 0; border-radius: 6px; background: transparent; color: #fff; cursor: pointer; }
.lane__x:hover { background: rgba(255, 255, 255, .2); }
.lane--ghost { background: color-mix(in srgb, var(--lane) 55%, transparent); box-shadow: none; }
.lane--ghost:hover { background: color-mix(in srgb, var(--lane) 80%, transparent); }
.lane--ghost-open { background: var(--lane-c, var(--lane)); box-shadow: var(--card-shadow); }
.lane__newlist { margin: 0; padding: 12px; width: 100%; color: var(--lane-text); }
.lane__newlist:hover { background: transparent; }
.lane__add .lane__input { margin-top: 4px; }

/* Cartões */
.tcard { position: relative; display: flex; flex-direction: column; gap: 4px; padding: 8px 12px; border-radius: 8px;
         background: var(--card); box-shadow: var(--card-shadow); cursor: pointer; color: var(--card-text); --muted: var(--card-muted); }
.tcard:hover { background: var(--card-hover); box-shadow: var(--card-shadow), inset 0 0 0 2px var(--brand); }
.tcard:focus-visible { outline: 0; box-shadow: inset 0 0 0 2px var(--brand); }
.tcard--dragging { opacity: .35; }
.tcard-drop { height: 38px; border-radius: 8px; background: rgba(0, 0, 0, .16); flex-shrink: 0; }
.tcard__edit { position: absolute; top: 6px; right: 6px; width: 26px; height: 26px; border-radius: 50%; display: grid;
               place-items: center; font-size: 11px; color: var(--muted); background: var(--card-hover); opacity: 0; }
.tcard:hover .tcard__edit { opacity: 1; }
.tcard__labels { display: flex; flex-wrap: wrap; gap: 4px; padding-top: 2px; }
.tcard__label { max-width: 100%; min-width: 40px; height: 16px; padding: 0 8px; border-radius: 4px; color: #fff;
                font: 600 12px/16px var(--font-sans); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tcard__title { margin: 0; padding-right: 18px; font: 400 14px/20px var(--font-sans); word-break: break-word;
                color: var(--card-text); }
.tcard__foot { display: flex; align-items: flex-end; justify-content: space-between; gap: 6px; padding-bottom: 2px; }
.tcard__badges { display: flex; flex-wrap: wrap; gap: 2px 4px; min-width: 0; }
.tcard__people { display: flex; flex-shrink: 0; }
.tcard__people > * + * { margin-left: -4px; }
.badge { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 4px; border-radius: 3px;
         font: 400 12px var(--font-sans); color: var(--muted); }
.badge i { font-size: 12px; }
.badge--high { color: #b65c02; }
:global([data-theme="dark"]) .badge--high { color: #fea362; }
.badge--urgent { background: #c9372c; color: #fff; padding: 0 6px; font-weight: 600; }
.due--soon { background: #f5cd47; color: #172b4d; padding: 0 6px; }
.due--late { background: #c9372c; color: #fff; padding: 0 6px; }
.due--done { background: #1f845a; color: #fff; padding: 0 6px; }
@media (max-width: 760px) {
  .lane { flex-basis: 84vw; }
  .kb__search input { width: 110px; }
}
</style>
