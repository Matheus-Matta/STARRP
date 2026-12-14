<script setup lang="ts">
/**
 * Montador do "Trabalhe conosco": o formulário aparece COMO O CANDIDATO VAI VER (mesmo visual da página pública,
 * `jobform.css`) e se edita no próprio lugar.
 *
 * - Paleta à esquerda: arraste um tipo de pergunta OU um bloco de conteúdo (título, parágrafo, descrição da vaga, aviso,
 *   imagem — só para ler) para o formulário (solta onde aparece a linha azul) ou clique para pôr no fim.
 * - O topo (título, subtítulo, capa e logo) se edita direto, sempre: muda os campos do cadastro pelo evento `patch`.
 * - Ordem: arraste a pergunta pela alça (⠿) para cima ou para baixo; as setas fazem o mesmo pelo teclado/celular.
 * - Clicar numa pergunta abre a barra dela: tipo, obrigatória, duplicar e excluir.
 * - Enter nunca salva o cadastro daqui (o formulário da página enviaria); numa opção, cria a próxima.
 *
 * Nome, CPF, e-mail e telefone o candidato sempre informa: aparecem travados, antes da primeira pergunta (os blocos do
 * começo ficam acima deles), como na página dele.
 */
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import InputText from "primevue/inputtext";
import RadioButton from "primevue/radiobutton";
import Select from "primevue/select";
import Textarea from "primevue/textarea";
import ToggleSwitch from "primevue/toggleswitch";
import { computed, nextTick, ref, watch } from "vue";

import {
  type BlockType, CONTENT_TYPES, DEFAULT_ACCEPT, hrApi, IMAGE_SIZES, NOTICE_TONES, type Question, QUESTION_TYPES,
  type QuestionType, SAFE_FORMATS,
} from "@/api/hr";
import { useNotify } from "@/composables/useNotify";
import { useSession } from "@/stores/session";
import { date } from "@/utils/format";
import { backgroundOf, isBlock, LIMITS, MAX_BLOCK, placeholderOf, questionIssue, TYPED } from "@/utils/jobForm";

import "./jobform.css";

const model = defineModel<Question[]>({ default: () => [] });
const props = defineProps<{ disabled?: boolean; context?: Record<string, unknown>; error?: string }>();
/** `patch`: o topo mexe em outros campos do cadastro (título, subtítulo, capa, logo, "Sobre a vaga"). */
const emit = defineEmits<{ patch: [values: Record<string, unknown>] }>();
const notify = useNotify();
/** O item do erro ("Pergunta 2: ..." ou "Bloco 3: ...") fica marcado em vermelho. */
const badQuestion = computed(() => Number(/^(?:Pergunta|Bloco) (\d+)/.exec(props.error ?? "")?.[1] ?? 0) - 1);
/**
 * Depois de tentar avançar/salvar com erro, cada pergunta mostra o SEU problema embaixo do input exato (o texto da
 * pergunta, as opções ou os formatos). Corrigiu, some.
 */
const issueOf = (q: Question) => (props.error ? questionIssue(q) : null);
watch(() => props.error, async (message) => {
  const first = message ? model.value.find((q) => questionIssue(q)) : undefined;
  if (!first) return;
  selected.value = first.id;
  await nextTick();
  const box = document.querySelector<HTMLElement>(`[data-q="${first.id}"]`);
  box?.scrollIntoView({ behavior: "smooth", block: "center" });
  const part = questionIssue(first)?.part;
  box?.querySelector<HTMLElement>(part === "label" ? ".fb-inline--label" : part === "options" ? ".fb__opt-bad, .fb__more"
    : part === "text" ? ".fb-inline--text" : part === "image" ? ".fb__imgpick" : ".fb__format input")?.focus({ preventScroll: true });
});
const questionCount = computed(() => model.value.filter((q) => !isBlock(q)).length);
const full = computed(() => questionCount.value >= LIMITS.questions);
const fileFull = computed(() => model.value.filter((q) => q.type === "file").length >= LIMITS.fileQuestions);
const blocksFull = computed(() => model.value.length - questionCount.value >= LIMITS.blocks);
const hasDescription = computed(() => model.value.some((q) => q.type === "description"));
function blocked(type: Question["type"]) {
  if (isBlock({ type })) return blocksFull.value || (type === "description" && hasDescription.value);
  return full.value || (type === "file" && fileFull.value);
}
function blockedHint(type: Question["type"], label: string) {
  if (!blocked(type)) return `Adicionar ${label.toLowerCase()}`;
  if (type === "description") return "A descrição da vaga já está no formulário";
  if (isBlock({ type })) return `Até ${LIMITS.blocks} blocos de texto ou imagem`;
  return full.value ? `Até ${LIMITS.questions} perguntas por formulário` : `Até ${LIMITS.fileQuestions} perguntas de arquivo`;
}
const session = useSession();

/* Topo, igual ao da página do candidato e editável sempre: título, subtítulo, capa e logo. */
const title = computed(() => String(props.context?.title ?? ""));
const subtitle = computed(() => String(props.context?.subtitle ?? ""));
const about = computed(() => String(props.context?.description ?? ""));
const closesAt = computed(() => (props.context?.closes_at ? String(props.context.closes_at) : ""));
const logoUrl = computed(() => session.me?.account?.logo_url ?? null);
const showLogo = computed(() => props.context?.show_logo !== false);
/** Capa: a que acabou de subir (`uploaded`) ou a que veio do servidor; sem `cover` no cadastro, nenhuma. */
const uploadedCover = ref<string | null>(null);
const coverUrl = computed(() => (props.context?.cover
  ? uploadedCover.value ?? (props.context?.cover_url as string | null | undefined) ?? null : null));
