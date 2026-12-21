<script setup lang="ts">
/**
 * Configurações da conta — uma página só, do administrador:
 * empresa · PDV e caixa (vale para TODAS as lojas) · estoque · Cosmos · Analítico de SEO
 * · precificação · plano e módulos (leitura).
 * Ajuste fino de uma loja continua em Configurações → Lojas. Ctrl+S salva.
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { http } from "@/api/http";
import PageHeader from "@/components/common/PageHeader.vue";
import SectionCard from "@/components/common/SectionCard.vue";
import FormField from "@/components/resource/FormField.vue";
import { useNotify } from "@/composables/useNotify";
import { useSession } from "@/stores/session";
import { creditFields, receiptFields } from "@/resources/rules";
import { choices, type FieldDef } from "@/resources/types";
import { validate, validateField, withError } from "@/utils/validation";

type Settings = {
  account: Record<string, unknown>; pdv: Record<string, unknown>; stock: Record<string, unknown>;
  cosmos: Record<string, unknown>;
  plan: { name: string; status: string; modules: string[]; stores: number };
};
type Section = "account" | "pdv" | "stock" | "cosmos";

const notify = useNotify();
const client = useQueryClient();
const query = useQuery({
  queryKey: ["account-settings"],
  queryFn: async () => (await http.get<Settings>("/account/settings/")).data,
});
const values = ref<Record<Section, Record<string, unknown>>>({ account: {}, pdv: {}, stock: {}, cosmos: {} });
const original = ref("");
const errors = ref<Record<string, string>>({});
const saving = ref(false);

/* Logo: o servidor recorta o centro e deixa em 1080×1080 (quadrado, PNG). */
const session = useSession();
/* O campo de arquivo fica dentro do laço das seções: lá o `ref` do template vira uma LISTA e o botão não abria nada.
   Guardado por função, é sempre o elemento. */
let logoInput: HTMLInputElement | null = null;
const keepLogoInput = (el: unknown) => (logoInput = el instanceof HTMLInputElement ? el : logoInput);
const logoBusy = ref(false);
const logoUrl = computed(() => (query.data.value?.account.logo_url as string | null) ?? null);
async function sendLogo(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  logoBusy.value = true;
  try {
    await http.post("/account/logo/", form);
    await Promise.all([query.refetch(), session.load()]);
    notify.success("Logo atualizado", "Já aparece nas impressões.");
  } catch (error) {
    notify.error(error, "Logo não enviado");
  } finally {
    logoBusy.value = false;
    if (logoInput) logoInput.value = "";
  }
}
async function removeLogo() {
  logoBusy.value = true;
  try {
    await http.delete("/account/logo/");
    await Promise.all([query.refetch(), session.load()]);
    notify.success("Logo removido", "As impressões voltam a usar o logo do Starrp.");
  } catch (error) {
    notify.error(error, "Logo não removido");
  } finally {
    logoBusy.value = false;
  }
}

watch(() => query.data.value, (data) => {
  if (!data) return;
  values.value = { account: { ...data.account }, pdv: { ...data.pdv }, stock: { ...data.stock },
                   cosmos: { ...data.cosmos } };
  original.value = JSON.stringify(values.value);
}, { immediate: true });
const dirty = computed(() => original.value !== "" && JSON.stringify(values.value) !== original.value);

const pricing = session.hasModule("pricing");
const cosmosOn = session.hasModule("cosmos");
const seoOn = session.hasModule("seo");
const stockOn = session.hasModule("stock");
const tracking = (v: Record<string, unknown>) => pricing && v.price_tracking_enabled === true;
const picking = choices({ fefo: "FEFO (vence primeiro, sai primeiro)", fifo: "FIFO (entrou primeiro, sai primeiro)" });
type SettingsSection = { id: string; key: Section; title: string; icon: string; description: string;
                         fields: FieldDef[]; visible?: () => boolean };
