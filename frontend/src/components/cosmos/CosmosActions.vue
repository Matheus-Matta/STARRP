<script setup lang="ts">
/** Ícones de ação da gaveta da Cosmos: alertas da equipe (quem supervisiona), nova conversa e fechar. A conexão só
 *  aparece quando cai (ponto amarelo com "conectando…"/"reconectando…" no título). */
import Button from "primevue/button";
import { computed } from "vue";

import { useCosmos } from "@/stores/cosmos";

const cosmos = useCosmos();
const alertsCount = computed(() => cosmos.status?.open_alerts ?? 0);
const offline = computed(() => (cosmos.connection === "connecting" ? "Conectando…" : "Reconectando…"));
</script>

<template>
  <div class="actions">
    <span v-if="cosmos.connection !== 'on'" class="dot" :title="offline" :aria-label="offline" />
    <!-- O contador fica FORA do botão (o botão corta o que passa da borda dele). -->
    <span v-if="cosmos.status?.can_supervise" class="badge-host">
      <Button icon="pi pi-shield" text rounded size="small" aria-label="Alertas da equipe" title="Alertas da equipe"
              @click="cosmos.view = 'alerts'" />
      <span v-if="alertsCount" class="badge">{{ alertsCount > 99 ? "99+" : alertsCount }}</span>
    </span>
    <Button icon="pi pi-pen-to-square" text rounded size="small" aria-label="Nova conversa" title="Nova conversa"
            @click="cosmos.newConversation()" />
    <Button icon="pi pi-times" text rounded size="small" aria-label="Fechar" title="Fechar" @click="cosmos.toggle(false)" />
  </div>
</template>

<style scoped>
.actions { display: flex; align-items: center; gap: 2px; flex-shrink: 0; }
.dot { width: 7px; height: 7px; margin-right: 4px; border-radius: 50%; background: var(--warning); }
.badge-host { position: relative; display: inline-flex; }
.badge { position: absolute; z-index: 2; pointer-events: none; top: 0; right: -2px; min-width: 16px; height: 16px; padding: 0 4px;
         border-radius: 9px; background: var(--danger); color: #fff; font: 700 9.5px/16px var(--font-sans); text-align: center;
         box-shadow: 0 0 0 2px var(--surface-card); }
</style>