const setField = (name: string, value: unknown) => emit("patch", { [name]: value });

/* Imagens (capa e blocos): sobem para o acervo da conta; o formulário guarda só o id. */
const IMAGE_ACCEPT = "image/png,image/jpeg,image/webp,image/gif";
const uploading = ref<string | null>(null);  // "cover" ou o id do bloco
async function upload(event: Event, target: string): Promise<{ id: string; url: string } | null> {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return null;
  if (file.size > 8 * 1024 * 1024) {
    notify.warn("Imagem grande demais", "O limite é 8 MB.");
    return null;
  }
  uploading.value = target;
  try {
    return await hrApi.uploadImage(file);
  } catch (error) {
    notify.error(error, "Não foi possível enviar a imagem");
    return null;
  } finally {
    uploading.value = null;
  }
}
async function pickCover(event: Event) {
  const image = await upload(event, "cover");
  if (!image) return;
  uploadedCover.value = image.url;
  setField("cover", image.id);
}
function removeCover() {
  uploadedCover.value = null;
  setField("cover", null);
}
async function pickImage(event: Event, id: string) {
  const image = await upload(event, id);
  const i = model.value.findIndex((q) => q.id === id);
  if (image && i >= 0) update(i, { image: image.id, url: image.url });
}

const newId = () => `q${Math.random().toString(16).slice(2, 10)}`;
const typeOf = (type: Question["type"]) => QUESTION_TYPES.find((t) => t.value === type);
const contentOf = (type: Question["type"]) => CONTENT_TYPES.find((t) => t.value === type);
const toneIcon = (tone?: string) => NOTICE_TONES.find((t) => t.value === tone)?.icon ?? "pi pi-info-circle";

/** A página na ordem: os blocos do começo, os dados pessoais (`who`) e o resto — igual à do candidato. */
type Row = { kind: "who" } | { kind: "item"; q: Question; i: number };
const rows = computed<Row[]>(() => {
  const list: Row[] = model.value.map((q, i) => ({ kind: "item", q, i }));
  const first = model.value.findIndex((q) => !isBlock(q));
  list.splice(first < 0 ? model.value.length : first, 0, { kind: "who" });
  return list;
});

/* Pergunta aberta para editar (a barra de ferramentas aparece só nela: o resto fica como o candidato vê). */
const selected = ref<string | null>(null);
async function select(id: string, focus = false) {
  if (props.disabled) return;
  selected.value = id;
  if (!focus) return;
  await nextTick();
  document.querySelector<HTMLInputElement>(`[data-q="${id}"] .fb-inline--label`)?.focus();
}

function blank(type: Question["type"]): Question {
  if (isBlock({ type })) {
    const block: Question = { id: newId(), type, label: "" };
    if (type === "paragraph" || type === "notice") block.text = "";
    if (type === "notice") block.tone = "info";
    if (type === "image") Object.assign(block, { image: "", size: "md", url: null });
    return block;
  }
  return {
    id: newId(), type, label: "", required: false,
    options: ["select", "checkboxes"].includes(type) ? ["Opção 1"] : undefined,
    accept: type === "file" ? [...DEFAULT_ACCEPT] : undefined,
  };
}
function insert(type: Question["type"], at = model.value.length) {
  if (blocked(type)) return;  // o backend recusa acima do limite: a paleta já mostra travado
  const q = blank(type);
  model.value = [...model.value.slice(0, at), q, ...model.value.slice(at)];
  void select(q.id, !isBlock(q) || q.type === "heading");
  if (isBlock(q) && q.type !== "heading") void focusBlock(q.id);
}
/** Bloco novo: o cursor já vai para o texto dele (parágrafo, aviso) ou para o botão de enviar a imagem. */
async function focusBlock(id: string) {
  await nextTick();
  document.querySelector<HTMLElement>(`[data-q="${id}"] .fb-inline--text, [data-q="${id}"] .fb__imgpick`)?.focus();
}
function update(i: number, patch: Partial<Question>) {
  model.value = model.value.map((q, k) => (k === i ? { ...q, ...patch } : q));
}
function setType(i: number, type: QuestionType) {
  const q = model.value[i]!;
  update(i, {
    type,
    options: ["select", "checkboxes"].includes(type) ? (q.options?.length ? q.options : ["Opção 1"]) : undefined,
    accept: type === "file" ? (q.accept?.length ? q.accept : [...DEFAULT_ACCEPT]) : undefined,
  });
}
function remove(i: number) {
  model.value = model.value.filter((_, k) => k !== i);
  selected.value = null;
}
function duplicate(i: number) {
  const source = model.value[i]!;
  const copy = { ...source, id: newId(), options: source.options && [...source.options], accept: source.accept && [...source.accept] };
  model.value = [...model.value.slice(0, i + 1), copy, ...model.value.slice(i + 1)];
  void select(copy.id);
}
/** Leva a pergunta `from` para a posição `to` (contada na lista ANTES de tirar a pergunta do lugar). */
function moveTo(from: number, to: number) {
  if (from < 0 || to === from || to === from + 1) return;
  const list = [...model.value];
  const [q] = list.splice(from, 1);
  list.splice(to > from ? to - 1 : to, 0, q!);
  model.value = list;
}
const step = (i: number, by: -1 | 1) => moveTo(i, by < 0 ? i - 1 : i + 2);
function setOption(i: number, k: number, text: string) {
  update(i, { options: (model.value[i]!.options ?? []).map((o, n) => (n === k ? text : o)) });
}
function addOption(i: number) {
  const options = model.value[i]!.options ?? [];
  update(i, { options: [...options, `Opção ${options.length + 1}`] });
}
const removeOption = (i: number, k: number) => update(i, { options: (model.value[i]!.options ?? []).filter((_, n) => n !== k) });
function toggleFormat(i: number, ext: string, on: boolean) {
  const accept = new Set(model.value[i]!.accept ?? []);
  if (on) accept.add(ext); else accept.delete(ext);
  update(i, { accept: SAFE_FORMATS.map((f) => f.value).filter((v) => accept.has(v)) });
}
const formatsOf = (q: Question) => (q.accept ?? []).map((a) => a.replace(".", "").toUpperCase()).join(", ") || "nenhum formato marcado";