const SECTIONS: SettingsSection[] = [
  { id: "account", key: "account", title: "Empresa", icon: "pi pi-building",
    description: "Dados da empresa titular da conta (cada filial tem os seus em Filiais).", fields: [
      { name: "name", label: "Nome da empresa", type: "text", required: true, span: 3 },
      { name: "document", label: "CNPJ / CPF", type: "document", span: 3 },
      { name: "email", label: "E-mail", type: "email", span: 3 },
      { name: "phone", label: "Telefone", type: "phone", span: 2 },
      { name: "timezone", label: "Fuso horário", type: "select", span: 1, options: [
        { label: "Brasília", value: "America/Sao_Paulo" }, { label: "Manaus", value: "America/Manaus" },
        { label: "Cuiabá", value: "America/Cuiaba" }, { label: "Rio Branco", value: "America/Rio_Branco" },
        { label: "Fernando de Noronha", value: "America/Noronha" }] },
    ] },
  { id: "pdv", key: "pdv", title: "PDV e caixa", icon: "pi pi-shopping-cart",
    description: "Edita a regra PADRÃO das filiais. Filial que trabalha diferente usa outra regra (Configurações › "
      + "Regras das filiais).", fields: [
      { name: "require_open_cash_session", label: "Exige caixa aberto para vender", type: "boolean", span: 3 },
      { name: "cash_closing_tolerance", label: "Tolerância no fechamento (R$)", type: "money", span: 3,
        hint: "Diferença até este valor fecha direto; acima, vai para o gerente aprovar." },
      { name: "require_seller", label: "Exige vendedor em toda venda", type: "boolean", span: 3 },
      { name: "pdv_auto_lock", label: "Bloquear a tela do caixa parado", type: "boolean", span: 3,
        hint: "Tela do PDV se bloqueia sozinha" },
      { name: "pdv_lock_minutes", label: "Bloquear depois de (min)", type: "number", span: 3,
        hint: "De 1 a 120 min sem uso. Volta com a senha do operador; o F12 bloqueia sempre.", visible: (v) => v.pdv_auto_lock !== false },
      { name: "auto_print_receipt", label: "Imprimir o recibo ao concluir a venda", type: "boolean", span: 3 },
      { name: "print_cancellation_receipt", label: "Imprimir comprovante de cancelamento", type: "boolean", span: 3 },
      { name: "require_payment_reference", label: "Exigir NSU/autorização no cartão e PIX", type: "boolean", span: 3,
        hint: "Desligado, o campo aparece no pagamento mas é opcional" },
      { name: "allow_store_credit_refund", label: "Permitir reembolso em crédito na loja", type: "boolean", span: 3,
        hint: "A devolução entra na carteira do cliente e pode abater compras futuras" },
    ] },
  { id: "receipt", key: "pdv", title: "Comprovante", icon: "pi pi-receipt",
    description: "O cupom não fiscal que sai na impressora térmica e em A4.", fields: receiptFields },
  { id: "credit", key: "pdv", title: "Crediário", icon: "pi pi-calendar",
    description: "A venda parcelada pela própria loja. O limite de cada cliente fica no cadastro dele.", fields: creditFields },
  { id: "stock", key: "stock", title: "Estoque", icon: "pi pi-box",
    description: "Edita a regra de estoque PADRÃO. Filial diferente usa outra (Estoque › Regras de estoque).", fields: [
      { name: "picking_strategy", label: "Ordem de saída", type: "select", options: picking.options, span: 3 },
      { name: "expiry_warning_days", label: "Avisar vencimento com (dias)", type: "number", span: 3 },
      { name: "block_expired", label: "Bloquear venda de lote vencido", type: "boolean", span: 3 },
      { name: "allow_negative_stock", label: "Permitir vender sem saldo (estoque negativo)", type: "boolean", span: 3 },
      { name: "fifo_by_entry", label: "Sem validade: sai o mais antigo", type: "boolean", span: 3,
        hint: "Guarda a data de entrada (FIFO)" },
    ] },
  { id: "cosmos", key: "cosmos", title: "Cosmos", icon: "pi pi-sparkles", visible: () => cosmosOn,
    description: "Recursos gerais da assistente de IA para a equipe e para a operação diária.", fields: [
      { name: "cosmos_daily_digest", label: "Resumo diário da equipe", type: "boolean", span: 3,
        hint: "Quem supervisiona recebe toda manhã o resumo do dia anterior (não gasta tokens)" },
      { name: "cosmos_voice_enabled", label: "Entrada por voz", type: "boolean", span: 3,
        hint: "Mostra o microfone para falar em vez de digitar; a resposta continua em texto" },
      { name: "cosmos_stock_advice", label: "Cosmos no estoque", type: "boolean", span: 3, visible: () => stockOn,
        hint: "Recomenda como organizar os endereços e avisa de entregas e recebimentos parados (não gasta tokens)" },
    ] },
  { id: "seo", key: "cosmos", title: "Analítico de SEO", icon: "pi pi-chart-line", visible: () => cosmosOn && seoOn,
    description: "Define como a Cosmos participa da análise e da melhoria dos textos dos produtos.", fields: [
      { name: "cosmos_seo_ai", label: "Sugestões da Cosmos", type: "boolean", span: 6,
        hint: "Sugere nome, título e resumo e avisa nos alertas. Gasta tokens" },
    ] },
  { id: "pricing", key: "cosmos", title: "Precificação", icon: "pi pi-tags", visible: () => pricing,
    description: "Compara cada produto com o mercado e deixa o novo preço aguardando aprovação. Nada muda sozinho.", fields: [
      { name: "cosmos_pricing_ai", label: "Cosmos na Precificação", type: "boolean", span: 6, visible: () => cosmosOn,
        hint: "Confere se a oferta é o mesmo produto. Gasta tokens" },
      { name: "price_tracking_enabled", label: "Rastrear preços no mercado (precificação)", type: "boolean", span: 6,
        hint: "Compara o título com marca e modelo, parte por parte. Sem nenhuma oferta aceita, procura pelo código de barras (EAN)" },
      { name: "price_tracking_hours", label: "Reler cada produto a cada", type: "select", span: 2, visible: tracking,
        options: [{ label: "6 horas", value: "6" }, { label: "12 horas", value: "12" }, { label: "Dia", value: "24" },
                  { label: "3 dias", value: "72" }, { label: "Semana", value: "168" }] },
      { name: "price_min_margin", label: "Margem mínima", type: "percent", span: 2, visible: tracking, max: 95,
        hint: "Sobre o preço de venda. Sugestão de baixar nunca passa disto" },
      { name: "price_band", label: "Faixa do mercado", type: "percent", span: 2, visible: tracking, max: 50,
        hint: "Até esta distância da mediana o preço está no mercado" },
      { name: "price_min_competitors", label: "Mínimo de concorrentes", type: "number", span: 3, visible: tracking,
        min: 1, max: 20, hint: "Menos ofertas do mesmo produto: só informa, não sugere" },
      { name: "price_match_min", label: "Confiança mínima do pareamento", type: "percent", span: 3, visible: tracking,
        min: 60, hint: "Oferta abaixo desta nota não conta como o mesmo produto" },
    ] },
];

