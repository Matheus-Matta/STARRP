<script setup lang="ts">
/**
 * Aba "Férias e faltas" do funcionário: o saldo de cada período aquisitivo (com o prazo e o que venceu), as próximas
 * férias, as faltas do último ano por tipo e as listas de férias e de faltas, com atalhos para lançar.
 */
import { useQuery } from "@tanstack/vue-query";
import Button from "primevue/button";
import { computed } from "vue";
import { useRouter } from "vue-router";

import { hrApi } from "@/api/hr";
import EmbeddedList from "@/components/resource/EmbeddedList.vue";
import { absenceColumns, vacationColumns } from "@/resources/hr";
import type { ListViewDef } from "@/resources/types";
import { useSession } from "@/stores/session";
import { date } from "@/utils/format";
import { STATE_TONE } from "@/utils/leave";

const props = defineProps<{ id: string; values: Record<string, unknown> }>();
const router = useRouter();
const session = useSession();

const query = useQuery({
  queryKey: computed(() => ["hr", "leave-summary", props.id, props.values.updated_at]),
  queryFn: () => hrApi.leaveSummary(props.id),
});
const summary = computed(() => query.data.value);
const periods = computed(() => [...(summary.value?.periods ?? [])].reverse());
const unjustified = computed(() => summary.value?.absences_12m.find((a) => a.kind === "unjustified")?.days ?? 0);
const canCreate = computed(() => session.can("hr.create") && props.values.status !== "terminated");

const vacationList: ListViewDef = { endpoint: "/hr/vacations/", params: (id) => ({ employee: id }), ordering: "-start_date",
                                    searchable: false, columns: vacationColumns.filter((c) => c.key !== "employee_name"),
                                    rowLink: (row) => `/cadastros/ferias/${row.id}` };
const absenceList: ListViewDef = { endpoint: "/hr/absences/", params: (id) => ({ employee: id }), ordering: "-start_date",
                                   searchable: false, columns: absenceColumns.filter((c) => c.key !== "employee_name"),
                                   rowLink: (row) => `/cadastros/faltas-e-afastamentos/${row.id}` };
const open = (resource: string) => router.push({ path: `/cadastros/${resource}/novo`, query: { employee: props.id } });
</script>

