<script setup lang="ts">
/**
 * Parcelas do título (contas a pagar/receber) com a BAIXA na própria linha.
 *
 * "Baixar" abre: conta (de onde sai/entra o dinheiro), valor (já vem o saldo),
 * juros, multa, desconto e data. Pagar menos que o saldo deixa a parcela
 * "paga parcialmente". Vencida: multa e juros do título já vêm preenchidos.
 * Com cliente/fornecedor: usar o crédito dele (pago a mais antes) e aceitar
 * valor acima do saldo (o que passar vira crédito). O título novo ainda não
 * tem parcelas: elas nascem ao salvar.
 *
 * "Editar parcelas" (título lançado à mão, em aberto): vencimento, valor e desconto das parcelas SEM baixa,
 * incluir e tirar parcela. As que já têm baixa ficam como estão; a soma fecha o total do título.
 *
 * "Gerar cobrança" (a receber, com uma integração de cobrança ativa — Stripe ou Asaas): cria o boleto/fatura
 * pelo saldo da parcela e mostra o link para mandar ao cliente. O pagamento dá a baixa sozinho (webhook).
 */
import Button from "primevue/button";
import DatePicker from "primevue/datepicker";
import Dialog from "primevue/dialog";
import Checkbox from "primevue/checkbox";
import InputText from "primevue/inputtext";
import InputNumber from "primevue/inputnumber";
import { computed, onMounted, ref } from "vue";

import { type Charge, type ChargeOption, financeApi } from "@/api/operations";
import InstallmentPlanEditor from "@/components/finance/InstallmentPlanEditor.vue";
import { useNotify } from "@/composables/useNotify";
import { date, money } from "@/utils/format";
import { type EditableRow, fromCents, toCents, toPlan } from "@/utils/installmentPlan";

import RelationSelect from "./RelationSelect.vue";

type Installment = {
  id: string; number: number; due_date: string; amount: string; paid_amount: string; paid_at: string | null;
  status: string; balance?: string; interest: string; fine: string; discount: string; due_time?: string | null;
  late?: { days_late: number; fine: string; interest: string; updated_balance: string };
  charges?: Charge[];
};

const props = defineProps<{ context?: Record<string, unknown> }>();
const emit = defineEmits<{ changed: [] }>();
const model = defineModel<Installment[] | null>({ default: () => [] });
const notify = useNotify();

const STATUS: Record<string, [string, string]> = {
  open: ["Em aberto", "pill--info"], partial: ["Parcial", "pill--warning"], paid: ["Paga", "pill--success"],
  cancelled: ["Cancelada", "pill--neutral"],
};
const receivable = computed(() => props.context?.kind === "receivable");
const rows = computed(() => model.value ?? []);
const today = new Date().toLocaleDateString("sv-SE");
const overdue = (row: Installment) => ["open", "partial"].includes(row.status) && row.due_date < today;
const balanceOf = (row: Installment) => Number(row.balance ?? Number(row.amount) - Number(row.paid_amount));

const settling = ref<Installment | null>(null);
const form = ref({ financial_account: null as string | null, amount: 0, interest: 0, fine: 0, discount: 0, date: new Date(),
                   useCredit: false, allowExcess: false, excessToNext: true });
const saving = ref(false);
const credit = ref(0);
const total = computed(() => form.value.amount);
/** O que falta pagar com os encargos digitados e o crédito usado. */
const due = computed(() => {
  if (!settling.value) return 0;
  const owed = balanceOf(settling.value) + form.value.interest + form.value.fine - form.value.discount;
  return Math.max(owed - (form.value.useCredit ? Math.min(credit.value, owed) : 0), 0);
});
/** Pagou a mais: o que passa abate as próximas parcelas em aberto (sem boleto esperando pagamento), na ordem. */
const nextRows = computed(() => rows.value.filter((r) => settling.value && r.number > settling.value.number && openRow(r) && !pendingCharge(r)));
const excess = computed(() => Math.max(Number((form.value.amount - due.value).toFixed(2)), 0));
const spread = computed(() => {
  let left = excess.value;
  return nextRows.value.flatMap((row) => {
    const part = Math.min(left, balanceOf(row));
    left = Number((left - part).toFixed(2));
    return part > 0 ? [`${row.number}ª: ${money(part)}`] : [];
  });
});
const hasParty = computed(() => Boolean(props.context?.customer || props.context?.supplier));

