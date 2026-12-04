<script setup lang="ts">
/**
 * Tags do registro em chips, ao lado do título (produto, cliente, título a pagar/receber). O "+" abre a busca com
 * as tags que a conta já usa (da mesma família) e Enter cria uma nova. Tirar e pôr salva na hora, sem o "Salvar"
 * do formulário, e vai para o histórico.
 */
import AutoComplete from "primevue/autocomplete";
import { computed, ref, watch } from "vue";

import { recordsApi } from "@/api/records";
import { resourceApi } from "@/api/resource";
import { useNotify } from "@/composables/useNotify";
import type { ResourceDef } from "@/resources/types";
import { useSession } from "@/stores/session";

const props = defineProps<{ resource: ResourceDef; id: string; values: Record<string, unknown> }>();
const notify = useNotify();
const session = useSession();

const tags = ref<string[]>([]);
watch(() => props.values.tags, (value) => { tags.value = Array.isArray(value) ? value.map(String) : []; }, { immediate: true });
const canEdit = computed(() => !props.resource.readOnly && session.can(`${props.resource.permission}.update`));

const adding = ref(false);
const text = ref("");
const hints = ref<string[]>([]);
const saving = ref(false);

async function search(event: { query: string }) {
  const page = await resourceApi.list<{ name: string }>("/tags/", { scope: props.resource.tagScope ?? "", search: event.query,
                                                                   page_size: 10 })
    .catch(() => ({ results: [] as { name: string }[] }));
  const have = new Set(tags.value.map((t) => t.toLocaleLowerCase("pt-BR")));
  hints.value = page.results.map((t) => t.name).filter((n) => !have.has(n.toLocaleLowerCase("pt-BR")));
}

async function save(next: string[], ok: string) {
  saving.value = true;
  const before = tags.value;
  tags.value = next;  // já mostra; volta se der erro
  try {
    const result = await recordsApi.share(props.resource.endpoint, props.id, { tags: next, resource: props.resource.name });
    tags.value = result.tags ?? next;
    notify.success(ok);
  } catch (error) {
    tags.value = before;
    notify.error(error, "Não foi possível salvar as tags");
  } finally {
    saving.value = false;
  }
}

async function add(value?: unknown) {
  const name = String(typeof value === "string" ? value : text.value).trim().replace(/\s+/g, " ").slice(0, 40);
  text.value = "";
  if (!name || tags.value.some((t) => t.toLocaleLowerCase("pt-BR") === name.toLocaleLowerCase("pt-BR"))) return;
  await save([...tags.value, name], "Tag adicionada");
}
const remove = (name: string) => save(tags.value.filter((t) => t !== name), "Tag removida");
</script>

<template>
  <span class="tags" aria-label="Tags">
    <span v-for="tag in tags" :key="tag" class="tag">
      {{ tag }}
      <button v-if="canEdit" type="button" :aria-label="`Tirar a tag ${tag}`" :disabled="saving" @click="remove(tag)">
        <i class="pi pi-times" />
      </button>
    </span>
    <AutoComplete v-if="adding" v-model="text" autofocus :suggestions="hints" size="small" placeholder="Tag (Enter)"
                  class="tags__input" @complete="search" @keydown.enter.prevent="add()" @option-select="add($event.value)"
                  @keydown.esc="adding = false" @blur="adding = false; text = ''" />
    <button v-else-if="canEdit && tags.length < 30" type="button" class="tag tag--add" :disabled="saving" @click="adding = true">
      <i class="pi pi-plus" /> {{ tags.length ? "" : "Tag" }}
    </button>
  </span>
</template>

<style scoped>
.tags { display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap; min-width: 0; }
.tag { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 8px; border-radius: 999px;
       font: 500 12px/1 var(--font-sans); background: color-mix(in srgb, var(--brand) 12%, var(--surface-card));
       color: var(--text-brand); white-space: nowrap; }
.tag button { border: 0; background: none; padding: 0; cursor: pointer; color: inherit; opacity: 0.6; display: inline-flex; }
.tag button:hover { opacity: 1; }
.tag button i { font-size: 9px; }
.tag--add { border: 1px dashed var(--border); background: transparent; color: var(--text-muted); cursor: pointer; }
.tag--add:hover { border-color: var(--brand); color: var(--text-brand); }
.tag--add i { font-size: 9px; }
.tags__input :deep(input) { width: 9rem; height: 24px; padding: 0 8px; font-size: 12px; }
</style>
