<script setup lang="ts">
/**
 * Modelos de mensagem da conta: o texto de cada e-mail/WhatsApp que o cliente recebe. Sem editar, vale o padrão.
 * À esquerda as mensagens; à direita o texto (o mesmo editor da descrição do produto), o layout e o estilo do e-mail, as
 * variáveis (clique insere) e como ele fica, com dados de exemplo. Layout e estilo têm o modo visual (cores, tamanhos,
 * posição do logo: `utils/emailDesign.ts`) e o modo código (HTML e CSS à mão). O logo da empresa vai sempre (sem ele, o do Starrp): o servidor garante e limpa o HTML.
 * No WhatsApp oficial quem manda é o modelo aprovado na Meta (Integrações → StarChats).
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import Editor from "primevue/editor";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import SelectButton from "primevue/selectbutton";
import Slider from "primevue/slider";
import Textarea from "primevue/textarea";
import { useConfirm } from "primevue/useconfirm";
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { onBeforeRouteLeave } from "vue-router";

import { toApiError } from "@/api/errors";
import { type MessageTemplate, templatesApi, type TemplateText } from "@/api/loyalty";
import PageHeader from "@/components/common/PageHeader.vue";
import SectionCard from "@/components/common/SectionCard.vue";
import { useNotify } from "@/composables/useNotify";
import { useSession } from "@/stores/session";
import { buildLayout, buildStyle, FONTS, isHex, LAYOUT_DEFAULTS, type LayoutChoices, readLayout, readStyle, restartStyle as restartStyleFrom, STYLE_DEFAULTS,
         type StyleChoices, toEditorHtml } from "@/utils/emailDesign";

const notify = useNotify();
const confirm = useConfirm();
const client = useQueryClient();
const KEY = ["message-templates"];
const query = useQuery({ queryKey: KEY, queryFn: templatesApi.list });
const FIELDS = ["subject", "body", "button", "footer", "html", "css"] as const;
type Field = (typeof FIELDS)[number];
// O texto puro (padrão ou salvo antes do editor) entra no editor como parágrafos.
const textOf = (t: TemplateText): TemplateText => ({ subject: t.subject, body: toEditorHtml(t.body), button: t.button, footer: t.footer,
                                                     html: t.html, css: t.css });

const selected = ref("");
const draft = ref<TemplateText>({ subject: "", body: "", button: "", footer: "", html: "", css: "" });
const errors = ref<Partial<Record<Field, string>>>({});
const current = computed(() => query.data.value?.find((t) => t.purpose === selected.value) ?? null);
const dirty = computed(() => Boolean(current.value) && JSON.stringify(draft.value) !== JSON.stringify(textOf(current.value!)));
function open(template: MessageTemplate) {
  selected.value = template.purpose;
  draft.value = textOf(template);
  errors.value = {};
  testing.value = false;
}
function pick(template: MessageTemplate) {
  if (template.purpose === selected.value) return;
  if (dirty.value && !window.confirm("Trocar de mensagem sem salvar as alterações?")) return;
  open(template);
}
onBeforeRouteLeave(() => !dirty.value || window.confirm("Sair sem salvar as alterações do modelo?"));

/* Variável entra onde o cursor estava (no texto, se nenhum campo foi tocado). */
const focused = ref<Field>("body");
/* Texto (vai também no WhatsApp) | HTML | Estilo: a aba decide onde a variável entra. */
type Tab = "text" | "html" | "css";
const TABS: { label: string; value: Tab }[] = [{ label: "Texto", value: "text" }, { label: "Layout", value: "html" }, { label: "Estilo", value: "css" }];

