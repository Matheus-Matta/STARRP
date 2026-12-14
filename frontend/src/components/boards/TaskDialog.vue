<script setup lang="ts">
/**
 * O cartão aberto, no jeito do Trello: à esquerda o conteúdo (membros, etiquetas, prazo, descrição, checklist, anexos e
 * atividade); à direita os botões "Adicionar ao cartão" e "Ações", que abrem pequenos painéis. Cada mudança grava na
 * hora; erro do servidor aparece no próprio cartão.
 */
import Button from "primevue/button";
import DatePicker from "primevue/datepicker";
import Dialog from "primevue/dialog";
import InputText from "primevue/inputtext";
import Popover from "primevue/popover";
import Textarea from "primevue/textarea";
import { useConfirm } from "primevue/useconfirm";
import { computed, nextTick, ref, watch } from "vue";

import {
  type Board, type BoardColumn, boardsApi, type ChecklistItem, PRIORITIES, type Task, type TaskComment,
} from "@/api/boards";
import { toApiError } from "@/api/errors";
import PersonAvatar from "@/components/common/PersonAvatar.vue";
import RecordDocuments from "@/components/resource/RecordDocuments.vue";
import { useNotify } from "@/composables/useNotify";
import type { ResourceDef } from "@/resources/types";
import { useSession } from "@/stores/session";
import { dateTime } from "@/utils/format";
import { colorOf } from "@/utils/palette";

const props = defineProps<{ taskId: string | null; board: Board; columns: BoardColumn[] }>();
const emit = defineEmits<{ close: []; changed: [task: Task]; removed: [id: string] }>();
const notify = useNotify();
const confirm = useConfirm();
const session = useSession();

const task = ref<Task | null>(null);
const comments = ref<TaskComment[]>([]);
const errors = ref<Record<string, string>>({});
const title = ref("");
const description = ref("");
const editingDescription = ref(false);
const newItem = ref("");
const newComment = ref("");
const sending = ref(false);
/** Checklist e anexos só aparecem quando têm algo ou quando a pessoa pede pelo botão da direita. */
const showChecklist = ref(false);
const showFiles = ref(false);
const writingComment = ref(false);
const open = computed({ get: () => Boolean(props.taskId), set: (v) => !v && emit("close") });
/** Os anexos usam a aba Documentos comum (mesma API de todo cadastro), no endpoint das tarefas. */
const docs = { endpoint: "/boards/tasks/", name: "tarefas", permission: "boards" } as unknown as ResourceDef;

watch(() => props.taskId, async (id) => {
  task.value = null;
  comments.value = [];
  errors.value = {};
  editingDescription.value = false;
  showChecklist.value = false;
  showFiles.value = false;
  writingComment.value = false;
  if (!id) return;
  try {
    const [row, notes] = await Promise.all([boardsApi.task(id), boardsApi.comments(id)]);
    task.value = row;
    comments.value = notes;
    title.value = row.title;
    description.value = row.description;
  } catch (error) {
    notify.error(error, "Não foi possível abrir a tarefa");
    emit("close");
  }
}, { immediate: true });

async function save(body: Partial<Task>) {
  if (!task.value) return;
  errors.value = {};
  try {
    task.value = await boardsApi.updateTask(task.value.id, body);
    emit("changed", task.value);
  } catch (error) {
    const apiError = toApiError(error);
    errors.value = apiError.fields;
    if (!Object.keys(apiError.fields).length) notify.error(error, "Não foi possível salvar");
  }
}

function saveTitle() {
  const text = title.value.trim();
  if (!text) {
    title.value = task.value?.title ?? "";
    return;
  }
  if (text !== task.value?.title) save({ title: text });
}
async function saveDescription() {
  await save({ description: description.value });
  editingDescription.value = false;
}

// ── Painéis da direita (Popover) ──────────────────────────────────────────────────────────────────────────
type Pop = InstanceType<typeof Popover>;
const membersPop = ref<Pop>();
const labelsPop = ref<Pop>();
const datesPop = ref<Pop>();
const movePop = ref<Pop>();
const priorityPop = ref<Pop>();

