<script setup lang="ts">
/**
 * As decisões da OS, cada uma num diálogo curto:
 * - quote: manda o orçamento pelo link com senha (o Orçamento do sistema) e mostra link, senha e WhatsApp;
 * - approve: o cliente aprovou no balcão/telefone;
 * - close: sem conserto (técnico) ou recusado no balcão (cliente) → aguarda retirada até o prazo;
 * - deliver: quem retirou (e, feito o serviço, a conta a receber);
 * - discard: depois do prazo, com usuário e senha de quem autoriza;
 * - cancel: entrada por engano.
 */
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import Password from "primevue/password";
import SelectButton from "primevue/selectbutton";
import Textarea from "primevue/textarea";
import { computed, ref } from "vue";

import type { ProposalSent } from "@/api/proposals";
import { serviceOrdersApi } from "@/api/serviceOrders";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { useSession } from "@/stores/session";
import { date, money } from "@/utils/format";

export type ServiceOrderDialogMode = "quote" | "approve" | "close" | "deliver" | "discard" | "cancel";
const props = defineProps<{ ctx: FormActionContext; mode: ServiceOrderDialogMode }>();
const emit = defineEmits<{ done: [] }>();
const notify = useNotify();
const session = useSession();
const v = computed(() => props.ctx.values);

const CHANNELS = ["Balcão", "Telefone", "WhatsApp", "E-mail"].map((c) => ({ label: c, value: c }));
const OUTCOMES = [{ label: "Sem conserto", value: "no_repair" }, { label: "Cliente recusou", value: "declined" }];
const name = ref(String(v.value.customer_name ?? ""));
const channel = ref("Balcão");
const outcome = ref<"no_repair" | "declined">("no_repair");
const reason = ref("");
const document = ref("");
const repaired = computed(() => v.value.outcome === "repaired");
const billable = computed(() => repaired.value && !v.value.billed_at && Number(v.value.total) > 0 && session.hasModule("finance"));
const bill = ref(true);
const username = ref("");
const password = ref("");
const days = ref(15);
const installments = ref(1);
const quotePassword = ref("");
const link = ref<ProposalSent | null>(null);
const busy = ref(false);

async function run(action: () => Promise<unknown>, message: string) {
  busy.value = true;
  try {
    await action();
    notify.success(message);
    await props.ctx.reload();
    emit("done");
  } catch (error) {
    notify.error(error, "Não foi possível");
  } finally {
    busy.value = false;
  }
}

async function sendQuote() {
  busy.value = true;
  try {
    link.value = await serviceOrdersApi.sendQuote(props.ctx.id, { days: days.value, installments: installments.value,
                                                                  password: quotePassword.value.trim() || undefined });
    await props.ctx.reload();
  } catch (error) {
    notify.error(error, "Não foi possível gerar o orçamento");
  } finally {
    busy.value = false;
  }
}

const id = props.ctx.id;
const submit = {
  approve: () => run(() => serviceOrdersApi.approve(id, name.value, channel.value), "Aprovado: pode executar."),
  close: () => run(() => serviceOrdersApi.close(id, outcome.value, reason.value), "Encerrado: aguardando a retirada."),
  deliver: () => run(() => serviceOrdersApi.deliver(id, { to: name.value, document: document.value, bill: billable.value && bill.value }),
                     "Entrega registrada."),
  discard: () => run(() => serviceOrdersApi.discard(id, reason.value, { username: username.value, password: password.value }),
                     "Descarte registrado."),
  cancel: () => run(() => serviceOrdersApi.cancel(id, reason.value), "OS cancelada."),
};

async function copy(value: string, what: string) {
  try {
    await navigator.clipboard.writeText(value);
    notify.success(`${what} copiado`);
  } catch {
    notify.warn("Não deu para copiar: selecione e copie manualmente.");
  }
}
function whatsapp() {
  const phone = link.value?.phone ?? "";
  const number = phone.length >= 10 && !phone.startsWith("55") ? `55${phone}` : phone;
  window.open(`https://wa.me/${number}?text=${encodeURIComponent(link.value?.text ?? "")}`, "_blank", "noopener");
}
</script>