function open(row: Installment) {
  settling.value = row;
  const fine = Number(row.late?.fine ?? 0);
  const interest = Number(row.late?.interest ?? 0);
  form.value = { financial_account: form.value.financial_account, amount: balanceOf(row) + fine + interest, interest, fine,
                 discount: 0, date: new Date(), useCredit: false, allowExcess: false, excessToNext: true };
  credit.value = 0;
  if (hasParty.value) {
    void financeApi.credit(row.id).then((r) => { credit.value = Number(r.credit); }).catch(() => undefined);
  }
}

function toggleCredit() {
  form.value.amount = Number(due.value.toFixed(2));
}

const undoing = ref<Installment | null>(null);
const reason = ref("");
async function undo() {
  if (!undoing.value) return;
  saving.value = true;
  try {
    await financeApi.unsettle(undoing.value.id, reason.value.trim());
    notify.success("Baixa desfeita", "O dinheiro voltou por lançamento inverso.");
    undoing.value = null;
    emit("changed");
  } catch (error) {
    notify.error(error, "Não foi possível desfazer a baixa");
  } finally {
    saving.value = false;
  }
}

/* Edição das parcelas sem baixa. */
const locked = (row: Installment) => Number(row.paid_amount) > 0 || row.status !== "open";
const canReplan = computed(() => {
  const c = props.context ?? {};
  return Boolean(c.id) && !c.sale && !c.payment && !c.inbound_nfe && ["open", "partial"].includes(String(c.status))
    && rows.value.some((r) => !locked(r));
});
const fixedRows = computed(() => rows.value.filter(locked));
const replanTarget = computed(() => fromCents(toCents(props.context?.total)
  - fixedRows.value.reduce((acc, r) => acc + toCents(r.amount), 0)));
const replanning = ref(false);
const plan = ref<EditableRow[]>([]);
const editor = ref<{ valid: boolean } | null>(null);
function startReplan() {
  plan.value = rows.value.filter((r) => !locked(r))
    .map((r) => ({ id: r.id, due_date: r.due_date, amount: Number(r.amount), discount: Number(r.discount) }));
  replanning.value = true;
}
async function saveReplan() {
  saving.value = true;
  try {
    await financeApi.replanTitle(String(props.context?.id), toPlan(plan.value));
    notify.success("Parcelas atualizadas");
    replanning.value = false;
    emit("changed");
  } catch (error) {
    notify.error(error, "Não foi possível salvar as parcelas");
  } finally {
    saving.value = false;
  }
}

/* Cobrança pelo Stripe ou Asaas (integrações com `charges`). */
const chargeOptions = ref<ChargeOption[]>([]);
onMounted(() => {
  if (receivable.value) void financeApi.chargeOptions().then((r) => { chargeOptions.value = r.filter((o) => !o.pending); }).catch(() => undefined);
});
const openRow = (row: Installment) => ["open", "partial"].includes(row.status);
/* "Enviar ao cliente" por e-mail/WhatsApp (integrações E-mail SMTP e StarChats). */
const messageChannels = ref<string[]>([]);
onMounted(() => {
  if (receivable.value) void financeApi.messageOptions().then((r) => { messageChannels.value = r.map((o) => o.channel); }).catch(() => undefined);
});
const canNotify = (row: Installment) => receivable.value && messageChannels.value.length > 0 && openRow(row)
  && Boolean(props.context?.customer);
const notifying = ref<string | null>(null);
async function notifyCustomer(row: Installment) {
  notifying.value = row.id;
  try {
    const results = await financeApi.notifyCustomer(row.id);
    const how = (c: string) => (c === "email" ? "e-mail" : "WhatsApp");
    const ok = results.filter((r) => r.status === "sent");
    const bad = results.filter((r) => r.status !== "sent");
    if (ok.length) notify.success("Enviado ao cliente", ok.map((r) => `${how(r.channel)}: ${r.to}`).join(" · "));
    if (bad.length) notify.error(new Error(bad.map((r) => `${how(r.channel)}: ${r.error || "não enviado"}`).join(" · ")), "Não foi enviado");
    emit("changed");
  } catch (error) {
    notify.error(error, "Não foi possível enviar ao cliente");
  } finally {
    notifying.value = null;
  }
}
const pendingCharge = (row: Installment) => row.charges?.find((c) => c.status === "pending");
const lastCharge = (row: Installment) => pendingCharge(row) ?? row.charges?.find((c) => c.status === "paid");
/* Só integração conectada (ativa, com as regras salvas) gera boleto: sem ela, nada de boleto na parcela. */
const canCharge = (row: Installment) => receivable.value && chargeOptions.value.length > 0 && openRow(row)
  && !pendingCharge(row) && Boolean(props.context?.customer);
