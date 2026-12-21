<script setup lang="ts">
/**
 * Casca da retaguarda: menu em duas barras (principal com ícones, secundária com os itens) e busca rápida
 * (Ctrl+K). Sem barra no topo: a tela começa pela barra de ações dela. No celular, uma barrinha só com o
 * botão do menu e o nome da tela.
 *
 * Troca de tela SEM animação de saída (ela só atrasava) e com o código das
 * telas principais baixado quando o navegador fica ocioso. A barra de
 * progresso só aparece se a rota demorar mais de 150 ms.
 */
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterView, useRoute, useRouter } from "vue-router";

import CalendarOverlay from "@/components/agenda/CalendarOverlay.vue";
import CosmosWidget from "@/components/cosmos/CosmosWidget.vue";
import { usePrefetch } from "@/composables/usePrefetch";
import { findResource } from "@/resources";
import { useAgenda } from "@/stores/agenda";
import { useImports } from "@/stores/imports";
import { useSession } from "@/stores/session";

import AppSidebar from "./AppSidebar.vue";
import CommandPalette from "./CommandPalette.vue";

/** Só baixa quando a primeira importação abre. */
const ImportOverlay = defineAsyncComponent(() => import("@/components/imports/ImportOverlay.vue"));

/** Secundária encolhida (só a principal à vista), guardada por navegador. */
const KEY = "starrp.nav.secondary";
const readSecondary = () => {
  try {
    return localStorage.getItem(KEY) !== "0";
  } catch {
    return true;
  }
};
const secondaryOpen = ref(readSecondary());
const mobileOpen = ref(false);
const paletteOpen = ref(false);
const loading = ref(false);
const route = useRoute();
const router = useRouter();
const session = useSession();
const agenda = useAgenda();
/** Link da notificação de evento (`?agenda=AAAA-MM-DD`): abre a agenda nesse dia, por cima da tela. */
watch(() => route.query.agenda, (day) => {
  if (typeof day !== "string") return;
  agenda.openAt(day);
  const rest = { ...route.query };
  delete rest.agenda;
  router.replace({ query: rest });
}, { immediate: true });
/** Link do aviso de importação (`?importar=<id>`): abre a conferência por cima da tela. */
const imports = useImports();
watch(() => route.query.importar, (id) => {
  if (typeof id !== "string" || !id) return;
  imports.show(id);
  const rest = { ...route.query };
  delete rest.importar;
  router.replace({ query: rest });
}, { immediate: true });
const importSeen = ref(false);
watch(() => imports.openId, (id) => id && (importSeen.value = true), { immediate: true });
/** Dias que faltam do teste grátis (null fora do teste). O bloqueio de verdade é no backend. */
const trialDays = computed(() => {
  const ends = session.me?.account?.trial_ends_at;
  if (!ends) return null;
  return Math.max(0, Math.floor((new Date(ends).getTime() - Date.now()) / 86_400_000));
});
let slow: ReturnType<typeof setTimeout> | undefined;
const stopBefore = router.beforeEach(() => {
  slow = setTimeout(() => (loading.value = true), 150);
});
const stopAfter = router.afterEach(() => {
  clearTimeout(slow);
  loading.value = false;
});

function onKey(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    paletteOpen.value = !paletteOpen.value;
  }
}
onMounted(() => {
  window.addEventListener("keydown", onKey);
  usePrefetch().warmPages();
});
onBeforeUnmount(() => {
  void imports.close(true); // saiu da retaguarda (PDV, login): a planilha aberta não passa para a próxima pessoa
  stopBefore();
  stopAfter();
  window.removeEventListener("keydown", onKey);
});

function setSecondary(open: boolean) {
  secondaryOpen.value = open;
  try {
    localStorage.setItem(KEY, open ? "1" : "0");
  } catch {
    // sem storage: vale só nesta aba
  }
}

/** Nome da tela na barrinha do celular. */
const title = computed(() => {
  const resource = route.params.resource ? findResource(String(route.params.resource)) : null;
  return resource?.title ?? String(route.meta.title ?? "Painel");
});
</script>

<template>
  <div class="shell">
    <div v-if="loading" class="progress" />
    <AppSidebar :secondary-open="secondaryOpen" :mobile-open="mobileOpen" @close="mobileOpen = false"
                @search="paletteOpen = true; mobileOpen = false" @secondary="setSecondary" />
    <div v-if="mobileOpen" class="scrim" @click="mobileOpen = false" />
    <div class="main">
      <header class="mobilebar">
        <button type="button" aria-label="Menu" @click="mobileOpen = true"><i class="pi pi-bars" /></button>
        <strong>{{ title }}</strong>
        <button type="button" aria-label="Buscar" @click="paletteOpen = true"><i class="pi pi-search" /></button>
      </header>
      <div v-if="trialDays !== null" class="trial" :class="{ 'trial--last': trialDays <= 2 }" role="status">
        <i class="pi pi-gift" />
        <span>Teste grátis: <b>{{ trialDays === 0 ? "acaba hoje" : trialDays === 1 ? "falta 1 dia" : `faltam ${trialDays} dias` }}</b>.
          Depois, sem plano, o acesso é bloqueado. Fale com o suporte para assinar.</span>
      </div>
      <main>
        <RouterView v-slot="{ Component, route }">
          <component :is="Component" :key="route.fullPath" />
        </RouterView>
      </main>
    </div>
    <CommandPalette v-model:open="paletteOpen" />
    <CalendarOverlay />
    <ImportOverlay v-if="importSeen" />
    <!-- Cosmos: administrador sempre vê; os demais dependem da opção no cadastro do usuário. -->
    <CosmosWidget v-if="!route.meta.hideCosmos && session.me?.can_use_cosmos" />
  </div>
</template>

<style scoped>
/* Sem barra no topo: as telas que ocupam a altura toda (listas) descontam 0. */
.shell { display: flex; min-height: 100%; --topbar-h: 0px; }
.main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
main { flex: 1; }
.mobilebar { display: none; }
@media (max-width: 960px) {
  .shell { --topbar-h: 48px; }
  .mobilebar {
    position: sticky; top: 0; z-index: 20; height: 48px; display: flex; align-items: center; gap: 8px; padding: 0 8px;
    background: color-mix(in srgb, var(--surface-ground) 88%, transparent); backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
  }
  .mobilebar strong { flex: 1; min-width: 0; font-size: 14px; color: var(--text-strong); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .mobilebar button { width: 36px; height: 36px; display: grid; place-items: center; border: 0; border-radius: 8px;
                      background: transparent; color: var(--text-muted); cursor: pointer; }
  .mobilebar button:hover { background: var(--surface-hover); color: var(--text-strong); }
}
.scrim { position: fixed; inset: 0; z-index: 25; background: var(--surface-overlay); }
.progress {
  position: fixed; z-index: 100; top: 0; left: 0; height: 2px; width: 40%;
  background: var(--brand); animation: progress 900ms ease-in-out infinite;
}
@keyframes progress { from { transform: translateX(-100%); } to { transform: translateX(260%); } }
.trial { display: flex; gap: 10px; align-items: center; padding: 8px 16px; font-size: 13px; color: var(--text-body);
         background: color-mix(in srgb, var(--brand-500) 12%, var(--surface-card)); border-bottom: 1px solid var(--border-subtle); }
.trial i { color: var(--text-brand); }
.trial--last { background: color-mix(in srgb, var(--danger, #dc2626) 12%, var(--surface-card)); }
</style>
