<script setup lang="ts">
/**
 * Fidelidade e cashback — o programa da conta (um só, vale em todas as filiais; o cliente é o mesmo).
 * Cashback: % padrão, faixas por valor da compra, % próprio por forma de pagamento, mínimo, teto e validade.
 * Pontos: quanto gasta para ganhar 1, validade e quanto vale a troca. Mensagens: quando lembrar e chamar de volta.
 * O crédito cai na carteira do cliente e é usado no caixa pela forma de pagamento "Vale-troca". Ctrl+S salva.
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { onBeforeRouteLeave } from "vue-router";

import { toApiError } from "@/api/errors";
import { loyaltyApi, type LoyaltyProgram } from "@/api/loyalty";
import { resourceApi } from "@/api/resource";
import type { PaymentMethod } from "@/api/types";
import PageHeader from "@/components/common/PageHeader.vue";
import SectionCard from "@/components/common/SectionCard.vue";
import FormField from "@/components/resource/FormField.vue";
import { useNotify } from "@/composables/useNotify";
import type { FieldDef } from "@/resources/types";
import { money } from "@/utils/format";
import { parseDays, simulate } from "@/utils/loyalty";

const notify = useNotify();
const client = useQueryClient();
const KEY = ["loyalty-program"];
const query = useQuery({ queryKey: KEY, queryFn: loyaltyApi.program });
const methods = useQuery({
  queryKey: ["loyalty-payment-methods"],
  queryFn: () => resourceApi.list<PaymentMethod>("/payment-methods/", { is_active: true, page_size: 100, ordering: "position" }),
});
/** Pagar com o crédito da carteira nunca gera benefício: nem aparece na tabela. */
const rows = computed(() => (methods.data.value?.results ?? []).filter((m) => m.kind !== "store_credit"));

const form = ref<LoyaltyProgram | null>(null);
const days = ref("");
const original = ref("");
const errors = ref<Record<string, string>>({});
const saving = ref(false);
function show(data: LoyaltyProgram) {
  form.value = structuredClone(JSON.parse(JSON.stringify(data)) as LoyaltyProgram);
  days.value = data.reminder_days.join(", ");
  original.value = state();
}
const state = () => JSON.stringify([form.value, parseDays(days.value)]);
watch(() => query.data.value, (data) => data && show(data), { immediate: true });
const dirty = computed(() => original.value !== "" && state() !== original.value);

const CASHBACK: FieldDef[] = [
  { name: "cashback_percent", label: "Cashback padrão", type: "percent", span: 2, hint: "Quanto da compra volta como crédito" },
  { name: "cashback_days", label: "Validade (dias)", type: "number", span: 2, hint: "Ex.: 60 ou 90. 0 = não vence" },
  { name: "cashback_min_sale", label: "Compra mínima", type: "money", span: 1, hint: "0 = qualquer valor" },
  { name: "cashback_max_amount", label: "Teto por compra", type: "money", span: 1, hint: "0 = sem teto" },
];
const POINTS: FieldDef[] = [
  { name: "points_spend", label: "Gasta para ganhar 1 ponto", type: "money", span: 2 },
  { name: "points_block", label: "Pontos de cada troca", type: "number", span: 2, min: 1, hint: "A troca é em múltiplos disto" },
  { name: "points_value", label: "Cada troca vale", type: "money", span: 2, hint: "Vira crédito na carteira" },
  { name: "points_days", label: "Validade dos pontos (dias)", type: "number", span: 3, hint: "0 = não vencem" },
  { name: "points_credit_days", label: "Validade do crédito trocado (dias)", type: "number", span: 3, hint: "0 = não vence" },
];
const values = computed(() => form.value as unknown as Record<string, unknown>);