const choosing = ref<Installment | null>(null);
const charging = ref<string | null>(null);
function startCharge(row: Installment) {
  const options = chargeOptions.value;
  if (options.length > 1 && !options.some((o) => o.is_default)) choosing.value = row;
  else void makeCharge(row);
}
async function makeCharge(row: Installment, integration?: string) {
  choosing.value = null;
  charging.value = row.id;
  try {
    await financeApi.charge(row.id, integration);
    notify.success("Cobrança gerada", "Copie o link e mande ao cliente; o pagamento dá a baixa sozinho.");
    emit("changed");
  } catch (error) {
    notify.error(error, "Não foi possível gerar a cobrança");
  } finally {
    charging.value = null;
  }
}
async function copyLink(charge: Charge) {
  try {
    await navigator.clipboard.writeText(charge.url);
    notify.success("Link copiado");
  } catch {
    window.prompt("Copie o link da cobrança:", charge.url);
  }
}
/** O boleto/fatura anexado ao título (o arquivo guardado no sistema, não o link do serviço). */
async function openDocument(charge: Charge) {
  if (!charge.document || !props.context?.id) return;
  try {
    const response = await financeApi.attachmentFile(String(props.context.id), charge.document);
    const url = URL.createObjectURL(new Blob([response.data], { type: "application/pdf" }));
    window.open(url, "_blank", "noopener");
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    notify.error(error, "Não foi possível abrir o boleto");
  }
}
const attaching = ref<string | null>(null);
async function attachDocument(row: Installment, charge: Charge) {
  attaching.value = charge.id;
  try {
    await financeApi.attachChargeDocument(row.id, charge.id);
    notify.success("Boleto anexado ao título");
    emit("changed");
  } catch (error) {
    notify.error(error, "Não foi possível anexar o PDF");
  } finally {
    attaching.value = null;
  }
}
/** Excluir o boleto (`redo` = false) ou refazer (exclui e gera outro na mesma integração). */
const cancelling = ref<{ row: Installment; charge: Charge; redo: boolean } | null>(null);
async function cancelCharge() {
  if (!cancelling.value || saving.value) return;
  saving.value = true;
  const { row, charge, redo } = cancelling.value;
  try {
    if (redo) await financeApi.recharge(row.id);
    else await financeApi.cancelCharge(row.id, charge.id);
    notify.success(redo ? "Boleto refeito" : "Boleto excluído", redo ? "O novo boleto já está anexado ao título." : undefined);
    cancelling.value = null;
    emit("changed");
  } catch (error) {
    notify.error(error, redo ? "Não foi possível refazer o boleto" : "Não foi possível excluir o boleto");
    emit("changed");  // refazer pode ter excluído o antigo antes de falhar: mostra o estado real
  } finally {
    saving.value = false;
  }
}

