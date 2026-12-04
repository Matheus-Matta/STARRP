<script setup lang="ts">
/**
 * Assinantes (só a conta master): quem usa o sistema, em que plano e até quando vai o teste. Daqui se troca o plano,
 * estende o teste e suspende/reativa a conta, sem entrar no admin do Django. Plano pago e ativo, com a ação ligada
 * no admin, já lança a mensalidade como conta a receber recorrente na filial padrão da conta master.
 */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import Column from "primevue/column";
import DataTable from "primevue/datatable";
import Dialog from "primevue/dialog";
import IconField from "primevue/iconfield";
import InputIcon from "primevue/inputicon";
import InputNumber from "primevue/inputnumber";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import SelectButton from "primevue/selectbutton";
import Tag from "primevue/tag";
import { useConfirm } from "primevue/useconfirm";
import { computed, ref, watch } from "vue";

import { type AccountState, type PlatformAccount, platformApi } from "@/api/platform";
import EmptyState from "@/components/common/EmptyState.vue";
import PageHeader from "@/components/common/PageHeader.vue";
import { useNotify } from "@/composables/useNotify";
import { date, money } from "@/utils/format";

const notify = useNotify();
const confirm = useConfirm();
const queryClient = useQueryClient();
const search = ref("");
const typed = ref("");
const state = ref<AccountState | "">("");
let timer: ReturnType<typeof setTimeout> | undefined;
watch(typed, (value) => { clearTimeout(timer); timer = setTimeout(() => { search.value = value.trim(); }, 300); });

const listQuery = useQuery({
  queryKey: ["platform-accounts", search, state],
  queryFn: () => platformApi.accounts({ search: search.value || undefined, state: state.value || undefined }),
});
const plansQuery = useQuery({ queryKey: ["platform-plans"], queryFn: platformApi.plans });
const rows = computed(() => listQuery.data.value?.results ?? []);
const counts = computed(() => listQuery.data.value?.counts);

const STATES: Record<AccountState, { label: string; severity: "info" | "success" | "danger" | "secondary" }> = {
  trial: { label: "Em teste", severity: "info" },
  active: { label: "Assinante", severity: "success" },
  blocked: { label: "Teste acabou", severity: "danger" },
  suspended: { label: "Suspensa", severity: "secondary" },
};
const filters = computed(() => [
  { label: "Todas", value: "" },
  ...(Object.keys(STATES) as AccountState[]).map((key) => ({
    label: `${STATES[key].label}${counts.value ? ` (${counts.value[key]})` : ""}`, value: key })),
]);
const SUB_STATUS = [
  { label: "Ativa (paga)", value: "active" }, { label: "Teste", value: "trial" },
  { label: "Em atraso", value: "past_due" }, { label: "Cancelada", value: "canceled" },
];

// Diálogo de plano e de teste.
const editing = ref<PlatformAccount | null>(null);
const mode = ref<"plan" | "trial">("plan");
const planId = ref<string | null>(null);
const subStatus = ref("active");
const days = ref(7);
const busy = ref(false);
const chosenPlan = computed(() => plansQuery.data.value?.find((p) => p.id === planId.value));

function open(row: PlatformAccount, which: "plan" | "trial") {
  editing.value = row;
  mode.value = which;
  planId.value = row.plan?.id ?? null;
  subStatus.value = row.subscription_status && row.subscription_status !== "trial" ? row.subscription_status : "active";
  days.value = 7;
}

async function run(action: () => Promise<unknown>, message: string) {
  busy.value = true;
  try {
    await action();
    notify.success(message);
    editing.value = null;
    await queryClient.invalidateQueries({ queryKey: ["platform-accounts"] });
  } catch (error) {
    notify.error(error);
  } finally {
    busy.value = false;
  }
}

function save() {
  const row = editing.value;
  if (!row) return;
  if (mode.value === "trial") {
    run(() => platformApi.extendTrial(row.id, days.value), `Teste de ${row.name} estendido em ${days.value} dia(s).`);
  } else if (planId.value) {
    run(() => platformApi.setPlan(row.id, { plan: planId.value!, status: subStatus.value,
                                            trial_days: subStatus.value === "trial" ? days.value : undefined }),
        `Plano de ${row.name} atualizado.`);
  }
}

function toggleStatus(row: PlatformAccount) {
  const suspend = row.status === "active";
  confirm.require({
    header: suspend ? "Suspender a conta?" : "Reativar a conta?",
    message: suspend ? `Ninguém de ${row.name} consegue entrar até reativar. Os dados ficam guardados.`
      : `${row.name} volta a entrar normalmente.`,
    acceptProps: { label: suspend ? "Suspender" : "Reativar", severity: suspend ? "danger" : "success" },
    rejectProps: { label: "Voltar", text: true },
    accept: () => run(() => platformApi.setStatus(row.id, suspend ? "suspended" : "active"),
                      suspend ? "Conta suspensa." : "Conta reativada."),
  });
}

function trialText(row: PlatformAccount) {
  if (!row.trial_ends_at) return "";
  if (row.state === "blocked") return `acabou em ${date(row.trial_ends_at)}`;
  return row.trial_days_left === 1 ? "falta 1 dia" : `faltam ${row.trial_days_left} dias`;
}
</script>