async function save() {
  if (!dirty.value || saving.value) return;
  // Conferido aqui antes (CNPJ, telefone, CEP...): só vai ao servidor o que está no formato certo.
  errors.value = Object.fromEntries(SECTIONS.flatMap((section) => Object.entries(validate(section.fields, values.value[section.key]))
    .map(([name, message]) => [`${section.key}.${name}`, message])));
  if (Object.keys(errors.value).length) return notify.warn("Confira os campos destacados.");
  saving.value = true;
  try {
    const { data } = await http.patch<Settings>("/account/settings/", values.value);
    client.setQueryData(["account-settings"], data);
    notify.success("Configurações salvas", "O PDV das filiais pega as novas regras na próxima abertura.");
  } catch (error) {
    const details = (error as { response?: { data?: { error?: { message?: Record<string, Record<string, string[]>> } } } })
      .response?.data?.error?.message;
    if (details && typeof details === "object") {
      for (const [section, fields] of Object.entries(details)) {
        for (const [field, msgs] of Object.entries(fields ?? {})) errors.value[`${section}.${field}`] = [msgs].flat().join(" ");
      }
    }
    notify.error(error, "Configurações não salvas");
  } finally {
    saving.value = false;
  }
}
/** Saiu do campo: confere o que foi digitado (corrigido, o aviso some). */
function check(section: Section, field: FieldDef) {
  const key = `${section}.${field.name}`;
  const message = validateField(field, values.value[section]);
  errors.value = withError(errors.value, key, values.value[section][field.name] ? message : message && errors.value[key]);
}
function discard() {
  if (original.value) values.value = JSON.parse(original.value);
}
function onKey(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    void save();
  }
}
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));

const MODULES: Record<string, string> = {
  base: "Base (PDV, vendas, produtos, clientes e fiscal)", stock: "Estoque e compras", finance: "Financeiro",
  inbound_nfe: "NF-e de entrada", assets: "Patrimônio", sync: "Servidor local", pricing: "Precificação",
  seo: "Analítico de SEO", proposals: "Orçamentos e planos", cosmos: "Cosmos (assistente de IA)",
  service_orders: "Ordens de serviço", hr: "RH", boards: "Tarefas",
};
</script>

