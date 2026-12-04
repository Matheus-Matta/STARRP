<script setup lang="ts">
/**
 * Painel da OS, acima das abas: em que passo está (entrada → bancada → orçamento → execução → saída), o resumo da
 * entrada (o que é, defeito, acessórios), o prazo de retirada e o HISTÓRICO DE BANCADA — o técnico registra aqui o
 * diagnóstico, os testes, as peças e os contatos; fica arquivado e entra na busca da lista.
 */
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import Textarea from "primevue/textarea";
import { computed, ref } from "vue";
import { RouterLink } from "vue-router";

import { type ServiceOrderEntry, type ServiceOrderEntryKind, type ServiceOrderItemRow, serviceOrdersApi } from "@/api/serviceOrders";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { useSession } from "@/stores/session";
import { date, dateTime, money } from "@/utils/format";

const props = defineProps<{ ctx: FormActionContext }>();
const v = computed(() => props.ctx.values);
const session = useSession();
const notify = useNotify();

const KINDS: { label: string; value: ServiceOrderEntryKind }[] = [
  { label: "Observação", value: "note" }, { label: "Diagnóstico", value: "diagnosis" }, { label: "Teste", value: "test" },
  { label: "Peça", value: "part" }, { label: "Contato com o cliente", value: "contact" },
];
const ICONS: Record<string, string> = { note: "pi pi-pencil", diagnosis: "pi pi-search", test: "pi pi-bolt", part: "pi pi-box",
  contact: "pi pi-phone", status: "pi pi-flag" };

const entries = computed(() => (v.value.entries ?? []) as ServiceOrderEntry[]);
const accessories = computed(() => (v.value.accessories ?? []) as string[]);
const titles = computed(() => (v.value.titles ?? []) as { id: string; description: string; total: string }[]);
const proposal = computed(() => v.value.proposal_info as { id: string; number: number; status_label: string } | null);
/** Aberta pela venda (serviço com "abre ordem de serviço na venda"): já paga; segue a venda. */
const sale = computed(() => v.value.sale_info as { id: string; number: number; status_label: string } | null);
const status = computed(() => String(v.value.status ?? ""));
const canWrite = computed(() => session.can("service_orders.update"));

const ORDER = ["received", "bench", "waiting", "approved", "ready", "delivered"];
const steps = computed(() => {
  const closedWithout = ["pickup", "discarded"].includes(status.value)
    || (status.value === "delivered" && v.value.outcome && v.value.outcome !== "repaired");
  const at = ORDER.indexOf(status.value === "pickup" ? "ready" : status.value === "discarded" ? "delivered" : status.value);
  const list = [
    { key: "received", label: "Entrada", icon: "pi pi-sign-in" },
    { key: "bench", label: "Bancada", icon: "pi pi-wrench" },
    { key: "waiting", label: "Orçamento", icon: "pi pi-file-edit" },
    { key: "approved", label: "Execução", icon: "pi pi-cog" },
    closedWithout
      ? { key: "ready", label: v.value.outcome === "declined" ? "Recusado" : "Sem conserto", icon: "pi pi-times-circle", bad: true }
      : { key: "ready", label: "Pronto", icon: "pi pi-check-circle" },
    status.value === "discarded"
      ? { key: "delivered", label: "Descartado", icon: "pi pi-trash", bad: true }
      : { key: "delivered", label: "Retirado", icon: "pi pi-sign-out" },
  ];
  return list.map((s, i) => ({ ...s, done: status.value !== "cancelled" && i <= at, now: i === at }));
});