/*
 * Arrastar e soltar (HTML nativo). O dado leva "new:<tipo>" (da paleta) ou "move:<índice>" (alça da pergunta).
 * `dropAt` é onde a pergunta vai entrar: a linha azul aparece ali. A pergunta só fica arrastável enquanto a alça está
 * pressionada — senão selecionar o texto de um campo viraria arrastar o cartão.
 */
const DRAG = "application/x-starrp-question";
const dropAt = ref<number | null>(null);
const armed = ref<string | null>(null);
const moving = ref<number | null>(null);
const accepts = (event: DragEvent) => Boolean(event.dataTransfer?.types.includes(DRAG));

function dragNew(type: Question["type"], event: DragEvent) {
  event.dataTransfer?.setData(DRAG, `new:${type}`);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "copyMove";
}
function dragMove(i: number, event: DragEvent) {
  moving.value = i;
  event.dataTransfer?.setData(DRAG, `move:${i}`);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
}
function overQuestion(i: number, event: DragEvent) {
  if (!accepts(event)) return;
  event.preventDefault();
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
  dropAt.value = event.clientY < box.top + box.height / 2 ? i : i + 1;
}
function overEnd(event: DragEvent) {
  if (!accepts(event)) return;
  event.preventDefault();
  if (dropAt.value === null || event.target === event.currentTarget) dropAt.value = model.value.length;
}
function drop(event: DragEvent) {
  if (!accepts(event)) return;
  event.preventDefault();
  const raw = event.dataTransfer?.getData(DRAG) ?? "";
  const at = dropAt.value ?? model.value.length;
  if (raw.startsWith("new:")) insert(raw.slice(4) as QuestionType | BlockType, at);
  else if (raw.startsWith("move:")) moveTo(Number(raw.slice(5)), at);
  endDrag();
}
function endDrag() {
  dropAt.value = null;
  armed.value = null;
  moving.value = null;
}
/** Saiu de cima do formulário inteiro (não só de um cartão para outro): some a linha azul. */
function leave(event: DragEvent) {
  const to = event.relatedTarget as Node | null;
  if (!to || !(event.currentTarget as HTMLElement).contains(to)) dropAt.value = null;
}
</script>

