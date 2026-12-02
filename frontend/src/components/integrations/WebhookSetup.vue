<script setup lang="ts">
/** O endereço do webhook da integração (para colar no serviço) e o passo a passo do que preencher lá. */
import Button from "primevue/button";

import { useNotify } from "@/composables/useNotify";

const props = defineProps<{ kind: string; url: string; ready: boolean }>();
const notify = useNotify();

const HELP: Record<string, { where: string; steps: string[] }> = {
  asaas: { where: "Asaas → Integrações → Webhooks → Adicionar webhook", steps: [
    "URL do webhook: o endereço acima.",
    "Versão da API: v3. Tipo de envio: sequencial. Webhook ativado e fila de sincronização ativada.",
    "Token de autenticação: invente um e cole o MESMO no campo \"Token do webhook\" desta integração (Editar).",
    "Eventos de cobrança: PAYMENT_RECEIVED, PAYMENT_CONFIRMED, PAYMENT_RECEIVED_IN_CASH e PAYMENT_DELETED.",
  ] },
  stripe: { where: "Stripe → Desenvolvedores → Webhooks → Adicionar destino", steps: [
    "URL do endpoint: o endereço acima.",
    "Eventos: invoice.paid, invoice.voided e invoice.marked_uncollectible.",
    "Depois de salvar, copie o \"Segredo de assinatura\" (whsec_...) e cole no campo \"Segredo do webhook\" daqui (Editar).",
  ] },
  shopify: { where: "Shopify → Configurações → Notificações → Webhooks", steps: [
    "URL: o endereço acima, formato JSON.",
    "O segredo do app (client secret) vai no campo \"Segredo do app para webhooks\" daqui (Editar).",
  ] },
};

async function copy() {
  try {
    await navigator.clipboard.writeText(props.url);
    notify.success("Endereço do webhook copiado");
  } catch {
    window.prompt("Copie o endereço do webhook:", props.url);
  }
}
</script>

<template>
  <div class="wh">
    <h5><i class="pi pi-bolt" /> Webhook (avisos de pagamento)
      <span :class="ready ? 'ok' : 'bad'">{{ ready ? "token/segredo guardado" : "falta o token/segredo" }}</span></h5>
    <div class="wh__url"><code>{{ url }}</code>
      <Button icon="pi pi-copy" label="Copiar" size="small" text @click="copy" /></div>
    <template v-if="HELP[kind]">
      <small class="muted">{{ HELP[kind]!.where }}:</small>
      <ol><li v-for="step in HELP[kind]!.steps" :key="step">{{ step }}</li></ol>
    </template>
  </div>
</template>

<style scoped>
.wh { display: flex; flex-direction: column; gap: 6px; padding: 10px 12px; border: 1px dashed var(--border);
      border-radius: 8px; font-size: 13px; }
.wh h5 { display: flex; gap: 8px; align-items: center; margin: 0; font-size: 12px; text-transform: uppercase;
         letter-spacing: 0.04em; color: var(--text-muted); }
.wh h5 span { font-weight: 500; text-transform: none; letter-spacing: 0; }
.ok { color: var(--success-text); }
.bad { color: var(--warning-text, var(--danger-text)); }
.wh ol { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; }
.wh__url { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.wh__url code { padding: 4px 8px; border-radius: 6px; background: var(--surface-sunken); word-break: break-all; font-size: 12px; }
.muted { color: var(--text-muted); font-size: 12.5px; }
</style>
