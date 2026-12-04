import CosmosTaskDetail from "@/components/cosmos/CosmosTaskDetail.vue";

import { choices, defineResource } from "./types";

export const taskStatus = choices({
  planned: "Agendada", queued: "Na fila", running: "Executando", waiting: "Aguardando aprovação", paused: "Pausada",
  done: "Concluída", failed: "Falhou", cancelled: "Cancelada",
});
const tones = { planned: "info", queued: "info", running: "brand", waiting: "warning", paused: "neutral", done: "success",
                failed: "danger", cancelled: "neutral" } as const;

/**
 * Central "Trabalho da Cosmos": as tarefas em segundo plano de toda a equipe (só com `cosmos.tasks`). Quem pediu a
 * tarefa acompanha e aprova pelo cartão na própria conversa — por isso o cartão não leva link para cá.
 */
export const cosmosTasks = defineResource({
  name: "trabalho-da-cosmos",
  title: "Trabalho da Cosmos",
  singular: "tarefa",
  feminine: true,
  endpoint: "/cosmos/tasks/",
  permission: "cosmos_tasks",
  module: "cosmos",
  icon: "pi pi-briefcase",
  group: "Configurações",
  readOnly: true,
  creatable: false,
  deletable: false,
  recordTabs: false,
  searchable: true,
  ordering: "-updated_at",
  columns: [
    { key: "title", label: "Tarefa", title: true },
    { key: "owner", label: "Dono", sortable: false },
    { key: "status", label: "Situação", type: "tag", map: taskStatus.map, tones },
    { key: "pending_count", label: "Aprovações", sortable: false },
    { key: "progress_text", label: "Etapas", sortable: false },
    { key: "next_step", label: "Próximo passo", sortable: false },
    { key: "schedule", label: "Agenda", sortable: false },
    { key: "updated_at", label: "Atualizada", type: "datetime" },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: taskStatus.options },
    { name: "autonomy", label: "Autonomia", type: "select", options: choices({
      analyze: "Somente analisar", prepare: "Preparar trabalho", safe: "Ações seguras", supervised: "Supervisionada" }).options },
  ],
  fields: [],
  display: { component: CosmosTaskDetail },
});
