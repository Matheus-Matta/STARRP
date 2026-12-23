<script setup lang="ts">
/**
 * Novo pedido do afiliado: o cliente (da base da loja, ou um novo cadastrado ali mesmo), os produtos e como o cliente
 * recebe — retirada na loja (o padrão) ou entrega num endereço do cliente, com o frete das tabelas da filial.
 * Vai para a loja como pedido guardado; o caixa retoma no PDV, recebe e conclui (só então a comissão nasce).
 * Preço e frete aqui são prévia: quem calcula é o servidor, e o afiliado não dá desconto nem mexe em preço.
 */
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import InputNumber from "primevue/inputnumber";
import SelectButton from "primevue/selectbutton";
import Textarea from "primevue/textarea";
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { affiliateOrdersApi } from "@/api/affiliates";
import { http } from "@/api/http";
import AffiliateAddressDialog from "@/components/affiliates/AffiliateAddressDialog.vue";
import PageHeader from "@/components/common/PageHeader.vue";
import type { Address } from "@/components/resource/AddressListField.vue";
import RelationSelect from "@/components/resource/RelationSelect.vue";
import { useNotify } from "@/composables/useNotify";
import { money } from "@/utils/format";

type Line = { variant: string | null; name: string; price: number; quantity: number };
type CustomerInfo = { id: string; name: string; document: string; phone: string; email: string; can_edit: boolean;
                      addresses: (Address & { id: string })[] };
type Quote = { table: string; table_name: string; value: string | null; lead_days: number | null; detail: string;
               error: string };

const router = useRouter();
const notify = useNotify();
const customerRelation = { endpoint: "/customers/" };
const variantRelation = { endpoint: "/catalog/variants/", labelKey: "display_name", params: { is_active: "true" } };
const MODES = [{ label: "Retirada na loja", value: "pickup", icon: "pi pi-shop" },
               { label: "Entrega", value: "delivery", icon: "pi pi-truck" }];

const customer = ref<string | null>(null);
const info = ref<CustomerInfo | null>(null);
const mode = ref<"pickup" | "delivery">("pickup");
const address = ref<string | null>(null);
const quotes = ref<Quote[]>([]);
const quoting = ref(false);
const table = ref<string | null>(null);
const addingAddress = ref(false);
const notes = ref("");
const lines = ref<Line[]>([{ variant: null, name: "", price: 0, quantity: 1 }]);
const saving = ref(false);

const filled = computed(() => lines.value.filter((l) => l.variant && l.quantity > 0));
const itemsTotal = computed(() => filled.value.reduce((sum, l) => sum + l.price * l.quantity, 0));
const quote = computed(() => quotes.value.find((q) => q.table === table.value && q.value !== null) ?? null);
const freight = computed(() => (mode.value === "delivery" && quote.value ? Number(quote.value.value) : 0));
const deliveryReady = computed(() => mode.value === "pickup" || Boolean(address.value && quote.value));
const ready = computed(() => Boolean(customer.value) && filled.value.length > 0 && deliveryReady.value);
const addressText = (a: Address) => [`${a.street}, ${a.number}`, a.complement, a.district, `${a.city}/${a.state}`]
  .filter(Boolean).join(" · ");

/* Cliente escolhido (ou criado no campo): os dados e os endereços dele. */
async function loadCustomer(id: string | null, keep?: string) {
  info.value = null;
  if (!id) return;
  try {
    info.value = (await http.get<CustomerInfo>(`/customers/${id}/`)).data;
  } catch (error) {
    notify.error(error, "Cliente não carregado");
    return;
  }
  const rows = info.value.addresses ?? [];
  address.value = keep ?? (rows.find((a) => a.is_default) ?? rows[0])?.id ?? null;
}
watch(customer, (id) => loadCustomer(id));

/* Entrega: as tabelas da filial cotadas para o endereço escolhido; a mais barata que atende já vem marcada. */
watch([mode, address], async () => {
  quotes.value = [];
  table.value = null;
  if (mode.value !== "delivery" || !customer.value || !address.value) return;
  quoting.value = true;
  try {
    quotes.value = (await http.get<Quote[]>("/affiliate-portal/orders/quote/",
                                            { params: { customer: customer.value, address: address.value } })).data;
    table.value = quotes.value.find((q) => q.value !== null)?.table ?? null;
  } catch (error) {
    notify.error(error, "Frete não cotado");
  } finally {
    quoting.value = false;
  }
});