<template>
  <div class="fb" :class="{ 'fb--readonly': disabled }">
    <!-- Paleta: arrastar para o formulário ou clicar para pôr no fim. -->
    <aside v-if="!disabled" class="fb__palette" aria-label="Tipos de pergunta e de conteúdo">
      <h3>Adicionar pergunta</h3>
      <p>Arraste para o formulário ou clique para pôr no fim.</p>
      <!-- div, não button: no Firefox um <button> não começa a arrastar. -->
      <div v-for="t in QUESTION_TYPES" :key="t.value" role="button" tabindex="0" class="fb__tool"
           :class="{ 'fb__tool--off': blocked(t.value) }" :draggable="!blocked(t.value)" :aria-disabled="blocked(t.value)"
           :title="blockedHint(t.value, t.label)"
           @dragstart="dragNew(t.value, $event)" @dragend="endDrag"
           @click="insert(t.value)" @keydown.enter.prevent="insert(t.value)" @keydown.space.prevent="insert(t.value)">
        <i :class="t.icon" /> <span>{{ t.label }}</span> <i class="pi pi-plus fb__tool-add" />
      </div>
      <h3 class="fb__group">Adicionar conteúdo</h3>
      <p>Só para o candidato ler: não tem resposta.</p>
      <div v-for="t in CONTENT_TYPES" :key="t.value" role="button" tabindex="0" class="fb__tool fb__tool--content"
           :class="{ 'fb__tool--off': blocked(t.value) }" :draggable="!blocked(t.value)" :aria-disabled="blocked(t.value)"
           :title="blockedHint(t.value, t.label)"
           @dragstart="dragNew(t.value, $event)" @dragend="endDrag"
           @click="insert(t.value)" @keydown.enter.prevent="insert(t.value)" @keydown.space.prevent="insert(t.value)">
        <i :class="t.icon" /> <span>{{ t.label }}</span> <i class="pi pi-plus fb__tool-add" />
      </div>
      <p class="fb__safe"><i class="pi pi-shield" /> Arquivo só em documento ou imagem: programa, script e documento com
        macro são recusados.</p>
    </aside>

    <!-- O formulário como o candidato vê (mesmas classes da página pública). -->
    <div class="fb__stage">
      <span class="fb__stage-label"><i class="pi pi-eye" /> Assim o candidato vê</span>
      <div class="jf__card fb__card" @dragover="overEnd" @dragleave="leave" @drop="drop">
        <!-- Topo: editável direto (título, subtítulo); capa e logo na barra logo abaixo. -->
        <header class="jf__hero" :class="{ 'jf__hero--cover': coverUrl }">
          <div v-if="coverUrl" class="jf__cover" :style="backgroundOf(coverUrl)" />
          <div class="jf__hero-body">
            <img v-if="logoUrl && showLogo" :src="logoUrl" alt="" class="jf__logo" />
            <input class="fb-inline fb__h1" :value="title" maxlength="160" placeholder="Título da vaga" :readonly="disabled"
                   aria-label="Título" @keydown.enter.prevent @input="setField('title', ($event.target as HTMLInputElement).value)" />
            <input class="fb-inline jf__sub fb__sub" :value="subtitle" maxlength="300" :readonly="disabled"
                   placeholder="Subtítulo (opcional): loja, cidade, horário…" aria-label="Subtítulo"
                   @keydown.enter.prevent @input="setField('subtitle', ($event.target as HTMLInputElement).value)" />
            <div v-if="closesAt" class="jf__chips">
              <span class="jf__chip"><i class="pi pi-calendar" /> Inscrições até {{ date(closesAt) }}</span>
            </div>
          </div>
        </header>
        <div v-if="!disabled" class="fb__herobar">
          <label class="fb__herobtn" :class="{ 'fb__herobtn--busy': uploading === 'cover' }" tabindex="0"
                 @keydown.enter.prevent="($event.currentTarget as HTMLElement).querySelector('input')?.click()">
            <input type="file" :accept="IMAGE_ACCEPT" @change="pickCover" />
            <i :class="uploading === 'cover' ? 'pi pi-spin pi-spinner' : 'pi pi-image'" />
            {{ coverUrl ? "Trocar capa" : "Adicionar capa" }}
          </label>
          <button v-if="coverUrl" type="button" class="fb__herobtn" @click="removeCover"><i class="pi pi-times" /> Tirar capa</button>
          <label v-if="logoUrl" class="fb__req">
            <ToggleSwitch :model-value="showLogo" @update:model-value="setField('show_logo', $event)" /> Logo da empresa
          </label>
        </div>

        <!-- "Sobre a vaga" sem bloco próprio: fica logo abaixo do topo (como na página do candidato). -->
        <textarea v-if="!hasDescription" class="fb-inline jf__about fb__para" :value="about" :readonly="disabled" rows="2"
                  placeholder="Sobre a vaga (opcional): atividades, horário, benefícios, requisitos…" aria-label="Sobre a vaga"
                  @input="setField('description', ($event.target as HTMLTextAreaElement).value)" />

        <template v-for="row in rows" :key="row.kind === 'who' ? '__who' : row.q.id">
          <section v-if="row.kind === 'who'" class="jf__block fb__fixed" title="O candidato sempre informa: não precisa perguntar">
            <span class="fb__lock"><i class="pi pi-lock" /> Sempre pedidos</span>
            <label class="jf__q"><span>Nome completo <b>*</b></span><InputText disabled fluid /></label>
            <label class="jf__q"><span>CPF <b>*</b></span><InputText disabled fluid placeholder="000.000.000-00" /></label>
            <label class="jf__q"><span>E-mail <b>*</b></span><InputText disabled fluid /></label>
            <label class="jf__q"><span>Telefone (com DDD) <b>*</b></span><InputText disabled fluid placeholder="(21) 99999-0000" /></label>
            <small class="fb__fixed-note"><i class="pi pi-id-card" /> Um envio por CPF nesta vaga.</small>
          </section>
          <template v-else>
            <div v-if="dropAt === row.i" class="fb__drop" aria-hidden="true" />
            <!-- Bloco de conteúdo: só texto/imagem, editado no lugar. -->
            <section v-if="isBlock(row.q)" class="fb__q fb__content" :data-q="row.q.id"
                     :class="{ 'fb__q--on': selected === row.q.id, 'fb__q--moving': moving === row.i,
                               'fb__q--bad': row.i === badQuestion || issueOf(row.q) }"
                     :draggable="armed === row.q.id" @dragstart="dragMove(row.i, $event)" @dragend="endDrag"
                     @dragover="overQuestion(row.i, $event)" @click="select(row.q.id)">
              <span v-if="!disabled" class="fb__handle" title="Arraste para mudar a ordem (ou use as setas)"
                    aria-hidden="true" @mousedown="armed = row.q.id" @mouseup="armed = null"><i class="pi pi-bars" /></span>
              <input v-if="row.q.type === 'heading'" class="fb-inline fb-inline--label jf__h2 fb__h2"
                     :class="{ 'fb-inline--bad': issueOf(row.q)?.part === 'label' }" :value="row.q.label" :maxlength="MAX_BLOCK.heading"
                     placeholder="Escreva o título" :readonly="disabled" aria-label="Título do bloco" @keydown.enter.prevent
                     @input="update(row.i, { label: ($event.target as HTMLInputElement).value })" />
              <textarea v-else-if="row.q.type === 'paragraph'" class="fb-inline fb-inline--text jf__para fb__para"
                        :class="{ 'fb-inline--bad': issueOf(row.q)?.part === 'text' }" :value="row.q.text" rows="2"
                        :maxlength="MAX_BLOCK.paragraph" placeholder="Escreva o texto…" :readonly="disabled" aria-label="Parágrafo"
                        @input="update(row.i, { text: ($event.target as HTMLTextAreaElement).value })" />
              <div v-else-if="row.q.type === 'description'" class="fb__desc">
                <span class="fb__tag"><i class="pi pi-briefcase" /> Descrição da vaga (o mesmo texto de "Sobre a vaga")</span>
                <textarea class="fb-inline jf__para fb__para" :value="about" rows="2" :readonly="disabled" aria-label="Sobre a vaga"
                          placeholder="Atividades, horário, benefícios, requisitos…"
                          @input="setField('description', ($event.target as HTMLTextAreaElement).value)" />
              </div>
              <div v-else-if="row.q.type === 'notice'" class="jf__notice" :class="`jf__notice--${row.q.tone ?? 'info'}`">
                <i :class="toneIcon(row.q.tone)" />
                <textarea class="fb-inline fb-inline--text fb__para" :class="{ 'fb-inline--bad': issueOf(row.q)?.part === 'text' }"
                          :value="row.q.text" rows="1" :maxlength="MAX_BLOCK.notice" placeholder="Escreva o aviso…"
                          :readonly="disabled" aria-label="Aviso"
                          @input="update(row.i, { text: ($event.target as HTMLTextAreaElement).value })" />
              </div>
              <template v-else-if="row.q.type === 'image'">
                <div v-if="row.q.url" class="jf__img" :class="`jf__img--${row.q.size ?? 'md'}`" :style="backgroundOf(row.q.url)">
                  <input v-if="selected === row.q.id || row.q.label" class="fb-inline jf__caption fb__caption" :value="row.q.label"
                         :maxlength="MAX_BLOCK.caption" placeholder="Texto sobre a imagem (opcional)" :readonly="disabled"
                         aria-label="Texto sobre a imagem" @keydown.enter.prevent @click.stop="select(row.q.id)"
                         @input="update(row.i, { label: ($event.target as HTMLInputElement).value })" />
                </div>
                <label v-else-if="!disabled" class="fb__imgpick" :class="{ 'fb__imgpick--bad': issueOf(row.q)?.part === 'image' }"
                       tabindex="0" @click.stop @keydown.enter.prevent="($event.currentTarget as HTMLElement).querySelector('input')?.click()">
                  <input type="file" :accept="IMAGE_ACCEPT" @change="pickImage($event, row.q.id)" />
                  <i :class="uploading === row.q.id ? 'pi pi-spin pi-spinner' : 'pi pi-image'" />
                  <strong>{{ uploading === row.q.id ? "Enviando…" : "Enviar imagem" }}</strong>
                  <small>JPG, PNG ou WEBP, até 8 MB. Ela aparece como fundo do bloco.</small>
                </label>
              </template>
              <small v-if="issueOf(row.q)" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ issueOf(row.q)!.message }}</small>

              <footer v-if="selected === row.q.id" class="fb__bar" @click.stop>
                <span class="fb__kind"><i :class="contentOf(row.q.type)?.icon" /> {{ contentOf(row.q.type)?.label }}</span>
                <span v-if="row.q.type === 'notice'" class="fb__choices" role="radiogroup" aria-label="Cor do aviso">
                  <button v-for="t in NOTICE_TONES" :key="t.value" type="button" class="fb__tone" :class="`fb__tone--${t.value}`"
                          :aria-pressed="(row.q.tone ?? 'info') === t.value" :title="t.label"
                          @click="update(row.i, { tone: t.value })"><i :class="t.icon" /></button>
                </span>
                <span v-if="row.q.type === 'image' && row.q.url" class="fb__choices" aria-label="Altura da imagem">
                  <button v-for="z in IMAGE_SIZES" :key="z.value" type="button" class="fb__size"
                          :aria-pressed="(row.q.size ?? 'md') === z.value" @click="update(row.i, { size: z.value })">{{ z.label }}</button>
                  <label class="fb__size" tabindex="0"
                         @keydown.enter.prevent="($event.currentTarget as HTMLElement).querySelector('input')?.click()">
                    <input type="file" :accept="IMAGE_ACCEPT" @change="pickImage($event, row.q.id)" />
                    <i :class="uploading === row.q.id ? 'pi pi-spin pi-spinner' : 'pi pi-refresh'" /> Trocar</label>
                </span>
                <span class="fb__tools">
                  <Button icon="pi pi-arrow-up" text rounded size="small" severity="secondary" aria-label="Subir" title="Subir"
                          :disabled="row.i === 0" @click="step(row.i, -1)" />
                  <Button icon="pi pi-arrow-down" text rounded size="small" severity="secondary" aria-label="Descer" title="Descer"
                          :disabled="row.i === model.length - 1" @click="step(row.i, 1)" />
                  <Button v-if="row.q.type !== 'description'" icon="pi pi-copy" text rounded size="small" severity="secondary"
                          aria-label="Duplicar" title="Duplicar" :disabled="blocksFull" @click="duplicate(row.i)" />
                  <Button icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir bloco"
                          title="Excluir" @click="remove(row.i)" />
                </span>
              </footer>
            </section>

            <!-- Pergunta. -->
            <section v-else class="jf__block fb__q" :data-q="row.q.id"
                     :class="{ 'fb__q--on': selected === row.q.id, 'fb__q--moving': moving === row.i,
                               'fb__q--bad': row.i === badQuestion || issueOf(row.q) }"
                     :draggable="armed === row.q.id" @dragstart="dragMove(row.i, $event)" @dragend="endDrag"
                     @dragover="overQuestion(row.i, $event)" @click="select(row.q.id)">
              <span v-if="!disabled" class="fb__handle" title="Arraste para mudar a ordem (ou use as setas da pergunta)"
                    aria-hidden="true" @mousedown="armed = row.q.id" @mouseup="armed = null"><i class="pi pi-bars" /></span>
              <div class="jf__q">
                <span class="fb__title">
                  <input class="fb-inline fb-inline--label" :class="{ 'fb-inline--bad': issueOf(row.q)?.part === 'label' }"
                         :value="row.q.label" maxlength="200" placeholder="Escreva a pergunta" :readonly="disabled" aria-label="Pergunta"
                         :aria-invalid="issueOf(row.q)?.part === 'label' || undefined" @keydown.enter.prevent
                         @input="update(row.i, { label: ($event.target as HTMLInputElement).value })" />
                  <b v-if="row.q.required">*</b>
                </span>
                <small v-if="issueOf(row.q)?.part === 'label'" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ issueOf(row.q)!.message }}</small>
                <input v-if="selected === row.q.id || row.q.help" class="fb-inline fb-inline--help jf__help" :value="row.q.help ?? ''"
                       maxlength="300" placeholder="Explicação (opcional)" :readonly="disabled" aria-label="Explicação"
                       @keydown.enter.prevent @input="update(row.i, { help: ($event.target as HTMLInputElement).value })" />

                <!-- A resposta, como o candidato vê (só para mostrar). -->
                <Textarea v-if="row.q.type === 'long_text'" rows="3" disabled fluid :placeholder="placeholderOf(row.q)" />
                <InputText v-else-if="['short_text', 'email', 'phone', 'number'].includes(row.q.type)" disabled fluid
                           :placeholder="placeholderOf(row.q)" />
                <label v-if="selected === row.q.id && TYPED.includes(row.q.type)" class="fb__ph" @click.stop>
                  <i class="pi pi-pencil" /> Texto de exemplo dentro do campo:
                  <input class="fb-inline" :value="row.q.placeholder ?? ''" maxlength="120"
                         :placeholder="placeholderOf({ ...row.q, placeholder: '' })" aria-label="Texto de exemplo" @keydown.enter.prevent
                         @input="update(row.i, { placeholder: ($event.target as HTMLInputElement).value })" />
                </label>
                <input v-else-if="row.q.type === 'date'" class="jf__date" type="date" disabled />
                <div v-else-if="row.q.type === 'select' || row.q.type === 'checkboxes'" class="jf__options">
                  <div v-for="(o, k) in row.q.options ?? []" :key="k" class="jf__option">
                    <RadioButton v-if="row.q.type === 'select'" disabled :model-value="null" :value="o" />
                    <Checkbox v-else disabled :model-value="false" binary />
                    <input class="fb-inline" :class="{ 'fb-inline--bad fb__opt-bad': issueOf(row.q)?.part === 'options'
                             && (!o.trim() || (row.q.options ?? []).findIndex((x) => x.trim().toLowerCase() === o.trim().toLowerCase()) !== k) }"
                           :value="o" maxlength="120" :readonly="disabled" aria-label="Opção" placeholder="Escreva a opção"
                           @keydown.enter.prevent="disabled || addOption(row.i)"
                           @input="setOption(row.i, k, ($event.target as HTMLInputElement).value)" />
                    <button v-if="selected === row.q.id && (row.q.options?.length ?? 0) > 1" type="button" class="fb__x"
                            aria-label="Tirar opção" @click.stop="removeOption(row.i, k)"><i class="pi pi-times" /></button>
                  </div>
                  <button v-if="selected === row.q.id && (row.q.options?.length ?? 0) < LIMITS.options" type="button" class="fb__more"
                          @click.stop="addOption(row.i)">
                    <i class="pi pi-plus" /> Adicionar opção
                  </button>
                  <small v-if="issueOf(row.q)?.part === 'options'" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ issueOf(row.q)!.message }}</small>
                </div>
                <div v-else-if="row.q.type === 'file'" class="jf__file">
                  <span class="jf__upload"><i class="pi pi-paperclip" /> Escolher arquivo</span>
                  <small class="jf__help">{{ formatsOf(row.q) }}</small>
                  <div v-if="selected === row.q.id || issueOf(row.q)?.part === 'accept'" class="fb__formats"
                       :class="{ 'fb__formats--bad': issueOf(row.q)?.part === 'accept' }">
                    <span>Formatos aceitos:</span>
                    <label v-for="f in SAFE_FORMATS" :key="f.value" class="fb__format">
                      <Checkbox :model-value="(row.q.accept ?? []).includes(f.value)" binary
                                @update:model-value="toggleFormat(row.i, f.value, Boolean($event))" /> {{ f.label }}
                    </label>
                    <small v-if="issueOf(row.q)?.part === 'accept'" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ issueOf(row.q)!.message }}</small>
                  </div>
                </div>
              </div>

              <!-- Barra da pergunta aberta. -->
              <footer v-if="selected === row.q.id" class="fb__bar" @click.stop>
                <Select :model-value="row.q.type" :options="QUESTION_TYPES" option-label="label" option-value="value" size="small"
                        class="fb__type" aria-label="Tipo de resposta" @update:model-value="setType(row.i, $event)">
                  <template #value="{ value }"><i :class="typeOf(value)?.icon" class="fb__opt-icon" /> {{ typeOf(value)?.label }}</template>
                  <template #option="{ option }"><i :class="option.icon" class="fb__opt-icon" /> {{ option.label }}</template>
                </Select>
                <label class="fb__req">
                  <ToggleSwitch :model-value="Boolean(row.q.required)" @update:model-value="update(row.i, { required: $event })" />
                  Obrigatória
                </label>
                <span class="fb__tools">
                  <Button icon="pi pi-arrow-up" text rounded size="small" severity="secondary" aria-label="Subir" title="Subir"
                          :disabled="row.i === 0" @click="step(row.i, -1)" />
                  <Button icon="pi pi-arrow-down" text rounded size="small" severity="secondary" aria-label="Descer" title="Descer"
                          :disabled="row.i === model.length - 1" @click="step(row.i, 1)" />
                  <Button icon="pi pi-copy" text rounded size="small" severity="secondary" aria-label="Duplicar" title="Duplicar"
                          :disabled="full" @click="duplicate(row.i)" />
                  <Button icon="pi pi-trash" text rounded size="small" severity="danger" aria-label="Excluir pergunta"
                          title="Excluir" @click="remove(row.i)" />
                </span>
              </footer>
            </section>
          </template>
        </template>
        <div v-if="dropAt === model.length && model.length" class="fb__drop" aria-hidden="true" />

        <div v-if="!model.length && !disabled" class="fb__empty" :class="{ 'fb__empty--over': dropAt !== null }">
          <i class="pi pi-arrow-left" />
          <span>Arraste uma pergunta ou um bloco de conteúdo para cá (ou clique num tipo à esquerda).</span>
        </div>

        <Button label="Enviar candidatura" icon="pi pi-send" size="large" class="jf__send" disabled />
        <p class="jf__muted jf__small jf__center">Seus dados vão só para o RH de {{ session.me?.account?.name ?? "sua empresa" }},
          para este processo seletivo.</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.fb { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 16px; align-items: start; padding: 14px; }
