<script setup lang="ts">
/**
 * Aba "Documentos" de qualquer cadastro: arquivos anexados ao registro (contrato, laudo, foto...).
 * Enviar (botão ou arrastar e soltar), abrir, baixar e excluir. O arquivo fica na pasta privada do servidor e
 * só sai pela API. Até 10 MB; PDF, imagem, planilha, texto ou documento.
 */
import Button from "primevue/button";
import { computed, onMounted, ref } from "vue";

import { type RecordDocument, recordsApi } from "@/api/records";
import { useNotify } from "@/composables/useNotify";
import type { ResourceDef } from "@/resources/types";
import { useSession } from "@/stores/session";
import { dateTime } from "@/utils/format";

/** `editable`: quem decide se pode anexar é a tela (tarefas: todo membro do quadro), não a permissão do cadastro. */
const props = defineProps<{ resource: ResourceDef; id: string; editable?: boolean }>();
const notify = useNotify();
const session = useSession();
const rows = ref<RecordDocument[]>([]);
const loading = ref(true);
const sending = ref(false);
const over = ref(false);
const input = ref<HTMLInputElement>();
const canEdit = computed(() => props.editable ?? (!props.resource.readOnly && session.can(`${props.resource.permission}.update`)));
const ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp,.gif,.heic,.xml,.txt,.csv,.ofx,.xls,.xlsx,.doc,.docx,.odt,.ods,.zip";

async function load() {
  loading.value = true;
  try {
    rows.value = await recordsApi.documents(props.resource.endpoint, props.id);
  } catch (error) {
    notify.error(error, "Não foi possível carregar os documentos");
  } finally {
    loading.value = false;
  }
}
onMounted(load);

async function send(files: FileList | File[] | null | undefined) {
  const list = Array.from(files ?? []);
  if (!list.length || !canEdit.value) return;
  sending.value = true;
  for (const file of list) {
    try {
      rows.value = [await recordsApi.addDocument(props.resource.endpoint, props.id, file), ...rows.value];
    } catch (error) {
      notify.error(error, `Não foi possível anexar ${file.name}`);
    }
  }
  sending.value = false;
  if (input.value) input.value.value = "";
}

function onDrop(event: DragEvent) {
  over.value = false;
  void send(event.dataTransfer?.files);
}

async function open(row: RecordDocument, download = false) {
  try {
    const response = await recordsApi.documentFile(props.resource.endpoint, props.id, row.id, download || !row.inline);
    const url = URL.createObjectURL(new Blob([response.data], { type: row.content_type || "application/octet-stream" }));
    if (download || !row.inline) Object.assign(document.createElement("a"), { href: url, download: row.name }).click();
    else window.open(url, "_blank", "noopener");
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    notify.error(error, "Não foi possível abrir o documento");
  }
}

async function remove(row: RecordDocument) {
  if (!window.confirm(`Excluir o documento "${row.name}"?`)) return;
  try {
    await recordsApi.removeDocument(props.resource.endpoint, props.id, row.id);
    rows.value = rows.value.filter((r) => r.id !== row.id);
    notify.success("Documento excluído");
  } catch (error) {
    notify.error(error, "Não foi possível excluir");
  }
}

const size = (bytes: number) => (bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB`
  : `${Math.max(1, Math.round(bytes / 1024))} KB`);
const icon = (name: string) => {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "pdf") return "pi pi-file-pdf";
  if (["png", "jpg", "jpeg", "webp", "gif", "heic"].includes(ext)) return "pi pi-image";
  if (["xls", "xlsx", "csv", "ods"].includes(ext)) return "pi pi-file-excel";
  if (["doc", "docx", "odt"].includes(ext)) return "pi pi-file-word";
  return "pi pi-file";
};
</script>

<template>
  <section class="docs">
    <div v-if="canEdit" class="drop" :class="{ 'drop--over': over }" @dragover.prevent="over = true"
         @dragleave="over = false" @drop.prevent="onDrop">
      <i class="pi pi-cloud-upload" />
      <span>Arraste os arquivos aqui ou</span>
      <Button label="Escolher arquivos" size="small" severity="secondary" :loading="sending" @click="input?.click()" />
      <small>PDF, imagem, planilha, texto ou documento · até 10 MB</small>
      <input ref="input" type="file" multiple :accept="ACCEPT" hidden @change="send(($event.target as HTMLInputElement).files)" />
    </div>

    <p v-if="loading" class="empty"><i class="pi pi-spin pi-spinner" /> Carregando…</p>
    <p v-else-if="!rows.length" class="empty">Nenhum documento anexado.</p>
    <ul v-else class="list">
      <li v-for="row in rows" :key="row.id" class="doc">
        <i :class="icon(row.name)" class="doc__icon" />
        <button type="button" class="doc__name" :title="row.inline ? 'Abrir' : 'Baixar'" @click="open(row)">{{ row.name }}</button>
        <span class="doc__meta">{{ size(row.size) }} · {{ row.by ?? "—" }} · {{ dateTime(row.created_at) }}</span>
        <span v-if="row.note" class="doc__note">{{ row.note }}</span>
        <span class="doc__actions">
          <Button icon="pi pi-download" text rounded size="small" severity="secondary" aria-label="Baixar" title="Baixar"
                  @click="open(row, true)" />
          <Button v-if="canEdit" icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir"
                  title="Excluir" @click="remove(row)" />
        </span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.docs { display: flex; flex-direction: column; gap: 12px; }
.drop { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 8px 10px; padding: 16px;
        border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--text-muted); font-size: 13px; }
.drop > i { font-size: 18px; }
.drop small { flex-basis: 100%; text-align: center; color: var(--text-subtle); font-size: 11.5px; }
.drop--over { border-color: var(--brand); background: var(--brand-subtle); }
.empty { display: flex; align-items: center; gap: 6px; color: var(--text-muted); font-size: 13px; padding: 8px 2px; }
.list { list-style: none; margin: 0; padding: 0; border: 1px solid var(--border-subtle); border-radius: 8px; overflow: hidden; }
.doc { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; grid-template-areas: "icon name actions" "icon meta actions"
       "icon note actions"; align-items: center; column-gap: 10px; padding: 8px 10px; background: var(--surface-card); }
.doc + .doc { border-top: 1px solid var(--border-subtle); }
.doc__icon { grid-area: icon; font-size: 16px; color: var(--text-muted); }
.doc__name { grid-area: name; justify-self: start; max-width: 100%; border: 0; background: none; padding: 0; cursor: pointer;
             color: var(--text-strong); font: 500 13px/1.4 var(--font-sans); text-align: left; overflow: hidden;
             text-overflow: ellipsis; white-space: nowrap; }
.doc__name:hover { color: var(--text-brand); text-decoration: underline; }
.doc__meta { grid-area: meta; font-size: 11.5px; color: var(--text-muted); }
.doc__note { grid-area: note; font-size: 12px; color: var(--text-body); }
.doc__actions { grid-area: actions; display: flex; }
</style>
