<script setup lang="ts">
/**
 * Cartão de uma tarefa da Cosmos em segundo plano, dentro da conversa (e na central, com `detail`).
 * Se atualiza sozinho pelo socket (evento `task`). Tudo que o dono precisa está AQUI, sem link para a central (a
 * maioria não tem acesso a ela): o andamento, as etapas, as aprovações (aprovar/recusar uma ou todas), pausar,
 * retomar, rodar agora, cancelar e o relatório final.
 */
import Button from "primevue/button";
import { computed, onMounted, ref } from "vue";

import { type CosmosAction, type CosmosTask, cosmosApi } from "@/api/cosmos";
import { useNotify } from "@/composables/useNotify";
import { useCosmos } from "@/stores/cosmos";
import { dateTime } from "@/utils/format";
import { renderMarkdown } from "@/utils/markdown";

import CosmosActionCard from "./CosmosActionCard.vue";

const props = defineProps<{ taskId: string; title?: string; detail?: boolean }>();
const cosmos = useCosmos();
const notify = useNotify();
const task = computed<CosmosTask | undefined>(() => cosmos.tasks[props.taskId]);
const loading = ref(false);
const missing = ref(false);
const busy = ref(false);
const showSteps = ref(false);
const showReport = ref(false);

const STATE: Record<string, { icon: string; tone: string }> = {
  planned: { icon: "pi pi-calendar", tone: "info" }, queued: { icon: "pi pi-clock", tone: "info" },
  running: { icon: "pi pi-spin pi-cog", tone: "brand" }, waiting: { icon: "pi pi-hourglass", tone: "warning" },
  paused: { icon: "pi pi-pause-circle", tone: "muted" }, done: { icon: "pi pi-check-circle", tone: "success" },
  failed: { icon: "pi pi-times-circle", tone: "danger" }, cancelled: { icon: "pi pi-ban", tone: "muted" },
};
const STEP_ICON: Record<string, string> = {
  pending: "pi pi-circle", running: "pi pi-spin pi-spinner", waiting: "pi pi-hourglass", done: "pi pi-check",
  failed: "pi pi-times", skipped: "pi pi-minus",
};
const state = computed(() => STATE[task.value?.status ?? "queued"] ?? STATE.queued!);
const percent = computed(() => {
  const p = task.value?.progress;
  return p && p.total ? Math.round((p.done / p.total) * 100) : 0;
});
const live = computed(() => ["queued", "running", "waiting", "planned"].includes(task.value?.status ?? ""));
const finished = computed(() => ["done", "failed", "cancelled"].includes(task.value?.status ?? ""));
const report = computed(() => renderMarkdown(task.value?.run?.report ?? ""));

async function load() {
  loading.value = true;
  try {
    cosmos.tasks[props.taskId] = await cosmosApi.task(props.taskId);
  } catch {
    missing.value = true;
  } finally {
    loading.value = false;
  }
}
onMounted(load);

async function command(name: "cancel" | "pause" | "resume" | "run-now") {
  busy.value = true;
  try {
    cosmos.tasks[props.taskId] = await cosmosApi.taskCommand(props.taskId, name);
  } catch (error) {
    notify.error(error, "Não foi possível");
  } finally {
    busy.value = false;
  }
}

