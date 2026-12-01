<script setup lang="ts">
/**
 * Regras da integração: para cada ação ligada, os requisitos do registro (filial, valor, cliente, grupo, tags...).
 * Tudo vem livre por padrão, mas a ação só funciona depois que as regras dela forem SALVAS aqui.
 */
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import Tag from "primevue/tag";
import { computed, ref, watch } from "vue";

import { toApiError } from "@/api/errors";
import {
  type Integration, type IntegrationRule, integrationsApi, type IntegrationType, type RuleValues,
} from "@/api/integrations";
import FormField from "@/components/resource/FormField.vue";
import { useNotify } from "@/composables/useNotify";
import type { FieldDef } from "@/resources/types";

const props = defineProps<{ integration: Integration | null; type: IntegrationType | null }>();
const visible = defineModel<boolean>("visible", { default: false });
const emit = defineEmits<{ saved: [Integration] }>();
const notify = useNotify();

const values = ref<Record<string, RuleValues>>({});
const errors = ref<Record<string, string>>({});
const saving = ref(false);

/** Só as ações ligadas na integração (as desligadas não agem, então não têm regra a configurar). */
const purposes = computed(() => (props.type?.purposes ?? []).filter((p) => props.integration?.purposes.includes(p.key)));
const pending = (key: string) => props.integration?.rules_pending.includes(key) ?? false;

const empty = (rule: IntegrationRule) =>
  rule.type === "boolean" ? false : rule.type === "money" ? null : [];

watch(visible, (open) => {
  if (!open || !props.integration) return;
  errors.value = {};
  values.value = Object.fromEntries(purposes.value.map((p) => {
    const saved = props.integration?.rules?.[p.key] ?? {};
    return [p.key, Object.fromEntries(p.rules.map((r) => {
      const v = saved[r.key];
      return [r.key, r.type === "money" ? (v === "" || v == null ? null : Number(v)) : (v ?? empty(r))];
    }))];
  }));
});

function toFieldDef(purpose: string, rule: IntegrationRule): FieldDef {
  const base = { name: `${purpose}.${rule.key}`, label: rule.label, hint: rule.help || undefined, span: 3 as const };
  switch (rule.type) {
    case "relations": return { ...base, type: "multirelation", relation: { endpoint: rule.relation ?? "" },
                                placeholder: "Todas" };
    case "choices": return { ...base, type: "multiselect", options: rule.options, placeholder: "Todos" };
    case "tags": return { ...base, type: "tags", placeholder: "Qualquer",
                           tagSource: { endpoint: "/tags/", params: rule.scope ? { scope: rule.scope } : undefined } };
    case "money": return { ...base, type: "money", placeholder: "Sem limite" };
    default: return { ...base, type: "boolean" };
  }
}

function payload() {
  return Object.fromEntries(Object.entries(values.value).map(([purpose, rules]) => [purpose,
    Object.fromEntries(Object.entries(rules).map(([k, v]) => [k, v === null || v === undefined ? "" : v]))]));
}

async function save() {
  if (!props.integration) return;
  saving.value = true;
  errors.value = {};
  try {
    const saved = await integrationsApi.saveRules(props.integration.id, payload());
    notify.success("Regras salvas", `${saved.name}: as ações passam a valer com estas regras.`);
    emit("saved", saved);
    visible.value = false;
  } catch (error) {
    errors.value = toApiError(error).fields;
    notify.error(error, "Regras não salvas");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Dialog v-model:visible="visible" modal :header="integration ? `Regras — ${integration.name}` : 'Regras'"
          :style="{ width: 'min(820px, calc(100vw - 32px))' }" :draggable="false">
    <div class="ir">
      <p class="ir__intro">
        Defina quando cada ação pode agir: filial, valor, cliente... Campo vazio ou desligado = <strong>livre</strong>.
        A ação só funciona depois que as regras forem <strong>salvas</strong>.
      </p>
      <p v-if="!purposes.length" class="ir__empty">Nenhuma ação ligada nesta integração. Ligue em Editar → "O que vai fazer?".</p>
      <section v-for="p in purposes" :key="p.key" class="ir__purpose">
        <header>
          <strong>{{ p.label }}</strong>
          <Tag v-if="pending(p.key)" value="Regras pendentes — não funciona" severity="warn" />
          <Tag v-else value="Configurada" severity="success" />
        </header>
        <small v-if="p.description" class="ir__muted">{{ p.description }}</small>
        <div v-if="values[p.key]" class="grid-form">
          <FormField v-for="r in p.rules" :key="r.key" v-model="values[p.key]![r.key]" :field="toFieldDef(p.key, r)"
                     :context="values[p.key]" :error="errors[`${p.key}.${r.key}`]" />
        </div>
      </section>
      <div class="ir__foot">
        <span class="grow" />
        <Button label="Cancelar" text @click="visible = false" />
        <Button label="Salvar regras" icon="pi pi-check" :loading="saving" :disabled="!purposes.length" @click="save" />
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.ir { display: flex; flex-direction: column; gap: 14px; }
.ir__intro { margin: 0; font-size: 13px; color: var(--text-muted); }
.ir__empty { margin: 0; font-size: 13px; }
.ir__purpose { display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; border: 1px solid var(--border);
               border-radius: 10px; }
.ir__purpose header { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.ir__muted { color: var(--text-muted); font-size: 12px; }
.ir__foot { display: flex; gap: 8px; align-items: center; }
.grow { flex: 1; }
</style>