/* ── Próximo passo: a ação que cabe agora, já preenchida (o cliente está no balcão) ── */
const who = ref(String(v.value.customer_name ?? ""));
const items = computed(() => (v.value.items ?? []) as ServiceOrderItemRow[]);
const liveTotal = computed(() => items.value.reduce((sum, i) => sum + Number(i.quantity || 0) * Number(i.unit_price || 0), 0));
/** Itens mexidos e não salvos: aprovar agora cobraria o valor antigo. */
const unsaved = computed(() => Math.abs(liveTotal.value - Number(v.value.total ?? 0)) > 0.004);
const quoted = computed(() => Number(v.value.total ?? 0) > 0 && items.value.length > 0);
const acting = ref("");
async function step(name: string, action: () => Promise<unknown>, message: string) {
  acting.value = name;
  try {
    await action();
    notify.success(message);
    await props.ctx.reload();
  } catch (error) {
    notify.error(error, "Não foi possível");
  } finally {
    acting.value = "";
  }
}
const id = props.ctx.id;
const quick = {
  bench: () => step("bench", () => serviceOrdersApi.start(id), "Na bancada."),
  approve: () => step("approve", () => serviceOrdersApi.approve(id, who.value, "Balcão"), "Aprovado: pode executar."),
  finish: () => step("finish", () => serviceOrdersApi.finish(id), "Pronto para retirada."),
  /** O cliente esperou na loja: fica pronto e é retirado na sequência (as duas etapas no histórico). */
  finishAndDeliver: () => step("both", async () => {
    await serviceOrdersApi.finish(id);
    await serviceOrdersApi.deliver(id, { to: who.value });
  }, "Pronto e retirado."),
  deliver: () => step("deliver", () => serviceOrdersApi.deliver(id, { to: who.value }), "Retirada registrada."),
};