/* Layout e estilo: visual (escolhas) ou código. Mexido à mão, o visual avisa e só volta se a pessoa pedir. */
type Mode = "visual" | "code";
const MODES: { label: string; value: Mode }[] = [{ label: "Visual", value: "visual" }, { label: "Código", value: "code" }];
const htmlMode = ref<Mode>("visual");
const cssMode = ref<Mode>("visual");
const layout = computed(() => (current.value ? readLayout(draft.value.html, current.value.defaults.html) : null));
const style = computed(() => (current.value ? readStyle(draft.value.css, current.value.defaults.css) : null));
function setLayout<K extends keyof LayoutChoices>(key: K, value: LayoutChoices[K]) {
  draft.value.html = buildLayout({ ...(layout.value ?? LAYOUT_DEFAULTS), [key]: value });
}
function setStyle<K extends keyof StyleChoices>(key: K, value: StyleChoices[K]) {
  if (typeof value === "string" && key !== "fonte" && !isHex(value)) return;  // cor pela metade, enquanto digita
  draft.value.css = buildStyle({ ...(style.value?.choices ?? STYLE_DEFAULTS), [key]: value }, style.value?.own ?? "");
}
/* O hex digitado fica na caixa enquanto está pela metade ("#c0"); só vale (e vai para o CSS) quando completo. */
const hexTyped = ref<Partial<Record<keyof StyleChoices, string>>>({});
function typeHex(key: keyof StyleChoices, text: string) {
  hexTyped.value = { ...hexTyped.value, [key]: text };
  if (isHex(text)) setStyle(key, text.toLowerCase());
}
function forgetHex(key: keyof StyleChoices) {
  hexTyped.value = Object.fromEntries(Object.entries(hexTyped.value).filter(([k]) => k !== key));
}
function pickColor(key: keyof StyleChoices, value: string) {
  forgetHex(key);
  setStyle(key, value);
}
watch(selected, () => (hexTyped.value = {}));
const shownHex = (key: keyof StyleChoices) => hexTyped.value[key] ?? String(style.value?.choices[key] ?? "");
function restartLayout() {
  if (window.confirm("Recomeçar o layout pelo editor visual? O HTML escrito à mão é substituído.")) draft.value.html = buildLayout({ ...LAYOUT_DEFAULTS });
}
function restartStyle() {
  const generated = draft.value.css.trimStart().startsWith("/* starrp:visual");
  if (generated && !window.confirm("Voltar ao editor visual? O que foi mudado nas regras geradas se perde; o que está em \"seu código\" continua.")) return;
  draft.value.css = restartStyleFrom(draft.value.css);
}
const COLORS: { key: keyof StyleChoices; label: string }[] = [
  { key: "destaque", label: "Cor principal (botão e links)" }, { key: "botaoTexto", label: "Texto do botão" },
  { key: "texto", label: "Texto" }, { key: "cartao", label: "Fundo do e-mail" }, { key: "fundo", label: "Fundo de fora" },
  { key: "rodape", label: "Texto do rodapé" }, { key: "linha", label: "Linha do rodapé" },
];
const SIZES: { key: keyof StyleChoices; label: string; min: number; max: number; step: number }[] = [
  { key: "tamanho", label: "Tamanho do texto", min: 12, max: 22, step: 1 }, { key: "largura", label: "Largura do e-mail", min: 420, max: 760, step: 10 },
  { key: "raio", label: "Cantos do e-mail", min: 0, max: 32, step: 1 }, { key: "raioBotao", label: "Cantos do botão", min: 0, max: 30, step: 1 },
  { key: "margem", label: "Espaço em volta", min: 0, max: 60, step: 2 },
];
const MODELS = [{ label: "Cartão", value: "cartao" }, { label: "Simples", value: "simples" }, { label: "Faixa colorida", value: "faixa" }];
const SIDES = [{ label: "Esquerda", value: "left" }, { label: "Centro", value: "center" }, { label: "Direita", value: "right" }];
const num = (choices: StyleChoices, key: keyof StyleChoices) => Number(choices[key]);

