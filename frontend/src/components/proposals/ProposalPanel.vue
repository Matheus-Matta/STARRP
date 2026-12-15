<script setup lang="ts">
/** Painel do orçamento, acima das abas: onde ele está (enviado, visto, aceito, recusado), o que o cliente escolheu
 *  e as cobranças que o aceite gerou. */
import { computed } from "vue";
import { RouterLink } from "vue-router";

import type { AcceptedSnapshot } from "@/api/proposals";
import type { FormActionContext } from "@/resources/types";
import { dateTime, money, quantity } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const v = computed(() => props.ctx.values);
const snap = computed(() => (v.value.accepted_snapshot && Object.keys(v.value.accepted_snapshot as object).length
  ? v.value.accepted_snapshot as AcceptedSnapshot : null));
type Billing = { titles: { id: string; description: string; total: string }[];
  recurring: { id: string; description: string; amount: string }[] };
const billing = computed(() => (v.value.billing ?? { titles: [], recurring: [] }) as Billing);

const steps = computed(() => [
  { label: "Enviado", at: v.value.sent_at as string | null, icon: "pi pi-send" },
  { label: "Visto pelo cliente", at: v.value.viewed_at as string | null, icon: "pi pi-eye" },
  v.value.declined_at
    ? { label: "Recusado", at: v.value.declined_at as string, icon: "pi pi-times-circle", bad: true }
    : { label: "Aceito", at: v.value.accepted_at as string | null, icon: "pi pi-check-circle" },
  { label: "Cobranças geradas", at: v.value.billed_at as string | null, icon: "pi pi-wallet" },
]);
</script>

<template>
  <section class="panel">
    <ol class="steps">
      <li v-for="s in steps" :key="s.label" :class="{ on: s.at, bad: 'bad' in s && s.bad }">
        <i :class="s.icon" />
        <span><b>{{ s.label }}</b><small>{{ s.at ? dateTime(s.at) : "—" }}</small></span>
      </li>
    </ol>
    <p v-if="v.expired" class="warn"><i class="pi pi-clock" /> Venceu sem resposta. Em "Enviar ao cliente", recrie o link: ele ganha validade nova e o cliente volta a poder aceitar.</p>
    <p v-if="v.decline_reason" class="warn"><i class="pi pi-comment" /> Motivo do cliente: “{{ v.decline_reason }}”</p>

    <div v-if="snap" class="chosen">
      <header><strong>{{ snap.option.name }}</strong> <small>aceito por {{ snap.name }}</small></header>
      <table>
        <tbody>
          <tr v-for="row in snap.items" :key="row.item">
            <td>{{ row.name }}<small v-if="row.section"> · {{ row.section }}</small><small v-if="row.details"> · {{ row.details }}</small></td>
            <td class="r">{{ quantity(row.quantity) }} × {{ money(row.unit_price) }}</td>
            <td class="r"><b>{{ money(row.total) }}</b>{{ row.billing === "monthly" ? "/mês" : "" }}</td>
          </tr>
        </tbody>
      </table>
      <footer>
        <span>Uma vez <b>{{ money(snap.once_total) }}</b></span>
        <span>Mensal <b>{{ money(snap.monthly_total) }}</b></span>
      </footer>
    </div>

    <div v-if="billing.titles.length || billing.recurring.length" class="billed">
      <RouterLink v-for="t in billing.titles" :key="t.id" :to="`/cadastros/contas-a-receber/${t.id}`">
        <i class="pi pi-wallet" /> {{ t.description }} · {{ money(t.total) }}
      </RouterLink>
      <RouterLink v-for="r in billing.recurring" :key="r.id" :to="`/cadastros/recorrentes/${r.id}`">
        <i class="pi pi-sync" /> {{ r.description }} · {{ money(r.amount) }}/mês
      </RouterLink>
    </div>
  </section>
</template>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; }
.steps { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.steps li { display: flex; gap: 8px; align-items: center; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border-subtle);
            color: var(--text-subtle); font-size: 12.5px; }
.steps li.on { color: var(--success-text); border-color: color-mix(in srgb, var(--success) 35%, transparent); }
.steps li.on.bad { color: var(--danger-text); border-color: color-mix(in srgb, var(--danger) 35%, transparent); }
.steps span { display: flex; flex-direction: column; min-width: 0; }
.steps small { color: var(--text-muted); font-size: 11.5px; }
.warn { margin: 0; font-size: 13px; color: var(--warning-text, var(--text-body)); display: flex; gap: 6px; align-items: center; }
.chosen { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; }
.chosen header small { color: var(--text-muted); }
.chosen table { width: 100%; border-collapse: collapse; font-size: 13px; }
.chosen td { padding: 4px 0; border-bottom: 1px solid var(--border-subtle); }
.chosen td small { color: var(--text-muted); }
.chosen footer { display: flex; gap: 16px; justify-content: flex-end; font-size: 13px; color: var(--text-muted); }
.chosen footer b { color: var(--text-strong); }
.r { text-align: right; white-space: nowrap; padding-left: 12px; }
.billed { display: flex; flex-wrap: wrap; gap: 8px; }
.billed a { display: inline-flex; gap: 6px; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 12.5px;
            background: var(--brand-subtle); color: var(--text-brand); text-decoration: none; }
@media (max-width: 700px) { .steps { grid-template-columns: 1fr 1fr; } }
</style>