async function settle() {
  if (!settling.value) return;
  if (!form.value.financial_account && form.value.amount > 0) return notify.warn("Escolha a conta.");
  saving.value = true;
  try {
    await financeApi.settle(settling.value.id, {
      financial_account: form.value.financial_account, amount: form.value.amount.toFixed(2),
      interest: form.value.interest.toFixed(2), fine: form.value.fine.toFixed(2), discount: form.value.discount.toFixed(2),
      date: form.value.date.toLocaleDateString("sv-SE"), use_credit: form.value.useCredit,
      allow_excess: form.value.allowExcess, excess_to_next: form.value.excessToNext && nextRows.value.length > 0,
    });
    notify.success(receivable.value ? "Recebimento registrado" : "Pagamento registrado");
    settling.value = null;
    emit("changed");
  } catch (error) {
    notify.error(error, "Não foi possível dar baixa");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="installments">
    <p v-if="!rows.length" class="muted empty">As parcelas são geradas ao salvar, pelo total e pelo nº de parcelas.</p>
    <div v-if="canReplan" class="bar">
      <Button label="Editar parcelas" icon="pi pi-pencil" size="small" severity="secondary" outlined @click="startReplan" />
    </div>
    <div v-if="rows.length" class="table" role="table">
      <div class="row head" role="row">
        <span>Nº</span><span>Vencimento</span><span class="right">Valor</span><span class="right">Pago</span>
        <span class="right">Saldo</span><span>Situação</span><span />
      </div>
      <div v-for="row in rows" :key="row.id" class="row" role="row" :class="{ overdue: overdue(row) }">
        <span class="num">{{ row.number }}</span>
        <span>{{ date(row.due_date) }}<small v-if="row.due_time" class="muted"> {{ row.due_time.slice(0, 5) }}</small>
          <small v-if="overdue(row)" class="late">vencida{{ row.late?.days_late ? ` há ${row.late.days_late} d` : "" }}</small></span>
        <span class="right num">{{ money(row.amount) }}<small v-if="Number(row.discount) > 0" class="disc">
          − {{ money(row.discount) }} desc.</small></span>
        <span class="right">{{ money(row.paid_amount) }}</span>
        <strong class="right">{{ money(balanceOf(row)) }}</strong>
        <span><span class="pill" :class="STATUS[row.status]?.[1]">{{ STATUS[row.status]?.[0] ?? row.status }}</span></span>
        <Button v-if="['open', 'partial'].includes(row.status)" :label="receivable ? 'Receber' : 'Pagar'" icon="pi pi-check"
                size="small" severity="secondary" outlined @click="open(row)" />
        <span v-else class="paid muted"><small>{{ row.paid_at ? date(row.paid_at) : "" }}</small></span>
        <Button v-if="Number(row.paid_amount) > 0" class="undo" label="Desfazer baixa" icon="pi pi-undo" size="small" severity="danger"
                text @click="undoing = row; reason = ''" />
        <div v-if="lastCharge(row) || canCharge(row) || canNotify(row)" class="charge">
          <template v-for="c in [lastCharge(row)]" :key="c?.id ?? 'none'">
            <template v-if="c">
              <span class="pill" :class="c.status === 'paid' ? 'pill--success' : 'pill--info'">
                {{ c.integration_name }}: {{ c.status === "paid" ? `paga ${c.paid_at ? date(c.paid_at) : ""}` : `aguardando ${money(c.amount)}` }}
              </span>
              <small v-if="c.note && c.status === 'paid'" class="muted">{{ c.note }}</small>
              <Button v-if="c.document" label="Boleto" icon="pi pi-paperclip" size="small" text
                      title="PDF anexado ao título (Anexos)" @click="openDocument(c)" />
              <Button v-else-if="c.pdf_url && c.status !== 'cancelled'" label="Anexar PDF" icon="pi pi-paperclip" size="small"
                      text severity="warn" :loading="attaching === c.id" title="O PDF não entrou no título: tentar de novo"
                      @click="attachDocument(row, c)" />
              <template v-if="c.status === 'pending'">
                <Button label="Copiar link" icon="pi pi-copy" size="small" text @click="copyLink(c)" />
                <a :href="c.url" target="_blank" rel="noopener noreferrer" class="link"><i class="pi pi-external-link" /> Abrir</a>
                <a v-if="c.pdf_url" :href="c.pdf_url" target="_blank" rel="noopener noreferrer" class="link">
                  <i class="pi pi-file-pdf" /> PDF</a>
                <Button label="Refazer boleto" icon="pi pi-refresh" size="small" text
                        @click="cancelling = { row, charge: c, redo: true }" />
                <Button label="Excluir boleto" icon="pi pi-trash" size="small" severity="danger" text
                        @click="cancelling = { row, charge: c, redo: false }" />
              </template>
            </template>
          </template>
          <Button v-if="canCharge(row)" label="Gerar cobrança" icon="pi pi-send" size="small" severity="secondary" outlined
                  :loading="charging === row.id" @click="startCharge(row)" />
          <Button v-if="canNotify(row)" label="Enviar ao cliente" size="small" text :loading="notifying === row.id"
                  :icon="messageChannels.includes('whatsapp') ? 'pi pi-whatsapp' : 'pi pi-envelope'"
                  :title="`Manda agora a cobrança${overdue(row) ? ' (aviso de atraso)' : ''} por ${messageChannels.map((c) => c === 'email' ? 'e-mail' : 'WhatsApp').join(' e ')}`"
                  @click="notifyCustomer(row)" />
        </div>
      </div>
    </div>

    <Dialog :visible="settling !== null" modal :header="`${receivable ? 'Receber' : 'Pagar'} parcela ${settling?.number}`"
            :style="{ width: 'min(440px, calc(100vw - 24px))' }" @update:visible="settling = null">
      <div class="grid-form">
        <div class="field full">
          <label>{{ receivable ? "Entra na conta" : "Sai da conta" }}<span class="req">*</span></label>
          <RelationSelect v-model="form.financial_account" :relation="{ endpoint: '/finance/accounts/', params: { is_active: 'true' } }" />
        </div>
        <div class="field span-3"><label>Valor</label>
          <InputNumber v-model="form.amount" mode="currency" currency="BRL" locale="pt-BR" :min="0" highlight-on-focus placeholder="R$ 0,00" fluid /></div>
        <div class="field span-3"><label>Data</label>
          <DatePicker v-model="form.date" date-format="dd/mm/yy" show-icon fluid /></div>
        <div class="field"><label>Juros</label><InputNumber v-model="form.interest" mode="currency" currency="BRL" locale="pt-BR" :min="0" highlight-on-focus placeholder="R$ 0,00" fluid /></div>
        <div class="field"><label>Multa</label><InputNumber v-model="form.fine" mode="currency" currency="BRL" locale="pt-BR" :min="0" highlight-on-focus placeholder="R$ 0,00" fluid /></div>
        <div class="field"><label>Desconto</label><InputNumber v-model="form.discount" mode="currency" currency="BRL" locale="pt-BR" :min="0" highlight-on-focus placeholder="R$ 0,00" fluid /></div>
      </div>
      <div v-if="hasParty || nextRows.length" class="options">
        <label v-if="nextRows.length" class="check"><Checkbox v-model="form.excessToNext" binary />
          Valor acima do saldo abate as próximas parcelas</label>
        <p v-if="form.excessToNext && spread.length" class="spread">Vai abater {{ spread.join(" · ") }}</p>
        <label v-if="credit > 0" class="check"><Checkbox v-model="form.useCredit" binary @change="toggleCredit" />
          Usar o crédito de {{ money(credit) }} (pago a mais antes)</label>
        <label v-if="hasParty" class="check"><Checkbox v-model="form.allowExcess" binary />
          {{ nextRows.length ? "O que sobrar das parcelas" : "Valor acima do saldo" }} vira crédito {{ receivable ? "do cliente" : "com o fornecedor" }}</label>
      </div>
      <p class="hint muted">
        Saldo da parcela: {{ settling ? money(balanceOf(settling)) : "" }}
        <template v-if="settling?.late?.days_late"> · {{ settling.late.days_late }} dias de atraso: multa e juros do título já preenchidos</template>
        · a pagar agora: {{ money(due) }} · menos que isso deixa a parcela parcial.
      </p>
      <template #footer>
        <Button label="Cancelar" severity="secondary" text @click="settling = null" />
        <Button :label="`Confirmar ${money(total)}`" icon="pi pi-check" :loading="saving" @click="settle" />
      </template>
    </Dialog>

    <Dialog :visible="replanning" modal header="Editar parcelas" :style="{ width: 'min(760px, calc(100vw - 24px))' }"
            @update:visible="replanning = false">
      <p class="muted">Mude vencimento, valor ou desconto, inclua ou tire parcelas. A soma precisa fechar o total do título.</p>
      <p v-if="fixedRows.length" class="muted fixed">
        Com baixa (não mudam): {{ fixedRows.map((r) => `${r.number}ª ${money(r.amount)}`).join(" · ") }}
        — as editáveis somam {{ money(replanTarget) }}.
      </p>
      <InstallmentPlanEditor ref="editor" v-model="plan" :target="Number(replanTarget)" />
      <template #footer>
        <Button label="Cancelar" severity="secondary" text @click="replanning = false" />
        <Button label="Salvar parcelas" icon="pi pi-check" :loading="saving" :disabled="!editor?.valid" @click="saveReplan" />
      </template>
    </Dialog>

    <Dialog :visible="choosing !== null" modal :header="`Cobrar a parcela ${choosing?.number} por`"
            :style="{ width: 'min(380px, calc(100vw - 24px))' }" @update:visible="choosing = null">
      <div class="choose">
        <Button v-for="o in chargeOptions" :key="o.id" :label="o.name" severity="secondary" outlined
                @click="choosing && makeCharge(choosing, o.id)" />
      </div>
    </Dialog>

    <Dialog :visible="cancelling !== null" modal :header="cancelling?.redo ? 'Refazer o boleto' : 'Excluir o boleto'"
            :style="{ width: 'min(440px, calc(100vw - 24px))' }" @update:visible="cancelling = null">
      <p class="muted">O boleto atual é excluído no {{ cancelling?.charge.integration_name }} (o link e o código param de
        aceitar pagamento) e o PDF dele sai dos anexos do título — fica no histórico.
        <template v-if="cancelling?.redo"> Na sequência é gerado um boleto novo pelo saldo da parcela, já anexado.</template>
        <template v-else> A parcela continua em aberto e fica marcada "Sem boleto" até gerar outro.</template></p>
      <template #footer>
        <Button label="Voltar" severity="secondary" text @click="cancelling = null" />
        <Button :label="cancelling?.redo ? 'Refazer boleto' : 'Excluir boleto'"
                :icon="cancelling?.redo ? 'pi pi-refresh' : 'pi pi-trash'" :severity="cancelling?.redo ? undefined : 'danger'"
                :loading="saving" @click="cancelCharge" />
      </template>
    </Dialog>

    <Dialog :visible="undoing !== null" modal :header="`Desfazer a baixa da parcela ${undoing?.number}`"
            :style="{ width: 'min(440px, calc(100vw - 24px))' }" @update:visible="undoing = null">
      <p class="muted">A parcela volta a ficar em aberto e o dinheiro sai da conta por um lançamento inverso. O crédito usado volta;
        o que foi pago a mais continua como crédito.</p>
      <div class="field"><label>Motivo<span class="req">*</span></label>
        <InputText v-model="reason" maxlength="150" autofocus fluid /></div>
      <template #footer>
        <Button label="Cancelar" severity="secondary" text @click="undoing = null" />
        <Button label="Desfazer baixa" icon="pi pi-undo" severity="danger" :loading="saving" :disabled="!reason.trim()" @click="undo" />
      </template>
    </Dialog>
  </div>
</template>

<style scoped>
.empty { margin: 0; font-size: 13px; }
.bar { display: flex; justify-content: flex-end; margin-bottom: 0.5rem; }
.disc { display: block; font-weight: 500; color: var(--success-text, var(--text-muted)); font-size: 11.5px; }
.fixed { font-size: 12.5px; }
.table { border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }
.row { display: grid; grid-template-columns: 44px 1.2fr 1fr 1fr 1fr 1fr 110px; gap: 0.5rem; align-items: center;
       padding: 8px 12px; border-top: 1px solid var(--border-subtle); font-size: 13.5px; }
.head { border-top: 0; background: var(--surface-sunken); font: 500 12px/1.3 var(--font-sans); color: var(--text-muted); }
.undo { grid-column: 1 / -1; justify-self: end; }
.charge { grid-column: 1 / -1; display: flex; align-items: center; justify-content: flex-end; gap: 0.35rem; flex-wrap: wrap; }
.link { display: inline-flex; align-items: center; gap: 4px; font-size: 13px; padding: 0 6px; }
.choose { display: flex; flex-direction: column; gap: 0.5rem; }
.overdue { background: var(--danger-subtle); }
.late { color: var(--danger-text); font-weight: 600; margin-left: 4px; }
.right { text-align: right; }
.num { font-weight: 600; color: var(--text-strong); }
.hint { margin-top: 0.75rem; font-size: 12px; }
.spread { margin: 0 0 0 26px; color: var(--text-brand); font-weight: 600; }
.options { display: flex; flex-direction: column; gap: 6px; margin-top: 0.75rem; font-size: 13px; }
.check { display: flex; align-items: center; gap: 8px; cursor: pointer; }
@media (max-width: 760px) { .table { overflow-x: auto; } .row { min-width: 640px; } }
</style>
