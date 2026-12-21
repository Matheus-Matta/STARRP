/** Importação de planilha: enviar, corrigir as linhas, aprovar ou recusar. As linhas chegam pelo WebSocket. */
import { http } from "./http";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type ImportField = Schemas["ImportField"];
export type ImportColumn = Schemas["ImportColumn"];
export type ImportJob = Schemas["ImportJobDetail"];
export type ImportResource = Schemas["ImportResource"];
export type ImportRow = Required<Schemas["ImportRow"]>;
export type ImportChanged = { job: ImportJob; rows: ImportRow[] };
export type RowChange = { id: string; values: Record<string, string> };

/** Erros da linha toda (as outras chaves de `errors` são campos). */
export const ROW_ERROR = "_";
export const REPEATED = "_repeated";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);
const LONG = { timeout: 120_000 };

export const importsApi = {
  /** Os cadastros que a pessoa pode importar, com os campos de cada um. */
  catalog: () => data(http.get<ImportResource[]>("/imports/catalog/")),
  upload: (resource: string, file: File) => {
    const form = new FormData();
    form.append("resource", resource);
    form.append("file", file);
    return data(http.post<ImportJob>("/imports/", form, LONG));
  },
  edit: (id: string, rows: RowChange[]) => data(http.post<ImportChanged>(`/imports/${id}/rows/`, { rows }, LONG)),
  addRow: (id: string) => data(http.post<ImportChanged>(`/imports/${id}/rows/add/`, {})),
  removeRows: (id: string, ids: string[]) => data(http.post<ImportChanged>(`/imports/${id}/rows/remove/`, { ids }, LONG)),
  /** Diz o que é uma coluna da planilha (`field` vazio = ignorar). `index` nulo: coluna nova. */
  column: (id: string, index: number | null, field: string) =>
    data(http.post<ImportJob>(`/imports/${id}/columns/`, { index, field }, LONG)),
  approve: (id: string) => data(http.post<ImportJob>(`/imports/${id}/approve/`, {}, LONG)),
  reject: (id: string) => data(http.post<ImportJob>(`/imports/${id}/reject/`, {}, LONG)),

  /** Baixa a planilha modelo (.xlsx) do cadastro. */
  async template(resource: string) {
    const blob = await data(http.get<Blob>("/imports/template/", { params: { resource }, responseType: "blob" }));
    const url = URL.createObjectURL(blob);
    Object.assign(document.createElement("a"), { href: url, download: `modelo-${resource.replace(/_/g, "-")}.xlsx` }).click();
    window.setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
};

export function importSocketUrl(job: string) {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/v1/ws/imports/?job=${encodeURIComponent(job)}`;
}