const column = computed(() => props.columns.find((c) => c.id === task.value?.column));
const members = computed(() => props.board.member_list.filter((m) => task.value?.assignees.includes(m.id)));
const taskLabels = computed(() => props.board.labels.filter((l) => task.value?.labels.includes(l.id)));
const priorityInfo = computed(() => PRIORITIES.find((p) => p.value === task.value?.priority) ?? PRIORITIES[1]!);
const memberSearch = ref("");
const memberOptions = computed(() => {
  const text = memberSearch.value.trim().toLocaleLowerCase("pt-BR");
  return props.board.member_list.filter((m) => !text || m.name.toLocaleLowerCase("pt-BR").includes(text));
});
function toggleMember(id: number) {
  const list = task.value?.assignees ?? [];
  save({ assignees: list.includes(id) ? list.filter((a) => a !== id) : [...list, id] });
}
function moveTo(columnId: string) {
  movePop.value?.hide();
  if (columnId !== task.value?.column) save({ column: columnId });
}
function setPriority(value: Task["priority"]) {
  priorityPop.value?.hide();
  if (value !== task.value?.priority) save({ priority: value });
}

const pickDate = ref<Date | null>(null);
const pickTime = ref("");
function openDates(event: Event) {
  pickDate.value = task.value?.due_date ? new Date(`${task.value.due_date}T00:00:00`) : new Date();
  pickTime.value = task.value?.due_time?.slice(0, 5) ?? "";
  datesPop.value?.toggle(event);
}
async function clearDates() {
  await save({ due_date: null, due_time: null });
  datesPop.value?.hide();
}
async function saveDates() {
  if (!pickDate.value) return clearDates();
  await save({ due_date: pickDate.value.toLocaleDateString("sv-SE"), due_time: pickTime.value || null });
  if (!errors.value.due_date && !errors.value.due_time) datesPop.value?.hide();
}

const today = new Date().toLocaleDateString("sv-SE");
const tomorrow = (() => {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toLocaleDateString("sv-SE");
})();
const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const dueText = computed(() => {
  const t = task.value;
  if (!t?.due_date) return "";
  return `${Number(t.due_date.slice(8, 10))} de ${MONTHS[Number(t.due_date.slice(5, 7)) - 1]}`
    + `${t.due_date.slice(0, 4) === today.slice(0, 4) ? "" : ` de ${t.due_date.slice(0, 4)}`}`
    + (t.due_time ? `, ${t.due_time.slice(0, 5)}` : "");
});
/** Como no Trello: concluída = verde; vencida = vermelho; vence hoje ou amanhã = amarelo. */
const dueState = computed(() => {
  const t = task.value;
  if (!t?.due_date) return null;
  if (t.completed_at) return { cls: "due--done", text: "Concluída" };
  if (t.due_date < today) return { cls: "due--late", text: "Vencida" };
  if (t.due_date <= tomorrow) return { cls: "due--soon", text: t.due_date === today ? "Vence hoje" : "Vence amanhã" };
  return null;
});

async function addChecklist() {
  showChecklist.value = true;
  await nextTick();
  (document.getElementById("td-newitem") as HTMLInputElement | null)?.focus();
}
async function addFiles() {
  showFiles.value = true;
  await nextTick();
  document.getElementById("td-files")?.scrollIntoView({ behavior: "smooth", block: "center" });
}

function toggleLabel(id: string) {
  const labels = task.value?.labels ?? [];
  save({ labels: labels.includes(id) ? labels.filter((l) => l !== id) : [...labels, id] });
}

const checklist = computed(() => task.value?.checklist ?? []);
const checkPercent = computed(() => (checklist.value.length
  ? Math.round((checklist.value.filter((i) => i.done).length / checklist.value.length) * 100) : 0));
const saveChecklist = (items: ChecklistItem[]) => save({ checklist: items });
function addItem() {
  const text = newItem.value.trim();
  if (!text) return;
  newItem.value = "";
  saveChecklist([...checklist.value, { text, done: false }]);
}
const toggleItem = (i: number) => saveChecklist(checklist.value.map((it, n) => (n === i ? { ...it, done: !it.done } : it)));
const removeItem = (i: number) => saveChecklist(checklist.value.filter((_, n) => n !== i));
function renameItem(i: number, text: string) {
  const clean = text.trim();
  if (!clean || clean === checklist.value[i]?.text) return;
  saveChecklist(checklist.value.map((it, n) => (n === i ? { ...it, text: clean } : it)));
}

