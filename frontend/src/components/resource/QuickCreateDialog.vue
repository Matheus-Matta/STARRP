<script setup lang="ts">
/**
 * Criar um registro relacionado sem sair da página: o formulário COMPLETO do cadastro (cliente, fornecedor,
 * categoria...) num diálogo. Salvou: devolve o registro criado para o campo que abriu o diálogo já selecioná-lo.
 * Usa as mesmas regras do formulário da página (validação, campos visíveis, permissão por campo e módulo).
 */
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import Message from "primevue/message";
import { computed, nextTick, ref, watch } from "vue";

import type { Row } from "@/api/resource";
import { useNotify } from "@/composables/useNotify";
import { useResourceForm } from "@/composables/useResourceForm";
import { type FieldDef, newLabel, type ResourceDef } from "@/resources/types";
import { useSession } from "@/stores/session";
import { unshownErrors } from "@/utils/validation";

import FormField from "./FormField.vue";

const props = defineProps<{ resource: ResourceDef; initial?: Record<string, unknown> }>();
const visible = defineModel<boolean>("visible", { default: false });
const emit = defineEmits<{ created: [Row] }>();
const session = useSession();
const notify = useNotify();

const resource = computed(() => props.resource);
const { values, errors, saving, load, save, check } = useResourceForm(resource, ref(null));
const errorCount = computed(() => Object.keys(errors.value).length);

/** Campos que valem na criação, agrupados pelas seções do cadastro (as mesmas da página). */
const sections = computed(() => {
  const groups = new Map<string, FieldDef[]>();
  for (const field of resource.value.fields) {
    if (field.visible && !field.visible(values.value)) continue;
    if (field.permission && !session.can(field.permission)) continue;
    if (field.module && !session.hasModule(field.module)) continue;
    if (field.readOnly) continue;
    const name = field.section ?? "Dados";
    groups.set(name, [...(groups.get(name) ?? []), field]);
  }
  return [...groups.entries()];
});

/** Erro de campo que não está no diálogo: o aviso do topo diz qual é. */
const unshown = computed(() => unshownErrors(resource.value.fields,
  new Set(sections.value.flatMap(([, fields]) => fields.map((f) => f.name))), errors.value));

watch(visible, async (open) => {
  if (!open) return;
  await load();
  // O que foi digitado na busca já vem no nome.
  const names = new Set(resource.value.fields.map((f) => f.name));
  for (const [key, value] of Object.entries(props.initial ?? {})) if (names.has(key) && value) values.value[key] = value;
}, { immediate: true });

function fill(patch: Record<string, string>) {
  const names = new Set(resource.value.fields.map((f) => f.name));
  values.value = { ...values.value, ...Object.fromEntries(Object.entries(patch).filter(([k, v]) => names.has(k) && v)) };
}

/** Valores que um campo mudou (a busca pelo código de barras). */
function patch(changes: Record<string, unknown>) {
  const names = new Set(resource.value.fields.map((f) => f.name));
  values.value = { ...values.value, ...Object.fromEntries(Object.entries(changes).filter(([k]) => names.has(k))) };
}

async function submit() {
  if (saving.value) return;
  (document.activeElement as HTMLElement | null)?.blur();  // número só entrega o valor ao perder o foco
  await nextTick();
  try {
    const saved = await save();
    if (!saved) return notify.warn("Confira os campos destacados.");
    notify.success("Cadastro criado e selecionado", String(saved.name ?? saved.description ?? ""));
    emit("created", saved);
    visible.value = false;
  } catch (error) {
    notify.error(error, "Não foi possível salvar");
  }
}
</script>

<template>
  <Dialog v-model:visible="visible" modal :header="newLabel(resource)" :draggable="false"
          :style="{ width: 'min(880px, calc(100vw - 32px))' }" :breakpoints="{ '640px': '100vw' }">
    <form class="qc" @submit.prevent="submit" @keydown.ctrl.s.prevent.stop="submit">
      <Message v-if="errorCount" severity="error" :closable="false">
        {{ errorCount === 1 ? "1 campo precisa de atenção." : `${errorCount} campos precisam de atenção.` }}
        <span v-if="errors.non_field_errors || errors.detail"> {{ errors.non_field_errors || errors.detail }}</span>
        <span v-for="line in unshown" :key="line" class="unshown">{{ line }}</span>
      </Message>
      <section v-for="[name, fields] in sections" :key="name" class="qc__section">
        <h3 v-if="sections.length > 1"><i v-if="resource.sections?.[name]?.icon" :class="resource.sections?.[name]?.icon" />
          {{ name }}</h3>
        <div class="grid-form">
          <FormField v-for="field in fields" :key="field.name" v-model="values[field.name]" :field="field"
                     :error="errors[field.name]" :context="values" @fill="fill" @patch="patch" @check="check(field.name)" />
        </div>
      </section>
      <div class="qc__foot">
        <span class="qc__hint"><kbd class="kbd">Ctrl S</kbd> salva</span>
        <span class="grow" />
        <Button label="Cancelar" text severity="secondary" @click="visible = false" />
        <Button type="submit" :label="`Criar ${resource.singular}`" icon="pi pi-check" :loading="saving" />
      </div>
    </form>
  </Dialog>
</template>

<style scoped>
/* Campo com erro que não aparece na tela: uma linha por campo, com o nome dele. */
.unshown { display: block; margin-top: 2px; font-weight: 400; }
.qc { display: flex; flex-direction: column; gap: 14px; }
.qc__section { display: flex; flex-direction: column; gap: 8px; }
.qc__section + .qc__section { padding-top: 12px; border-top: 1px solid var(--border-subtle); }
.qc__section h3 { margin: 0; font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-muted);
                  display: flex; gap: 6px; align-items: center; }
.qc__foot { display: flex; gap: 8px; align-items: center; position: sticky; bottom: 0; padding-top: 8px;
            background: var(--surface-overlay, var(--surface-card)); }
.qc__hint { font-size: 12px; color: var(--text-muted); }
.grow { flex: 1; }
</style>