/* O texto no editor: a variável entra onde o cursor estava. */
type Quill = { getSelection: (focus?: boolean) => { index: number } | null; getLength: () => number;
               insertText: (index: number, text: string, source?: string) => void; setSelection: (index: number, length?: number) => void };
let quill: Quill | null = null;
const onEditorLoad = ({ instance }: { instance: unknown }) => (quill = instance as Quill);
const tab = ref<Tab>("text");
watch(tab, (value) => { focused.value = value === "text" ? "body" : value; });
const variables = computed(() => {
  if (!current.value || tab.value === "css" || (tab.value === "html" && htmlMode.value === "visual")) return [];
  return tab.value === "html" ? [...current.value.layout_variables, ...current.value.variables] : current.value.variables;
});
/** Só o desenho volta ao padrão; o texto da conta fica. */
const designChanged = computed(() => Boolean(current.value)
  && (draft.value.html !== current.value!.defaults.html || draft.value.css !== current.value!.defaults.css));
function resetDesign() {
  if (!current.value || !window.confirm("Voltar o HTML e o estilo desta mensagem ao padrão? O texto fica como está.")) return;
  draft.value.html = current.value.defaults.html;
  draft.value.css = current.value.defaults.css;
}
function insert(name: string) {
  if (current.value?.layout_variables.some((v) => v.name === name)) focused.value = "html";  // {logo}, {mensagem}...: só existem no HTML
  if (focused.value === "body" && quill) {
    const at = quill.getSelection(true)?.index ?? Math.max(0, quill.getLength() - 1);
    quill.insertText(at, `{${name}}`, "user");
    quill.setSelection(at + name.length + 2, 0);
    return;
  }
  const el = document.getElementById(`tpl-${focused.value}`) as HTMLInputElement | HTMLTextAreaElement | null;
  const text = draft.value[focused.value];
  const at = el?.selectionStart ?? text.length;
  const token = `{${name}}`;
  draft.value[focused.value] = text.slice(0, at) + token + text.slice(el?.selectionEnd ?? at);
  void nextTick(() => {
    el?.focus();
    el?.setSelectionRange(at + token.length, at + token.length);
  });
}

/* Prévia com dados de exemplo, montada pelo servidor (o mesmo texto que sai no envio). */
const preview = ref<{ subject: string; text: string; html: string } | null>(null);
let timer: ReturnType<typeof setTimeout> | undefined;
let turn = 0;
async function refresh() {
  if (!selected.value) return;
  const mine = ++turn;
  try {
    const result = await templatesApi.preview(selected.value, draft.value);
    if (mine !== turn) return;  // a resposta de um texto anterior não cobre a do atual
    preview.value = result;
    errors.value = {};
  } catch (error) {
    if (mine === turn) showErrors(error);
  }
}
function showErrors(error: unknown) {
  const fields = toApiError(error).fields ?? {};
  errors.value = Object.fromEntries(FIELDS.filter((f) => fields[f]).map((f) => [f, [fields[f]].flat().join(" ")]));
}
/** O erro está numa aba fechada: abre a dela. */
function showErrorTab() {
  const field = FIELDS.find((f) => errors.value[f]);
  if (field && field !== "subject") tab.value = field === "html" || field === "css" ? field : "text";
}
watch(draft, () => {
  clearTimeout(timer);
  timer = setTimeout(() => void refresh(), 400);
}, { deep: true });
onBeforeUnmount(() => clearTimeout(timer));
watch(() => query.data.value, (list) => { if (list?.length && !selected.value) open(list[0]!); }, { immediate: true });