.fb--readonly { grid-template-columns: minmax(0, 1fr); }

/* Paleta */
.fb__palette { position: sticky; top: calc(var(--topbar-h) + 64px); display: flex; flex-direction: column; gap: 6px; }
.fb__palette h3 { margin: 0; font: 600 13.5px/1.3 var(--font-sans); color: var(--text-strong); }
.fb__palette > p { margin: 0 0 4px; font-size: 12px; line-height: 1.45; color: var(--text-muted); }
.fb__tool {
  display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-radius: 9px; cursor: grab; text-align: left;
  border: 1px solid var(--border); background: var(--surface-card); color: var(--text-body); font: 500 13px var(--font-sans);
  transition: border-color var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
}
.fb__tool:hover { border-color: var(--brand); box-shadow: var(--shadow-xs); }
.fb__tool:active { cursor: grabbing; }
.fb__tool--off { opacity: 0.45; cursor: not-allowed; }
.fb__tool > i:first-child { color: var(--text-brand); width: 16px; }
.fb__tool span { flex: 1; }
.fb__tool-add { font-size: 11px; color: var(--text-subtle); }
.fb__safe { display: flex; gap: 6px; margin-top: 6px !important; font-size: 11.5px !important; }

/* Palco: o fundo da página do candidato, com o cartão dele no meio. */
.fb__stage { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 14px 10px 18px; border-radius: 12px;
             background: var(--surface-ground); border: 1px dashed var(--border); min-width: 0; }