/* Faixas por valor da compra. */
const tierNumber = (text: string) => (text === "" ? null : Number(text));
function addTier() {
  form.value?.cashback_tiers.push({ min: "", percent: form.value.cashback_percent });
}
watch(() => form.value?.cashback_tiers, () => {  // corrigiu a faixa: o aviso some
  const rest = { ...errors.value };
  delete rest.cashback_tiers;
  errors.value = rest;
}, { deep: true });
/* % próprio por forma: vazio = o da compra. */
const ownPercent = (id: string) => (form.value && id in form.value.cashback_methods ? Number(form.value.cashback_methods[id]) : null);
function setOwn(id: string, value: number | null) {
  if (!form.value) return;
  const rest = Object.fromEntries(Object.entries(form.value.cashback_methods).filter(([method]) => method !== id));
  form.value.cashback_methods = value === null ? rest : { ...rest, [id]: value.toFixed(2) };
}
const scores = (id: string) => !form.value?.points_skip_methods.includes(id);
function setScores(id: string, on: boolean) {
  if (!form.value) return;
  const rest = form.value.points_skip_methods.filter((m) => m !== id);
  form.value.points_skip_methods = on ? rest : [...rest, id].sort();
}

/* Simulação com o que está na tela (o servidor faz a conta que vale). */
const sample = ref<number | null>(200);
const sampleMethod = ref("");
watch(rows, (list) => { sampleMethod.value ||= (list.find((m) => m.kind === "pix") ?? list[0])?.id ?? ""; }, { immediate: true });
const result = computed(() => (form.value ? simulate(form.value, sample.value ?? 0, sampleMethod.value) : null));

async function save() {
  (document.activeElement as HTMLElement | null)?.blur();  // número só entrega o valor ao perder o foco
  await nextTick();
  if (!form.value || !dirty.value || saving.value) return;
  errors.value = {};
  if (form.value.cashback_tiers.some((t) => !(Number(t.min) > 0))) {
    errors.value = { cashback_tiers: "Preencha o valor da compra de cada faixa, ou exclua a linha." };
    return notify.warn("Confira as faixas.");
  }
  saving.value = true;
  try {
    const saved = await loyaltyApi.save({ ...form.value, reminder_days: parseDays(days.value) });
    client.setQueryData(KEY, saved);
    show(saved);
    notify.success("Programa salvo", "Vale para as próximas vendas.");
  } catch (error) {
    errors.value = Object.fromEntries(Object.entries(toApiError(error).fields ?? {}).map(([k, v]) => [k, [v].flat().join(" ")]));
    notify.error(error, "Programa não salvo");
  } finally {
    saving.value = false;
  }
}
function discard() {
  if (query.data.value) show(query.data.value);
  errors.value = {};
}
function onKey(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    void save();
  }
}
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
onBeforeRouteLeave(() => !dirty.value || window.confirm("Sair sem salvar as alterações da fidelidade?"));
</script>