const busy = ref("");
function replace(saved: MessageTemplate) {
  client.setQueryData<MessageTemplate[]>(KEY, (list) => list?.map((t) => (t.purpose === saved.purpose ? saved : t)));
  open(saved);
}
async function save() {
  busy.value = "save";
  try {
    replace(await templatesApi.save(selected.value, draft.value));
    notify.success("Modelo salvo", "As próximas mensagens já saem com este texto.");
  } catch (error) {
    showErrors(error);
    showErrorTab();
    notify.error(error, "Modelo não salvo");
  } finally {
    busy.value = "";
  }
}
function reset() {
  confirm.require({
    header: "Voltar ao texto padrão", message: "O texto, o HTML e o estilo que você editou nesta mensagem serão perdidos.", icon: "pi pi-exclamation-triangle",
    acceptProps: { label: "Voltar ao padrão", severity: "danger" }, rejectProps: { label: "Cancelar", severity: "secondary", outlined: true },
    accept: async () => {
      try {
        replace(await templatesApi.reset(selected.value));
        notify.success("Texto padrão de volta");
      } catch (error) {
        notify.error(error);
      }
    },
  });
}
const testing = ref(false);
const to = ref(useSession().me?.email ?? "");
async function sendTest() {
  busy.value = "test";
  try {
    const sent = await templatesApi.test(selected.value, to.value.trim(), draft.value);
    notify.success("Teste enviado", sent.to);
    testing.value = false;
  } catch (error) {
    showErrors(error);
    showErrorTab();
    notify.error(error, "Teste não enviado");
  } finally {
    busy.value = "";
  }
}
</script>