<template>
  <div class="dlg">
    <!-- Orçamento pelo link -->
    <template v-if="mode === 'quote'">
      <template v-if="link">
        <p class="ok"><i class="pi pi-check-circle" /> Orçamento pronto. Aprovado ou recusado no link, a OS anda sozinha.</p>
        <label class="field">Link
          <span class="row"><InputText :model-value="link.url" readonly fluid />
            <Button icon="pi pi-copy" severity="secondary" outlined aria-label="Copiar link" @click="copy(link.url, 'Link')" /></span>
        </label>
        <label class="field">Senha
          <span class="row"><InputText :model-value="link.password" readonly class="pwd" />
            <Button icon="pi pi-copy" severity="secondary" outlined aria-label="Copiar senha" @click="copy(link.password, 'Senha')" /></span>
        </label>
        <div class="actions">
          <Button label="Copiar mensagem" icon="pi pi-copy" severity="secondary" outlined @click="copy(link.text, 'Mensagem')" />
          <Button label="WhatsApp" icon="pi pi-whatsapp" severity="success" @click="whatsapp" />
          <Button label="Fechar" text @click="emit('done')" />
        </div>
      </template>
      <template v-else>
        <p class="muted">Vira um <b>Orçamento</b> com o diagnóstico e os itens ({{ money(v.total) }}). O cliente abre com a senha e
          aprova ou recusa; aprovado, a conta a receber nasce sozinha. Um link anterior desta OS deixa de valer.</p>
        <div class="grid grid--2">
          <label class="field"><span>Link vale por (dias)</span>
            <InputNumber v-model="days" :min="1" :max="365" show-buttons fluid /></label>
          <label class="field"><span>Parcelas do pagamento</span>
            <InputNumber v-model="installments" :min="1" :max="60" show-buttons fluid /></label>
        </div>
        <label class="field"><span>Senha do link <small>(opcional)</small></span>
          <InputText v-model="quotePassword" maxlength="20" placeholder="Deixe vazio para gerar uma senha automática"
                     autocomplete="off" fluid />
          <small class="hint">De 4 a 20 letras ou números. O cliente digita para abrir o orçamento.</small>
        </label>
        <div class="actions">
          <Button label="Cancelar" text @click="emit('done')" />
          <Button label="Gerar link do orçamento" icon="pi pi-send" :loading="busy" @click="sendQuote" />
        </div>
      </template>
    </template>

    <template v-else-if="mode === 'approve'">
      <p class="muted">O cliente aprovou o orçamento de <b>{{ money(v.total) }}</b> fora do link. Fica registrado quem e por onde.</p>
      <div class="grid">
        <label class="field">Quem aprovou <InputText v-model="name" maxlength="120" fluid /></label>
        <label class="field">Por onde
          <SelectButton v-model="channel" :options="CHANNELS" option-label="label" option-value="value" :allow-empty="false" size="small" />
        </label>
      </div>
      <div class="actions">
        <Button label="Cancelar" text @click="emit('done')" />
        <Button label="Aprovado" icon="pi pi-check" severity="success" :loading="busy" :disabled="name.trim().length < 3" @click="submit.approve" />
      </div>
    </template>

    <template v-else-if="mode === 'close'">
      <SelectButton v-model="outcome" :options="OUTCOMES" option-label="label" option-value="value" :allow-empty="false" />
      <label class="field">{{ outcome === "no_repair" ? "Por que não tem conserto" : "O que o cliente disse" }}
        <Textarea v-model="reason" rows="3" auto-resize fluid maxlength="500" />
      </label>
      <p class="muted">O objeto fica aguardando o cliente buscar por <b>{{ v.pickup_days }} dias</b>. Depois disso, pode ser
        descartado com autorização.</p>
      <div class="actions">
        <Button label="Voltar" text @click="emit('done')" />
        <Button label="Encerrar sem serviço" icon="pi pi-times-circle" severity="danger" :loading="busy"
                :disabled="reason.trim().length < 3" @click="submit.close" />
      </div>
    </template>

    <template v-else-if="mode === 'deliver'">
      <div class="grid">
        <label class="field">Quem retirou <InputText v-model="name" maxlength="120" fluid /></label>
        <label class="field"><span>CPF/RG <small>(opcional)</small></span> <InputText v-model="document" maxlength="20" fluid /></label>
      </div>
      <ul class="muted list">
        <li>Conferir os acessórios: {{ ((v.accessories as string[]) ?? []).join(", ") || "nenhum" }}.</li>
        <li v-if="repaired">As peças do orçamento saem do estoque.</li>
        <li v-if="repaired && v.billed_at">A conta a receber já foi gerada no aceite do orçamento.</li>
      </ul>
      <label v-if="billable" class="check"><Checkbox v-model="bill" binary /> Gerar a conta a receber de {{ money(v.total) }}</label>
      <div class="actions">
        <Button label="Cancelar" text @click="emit('done')" />
        <Button label="Registrar retirada" icon="pi pi-sign-out" :loading="busy" :disabled="name.trim().length < 3" @click="submit.deliver" />
      </div>
    </template>

    <template v-else-if="mode === 'discard'">
      <p class="muted">O prazo de retirada venceu em <b>{{ date(v.pickup_deadline) }}</b>. Descartar exige o usuário e a senha de
        quem autoriza (permissão de autorizar descarte).</p>
      <label class="field">Motivo e destino <Textarea v-model="reason" rows="2" auto-resize fluid maxlength="500"
                                                       placeholder="Ex.: não retirado; enviado à coleta de lixo eletrônico" /></label>
      <div class="grid">
        <label class="field">Usuário de quem autoriza <InputText v-model="username" autocomplete="off" fluid /></label>
        <label class="field">Senha <Password v-model="password" :feedback="false" toggle-mask fluid input-class="w" autocomplete="new-password" /></label>
      </div>
      <div class="actions">
        <Button label="Cancelar" text @click="emit('done')" />
        <Button label="Descartar" icon="pi pi-trash" severity="danger" :loading="busy"
                :disabled="reason.trim().length < 3 || !username || !password" @click="submit.discard" />
      </div>
    </template>

    <template v-else>
      <label class="field"><span>Motivo <small>(opcional)</small></span> <Textarea v-model="reason" rows="2" auto-resize fluid maxlength="500" /></label>
      <div class="actions">
        <Button label="Voltar" text @click="emit('done')" />
        <Button label="Cancelar OS" icon="pi pi-ban" severity="danger" :loading="busy" @click="submit.cancel" />
      </div>
    </template>
  </div>
</template>

<style scoped>
.dlg { display: flex; flex-direction: column; gap: 14px; width: min(560px, 86vw); }
.muted { margin: 0; color: var(--text-muted); font-size: 13px; line-height: 1.5; }
.list { padding-left: 18px; }
.ok { margin: 0; display: flex; gap: 8px; align-items: center; padding: 10px 12px; border-radius: 8px; font-size: 13px;
      background: color-mix(in srgb, var(--success) 12%, var(--surface-card)); color: var(--success-text); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); min-width: 0; }
.field small { font-weight: 400; }
.field small.hint { color: var(--text-subtle); }
.grid--2 { grid-template-columns: 1fr 1fr; }
@media (max-width: 480px) { .grid--2 { grid-template-columns: 1fr; } }
.row { display: flex; gap: 6px; }
.pwd { font: 700 17px/1 var(--font-mono, monospace); letter-spacing: 3px; width: 100%; }
.check { display: flex; gap: 8px; align-items: center; font-size: 13px; }
.actions { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; }
</style>
