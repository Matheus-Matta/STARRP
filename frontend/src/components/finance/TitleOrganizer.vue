<script setup lang="ts">
/**
 * Painel do título a pagar/receber, no fim da página e antes do histórico (mesmo visual do `HistoryFeed`):
 * - Responsável, Anexos, Tags e Compartilhar — cada linha com o "+" à direita, salvos na hora;
 * - Linha do tempo: pagamentos (com os comprovantes de cada um e o botão de anexar), cobranças e anexos.
 * Anexo pode ser do título, de uma parcela ou de um pagamento. O arquivo só abre pela API (com login).
 */
import AutoComplete from "primevue/autocomplete";
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import Skeleton from "primevue/skeleton";
import Timeline from "primevue/timeline";
import { computed, onMounted, ref, watch } from "vue";

import { financeApi, type TitleActivity, type TitleAttachment, type TitleEvent } from "@/api/operations";
import { resourceApi } from "@/api/resource";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { useSession } from "@/stores/session";
import { date, dateTime, money } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const notify = useNotify();
const session = useSession();
const canEdit = computed(() => session.can("finance.update"));

const info = ref<TitleActivity | null>(null);
const loading = ref(false);
const failed = ref(false);
const receivable = computed(() => props.ctx.values.kind === "receivable");
type Part = { id: string; number: number; due_date: string; amount: string };
const parts = computed(() => (props.ctx.values.installments as Part[] | undefined) ?? []);

