<script setup lang="ts">
/**
 * Formulário de QUALQUER cadastro: criar, ver/editar e excluir.
 *
 * No topo, o título e as ações do registro; embaixo, o rodapé de salvar preso na tela (os dois em todas as abas).
 * Entre eles, as abas: cada
 * seção do cadastro é uma aba (acha e edita logo o que quer), depois as consultas do registro (`views`,
 * páginas próprias) e, em registro salvo, Histórico, Documentos e Compartilhamento. Aba com campo errado
 * ganha um ponto vermelho, e salvar com erro abre a primeira delas.
 * Campos numa grade de 6 colunas usando a largura toda. Atalhos: Ctrl+S salva, Ctrl+Enter "salva e cria
 * outro", Esc volta para a lista.
 */
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import Message from "primevue/message";
import Select from "primevue/select";
import Skeleton from "primevue/skeleton";
import { useConfirm } from "primevue/useconfirm";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, type RouteLocationNormalized, useRoute, useRouter } from "vue-router";

import { resourceApi } from "@/api/resource";
import EmbeddedList from "@/components/resource/EmbeddedList.vue";
import FormField from "@/components/resource/FormField.vue";
import { useNotify } from "@/composables/useNotify";
import { useResourceForm } from "@/composables/useResourceForm";
import { findResource } from "@/resources";
import FormActions from "@/components/resource/FormActions.vue";
import RecordView from "@/components/resource/RecordView.vue";
import RecordDocuments from "@/components/resource/RecordDocuments.vue";
import RecordSharing from "@/components/resource/RecordSharing.vue";
import RecordTags from "@/components/resource/RecordTags.vue";
import HistoryFeed from "@/components/view/HistoryFeed.vue";
import { type DetailView, type FieldDef, newLabel, type ResourceDef } from "@/resources/types";
import { ALL_STORES, useSession } from "@/stores/session";
import { type Draft, loadDraft, removeDraft, saveDraft } from "@/utils/drafts";
import { dateTime } from "@/utils/format";
import { unshownErrors, validate } from "@/utils/validation";

const route = useRoute();
const router = useRouter();
const session = useSession();
const notify = useNotify();
const confirm = useConfirm();

const resource = computed(() => findResource(String(route.params.resource)) as ResourceDef);
const id = computed(() => (route.params.id === "novo" ? null : String(route.params.id)));
const { values, errors, loading, saving, isNew, load, save, check, setErrors } = useResourceForm(resource, id);
const writeAudience = computed(() => !resource.value.accountAdminOnlyWrite || Boolean(
  session.me?.is_account_admin || session.me?.is_superuser));
const canCreate = computed(() => writeAudience.value && session.can(`${resource.value.permission}.create`));
const canUpdate = computed(() => writeAudience.value && session.can(`${resource.value.permission}.update`));
const canDelete = computed(() => writeAudience.value && session.can(`${resource.value.permission}.delete`));
const canWrite = computed(() => !resource.value.readOnly && (isNew.value ? canCreate.value : canUpdate.value)
  && (isNew.value || resource.value.editable !== false) && !resource.value.lockedWhen?.(values.value));
/** Sem edição (confirmado, só leitura, sem permissão): página de leitura em vez de campos desabilitados. */
const viewing = computed(() => !isNew.value && !canWrite.value);
/** Criação em etapas (`resource.wizard`): só no registro novo; na edição são as abas de sempre. */
const wizardMode = computed(() => Boolean(resource.value.wizard) && isNew.value && canWrite.value);
const badges = computed(() => (loading.value || isNew.value ? []
  : (resource.value.display?.badges?.(values.value) ?? []).filter((b) => !!b)));
const snapshot = ref("");
const dirty = computed(() => canWrite.value && !loading.value && JSON.stringify(values.value) !== snapshot.value);
const errorCount = computed(() => Object.keys(errors.value).length);

/*
 * Rascunho: sair com alterações pergunta o que fazer — continuar editando,
 * descartar ou GUARDAR RASCUNHO (fica neste navegador para terminar depois).
 * Fechar/recarregar a aba no meio da edição guarda o rascunho sozinho.
 * Voltando ao registro, o aviso oferece "Continuar de onde parei".
 */
