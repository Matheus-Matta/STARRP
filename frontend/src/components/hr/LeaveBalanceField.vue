<script setup lang="ts">
/**
 * No formulário de férias: o saldo do funcionário escolhido (por período aquisitivo, com o prazo) e, conforme a pessoa
 * preenche, até quando vão as férias e o dia de voltar. Só mostra: quem decide é o backend ao salvar (a regra completa
 * da CLT), e o motivo da recusa volta no campo certo.
 */
import { useQuery } from "@tanstack/vue-query";
import { computed } from "vue";

import { hrApi } from "@/api/hr";
import { date } from "@/utils/format";
import { openPeriods, STATE_TONE, startProblem, vacationDates } from "@/utils/leave";

const props = defineProps<{ context?: Record<string, unknown> }>();

const employee = computed(() => (props.context?.employee ? String(props.context.employee) : ""));
const editing = computed(() => Boolean(props.context?.id));
const query = useQuery({
  queryKey: computed(() => ["hr", "leave-summary", employee.value, props.context?.updated_at]),
  queryFn: () => hrApi.leaveSummary(employee.value),
  enabled: computed(() => Boolean(employee.value)),
});
const summary = computed(() => query.data.value);
/** O que interessa para programar: os períodos com saldo e o que está correndo. */
const periods = computed(() => (summary.value?.periods ?? []).filter((p) => p.state !== "done" && p.state !== "lost"));
const open = computed(() => openPeriods(summary.value?.periods ?? []));
const dates = computed(() => vacationDates(props.context?.start_date, props.context?.days));
const weekday = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("pt-BR", { weekday: "long" });
const warning = computed(() => startProblem(props.context?.start_date));
const asked = computed(() => Number(props.context?.days || 0) + Number(props.context?.sold_days || 0));
/** Pedido maior que o saldo do período mais antigo (de onde as férias saem). Na edição, o saldo já desconta estas. */
const over = computed(() => {
  const first = open.value[0];
  return !editing.value && first && asked.value > first.remaining ? first.remaining : null;
});
</script>

<template>
  <section class="lb" aria-live="polite">
    <p v-if="!employee" class="lb__empty"><i class="pi pi-info-circle" /> Escolha o funcionário para ver o saldo de férias.</p>
    <p v-else-if="query.isLoading.value" class="lb__empty"><i class="pi pi-spin pi-spinner" /> Buscando o saldo…</p>
    <template v-else-if="summary">
      <div class="lb__head">
        <div><small>Dias para tirar</small><strong>{{ summary.available_days }}</strong></div>
        <div v-if="summary.expired" class="lb__alert">
          <i class="pi pi-exclamation-triangle" />
          {{ summary.expired === 1 ? "1 período vencido" : `${summary.expired} períodos vencidos` }}: a empresa paga em dobro.
          Programe primeiro.
        </div>
        <div v-else-if="!open.length && summary.first_vacation_from" class="lb__note">
          Primeiras férias a partir de <b>{{ date(summary.first_vacation_from) }}</b> (12 meses de casa).
        </div>
      </div>
      <table v-if="periods.length" class="lb__table">
        <thead>
          <tr><th>Período aquisitivo</th><th>Direito</th><th>Usados</th><th>Saldo</th><th>Tirar até</th><th>Situação</th></tr>
        </thead>
        <tbody>
          <tr v-for="p in periods" :key="p.start" :class="{ 'lb__row--next': p === open[0] }">
            <td>{{ date(p.start) }} a {{ date(p.end) }}</td>
            <td>{{ p.entitled }} dias<small v-if="p.unjustified"> ({{ p.unjustified }} faltas)</small></td>
            <td>{{ p.used }}<small v-if="p.sold"> ({{ p.sold }} vendidos)</small><small v-if="p.parts"> · {{ p.parts }}/3 partes</small></td>
            <td><b>{{ p.state === "acquiring" ? "—" : p.remaining }}</b></td>
            <td>{{ date(p.deadline) }}</td>
            <td><span class="pill" :class="`pill--${STATE_TONE[p.state]}`">{{ p.state_label }}</span></td>
          </tr>
        </tbody>
      </table>
      <p v-if="open.length" class="lb__hint">
        As férias saem do período mais antigo com saldo (o destacado). Até 3 partes: uma com 14 dias ou mais e nenhuma com
        menos de 5. Pode vender até 1/3.
      </p>
    </template>

    <div v-if="dates" class="lb__dates" :class="{ 'lb__dates--bad': warning || over !== null }">
      <span><small>Último dia</small><b>{{ date(dates.end) }}</b> ({{ weekday(dates.end) }})</span>
      <span><small>Volta ao trabalho</small><b>{{ date(dates.back) }}</b> ({{ weekday(dates.back) }})</span>
    </div>
    <p v-if="warning" class="lb__warn"><i class="pi pi-exclamation-circle" /> {{ warning }}</p>
    <p v-if="over !== null" class="lb__warn">
      <i class="pi pi-exclamation-circle" /> O período mais antigo tem {{ over }} dias de saldo, e você pediu {{ asked }}
      (dias + vendidos).
    </p>
  </section>
</template>

<style scoped>
.lb { display: flex; flex-direction: column; gap: 10px; padding: 12px 14px; border: 1px solid var(--border);
      border-radius: 12px; background: var(--surface-card); }
.lb__empty { margin: 0; color: var(--text-muted); font-size: 13px; }
.lb__head { display: flex; gap: 18px; align-items: center; flex-wrap: wrap; }
.lb__head > div:first-child { display: flex; flex-direction: column; }
.lb__head small, .lb__dates small { font-size: 12px; color: var(--text-muted); font-weight: 600; }
.lb__head strong { font: 800 22px var(--font-sans); color: var(--text-strong); }
.lb__alert { color: var(--danger-text, #b42318); font-size: 13px; font-weight: 600; }
.lb__note { font-size: 13px; color: var(--text-muted); }
.lb__table { width: 100%; border-collapse: collapse; font-size: 13px; }
.lb__table th { text-align: left; font-size: 12px; color: var(--text-muted); font-weight: 600; padding: 4px 8px;
                border-bottom: 1px solid var(--border-subtle); }
.lb__table td { padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); }
.lb__table small { color: var(--text-muted); }
.lb__row--next td { background: var(--surface-hover, rgba(0, 0, 0, .03)); }
.lb__row--next td:first-child { box-shadow: inset 3px 0 0 var(--brand, #4f46e5); }
.lb__hint { margin: 0; font-size: 12.5px; color: var(--text-muted); }
.lb__dates { display: flex; gap: 24px; flex-wrap: wrap; padding-top: 8px; border-top: 1px solid var(--border-subtle); font-size: 13px; }
.lb__dates span { display: flex; flex-direction: column; }
.lb__dates b { font-size: 15px; color: var(--text-strong); }
.lb__warn { margin: 0; color: var(--danger-text, #b42318); font-size: 13px; }
@media (max-width: 760px) { .lb__table th:nth-child(3), .lb__table td:nth-child(3) { display: none; } }
</style>