<template>
  <div class="lv">
    <div class="lv__cards">
      <div class="lv__card"><small>Dias para tirar</small><strong>{{ summary?.available_days ?? "—" }}</strong>
        <em v-if="summary && !summary.available_days && summary.first_vacation_from && !summary.periods.some((p) => p.state !== 'acquiring')">
          primeiras férias a partir de {{ date(summary.first_vacation_from) }}</em></div>
      <div class="lv__card" :class="{ 'lv__card--bad': summary?.expired }"><small>Períodos vencidos</small>
        <strong>{{ summary?.expired ?? "—" }}</strong><em v-if="summary?.expired">a empresa paga em dobro</em></div>
      <div class="lv__card"><small>Próximas férias</small>
        <strong v-if="summary?.next">{{ date(summary.next.start_date) }}</strong><strong v-else>—</strong>
        <em v-if="summary?.next">{{ summary.next.days }} dias, até {{ date(summary.next.end_date) }}</em></div>
      <div class="lv__card" :class="{ 'lv__card--bad': unjustified > 5 }"><small>Faltas injustificadas (12 meses)</small>
        <strong>{{ unjustified }}</strong><em v-if="unjustified > 5">mais de 5 reduz as férias</em></div>
      <div v-if="canCreate" class="lv__actions">
        <Button label="Programar férias" icon="pi pi-sun" size="small" @click="open('ferias')" />
        <Button label="Lançar falta ou afastamento" icon="pi pi-calendar-times" size="small" severity="secondary"
                @click="open('faltas-e-afastamentos')" />
      </div>
    </div>

    <section class="lv__block">
      <h3>Períodos aquisitivos</h3>
      <p class="lv__muted">A cada 12 meses de casa, um período. O prazo para tirar é de 12 meses depois que ele fecha.
        Faltas injustificadas reduzem os dias (mais de 5: 24 dias; mais de 14: 18; mais de 23: 12; mais de 32: nenhum).</p>
      <p v-if="query.isLoading.value" class="lv__muted"><i class="pi pi-spin pi-spinner" /> Carregando…</p>
      <table v-else-if="periods.length" class="lv__table">
        <thead>
          <tr><th>Período</th><th>Faltas</th><th>Direito</th><th>Usados</th><th>Saldo</th><th>Tirar até</th><th>Situação</th></tr>
        </thead>
        <tbody>
          <tr v-for="p in periods" :key="p.start">
            <td>{{ date(p.start) }} a {{ date(p.end) }}</td>
            <td>{{ p.unjustified }}<small v-if="p.inss_days"> · {{ p.inss_days }} dias INSS</small></td>
            <td>{{ p.entitled }} dias</td>
            <td>{{ p.used }}<small v-if="p.sold"> ({{ p.sold }} vendidos)</small><small v-if="p.parts"> · {{ p.parts }}/3 partes</small></td>
            <td><b>{{ p.state === "acquiring" ? "—" : p.remaining }}</b></td>
            <td>{{ date(p.deadline) }}</td>
            <td><span class="pill" :class="`pill--${STATE_TONE[p.state]}`">{{ p.state_label }}</span></td>
          </tr>
        </tbody>
      </table>
      <p v-else class="lv__muted">Sem data de admissão: preencha no Contrato para calcular as férias.</p>
    </section>

    <section v-if="summary?.absences_12m.length" class="lv__block">
      <h3>Faltas e afastamentos nos últimos 12 meses</h3>
      <ul class="lv__kinds">
        <li v-for="a in summary.absences_12m" :key="a.kind">
          <span>{{ a.label }}</span>
          <b>{{ a.kind === "late" ? `${a.hours.toLocaleString("pt-BR")} h` : `${a.days} ${a.days === 1 ? "dia" : "dias"}` }}</b>
          <small>{{ a.count }} {{ a.count === 1 ? "lançamento" : "lançamentos" }}</small>
        </li>
      </ul>
    </section>

    <section class="lv__block">
      <h3>Férias</h3>
      <EmbeddedList :view="vacationList" :id="id" :values="values" :title="`${values.name} - Férias`" compact />
    </section>
    <section class="lv__block">
      <h3>Faltas e afastamentos</h3>
      <EmbeddedList :view="absenceList" :id="id" :values="values" :title="`${values.name} - Faltas e afastamentos`" compact />
    </section>
  </div>
</template>

<style scoped>
.lv { display: flex; flex-direction: column; gap: 16px; }
.lv__cards { display: flex; gap: 12px; flex-wrap: wrap; align-items: stretch; }
.lv__card { display: flex; flex-direction: column; gap: 2px; min-width: 170px; padding: 12px 14px; border: 1px solid var(--border);
            border-radius: 12px; background: var(--surface-card); }
.lv__card small { font-size: 12px; color: var(--text-muted); font-weight: 600; }
.lv__card strong { font: 800 22px var(--font-sans); color: var(--text-strong); }
.lv__card em { font-style: normal; font-size: 12px; color: var(--text-muted); }
.lv__card--bad { border-color: var(--danger); background: var(--danger-subtle); }
.lv__card--bad strong, .lv__card--bad em { color: var(--danger-text); }
.lv__actions { display: flex; gap: 8px; align-items: center; margin-left: auto; flex-wrap: wrap; }
.lv__block { display: flex; flex-direction: column; gap: 8px; padding: 14px 16px; border: 1px solid var(--border);
             border-radius: 12px; background: var(--surface-card); }
.lv__block h3 { margin: 0; font-size: 15px; color: var(--text-strong); }
.lv__muted { margin: 0; font-size: 13px; color: var(--text-muted); }
.lv__table { width: 100%; border-collapse: collapse; font-size: 13px; }
.lv__table th { text-align: left; font-size: 12px; color: var(--text-muted); font-weight: 600; padding: 4px 8px;
                border-bottom: 1px solid var(--border-subtle); }
.lv__table td { padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); }
.lv__table small { color: var(--text-muted); }
.lv__kinds { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
             gap: 8px 20px; font-size: 13px; }
.lv__kinds li { display: grid; grid-template-columns: 1fr auto; column-gap: 8px; }
.lv__kinds small { grid-column: 1 / -1; color: var(--text-muted); font-size: 11.5px; }
@media (max-width: 760px) {
  .lv__table th:nth-child(2), .lv__table td:nth-child(2), .lv__table th:nth-child(4), .lv__table td:nth-child(4) { display: none; }
}
</style>
