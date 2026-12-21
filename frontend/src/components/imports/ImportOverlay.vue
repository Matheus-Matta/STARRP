<script setup lang="ts">
/**
 * A conferência da planilha, por cima da tela (abre ao enviar, pela lista de importações e pelo link do aviso). As linhas
 * vão entrando enquanto o sistema lê; depois a pessoa corrige o que quiser e aprova ou recusa. Fechar não perde nada: a
 * importação continua na lista, esperando.
 */
import { useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import { useConfirm } from "primevue/useconfirm";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import type { ImportRow } from "@/api/imports";
import { useNotify } from "@/composables/useNotify";
import { useImports } from "@/stores/imports";
import { hasError, missingFields } from "@/utils/importGrid";

import ImportGrid from "./ImportGrid.vue";

const imports = useImports();
const router = useRouter();
const confirm = useConfirm();
const notify = useNotify();
const queryClient = useQueryClient();

const grid = ref<InstanceType<typeof ImportGrid>>();
const acting = ref<"approve" | "reject" | "row" | "column" | null>(null);
const job = computed(() => imports.job);
const status = computed(() => job.value?.status);
const ended = computed(() => ["done", "rejected", "failed"].includes(status.value ?? ""));
const count = (n: number, one: string, many: string) => `${n.toLocaleString("pt-BR")} ${n === 1 ? one : many}`;

/** "Só com erro": a linha corrigida continua à vista até desligar (senão ela sumiria debaixo do cursor). */
const onlyErrors = ref(false);
const kept = ref(new Set<string>());
const withError = computed(() => imports.rows.filter(hasError));
const shown = computed(() => (onlyErrors.value ? imports.rows.filter((r) => hasError(r) || kept.value.has(r.id)) : imports.rows));
function toggleErrors() {
  kept.value = new Set();
  onlyErrors.value = !onlyErrors.value;
}
const ready = computed(() => imports.rows.filter((r) => !hasError(r) && r.status === "pending"));
const missing = computed(() => (job.value ? missingFields(withError.value, job.value.columns, job.value.accepts) : []));
watch(() => imports.openId, () => {
  onlyErrors.value = false;
  kept.value = new Set();
});

/** O que está acontecendo agora (faixa abaixo do título). Lendo, o total ainda não existe: só o que já chegou. */
const progress = computed(() => {
  const current = job.value;
  if (!current || !imports.busy) return null;
  const measured = status.value === "saving" || current.done < current.total;
  const text = status.value === "saving" ? `Gravando: ${current.done.toLocaleString("pt-BR")} de ${count(current.total, "linha", "linhas")}`
    : measured ? `Conferindo: ${current.done.toLocaleString("pt-BR")} de ${count(current.total, "linha", "linhas")}`
      : `Lendo a planilha: ${count(current.total, "linha", "linhas")} até agora`;
  return { text, percent: measured ? current.percent : null };
});
// Gravou (tudo ou parte): as listas abertas por baixo mostram os dados novos.
watch(status, (now, before) => {
  if (before === "saving" && now !== "saving") void queryClient.invalidateQueries();
  else if (now !== before) void queryClient.invalidateQueries({ queryKey: ["resource", "/imports/"] });
});

async function act(kind: NonNullable<typeof acting.value>, run: () => Promise<unknown>, failure: string) {
  acting.value = kind;
  try {
    await run();
  } catch (error) {
    notify.error(error, failure);
  } finally {
    acting.value = null;
  }
}
function edit(changes: { id: string; field: string; text: string }[]) {
  if (onlyErrors.value) kept.value = new Set([...kept.value, ...changes.map((c) => c.id)]);
  imports.edit(changes).catch((error) => notify.error(error, "A correção não foi salva"));
}
const column = (index: number | null, field: string) => void act("column", () => imports.setColumn(index, field), "Não foi possível mudar a coluna");
const remove = (rows: ImportRow[]) => void act("row", () => imports.removeRows(rows.map((r) => r.id)), "Não foi possível remover");
const addRow = () => void act("row", async () => {
  onlyErrors.value = false;
  const row = await imports.addRow();
  if (row) window.setTimeout(() => grid.value?.goTo(row.id), 60); // depois de a linha entrar na grade
}, "Não foi possível adicionar a linha");
const overflow = (left: number) => notify.warn(`${count(left, "linha colada ficou", "linhas coladas ficaram")} de fora`,
                                               "Não há linhas suficientes abaixo. Adicione linhas e cole de novo.");

function approve() {
  grid.value?.commit();
  const news = ready.value.filter((r) => r.action === "create").length;
  const updates = ready.value.length - news;
  const parts = [news ? count(news, "novo", "novos") : "", updates ? count(updates, "atualizado", "atualizados") : ""].filter(Boolean);
  confirm.require({
    header: `Gravar ${count(ready.value.length, "linha", "linhas")}?`, icon: "pi pi-check-circle",
    message: `${job.value?.resource_label}: ${parts.join(" e ")}.`
      + (withError.value.length ? ` ${count(withError.value.length, "linha com erro fica", "linhas com erro ficam")} aqui para você corrigir.` : ""),
    acceptProps: { label: "Aprovar e gravar", icon: "pi pi-check" },
    rejectProps: { label: "Voltar", severity: "secondary", outlined: true },
    accept: () => void act("approve", imports.approve, "Não foi possível aprovar"),
  });
}
function reject() {
  const saved = (job.value?.created_count ?? 0) + (job.value?.updated_count ?? 0);
  confirm.require({
    header: "Recusar esta planilha?", icon: "pi pi-exclamation-triangle",
    message: saved ? "As linhas que sobraram são descartadas. O que você já aprovou continua gravado."
      : "As linhas são descartadas e nada é gravado no sistema.",
    acceptProps: { label: "Recusar", severity: "danger" }, rejectProps: { label: "Voltar", severity: "secondary", outlined: true },
    accept: () => void act("reject", imports.reject, "Não foi possível recusar"),
  });
}

/** Onde ver o que foi importado. */
const PAGES: Record<string, string> = { products: "produtos", customers: "clientes", suppliers: "fornecedores", categories: "categorias",
                                        brands: "marcas", competitor_prices: "precos-de-concorrentes" };
const result = computed(() => {
  const current = job.value;
  if (imports.gone) return { icon: "pi pi-inbox", title: "Importação não encontrada", text: "Ela pode ser de outra pessoa da conta." };
  if (!current || !ended.value) return null;
  if (status.value === "failed") return { icon: "pi pi-times-circle", tone: "danger", title: "Não consegui importar", text: current.error };
  if (status.value === "rejected") return { icon: "pi pi-ban", title: "Planilha recusada", text: current.error || "Nada foi gravado." };
  const parts = [count(current.created_count, "criado", "criados"), count(current.updated_count, "atualizado", "atualizados")];
  return { icon: "pi pi-check-circle", tone: "success", title: "Importação concluída", text: `${current.resource_label}: ${parts.join(", ")}.` };
});
function see() {
  const page = PAGES[job.value?.resource ?? ""];
  void imports.close(true);
  if (page) void router.push(`/cadastros/${page}`);
}

async function close() {
  grid.value?.commit();
  try {
    await imports.close();
  } catch (error) {
    notify.error(error, "A última correção não foi salva");
    confirm.require({ header: "Fechar mesmo assim?", message: "A última correção não chegou ao servidor e será perdida.",
                      icon: "pi pi-exclamation-triangle", acceptProps: { label: "Fechar", severity: "danger" },
                      rejectProps: { label: "Voltar", severity: "secondary", outlined: true }, accept: () => void imports.close(true) });
  }
}
function onKey(event: KeyboardEvent) {
  if (event.key !== "Escape" || !imports.openId || event.defaultPrevented) return;
  if (document.querySelector(".p-dialog, .p-menu-overlay, .p-select-overlay")) return; // o Esc é de quem está por cima
  void close();
}
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <Teleport to="body">
    <Transition name="imp">
      <div v-if="imports.openId" class="scrim" @click.self="close">
        <section class="imp" role="dialog" aria-modal="true" aria-label="Conferir a importação">
          <header class="head">
            <div class="head__title">
              <h2>{{ job?.file_name || "Importação" }}</h2>
              <p>{{ job?.resource_label }}<template v-if="job && !ended && !imports.busy"> · {{ count(imports.rows.length, "linha", "linhas") }}</template></p>
            </div>
            <template v-if="status === 'review'">
              <Button v-if="withError.length || onlyErrors" size="small" :severity="onlyErrors ? 'danger' : 'secondary'" :outlined="!onlyErrors"
                      icon="pi pi-filter" :label="`Só com erro (${withError.length.toLocaleString('pt-BR')})`" :aria-pressed="onlyErrors"
                      @click="toggleErrors" />
              <Button v-if="withError.length" size="small" severity="secondary" text icon="pi pi-arrow-down" label="Próximo erro"
                      @click="grid?.nextError()" />
              <Button size="small" severity="secondary" text icon="pi pi-plus" label="Linha" :loading="acting === 'row'" @click="addRow" />
            </template>
            <span class="head__state" role="status">
              <template v-if="imports.problem">Correção não salva</template>
              <template v-else-if="imports.saving"><i class="pi pi-spin pi-spinner" /> Salvando…</template>
              <template v-else-if="!imports.online && !imports.gone && job && !ended"><i class="pi pi-spin pi-spinner" /> Conectando…</template>
            </span>
            <template v-if="status === 'review' || status === 'reading'">
              <Button label="Recusar" icon="pi pi-times" size="small" severity="danger" outlined :loading="acting === 'reject'" @click="reject" />
              <Button :label="ready.length ? `Aprovar ${count(ready.length, 'linha', 'linhas')}` : 'Aprovar'" icon="pi pi-check" size="small"
                      :disabled="status !== 'review' || !ready.length || acting !== null" :loading="acting === 'approve'" @click="approve" />
            </template>
            <Button icon="pi pi-times" text rounded aria-label="Fechar" title="Fechar (a importação continua na lista)" @click="close" />
          </header>

          <div v-if="progress" class="progress" role="status">
            <span>{{ progress.text }}</span>
            <div class="bar" :class="{ 'bar--free': progress.percent === null }"><i :style="{ width: `${progress.percent ?? 30}%` }" /></div>
          </div>
          <p v-if="status === 'review' && job?.error" class="note"><i class="pi pi-info-circle" /> {{ job.error }}</p>
          <p v-if="status === 'review' && missing.length" class="note note--danger">
            <i class="pi pi-exclamation-circle" />
            Falta a coluna {{ missing.map((f) => f.label).join(" e ") }}: escolha no topo qual coluna da planilha é, ou adicione em "+ Coluna".
          </p>

          <div v-if="result" class="result" :class="result.tone && `result--${result.tone}`">
            <i :class="result.icon" />
            <h3>{{ result.title }}</h3>
            <p>{{ result.text }}</p>
            <div class="result__actions">
              <Button label="Fechar" severity="secondary" outlined @click="imports.close(true)" />
              <Button v-if="status === 'done'" :label="`Ver ${job?.resource_label.toLowerCase()}`" icon="pi pi-arrow-right" icon-pos="right" @click="see" />
            </div>
          </div>
          <div v-else-if="!job" class="result"><i class="pi pi-spin pi-spinner" /><p>Abrindo a planilha…</p></div>
          <ImportGrid v-else ref="grid" :rows="shown" :columns="job.columns" :fields="job.accepts" :editable="imports.editable && acting !== 'column'"
                      :value-of="imports.valueOf" :drafts="imports.drafts" @edit="edit" @column="column" @remove="remove([$event])"
                      @overflow="overflow" />
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; z-index: 1000; display: flex; background: rgba(15, 18, 25, .35);
         padding: 14px 14px 14px calc(var(--rail-w, 56px) + 14px); }
