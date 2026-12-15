<script setup lang="ts">
/**
 * Orçamento que o cliente abre pelo link (sem login, pensado também para o celular). Primeiro a senha que a loja
 * mandou; depois ele compara as opções, escolhe uma, marca os opcionais que quer levar, ajusta a quantidade
 * (quando o item deixa) e aceita com o nome. Também pode recusar dizendo o porquê. Os totais aqui são prévia:
 * o valor que vale é o que o servidor calcula no aceite.
 */
import { useQuery } from "@tanstack/vue-query";
import Button from "primevue/button";
import Checkbox from "primevue/checkbox";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import Password from "primevue/password";
import Textarea from "primevue/textarea";
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";

import { toApiError } from "@/api/errors";
import { type Choices, optionTotals, proposalsApi, type PublicItem, type PublicProposal } from "@/api/proposals";
import { date, money, quantity } from "@/utils/format";

const route = useRoute();
const token = String(route.params.token);
const KEY = `starrp.proposal.${token}`;
const head = useQuery({ queryKey: ["public-proposal", token], queryFn: () => proposalsApi.head(token), retry: false });
const headError = computed(() => (head.isError.value ? toApiError(head.error.value) : null));

const access = ref("");
const view = ref<PublicProposal | null>(null);
const password = ref("");
const busy = ref(false);
const error = ref("");
const picked = ref<string | null>(null);
const choices = reactive<Record<string, Choices>>({});
const name = ref("");
const document = ref("");
const declining = ref(false);
const reason = ref("");

function remember(value: string) {
  try { sessionStorage.setItem(KEY, value); } catch { /* aba anônima: pede a senha de novo */ }
}
function load(data: PublicProposal) {
  view.value = data;
  if (data.access) {
    access.value = data.access;
    remember(data.access);
  }
  if (!picked.value) picked.value = (data.options.find((o) => o.recommended) ?? data.options[0])?.id ?? null;
}

onMounted(async () => {
  let saved = "";
  try { saved = sessionStorage.getItem(KEY) ?? ""; } catch { /* sem armazenamento */ }
  if (!saved) return;
  try {
    access.value = saved;
    load(await proposalsApi.view(token, saved));
  } catch {
    access.value = "";
    remember("");
  }
});

