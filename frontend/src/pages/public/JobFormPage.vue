<script setup lang="ts">
/**
 * "Trabalhe conosco": o formulário que o RH montou, aberto pelo link (sem login, pensado para o celular).
 * Topo (capa, logo, título, subtítulo) e os blocos de conteúdo (título, parágrafo, aviso, imagem) vêm do montador.
 * Nome, CPF, e-mail e telefone sempre (antes da primeira pergunta); depois as perguntas. Enviou: vai para a página de
 * confirmação (`/vaga/<token>/enviada`), sem voltar ao formulário. Arquivo só nos formatos que a pergunta aceita (documento ou
 * imagem comuns) e até o tamanho máximo — o servidor confere de novo o conteúdo de cada arquivo.
 *
 * Erros: cada campo é conferido ao sair dele (e de novo a cada mudança, depois que errou: o aviso some ao corrigir).
 * No "Enviar", tudo é conferido; a página rola até o primeiro erro e põe o cursor nele. O erro que volta do servidor
 * ({"email": ..., "answers": {"<id>": ...}}) cai no mesmo campo.
 */
import { useQuery } from "@tanstack/vue-query";
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import InputText from "primevue/inputtext";
import RadioButton from "primevue/radiobutton";
import Textarea from "primevue/textarea";
import { computed, nextTick, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { toApiError } from "@/api/errors";
import { hrApi, type Question } from "@/api/hr";
import JobFormBlock from "@/components/hr/JobFormBlock.vue";
import JobFormHero from "@/components/hr/JobFormHero.vue";
import PhoneInput from "@/components/hr/PhoneInput.vue";
import { date } from "@/utils/format";
import {
  answerProblem, cpfProblem, emailProblem, formatCpf, formatPhone, isBlock, MAX_TEXT, nameProblem, phoneProblem,
  placeholderOf,
} from "@/utils/jobForm";

import "@/components/hr/jobform.css";

const route = useRoute();
const router = useRouter();
const token = String(route.params.token);
const query = useQuery({ queryKey: ["public-job-form", token], queryFn: () => hrApi.publicForm(token), retry: false });
const form = computed(() => query.data.value);
const failure = computed(() => (query.isError.value ? toApiError(query.error.value) : null));
const items = computed(() => form.value?.questions ?? []);
/** Só as perguntas (os blocos não têm resposta). */
const asked = computed(() => items.value.filter((q) => !isBlock(q)));
/** Os dados pessoais entram antes da primeira pergunta: os blocos do começo (apresentação) ficam acima deles. */
const lead = computed(() => {
  const first = items.value.findIndex((q) => !isBlock(q));
  return first < 0 ? items.value.length : first;
});
/** A página na ordem: os blocos do começo, os dados pessoais (`who`) e o resto. */
type Row = { kind: "who" } | { kind: "item"; q: Question };
const rows = computed<Row[]>(() => {
  const list: Row[] = items.value.map((q) => ({ kind: "item", q }));
  list.splice(lead.value, 0, { kind: "who" });
  return list;
});
const hasDescriptionBlock = computed(() => items.value.some((q) => q.type === "description"));
const FIXED = ["name", "cpf", "email", "phone"];

const who = reactive({ name: "", cpf: "", email: "", phone: "", website: "" });
const answers = reactive<Record<string, string | string[]>>({});
const files = reactive<Record<string, File>>({});
const sending = ref(false);
const error = ref("");  // erro geral (formulário fechado, arquivos juntos grandes demais, já se candidatou)
const errors = reactive<Record<string, string>>({});  // por campo: "name", "email", "phone" ou o id da pergunta
const touched = reactive<Record<string, boolean>>({});

const text = (q: Question) => String(answers[q.id] ?? "");
const checked = (q: Question) => (Array.isArray(answers[q.id]) ? (answers[q.id] as string[]) : []);
const acceptOf = (q: Question) => (q.accept ?? []).join(",");
const formatsOf = (q: Question) => (q.accept ?? []).map((a) => a.replace(".", "").toUpperCase()).join(", ");
const errorId = (key: string) => `jf-err-${key}`;

function problemOf(key: string): string | null {
  if (key === "name") return nameProblem(who.name);
  if (key === "cpf") return cpfProblem(who.cpf);
  if (key === "email") return emailProblem(who.email);
  if (key === "phone") return phoneProblem(who.phone);
  const q = asked.value.find((item) => item.id === key);
  return q ? answerProblem(q, answers[q.id], files[q.id], form.value?.max_file_mb) : null;
}
/** Confere um campo: ao sair dele, ou a cada mudança depois que ele já mostrou erro. */
function check(key: string, force = false) {
  if (!force && !touched[key] && !errors[key]) return;
  touched[key] = true;
  const problem = problemOf(key);
  if (problem) errors[key] = problem;
  else delete errors[key];
}
const leave = (key: string) => check(key, true);
function setAnswer(q: Question, value: string | string[]) {
  answers[q.id] = value;
  check(q.id);
}

function pick(q: Question, event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  files[q.id] = file;
  check(q.id, true);
  if (errors[q.id]) delete files[q.id];  // arquivo recusado não fica escolhido
}
function unpick(q: Question) {
  delete files[q.id];
  if (touched[q.id]) check(q.id, true);
}

/** Leva até o campo (rola e põe o cursor nele): o primeiro com erro, na ordem da página. */
async function focusFirst() {
  await nextTick();
  const order = [...FIXED, ...asked.value.map((q) => q.id)];
  const key = order.find((k) => errors[k]);
  if (!key) return;
  const box = document.querySelector<HTMLElement>(`[data-field="${key}"]`);
  box?.scrollIntoView({ behavior: "smooth", block: "center" });
  box?.querySelector<HTMLElement>("input:not([type=hidden]):not([disabled]), textarea, label.jf__upload")?.focus({ preventScroll: true });
}

function validateAll(): boolean {
  for (const key of [...FIXED, ...asked.value.map((q) => q.id)]) check(key, true);
  if (Object.keys(errors).length) return false;
  const total = Object.values(files).reduce((sum, file) => sum + file.size, 0);
  const limit = form.value?.max_total_mb ?? 0;
  if (limit && total > limit * 1024 * 1024) {
    error.value = `Os arquivos juntos passam de ${limit} MB. Envie arquivos menores (PDF costuma ser o menor).`;
    return false;
  }
  return true;
}
const errorCount = computed(() => Object.keys(errors).length);

async function send() {
  error.value = "";
  if (!validateAll()) return void focusFirst();
  sending.value = true;
  try {
    const phones = Object.fromEntries(asked.value.filter((q) => q.type === "phone" && text(q))
      .map((q) => [q.id, formatPhone(text(q))]));
    await hrApi.apply(token, { ...who, phone: formatPhone(who.phone), answers: { ...answers, ...phones } }, { ...files });
    // A confirmação fica numa página própria: "voltar" no navegador não reabre o formulário preenchido.
    await router.replace(`/vaga/${token}/enviada`);
  } catch (failure) {
    const api = toApiError(failure);
    // O servidor devolve o motivo de cada campo: "email", "answers.<id>"...
    const fields = Object.entries(api.fields).filter(([key]) => key !== "detail" && key !== "non_field_errors");
    for (const [key, message] of fields) errors[key.replace(/^answers\./, "")] = message;
    if (fields.length) void focusFirst();
    else error.value = api.message;
  } finally {
    sending.value = false;
  }
}
</script>

<template>
  <main class="jf">
    <div class="jf__card">
      <JobFormHero :title="form?.title ?? 'Trabalhe conosco'" :subtitle="form?.subtitle" :cover-url="form?.cover_url"
                   :logo-url="form?.logo_url">
        <div v-if="form?.open && form.closes_at" class="jf__chips">
          <span class="jf__chip"><i class="pi pi-calendar" /> Inscrições até {{ date(form.closes_at) }}</span>
        </div>
      </JobFormHero>

      <p v-if="query.isPending.value" class="jf__muted">Carregando…</p>
      <div v-else-if="failure" class="jf__state">
        <i class="pi pi-link" />
        <h2>Formulário indisponível</h2>
        <p>{{ failure.message }}</p>
      </div>
      <div v-else-if="form && !form.open" class="jf__state">
        <i class="pi pi-clock" />
        <h2>Inscrições encerradas</h2>
        <p>Este formulário não está recebendo candidaturas no momento.</p>
      </div>
      <template v-else-if="form">
        <p v-if="form.description && !hasDescriptionBlock" class="jf__about">{{ form.description }}</p>

        <template v-for="row in rows" :key="row.kind === 'who' ? '__who' : row.q.id">
          <section v-if="row.kind === 'who'" class="jf__block">
            <div class="jf__q" :class="{ 'jf__q--bad': errors.name }" data-field="name">
              <label for="jf-name">Nome completo <b>*</b></label>
              <InputText id="jf-name" v-model="who.name" maxlength="160" autocomplete="name" placeholder="Ex.: Maria da Silva Souza"
                         :invalid="!!errors.name" :aria-invalid="!!errors.name || undefined" :aria-describedby="errorId('name')"
                         fluid @blur="leave('name')" @update:model-value="check('name')" />
              <small v-if="errors.name" :id="errorId('name')" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ errors.name }}</small>
            </div>
            <div class="jf__q" :class="{ 'jf__q--bad': errors.cpf }" data-field="cpf">
              <label for="jf-cpf">CPF <b>*</b></label>
              <InputText id="jf-cpf" :model-value="who.cpf" inputmode="numeric" maxlength="14" autocomplete="off"
                         placeholder="000.000.000-00" :invalid="!!errors.cpf" :aria-invalid="!!errors.cpf || undefined"
                         :aria-describedby="errorId('cpf')" fluid @blur="leave('cpf')"
                         @update:model-value="who.cpf = formatCpf($event); check('cpf')" />
              <small v-if="errors.cpf" :id="errorId('cpf')" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ errors.cpf }}</small>
            </div>
            <div class="jf__q" :class="{ 'jf__q--bad': errors.email }" data-field="email">
              <label for="jf-email">E-mail <b>*</b></label>
              <InputText id="jf-email" v-model.trim="who.email" type="email" inputmode="email" maxlength="254" autocomplete="email"
                         placeholder="nome@email.com" :invalid="!!errors.email" :aria-invalid="!!errors.email || undefined"
                         :aria-describedby="errorId('email')" fluid @blur="leave('email')" @update:model-value="check('email')" />
              <small v-if="errors.email" :id="errorId('email')" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ errors.email }}</small>
            </div>
            <div class="jf__q" :class="{ 'jf__q--bad': errors.phone }" data-field="phone">
              <label for="jf-phone">Telefone (com DDD) <b>*</b></label>
              <PhoneInput id="jf-phone" v-model="who.phone" :invalid="!!errors.phone" :describedby="errorId('phone')"
                          @blur="leave('phone')" @update:model-value="check('phone')" />
              <small v-if="errors.phone" :id="errorId('phone')" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ errors.phone }}</small>
            </div>
            <!-- Isca contra robô: escondida de quem usa a página. -->
            <input v-model="who.website" class="jf__trap" type="text" tabindex="-1" autocomplete="off" aria-hidden="true" />
          </section>

          <JobFormBlock v-else-if="isBlock(row.q)" :block="row.q" :description="form.description" />
          <section v-else class="jf__block">
            <div class="jf__q" :class="{ 'jf__q--bad': errors[row.q.id] }" :data-field="row.q.id">
              <label :for="`jf-${row.q.id}`">{{ row.q.label }} <b v-if="row.q.required">*</b></label>
              <small v-if="row.q.help" class="jf__help">{{ row.q.help }}</small>
              <template v-if="row.q.type === 'long_text'">
                <Textarea :id="`jf-${row.q.id}`" :model-value="text(row.q)" rows="4" auto-resize :maxlength="MAX_TEXT.long_text" fluid
                          :placeholder="placeholderOf(row.q)" :invalid="!!errors[row.q.id]" :aria-describedby="errorId(row.q.id)"
                          @update:model-value="setAnswer(row.q, $event ?? '')" @blur="leave(row.q.id)" />
                <small class="jf__count">{{ text(row.q).length }} / {{ MAX_TEXT.long_text }}</small>
              </template>
              <PhoneInput v-else-if="row.q.type === 'phone'" :id="`jf-${row.q.id}`" :model-value="text(row.q)" :placeholder="placeholderOf(row.q)"
                          :invalid="!!errors[row.q.id]" :describedby="errorId(row.q.id)"
                          @update:model-value="setAnswer(row.q, $event ?? '')" @blur="leave(row.q.id)" />
              <InputText v-else-if="['short_text', 'email', 'number'].includes(row.q.type)" :id="`jf-${row.q.id}`" :model-value="text(row.q)" fluid
                         :type="row.q.type === 'email' ? 'email' : 'text'"
                         :inputmode="row.q.type === 'number' ? 'decimal' : row.q.type === 'email' ? 'email' : undefined"
                         :maxlength="MAX_TEXT[row.q.type]" :placeholder="placeholderOf(row.q)" :invalid="!!errors[row.q.id]"
                         :aria-invalid="!!errors[row.q.id] || undefined" :aria-describedby="errorId(row.q.id)"
                         @update:model-value="setAnswer(row.q, row.q.type === 'number' ? String($event ?? '').replace(/[^\d,.-]/g, '') : $event ?? '')"
                         @blur="leave(row.q.id)" />
              <input v-else-if="row.q.type === 'date'" :id="`jf-${row.q.id}`" class="jf__date" :class="{ 'jf__date--bad': errors[row.q.id] }"
                     type="date" min="1900-01-01" max="2100-12-31" :value="text(row.q)" :aria-describedby="errorId(row.q.id)"
                     @input="setAnswer(row.q, ($event.target as HTMLInputElement).value)" @blur="leave(row.q.id)" />
              <div v-else-if="row.q.type === 'select'" class="jf__options" role="radiogroup">
                <label v-for="o in row.q.options" :key="o" class="jf__option">
                  <RadioButton :model-value="text(row.q)" :value="o" :name="row.q.id" :invalid="!!errors[row.q.id]"
                               @update:model-value="setAnswer(row.q, o); leave(row.q.id)" /> {{ o }}
                </label>
              </div>
              <div v-else-if="row.q.type === 'checkboxes'" class="jf__options">
                <label v-for="o in row.q.options" :key="o" class="jf__option">
                  <Checkbox :model-value="checked(row.q)" :value="o" :invalid="!!errors[row.q.id]"
                            @update:model-value="setAnswer(row.q, $event); leave(row.q.id)" /> {{ o }}
                </label>
              </div>
              <div v-else-if="row.q.type === 'file'" class="jf__file">
                <label class="jf__upload" :class="{ 'jf__upload--bad': errors[row.q.id] }" tabindex="0"
                       @keydown.enter.prevent="($event.currentTarget as HTMLElement).querySelector('input')?.click()">
                  <input :id="`jf-${row.q.id}`" type="file" :accept="acceptOf(row.q)" @change="pick(row.q, $event)" />
                  <i class="pi pi-paperclip" /> {{ files[row.q.id] ? "Trocar arquivo" : "Escolher arquivo" }}
                </label>
                <span v-if="files[row.q.id]" class="jf__chosen"><i class="pi pi-file" /> {{ files[row.q.id]!.name }}
                  <button type="button" aria-label="Tirar arquivo" @click="unpick(row.q)"><i class="pi pi-times" /></button></span>
                <small class="jf__help">{{ formatsOf(row.q) }} · até {{ form.max_file_mb }} MB</small>
              </div>
              <small v-if="errors[row.q.id]" :id="errorId(row.q.id)" class="jf__err"><i class="pi pi-exclamation-circle" /> {{ errors[row.q.id] }}</small>
            </div>
          </section>
        </template>
        <p v-if="errorCount" class="jf__error" role="alert">
          <i class="pi pi-exclamation-circle" />
          {{ errorCount === 1 ? "1 campo precisa de atenção (marcado em vermelho)." : `${errorCount} campos precisam de atenção (marcados em vermelho).` }}
        </p>
        <p v-if="error" class="jf__error" role="alert"><i class="pi pi-exclamation-circle" /> {{ error }}</p>
        <Button label="Enviar candidatura" icon="pi pi-send" size="large" class="jf__send" :loading="sending" @click="send" />
        <p class="jf__muted jf__small jf__center">Seus dados vão só para o RH de {{ form.company }}, para este processo seletivo.</p>
      </template>
    </div>
    <p class="jf__foot">Starrp</p>
  </main>
</template>