.fb__stage-label { align-self: flex-start; display: inline-flex; gap: 6px; align-items: center; font-size: 12px; font-weight: 600;
                   color: var(--text-muted); }
.fb__card { position: relative; }
.fb__empty-text { color: var(--text-subtle) !important; font-style: italic; }
.fb__fixed { position: relative; opacity: 0.85; }
.fb__lock { position: absolute; top: 8px; right: 10px; display: inline-flex; gap: 4px; align-items: center; font-size: 11px;
            font-weight: 600; color: var(--text-muted); }

/* Pergunta: igual à do candidato; aberta, ganha borda e a barra de ferramentas. */
.fb__q { position: relative; padding-left: 30px; cursor: pointer; transition: border-color var(--dur-fast) ease, box-shadow var(--dur-fast) ease; }
.fb__q:hover { border-color: color-mix(in srgb, var(--brand) 45%, var(--border)); }
.fb__q--on { cursor: default; border-color: var(--brand); box-shadow: 0 0 0 3px color-mix(in srgb, var(--brand) 14%, transparent); }
.fb__q--moving { opacity: 0.45; }
.fb__q--bad { border-color: var(--danger); }
.fb--readonly .fb__q { padding-left: 14px; cursor: default; }
.fb__handle { position: absolute; left: 4px; top: 12px; width: 22px; height: 28px; border: 0; border-radius: 6px; background: none;
              color: var(--text-subtle); cursor: grab; display: grid; place-items: center; }
