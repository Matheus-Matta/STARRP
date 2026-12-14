<script setup lang="ts">
/**
 * Quanto o funcionário custa por mês: salário + encargos (FGTS, provisões...) + benefícios. Os padrão da empresa vêm
 * de RH → Encargos e benefícios; os dele, da seção Remuneração. Só quem tem "ver salários" vê este painel.
 */
import { computed } from "vue";

import type { MonthlyCost } from "@/api/hr";
import type { FormActionContext } from "@/resources/types";
import { useSession } from "@/stores/session";
import { money } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const session = useSession();
const cost = computed(() => props.ctx.values.monthly_cost as MonthlyCost | undefined);
const visible = computed(() => session.can("hr.view_salaries") && Boolean(cost.value));
const pct = (part: string) => (Number(cost.value?.salary) ? `${((Number(part) / Number(cost.value!.salary)) * 100)
  .toLocaleString("pt-BR", { maximumFractionDigits: 1 })}% do salário` : "");
</script>

<template>
  <section v-if="visible && cost" class="ec">
    <div class="ec__total">
      <small>Total por mês para a empresa</small>
      <strong>{{ money(cost.total) }}</strong>
    </div>
    <div class="ec__parts">
      <div><small>Salário</small><b>{{ money(cost.salary) }}</b></div>
      <span class="ec__op">+</span>
      <div><small>Encargos</small><b>{{ money(cost.charges) }}</b><em>{{ pct(cost.charges) }}</em></div>
      <span class="ec__op">+</span>
      <div><small>Benefícios</small><b>{{ money(cost.benefits) }}</b></div>
    </div>
    <ul v-if="cost.lines.length" class="ec__lines">
      <li v-for="(l, i) in cost.lines" :key="i">
        <span><i :class="l.kind === 'charge' ? 'pi pi-percentage' : 'pi pi-gift'" /> {{ l.name }}
          <small v-if="l.origin === 'default'">padrão da empresa</small></span>
        <b>{{ money(l.amount) }}</b>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.ec { display: grid; grid-template-columns: auto 1fr; gap: 10px 24px; padding: 14px 16px; border-radius: 12px;
      border: 1px solid var(--border); background: var(--surface-card); align-items: center; }
.ec__total { display: flex; flex-direction: column; gap: 2px; }
.ec__total small, .ec__parts small { font-size: 12px; color: var(--text-muted); font-weight: 600; }
.ec__total strong { font: 800 24px var(--font-sans); color: var(--text-strong); }
.ec__parts { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
.ec__parts div { display: flex; flex-direction: column; }
.ec__parts b { font-size: 15px; color: var(--text-strong); }
.ec__parts em { font-style: normal; font-size: 11.5px; color: var(--text-muted); }
.ec__op { color: var(--text-subtle); font-weight: 700; }
.ec__lines { grid-column: 1 / -1; margin: 0; padding: 8px 0 0; list-style: none; border-top: 1px solid var(--border-subtle);
             display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 4px 20px; font-size: 13px; }
.ec__lines li { display: flex; justify-content: space-between; gap: 8px; }
.ec__lines i { color: var(--text-muted); font-size: 11px; }
.ec__lines small { color: var(--text-subtle); font-size: 11px; }
@media (max-width: 760px) { .ec { grid-template-columns: 1fr; } }
</style>