async function sendComment() {
  const text = newComment.value.trim();
  if (!text || !task.value) return;
  sending.value = true;
  try {
    comments.value = await boardsApi.comment(task.value.id, text);
    newComment.value = "";
    writingComment.value = false;
    task.value = { ...task.value, comment_count: comments.value.length };
    emit("changed", task.value);
  } catch (error) {
    notify.error(error, "Não foi possível comentar");
  } finally {
    sending.value = false;
  }
}
async function removeComment(row: TaskComment) {
  if (!task.value) return;
  try {
    await boardsApi.removeComment(task.value.id, row.id);
    comments.value = comments.value.filter((c) => c.id !== row.id);
    task.value = { ...task.value, comment_count: comments.value.length };
    emit("changed", task.value);
  } catch (error) {
    notify.error(error);
  }
}

const archive = () => task.value && save({ is_archived: !task.value.is_archived });
function remove() {
  const row = task.value;
  if (!row) return;
  confirm.require({
    header: "Excluir tarefa", message: `Excluir "${row.title}"? Para só tirar do quadro, use Arquivar.`,
    acceptProps: { label: "Excluir", severity: "danger" }, rejectProps: { label: "Cancelar", text: true },
    accept: async () => {
      try {
        await boardsApi.removeTask(row.id);
        emit("removed", row.id);
        emit("close");
      } catch (error) {
        notify.error(error);
      }
    },
  });
}
const done = computed(() => Boolean(task.value?.completed_at));
</script>