<template>
  <div class="page">
    <PageHeader title="Modelos de mensagem" icon="pi pi-envelope"
                subtitle="O texto de cada mensagem que o cliente recebe por e-mail e WhatsApp, com o nome e o logo da sua empresa." />
    <p v-if="query.isError.value" class="muted">Não foi possível abrir os modelos.</p>
    <div v-else-if="!query.data.value" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando…</div>
    <div v-else class="layout">
      <nav class="list" aria-label="Mensagens">
        <button v-for="t in query.data.value" :key="t.purpose" type="button" :class="{ on: t.purpose === selected }" @click="pick(t)">
          <strong>{{ t.label }}</strong>
          <small>{{ t.customized ? "Texto da sua empresa" : "Texto padrão" }}</small>
        </button>
      </nav>
      <div v-if="current" class="main">
        <SectionCard :title="current.label" icon="pi pi-pencil" :description="current.help">
          <div class="form">
            <div class="field">
              <label for="tpl-subject">Assunto do e-mail<span class="req">*</span></label>
              <InputText id="tpl-subject" v-model="draft.subject" :maxlength="200" :invalid="!!errors.subject" fluid @focus="focused = 'subject'" />
              <small v-if="errors.subject" class="error">{{ errors.subject }}</small>
            </div>
            <SelectButton v-model="tab" :options="TABS" option-label="label" option-value="value" :allow-empty="false" size="small" aria-label="O que editar" />
            <template v-if="tab === 'text'">
            <div class="field">
              <label for="tpl-body">Mensagem<span class="req">*</span></label>
              <div @focusin="focused = 'body'">
                <Editor id="tpl-body" v-model="draft.body" editor-style="min-height: 240px" class="rich" :class="{ invalid: !!errors.body }"
                        @load="onEditorLoad">
                  <template #toolbar>
                    <span class="ql-formats">
                      <select class="ql-header" aria-label="Estilo"><option value="2">Título</option><option value="3">Subtítulo</option><option selected>Texto</option></select>
                    </span>
                    <span class="ql-formats">
                      <button class="ql-bold" aria-label="Negrito" /><button class="ql-italic" aria-label="Itálico" />
                      <button class="ql-underline" aria-label="Sublinhado" />
                    </span>
                    <span class="ql-formats">
                      <button class="ql-list" value="ordered" aria-label="Lista numerada" /><button class="ql-list" value="bullet" aria-label="Lista" />
                    </span>
                    <span class="ql-formats">
                      <button class="ql-link" aria-label="Link" /><button class="ql-blockquote" aria-label="Citação" />
                      <button class="ql-clean" aria-label="Limpar formatação" />
                    </span>
                  </template>
                </Editor>
              </div>
              <small v-if="errors.body" class="error">{{ errors.body }}</small>
              <small class="hint">No WhatsApp a mensagem vai sem a formatação (negrito, listas e títulos viram texto).</small>
            </div>
            <div v-if="current.has_link" class="field">
              <label for="tpl-button">Texto do botão do link</label>
              <InputText id="tpl-button" v-model="draft.button" :maxlength="40" :invalid="!!errors.button" fluid @focus="focused = 'button'" />
              <small v-if="errors.button" class="error">{{ errors.button }}</small>
            </div>
            <div class="field">
              <label for="tpl-footer">Rodapé do e-mail</label>
              <Textarea id="tpl-footer" v-model="draft.footer" rows="2" auto-resize :maxlength="600" :invalid="!!errors.footer" fluid @focus="focused = 'footer'" />
              <small v-if="errors.footer" class="error">{{ errors.footer }}</small>
            </div>
            </template>
            <template v-else-if="tab === 'html'">
            <SelectButton v-model="htmlMode" :options="MODES" option-label="label" option-value="value" :allow-empty="false" size="small"
                          aria-label="Como editar o layout" class="mode" />
            <div v-if="htmlMode === 'visual' && !layout" class="manual">
              <i class="pi pi-code" /> <span>Este layout foi escrito à mão no código. Continue por lá, ou recomece pelo editor visual.</span>
              <Button label="Usar o editor visual" size="small" severity="secondary" outlined @click="restartLayout" />
            </div>
            <div v-else-if="htmlMode === 'visual' && layout" class="visual">
              <div class="field">
                <label>Modelo</label>
                <SelectButton :model-value="layout.modelo" :options="MODELS" option-label="label" option-value="value" :allow-empty="false"
                              size="small" aria-label="Modelo" @update:model-value="setLayout('modelo', $event)" />
              </div>
              <div class="field">
                <label>Logo</label>
                <SelectButton :model-value="layout.logo" :options="SIDES" option-label="label" option-value="value" :allow-empty="false"
                              size="small" aria-label="Posição do logo" @update:model-value="setLayout('logo', $event)" />
              </div>
              <div class="field">
                <label>Botão do link</label>
                <SelectButton :model-value="layout.botao" :options="SIDES.slice(0, 2)" option-label="label" option-value="value" :allow-empty="false"
                              size="small" aria-label="Posição do botão" @update:model-value="setLayout('botao', $event)" />
              </div>
              <div class="field">
                <label>Rodapé</label>
                <SelectButton :model-value="layout.rodape" :options="SIDES.slice(0, 2)" option-label="label" option-value="value" :allow-empty="false"
                              size="small" aria-label="Posição do rodapé" @update:model-value="setLayout('rodape', $event)" />
              </div>
            </div>
            <div v-else class="field">
              <label for="tpl-html">HTML do e-mail</label>
              <Textarea id="tpl-html" v-model="draft.html" rows="16" class="code" spellcheck="false" :maxlength="40000" :invalid="!!errors.html" fluid @focus="focused = 'html'" />
              <small v-if="errors.html" class="error">{{ errors.html }}</small>
              <small class="hint">Pode colar um e-mail pronto: o &lt;style&gt; dele vai para a aba Estilo ao salvar. Scripts e formulários são removidos.
                Sem <code>{logo}</code>, o logo entra no topo.</small>
            </div>
            </template>
            <template v-else>
            <SelectButton v-model="cssMode" :options="MODES" option-label="label" option-value="value" :allow-empty="false" size="small"
                          aria-label="Como editar o estilo" class="mode" />
            <div v-if="cssMode === 'visual' && !style" class="manual">
              <i class="pi pi-code" /> <span>Este estilo foi mexido à mão no código. Voltando ao editor visual, o que está em "seu código"
                (ou o CSS todo, se foi escrito do zero) fica no fim e continua valendo.</span>
              <Button label="Usar o editor visual" size="small" severity="secondary" outlined @click="restartStyle" />
            </div>
            <div v-else-if="cssMode === 'visual' && style" class="visual">
              <div v-for="c in COLORS" :key="c.key" class="field color">
                <label :for="`cor-${c.key}`">{{ c.label }}</label>
                <span>
                  <input :id="`cor-${c.key}`" type="color" :value="style.choices[c.key]" :aria-label="c.label"
                         @input="pickColor(c.key, ($event.target as HTMLInputElement).value)">
                  <InputText :model-value="shownHex(c.key)" size="small" maxlength="7" :aria-label="`${c.label} (hex)`"
                             :invalid="!isHex(shownHex(c.key))" @update:model-value="typeHex(c.key, String($event ?? '').trim())"
                             @blur="forgetHex(c.key)" />
                </span>
              </div>
              <div class="field">
                <label for="cor-fonte">Fonte</label>
                <Select input-id="cor-fonte" :model-value="style.choices.fonte" :options="FONTS" option-label="label" option-value="value"
                        size="small" @update:model-value="setStyle('fonte', $event)" />
              </div>
              <div v-for="r in SIZES" :key="r.key" class="field range">
                <label>{{ r.label }} <b>{{ num(style.choices, r.key) }} px</b></label>
                <Slider :model-value="num(style.choices, r.key)" :min="r.min" :max="r.max" :step="r.step" :aria-label="r.label"
                        @update:model-value="setStyle(r.key, Number($event))" />
              </div>
              <p v-if="style.own" class="hint span">Você tem CSS próprio no fim do estilo (aba Código): ele vale por cima destas escolhas.</p>
            </div>
            <div v-else class="field">
              <label for="tpl-css">Estilo do e-mail (CSS)</label>
              <Textarea id="tpl-css" v-model="draft.css" rows="16" class="code" spellcheck="false" :maxlength="20000" :invalid="!!errors.css" fluid @focus="focused = 'css'" />
              <small v-if="errors.css" class="error">{{ errors.css }}</small>
              <small class="hint">Classes prontas: <code>.logo</code>, <code>.mensagem</code>, <code>.botao</code> e <code>.rodape</code>. Vazio volta ao padrão.</small>
            </div>
            </template>
            <p class="hint logo-hint"><i class="pi pi-image" /> <span v-if="current.own_logo">O logo da sua empresa vai em todos os e-mails.</span>
              <span v-else>Sua empresa ainda não tem logo: os e-mails levam o do Starrp.
                <RouterLink to="/configuracoes">Enviar o logo</RouterLink></span></p>
            <div v-if="variables.length" class="vars">
              <span>Clique para inserir no texto:</span>
              <button v-for="v in variables" :key="v.name" type="button" :title="v.label" @mousedown.prevent @click="insert(v.name)">
                <code>{{ `{${v.name}\}` }}</code> {{ v.label }}</button>
            </div>
          </div>
          <div class="actions">
            <Button v-if="tab !== 'text'" label="Desenho padrão" severity="secondary" text icon="pi pi-palette" :disabled="!designChanged" @click="resetDesign" />
            <Button label="Voltar ao padrão" severity="secondary" text icon="pi pi-undo" :disabled="!current.customized" @click="reset" />
            <Button label="Enviar teste" severity="secondary" outlined icon="pi pi-send" @click="testing = !testing" />
            <Button label="Salvar modelo" icon="pi pi-check" :loading="busy === 'save'" :disabled="!dirty" @click="save" />
          </div>
          <form v-if="testing" class="test" @submit.prevent="sendTest">
            <InputText v-model="to" type="email" placeholder="E-mail que recebe o teste" aria-label="E-mail que recebe o teste" fluid />
            <Button type="submit" label="Enviar" :loading="busy === 'test'" :disabled="!to.trim()" />
          </form>
        </SectionCard>
        <SectionCard title="Como fica o e-mail" icon="pi pi-eye" description="Com dados de exemplo.">
          <template v-if="preview">
            <p class="subject">{{ preview.subject }}</p>
            <iframe :srcdoc="preview.html" sandbox="" title="Prévia do e-mail" />
          </template>
        </SectionCard>
        <p class="muted note"><i class="pi pi-info-circle" /> No WhatsApp oficial, o texto é o do modelo aprovado na Meta. Estas variáveis são
          preenchidas nele: informe o nome do modelo em Integrações › StarChats.</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; gap: 16px; }