<template>
  <div class="page">
    <PageHeader title="Fidelidade e cashback" icon="pi pi-heart"
                subtitle="O que o cliente ganha em cada compra, até quando vale e quando ele é lembrado. Vale em todas as filiais." />
    <p v-if="query.isError.value" class="muted">Não foi possível abrir o programa de fidelidade.</p>
    <div v-else-if="!form" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando…</div>
    <template v-else>
      <SectionCard title="Cashback" icon="pi pi-wallet"
                   description="Parte da compra volta como crédito. O cliente usa no caixa, pela forma de pagamento Vale-troca.">
        <div class="grid-form">
          <FormField v-model="values.cashback_enabled" :field="{ name: 'cashback_enabled', label: 'Programa de cashback', type: 'boolean',
                                                                full: true, hint: 'Cada venda concluída com cliente identificado gera crédito' }" />
          <template v-if="form.cashback_enabled">
            <FormField v-for="f in CASHBACK" :key="f.name" v-model="values[f.name]" :field="f" :error="errors[f.name]" />
          </template>
        </div>
        <div v-if="form.cashback_enabled" class="block">
          <h3>Faixas por valor da compra</h3>
          <p>A compra que alcança a faixa usa o % dela, no lugar do padrão.</p>
          <div v-for="(tier, index) in form.cashback_tiers" :key="index" class="tier">
            <span>A partir de</span>
            <InputNumber :model-value="tierNumber(tier.min)" mode="currency" currency="BRL" locale="pt-BR" highlight-on-focus :min="0" size="small"
                         placeholder="R$ 0,00" aria-label="Valor da compra" @update:model-value="tier.min = $event === null ? '' : $event.toFixed(2)" />
            <span>volta</span>
            <InputNumber :model-value="tierNumber(tier.percent)" suffix=" %" locale="pt-BR" highlight-on-focus :min="0" :max="100" :max-fraction-digits="2" size="small"
                         placeholder="0 %" aria-label="Cashback da faixa" @update:model-value="tier.percent = ($event ?? 0).toFixed(2)" />
            <Button icon="pi pi-trash" text severity="danger" size="small" aria-label="Excluir faixa" @click="form.cashback_tiers.splice(index, 1)" />
          </div>
          <small v-if="errors.cashback_tiers" class="error">{{ errors.cashback_tiers }}</small>
          <Button label="Adicionar faixa" icon="pi pi-plus" size="small" severity="secondary" outlined @click="addTier" />
        </div>
      </SectionCard>

      <SectionCard title="Pontos" icon="pi pi-star"
                   description="Além do cashback, ou no lugar dele: o cliente junta pontos e troca por crédito na carteira.">
        <div class="grid-form">
          <FormField v-model="values.points_enabled" :field="{ name: 'points_enabled', label: 'Programa de pontos', type: 'boolean', full: true,
                                                              hint: 'Cada venda concluída com cliente identificado soma pontos' }" />
          <template v-if="form.points_enabled">
            <FormField v-for="f in POINTS" :key="f.name" v-model="values[f.name]" :field="f" :error="errors[f.name]" />
          </template>
        </div>
      </SectionCard>

      <SectionCard v-if="form.cashback_enabled || form.points_enabled" title="Formas de pagamento" icon="pi pi-credit-card"
                   description="Cada forma pode ter o % dela. Vazio usa o da compra; 0 não gera. O que é pago com crédito da carteira nunca gera benefício.">
        <p v-if="methods.isPending.value" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando as formas de pagamento…</p>
        <div v-else class="methods">
          <div class="methods__head"><span>Forma</span><span v-if="form.cashback_enabled">Cashback</span><span v-if="form.points_enabled">Soma pontos</span></div>
          <div v-for="m in rows" :key="m.id" class="methods__row">
            <strong>{{ m.name }}</strong>
            <InputNumber v-if="form.cashback_enabled" :model-value="ownPercent(m.id)" suffix=" %" locale="pt-BR" highlight-on-focus :min="0" :max="100"
                         :max-fraction-digits="2" size="small" placeholder="O da compra" :aria-label="`Cashback em ${m.name}`"
                         @update:model-value="setOwn(m.id, $event ?? null)" />
            <span v-if="form.points_enabled"><Checkbox :model-value="scores(m.id)" binary :aria-label="`${m.name} soma pontos`"
                                                       @update:model-value="setScores(m.id, Boolean($event))" /></span>
          </div>
        </div>
        <small v-if="errors.cashback_methods" class="error">{{ errors.cashback_methods }}</small>
        <div v-if="result" class="sim">
          <i class="pi pi-calculator" />
          <span>Compra de</span>
          <InputNumber v-model="sample" mode="currency" currency="BRL" locale="pt-BR" highlight-on-focus :min="0" size="small" aria-label="Valor da compra simulada" />
          <span>em</span>
          <Select v-model="sampleMethod" :options="rows" option-label="name" option-value="id" size="small" aria-label="Forma de pagamento simulada" />
          <strong>{{ `o cliente ganha ${[form.cashback_enabled && money(result.cashback), form.points_enabled && `${result.points} pontos`]
            .filter(Boolean).join(" e ")}` }}</strong>
        </div>
      </SectionCard>

      <SectionCard title="Crédito de devolução e concedido" icon="pi pi-replay"
                   description="A validade que já vem preenchida. Ao conceder um crédito à mão dá para trocar a data.">
        <div class="grid-form">
          <FormField v-model="values.credit_days" :field="{ name: 'credit_days', label: 'Validade padrão (dias)', type: 'number', span: 3,
                                                           hint: '0 = não vence. Vale para os créditos novos' }" :error="errors.credit_days" />
        </div>
      </SectionCard>

      <SectionCard title="Mensagens automáticas" icon="pi pi-whatsapp"
                   description="Por e-mail (ligue em Regras das filiais) ou WhatsApp (na integração StarChats). O cashback ganho é avisado na hora da compra; o lembrete e o convite saem às 9h.">
        <div class="grid-form">
          <div class="field span-3">
            <label for="loyalty-days">Lembrar do vencimento (dias antes)</label>
            <InputText id="loyalty-days" v-model="days" placeholder="7, 5, 3" inputmode="numeric" :invalid="!!errors.reminder_days" />
            <small>{{ parseDays(days).length ? `Uma mensagem em cada dia: ${parseDays(days).join(", ")}` : "Vazio = não lembra" }}</small>
          </div>
          <FormField v-model="values.winback_days" :field="{ name: 'winback_days', label: 'Chamar de volta depois de (dias sem comprar)', type: 'number',
                                                            span: 3, min: 1, max: 730, hint: 'Uma vez por ausência' }" :error="errors.winback_days" />
        </div>
        <div class="links">
          <RouterLink to="/cadastros/regras-das-filiais" class="link"><i class="pi pi-envelope" /> Ligar os e-mails nas regras das filiais</RouterLink>
          <RouterLink to="/integracoes" class="link"><i class="pi pi-whatsapp" /> WhatsApp em Integrações</RouterLink>
          <RouterLink to="/modelos-de-mensagem" class="link"><i class="pi pi-pencil" /> Editar o texto das mensagens</RouterLink>
        </div>
      </SectionCard>

      <footer class="bar">
        <span class="state" :class="{ dirty }"><i :class="dirty ? 'pi pi-circle-fill' : 'pi pi-check-circle'" />
          {{ dirty ? "Alterações não salvas" : "Tudo salvo" }} <kbd>Ctrl S</kbd></span>
        <Button label="Descartar" severity="secondary" text :disabled="!dirty" @click="discard" />
        <Button label="Salvar" icon="pi pi-check" :loading="saving" :disabled="!dirty" @click="save" />
      </footer>
    </template>
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; gap: 16px; padding-bottom: 80px; }
.muted { color: var(--text-muted); display: flex; gap: 8px; align-items: center; }
.block { margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--border-subtle); display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.block h3 { margin: 0; font-size: 13.5px; color: var(--text-strong); }
.block p { margin: 0; font-size: 12.5px; color: var(--text-muted); }
.tier { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 13px; }
.tier :deep(input) { width: 130px; }
.methods { display: flex; flex-direction: column; }
.methods__head, .methods__row { display: grid; grid-template-columns: minmax(110px, 1fr) 150px 110px; gap: 12px;
  align-items: center; padding: 8px 0; border-bottom: 1px solid var(--border-subtle); font-size: 13.5px; }