<template>
  <Dialog v-model:visible="open" modal :style="{ width: '780px' }" :breakpoints="{ '820px': '98vw' }" :draggable="false"
          dismissable-mask class="td" :pt="{ header: { class: 'td__header' } }">
    <template #header>
      <div v-if="task" class="td__head">
        <i :class="done ? 'pi pi-check-circle td__done' : 'pi pi-credit-card'" class="td__icon" />
        <div class="td__titlewrap">
          <Textarea v-model="title" class="td__title" aria-label="Título da tarefa" maxlength="200" rows="1" auto-resize
                    :invalid="!!errors.title" @blur="saveTitle"
                    @keydown.enter.prevent="($event.target as HTMLTextAreaElement).blur()" />
          <small v-if="errors.title" class="td__err">{{ errors.title }}</small>
          <small class="td__meta">na lista
            <button type="button" class="td__link" title="Mover para outra lista" @click="movePop?.toggle($event)">
              {{ column?.name ?? "—" }}</button>
            <template v-if="task.is_archived"> · <b class="td__archived"><i class="pi pi-inbox" /> arquivada</b></template>
          </small>
        </div>
      </div>
      <span v-else class="td__loading"><i class="pi pi-spin pi-spinner" /> Carregando…</span>
    </template>

    <div v-if="task" class="td__body">
      <div v-if="task.is_archived" class="td__banner">
        <i class="pi pi-inbox" /> Este cartão está arquivado e não aparece no quadro.
        <Button label="Devolver ao quadro" size="small" severity="secondary" @click="archive" />
      </div>

      <div class="td__grid">
        <!-- Conteúdo -->
        <div class="td__main">
          <div v-if="members.length || taskLabels.length || task.due_date || task.priority !== 'normal'" class="td__chips">
            <div v-if="members.length" class="td__chip">
              <h4>Membros</h4>
              <div class="td__people">
                <PersonAvatar v-for="m in members" :id="m.id" :key="m.id" :name="m.name" />
                <button type="button" class="td__round" aria-label="Escolher membros" @click="membersPop?.toggle($event)">
                  <i class="pi pi-plus" />
                </button>
              </div>
            </div>
            <div v-if="taskLabels.length" class="td__chip">
              <h4>Etiquetas</h4>
              <div class="td__labels">
                <button v-for="l in taskLabels" :key="l.id" type="button" class="td__label" :style="{ background: colorOf(l.color) }"
                        @click="labelsPop?.toggle($event)">{{ l.name }}</button>
                <button type="button" class="td__square" aria-label="Escolher etiquetas" @click="labelsPop?.toggle($event)">
                  <i class="pi pi-plus" />
                </button>
              </div>
            </div>
            <div v-if="task.due_date" class="td__chip">
              <h4>Prazo</h4>
              <button type="button" class="td__pill" @click="openDates($event)">
                {{ dueText }}
                <span v-if="dueState" class="td__state" :class="dueState.cls">{{ dueState.text }}</span>
                <i class="pi pi-angle-down" />
              </button>
            </div>
            <div v-if="task.priority !== 'normal'" class="td__chip">
              <h4>Prioridade</h4>
              <button type="button" class="td__pill" :class="`td__prio--${task.priority}`" @click="priorityPop?.toggle($event)">
                <i :class="priorityInfo.icon" /> {{ priorityInfo.label }} <i class="pi pi-angle-down" />
              </button>
            </div>
          </div>
          <small v-if="errors.assignees" class="td__err">{{ errors.assignees }}</small>
          <small v-if="errors.labels" class="td__err">{{ errors.labels }}</small>
          <small v-if="errors.due_date || errors.due_time" class="td__err">{{ errors.due_date || errors.due_time }}</small>
          <small v-if="errors.column" class="td__err">{{ errors.column }}</small>

          <section class="td__sec">
            <header>
              <i class="pi pi-align-left" />
              <h3>Descrição</h3>
              <Button v-if="task.description && !editingDescription" label="Editar" size="small" severity="secondary"
                      @click="editingDescription = true" />
            </header>
            <template v-if="editingDescription">
              <Textarea v-model="description" rows="6" auto-resize fluid autofocus maxlength="10000"
                        placeholder="Detalhes, links, o que precisa para fazer…" />
              <div class="td__actions">
                <Button label="Salvar" size="small" @click="saveDescription" />
                <Button label="Cancelar" text size="small" severity="secondary"
                        @click="description = task.description; editingDescription = false" />
              </div>
            </template>
            <p v-else-if="task.description" class="td__desctext" title="Clique para editar" @click="editingDescription = true">
              {{ task.description }}</p>
            <button v-else type="button" class="td__ghost" @click="editingDescription = true">
              Adicionar uma descrição mais detalhada…
            </button>
          </section>

          <section v-if="checklist.length || showChecklist" class="td__sec">
            <header>
              <i class="pi pi-check-square" />
              <h3>Checklist</h3>
            </header>
            <div class="td__progress">
              <small>{{ checkPercent }}%</small>
              <div class="td__bar" :class="{ 'td__bar--full': checkPercent === 100 }"><span :style="{ width: `${checkPercent}%` }" /></div>
            </div>
            <ul v-if="checklist.length" class="td__check">
              <li v-for="(item, i) in checklist" :key="item.id ?? i" :class="{ 'td__check--done': item.done }">
                <input type="checkbox" :checked="item.done" :aria-label="`Marcar ${item.text}`" @change="toggleItem(i)" />
                <input class="td__checktext" :value="item.text" maxlength="300" :aria-label="`Item ${i + 1}`"
                       @change="renameItem(i, ($event.target as HTMLInputElement).value)"
                       @keydown.enter.prevent="($event.target as HTMLInputElement).blur()" />
                <button type="button" class="td__x" :aria-label="`Tirar ${item.text}`" @click="removeItem(i)">
                  <i class="pi pi-times" />
                </button>
              </li>
            </ul>
            <form class="td__additem" @submit.prevent="addItem">
              <InputText id="td-newitem" v-model="newItem" size="small" placeholder="Adicionar um item" maxlength="300" fluid />
              <Button type="submit" label="Adicionar" size="small" :disabled="!newItem.trim()" />
            </form>
            <small v-if="errors.checklist" class="td__err">{{ errors.checklist }}</small>
          </section>

          <section v-if="showFiles" id="td-files" class="td__sec">
            <header>
              <i class="pi pi-paperclip" />
              <h3>Anexos</h3>
            </header>
            <RecordDocuments :resource="docs" :id="task.id" editable />
          </section>

          <section class="td__sec">
            <header>
              <i class="pi pi-list" />
              <h3>Atividade</h3>
            </header>
            <form class="td__comment" @submit.prevent="sendComment">
              <PersonAvatar :id="session.me?.id ?? 0" :name="session.me?.name ?? '?'" />
              <div>
                <Textarea v-model="newComment" :rows="writingComment || newComment ? 3 : 1" auto-resize fluid maxlength="5000"
                          class="td__commentbox" placeholder="Escrever um comentário…" @focus="writingComment = true"
                          @keydown.enter.ctrl.prevent="sendComment" @keydown.esc.stop="writingComment = false" />
                <div v-if="writingComment || newComment" class="td__actions">
                  <Button type="submit" label="Salvar" size="small" :loading="sending" :disabled="!newComment.trim()" />
                  <small class="td__hint">Ctrl+Enter também salva</small>
                </div>
              </div>
            </form>
            <ul v-if="comments.length" class="td__comments">
              <li v-for="c in [...comments].reverse()" :key="c.id">
                <PersonAvatar :id="c.author" :name="c.author_name" />
                <div>
                  <p class="td__who"><b>{{ c.author_name }}</b> <small>{{ dateTime(c.created_at) }}</small></p>
                  <p class="td__bubble">{{ c.text }}</p>
                  <button v-if="c.mine" type="button" class="td__mini" @click="removeComment(c)">Excluir</button>
                </div>
              </li>
            </ul>
            <p class="td__created">
              <b>{{ task.created_by_name ?? "Alguém" }}</b> criou este cartão em {{ dateTime(task.created_at) }}
            </p>
          </section>
        </div>

        <!-- Botões da direita -->
        <aside class="td__side">
          <h4>Adicionar ao cartão</h4>
          <button type="button" class="td__btn" @click="membersPop?.toggle($event)"><i class="pi pi-user" /> Membros</button>
          <button type="button" class="td__btn" @click="labelsPop?.toggle($event)"><i class="pi pi-tag" /> Etiquetas</button>
          <button type="button" class="td__btn" @click="addChecklist"><i class="pi pi-check-square" /> Checklist</button>
          <button type="button" class="td__btn" @click="openDates($event)"><i class="pi pi-clock" /> Datas</button>
          <button type="button" class="td__btn" @click="priorityPop?.toggle($event)"><i class="pi pi-flag" /> Prioridade</button>
          <button type="button" class="td__btn" @click="addFiles"><i class="pi pi-paperclip" /> Anexo</button>

          <h4>Ações</h4>
          <button type="button" class="td__btn" @click="movePop?.toggle($event)"><i class="pi pi-arrow-right" /> Mover</button>
          <button type="button" class="td__btn" @click="archive">
            <i :class="task.is_archived ? 'pi pi-replay' : 'pi pi-inbox'" /> {{ task.is_archived ? "Devolver" : "Arquivar" }}
          </button>
          <button type="button" class="td__btn td__btn--danger" @click="remove"><i class="pi pi-trash" /> Excluir</button>
        </aside>
      </div>
    </div>

    <!-- Painéis -->
    <Popover ref="membersPop">
      <div class="pop">
        <h5>Membros</h5>
        <InputText v-model="memberSearch" size="small" placeholder="Pesquisar membros" fluid />
        <small class="pop__muted">Membros do quadro</small>
        <ul class="pop__list">
          <li v-for="m in memberOptions" :key="m.id">
            <button type="button" :aria-pressed="task?.assignees.includes(m.id)" @click="toggleMember(m.id)">
              <PersonAvatar :id="m.id" :name="m.name" size="sm" />
              <span>{{ m.name }}</span>
              <i v-if="task?.assignees.includes(m.id)" class="pi pi-check" />
            </button>
          </li>
          <li v-if="!memberOptions.length" class="pop__muted">Ninguém com esse nome no quadro.</li>
        </ul>
      </div>
    </Popover>

    <Popover ref="labelsPop">
      <div class="pop">
        <h5>Etiquetas</h5>
        <p v-if="!board.labels.length" class="pop__muted">
          Este quadro ainda não tem etiquetas. Crie em "Ajustar o quadro" (botão … no topo do quadro).
        </p>
        <ul v-else class="pop__list">
          <li v-for="l in board.labels" :key="l.id" class="pop__labelrow">
            <input :id="`lbl-${l.id}`" type="checkbox" :checked="task?.labels.includes(l.id)" @change="toggleLabel(l.id)" />
            <label :for="`lbl-${l.id}`" class="pop__label" :style="{ background: colorOf(l.color) }">{{ l.name }}</label>
          </li>
        </ul>
      </div>
    </Popover>

    <Popover ref="datesPop">
      <div class="pop pop--dates">
        <h5>Datas</h5>
        <DatePicker v-model="pickDate" inline />
        <label class="pop__field">
          <span>Hora (opcional)</span>
          <InputText v-model="pickTime" type="time" size="small" />
        </label>
        <Button label="Salvar" size="small" fluid @click="saveDates" />
        <Button v-if="task?.due_date" label="Remover" size="small" severity="secondary" fluid @click="clearDates" />
      </div>
    </Popover>

    <Popover ref="priorityPop">
      <div class="pop">
        <h5>Prioridade</h5>
        <ul class="pop__list">
          <li v-for="p in PRIORITIES" :key="p.value">
            <button type="button" :class="`td__prio--${p.value}`" @click="setPriority(p.value)">
              <i :class="p.icon" /> <span>{{ p.label }}</span>
              <i v-if="task?.priority === p.value" class="pi pi-check" />
            </button>
          </li>
        </ul>
      </div>
    </Popover>

    <Popover ref="movePop">
      <div class="pop">
        <h5>Mover cartão</h5>
        <small class="pop__muted">Para a lista</small>
        <ul class="pop__list">
          <li v-for="c in columns" :key="c.id">
            <button type="button" @click="moveTo(c.id)">
              <i :class="c.is_done ? 'pi pi-check-circle' : 'pi pi-list'" /> <span>{{ c.name }}</span>
              <i v-if="task?.column === c.id" class="pi pi-check" />
            </button>
          </li>
        </ul>
      </div>
    </Popover>
  </Dialog>