.muted { color: var(--text-muted); display: flex; gap: 8px; align-items: baseline; }
.note { margin: 0; font-size: 12.5px; }
.layout { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 16px; align-items: start; }
.list { display: flex; flex-direction: column; gap: 4px; position: sticky; top: 12px; }
.list button { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border: 1px solid transparent; border-radius: 10px; background: none;
  text-align: left; font: inherit; color: var(--text-body); cursor: pointer; }
.list button:hover { background: var(--surface-hover); }
.list button.on { background: var(--surface-card); border-color: var(--brand-border); }
.list strong { font-size: 13.5px; color: var(--text-strong); }
.list small { font-size: 12px; color: var(--text-muted); }
.main { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.form { display: flex; flex-direction: column; gap: 14px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field label { font-size: 12.5px; font-weight: 600; color: var(--text-muted); }
.req, .error { color: var(--danger-text); }
.error { font-size: 12px; }
.hint { margin: 0; font-size: 12px; color: var(--text-muted); }
.hint a { font-weight: 600; color: var(--text-brand); }
.logo-hint { display: flex; gap: 6px; align-items: baseline; }
.mode { align-self: flex-start; }
.manual { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; padding: 12px 14px; border-radius: 10px; font-size: 13px;
  background: var(--surface-sunken); color: var(--text-body); }
.visual { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px 18px; }
.visual .span { grid-column: 1 / -1; }
.color span { display: flex; gap: 8px; align-items: center; }
.color input[type="color"] { width: 38px; height: 32px; padding: 2px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-card); cursor: pointer; }
.color :deep(.p-inputtext) { width: 96px; font-family: var(--font-mono); text-transform: lowercase; }
.range label { display: flex; justify-content: space-between; }
.range label b { color: var(--text-strong); font-variant-numeric: tabular-nums; }
.range :deep(.p-slider) { margin: 10px 6px 4px; }
.rich :deep(.p-editor-toolbar) { border-radius: 7px 7px 0 0; background: var(--surface-sunken); }
.rich :deep(.p-editor-content) { border-radius: 0 0 7px 7px; }
.rich :deep(.ql-editor) { font: 14px/1.6 var(--font-sans); color: var(--text-body); }
.rich.invalid :deep(.p-editor-content) { border-color: var(--danger); }
.code { font-family: var(--font-mono); font-size: 12.5px; line-height: 1.5; white-space: pre; overflow: auto; resize: vertical; }
.vars { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; color: var(--text-muted); }
.vars > span { width: 100%; }
.vars button { padding: 4px 8px; border: 1px solid var(--border); border-radius: 999px; background: var(--surface-card); color: var(--text-muted);
  font: inherit; cursor: pointer; }
.vars button:hover { border-color: var(--brand-border); }
.vars code { color: var(--text-brand); font-weight: 600; }
.actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.test { display: flex; gap: 8px; margin-top: 12px; }
.subject { margin: 0 0 10px; font-weight: 700; color: var(--text-strong); }
iframe { width: 100%; height: 600px; border: 1px solid var(--border); border-radius: 10px; background: #fff; }
@media (max-width: 860px) {
  .layout { grid-template-columns: minmax(0, 1fr); }
  .list { position: static; flex-direction: row; overflow-x: auto; }
  .list button { flex-shrink: 0; }
}
</style>