const draftScope = computed(() => `${session.me?.account?.id ?? "-"}:${session.me?.id ?? "-"}`);
const draftRecord = computed(() => id.value ?? "novo");
const draft = ref<Draft | null>(null);
const leaveTo = ref<string | null>(null);
let leaving = false;
let draftTimer: ReturnType<typeof setTimeout> | undefined;
function keepDraft() {
  // Senha e segredo nunca ficam no navegador (R2-18): o rascunho sobrevive ao logout.
  const secret = new Set(resource.value.fields.filter((f) => f.type === "password").map((f) => f.name));
  const kept = Object.fromEntries(Object.entries(values.value).filter(([name]) => !secret.has(name)
    && !/(password|senha|token|secret)/i.test(name)));
  // `__tab`: a aba (ou etapa) onde a pessoa estava — "Continuar de onde parei" volta para ela.
  saveDraft(draftScope.value, resource.value.name, draftRecord.value, { ...kept, __tab: activeTab.value }, title.value);
}
function dropDraft() {
  removeDraft(draftScope.value, resource.value.name, draftRecord.value);
  draft.value = null;
}
/** Volta para onde a pessoa ia, sem perguntar de novo. */
function go() {
  const to = leaveTo.value ?? listPath.value;
  leaveTo.value = null;
  leaving = true;
  void router.push(to).finally(() => (leaving = false));
}
function leaveKeepingDraft() {
  keepDraft();
  notify.success("Rascunho guardado: abra o cadastro de novo para continuar");
  go();
}
function leaveDiscarding() {
  dropDraft();
  go();
}
function restoreDraft() {
  if (!draft.value) return;
  const { __tab: savedTab, ...restored } = draft.value.values;
  values.value = { ...values.value, ...restored };
  if (typeof savedTab === "string") {
    tab.value = savedTab;
    reached.value = Math.max(reached.value, sectionTabs.value.findIndex((t) => t.key === savedTab));
  }
  draft.value = null;
  notify.success("Rascunho recuperado: revise e salve");
}
/** Sair (ou trocar de registro) com alterações abre o diálogo em vez de sair direto. */
function guard(to: RouteLocationNormalized) {
  if (leaving || !dirty.value) return true;
  leaveTo.value = to.fullPath;
  return false;
}
onBeforeRouteLeave(guard);
onBeforeRouteUpdate(guard);
function onUnload(event: BeforeUnloadEvent) {
  if (!dirty.value) return;
  keepDraft();
  event.preventDefault();
}
const listPath = computed(() => `/cadastros/${resource.value.name}`);
/** Título do registro: nome, descrição, código... ou "Documento 12" para o que só tem número. */
const title = computed(() => {
  if (isNew.value) return newLabel(resource.value);
  const v = values.value;
  const named = v.name ?? v.display_name ?? v.title ?? v.description ?? v.code ?? v.username ?? v.register_name ?? v.variant_name;
  if (named) return String(named);
  const singular = resource.value.singular;
  return v.number ? `${singular[0]!.toUpperCase()}${singular.slice(1)} ${v.number}` : resource.value.title;
});

/** Campos que este usuário pode ter neste registro (sem olhar o `visible`, que muda enquanto ele digita). */
const usable = computed(() => resource.value.fields.filter((field) => !(field.createOnly && !isNew.value)
  && !(field.permission && !session.can(field.permission)) && !(field.module && !session.hasModule(field.module))));
const sections = computed(() => {
  const groups = new Map<string, FieldDef[]>();
  for (const field of usable.value) {
    if (field.visible && !field.visible(values.value)) continue;
    const name = field.section ?? "Dados";
    groups.set(name, [...(groups.get(name) ?? []), field]);
  }
  return [...groups.entries()];
});
/** Tamanho de cada seção contando também os campos escondidos agora: a aba não muda ao marcar/desmarcar uma opção. */
const sectionSize = computed(() => {
  const sizes = new Map<string, number>();
  for (const field of usable.value) sizes.set(field.section ?? "Dados", (sizes.get(field.section ?? "Dados") ?? 0) + 1);
  return sizes;
});
/** Campo que só o suporte edita: sempre (`readOnly`) ou só no registro do sistema (`systemLocked`). */
const locks = (field: FieldDef) => Boolean(field.readOnly || (field.systemLocked && values.value.is_system));
/** Erro de campo que não está na tela: o aviso do topo diz qual é. */
const unshown = computed(() => unshownErrors(resource.value.fields,
  new Set(sections.value.flatMap(([, fields]) => fields.map((f) => f.name))), errors.value));
/** Quantas seções e campos o skeleton desenha: o mesmo formato da tela pronta. */
const skeletonSections = computed(() => {
  const counts = new Map<string, number>();
  resource.value.fields.forEach((f) => counts.set(f.section ?? "Dados", (counts.get(f.section ?? "Dados") ?? 0) + 1));
  return [...counts.values()].slice(0, 4).map((n) => Math.min(n, 6));
});

/** Abas do topo: tudo troca aqui mesmo, sem sair da página. `views`: consultas do registro mostradas na aba. */
type Tab = { key: string; label: string; error?: boolean; views?: DetailView[] };
const tab = ref(typeof route.query.aba === "string" ? route.query.aba : "");
/**
 * Seções em abas. Seção pequena (até SMALL campos: Imagens, Descrição, Ficha técnica...) entra na aba da anterior:
 * aba só com um ou dois campos obrigaria a pessoa a ficar trocando. O nome da aba cita as seções dela (até 3:
 * "Crédito, Endereços e Metacampos"); com mais, fica o da primeira (Identificação, no produto).
 * Seção com `tab` no cadastro vai para a aba com esse nome (ex.: tudo do usuário numa aba só).
 */
