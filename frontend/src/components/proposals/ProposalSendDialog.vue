<script setup lang="ts">
/**
 * Enviar o orçamento. Já enviado: mostra o link e a senha que valem (para mandar de novo) e, embaixo, "Recriar".
 * Recriar troca o link E a senha: o anterior para de abrir na hora (nada de vários links soltos por aí).
 * A senha pode ser gerada (8 letras/números fáceis de ler) ou digitada por quem envia.
 */
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import Textarea from "primevue/textarea";
import { computed, onMounted, ref } from "vue";

import { type ProposalSent, proposalsApi } from "@/api/proposals";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { date, dateTime } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const emit = defineEmits<{ done: [] }>();
const notify = useNotify();

const DAYS = [7, 15, 30, 60, 90].map((d) => ({ label: `${d} dias`, value: d }));
const loading = ref(true);
const current = ref<ProposalSent | null>(null);
const text = ref("");
const recreating = ref(false);
const days = ref(15);
const password = ref("");
const sending = ref(false);
const fresh = ref(false);
/** Aceito: o link é só para consultar; recriar não muda o aceite nem a validade. */
const accepted = computed(() => props.ctx.values.status === "accepted");

function show(link: ProposalSent) {
  current.value = link;
  text.value = link.text;
}

onMounted(async () => {
  try {
    const link = await proposalsApi.link(props.ctx.id);
    if (link.url) show(link as ProposalSent);
  } catch (error) {
    notify.error(error, "Não foi possível carregar o link");
  } finally {
    loading.value = false;
  }
});

async function generate() {
  sending.value = true;
  try {
    show(await proposalsApi.send(props.ctx.id, { days: days.value, password: password.value.trim() || undefined }));
    fresh.value = true;
    recreating.value = false;
    password.value = "";
    await props.ctx.reload();
  } catch (error) {
    notify.error(error, "Não foi possível gerar o link");
  } finally {
    sending.value = false;
  }
}

function whatsapp() {
  const phone = current.value?.phone ?? "";
  const number = phone.length >= 10 && !phone.startsWith("55") ? `55${phone}` : phone;
  window.open(`https://wa.me/${number}?text=${encodeURIComponent(text.value)}`, "_blank", "noopener");
}

async function copy(value: string, what: string) {
  try {
    await navigator.clipboard.writeText(value);
    notify.success(`${what} copiado`);
  } catch {
    notify.warn("Não deu para copiar: selecione e copie manualmente.");
  }
}
</script>

<template>
  <div class="send">
    <p v-if="loading" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando…</p>

    <!-- O link que vale agora -->
    <template v-else-if="current">
      <p class="state" :class="{ 'state--new': fresh }">
        <i :class="fresh ? 'pi pi-check-circle' : 'pi pi-send'" />
        <span v-if="fresh">Link novo pronto. O anterior já não abre mais.</span>
        <span v-else>Enviado em {{ dateTime(current.sent_at) }}<template v-if="current.viewed_at"> · visto em
          {{ dateTime(current.viewed_at) }}</template></span>
        <small v-if="accepted">Aceito em {{ dateTime(current.accepted_at) }} · o cliente vê só para consultar</small>
        <small v-else>Válido até {{ date(current.valid_until) }}</small>
      </p>
      <div class="grid">
        <label class="field">Link
          <span class="row">
            <InputText :model-value="current.url" readonly fluid />
            <Button icon="pi pi-copy" severity="secondary" outlined aria-label="Copiar link" title="Copiar link"
                    @click="copy(current.url, 'Link')" />
          </span>
        </label>
        <label class="field">Senha
          <span class="row">
            <InputText :model-value="current.password" readonly class="pwd" />
            <Button icon="pi pi-copy" severity="secondary" outlined aria-label="Copiar senha" title="Copiar senha"
                    @click="copy(current.password, 'Senha')" />
          </span>
        </label>
      </div>
      <label class="field">Mensagem
        <Textarea v-model="text" rows="4" auto-resize fluid />
      </label>
      <div class="actions">
        <Button label="Copiar mensagem" icon="pi pi-copy" severity="secondary" outlined @click="copy(text, 'Mensagem')" />
        <Button label="WhatsApp" icon="pi pi-whatsapp" severity="success" @click="whatsapp" />
      </div>
    </template>

    <!-- Gerar (primeira vez) ou recriar -->
    <section v-if="!loading" class="make" :class="{ 'make--open': !current || recreating }">
      <button v-if="current && !recreating" type="button" class="make__toggle" @click="recreating = true">
        <i class="pi pi-refresh" /> Recriar link e senha
      </button>
      <template v-else>
        <h4>{{ current ? "Recriar link e senha" : "Gerar link e senha" }}</h4>
        <p class="muted">
          <template v-if="current"><b>O link e a senha atuais param de funcionar</b> assim que o novo for gerado.</template>
          <template v-else-if="accepted">O cliente abre com a senha e vê o que aceitou (só para consultar). O aceite não muda.</template>
          <template v-else>O cliente abre no celular ou no computador, digita a senha, escolhe a opção e aceita.</template>
        </p>
        <div class="grid">
          <label v-if="!accepted" class="field">Vale por
            <Select v-model="days" :options="DAYS" option-label="label" option-value="value" fluid />
          </label>
          <label class="field">Senha <small>(opcional)</small>
            <InputText v-model="password" maxlength="20" placeholder="Vazio = gerada automaticamente" autocomplete="off" fluid />
            <small>De 4 a 20 letras ou números. Maiúscula e minúscula tanto faz.</small>
          </label>
        </div>
        <div class="actions">
          <Button v-if="current" label="Voltar" text @click="recreating = false; password = ''" />
          <Button :label="current ? 'Gerar novo link e senha' : 'Gerar link e senha'" icon="pi pi-key" :loading="sending"
                  :severity="current ? 'danger' : undefined" @click="generate" />
        </div>
      </template>
    </section>

    <div v-if="!loading" class="actions actions--end">
      <Button label="Fechar" text severity="secondary" @click="emit('done')" />
    </div>
  </div>
</template>

<style scoped>
.send { display: flex; flex-direction: column; gap: 14px; width: min(580px, 86vw); }
.muted { margin: 0; color: var(--text-muted); font-size: 13px; line-height: 1.5; }
.state { margin: 0; display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; padding: 10px 12px; border-radius: 8px;
         background: var(--surface-sunken); font-size: 13px; color: var(--text-body); }
.state i { color: var(--text-brand); }
.state small { margin-left: auto; color: var(--text-muted); }
.state--new { background: color-mix(in srgb, var(--success) 12%, var(--surface-card)); color: var(--success-text); }
.state--new i { color: var(--success-text); }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); min-width: 0; }
.field small { font-weight: 400; }
.row { display: flex; gap: 6px; }
.pwd { font: 700 17px/1 var(--font-mono, monospace); letter-spacing: 3px; width: 100%; }
.actions { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; }
.make { border-top: 1px solid var(--border-subtle); padding-top: 12px; display: flex; flex-direction: column; gap: 12px; }
.make h4 { margin: 0; font: 600 14px var(--font-sans); color: var(--text-strong); }
.make__toggle { align-self: flex-start; border: 0; background: none; padding: 0; cursor: pointer; color: var(--text-brand);
                font: 500 13px var(--font-sans); display: inline-flex; gap: 6px; align-items: center; }
.actions--end { border-top: 1px solid var(--border-subtle); padding-top: 10px; }
@media (max-width: 600px) { .grid { grid-template-columns: 1fr; } }
</style>