async function load() {
  loading.value = true;
  failed.value = false;
  try {
    info.value = await financeApi.titleActivity(props.ctx.id);
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}
onMounted(load);
// Baixa, cobrança, edição de parcelas: o formulário recarrega e o painel acompanha.
watch(() => [props.ctx.id, props.ctx.values.updated_at, JSON.stringify(props.ctx.values.installments ?? [])], load);

/* --- Responsável -------------------------------------------------------------------------------- */
const users = ref<{ id: string; name: string }[]>([]);
const pickingUser = ref(false);
async function startAssign() {
  pickingUser.value = true;
  if (!users.value.length) users.value = await financeApi.assignees().catch(() => []);
}
async function organize(body: { assignee?: string | null; tags?: string[] }, ok: string) {
  try {
    info.value = await financeApi.organizeTitle(props.ctx.id, body);
    notify.success(ok);
  } catch (error) {
    notify.error(error, "Não foi possível salvar");
  }
}
async function assign(id: string | null) {
  pickingUser.value = false;
  if (id !== (info.value?.assignee ?? null)) await organize({ assignee: id }, id ? "Responsável definido" : "Responsável removido");
}

/* --- Tags --------------------------------------------------------------------------------------- */
const addingTag = ref(false);
const tagText = ref("");
const tagHints = ref<string[]>([]);
async function searchTags(event: { query: string }) {
  const page = await resourceApi.list<{ name: string }>("/tags/", { scope: "finance", search: event.query, page_size: 10 })
    .catch(() => ({ results: [] as { name: string }[] }));
  tagHints.value = page.results.map((t) => t.name).filter((n) => !info.value?.tags.includes(n));
}
async function addTag() {
  const name = tagText.value.trim();
  tagText.value = "";
  if (!name || !info.value) return;
  await organize({ tags: [...info.value.tags, name] }, "Tag adicionada");
}
async function removeTag(name: string) {
  if (info.value) await organize({ tags: info.value.tags.filter((t) => t !== name) }, "Tag removida");
}

/* --- Anexos ------------------------------------------------------------------------------------- */
const KINDS = [{ value: "receipt", label: "Comprovante" }, { value: "invoice", label: "Nota fiscal" },
               { value: "bill", label: "Boleto" }, { value: "contract", label: "Contrato" }, { value: "other", label: "Outro" }];
const ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp,.gif,.heic,.xml,.txt,.csv,.ofx,.xls,.xlsx,.doc,.docx,.odt,.ods,.zip";
const uploading = ref(false);
const upload = ref<{ open: boolean; file: File | null; kind: string; note: string; target: string }>({
  open: false, file: null, kind: "receipt", note: "", target: "title" });
/** Onde o anexo fica: o título, uma parcela ou um pagamento. */
const targets = computed(() => [
  { value: "title", label: "O título inteiro" },
  ...parts.value.map((p) => ({ value: `i:${p.id}`, label: `Parcela ${p.number} — ${date(p.due_date)} · ${money(p.amount)}` })),
  ...(info.value?.events ?? []).filter((e) => e.kind === "payment" && !e.label.startsWith("Baixa desfeita"))
    .map((e) => ({ value: `s:${e.settlement}`, label: `${e.label} — ${e.date ? date(e.date) : ""} · ${money(e.amount ?? 0)}` })),
]);
function startUpload(target = "title", kind = "receipt") {
  upload.value = { open: true, file: null, kind, note: "", target };
}
function pick(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] ?? null;
  if (file && file.size > 10 * 1024 * 1024) {
    notify.warn("Arquivo maior que 10 MB.");
    return;
  }
  upload.value.file = file;
}
async function send() {
  const { file, kind, note, target } = upload.value;
  if (!file || uploading.value) return;
  uploading.value = true;
  try {
    await financeApi.attach(props.ctx.id, file, {
      kind, note, installment: target.startsWith("i:") ? target.slice(2) : null,
      settlement: target.startsWith("s:") ? target.slice(2) : null });
    notify.success("Anexo incluído");
    upload.value.open = false;
    await load();
  } catch (error) {
    notify.error(error, "Não foi possível anexar");
  } finally {
    uploading.value = false;
  }
}
async function openFile(att: TitleAttachment, download = false) {
  try {
    const response = await financeApi.attachmentFile(props.ctx.id, att.id, download || !att.inline);
    const url = URL.createObjectURL(new Blob([response.data], { type: att.content_type || "application/octet-stream" }));
    if (download || !att.inline) Object.assign(document.createElement("a"), { href: url, download: att.name }).click();
    else window.open(url, "_blank", "noopener");
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    notify.error(error, "Não foi possível abrir o anexo");
  }
}
const removing = ref<TitleAttachment | null>(null);
async function removeAttachment() {
  if (!removing.value) return;
  try {
    await financeApi.removeAttachment(props.ctx.id, removing.value.id);
    notify.success("Anexo removido");
    removing.value = null;
    await load();
  } catch (error) {
    notify.error(error, "Não foi possível remover");
  }
}
const size = (bytes: number) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB`
  : `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`);
const fileIcon = (att: TitleAttachment) => (att.content_type === "application/pdf" ? "pi pi-file-pdf"
  : att.content_type.startsWith("image/") ? "pi pi-image" : att.name.match(/\.(xlsx?|ods|csv)$/i) ? "pi pi-file-excel"
    : "pi pi-file");

/* --- Compartilhar ------------------------------------------------------------------------------- */
const sharing = ref(false);
const pendingLinks = computed(() => (info.value?.events ?? []).filter((e) => e.kind === "charge" && e.url));
const message = computed(() => {
  const v = props.ctx.values;
  const open = parts.value.filter((p) => ["open", "partial"].includes(String((p as Part & { status?: string }).status)));
  const lines = [`${receivable.value ? "Conta a receber" : "Conta a pagar"}: ${String(v.description ?? "")}`,
                 `Total: ${money(v.total as string)}`];
  if (open.length) lines.push(`Em aberto: ${open.map((p) => `${p.number}ª ${money(p.amount)} vence ${date(p.due_date)}`).join("; ")}`);
  for (const e of pendingLinks.value) lines.push(`Pagar: ${e.url}`);
  return lines.join("\n");
});
async function copy(text: string, ok: string) {
  try {
    await navigator.clipboard.writeText(text);
    notify.success(ok);
  } catch {
    window.prompt("Copie:", text);
  }
}
const pageLink = () => window.location.href;
function share(where: "whatsapp" | "email") {
  const text = encodeURIComponent(message.value);
  const subject = encodeURIComponent(String(props.ctx.values.description ?? "Conta"));
  window.open(where === "whatsapp" ? `https://wa.me/?text=${text}` : `mailto:?subject=${subject}&body=${text}`, "_blank", "noopener");
}