const SMALL = 2;
const sectionTab = computed(() => {
  const owner = new Map<string, string>();
  let current = "";
  for (const [name] of sections.value) {
    const fixed = resource.value.sections?.[name]?.tab;
    if (fixed) {
      owner.set(name, fixed);
      continue;
    }
    // Em etapas, cada seção é um passo (sem juntar as pequenas).
    if (!current || wizardMode.value || (sectionSize.value.get(name) ?? 0) > SMALL) current = name;
    owner.set(name, current);
  }
  return owner;
});
const fixedTabs = computed(() => new Set(Object.values(resource.value.sections ?? {}).map((s) => s.tab).filter(Boolean)));
const sectionTabs = computed<Tab[]>(() => {
  if (viewing.value) return [{ key: "dados", label: "Dados" }];
  const tabs = new Map<string, Tab & { names: string[] }>();
  for (const [name, fields] of sections.value) {
    const head = sectionTab.value.get(name)!;
    const tab = tabs.get(head) ?? { key: `s:${head}`, label: head, error: false, names: [] };
    tab.error ||= fields.some((f) => errors.value[f.name]);
    tab.names.push(name);
    tabs.set(head, tab);
  }
  return [...tabs.values()].map(({ names, ...tab }) => ({
    ...tab, label: fixedTabs.value.has(tab.label) ? tab.label : names.length > 3 ? names[0]! : names.length === 1 ? names[0]!
      : `${names.slice(0, -1).join(", ")} e ${names[names.length - 1]}`,
  }));
});
/** Aba com mais de uma seção: cada uma mostra o título dela. */
const titled = (name: string) => [...sectionTab.value.values()].filter((head) => head === sectionTab.value.get(name)).length > 1;
/**
 * Consultas do registro (estoque do produto, vendas do cliente...) viram abas também. Com o mesmo nome de uma
 * aba de seções ("Estoque" e "Estoque"), entram NELA, abaixo dos campos: uma aba só, sem nome repetido.
 */
const views = computed(() => (isNew.value ? [] : (resource.value.views ?? [])
  .filter((v) => session.can(v.permission) && session.hasModule(v.module))));
const sameName = (a: string, b: string) => a.localeCompare(b, "pt-BR", { sensitivity: "base" }) === 0;
const tabs = computed<Tab[]>(() => {
  const own = sectionTabs.value.map((t) => ({ ...t, views: [] as DetailView[] }));
  const extra: Tab[] = [];
  for (const view of views.value) {
    const host = own.find((t) => sameName(t.label, view.label));
    if (host) host.views.push(view);
    else extra.push({ key: `v:${view.name}`, label: view.label, views: [view] });
  }
  return [...own, ...extra, ...(isNew.value || resource.value.recordTabs === false ? [] : [{ key: "historico", label: "Histórico" },
    { key: "documentos", label: "Documentos" }, { key: "compartilhamento", label: "Compartilhamento" }])];
});
/** A aba escolhida some (seção que deixou de valer, outro registro): volta para a primeira. O endereço antigo de
 *  uma consulta (`?aba=<nome da consulta>`) abre a aba onde ela está. */
const activeTab = computed(() => {
  const found = tabs.value.find((t) => t.key === tab.value || t.views?.some((v) => v.name === tab.value));
  return found?.key ?? sectionTabs.value[0]?.key ?? "";
});
const activeViews = computed(() => tabs.value.find((t) => t.key === activeTab.value)?.views ?? []);
const onSections = computed(() => sectionTabs.value.some((t) => t.key === activeTab.value));
watch([resource, id], () => (tab.value = ""));

/*
 * Etapas (`resource.wizard`): as abas viram passos numerados. "Próximo" confere só os campos do passo; o passo já
 * visitado (`reached`) abre com um clique. O rascunho é guardado ao trocar de passo e a cada pausa na digitação.
 */
