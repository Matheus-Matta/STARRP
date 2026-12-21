<script setup lang="ts">
/**
 * Escolher a planilha para importar. Nada é gravado aqui: ao enviar, vai para a lista de importações com a conferência
 * já aberta, e as linhas chegam conforme o sistema lê.
 */
import { useQuery } from "@tanstack/vue-query";
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import Select from "primevue/select";
import Skeleton from "primevue/skeleton";
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { toApiError } from "@/api/errors";
import { importsApi } from "@/api/imports";
import { useNotify } from "@/composables/useNotify";
import { useImports } from "@/stores/imports";

/** `resource`: o cadastro da tela. Sem ele (lista de importações), a pessoa escolhe. */
const props = defineProps<{ resource?: string }>();
const open = defineModel<boolean>("open", { required: true });

const MAX_BYTES = 8 * 1024 * 1024;
const ACCEPT = ".xlsx,.xlsm,.csv,.tsv";
const router = useRouter();
const notify = useNotify();
const imports = useImports();

const catalog = useQuery({ queryKey: ["import-catalog"], queryFn: importsApi.catalog, enabled: open, staleTime: 5 * 60_000 });
const options = computed(() => catalog.data.value ?? []);
const chosen = ref<string | null>(props.resource ?? null);
watch(() => props.resource, (value) => (chosen.value = value ?? null));
const current = computed(() => options.value.find((item) => item.resource === chosen.value));

const input = ref<HTMLInputElement>();
const over = ref(false);
const sending = ref(false);
const downloading = ref(false);
const error = ref("");
watch(open, () => (error.value = ""));

async function send(file: File | undefined) {
  if (!file || !chosen.value || sending.value) return;
  error.value = file.size > MAX_BYTES ? "Planilha grande demais: o limite é 8 MB." : "";
  if (error.value) return;
  sending.value = true;
  try {
    const job = await importsApi.upload(chosen.value, file);
    open.value = false;
    imports.show(job.id, job);
    void router.push("/cadastros/importacoes");
  } catch (failure) {
    error.value = toApiError(failure).message;
  } finally {
    sending.value = false;
    if (input.value) input.value.value = "";
  }
}
function drop(event: DragEvent) {
  over.value = false;
  void send(event.dataTransfer?.files[0]);
}
async function template() {
  if (!chosen.value) return;
  downloading.value = true;
  try {
    await importsApi.template(chosen.value);
  } catch (failure) {
    notify.error(failure, "Não foi possível baixar o modelo");
  } finally {
    downloading.value = false;
  }
}
</script>

<template>
  <Dialog v-model:visible="open" modal :header="current ? `Importar ${current.label.toLowerCase()}` : 'Importar planilha'"
          :style="{ width: 'min(620px, calc(100vw - 24px))' }">
    <div class="import">
      <Select v-if="!resource" v-model="chosen" :options="options" option-label="label" option-value="resource" fluid
              placeholder="O que você vai importar?" aria-label="Cadastro" :loading="catalog.isPending.value" />
      <button type="button" class="drop" :class="{ 'drop--over': over }" :disabled="!chosen || sending" @click="input?.click()"
              @dragover.prevent="over = true" @dragleave="over = false" @drop.prevent="drop">
        <i :class="sending ? 'pi pi-spin pi-spinner' : 'pi pi-file-excel'" />
        <strong>{{ sending ? "Enviando…" : "Escolha a planilha ou solte aqui" }}</strong>
        <span>.xlsx ou .csv, até {{ (current?.max_rows ?? 5000).toLocaleString("pt-BR") }} linhas</span>
      </button>
      <input ref="input" type="file" :accept="ACCEPT" hidden @change="send(($event.target as HTMLInputElement).files?.[0])">
      <p v-if="error" class="error" role="alert"><i class="pi pi-exclamation-circle" /> {{ error }}</p>
      <p class="note">Nada é gravado ao enviar. Você confere e corrige as linhas na tela, e só depois aprova.</p>
      <div v-if="chosen" class="fields">
        <div class="fields__head">
          <strong>Colunas aceitas</strong>
          <Button label="Baixar modelo" icon="pi pi-download" size="small" severity="secondary" text :loading="downloading" @click="template" />
        </div>
        <Skeleton v-if="catalog.isPending.value" height="4rem" />
        <ul v-else>
          <li v-for="field in current?.fields ?? []" :key="field.name" :title="field.hint || undefined">
            {{ field.label }}<b v-if="field.required" title="Obrigatória em cadastro novo"> *</b>
          </li>
        </ul>
        <small>A ordem das colunas não importa, e coluna que o sistema não conhece você relaciona na conferência.</small>
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.import { display: flex; flex-direction: column; gap: 12px; }
p { margin: 0; }
.drop {
  display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 26px 16px; border-radius: 10px; cursor: pointer;
  border: 1.5px dashed var(--border-strong); background: var(--surface-sunken); color: var(--text-muted); font: 400 13px/1.5 var(--font-sans);
}
.drop i { font-size: 24px; margin-bottom: 4px; }
.drop strong { color: var(--text-strong); font-size: 14px; }
.drop:hover:not(:disabled), .drop--over { border-color: var(--brand); }
.drop:disabled { cursor: not-allowed; opacity: 0.65; }
.error { display: flex; gap: 6px; align-items: center; padding: 8px 10px; border-radius: 8px; font-size: 13px;
         background: var(--danger-subtle); color: var(--danger-text); }
.note { font-size: 13px; color: var(--text-body); }
.fields { display: flex; flex-direction: column; gap: 8px; }
.fields__head { display: flex; align-items: center; justify-content: space-between; font-size: 13px; color: var(--text-strong); }
ul { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
li { padding: 3px 9px; border-radius: 6px; font-size: 12.5px; background: var(--surface-sunken); color: var(--text-body);
     border: 1px solid var(--border); }
li b { color: var(--danger-text); }
small { color: var(--text-muted); font-size: 12px; }
</style>
