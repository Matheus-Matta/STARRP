<script setup lang="ts">
/**
 * Mandar o comprovante da venda ao cliente: pelo WhatsApp de quem atende (wa.me, sem integração) ou pelas
 * integrações ligadas (StarChats e E-mail). O texto é o modelo "Comprovante da compra" da conta.
 */
import { useQuery } from "@tanstack/vue-query";
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Textarea from "primevue/textarea";
import { computed, ref, watch } from "vue";

import { loyaltyApi } from "@/api/loyalty";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { whatsappLink } from "@/utils/loyalty";

const props = defineProps<{ ctx: FormActionContext }>();
const notify = useNotify();
const query = useQuery({ queryKey: ["receipt-message", props.ctx.id], queryFn: () => loyaltyApi.receipt(props.ctx.id), gcTime: 0 });
const text = ref("");
const phone = ref("");
watch(() => query.data.value, (d) => {
  if (!d) return;
  text.value = d.text;
  phone.value = d.phone;
}, { immediate: true });
const link = computed(() => whatsappLink(phone.value, text.value));
const reach = (channel: "email" | "whatsapp") => (channel === "email" ? query.data.value?.email : query.data.value?.phone) ?? "";

const sending = ref("");
async function send(id: string, name: string) {
  sending.value = id;
  try {
    const [result] = await loyaltyApi.sendReceipt(props.ctx.id, id);
    if (result?.status === "sent") notify.success("Comprovante enviado", `${name}: ${result.to}`);
    else notify.warn("Comprovante não enviado", result?.error || "Confira o contato do cliente.");
  } catch (error) {
    notify.error(error, "Comprovante não enviado");
  } finally {
    sending.value = "";
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(text.value);
    notify.success("Comprovante copiado");
  } catch {
    notify.warn("Não deu para copiar: selecione e copie manualmente.");
  }
}
</script>

<template>
  <div class="srd">
    <p v-if="query.isError.value" class="error">{{ (query.error.value as Error)?.message ?? "Não foi possível montar o comprovante." }}</p>
    <p v-else-if="!query.data.value" class="muted">Carregando…</p>
    <template v-else>
      <div class="field">
        <label for="srd-phone">WhatsApp</label>
        <InputText id="srd-phone" v-model="phone" inputmode="tel" placeholder="Com DDD. Vazio: escolha a conversa no WhatsApp" fluid />
      </div>
      <div class="field">
        <label for="srd-text">Mensagem</label>
        <Textarea id="srd-text" v-model="text" rows="9" auto-resize fluid />
      </div>
      <div class="actions">
        <Button label="Copiar" icon="pi pi-copy" severity="secondary" outlined @click="copy" />
        <a :href="link" target="_blank" rel="noopener" class="p-button p-component wa"><i class="pi pi-whatsapp" /> Abrir no WhatsApp</a>
      </div>
      <div v-if="query.data.value.channels.length" class="auto">
        <small>Ou mande direto, com o texto do modelo:</small>
        <Button v-for="c in query.data.value.channels" :key="c.id" :label="`Enviar por ${c.name}`" size="small" severity="secondary" outlined
                :icon="c.channel === 'email' ? 'pi pi-envelope' : 'pi pi-whatsapp'" :loading="sending === c.id"
                :disabled="!reach(c.channel) || sending !== ''"
                :title="reach(c.channel) || (c.channel === 'email' ? 'Cliente sem e-mail no cadastro' : 'Cliente sem telefone no cadastro')"
                @click="send(c.id, c.name)" />
      </div>
    </template>
  </div>
</template>

<style scoped>
.srd { display: flex; flex-direction: column; gap: 12px; min-width: min(520px, 100%); }
.srd p { margin: 0; font-size: 13px; }
.muted { color: var(--text-muted); }
.error { color: var(--danger-text); }
.field { display: flex; flex-direction: column; gap: 4px; }
.field label { font-size: 12.5px; font-weight: 600; color: var(--text-muted); }
.actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.wa { display: inline-flex; gap: 8px; align-items: center; background: #1fa855; border-color: #1fa855; color: #fff; text-decoration: none; }
.auto { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding-top: 12px; border-top: 1px solid var(--border-subtle); }
.auto small { width: 100%; color: var(--text-muted); font-size: 12px; }
</style>