const stepIndex = computed(() => Math.max(0, sectionTabs.value.findIndex((t) => t.key === activeTab.value)));
const lastStep = computed(() => stepIndex.value >= sectionTabs.value.length - 1);
const reached = ref(0);
watch([resource, id], () => (reached.value = 0));
function goStep(index: number) {
  const target = sectionTabs.value[index];
  if (!target) return;
  reached.value = Math.max(reached.value, index);
  tab.value = target.key;
  if (dirty.value) keepDraft();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
async function nextStep() {
  (document.activeElement as HTMLElement | null)?.blur();  // número só entrega o valor ao perder o foco
  await nextTick();
  const fields = sections.value.filter(([name]) => `s:${sectionTab.value.get(name)}` === activeTab.value).flatMap(([, f]) => f);
  const found = validate(fields, values.value);
  setErrors(found);
  if (Object.keys(found).length) return notify.warn("Confira os campos destacados.");
  goStep(stepIndex.value + 1);
}
watch(values, () => {
  if (!wizardMode.value) return;
  clearTimeout(draftTimer);
  draftTimer = setTimeout(() => wizardMode.value && dirty.value && !saving.value && keepDraft(), 1500);
}, { deep: true });
onBeforeUnmount(() => clearTimeout(draftTimer));

/** Seção que é só um editor (texto, montador de formulário): o editor vira o próprio cartão (sem caixa dentro de caixa). */
const isBare = (fields: FieldDef[]) => fields.length === 1 && ["richtext", "form-builder"].includes(fields[0]!.type);

/** Valores que um campo trouxe (o CEP com o endereço): só entram os campos que este cadastro tem. */
function fill(patch: Record<string, string>) {
  const names = new Set(resource.value.fields.map((f) => f.name));
  values.value = { ...values.value, ...Object.fromEntries(Object.entries(patch).filter(([k, v]) => names.has(k) && v)) };
}

/** Valores que um campo mudou (o montador edita título, subtítulo e capa no topo): entram mesmo vazios. */
function patch(changes: Record<string, unknown>) {
  const names = new Set(resource.value.fields.map((f) => f.name));
  values.value = { ...values.value, ...Object.fromEntries(Object.entries(changes).filter(([k]) => names.has(k))) };
}

let reloads = 0;
async function reload(force = false) {
  await load(force);
  // Cadastro novo aceita valores pela URL: ".../entradas-e-saidas/novo?kind=exit" já abre como saída.
  if (isNew.value) {
    const names = new Set(resource.value.fields.map((f) => f.name));
    for (const [key, value] of Object.entries(route.query)) if (names.has(key) && typeof value === "string") values.value[key] = value;
    // Filial do topo: já vem com a filial ativa; em "Todas as filiais" fica vazia para escolher.
    if (resource.value.storePicker && !values.value.store && session.activeStore) values.value.store = session.activeStore.id;
  }
  snapshot.value = JSON.stringify(values.value);
  draft.value = canWrite.value ? loadDraft(draftScope.value, resource.value.name, draftRecord.value) : null;
  // Campo que se completa ao aparecer (a variante padrão do produto novo...) não é alteração da pessoa: a "foto"
  // é tirada de novo depois que os campos montam. Senão sair sem mexer em nada perguntaria se quer descartar.
  const turn = ++reloads;
  await nextTick();
  if (turn === reloads) snapshot.value = JSON.stringify(values.value);
}

/** Escolher a filial no topo (registro de uma filial, ao criar). Com uma filial só, nem aparece: vai a dela. */
const pickStore = computed(() => isNew.value && Boolean(resource.value.storePicker) && session.stores.length > 1);
const storeMissing = ref(false);

async function submit(another = false) {
  if (saving.value || !canWrite.value) return;
  if (wizardMode.value && !lastStep.value) return void nextStep();  // Enter/Ctrl+S no meio das etapas: avança
  if (pickStore.value && !values.value.store) {
    storeMissing.value = true;
    return notify.warn("Escolha a filial no topo.", "Em \"Todas as filiais\", diga de qual filial é este cadastro.");
  }
  if (another && !dirty.value && !isNew.value) return void router.push(`${listPath.value}/novo`);
  // Campo numérico só entrega o valor ao perder o foco: no Ctrl+S o cursor ainda está nele.
  (document.activeElement as HTMLElement | null)?.blur();
  await nextTick();
  try {
    const saved = await save();
    if (!saved) {
      const wrong = sectionTabs.value.find((t) => t.error);
      if (wrong && wrong.key !== activeTab.value) tab.value = wrong.key;
      return notify.warn("Confira os campos destacados.");
    }
    clearTimeout(draftTimer);
    dropDraft();  // salvou de verdade: o rascunho não serve mais
    snapshot.value = JSON.stringify(values.value);
    notify.success(isNew.value ? "Cadastro criado" : "Alterações salvas");
    if (another) {
      if (isNew.value) await reload();
      else router.push(`${listPath.value}/novo`);
    } else if (isNew.value) {
      router.replace(`${listPath.value}/${saved.id}`);
    }
  } catch (error) {
    notify.error(error, "Não foi possível salvar");
  }
}

function remove() {
  confirm.require({
    message: `Excluir este ${resource.value.singular}? A ação fica registrada na auditoria.`,
    header: "Confirmar exclusão", icon: "pi pi-exclamation-triangle",
    acceptProps: { label: "Excluir", severity: "danger" },
    rejectProps: { label: "Cancelar", severity: "secondary", outlined: true },
    accept: async () => {
      try {
        await resourceApi.remove(resource.value.endpoint, id.value!);
        snapshot.value = JSON.stringify(values.value);
        notify.success("Excluído");
        router.push(listPath.value);
      } catch (error) {
        notify.error(error, "Não foi possível excluir");
      }
    },
  });
}

function onKey(event: KeyboardEvent) {
  const mod = event.ctrlKey || event.metaKey;
  if (mod && event.key.toLowerCase() === "s") {
    event.preventDefault();
    void submit();
  } else if (mod && event.key === "Enter") {
    event.preventDefault();
    void submit(true);
  } else if (event.key === "Escape" && !document.querySelector(".p-dialog, .p-select-overlay, .p-multiselect-overlay")) {
    router.push(listPath.value);
  }
}

onMounted(() => {
  void reload();
  window.addEventListener("keydown", onKey);
  window.addEventListener("beforeunload", onUnload);
});
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKey);
  window.removeEventListener("beforeunload", onUnload);
});
watch([resource, id], () => reload());