.fb__handle:hover { background: var(--surface-sunken); color: var(--text-strong); }
.fb__handle:active { cursor: grabbing; }
.fb__title { display: flex; gap: 4px; align-items: baseline; }

/* Texto editável no lugar: parece o texto da página até passar o mouse ou clicar. */
.fb-inline { flex: 1; min-width: 0; padding: 2px 4px; margin: -2px -4px; border: 1px solid transparent; border-radius: 6px;
             background: transparent; color: inherit; font: inherit; outline: none; }
.fb-inline:hover:not([readonly]) { border-color: var(--border); }
.fb-inline:focus { border-color: var(--brand); background: var(--surface-card); }
.fb-inline::placeholder { color: var(--text-subtle); font-style: italic; }
.fb-inline--label { font-weight: 600; font-size: 14px; color: var(--text-strong); }
.fb-inline--help { display: block; width: 100%; }
.fb-inline--bad { border-color: var(--danger) !important; background: var(--danger-subtle); }
.fb__ph { display: flex; gap: 6px; align-items: center; font-size: 12px; font-weight: 400; color: var(--text-muted); }
.fb__ph .fb-inline { font-size: 12.5px; }
.fb__formats--bad { padding: 6px 8px; border-radius: 8px; border: 1px solid var(--danger); }
.fb__x, .fb__more { border: 0; background: none; cursor: pointer; color: var(--text-muted); font: inherit; }
.fb__x:hover { color: var(--danger-text); }
.fb__more { align-self: flex-start; display: inline-flex; gap: 6px; align-items: center; padding: 2px 0; font-size: 13px;
            color: var(--text-brand); font-weight: 600; }