async function decide(actions: CosmosAction[], approve: boolean) {
  busy.value = true;
  try {
    cosmos.tasks[props.taskId] = await cosmosApi.decideTask(props.taskId, actions.map((a) => a.id), approve);
    notify.success(approve ? "Aprovado: a tarefa continua sozinha" : "Recusado");
  } catch (error) {
    notify.error(error, "Não foi possível decidir");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <article class="task" :class="`task--${state.tone}`">
    <header class="task__head">
      <span class="task__icon"><i :class="state.icon" /></span>
      <div class="task__title">
        <small>Tarefa da Cosmos</small>
        <strong :title="task?.title ?? title">{{ task?.title ?? title ?? "Tarefa" }}</strong>
      </div>
      <span v-if="task" class="chip" :class="`chip--${state.tone}`">{{ task.status_label }}</span>
    </header>

    <p v-if="missing && !task" class="muted">Esta tarefa não está mais disponível.</p>
    <p v-else-if="!task" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando…</p>
    <template v-else>
      <p class="meta">
        {{ task.autonomy_label }} · {{ task.schedule }}<template v-if="task.priority === 'high'"> · prioridade alta</template>
        <template v-if="task.due_at"> · prazo {{ dateTime(task.due_at) }}</template>
      </p>

      <div v-if="task.progress.total && !finished" class="bar" :aria-label="`${task.progress.done} de ${task.progress.total} etapas`">
        <span :style="{ width: `${percent}%` }" />
      </div>
      <p v-if="task.next_step && !finished" class="next">
        <i class="pi pi-arrow-right" /> {{ task.next_step }}
        <small v-if="task.progress.total">({{ task.progress.done }} de {{ task.progress.total }})</small>
      </p>
      <p v-if="task.last_error" class="error"><i class="pi pi-exclamation-triangle" /> {{ task.last_error }}</p>

      <!-- Aprovações: decididas aqui mesmo (o dono não precisa da central) -->
      <section v-if="task.pending.length" class="pending">
        <p class="pending__title"><i class="pi pi-hourglass" /> {{ task.pending.length }} gravação(ões) esperando sua aprovação</p>
        <CosmosActionCard v-for="action in task.pending" :key="action.id" :action="action" :busy="busy || !task.can_manage"
                          @decide="(approve) => decide([action], approve)" />
        <div v-if="task.pending.length > 1 && task.can_manage" class="row">
          <Button label="Recusar todas" size="small" text severity="secondary" :disabled="busy" @click="decide(task.pending, false)" />
          <Button :label="`Aprovar todas (${task.pending.length})`" icon="pi pi-check" size="small" :loading="busy"
                  @click="decide(task.pending, true)" />
        </div>
      </section>

      <button v-if="task.steps.length" type="button" class="toggle" @click="showSteps = !showSteps">
        <i :class="showSteps ? 'pi pi-chevron-up' : 'pi pi-chevron-down'" /> Etapas
      </button>
      <ol v-if="showSteps || detail" class="steps">
        <li v-for="s in task.steps" :key="s.position" :class="`step--${s.status}`">
          <i :class="STEP_ICON[s.status] ?? 'pi pi-circle'" />
          <div>
            <span>{{ s.title }}</span>
            <small v-if="s.output">{{ s.output }}</small>
            <small v-if="s.error" class="error">{{ s.error }}</small>
          </div>
        </li>
      </ol>

      <template v-if="task.run?.report">
        <button type="button" class="toggle" @click="showReport = !showReport">
          <i :class="showReport ? 'pi pi-chevron-up' : 'pi pi-file'" /> Relatório da execução {{ task.run.number }}
        </button>
        <!-- eslint-disable-next-line vue/no-v-html — renderMarkdown escapa tudo antes -->
        <div v-if="showReport || detail" class="report md" v-html="report" />
      </template>
      <p v-if="task.run" class="usage">{{ task.run.queries }} consultas · {{ task.run.changes }} gravações ·
        {{ task.run.tokens.toLocaleString("pt-BR") }} tokens</p>

      <ul v-if="detail && task.events?.length" class="events">
        <li v-for="(e, i) in task.events" :key="i"><time>{{ dateTime(e.at) }}</time> {{ e.message }}</li>
      </ul>

      <div v-if="task.can_manage && !(finished && !task.recurring)" class="row row--end">
        <Button v-if="task.status === 'paused'" label="Retomar" icon="pi pi-play" size="small" text :disabled="busy"
                @click="command('resume')" />
        <Button v-else-if="live" label="Pausar" icon="pi pi-pause" size="small" text severity="secondary" :disabled="busy"
                @click="command('pause')" />
        <Button v-if="task.recurring && ['planned', 'done', 'failed'].includes(task.status)" label="Rodar agora"
                icon="pi pi-bolt" size="small" text :disabled="busy" @click="command('run-now')" />
        <Button v-if="task.status !== 'cancelled'" label="Cancelar tarefa" icon="pi pi-times" size="small" text
                severity="danger" :disabled="busy" @click="command('cancel')" />
      </div>
    </template>
  </article>
</template>

<style scoped>
.task { width: 100%; display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; border-radius: 12px;
        border: 1px solid var(--border); border-left: 3px solid var(--tone, var(--brand)); background: var(--surface-card); }
.task--info { --tone: var(--info); } .task--brand { --tone: var(--brand); } .task--warning { --tone: var(--warning); }
.task--success { --tone: var(--success); } .task--danger { --tone: var(--danger); } .task--muted { --tone: var(--border); }
.task__head { display: flex; align-items: center; gap: 10px; min-width: 0; }
.task__icon { width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; flex: none;
              background: color-mix(in srgb, var(--tone, var(--brand)) 14%, var(--surface-card)); color: var(--tone, var(--brand)); }
.task__title { display: flex; flex-direction: column; min-width: 0; flex: 1; }
.task__title small { font-size: 11px; color: var(--text-muted); }
.task__title strong { font-size: 13.5px; color: var(--text-strong); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.chip { flex: none; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
        background: color-mix(in srgb, var(--tone, var(--brand)) 14%, var(--surface-card)); color: var(--text-strong); }
.meta, .next, .usage, .muted { margin: 0; font-size: 12px; color: var(--text-muted); }
.next { color: var(--text-body); display: flex; gap: 6px; align-items: center; }
.next i { font-size: 10px; color: var(--tone, var(--brand)); }
.bar { height: 6px; border-radius: 999px; background: var(--surface-sunken); overflow: hidden; }
.bar span { display: block; height: 100%; background: var(--tone, var(--brand)); transition: width var(--dur-slow) var(--ease-out); }
.error { margin: 0; color: var(--danger-text); font-size: 12px; }
.pending { display: flex; flex-direction: column; gap: 8px; padding-top: 4px; }
.pending__title { margin: 0; font-size: 12.5px; font-weight: 600; color: var(--warning-text, var(--text-strong)); }
.row { display: flex; gap: 6px; justify-content: flex-end; flex-wrap: wrap; }
.row--end { border-top: 1px solid var(--border-subtle); padding-top: 6px; }
.toggle { align-self: flex-start; border: 0; background: none; padding: 0; cursor: pointer; color: var(--text-brand);
          font: 500 12px var(--font-sans); display: inline-flex; gap: 6px; align-items: center; }
.steps { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.steps li { display: flex; gap: 8px; font-size: 12.5px; color: var(--text-body); }
.steps li > i { font-size: 11px; margin-top: 3px; color: var(--text-muted); }
.steps li div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.steps small { color: var(--text-muted); white-space: pre-line; }
.step--done > i { color: var(--success) !important; } .step--failed > i { color: var(--danger) !important; }
.step--running > i { color: var(--brand) !important; }
.report { font-size: 12.5px; line-height: 1.5; padding: 8px 10px; border-radius: 8px; background: var(--surface-sunken);
          overflow-wrap: anywhere; }
.events { list-style: none; margin: 0; padding: 8px 0 0; border-top: 1px solid var(--border-subtle); display: flex;
          flex-direction: column; gap: 4px; font-size: 12px; color: var(--text-body); }
.events time { color: var(--text-muted); margin-right: 6px; }
</style>
