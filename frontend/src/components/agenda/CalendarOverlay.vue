<script setup lang="ts">
/**
 * A agenda, por cima da tela atual (abre pelo ícone da barra principal; Esc ou o X fecham). Mês com os itens de cada
 * dia e, ao lado, o dia escolhido: eventos (meus e em que fui marcado), prazos das tarefas dos meus quadros e férias
 * (para quem vê o RH). Clique no evento abre o evento; na tarefa ou nas férias, leva até ela.
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { type AgendaItem, agendaApi } from "@/api/agenda";
import { todayIso, useAgenda } from "@/stores/agenda";
import { useSession } from "@/stores/session";
import { byDay, dayLabel, monthGrid, monthLabel, shiftMonth, timeOf, WEEKDAYS } from "@/utils/calendar";
import { colorOf, softOf } from "@/utils/palette";

import EventDialog from "./EventDialog.vue";

const agenda = useAgenda();
const session = useSession();
const router = useRouter();
const queryClient = useQueryClient();

const selected = ref(agenda.focus);
watch(() => agenda.focus, (day) => (selected.value = day));
const grid = computed(() => monthGrid(selected.value));
const month = computed(() => selected.value.slice(0, 7));

const kinds = ref({ event: true, task: true, vacation: true });
const query = useQuery({
  queryKey: computed(() => ["agenda", grid.value.start, grid.value.end]),
  queryFn: () => agendaApi.feed(grid.value.start, grid.value.end),
  enabled: computed(() => agenda.open),
  staleTime: 30_000,
});
const items = computed(() => (query.data.value?.items ?? []).filter((i) => kinds.value[i.kind]));
const days = computed(() => byDay(items.value));
const dayItems = computed(() => days.value.get(selected.value) ?? []);
const hasTasks = computed(() => session.hasModule("boards"));
const hasHr = computed(() => session.hasModule("hr") && session.can("hr.view"));
const today = computed(() => todayIso());

const go = (n: number) => (selected.value = shiftMonth(selected.value, n));
const goToday = () => (selected.value = todayIso());

const dialog = ref(false);
const dialogEvent = ref<string | null>(null);
const dialogDay = ref<string | undefined>();
function newEvent(day = selected.value) {
  dialogEvent.value = null;
  dialogDay.value = day;
  dialog.value = true;
}
function openItem(item: AgendaItem) {
  if (item.kind === "event") {
    dialogEvent.value = item.id;
    dialog.value = true;
    return;
  }
  if (item.url) {
    agenda.close();
    router.push(item.url);
  }
}
const refresh = () => queryClient.invalidateQueries({ queryKey: ["agenda"] });

const kindIcon = (item: AgendaItem) => (item.kind === "task" ? (item.done ? "pi pi-check-circle" : "pi pi-check-square")
  : item.kind === "vacation" ? "pi pi-sun" : "pi pi-calendar");
const kindLabel = (item: AgendaItem) => (item.kind === "task" ? `Tarefa · ${item.board}`
  : item.kind === "vacation" ? "Férias (RH)" : `${item.category_label}${item.mine ? "" : ` · de ${item.owner}`}`);

function onKey(event: KeyboardEvent) {
  if (!agenda.open || dialog.value) return;
  if (event.key === "Escape") agenda.close();
}
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <Teleport to="body">
    <Transition name="cal">
      <div v-if="agenda.open" class="cal-scrim" @click.self="agenda.close()">
        <section class="cal" role="dialog" aria-modal="true" aria-label="Agenda">
          <header class="cal__head">
            <i class="pi pi-calendar cal__icon" />
            <h2>Agenda</h2>
            <div class="cal__nav">
              <Button icon="pi pi-chevron-left" text rounded aria-label="Mês anterior" @click="go(-1)" />
              <strong class="cal__month">{{ monthLabel(selected) }}</strong>
              <Button icon="pi pi-chevron-right" text rounded aria-label="Próximo mês" @click="go(1)" />
              <Button label="Hoje" size="small" severity="secondary" outlined @click="goToday" />
            </div>
            <span class="cal__grow" />
            <div class="cal__filters" role="group" aria-label="Mostrar">
              <button type="button" :class="{ on: kinds.event }" :aria-pressed="kinds.event" @click="kinds.event = !kinds.event">
                <i class="pi pi-calendar" /> Eventos</button>
              <button v-if="hasTasks" type="button" :class="{ on: kinds.task }" :aria-pressed="kinds.task"
                      @click="kinds.task = !kinds.task"><i class="pi pi-check-square" /> Tarefas</button>
              <button v-if="hasHr" type="button" :class="{ on: kinds.vacation }" :aria-pressed="kinds.vacation"
                      @click="kinds.vacation = !kinds.vacation"><i class="pi pi-sun" /> Férias</button>
            </div>
            <Button label="Novo evento" icon="pi pi-plus" size="small" @click="newEvent()" />
            <Button icon="pi pi-times" text rounded aria-label="Fechar a agenda" @click="agenda.close()" />
          </header>

          <div class="cal__body">
            <div class="cal__month-grid" :class="{ 'cal__month-grid--loading': query.isFetching.value }">
              <div v-for="w in WEEKDAYS" :key="w" class="cal__wd">{{ w }}</div>
              <template v-for="week in grid.weeks" :key="week[0]">
                <button v-for="day in week" :key="day" type="button" class="cal__day"
                        :class="{ 'cal__day--out': day.slice(0, 7) !== month, 'cal__day--today': day === today,
                                  'cal__day--sel': day === selected }"
                        :aria-label="dayLabel(day)" :aria-pressed="day === selected" @click="selected = day"
                        @dblclick="newEvent(day)">
                  <span class="cal__num">{{ Number(day.slice(8, 10)) }}</span>
                  <span v-for="item in (days.get(day) ?? []).slice(0, 3)" :key="item.key" class="cal__chip"
                        :class="{ 'cal__chip--done': item.done }"
                        :style="{ '--c': colorOf(item.color), '--soft': softOf(item.color, 20) }">
                    <i v-if="item.kind !== 'event'" :class="kindIcon(item)" />
                    <b v-if="timeOf(item)">{{ timeOf(item) }}</b> {{ item.title }}
                  </span>
                  <small v-if="(days.get(day)?.length ?? 0) > 3" class="cal__more">+{{ days.get(day)!.length - 3 }} mais</small>
                </button>
              </template>
            </div>

            <aside class="cal__side" aria-live="polite">
              <div class="cal__sidehead">
                <strong>{{ dayLabel(selected) }}</strong>
                <Button icon="pi pi-plus" text rounded size="small" aria-label="Novo evento neste dia" @click="newEvent(selected)" />
              </div>
              <p v-if="!dayItems.length" class="cal__empty">Nada neste dia. Clique duas vezes num dia para marcar um evento.</p>
              <ul v-else class="cal__list">
                <li v-for="item in dayItems" :key="item.key">
                  <button type="button" class="cal__item" :style="{ '--c': colorOf(item.color) }" @click="openItem(item)">
                    <span class="cal__time">{{ timeOf(item) || "Dia todo" }}</span>
                    <span class="cal__what">
                      <b :class="{ 'cal__strike': item.done }"><i :class="kindIcon(item)" /> {{ item.title }}</b>
                      <small>{{ kindLabel(item) }}<template v-if="item.location"> · {{ item.location }}</template></small>
                      <small v-if="item.employee_name">Funcionário: {{ item.employee_name }}</small>
                      <small v-if="item.attendees?.length">Avisados: {{ item.attendees.map((a) => a.name).join(", ") }}</small>
                    </span>
                    <i class="pi pi-angle-right" />
                  </button>
                </li>
              </ul>
            </aside>
          </div>
        </section>
      </div>
    </Transition>
    <EventDialog v-model:open="dialog" :event-id="dialogEvent" :day="dialogDay" @saved="refresh" />
  </Teleport>
</template>

<style scoped>
.cal-scrim { position: fixed; inset: 0; z-index: 1000; background: rgba(15, 18, 25, .35); display: flex;
             padding: 14px 14px 14px calc(var(--rail-w, 56px) + 14px); }
.cal { flex: 1; display: flex; flex-direction: column; min-width: 0; border-radius: 16px; overflow: hidden;
       background: var(--surface-card); border: 1px solid var(--border); box-shadow: 0 20px 60px rgba(0, 0, 0, .25); }
.cal__head { display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-bottom: 1px solid var(--border);
             flex-wrap: wrap; }
.cal__head h2 { margin: 0; font-size: 18px; color: var(--text-strong); }
.cal__icon { color: var(--brand); font-size: 18px; }
.cal__nav { display: flex; align-items: center; gap: 2px; }
.cal__month { min-width: 160px; text-align: center; text-transform: capitalize; color: var(--text-strong); }
.cal__grow { flex: 1; }
.cal__filters { display: flex; gap: 4px; }
.cal__filters button { border: 1px solid var(--border); background: transparent; border-radius: 999px; padding: 4px 10px;
                       font: 600 12.5px var(--font-sans); color: var(--text-muted); cursor: pointer; }
.cal__filters button.on { background: var(--brand-subtle); border-color: var(--brand-border); color: var(--brand-text, var(--brand)); }
.cal__body { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 320px; }
.cal__month-grid { display: grid; grid-template-columns: repeat(7, 1fr); grid-template-rows: auto repeat(6, 1fr); min-height: 0;
                   border-right: 1px solid var(--border); transition: opacity .15s; }
.cal__month-grid--loading { opacity: .7; }
.cal__wd { padding: 6px 8px; font-size: 11.5px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;
           border-bottom: 1px solid var(--border-subtle); }
.cal__day { display: flex; flex-direction: column; gap: 2px; min-width: 0; min-height: 0; overflow: hidden; padding: 4px;
            border: 0; border-right: 1px solid var(--border-subtle); border-bottom: 1px solid var(--border-subtle);
            background: transparent; text-align: left; cursor: pointer; color: var(--text-strong); font-family: var(--font-sans); }
.cal__day:hover { background: var(--surface-hover); }
.cal__day--out { color: var(--text-subtle, var(--text-muted)); background: color-mix(in srgb, var(--surface-hover) 50%, transparent); }
.cal__day--sel { box-shadow: inset 0 0 0 2px var(--brand); }
.cal__num { font-size: 12.5px; font-weight: 700; width: 24px; height: 24px; display: grid; place-items: center; border-radius: 50%; }
.cal__day--today .cal__num { background: var(--brand); color: #fff; }
.cal__chip { display: block; font-size: 11.5px; line-height: 18px; padding: 0 6px; border-radius: 5px; white-space: nowrap;
             overflow: hidden; text-overflow: ellipsis; background: var(--soft); border-left: 3px solid var(--c); }
.cal__chip i { font-size: 10px; }
.cal__chip--done { text-decoration: line-through; opacity: .7; }
.cal__more { font-size: 11px; color: var(--text-muted); padding-left: 4px; }
.cal__side { display: flex; flex-direction: column; min-height: 0; padding: 10px 12px; gap: 8px; overflow-y: auto; }
.cal__sidehead { display: flex; align-items: center; justify-content: space-between; }
.cal__sidehead strong { text-transform: capitalize; color: var(--text-strong); }
.cal__empty { color: var(--text-muted); font-size: 13px; margin: 0; }
.cal__list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.cal__item { width: 100%; display: grid; grid-template-columns: 58px 1fr auto; gap: 8px; align-items: start; text-align: left;
             padding: 8px 10px; border-radius: 10px; border: 1px solid var(--border); border-left: 4px solid var(--c);
             background: var(--surface-card); cursor: pointer; font-family: var(--font-sans); color: var(--text-strong); }
.cal__item:hover { background: var(--surface-hover); }
.cal__time { font-size: 12px; font-weight: 700; color: var(--text-muted); padding-top: 1px; }
.cal__what { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.cal__what b { font-size: 13.5px; }
.cal__what b i { font-size: 11px; color: var(--c); }
.cal__what small { font-size: 12px; color: var(--text-muted); }
.cal__strike { text-decoration: line-through; }
.cal-enter-active, .cal-leave-active { transition: opacity .15s ease; }
.cal-enter-from, .cal-leave-to { opacity: 0; }
@media (max-width: 960px) {
  .cal-scrim { padding: 0; }
  .cal { border-radius: 0; }
  .cal__body { grid-template-columns: 1fr; grid-template-rows: minmax(360px, 1fr) auto; overflow-y: auto; }
  .cal__month-grid { border-right: 0; border-bottom: 1px solid var(--border); }
  .cal__chip { font-size: 0; height: 6px; padding: 0; border-left-width: 0; background: var(--c); }
  .cal__chip i, .cal__chip b { display: none; }
  .cal__month { min-width: 120px; }
}
</style>