<template>
  <div class="page platform">
    <PageHeader title="Assinantes" icon="pi pi-building"
                subtitle="As contas que usam o sistema: plano, teste grátis e acesso. Só a conta master vê esta tela." />

    <div class="platform__bar">
      <IconField class="platform__search"><InputIcon class="pi pi-search" />
        <InputText v-model="typed" placeholder="Buscar por nome, CPF/CNPJ ou e-mail" fluid /></IconField>
      <SelectButton v-model="state" :options="filters" option-label="label" option-value="value" :allow-empty="false" size="small" />
    </div>

    <DataTable :value="rows" :loading="listQuery.isLoading.value" data-key="id" responsive-layout="stack" breakpoint="860px">
      <template #empty>
        <EmptyState icon="pi pi-building" title="Nenhuma conta" description="Quem se cadastrar pelo site aparece aqui." />
      </template>
      <Column header="Conta">
        <template #body="{ data }">
          <div class="platform__name">
            <strong>{{ data.name }} <Tag v-if="data.is_master" value="Master" severity="contrast" /></strong>
            <small>{{ [data.document, data.email, data.phone].filter(Boolean).join(" · ") || "Sem contato" }}</small>
          </div>
        </template>
      </Column>
      <Column header="Situação">
        <template #body="{ data }">
          <div class="platform__state">
            <Tag :value="STATES[data.state as AccountState].label" :severity="STATES[data.state as AccountState].severity" />
            <small v-if="data.trial_ends_at">{{ trialText(data) }}</small>
          </div>
        </template>
      </Column>
      <Column header="Plano">
        <template #body="{ data }">
          <span v-if="data.plan">{{ data.plan.name }}<small class="muted"> · {{ money(data.plan.monthly_price) }}/mês</small></span>
          <span v-else class="muted">Sem plano</span>
        </template>
      </Column>
      <Column header="Uso">
        <template #body="{ data }"><span class="muted">{{ data.users }} usuário(s) · {{ data.stores }} filial(is)</span></template>
      </Column>
      <Column header="Desde">
        <template #body="{ data }">{{ date(data.created_at) }}</template>
      </Column>
      <Column header="" class="platform__actions">
        <template #body="{ data }">
          <Button v-if="data.trial_ends_at" label="Estender teste" icon="pi pi-calendar-plus" text size="small"
                  @click="open(data, 'trial')" />
          <Button label="Plano" icon="pi pi-star" text size="small" @click="open(data, 'plan')" />
          <Button v-if="!data.is_master" :icon="data.status === 'active' ? 'pi pi-ban' : 'pi pi-check'" text rounded size="small"
                  :severity="data.status === 'active' ? 'danger' : 'success'"
                  :title="data.status === 'active' ? 'Suspender' : 'Reativar'" :aria-label="data.status === 'active' ? 'Suspender' : 'Reativar'"
                  @click="toggleStatus(data)" />
        </template>
      </Column>
    </DataTable>

    <Dialog :visible="!!editing" modal :header="mode === 'trial' ? 'Estender o teste grátis' : 'Plano da conta'"
            :style="{ width: 'min(460px, 92vw)' }" @update:visible="(v) => { if (!v) editing = null; }">
      <div v-if="editing" class="dlg">
        <p class="muted"><b>{{ editing.name }}</b>
          <template v-if="mode === 'trial'"> · {{ trialText(editing) || "sem teste" }}. Os dias contam a partir de hoje se
            o teste já acabou.</template></p>
        <template v-if="mode === 'plan'">
          <label class="field"><span>Plano</span>
            <Select v-model="planId" :options="plansQuery.data.value ?? []" option-label="name" option-value="id" fluid
                    placeholder="Escolha o plano">
              <template #option="{ option }">{{ option.name }} · {{ money(option.monthly_price) }}/mês</template>
            </Select></label>
          <label class="field"><span>Assinatura</span>
            <SelectButton v-model="subStatus" :options="SUB_STATUS" option-label="label" option-value="value"
                          :allow-empty="false" size="small" /></label>
          <p v-if="subStatus === 'active' && chosenPlan && Number(chosenPlan.monthly_price) > 0" class="hint">
            <i class="pi pi-info-circle" /> Com a ação ligada no admin, a mensalidade de {{ money(chosenPlan.monthly_price) }}
            entra como conta a receber recorrente na filial padrão da conta master.</p>
        </template>
        <label v-if="mode === 'trial' || subStatus === 'trial'" class="field"><span>Dias de teste</span>
          <InputNumber v-model="days" :min="1" :max="90" show-buttons fluid /></label>
        <div class="actions">
          <Button label="Cancelar" text @click="editing = null" />
          <Button :label="mode === 'trial' ? 'Estender' : 'Salvar plano'" icon="pi pi-check" :loading="busy"
                  :disabled="mode === 'plan' && !planId" @click="save" />
        </div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.platform__bar { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-bottom: 12px; }
.platform__search { flex: 1 1 260px; max-width: 420px; }
.platform__name { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.platform__name strong { display: flex; gap: 6px; align-items: center; color: var(--text-strong); }
.platform__name small, .platform__state small { color: var(--text-muted); font-size: 12px; }
.platform__state { display: flex; flex-direction: column; gap: 4px; align-items: flex-start; }
:deep(.platform__actions) { text-align: right; white-space: nowrap; }
.muted { color: var(--text-muted); }
.dlg { display: flex; flex-direction: column; gap: 14px; }
.dlg .muted { margin: 0; font-size: 13px; line-height: 1.5; }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); }
.hint { margin: 0; display: flex; gap: 8px; font-size: 12.5px; line-height: 1.5; color: var(--text-body); padding: 10px 12px;
        border-radius: 8px; background: var(--surface-sunken); }
.actions { display: flex; gap: 8px; justify-content: flex-end; }
</style>
