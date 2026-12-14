<script setup lang="ts">
/** O que o candidato respondeu (as perguntas como estavam quando ele enviou). Os arquivos ficam na aba Documentos. */
import { computed } from "vue";
import { RouterLink } from "vue-router";

import type { Answer } from "@/api/hr";
import type { FormActionContext } from "@/resources/types";
import { formatDocument } from "@/utils/documents";
import { date } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const v = computed(() => props.ctx.values);
const answers = computed(() => (v.value.answers ?? []) as Answer[]);
const shown = (a: Answer) => {
  if (a.value === null || a.value === "" || (Array.isArray(a.value) && !a.value.length)) return "—";
  if (Array.isArray(a.value)) return a.value.join(", ");
  return a.type === "date" ? date(a.value) : a.value;
};
</script>

<template>
  <section class="ap">
    <header class="ap__head">
      <div>
        <strong>{{ v.name }}</strong>
        <span><template v-if="v.cpf">CPF {{ formatDocument(String(v.cpf)) }} · </template>
          <a :href="`mailto:${v.email}`">{{ v.email }}</a> · <a :href="`tel:${v.phone}`">{{ v.phone }}</a></span>
      </div>
      <RouterLink v-if="v.employee" :to="`/cadastros/funcionarios/${v.employee}`" class="ap__hired">
        <i class="pi pi-id-card" /> Funcionário: {{ v.employee_name }}
      </RouterLink>
    </header>
    <dl class="ap__answers">
      <template v-for="a in answers" :key="a.id">
        <dt>{{ a.label }}</dt>
        <dd :class="{ 'ap__long': a.type === 'long_text' }">
          <template v-if="a.type === 'file' && a.value"><i class="pi pi-paperclip" /> {{ a.value }}
            <small>(aba Documentos)</small></template>
          <template v-else>{{ shown(a) }}</template>
        </dd>
      </template>
    </dl>
  </section>
</template>

<style scoped>
.ap { display: flex; flex-direction: column; gap: 12px; padding: 14px 16px; border-radius: 12px; border: 1px solid var(--border);
      background: var(--surface-card); }
.ap__head { display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; }
.ap__head div { display: flex; flex-direction: column; gap: 2px; }
.ap__head strong { font-size: 16px; color: var(--text-strong); }
.ap__head span { font-size: 13px; color: var(--text-muted); }
.ap__hired { display: inline-flex; gap: 6px; align-items: center; padding: 6px 12px; border-radius: 999px; text-decoration: none;
             background: var(--success-subtle, var(--brand-subtle)); color: var(--success-text); font-weight: 600; font-size: 13px; }
.ap__answers { margin: 0; display: grid; grid-template-columns: minmax(160px, 1fr) 2fr; gap: 8px 16px; font-size: 13.5px; }
.ap__answers dt { color: var(--text-muted); font-weight: 600; }
.ap__answers dd { margin: 0; color: var(--text-body); }
.ap__long { white-space: pre-line; }
.ap__answers small { color: var(--text-subtle); }
@media (max-width: 760px) { .ap__answers { grid-template-columns: 1fr; } .ap__answers dd { margin-bottom: 6px; } }
</style>