/* Trabalho em segundo plano (`resource.poll`): avisa e relê até terminar, sem skeleton nem perder a rolagem. */
const polling = computed(() => !isNew.value && !loading.value && Boolean(resource.value.poll?.while(values.value)));
let pollTimer: ReturnType<typeof setInterval> | undefined;
watch(polling, (on, before) => {
  clearInterval(pollTimer);
  if (on) pollTimer = setInterval(() => document.hidden || void reload(true), 3000);
  else if (before && resource.value.poll?.done) notify.success(resource.value.poll.done);
});
onBeforeUnmount(() => clearInterval(pollTimer));
</script>

<template>
  <form class="page form-page" @submit.prevent="submit()">
    <!-- Barra do topo: título e ações do registro, em qualquer aba. -->
    <header class="head">
      <Button icon="pi pi-arrow-left" text rounded severity="secondary" size="small" :aria-label="`Voltar para ${resource.title}`"
              @click="router.push(listPath)" />
      <div class="head__text">
        <div class="head__title">
          <span class="head__crumb">{{ resource.title }} /</span>
          <h1>{{ title }}</h1>
          <span v-if="!isNew && values.is_active === false" class="pill pill--neutral">Inativo</span>
          <span v-for="badge in badges" :key="badge.label" class="pill" :class="`pill--${badge.tone ?? 'brand'}`">
            <i v-if="badge.icon" :class="badge.icon" /> {{ badge.label }}
          </span>
          <RecordTags v-if="!isNew && !loading && resource.tagScope" :resource="resource" :id="id!" :values="values" />
        </div>
      </div>
      <div class="head__actions">
        <label v-if="pickStore && !loading" class="head__store" :class="{ 'head__store--missing': storeMissing && !values.store }">
          <i class="pi pi-building" />
          <Select :model-value="values.store" :options="session.stores" option-label="name" option-value="id" size="small"
                  :placeholder="session.activeStoreId === ALL_STORES ? 'Escolha a filial' : 'Filial'" aria-label="Filial"
                  :invalid="storeMissing && !values.store" @update:model-value="values.store = $event; storeMissing = false" />
        </label>
        <FormActions v-if="!isNew && !loading && resource.formActions?.length" :actions="resource.formActions"
                     :ctx="{ id: id!, values, reload: () => reload(true) }" />
      </div>
    </header>

    <ol v-if="!loading && wizardMode && sectionTabs.length > 1" class="fsteps" aria-label="Etapas do cadastro">
      <li v-for="(t, i) in sectionTabs" :key="t.key" class="fstep"
          :class="{ 'fstep--on': i === stepIndex, 'fstep--done': i < stepIndex, 'fstep--error': t.error }">
        <button type="button" :disabled="i > reached" :aria-current="i === stepIndex ? 'step' : undefined" @click="goStep(i)">
          <span class="fstep__n"><i v-if="i < stepIndex && !t.error" class="pi pi-check" /><template v-else>{{ i + 1 }}</template></span>
          {{ t.label }}
        </button>
      </li>
    </ol>
    <nav v-else-if="!loading && tabs.length > 1" class="ftabs" aria-label="Partes do cadastro">
      <template v-for="t in tabs" :key="t.key">
        <button type="button" class="ftab" :class="{ 'ftab--active': activeTab === t.key }"
                :aria-current="activeTab === t.key ? 'page' : undefined" @click="tab = t.key">
          {{ t.label }}<i v-if="t.error" class="ftab__error" title="Campo com erro nesta aba" />
        </button>
      </template>
    </nav>

    <Message v-if="polling" severity="info" :closable="false" icon="pi pi-spin pi-spinner">{{ resource.poll?.message }}</Message>

    <div v-if="draft && !loading" class="draft-banner" role="status">
      <i class="pi pi-file-edit" />
      <p><b>Você tem um rascunho {{ resource.feminine ? "desta" : "deste" }} {{ resource.singular }}</b>, guardado em {{ dateTime(draft.savedAt) }}.
        Continue de onde parou ou descarte para começar do que está salvo.</p>
      <Button label="Continuar de onde parei" icon="pi pi-replay" size="small" @click="restoreDraft" />
      <Button label="Descartar rascunho" severity="secondary" text size="small" @click="dropDraft" />
    </div>

    <Message v-if="errorCount" severity="error" :closable="false">
      {{ errorCount === 1 ? "1 campo precisa de atenção." : `${errorCount} campos precisam de atenção.` }}
      <span v-if="errors.non_field_errors || errors.detail"> {{ errors.non_field_errors || errors.detail }}</span>
      <span v-for="line in unshown" :key="line" class="unshown">{{ line }}</span>
    </Message>

    <div v-if="loading" class="sections" aria-busy="true" aria-label="Carregando">
      <section v-for="(count, index) in skeletonSections" :key="index" class="fsec">
        <div class="fsec__aside"><Skeleton width="7rem" height="0.9rem" /><Skeleton width="16rem" height="0.7rem" /></div>
        <div class="fsec__card grid-form">
          <div v-for="n in count" :key="n" class="field">
            <Skeleton width="40%" height="0.7rem" /><Skeleton height="2.25rem" border-radius="7px" />
          </div>
        </div>
      </section>
    </div>
    <component :is="resource.summary" v-if="!isNew && !loading && resource.summary && onSections"
               :ctx="{ id: id!, values, reload: () => reload(true) }" />
    <RecordView v-if="!loading && viewing && activeTab === 'dados'" :resource="resource"
                :ctx="{ id: id!, values, reload: () => reload(true) }" />
    <!-- Todas as seções ficam montadas (v-show): trocar de aba não perde o que foi digitado nem o estado dos campos. -->
    <fieldset v-else-if="!loading && sections.length && !viewing" v-show="onSections" :disabled="!canWrite" class="sections">
      <section v-for="[name, fields] in sections" v-show="activeTab === `s:${sectionTab.get(name)}`" :key="name" class="fsec">
        <div v-if="titled(name) || resource.sections?.[name]?.description" class="fsec__aside">
          <h2 v-if="titled(name)"><i v-if="resource.sections?.[name]?.icon" :class="resource.sections?.[name]?.icon" /> {{ name }}</h2>
          <p v-if="resource.sections?.[name]?.description">{{ resource.sections?.[name]?.description }}</p>
        </div>
        <div class="fsec__card grid-form" :class="{ 'fsec__card--bare': isBare(fields) }">
          <FormField v-for="field in fields" :key="field.name" v-model="values[field.name]" :field="field" :bare="isBare(fields)"
                     :error="errors[field.name]" :context="values"
                     :disabled="!canWrite || (locks(field) && !session.me?.is_superuser)" @reload="reload(true)" @fill="fill" @patch="patch"
                     @check="check(field.name)" />
        </div>
      </section>
    </fieldset>

    <!-- Consultas do registro na aba ativa (montadas só quando abertas: cada uma busca os próprios dados). -->
    <template v-if="!isNew && !loading">
      <section v-for="view in activeViews" :key="view.name" class="fview">
        <div v-if="view.description" class="fsec__aside"><p>{{ view.description }}</p></div>
        <EmbeddedList v-if="view.list" :view="view.list" :id="id!" :values="values" :title="`${title} - ${view.label}`"
                      :resource-name="resource.name" :view-name="view.name" />
        <component :is="view.component" v-else-if="view.component" :id="id!" :values="values" />
      </section>
    </template>
    <template v-if="!isNew && !loading">
      <HistoryFeed v-if="activeTab === 'historico'" :resource="resource" :id="id!" :version="values.updated_at" />
      <!-- Documentos: o organizador próprio do cadastro (títulos: anexos, boletos e notas) ou os anexos gerais. -->
      <template v-else-if="activeTab === 'documentos'">
        <component :is="resource.beforeHistory" v-if="resource.beforeHistory" :ctx="{ id: id!, values, reload: () => reload(true) }" />
        <RecordDocuments v-else :resource="resource" :id="id!" />
      </template>
      <RecordSharing v-else-if="activeTab === 'compartilhamento'" :resource="resource" :id="id!" :values="values" :title="title" />
    </template>

    <!-- Rodapé de salvar: preso embaixo, na largura toda, com o fundo e a borda da barra lateral. -->
    <footer v-if="canWrite || (!isNew && canDelete)" class="savebar" :class="{ 'savebar--dirty': dirty }">
      <span v-if="canWrite" class="savebar__status">
        <i :class="dirty ? 'pi pi-circle-fill' : 'pi pi-check-circle'" />
        <span v-if="wizardMode">Etapa {{ stepIndex + 1 }} de {{ sectionTabs.length }} · o rascunho é guardado sozinho</span>
        <span v-else>{{ dirty ? "Alterações não salvas" : isNew ? "Novo cadastro" : "Tudo salvo" }}</span>
        <kbd class="kbd hint">Ctrl S</kbd><span class="hint">{{ wizardMode && !lastStep ? "avança" : "salva" }}</span>
      </span>
      <div class="savebar__buttons">
        <Button v-if="!isNew && canDelete && resource.deletable !== false && !((resource.systemData || values.is_system) && !session.me?.is_superuser)"
                icon="pi pi-trash" severity="danger" text size="small" aria-label="Excluir" title="Excluir" @click="remove" />
        <Button v-if="canWrite && dirty" :label="wizardMode ? 'Guardar rascunho e sair' : 'Guardar rascunho'" icon="pi pi-bookmark"
                severity="secondary" text size="small" title="Guarda as alterações neste navegador para terminar depois"
                class="another" :disabled="saving" @click="leaveKeepingDraft" />
        <template v-if="wizardMode">
          <Button v-if="stepIndex > 0" label="Voltar" icon="pi pi-arrow-left" severity="secondary" size="small"
                  @click="goStep(stepIndex - 1)" />
          <Button v-if="!lastStep" label="Próximo" icon="pi pi-arrow-right" icon-pos="right" size="small" title="Ctrl+S"
                  @click="nextStep" />
          <Button v-else type="submit" :label="resource.wizard?.finish ?? 'Salvar'" icon="pi pi-check" size="small"
                  :loading="saving" title="Ctrl+S" />
        </template>
        <template v-else>
          <Button v-if="canWrite && canCreate" label="Salvar e novo" severity="secondary" size="small" title="Ctrl+Enter"
                  class="another" :disabled="saving" @click="submit(true)" />
          <Button v-if="canWrite" type="submit" label="Salvar" icon="pi pi-check" size="small" :loading="saving" title="Ctrl+S"
                  :disabled="!dirty && !isNew" />
        </template>
      </div>
    </footer>

    <!-- Sair com alterações não salvas: continuar, descartar ou guardar rascunho. -->
    <!-- Sair com alterações: curto e direto; o rascunho fica neste navegador para continuar depois. -->
    <Dialog :visible="leaveTo !== null" modal header="Sair sem salvar?" :draggable="false"
            :style="{ width: 'min(440px, calc(100vw - 24px))' }" @update:visible="leaveTo = null">
      <p class="leave">As alterações ainda não foram salvas. Guarde um rascunho para continuar depois ou descarte.</p>
      <template #footer>
        <Button label="Continuar" severity="secondary" text size="small" class="nowrap" @click="leaveTo = null" />
        <Button label="Descartar" severity="danger" size="small" class="nowrap" @click="leaveDiscarding" />
        <Button label="Guardar rascunho" size="small" class="nowrap" autofocus @click="leaveKeepingDraft" />
      </template>
    </Dialog>
  </form>