</template>

<style scoped>
/* Fundo dos botões cinza do Trello, que serve no claro e no escuro. */
.td__body, .pop { --hover-bg: color-mix(in srgb, var(--text-strong) 7%, transparent);
                  --hover-strong: color-mix(in srgb, var(--text-strong) 13%, transparent);
                  --soft-shadow: 0 1px 1px rgba(9, 30, 66, .2), 0 0 1px rgba(9, 30, 66, .25); }

/* Cabeçalho */
.td__head { display: flex; gap: 12px; align-items: flex-start; width: 100%; padding-right: 8px; }
.td__icon { margin-top: 9px; font-size: 18px; color: var(--text-muted); }
.td__done { color: var(--success) !important; }
.td__titlewrap { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.td__title { font: 600 20px/1.3 var(--font-sans); border-color: transparent; background: transparent; box-shadow: none;
             padding: 4px 8px; margin-left: -8px; resize: none; width: 100%; color: var(--text-strong); }
.td__title:enabled:hover { border-color: transparent; }
.td__title:focus { border-color: var(--brand); background: var(--surface-card); }
.td__meta { color: var(--text-muted); font-size: 13px; }
.td__link { border: 0; background: none; padding: 0; color: var(--text-muted); text-decoration: underline; cursor: pointer;
            font: inherit; }
.td__link:hover { color: var(--text-strong); }
.td__archived { color: var(--warning-text); }
.td__loading { color: var(--text-muted); }
.td__err { color: var(--danger-text); font-size: 12.5px; }

/* Corpo: conteúdo + botões */
.td__body { display: flex; flex-direction: column; gap: 14px; }
.td__banner { display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-radius: 8px; font-size: 14px;
              background: var(--warning-subtle); color: var(--text-strong); }
.td__banner .p-button { margin-left: auto; }
.td__grid { display: grid; grid-template-columns: minmax(0, 1fr) 172px; gap: 20px; }
.td__main { display: flex; flex-direction: column; gap: 22px; min-width: 0; padding-left: 30px; }

.td__chips { display: flex; flex-wrap: wrap; gap: 14px 20px; }
.td__chip h4, .td__side h4 { margin: 0 0 6px; font: 600 12px var(--font-sans); color: var(--text-muted); }
.td__people { display: flex; gap: 4px; align-items: center; }
.td__round, .td__square { display: grid; place-items: center; width: 32px; height: 32px; border: 0; cursor: pointer;
                          background: var(--hover-bg); color: var(--text-body); }
.td__round { border-radius: 50%; width: 28px; height: 28px; }
.td__square { border-radius: 4px; }
.td__round:hover, .td__square:hover { background: var(--hover-strong); }
.td__labels { display: flex; flex-wrap: wrap; gap: 4px; }
.td__label { min-width: 48px; height: 32px; padding: 0 12px; border: 0; border-radius: 4px; color: #fff; cursor: pointer;
             font: 600 14px var(--font-sans); }
.td__label:hover { filter: brightness(.92); }
.td__pill { display: inline-flex; align-items: center; gap: 8px; height: 32px; padding: 0 12px; border: 0; border-radius: 4px;
            background: var(--hover-bg); color: var(--text-strong); cursor: pointer; font: 500 14px var(--font-sans); }
.td__pill:hover { background: var(--hover-strong); }
.td__pill .pi-angle-down { font-size: 12px; color: var(--text-muted); }
.td__state { padding: 0 6px; border-radius: 3px; font-size: 12px; line-height: 18px; }
.due--soon { background: #f5cd47; color: #172b4d; }
.due--late { background: #c9372c; color: #fff; }
.due--done { background: #1f845a; color: #fff; }
.td__prio--urgent, .td__prio--urgent i { color: #c9372c !important; }
.td__prio--high, .td__prio--high i { color: #b65c02 !important; }
.td__prio--low, .td__prio--low i { color: var(--text-muted) !important; }

/* Seções (Descrição, Checklist, Anexos, Atividade): ícone na margem, como no Trello */
.td__sec { display: flex; flex-direction: column; gap: 10px; }
.td__sec > header { display: flex; align-items: center; gap: 12px; margin-left: -30px; min-height: 32px; }
.td__sec > header > i { width: 18px; font-size: 17px; color: var(--text-body); text-align: center; }
.td__sec h3 { margin: 0; flex: 1; font: 600 16px var(--font-sans); color: var(--text-strong); }
.td__desctext { margin: 0; white-space: pre-wrap; font: 14px/1.55 var(--font-sans); color: var(--text-strong); cursor: pointer;
                word-break: break-word; }
.td__ghost { width: 100%; min-height: 56px; padding: 8px 12px; border: 0; border-radius: 4px; background: var(--hover-bg);
             color: var(--text-body); text-align: left; cursor: pointer; font: 500 14px var(--font-sans);
             display: flex; align-items: flex-start; }
.td__ghost:hover { background: var(--hover-strong); }
.td__actions { display: flex; gap: 8px; align-items: center; margin-top: 8px; }
.td__hint { color: var(--text-muted); font-size: 12px; }

.td__progress { display: flex; align-items: center; gap: 12px; margin-left: -30px; }
.td__progress small { width: 18px; text-align: center; font-size: 11px; color: var(--text-muted); }
.td__bar { flex: 1; height: 8px; border-radius: 4px; background: var(--hover-bg); overflow: hidden; }
.td__bar span { display: block; height: 100%; background: var(--brand); transition: width .2s ease, background .2s ease; }
.td__bar--full span { background: #1f845a; }
.td__check { list-style: none; margin: 0 0 0 -30px; padding: 0; display: flex; flex-direction: column; }
.td__check li { display: grid; grid-template-columns: 18px 1fr auto; gap: 12px; align-items: center; padding: 2px 4px 2px 0;
                border-radius: 6px; }
.td__check li:hover { background: var(--hover-bg); }
.td__check input[type="checkbox"] { width: 16px; height: 16px; margin: 0 auto; accent-color: #1f845a; cursor: pointer; }
.td__checktext { border: 1px solid transparent; background: transparent; border-radius: 4px; padding: 6px 8px;
                 font: 14px var(--font-sans); color: var(--text-strong); width: 100%; }
.td__checktext:focus { border-color: var(--brand); background: var(--surface-card); outline: 0; }
.td__check--done .td__checktext { text-decoration: line-through; color: var(--text-muted); }
.td__x { width: 28px; height: 28px; border: 0; border-radius: 4px; background: transparent; color: var(--text-muted);
         cursor: pointer; opacity: 0; }
.td__check li:hover .td__x, .td__x:focus-visible { opacity: 1; }
.td__x:hover { background: var(--hover-strong); color: var(--text-strong); }
.td__additem { display: flex; gap: 6px; }

.td__comment, .td__comments li { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 10px; align-items: start; }
.td__comment, .td__comments { margin-left: -38px; }
.td__commentbox { border-radius: 8px; box-shadow: var(--soft-shadow); }
.td__comments { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 14px; margin-top: 4px;
                margin-bottom: 0; }
.td__who { margin: 0; font-size: 14px; color: var(--text-strong); }
.td__who small { margin-left: 4px; color: var(--text-muted); font-size: 12px; }
.td__bubble { margin: 4px 0 0; padding: 8px 12px; border-radius: 8px; white-space: pre-wrap; word-break: break-word;
              font-size: 14px; background: var(--surface-card); color: var(--text-strong); box-shadow: var(--soft-shadow); }
.td__mini { border: 0; background: none; padding: 2px 0; margin-top: 2px; color: var(--text-muted); font-size: 12px;
            text-decoration: underline; cursor: pointer; }
.td__mini:hover { color: var(--danger-text); }
.td__created { margin: 0; font-size: 12.5px; color: var(--text-muted); }

/* Botões da direita */
.td__side { display: flex; flex-direction: column; gap: 8px; }
.td__side h4:not(:first-child) { margin-top: 14px; }
.td__btn { display: flex; align-items: center; gap: 8px; height: 32px; padding: 0 12px; border: 0; border-radius: 4px;
           background: var(--hover-bg); color: var(--text-strong); cursor: pointer; text-align: left;
           font: 500 14px var(--font-sans); }
.td__btn i { width: 16px; font-size: 13px; color: var(--text-body); }
.td__btn:hover { background: var(--hover-strong); }
.td__btn--danger:hover { background: #c9372c; color: #fff; }
.td__btn--danger:hover i { color: #fff; }

/* Painéis */
.pop { width: 280px; display: flex; flex-direction: column; gap: 8px; }
.pop--dates { width: auto; }
.pop h5 { margin: 0 0 4px; text-align: center; font: 600 14px var(--font-sans); color: var(--text-body); }
.pop__muted { margin: 0; color: var(--text-muted); font-size: 12px; font-weight: 600; }
.pop__list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; max-height: 300px;
             overflow-y: auto; }
.pop__list button { display: flex; align-items: center; gap: 10px; width: 100%; padding: 6px 8px; border: 0; border-radius: 4px;
                    background: transparent; color: var(--text-strong); cursor: pointer; text-align: left;
                    font: 14px var(--font-sans); }
.pop__list button:hover { background: var(--hover-bg); }
.pop__list button > span:not(.pa) { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pop__list button .pi-check { color: var(--text-body); font-size: 12px; }
.pop__labelrow { display: flex; align-items: center; gap: 8px; padding: 2px 0; }
.pop__labelrow input { width: 16px; height: 16px; cursor: pointer; }
.pop__label { flex: 1; height: 32px; padding: 0 12px; border-radius: 4px; color: #fff; cursor: pointer;
              font: 600 14px/32px var(--font-sans); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pop__label:hover { filter: brightness(.92); }
.pop__field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); }

@media (max-width: 720px) {
  .td__grid { grid-template-columns: 1fr; }
  .td__side { display: grid; grid-template-columns: 1fr 1fr; }
  .td__side h4 { grid-column: 1 / -1; }
  .td__main { padding-left: 0; }
  .td__sec > header, .td__progress, .td__check, .td__comment, .td__comments { margin-left: 0; }
}
</style>