<template>
  <div class="page">
    <PageHeader title="Configurações da conta" icon="pi pi-cog"
                subtitle="Tudo que vale para a empresa inteira, num lugar só. Só o administrador vê esta página." />
    <div v-if="query.isPending.value" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando…</div>
    <template v-else-if="query.data.value">
      <SectionCard v-for="section in SECTIONS.filter((s) => !s.visible || s.visible())" :key="section.id"
                   :title="section.title" :icon="section.icon"
                   :description="section.description">
        <div v-if="section.key === 'account'" class="logo">
          <span class="logo__box" :class="{ 'logo__box--empty': !logoUrl }">
            <img :src="logoUrl ?? '/logo.svg'" alt="Logo da empresa" />
          </span>
          <div class="logo__text">
            <strong>Logo da empresa</strong>
            <small>{{ logoUrl ? "Vai no canto superior direito das impressões." : "Sem logo: as impressões usam o do Starrp." }}
              Envie uma imagem quadrada; ajustamos para 1080×1080.</small>
            <span class="logo__actions">
              <Button :label="logoUrl ? 'Trocar logo' : 'Enviar logo'" icon="pi pi-upload" size="small" severity="secondary"
                      outlined :loading="logoBusy" @click="logoInput?.click()" />
              <Button v-if="logoUrl" label="Remover" icon="pi pi-trash" size="small" severity="danger" text :disabled="logoBusy"
                      @click="removeLogo" />
            </span>
            <input :ref="keepLogoInput" type="file" accept="image/png,image/jpeg,image/webp" hidden @change="sendLogo" />
          </div>
        </div>
        <div class="grid-form">
          <template v-for="field in section.fields" :key="field.name">
          <FormField v-if="!field.visible || field.visible(values[section.key])" v-model="values[section.key][field.name]" :field="field"
                     :context="values[section.key]" :error="errors[`${section.key}.${field.name}`]"
                     @check="check(section.key, field)" />
          </template>
        </div>
      </SectionCard>
      <SectionCard title="Plano e módulos" icon="pi pi-star" description="O que a sua assinatura inclui. Para mudar, fale com o suporte.">
        <dl class="plan">
          <div><dt>Plano</dt><dd>{{ query.data.value.plan.name }}</dd></div>
          <div><dt>Situação</dt><dd>{{ query.data.value.plan.status }}</dd></div>
          <div><dt>Filiais</dt><dd>{{ query.data.value.plan.stores }}</dd></div>
          <div class="wide"><dt>Módulos</dt>
            <dd class="chips"><span v-for="m in query.data.value.plan.modules" :key="m" class="chip">{{ MODULES[m] ?? m }}</span></dd></div>
        </dl>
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
.logo { display: flex; gap: 16px; align-items: center; margin-bottom: 18px; padding-bottom: 18px; border-bottom: 1px solid var(--border-subtle); }
.logo__box { width: 96px; height: 96px; border-radius: 14px; overflow: hidden; flex-shrink: 0; display: grid; place-items: center;
             border: 1px solid var(--border); background: #fff; }
.logo__box img { width: 100%; height: 100%; object-fit: contain; }
.logo__box--empty { opacity: 0.7; border-style: dashed; }
.logo__box--empty img { width: 70%; height: 70%; }
.logo__text { display: flex; flex-direction: column; gap: 6px; }
.logo__text strong { color: var(--text-strong); font-size: 14px; }
.logo__text small { color: var(--text-muted); font-size: 12.5px; max-width: 520px; }
.logo__actions { display: flex; gap: 6px; }
.notice { margin: 0 0 14px; padding: 8px 12px; border-radius: 8px; font-size: 12.5px; background: var(--warning-subtle);
          color: var(--warning-text); }
.plan { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px 18px; margin: 0; }
.plan .wide { grid-column: 1 / -1; }
.plan dt { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.plan dd { margin: 4px 0 0; color: var(--text-strong); font-weight: 600; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { padding: 4px 10px; border-radius: 999px; background: var(--brand-subtle); color: var(--text-brand); font-size: 12.5px; }
.bar {
  position: sticky; bottom: 12px; display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-radius: 12px;
  border: 1px solid var(--border); background: var(--surface-card); box-shadow: var(--shadow-md);
}
.state { margin-right: auto; display: flex; gap: 8px; align-items: center; font-size: 13px; font-weight: 600; color: var(--success-text); }
.state.dirty { color: var(--warning-text); }
.state i { font-size: 11px; }
kbd { font: 600 10.5px/1 var(--font-mono); padding: 3px 6px; border-radius: 4px; border: 1px solid var(--border); color: var(--text-muted); }
@media (max-width: 760px) { .plan { grid-template-columns: 1fr 1fr; } }
</style>