async function addressAdded(row?: Address) {
  addingAddress.value = false;
  await loadCustomer(customer.value, row?.id);
}

async function pick(index: number, id: string | null) {
  const line = lines.value[index]!;
  Object.assign(line, { variant: id, name: "", price: 0 });
  if (!id) return;
  try {
    const { data } = await http.get<{ display_name: string; price: string }>(`/catalog/variants/${id}/`);
    if (line.variant === id) Object.assign(line, { name: data.display_name, price: Number(data.price) });
  } catch {
    // Sem a prévia do preço: o servidor calcula ao enviar.
  }
  if (lines.value.at(-1)?.variant) lines.value.push({ variant: null, name: "", price: 0, quantity: 1 });
}

function remove(index: number) {
  lines.value.splice(index, 1);
  if (!lines.value.length) lines.value.push({ variant: null, name: "", price: 0, quantity: 1 });
}

async function send() {
  if (!ready.value || saving.value) return;
  saving.value = true;
  try {
    const order = await affiliateOrdersApi.create({
      customer: customer.value!, notes: notes.value,
      items: filled.value.map((l) => ({ variant: l.variant!, quantity: String(l.quantity) })),
      delivery: mode.value === "delivery" ? { address: address.value!, table: table.value! } : null,
    });
    notify.success(`Pedido ${order.number} enviado à loja`, "O caixa recebe e conclui; a comissão aparece no seu painel.");
    await router.push(`/cadastros/meus-pedidos/${order.id}`);
  } catch (error) {
    notify.error(error, "Pedido não enviado");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section class="page">
    <PageHeader title="Novo pedido" icon="pi pi-shopping-cart"
                subtitle="Monte o pedido do cliente; a loja recebe o pagamento e conclui a venda.">
      <RouterLink to="/cadastros/meus-pedidos"><Button label="Meus pedidos" icon="pi pi-list" outlined size="small" /></RouterLink>
    </PageHeader>

    <div class="card block">
      <h2><i class="pi pi-user" /> Cliente</h2>
      <RelationSelect v-model="customer" :relation="customerRelation" creatable
                      placeholder="Buscar por nome, CPF/CNPJ ou telefone — ou digite o nome para cadastrar" />
      <div v-if="info" class="who">
        <div class="who__data">
          <strong>{{ info.name }}</strong>
          <span v-if="info.document">{{ info.document }}</span>
          <span v-if="info.phone"><i class="pi pi-phone" /> {{ info.phone }}</span>
          <span v-if="info.email"><i class="pi pi-envelope" /> {{ info.email }}</span>
          <span v-if="!info.phone && !info.email" class="muted">Sem telefone nem e-mail no cadastro.</span>
        </div>
        <RouterLink v-if="info.can_edit" :to="`/cadastros/meus-clientes/${info.id}`">
          <Button label="Editar cliente" icon="pi pi-pencil" text size="small" />
        </RouterLink>
      </div>
    </div>

    <div class="card block">
      <h2><i class="pi pi-box" /> Produtos</h2>
      <div class="lines">
        <div class="line head-row"><span>Produto</span><span>Qtd.</span><span>Preço</span><span>Total</span><span /></div>
        <div v-for="(l, i) in lines" :key="i" class="line">
          <RelationSelect :model-value="l.variant" :relation="variantRelation" placeholder="Buscar no catálogo"
                          @update:model-value="pick(i, ($event ?? null) as string | null)" />
          <InputNumber v-model="l.quantity" :min="0.001" :max="9999" :max-fraction-digits="3" locale="pt-BR" fluid />
          <span class="num">{{ l.variant ? money(l.price) : "—" }}</span>
          <span class="num">{{ l.variant ? money(l.price * l.quantity) : "—" }}</span>
          <Button icon="pi pi-trash" text severity="secondary" aria-label="Tirar" :disabled="!l.variant && lines.length === 1"
                  @click="remove(i)" />
        </div>
      </div>
    </div>

    <div class="card block">
      <h2><i class="pi pi-truck" /> Entrega</h2>
      <SelectButton v-model="mode" :options="MODES" option-label="label" option-value="value" :allow-empty="false">
        <template #option="{ option }"><i :class="option.icon" /> {{ option.label }}</template>
      </SelectButton>
      <p v-if="mode === 'pickup'" class="muted">O cliente retira o pedido na loja, sem frete.</p>
      <template v-else>
        <p v-if="!info" class="muted">Escolha o cliente para ver os endereços dele.</p>
        <template v-else>
          <div class="choices">
            <label v-for="a in info.addresses" :key="a.id" class="choice" :class="{ on: address === a.id }">
              <input v-model="address" type="radio" name="address" :value="a.id" />
              <span><strong>{{ a.label || "Endereço" }}</strong> · {{ addressText(a) }}
                <small v-if="a.zip_code" class="muted">CEP {{ a.zip_code }}</small></span>
            </label>
            <p v-if="!info.addresses.length" class="muted">Este cliente ainda não tem endereço.</p>
          </div>
          <Button label="Novo endereço" icon="pi pi-plus" text size="small" class="self-start" @click="addingAddress = true" />
          <div v-if="address" class="choices">
            <p v-if="quoting" class="muted"><i class="pi pi-spin pi-spinner" /> Cotando o frete…</p>
            <label v-for="q in quotes" :key="q.table" class="choice" :class="{ on: table === q.table, off: q.value === null }">
              <input v-model="table" type="radio" name="table" :value="q.table" :disabled="q.value === null" />
              <span><strong>{{ q.table_name }}</strong>
                <template v-if="q.value !== null"> · {{ money(q.value) }} ·
                  {{ q.lead_days ? `${q.lead_days} dia(s) útil(eis)` : "no mesmo dia" }}</template>
                <small v-else class="muted"> · {{ q.error || "não atende este endereço" }}</small></span>
            </label>
            <p v-if="!quoting && !quotes.length" class="muted">A loja não tem tabela de frete: combine a entrega na observação
              ou escolha retirada.</p>
          </div>
        </template>
      </template>
    </div>

    <div class="card block">
      <label class="field">
        <span>Observação para a loja</span>
        <Textarea v-model="notes" rows="2" maxlength="500" auto-resize
                  placeholder="Ex.: cliente passa à tarde; presente — embalar." />
      </label>
      <footer class="foot">
        <div class="sums">
          <span>Produtos <b>{{ money(itemsTotal) }}</b></span>
          <span v-if="mode === 'delivery'">Frete <b>{{ quote ? money(freight) : "—" }}</b></span>
          <strong>{{ money(itemsTotal + freight) }}</strong>
          <small class="muted">Prévia pelo catálogo; promoções a loja confirma no caixa.</small>
        </div>
        <Button label="Enviar pedido à loja" icon="pi pi-send" :loading="saving" :disabled="!ready" @click="send" />
      </footer>
    </div>

    <Dialog v-model:visible="addingAddress" modal header="Novo endereço do cliente" :style="{ width: 'min(640px, 95vw)' }">
      <AffiliateAddressDialog v-if="customer" :customer="customer" @done="addressAdded" />
    </Dialog>
  </section>
</template>

<style scoped>
.block { display: flex; flex-direction: column; gap: 12px; padding: 16px; }
.block h2 { margin: 0; font-size: 15px; color: var(--text-strong); display: flex; align-items: center; gap: 8px; }
.who { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 10px 12px;
       border: 1px solid var(--border); border-radius: var(--radius-md, 8px); background: var(--surface-ground, transparent); }
.who__data { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 13px; align-items: center; }
.field { display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.field > span { font-weight: 600; color: var(--text-strong); }
.lines { display: flex; flex-direction: column; gap: 8px; }
.line { display: grid; grid-template-columns: minmax(0, 1fr) 110px 110px 120px 40px; gap: 8px; align-items: center; }
.head-row { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.choices { display: flex; flex-direction: column; gap: 6px; }
.choice { display: flex; gap: 10px; align-items: flex-start; padding: 8px 10px; border: 1px solid var(--border);
          border-radius: var(--radius-md, 8px); cursor: pointer; font-size: 13px; }
.choice.on { border-color: var(--brand); background: var(--brand-subtle); }
.choice.off { opacity: 0.6; cursor: default; }
.self-start { align-self: flex-start; }
.foot { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
        border-top: 1px solid var(--border); padding-top: 12px; }
.sums { display: flex; flex-direction: column; gap: 2px; font-size: 13px; }
.sums strong { font-size: 20px; color: var(--text-strong); }
.muted { color: var(--text-muted); margin: 0; }
@media (max-width: 720px) {
  .line { grid-template-columns: minmax(0, 1fr) 90px 40px; }
  .line > .num, .head-row > span:nth-child(3), .head-row > span:nth-child(4) { display: none; }
}
</style>