.imp { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow: hidden; border-radius: 16px;
       background: var(--surface-card); border: 1px solid var(--border); box-shadow: 0 20px 60px rgba(0, 0, 0, .25); }
.head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 10px 14px 10px 18px; border-bottom: 1px solid var(--border); }
.head__title { min-width: 0; margin-right: 10px; }
h2 { margin: 0; max-width: 420px; font-size: 16px; color: var(--text-strong); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.head__title p { margin: 0; font-size: 12.5px; color: var(--text-muted); }
.head__state { flex: 1; text-align: right; font-size: 12.5px; color: var(--text-muted); }
.progress { display: flex; align-items: center; gap: 14px; padding: 8px 18px; font-size: 13px; color: var(--text-body);
            border-bottom: 1px solid var(--border-subtle); }
.progress span { white-space: nowrap; font-variant-numeric: tabular-nums; }
.bar { flex: 1; height: 4px; border-radius: 4px; overflow: hidden; background: var(--surface-hover); }
.bar i { display: block; height: 100%; border-radius: 4px; background: var(--brand); transition: width .3s; }
.bar--free i { animation: slide 1.1s ease-in-out infinite; }
@keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(340%); } }
.note { display: flex; align-items: center; gap: 8px; margin: 0; padding: 8px 18px; font-size: 13px; background: var(--info-subtle); color: var(--info-text); }
.note--danger { background: var(--danger-subtle); color: var(--danger-text); }
.result { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 24px;
          text-align: center; color: var(--text-muted); }
.result > i { font-size: 34px; margin-bottom: 6px; }
.result--success > i { color: var(--success); }
.result--danger > i { color: var(--danger); }
h3 { margin: 0; font-size: 18px; color: var(--text-strong); }
.result p { margin: 0; max-width: 460px; font-size: 14px; }
.result__actions { display: flex; gap: 8px; margin-top: 12px; }
.imp-enter-active, .imp-leave-active { transition: opacity .15s ease; }
.imp-enter-from, .imp-leave-to { opacity: 0; }
@media (max-width: 960px) {
  .scrim { padding: 0; }
  .imp { border-radius: 0; border: 0; }
  .head__title { flex: 1 1 100%; }
}
@media (prefers-reduced-motion: reduce) { .bar--free i { animation: none; width: 100% !important; opacity: .5; } }
</style>