function ago(at: string) {
  const minutes = Math.round((Date.now() - new Date(at).getTime()) / 60_000);
  if (minutes < 1) return "agora";
  if (minutes < 60) return `há ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `há ${hours} h`;
  const days = Math.round(hours / 24);
  return days < 31 ? `há ${days} ${days === 1 ? "dia" : "dias"}` : dateTime(at);
}
const isPayment = (e: TitleEvent) => e.kind === "payment" && !e.label.startsWith("Baixa desfeita");
</script>

<template>
  <section class="to">
    <header class="to__head">
      <h2><i class="pi pi-paperclip" /> Anexos e organização <small v-if="info?.attachments.length">{{ info.attachments.length }}</small></h2>
      <p>Comprovantes, boletos e notas do título, das parcelas e de cada pagamento; quem cuida, tags e o envio.</p>
    </header>

    <div class="to__card">
      <div v-if="loading && !info" class="to__skeleton"><Skeleton v-for="n in 4" :key="n" height="1.6rem" /></div>
      <p v-else-if="failed && !info" class="to__empty">Não foi possível carregar.
        <Button label="Tentar de novo" icon="pi pi-refresh" text size="small" @click="load" /></p>
      <template v-else-if="info">
        <!-- Responsável -->
        <div class="to__row">
          <span class="to__label"><i class="pi pi-users" /> Responsável</span>
          <div class="to__value">
            <span v-if="info.assignee_name" class="to__chip"><i class="pi pi-user" /> {{ info.assignee_name }}
              <button v-if="canEdit" type="button" aria-label="Tirar responsável" @click="assign(null)"><i class="pi pi-times" /></button></span>
            <Select v-if="pickingUser" :options="users" option-label="name" option-value="id" filter placeholder="Escolha quem cuida"
                    :model-value="info.assignee" size="small" class="to__select" @update:model-value="assign"
                    @hide="pickingUser = false" />
          </div>
          <Button v-if="canEdit" icon="pi pi-plus" text rounded size="small" severity="secondary" aria-label="Definir responsável"
                  @click="startAssign" />
        </div>

        <!-- Anexos -->
        <div class="to__row">
          <span class="to__label"><i class="pi pi-paperclip" /> Anexos</span>
          <div class="to__value to__files">
            <span v-if="!info.attachments.length" class="to__muted">Nenhum ainda</span>
            <span v-for="att in info.attachments" :key="att.id" class="to__file">
              <button type="button" class="to__open" :title="`${att.kind_label} · ${size(att.size)} · ${att.by}`" @click="openFile(att)">
                <i :class="fileIcon(att)" /> {{ att.name }}</button>
              <small>{{ att.kind_label }}<template v-if="att.installment_number"> · parcela {{ att.installment_number }}</template></small>
              <button type="button" aria-label="Baixar" title="Baixar" @click="openFile(att, true)"><i class="pi pi-download" /></button>
              <button v-if="canEdit" type="button" aria-label="Remover" title="Remover" @click="removing = att"><i class="pi pi-times" /></button>
            </span>
          </div>
          <Button v-if="canEdit" icon="pi pi-plus" text rounded size="small" severity="secondary" aria-label="Anexar"
                  @click="startUpload()" />
        </div>

        <!-- Tags -->
        <div class="to__row">
          <span class="to__label"><i class="pi pi-tag" /> Tags</span>
          <div class="to__value">
            <span v-if="!info.tags.length && !addingTag" class="to__muted">Sem tags</span>
            <span v-for="tag in info.tags" :key="tag" class="to__chip to__chip--tag">{{ tag }}
              <button v-if="canEdit" type="button" :aria-label="`Tirar ${tag}`" @click="removeTag(tag)"><i class="pi pi-times" /></button></span>
            <AutoComplete v-if="addingTag" v-model="tagText" :suggestions="tagHints" placeholder="Nova tag (Enter)" size="small"
                          class="to__tag-input" autofocus @complete="searchTags" @keydown.enter.prevent="addTag"
                          @option-select="addTag" @blur="addingTag = false" />
          </div>
          <Button v-if="canEdit" icon="pi pi-plus" text rounded size="small" severity="secondary" aria-label="Adicionar tag"
                  @click="addingTag = true" />
        </div>

        <!-- Compartilhar -->
        <div class="to__row">
          <span class="to__label"><i class="pi pi-share-alt" /> Compartilhar</span>
          <div class="to__value">
            <template v-if="sharing">
              <Button label="WhatsApp" icon="pi pi-whatsapp" size="small" text @click="share('whatsapp')" />
              <Button label="E-mail" icon="pi pi-envelope" size="small" text @click="share('email')" />
              <Button label="Copiar resumo" icon="pi pi-copy" size="small" text @click="copy(message, 'Resumo copiado')" />
              <Button label="Copiar link do título" icon="pi pi-link" size="small" text
                      title="Link interno: abre só para quem tem acesso ao sistema" @click="copy(pageLink(), 'Link copiado')" />
            </template>
            <span v-else class="to__muted">{{ pendingLinks.length ? "Resumo com o link de pagamento" : "Resumo das parcelas" }}</span>
          </div>
          <Button :icon="sharing ? 'pi pi-minus' : 'pi pi-plus'" text rounded size="small" severity="secondary"
                  aria-label="Compartilhar" @click="sharing = !sharing" />
        </div>

        <!-- Linha do tempo -->
        <h3 class="to__sub"><i class="pi pi-list" /> Linha do tempo</h3>
        <p v-if="!info.events.length" class="to__empty">Nenhum pagamento, cobrança ou anexo ainda.</p>
        <Timeline v-else :value="info.events" align="left" class="to__timeline" data-key="id">
          <template #marker="{ item }">
            <span class="to__marker" :class="`tone-${item.tone}`"><i :class="item.icon" /></span>
          </template>
          <template #content="{ item }">
            <article class="to__event">
              <div class="to__line">
                <strong>{{ item.label }}</strong>
                <span v-if="item.amount" class="to__amount">{{ money(item.amount) }}</span>
                <span v-if="item.by" class="to__by"><i class="pi pi-user" /> {{ item.by }}</span>
                <time :datetime="item.at" :title="dateTime(item.at)">{{ item.date ? date(item.date) : ago(item.at) }}</time>
              </div>
              <p v-if="item.note" class="to__note">{{ item.note }}</p>
              <ul v-if="item.attachments.length || isPayment(item) || item.url" class="to__changes">
                <li v-for="att in item.attachments" :key="att.id">
                  <button type="button" class="to__open" @click="openFile(att)"><i :class="fileIcon(att)" /> {{ att.name }}</button>
                  <small>{{ att.kind_label }} · {{ size(att.size) }}<template v-if="att.note"> · {{ att.note }}</template></small>
                </li>
                <li v-if="item.url"><a :href="item.url" target="_blank" rel="noopener noreferrer"><i class="pi pi-external-link" /> Link de pagamento</a>
                  <Button label="Copiar" icon="pi pi-copy" size="small" text @click="copy(item.url, 'Link copiado')" /></li>
                <li v-if="isPayment(item) && canEdit">
                  <Button :label="item.attachments.length ? 'Anexar outro' : 'Anexar comprovante'" icon="pi pi-paperclip" size="small" text
                          @click="startUpload(`s:${item.settlement}`)" />
                </li>
              </ul>
            </article>
          </template>
        </Timeline>
      </template>
    </div>

    <Dialog v-model:visible="upload.open" modal header="Anexar documento" :style="{ width: 'min(480px, calc(100vw - 24px))' }">
      <form class="to__form" @submit.prevent="send">
        <div class="field"><label>Arquivo<span class="req">*</span></label>
          <input type="file" :accept="ACCEPT" class="to__input" @change="pick" />
          <small class="to__muted">PDF, imagem, XML, planilha ou documento, até 10 MB.</small></div>
        <div class="field"><label>Tipo</label>
          <Select v-model="upload.kind" :options="KINDS" option-label="label" option-value="value" fluid /></div>
        <div class="field"><label>De que é</label>
          <Select v-model="upload.target" :options="targets" option-label="label" option-value="value" fluid /></div>
        <div class="field"><label>Observação</label>
          <InputText v-model="upload.note" maxlength="255" placeholder="Ex.: Pix do Itaú" fluid /></div>
      </form>
      <template #footer>
        <Button label="Cancelar" severity="secondary" text @click="upload.open = false" />
        <Button label="Anexar" icon="pi pi-upload" :loading="uploading" :disabled="!upload.file" @click="send" />
      </template>
    </Dialog>

    <Dialog :visible="removing !== null" modal header="Remover anexo" :style="{ width: 'min(400px, calc(100vw - 24px))' }"
            @update:visible="removing = null">
      <p class="to__muted">{{ removing?.name }} sai do título. A remoção fica no histórico.</p>
      <template #footer>
        <Button label="Voltar" severity="secondary" text @click="removing = null" />
        <Button label="Remover" icon="pi pi-trash" severity="danger" @click="removeAttachment" />
      </template>
    </Dialog>
  </section>
</template>

<style scoped>
/* Mesmo padrão visual do histórico (HistoryFeed). */
.to { display: flex; flex-direction: column; gap: 0.55rem; padding-top: 1rem; }
.to__head { display: flex; align-items: baseline; gap: 0.75rem; flex-wrap: wrap; padding: 0 2px; }
.to__head h2 { margin: 0; display: flex; align-items: center; gap: 0.45rem; font: 600 14px/1.3 var(--font-sans); color: var(--text-strong); }
.to__head h2 i { font-size: 13px; color: var(--brand); }
.to__head h2 small { font-size: 12px; color: var(--text-muted); font-weight: 600; }
.to__head p { margin: 0; font-size: 12.5px; color: var(--text-muted); }
.to__card { padding: 4px 4px 4px; }
.to__skeleton { display: flex; flex-direction: column; gap: 10px; }
.to__row { display: grid; grid-template-columns: 150px 1fr 36px; align-items: center; gap: 0.5rem; min-height: 40px;
           padding: 4px 0; border-bottom: 1px solid var(--border-subtle); }
.to__label { display: inline-flex; align-items: center; gap: 0.55rem; font-size: 13.5px; color: var(--text-body); }
.to__label i { font-size: 13px; color: var(--text-muted); }
.to__value { display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap; min-width: 0; }
.to__muted { font-size: 12.5px; color: var(--text-muted); }
.to__chip { display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px; border-radius: 999px; font-size: 12.5px;
            background: var(--surface-sunken, var(--surface-hover)); color: var(--text-strong); }
.to__chip--tag { background: color-mix(in srgb, var(--brand) 12%, var(--surface-card)); }
.to__chip button, .to__file button { border: 0; background: none; padding: 0 2px; cursor: pointer; color: var(--text-muted); }
.to__chip button i, .to__file button i { font-size: 10px; }
.to__files { flex-direction: column; align-items: flex-start; gap: 4px; padding: 4px 0; }
.to__file { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; }
.to__file small { color: var(--text-muted); }
.to__open { border: 0; background: none; padding: 0; cursor: pointer; color: var(--text-link, var(--brand)); font: inherit;
            display: inline-flex; align-items: center; gap: 5px; }
.to__select { min-width: 220px; }
.to__tag-input :deep(input) { width: 11rem; }
.to__sub { margin: 14px 0 8px; display: flex; align-items: center; gap: 0.45rem; font: 600 13px/1.3 var(--font-sans); color: var(--text-strong); }
.to__sub i { font-size: 12px; color: var(--brand); }
.to__timeline :deep(.p-timeline-event-opposite) { display: none; }
.to__timeline :deep(.p-timeline-event) { min-height: 0; }
.to__timeline :deep(.p-timeline-event-content) { padding: 0 0 18px 12px; }
.to__timeline :deep(.p-timeline-event-connector) { background: var(--border-subtle); width: 2px; }
.to__marker { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; font-size: 12px;
              background: color-mix(in srgb, var(--tone) 14%, var(--surface-card)); color: var(--tone);
              box-shadow: 0 0 0 4px var(--surface-ground); }
.tone-success { --tone: var(--success-text); }
.tone-danger { --tone: var(--danger-text); }
.tone-warning { --tone: var(--warning-text); }
.tone-info { --tone: var(--info-text); }
.tone-brand { --tone: var(--text-brand); }
.tone-neutral { --tone: var(--text-muted); }
.to__event { padding-top: 4px; }
.to__line { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.to__line strong { font-size: 14px; color: var(--text-strong); }
.to__amount { font-size: 13px; font-weight: 600; color: var(--text-strong); }
.to__by { font-size: 12.5px; color: var(--text-body); display: inline-flex; gap: 4px; align-items: center; }
.to__by i { font-size: 10px; color: var(--text-subtle); }
.to__line time { margin-left: auto; font-size: 12px; color: var(--text-muted); white-space: nowrap; }
.to__note { margin: 4px 0 0; font-size: 13px; color: var(--text-body); }
.to__changes { list-style: none; margin: 8px 0 0; padding: 8px 12px; display: flex; flex-direction: column; gap: 5px;
               border-radius: 8px; background: var(--surface-sunken, var(--surface-hover)); font-size: 13px; }
.to__changes li { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.to__changes small { color: var(--text-muted); }
.to__empty { margin: 0; padding: 8px 0 12px; color: var(--text-muted); font-size: 13px; }
.to__form { display: flex; flex-direction: column; gap: 0.75rem; }
.to__form .field { display: flex; flex-direction: column; gap: 0.3rem; }
.to__input { font-size: 13px; }
@media (max-width: 640px) {
  .to__row { grid-template-columns: 1fr 36px; }
  .to__value { grid-column: 1 / -1; grid-row: 2; }
  .to__line time { margin-left: 0; width: 100%; }
}
</style>
