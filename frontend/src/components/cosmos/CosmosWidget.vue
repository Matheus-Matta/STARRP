<script setup lang="ts">
/**
 * Cosmos em gaveta à direita: uma coluna da altura da tela que empurra a página (não flutua por cima).
 * Abre pelo botão da Cosmos na barra principal do menu. Dentro: as conversas anteriores e a nova
 * conversa, o chat e (para quem supervisiona) os alertas da equipe. Alerta novo aparece num aviso no
 * canto, mesmo com a gaveta fechada. No celular, a gaveta ocupa a tela toda.
 */
import Button from "primevue/button";
import { computed, onBeforeUnmount, onMounted } from "vue";

import { useCosmos } from "@/stores/cosmos";

import CosmosActions from "./CosmosActions.vue";
import CosmosAlerts from "./CosmosAlerts.vue";
import CosmosAvatar from "./CosmosAvatar.vue";
import CosmosChat from "./CosmosChat.vue";
import CosmosHome from "./CosmosHome.vue";

const cosmos = useCosmos();
const title = computed(() => {
  if (cosmos.view === "alerts") return "Supervisão da equipe";
  if (cosmos.view === "chat") return cosmos.active?.title ?? "Nova conversa";
  return "Cosmos";
});

function onKey(event: KeyboardEvent) {
  if (event.key === "Escape" && cosmos.open) cosmos.toggle(false);
}
onMounted(() => {
  void cosmos.boot();
  window.addEventListener("keydown", onKey);
});
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKey);
  cosmos.disconnect();
});
</script>

<template>
  <transition name="dock">
    <aside v-if="cosmos.status?.can_use && cosmos.open" class="panel no-print" aria-label="Cosmos, assistente de IA">
      <!-- No início, os ícones ficam na linha do "Olá" (sem cabeçalho repetindo o nome e o símbolo). -->
      <header v-if="cosmos.view !== 'home'" class="panel__head">
        <Button icon="pi pi-arrow-left" text rounded size="small" aria-label="Voltar" @click="cosmos.view = 'home'" />
        <strong class="panel__title" :title="title">{{ title }}</strong>
        <CosmosActions />
      </header>
      <div class="panel__body">
        <CosmosChat v-if="cosmos.view === 'chat'" />
        <CosmosAlerts v-else-if="cosmos.view === 'alerts'" />
        <CosmosHome v-else />
      </div>
    </aside>
  </transition>
  <div v-if="cosmos.status?.can_use" class="cosmos no-print">
    <transition name="pop">
      <aside v-if="cosmos.peek && !cosmos.open" class="peek" :class="`peek--${cosmos.peek.severity}`">
        <button type="button" class="peek__close" aria-label="Fechar aviso" @click="cosmos.peek = null">
          <i class="pi pi-times" />
        </button>
        <div class="peek__head"><CosmosAvatar :size="22" /> <strong>Cosmos · supervisão</strong></div>
        <p :title="cosmos.peek.message ?? cosmos.peek.title">{{ cosmos.peek.message ?? cosmos.peek.title }}</p>
        <div class="peek__actions">
          <Button label="Ver alertas" size="small" text
                  @click="cosmos.toggle(true); cosmos.view = 'alerts'" />
          <Button label="Corrigir" icon="pi pi-sparkles" size="small" @click="cosmos.fixWithCosmos(cosmos.peek!)" />
        </div>
      </aside>
    </transition>

    <transition name="pop">
      <aside v-if="cosmos.digestPeek && !cosmos.open && !cosmos.peek" class="peek peek--info">
        <button type="button" class="peek__close" aria-label="Fechar aviso" @click="cosmos.digestPeek = null">
          <i class="pi pi-times" />
        </button>
        <div class="peek__head"><CosmosAvatar :size="22" /> <strong>Cosmos · resumo do dia</strong></div>
        <p>O resumo da equipe de ontem está pronto: quem fez o quê e o que precisa de correção.</p>
        <div class="peek__actions">
          <Button label="Abrir resumo" size="small" @click="cosmos.openDigest()" />
        </div>
      </aside>
    </transition>

  </div>
</template>

<style scoped>
.cosmos { position: fixed; right: 20px; bottom: 64px; z-index: 60; display: flex; flex-direction: column;
          align-items: flex-end; gap: 12px; pointer-events: none; }
.cosmos > * { pointer-events: auto; }
.panel { width: var(--cosmos-w, 400px); flex-shrink: 0; height: 100vh; height: 100dvh; position: sticky; top: 0; z-index: 25;
         display: flex; flex-direction: column; overflow: hidden; background: var(--surface-card);
         border-left: 1px solid var(--border); }
.panel__head { height: 48px; flex-shrink: 0; display: flex; align-items: center; gap: 8px; padding: 0 8px 0 12px; color: var(--text-strong);
               background: var(--surface-card); border-bottom: 1px solid var(--border); }
.panel__title { flex: 1; min-width: 0; font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.panel__body { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; }
.panel__body > * { flex: 1; min-height: 0; }
.peek { position: relative; width: min(320px, calc(100vw - 32px)); padding: 12px 14px; border-radius: var(--radius-lg);
        background: var(--surface-raised); border: 1px solid var(--border); border-left: 3px solid var(--warning);
        box-shadow: var(--shadow-lg); display: grid; gap: 6px; }
.peek--critical { border-left-color: var(--danger); }
.peek--info { border-left-color: var(--info); }
.peek__head { display: flex; gap: 8px; align-items: center; font-size: 12px; color: var(--text-strong); }
.peek p { margin: 0; font-size: 13px; color: var(--text-body); line-height: 1.45; padding-right: 12px;
          display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.peek__actions { display: flex; justify-content: flex-end; gap: 4px; flex-wrap: nowrap; }
.peek__actions :deep(.p-button) { white-space: nowrap; }
.peek__close { position: absolute; top: 6px; right: 6px; border: 0; background: none; color: var(--text-subtle); cursor: pointer; }
.dock-enter-active, .dock-leave-active { transition: width var(--dur-slow) var(--ease-out), opacity var(--dur-base) ease; }
.dock-enter-from, .dock-leave-to { width: 0; opacity: 0; }
.pop-enter-active, .pop-leave-active { transition: opacity var(--dur-base) ease, transform var(--dur-base) var(--ease-out); }
.pop-enter-from, .pop-leave-to { opacity: 0; transform: translateY(12px) scale(0.98); }
@media (max-width: 960px) {
  .cosmos { right: 12px; bottom: 12px; }
  .panel { position: fixed; inset: 0; z-index: 70; width: 100vw; border: 0; }
}
@media print { .cosmos, .panel { display: none; } }
</style>
