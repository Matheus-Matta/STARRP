/**
 * Importações de planilha (Configurações): as que estão sendo lidas, as que esperam aprovação e as já feitas. Clicar
 * abre a conferência por cima da lista. Depois de aprovar ou recusar, as linhas da planilha somem; fica só o registro.
 */
import { choices, defineResource } from "./types";

const status = choices({ reading: "Lendo a planilha", review: "Aguardando aprovação", saving: "Gravando", done: "Concluída",
                         rejected: "Recusada", failed: "Falhou" });
const tones = { reading: "info", review: "warning", saving: "info", done: "success", rejected: "neutral", failed: "danger" } as const;
const kind = choices({ products: "Produtos", customers: "Clientes", suppliers: "Fornecedores", categories: "Categorias",
                       brands: "Marcas", competitor_prices: "Preços de concorrentes" });

export const imports = defineResource({
  name: "importacoes",
  title: "Importações",
  singular: "importação",
  feminine: true,
  endpoint: "/imports/",
  permission: "imports",
  icon: "pi pi-upload",
  group: "Configurações",
  ordering: "-created_at",
  creatable: false,
  editable: false,
  deletable: false,
  readOnly: true,
  recordTabs: false,
  importable: "any",
  rowOverlay: "import",
  poll: { while: (v) => v.status === "reading" || v.status === "saving", message: "Em andamento: esta tela se atualiza sozinha." },
  columns: [
    { key: "file_name", label: "Arquivo", title: true },
    { key: "resource", label: "Cadastro", type: "tag", map: kind.map },
    { key: "status", label: "Situação", type: "tag", map: status.map, tones },
    { key: "total", label: "Linhas" },
    { key: "error_count", label: "Com erro" },
    { key: "created_count", label: "Criados", mobile: false },
    { key: "updated_count", label: "Atualizados", mobile: false },
    { key: "created_by_name", label: "Quem enviou", sortable: false, mobile: false },
    { key: "created_at", label: "Enviada em", type: "datetime" },
    { key: "approved_by_name", label: "Quem aprovou", sortable: false, mobile: false },
  ],
  filters: [
    { name: "status", label: "Situação", type: "select", options: status.options },
    { name: "resource", label: "Cadastro", type: "select", options: kind.options },
  ],
  fields: [],
  display: {
    badges: (v) => [{ label: status.map[String(v.status)] ?? "", tone: tones[v.status as keyof typeof tones] }],
    sections: [
      { title: "Detalhes", icon: "pi pi-info-circle", items: [
        { label: "Cadastro", key: "resource_label" },
        { label: "Linhas", key: "total" },
        { label: "Criados", key: "created_count" },
        { label: "Atualizados", key: "updated_count" },
        { label: "Com erro", key: "error_count" },
        { label: "Quem enviou", key: "created_by_name" },
        { label: "Quem aprovou", key: "approved_by_name" },
        { label: "Enviada em", key: "created_at", type: "datetime" },
        { label: "Aviso", key: "error", span: "full", visible: (v) => Boolean(v.error), tone: () => "danger" },
      ] },
    ],
  },
});