.methods__head { font-size: 12px; font-weight: 700; color: var(--text-muted); }
.methods__row strong { font-weight: 600; color: var(--text-strong); }
.methods__row :deep(input) { width: 100%; }
.sim { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 14px; padding: 12px 14px; border-radius: 10px;
  background: var(--brand-subtle); color: var(--text-brand); font-size: 13px; }
.sim :deep(input) { width: 120px; }
.links { display: flex; flex-wrap: wrap; gap: 16px; margin-top: 14px; }
.link { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; font-weight: 600; color: var(--text-brand); }
.error { color: var(--danger-text); font-size: 12px; }
.bar { position: sticky; bottom: 12px; display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-radius: 12px;
  border: 1px solid var(--border); background: var(--surface-card); box-shadow: var(--shadow-md); }
.state { margin-right: auto; display: flex; gap: 8px; align-items: center; font-size: 13px; font-weight: 600; color: var(--success-text); }
.state.dirty { color: var(--warning-text); }
.state i { font-size: 11px; }
kbd { font: 600 10.5px/1 var(--font-mono); padding: 3px 6px; border-radius: 4px; border: 1px solid var(--border); color: var(--text-muted); }
@media (max-width: 560px) { .methods__head, .methods__row { grid-template-columns: minmax(80px, 1fr) 110px 70px; } }
</style>