.fb__formats { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; font-size: 12.5px; padding-top: 4px; }
.fb__formats > span { width: 100%; color: var(--text-muted); }
.fb__format { display: inline-flex; gap: 6px; align-items: center; cursor: pointer; }
.fb__bar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
           border-top: 1px solid var(--border-subtle); padding-top: 8px; font-weight: 400; }
.fb__type { min-width: 180px; }
.fb__opt-icon { margin-right: 6px; color: var(--text-muted); }
.fb__req { display: inline-flex; gap: 8px; align-items: center; font-size: 13px; cursor: pointer; }
.fb__tools { display: inline-flex; gap: 2px; margin-left: auto; }

/* Onde a pergunta arrastada vai entrar. */
.fb__drop { height: 4px; margin: -9px 6px; border-radius: 4px; background: var(--brand);
            box-shadow: 0 0 0 3px color-mix(in srgb, var(--brand) 20%, transparent); }
.fb__empty { display: flex; gap: 10px; align-items: center; justify-content: center; padding: 26px 14px; border-radius: 12px;
             border: 2px dashed var(--border); color: var(--text-muted); font-size: 13.5px; text-align: center; }
.fb__empty--over { border-color: var(--brand); color: var(--text-brand); background: var(--brand-subtle); }

/* Paleta: grupo de conteúdo */
.fb__group { margin-top: 12px !important; }
.fb__tool--content > i:first-child { color: var(--text-muted); }

/* Topo editável */
.fb__h1 { font: 800 24px/1.25 var(--font-sans); color: var(--text-strong); }
.fb__sub { font-size: 15px; }
.fb__herobar { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; padding: 8px 10px; margin-top: -4px;
               border-radius: 10px; background: var(--surface-sunken); font-size: 13px; }
.fb__herobtn { display: inline-flex; gap: 6px; align-items: center; padding: 4px 8px; border: 0; border-radius: 6px;
               background: transparent; color: var(--text-brand); cursor: pointer; font: 600 13px var(--font-sans); }
.fb__herobtn:hover, .fb__herobtn:focus-visible { background: var(--surface-card); outline: none; }
.fb__herobtn input, .fb__imgpick input, .fb__size input { display: none; }
.fb__herobtn--busy { pointer-events: none; opacity: 0.7; }

/* Texto longo editável no lugar (parágrafo, aviso, "Sobre a vaga"): cresce com o texto. */
.fb__para { display: block; width: 100%; margin: 0; resize: none; field-sizing: content; min-height: 1.6em; line-height: 1.6;
            font-size: 14.5px; white-space: pre-wrap; }
.jf__notice .fb__para { color: inherit; font-size: 14px; line-height: 1.5; }
.jf__notice .fb-inline:focus { background: color-mix(in srgb, var(--surface-card) 70%, transparent); }
.fb__h2 { display: block; width: 100%; }

/* Bloco de conteúdo: sem caixa (como o candidato vê); contorno tracejado ao passar o mouse. */
.fb__content { position: relative; display: flex; flex-direction: column; gap: 8px; padding: 8px 10px 8px 30px;
               margin: 0 -10px; border: 1px dashed transparent; border-radius: 12px; cursor: pointer; }
.fb__content:hover { border-color: color-mix(in srgb, var(--brand) 45%, var(--border)); }
.fb__content.fb__q--on { border-style: solid; }
.fb__content .fb__handle { top: 8px; }
.fb--readonly .fb__content { padding-left: 10px; cursor: default; }
.fb__desc { display: flex; flex-direction: column; gap: 4px; }
.fb__tag { display: inline-flex; gap: 6px; align-items: center; font-size: 11.5px; font-weight: 600; color: var(--text-muted); }
.fb__caption { border-color: transparent !important; background: transparent !important; color: #fff; margin: 0; }
.fb__caption::placeholder { color: rgba(255, 255, 255, 0.8); }
.fb__imgpick { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 26px 14px; border-radius: 12px;
               border: 2px dashed var(--border); color: var(--text-brand); cursor: pointer; text-align: center; }
.fb__imgpick:hover, .fb__imgpick:focus-visible { border-color: var(--brand); background: var(--brand-subtle); outline: none; }
.fb__imgpick i { font-size: 22px; }
.fb__imgpick small { color: var(--text-muted); font-size: 12px; }
.fb__imgpick--bad { border-color: var(--danger); }
.fb__kind { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; font-weight: 600; color: var(--text-muted); }
.fb__choices { display: inline-flex; gap: 4px; align-items: center; }
.fb__tone, .fb__size { display: inline-flex; gap: 4px; align-items: center; height: 28px; padding: 0 8px; border-radius: 7px;
                       border: 1px solid var(--border); background: var(--surface-card); color: var(--text-body); cursor: pointer;
                       font: 500 12.5px var(--font-sans); }
.fb__tone { width: 30px; justify-content: center; padding: 0; }
.fb__tone--info { color: var(--info-text); }
.fb__tone--success { color: var(--success-text); }
.fb__tone--warning { color: var(--warning-text); }
.fb__tone--danger { color: var(--danger-text); }
.fb__tone[aria-pressed="true"], .fb__size[aria-pressed="true"] { border-color: var(--brand); box-shadow: 0 0 0 2px var(--brand-subtle); }
.fb__fixed-note { display: flex; gap: 6px; align-items: center; font-size: 12px; color: var(--text-muted); }

@media (max-width: 900px) {
  .fb { grid-template-columns: minmax(0, 1fr); }
  .fb__palette { position: static; flex-direction: row; flex-wrap: wrap; }
  .fb__palette h3, .fb__palette > p { width: 100%; }
  .fb__tool { cursor: pointer; }
}
</style>