const kind = ref<ServiceOrderEntryKind>("note");
const text = ref("");
const saving = ref(false);
async function addEntry() {
  if (text.value.trim().length < 2) return;
  saving.value = true;
  try {
    await serviceOrdersApi.addEntry(props.ctx.id, kind.value, text.value);
    text.value = "";
    await props.ctx.reload();
  } catch (error) {
    notify.error(error, "Não foi possível registrar");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section class="panel">
    <ol class="steps" :class="{ 'steps--off': status === 'cancelled' }">
      <li v-for="s in steps" :key="s.key" :class="{ on: s.done, now: s.now, bad: 'bad' in s && s.bad }">
        <i :class="s.icon" /><b>{{ s.label }}</b>
      </li>
    </ol>
    <p v-if="status === 'cancelled'" class="warn"><i class="pi pi-ban" /> OS cancelada.</p>

    <!-- Próximo passo -->
    <div v-if="canWrite && !['delivered', 'discarded', 'cancelled'].includes(status)" class="next">
      <template v-if="status === 'received' && !quoted">
        <span class="next__text"><b>Próximo passo:</b> levar para a bancada e diagnosticar.</span>
        <Button label="Levar para a bancada" icon="pi pi-wrench" size="small" :loading="acting === 'bench'" @click="quick.bench" />
      </template>
      <template v-else-if="['received', 'bench', 'waiting'].includes(status)">
        <template v-if="!quoted || unsaved">
          <span class="next__text"><b>Próximo passo:</b>
            {{ unsaved ? "salve o orçamento (botão Salvar) para aprovar com o valor novo." :
              "em Orçamento, adicione as peças e a mão de obra e salve." }}</span>
        </template>
        <template v-else>
          <span class="next__text"><b>Orçamento de {{ money(v.total) }}.</b>
            {{ status === "waiting" ? "Enviado pelo link; se o cliente aprovar aqui, vale na hora." : "O cliente aprovou?" }}</span>
          <span class="next__form">
            <InputText v-model="who" size="small" placeholder="Quem aprovou" aria-label="Quem aprovou" class="next__who" />
            <Button label="Cliente aprovou agora" icon="pi pi-check" severity="success" size="small" :loading="acting === 'approve'"
                    :disabled="who.trim().length < 3" @click="quick.approve" />
          </span>
        </template>
      </template>
      <template v-else-if="status === 'approved'">
        <span class="next__text"><b>Em execução.</b> Terminou o serviço?</span>
        <span class="next__form">
          <Button label="Serviço pronto" icon="pi pi-check-circle" severity="success" size="small" :loading="acting === 'finish'"
                  @click="quick.finish" />
          <InputText v-model="who" size="small" placeholder="Quem retirou" aria-label="Quem retirou" class="next__who" />
          <Button label="Pronto e já retirado" icon="pi pi-sign-out" size="small" outlined :loading="acting === 'both'"
                  :disabled="who.trim().length < 3" title="O cliente esperou na loja" @click="quick.finishAndDeliver" />
        </span>
      </template>
      <template v-else-if="['ready', 'pickup'].includes(status)">
        <span class="next__text"><b>{{ status === "ready" ? "Pronto." : "Aguardando o dono." }}</b> O cliente veio buscar?</span>
        <span class="next__form">
          <InputText v-model="who" size="small" placeholder="Quem retirou" aria-label="Quem retirou" class="next__who" />
          <Button label="Cliente retirou" icon="pi pi-sign-out" size="small" :loading="acting === 'deliver'"
                  :disabled="who.trim().length < 3" @click="quick.deliver" />
        </span>
      </template>
    </div>
    <p v-if="v.overdue" class="warn warn--bad">
      <i class="pi pi-exclamation-triangle" /> Prazo de retirada vencido em {{ date(v.pickup_deadline) }}. Avise o cliente; sem
      retirada, pode ser descartado com autorização.
    </p>
    <p v-else-if="v.pickup_deadline && ['ready', 'pickup'].includes(status)" class="warn">
      <i class="pi pi-clock" /> Aguardando o cliente retirar até {{ date(v.pickup_deadline) }}.
    </p>

    <div class="facts">
      <div><small>Equipamento</small><b>{{ [v.item, v.brand, v.model_name].filter(Boolean).join(" · ") }}</b>
        <small v-if="v.serial">Nº de série {{ v.serial }}</small></div>
      <div><small>Defeito relatado</small><span>{{ v.reported_problem }}</span></div>
      <div><small>Acessórios</small>
        <span v-if="accessories.length" class="chips"><span v-for="a in accessories" :key="a" class="chip">{{ a }}</span></span>
        <span v-else>Nenhum</span>
      </div>
      <div><small>Entrada</small><span>{{ dateTime(v.created_at) }} · {{ v.received_by_name ?? "—" }}</span>
        <small v-if="v.assignee_name">Técnico: {{ v.assignee_name }}</small></div>
      <div><small>Orçamento</small><b>{{ money(v.total) }}</b>
        <small v-if="v.approved_name">Aprovado por {{ v.approved_name }} ({{ v.approved_channel }})</small></div>
      <div v-if="v.delivered_to"><small>Retirado por</small><span>{{ v.delivered_to }}</span>
        <small>{{ dateTime(v.delivered_at) }}</small></div>
      <div v-if="v.discard_reason"><small>Descarte</small><span>{{ v.discard_reason }}</span>
        <small>Autorizado por {{ v.discard_authorized_by_name }}</small></div>
    </div>

    <div v-if="proposal || titles.length || sale" class="links">
      <RouterLink v-if="sale" :to="`/cadastros/vendas/${sale.id}`">
        <i class="pi pi-shopping-cart" /> Aberta pela venda nº {{ sale.number }} (paga) · {{ sale.status_label }}
      </RouterLink>
      <RouterLink v-if="proposal" :to="`/cadastros/orcamentos/${proposal.id}`">
        <i class="pi pi-file-edit" /> Orçamento nº {{ proposal.number }} · {{ proposal.status_label }}
      </RouterLink>
      <RouterLink v-for="t in titles" :key="t.id" :to="`/cadastros/contas-a-receber/${t.id}`">
        <i class="pi pi-wallet" /> {{ t.description }} · {{ money(t.total) }}
      </RouterLink>
    </div>

    <section class="bench">
      <h3><i class="pi pi-wrench" /> Histórico de bancada</h3>
      <form v-if="canWrite && !['discarded', 'cancelled'].includes(status)" class="bench__new" @submit.prevent="addEntry">
        <Select v-model="kind" :options="KINDS" option-label="label" option-value="value" class="bench__kind" aria-label="Tipo" />
        <Textarea v-model="text" rows="2" auto-resize placeholder="O que foi feito, medido ou encontrado…" class="bench__text" />
        <Button type="submit" label="Registrar" icon="pi pi-plus" :loading="saving" :disabled="text.trim().length < 2" />
      </form>
      <ol class="bench__list">
        <li v-for="e in [...entries].reverse()" :key="e.id" :class="`k-${e.kind}`">
          <i :class="ICONS[e.kind] ?? 'pi pi-circle'" />
          <div>
            <header><b>{{ e.kind_label }}</b> <small>{{ dateTime(e.at) }}<template v-if="e.author"> · {{ e.author }}</template></small></header>
            <p>{{ e.text }}</p>
          </div>
        </li>
      </ol>
    </section>
  </section>
</template>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 14px; padding: 16px 18px; border-radius: 12px; background: var(--surface-card);
         border: 1px solid var(--border); }
.steps { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
.steps li { display: flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 999px; font-size: 12px;
            background: var(--surface-sunken); color: var(--text-muted); }
.steps li.on { background: color-mix(in srgb, var(--brand) 12%, var(--surface-card)); color: var(--text-strong); }
.steps li.now { outline: 2px solid var(--brand); }
.steps li.bad.on { background: color-mix(in srgb, var(--danger) 12%, var(--surface-card)); }
.steps--off li { opacity: 0.5; }
.warn { margin: 0; display: flex; gap: 8px; align-items: center; padding: 8px 12px; border-radius: 8px; font-size: 13px;
        background: color-mix(in srgb, var(--warning) 12%, var(--surface-card)); color: var(--text-body); }
.warn--bad { background: color-mix(in srgb, var(--danger) 12%, var(--surface-card)); }
.next { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 14px; padding: 10px 14px;
        border-radius: 10px; border: 1px solid var(--brand-border, var(--border)); background: var(--brand-subtle, var(--surface-sunken)); }
.next__text { font-size: 13px; color: var(--text-body); }
.next__text b { color: var(--text-strong); }
.next__form { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.next__who { width: 190px; }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px 18px; }
.facts > div { display: flex; flex-direction: column; gap: 2px; min-width: 0; font-size: 13px; color: var(--text-body); }
.facts small { font-size: 12px; color: var(--text-muted); }
.facts b { color: var(--text-strong); }
.chips { display: flex; flex-wrap: wrap; gap: 4px; }
.chip { padding: 1px 8px; border-radius: 999px; background: var(--surface-sunken); font-size: 12px; }
.links { display: flex; flex-wrap: wrap; gap: 8px 16px; font-size: 13px; }
.links a { color: var(--text-brand); text-decoration: none; display: inline-flex; gap: 6px; align-items: center; }
.bench { display: flex; flex-direction: column; gap: 10px; border-top: 1px solid var(--border-subtle); padding-top: 12px; }
.bench h3 { margin: 0; font: 600 14px var(--font-sans); color: var(--text-strong); display: flex; gap: 8px; align-items: center; }
.bench__new { display: grid; grid-template-columns: 190px 1fr auto; gap: 8px; align-items: start; }
.bench__text { width: 100%; }
.bench__list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.bench__list li { display: flex; gap: 10px; }
.bench__list li > i { margin-top: 3px; font-size: 12px; color: var(--text-brand); width: 14px; }
.bench__list .k-status > i { color: var(--text-muted); }
.bench__list header { font-size: 12.5px; color: var(--text-strong); }
.bench__list header small { color: var(--text-muted); font-weight: 400; margin-left: 4px; }
.bench__list p { margin: 2px 0 0; font-size: 13px; line-height: 1.5; color: var(--text-body); white-space: pre-line; overflow-wrap: anywhere; }
@media (max-width: 700px) { .bench__new { grid-template-columns: 1fr; } }
</style>