</template>

<style scoped>
/* Campo com erro que não aparece na tela: uma linha por campo, com o nome dele. */
.unshown { display: block; margin-top: 2px; font-weight: 400; }
/* Largura toda e altura mínima da tela: o rodapé de salvar fica sempre embaixo. */
.form-page { max-width: none; padding-bottom: 0; min-height: calc(100dvh - var(--topbar-h)); }
.draft-banner {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 10px 14px; border-radius: 10px;
  background: var(--warning-subtle); color: var(--warning-text); border: 1px solid color-mix(in srgb, var(--warning) 35%, transparent);
}
.draft-banner > i { font-size: 18px; }
.draft-banner p { margin: 0; flex: 1; min-width: 240px; font-size: 13.5px; color: var(--text-body); }
.draft-banner p b { color: var(--text-strong); }
.leave { margin: 0; font-size: 13.5px; line-height: 1.5; color: var(--text-body); }
.nowrap { white-space: nowrap; }
/* Barra de ações fixa no topo (a página rola por baixo). */
.head {
  position: sticky; top: var(--topbar-h); z-index: 10; display: flex; align-items: center; gap: 0.5rem;
  margin: -1.25rem calc(-1 * clamp(1rem, 2vw, 2rem)) 0; padding: 8px clamp(1rem, 2vw, 2rem);
  background: var(--surface-ground); border-bottom: 1px solid var(--border-subtle);
}
.head__text { min-width: 0; flex: 1; }
.head__title { display: flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; }
.head__title .pill i { font-size: 11px; }
.head__crumb { color: var(--text-muted); font-size: 15px; white-space: nowrap; }
.head__actions { display: flex; align-items: center; gap: 0.4rem; flex-shrink: 0; }
.head__store { display: inline-flex; align-items: center; gap: 6px; color: var(--text-muted); font-size: 12.5px; }
.head__store :deep(.p-select) { min-width: 190px; }
h1 { font: 600 15px/1.2 var(--font-sans); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sections { border: 0; padding: 0; margin: 0; min-width: 0; display: flex; flex-direction: column; }
/* Abas: texto simples, a ativa sublinhada. */
.ftabs { display: flex; gap: 4px; overflow-x: auto; border-bottom: 1px solid var(--border); scrollbar-width: none; margin-top: -0.25rem; }
.ftab {
  position: relative; display: inline-flex; align-items: center; gap: 6px; padding: 8px 10px; margin-bottom: -1px; white-space: nowrap;
  border: 0; border-bottom: 2px solid transparent; background: transparent; cursor: pointer;
  color: var(--text-muted); font: 500 13px/1 var(--font-sans); transition: color var(--dur-fast) ease, border-color var(--dur-fast) ease;
}
.ftab:hover { color: var(--text-strong); }
.ftab--active { color: var(--text-strong); border-bottom-color: var(--text-strong); }
.ftab__error { width: 6px; height: 6px; border-radius: 50%; background: var(--danger); }
/* Etapas (criação em passos): número, nome e a linha que liga um passo ao outro. */
.fsteps { display: flex; gap: 6px; margin: -0.25rem 0 0; padding: 0 0 10px; list-style: none; overflow-x: auto;
          border-bottom: 1px solid var(--border); scrollbar-width: none; }
.fstep { display: flex; align-items: center; gap: 6px; flex: none; }
.fstep + .fstep::before { content: ""; width: 28px; height: 2px; border-radius: 2px; background: var(--border); }
.fstep--done + .fstep::before, .fstep--on::before { background: var(--brand); }
.fstep button { display: inline-flex; align-items: center; gap: 8px; padding: 4px 8px 4px 4px; border: 0; border-radius: 999px;
                background: none; color: var(--text-muted); font: 500 13px/1 var(--font-sans); cursor: pointer; white-space: nowrap; }
.fstep button:disabled { cursor: default; opacity: 0.7; }
.fstep button:not(:disabled):hover { background: var(--surface-sunken); color: var(--text-strong); }
.fstep__n { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 700;
            border: 1.5px solid var(--border); background: var(--surface-card); }
.fstep__n i { font-size: 11px; }
.fstep--on button { color: var(--text-strong); font-weight: 600; }
.fstep--on .fstep__n { border-color: var(--brand); background: var(--brand); color: var(--on-brand); }
.fstep--done .fstep__n { border-color: var(--brand); color: var(--text-brand); }
.fstep--error .fstep__n { border-color: var(--danger); color: var(--danger-text); }
/* Seção = coluna explicativa (esquerda) + cartão com os campos (direita). */
/* Seção = título com explicação em cima + cartão com os campos embaixo (largura toda). */
.fsec { display: flex; flex-direction: column; gap: 0.6rem; padding: 1rem 0 0; }
.fsec:first-child { padding-top: 0.25rem; }
.fsec__aside { display: flex; align-items: baseline; gap: 0.75rem; flex-wrap: wrap; padding: 0 2px; }
.fsec__aside h2 { display: flex; align-items: center; gap: 0.45rem; font: 600 14px/1.3 var(--font-sans); }
.fsec__aside h2 i { font-size: 13px; color: var(--brand); }
.fsec__aside p { font-size: 12.5px; line-height: 1.5; color: var(--text-muted); }
.fsec__card { background: var(--surface-card); border: 1px solid var(--border); border-radius: 10px; padding: 1rem 1.1rem; box-shadow: var(--shadow-xs); }
.fsec__card--bare { padding: 0; display: block; }
.fview { display: flex; flex-direction: column; gap: 0.6rem; padding-top: 1rem; }
/* Rodapé de salvar: mesma altura do perfil no fim da barra principal (48px), fundo e borda da barra lateral. */
.savebar {
  position: sticky; bottom: 0; z-index: 10; display: flex; align-items: center; justify-content: space-between; gap: 1rem;
  height: 48px; flex-shrink: 0; margin: auto calc(-1 * clamp(1rem, 2vw, 2rem)) 0; padding: 0 clamp(1rem, 2vw, 2rem);
  background: var(--nav-bg); border-top: 1px solid var(--nav-border); border-radius: 0;
}
.savebar__status { display: flex; align-items: center; gap: 8px; min-width: 0; font-size: 12.5px; font-weight: 500; color: var(--nav-muted); }
.savebar__status > i { font-size: 9px; color: var(--success); }
.savebar--dirty .savebar__status { color: var(--nav-strong); }
.savebar--dirty .savebar__status > i { color: var(--accent); }
.savebar .hint { color: var(--nav-muted); font-weight: 400; }
.savebar__buttons { display: flex; align-items: center; gap: 0.4rem; }
@media (max-width: 640px) {
  /* Celular: as ações descem para uma linha própria que rola para o lado (não esmagam o título). */
  .head { flex-wrap: wrap; row-gap: 6px; margin: -1rem -1rem 0; padding: 8px 1rem; }
  .savebar { margin: auto -1rem 0; padding: 0 1rem; }
  .head__crumb { display: none; }
  .head__actions { order: 3; flex: 1 1 100%; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
  .head__actions :deep(.p-button) { flex: none; }
}
@media (max-width: 560px) {
  .another, .savebar .hint, .savebar__status > span { display: none; }
  .fsec__card { padding: 0.85rem; }
}
</style>