async function run(action: () => Promise<PublicProposal>) {
  busy.value = true;
  error.value = "";
  try {
    load(await action());
  } catch (failure) {
    const e = toApiError(failure);
    if (e.code === "access_expired") {
      view.value = null;
      access.value = "";
      remember("");
    }
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}

const enter = () => run(() => proposalsApi.open(token, password.value));
const option = computed(() => view.value?.options.find((o) => o.id === picked.value) ?? null);
const mine = (optionId: string) => (choices[optionId] ??= {});
const isOn = (optionId: string, item: PublicItem) => !item.optional || (mine(optionId)[item.id]?.selected ?? item.selected);
const qtyOf = (optionId: string, item: PublicItem) => Number(mine(optionId)[item.id]?.quantity ?? item.quantity);
function toggle(optionId: string, item: PublicItem, on: boolean) {
  mine(optionId)[item.id] = { ...mine(optionId)[item.id], selected: on };
}
function setQty(optionId: string, item: PublicItem, value: number | null) {
  const max = item.max_quantity ? Number(item.max_quantity) : Infinity;
  const qty = Math.min(Math.max(value ?? 1, 1), max);
  mine(optionId)[item.id] = { ...mine(optionId)[item.id], quantity: String(qty) };
}
const totalsOf = (optionId: string) => {
  const o = view.value?.options.find((x) => x.id === optionId);
  return o ? optionTotals(o, mine(optionId)) : { once: 0, monthly: 0 };
};
/** Itens em seções: os principais primeiro (sem título), depois "Adicionais", "Suporte"... na ordem da loja. */
function sectionsOf(items: PublicItem[]) {
  const names = ["", ...new Set(items.map((i) => (i.section ?? "").trim()).filter(Boolean))];
  return names.map((name) => ({ name, items: items.filter((i) => (i.section ?? "").trim() === name),
                                choose: items.some((i) => (i.section ?? "").trim() === name && i.optional) }))
    .filter((g) => g.items.length);
}
const lineTotal = (optionId: string, item: PublicItem) => qtyOf(optionId, item) * Number(item.unit_price);
/** As condições de pagamento do orçamento, em uma frase ("em 3x de R$ 100,00, 1º vencimento 10 dias após o aceite"). */
function paymentText(once: number, monthly: number) {
  const v = view.value;
  if (!v) return "";
  const n = Math.max(1, Number(v.installments ?? 1));
  const due = Number(v.first_due_days ?? 0);
  const when = due ? `${due} dia(s) após o aceite` : "no dia do aceite";
  const parts = [];
  if (once) parts.push(n > 1 ? `Pagamento único em ${n}x de ${money(once / n)}` : "Pagamento único à vista");
  if (monthly) parts.push("mensalidade todo mês");
  return parts.length ? `${parts.join("; ")} · 1º vencimento ${when}.` : "";
}
const closed = computed(() => view.value && (view.value.status === "cancelled" || view.value.expired));

function accept() {
  if (!option.value) return;
  if (name.value.trim().length < 3) {
    error.value = "Digite seu nome para aceitar.";
    return;
  }
  const id = option.value.id;
  run(() => proposalsApi.accept(token, access.value, { option: id, choices: mine(id), name: name.value, document: document.value }));
}
const decline = () => run(() => proposalsApi.decline(token, access.value, reason.value));
</script>

<template>
  <main class="pp">
    <div class="pp__card">
      <header class="pp__head">
        <img :src="(view?.logo_url ?? head.data.value?.logo_url) || '/logo.svg'" alt="" class="pp__logo" />
        <div>
          <h1>{{ view?.store ?? head.data.value?.store ?? "Orçamento" }}</h1>
          <p v-if="view">Orçamento nº {{ view.number }} · {{ view.title }}</p>
          <p v-else-if="head.data.value">Orçamento nº {{ head.data.value.number }}</p>
        </div>
      </header>

      <div v-if="headError && !view" class="pp__state">
        <i class="pi pi-link" />
        <h2>Link indisponível</h2>
        <p>{{ headError.message }} Peça um novo link à loja.</p>
      </div>
      <p v-else-if="head.isPending.value && !view" class="pp__muted">Carregando…</p>

      <!-- Senha -->
      <form v-else-if="!view" class="pp__lock" @submit.prevent="enter">
        <i class="pi pi-lock" />
        <h2>Digite a senha do orçamento</h2>
        <p class="pp__muted">A senha veio junto com o link que a loja mandou.</p>
        <Password v-model="password" :feedback="false" toggle-mask placeholder="Senha" input-class="pp__pwd" fluid
                  autocomplete="off" autofocus />
        <p v-if="error" class="pp__error"><i class="pi pi-exclamation-circle" /> {{ error }}</p>
        <Button type="submit" label="Abrir orçamento" icon="pi pi-unlock" :loading="busy" :disabled="!password" class="pp__wide" />
      </form>

      <!-- Já respondido -->
      <div v-else-if="view.accepted" class="pp__state pp__state--ok">
        <i class="pi pi-check-circle" />
        <h2>Orçamento aceito</h2>
        <p>{{ view.accepted.name }} aceitou <b>{{ view.accepted.option.name }}</b>. A loja já foi avisada e entra em contato.</p>
        <ul class="pp__lines">
          <li v-for="row in view.accepted.items" :key="row.item">
            <span>{{ quantity(row.quantity) }}× {{ row.name }}<small v-if="row.section" class="pp__muted"> · {{ row.section }}</small></span>
            <b>{{ money(row.total) }}{{ row.billing === "monthly" ? "/mês" : "" }}</b>
          </li>
        </ul>
        <p class="pp__sum">
          <span v-if="Number(view.accepted.once_total)">Uma vez <b>{{ money(view.accepted.once_total) }}</b></span>
          <span v-if="Number(view.accepted.monthly_total)">Mensal <b>{{ money(view.accepted.monthly_total) }}</b></span>
        </p>
      </div>
      <div v-else-if="view.status === 'declined'" class="pp__state">
        <i class="pi pi-comment" />
        <h2>Resposta enviada</h2>
        <p>Você recusou este orçamento. Obrigado por responder — a loja pode mandar outra proposta.</p>
      </div>
      <div v-else-if="closed" class="pp__state">
        <i class="pi pi-clock" />
        <h2>{{ view.status === "cancelled" ? "Orçamento cancelado" : "Orçamento vencido" }}</h2>
        <p>Este orçamento não está mais disponível. Peça um novo à loja.</p>
      </div>

      <!-- Escolha -->
      <template v-else>
        <p class="pp__hello">Olá, <b>{{ view.customer }}</b>!</p>
        <p v-if="view.intro" class="pp__intro">{{ view.intro }}</p>

        <div class="pp__options" role="radiogroup" aria-label="Opções do orçamento">
          <button v-for="o in view.options" :key="o.id" type="button" role="radio" :aria-checked="picked === o.id"
                  class="opt" :class="{ 'opt--on': picked === o.id, 'opt--star': o.recommended }" @click="picked = o.id">
            <span v-if="o.recommended" class="opt__badge">Recomendado</span>
            <strong>{{ o.name }}</strong>
            <span v-if="totalsOf(o.id).once" class="opt__price">{{ money(totalsOf(o.id).once) }}</span>
            <span v-if="totalsOf(o.id).monthly" class="opt__price" :class="{ 'opt__price--sub': totalsOf(o.id).once }">
              {{ totalsOf(o.id).once ? "+ " : "" }}{{ money(totalsOf(o.id).monthly) }}/mês</span>
            <small v-if="o.description">{{ o.description }}</small>
          </button>
        </div>

        <section v-if="option" class="pp__items">
          <h3>O que vem em “{{ option.name }}”</h3>
          <template v-for="g in sectionsOf(option.items)" :key="g.name">
          <h4 v-if="g.name" class="pp__section">{{ g.name }}<small v-if="g.choose">Marque o que quiser adicionar</small></h4>
          <div v-for="item in g.items" :key="item.id" class="it" :class="{ 'it--off': !isOn(option.id, item) }">
            <Checkbox v-if="item.optional" :model-value="isOn(option.id, item)" binary :input-id="`it-${item.id}`"
                      @update:model-value="toggle(option.id, item, $event)" />
            <i v-else class="pi pi-check it__fixed" aria-label="Incluído" />
            <span class="it__imgbox"><img v-if="item.image" :src="item.image" alt="" class="it__img" /></span>
            <label :for="item.optional ? `it-${item.id}` : undefined" class="it__body">
              <strong>{{ item.name }}</strong>
              <small v-if="item.details">{{ item.details }}</small>
              <small class="it__tag">{{ item.optional ? "Opcional" : "Incluído" }} ·
                {{ item.billing === "monthly" ? "mensal" : "pagamento único" }} · {{ money(item.unit_price) }}{{ item.billing === "monthly" ? "/mês" : "" }} cada</small>
            </label>
            <InputNumber v-if="item.quantity_editable" :model-value="qtyOf(option.id, item)" show-buttons button-layout="horizontal"
                         :min="1" :max="item.max_quantity ? Number(item.max_quantity) : undefined" :disabled="!isOn(option.id, item)"
                         input-class="it__qty" class="it__qtybox" increment-button-icon="pi pi-plus" decrement-button-icon="pi pi-minus"
                         @update:model-value="setQty(option.id, item, $event)" />
            <span v-else class="it__q">{{ quantity(item.quantity) }} {{ item.unit.toLowerCase() }}</span>
            <b class="it__total">{{ money(lineTotal(option.id, item)) }}<small v-if="item.billing === 'monthly'">/mês</small></b>
          </div>
          </template>
          <div class="pp__totals">
            <div v-if="totalsOf(option.id).once"><span>Pagamento único</span><b>{{ money(totalsOf(option.id).once) }}</b></div>
            <div v-if="totalsOf(option.id).monthly"><span>Mensalidade</span><b>{{ money(totalsOf(option.id).monthly) }}/mês</b></div>
            <small class="pp__muted">{{ paymentText(totalsOf(option.id).once, totalsOf(option.id).monthly) }}</small>
          </div>
        </section>

        <section v-if="view.terms" class="pp__terms">
          <h3>Condições</h3>
          <p>{{ view.terms }}</p>
        </section>

        <section v-if="!declining" class="pp__accept">
          <label>Seu nome <InputText v-model="name" maxlength="120" autocomplete="name" fluid /></label>
          <label>CPF ou CNPJ <small>(opcional)</small> <InputText v-model="document" maxlength="18" inputmode="numeric" fluid /></label>
          <p v-if="error" class="pp__error"><i class="pi pi-exclamation-circle" /> {{ error }}</p>
          <Button :label="`Aceitar ${option?.name ?? 'orçamento'}`" icon="pi pi-check" size="large" class="pp__wide"
                  :loading="busy" :disabled="!option" @click="accept" />
          <button type="button" class="pp__link" @click="declining = true; error = ''">Não quero nenhuma opção</button>
        </section>
        <section v-else class="pp__accept">
          <label>Pode contar o porquê? <small>(opcional)</small>
            <Textarea v-model="reason" rows="3" auto-resize maxlength="500" fluid placeholder="Ex.: achei caro, vou deixar para depois…" />
          </label>
          <p v-if="error" class="pp__error"><i class="pi pi-exclamation-circle" /> {{ error }}</p>
          <Button label="Recusar orçamento" severity="danger" outlined class="pp__wide" :loading="busy" @click="decline" />
          <button type="button" class="pp__link" @click="declining = false">Voltar às opções</button>
        </section>
        <p v-if="view.valid_until" class="pp__muted pp__valid">Válido até {{ date(view.valid_until) }}</p>
      </template>
    </div>
    <p class="pp__foot">Orçamento seguro · Starrp</p>
  </main>
</template>

<style scoped>
.pp { min-height: 100dvh; padding: 20px 14px 32px; background: var(--surface-ground); display: flex; flex-direction: column;
      align-items: center; gap: 12px; }
.pp__card { width: 100%; max-width: 760px; display: flex; flex-direction: column; gap: 16px; padding: 20px 18px;
            border-radius: 16px; background: var(--surface-card); border: 1px solid var(--border); box-shadow: var(--shadow-sm); }
.pp__head { display: flex; gap: 12px; align-items: center; }
.pp__logo { width: 52px; height: 52px; border-radius: 12px; object-fit: contain; background: #fff; border: 1px solid var(--border); }
.pp__head h1 { margin: 0; font: 800 18px/1.2 var(--font-sans); color: var(--text-strong); }
.pp__head p { margin: 2px 0 0; font-size: 13px; color: var(--text-muted); }
.pp__muted { margin: 0; color: var(--text-muted); font-size: 13px; }
.pp__lock { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 10px; max-width: 340px;
            margin: 8px auto; width: 100%; }
.pp__lock > i { font-size: 30px; color: var(--text-brand); }
.pp__lock h2, .pp__state h2 { margin: 0; font: 800 19px var(--font-sans); color: var(--text-strong); }
.pp__lock :deep(.pp__pwd) { text-align: center; letter-spacing: 3px; font-size: 18px; text-transform: uppercase; }
.pp__wide { width: 100%; justify-content: center; }
.pp__error { margin: 0; color: var(--danger-text); font-size: 13.5px; font-weight: 600; display: flex; gap: 6px; }
.pp__hello { margin: 0; font-size: 16px; color: var(--text-body); }
.pp__intro { margin: 0; font-size: 14px; line-height: 1.55; color: var(--text-body); white-space: pre-line; }
.pp__options { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px; }
.opt { position: relative; display: flex; flex-direction: column; gap: 4px; align-items: flex-start; text-align: left;
       padding: 14px; border-radius: 12px; border: 1.5px solid var(--border); background: var(--surface-card); cursor: pointer;
       font: inherit; color: var(--text-body); transition: border-color var(--dur-base) ease, box-shadow var(--dur-base) ease; }
.opt:hover { border-color: var(--brand); }
.opt--on { border-color: var(--brand); box-shadow: 0 0 0 3px color-mix(in srgb, var(--brand) 18%, transparent); }
.opt strong { font-size: 15px; color: var(--text-strong); padding-right: 70px; }
.opt__badge { position: absolute; top: 10px; right: 10px; padding: 2px 8px; border-radius: 999px; font: 700 10.5px/16px var(--font-sans);
              background: var(--brand); color: #fff; }
.opt__price { font: 800 18px/1.2 var(--font-sans); color: var(--text-strong); }
.opt__price--sub { font-size: 14px; font-weight: 700; color: var(--text-brand); }
.opt small { font-size: 12.5px; color: var(--text-muted); line-height: 1.4; }
.pp__items h3, .pp__terms h3 { margin: 0 0 8px; font: 700 14px var(--font-sans); color: var(--text-strong); }
.pp__section { margin: 18px 0 2px; display: flex; flex-direction: column; gap: 2px; font: 700 13.5px var(--font-sans);
               color: var(--text-strong); }
.pp__section small { font-weight: 400; font-size: 12.5px; color: var(--text-muted); }
.it { display: grid; grid-template-columns: 22px 40px minmax(0, 1fr) auto 100px; gap: 10px; align-items: center; padding: 10px 0;
      border-bottom: 1px solid var(--border-subtle); }
.it--off .it__body, .it--off .it__total { opacity: 0.5; }
.it__fixed { color: var(--success); font-size: 13px; text-align: center; }
.it__img { width: 40px; height: 40px; border-radius: 8px; object-fit: cover; border: 1px solid var(--border); }
.it__body { display: flex; flex-direction: column; gap: 2px; min-width: 0; cursor: pointer; }
.it__body strong { font-size: 14px; color: var(--text-strong); }
.it__body small { font-size: 12.5px; color: var(--text-muted); }
.it__tag { font-size: 11.5px !important; }
.it :deep(.it__qty) { width: 48px; text-align: center; }
.it__q { font-size: 13px; color: var(--text-muted); white-space: nowrap; }
.it__total { text-align: right; font-size: 14px; white-space: nowrap; }
.it__total small { font-weight: 400; color: var(--text-muted); }
.pp__totals { display: flex; flex-direction: column; gap: 4px; margin-top: 10px; padding: 12px; border-radius: 10px;
              background: var(--brand-subtle); }
.pp__totals div { display: flex; justify-content: space-between; font-size: 14px; }
.pp__totals b { font-size: 17px; color: var(--text-strong); }
.pp__terms p { margin: 0; font-size: 13px; line-height: 1.55; color: var(--text-body); white-space: pre-line; }
.pp__accept { display: flex; flex-direction: column; gap: 10px; padding-top: 6px; border-top: 1px solid var(--border-subtle); }
.pp__accept label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; font-weight: 600; color: var(--text-body); }
.pp__accept small { font-weight: 400; color: var(--text-muted); }
.pp__link { align-self: center; border: 0; background: none; color: var(--text-muted); text-decoration: underline; cursor: pointer;
            font-size: 13px; }
.pp__valid { text-align: center; font-size: 12px; }
.pp__state { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 8px; padding: 18px 6px; }
.pp__state > i { font-size: 36px; color: var(--text-muted); }
.pp__state--ok > i { color: var(--success); }
.pp__state p { margin: 0; font-size: 14px; line-height: 1.5; color: var(--text-body); }
.pp__lines { list-style: none; margin: 4px 0 0; padding: 0; width: 100%; max-width: 440px; }
.pp__lines li { display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-bottom: 1px solid var(--border-subtle);
                font-size: 13.5px; text-align: left; }
.pp__sum { display: flex; gap: 16px; }
.pp__foot { margin: 0; font-size: 11.5px; color: var(--text-subtle); }
@media (max-width: 560px) {
  .it { grid-template-columns: 22px minmax(0, 1fr) auto; }
  .it__imgbox { display: none; }
  .it__body { grid-column: 2 / 4; }
  .it__qtybox, .it__q { grid-column: 2; justify-self: start; }
  .it__total { grid-column: 3; }
}
</style>
