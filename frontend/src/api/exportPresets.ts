/** Exportações salvas da pessoa: colunas, formato e filtros de uma lista, para repetir depois. */
import { http } from "./http";

export type PresetFormat = "pdf" | "xlsx" | "csv";
export type PresetColumn = { key: string; label: string; type?: string; map?: Record<string, string> };
export type ExportPreset = {
  id: string;
  resource: string;
  name: string;
  format: PresetFormat;
  columns: PresetColumn[];
  filters: Record<string, string>;
};
export type PresetInput = Omit<ExportPreset, "id">;

export const exportPresetsApi = {
  list: (resource: string) => http.get<ExportPreset[]>("/export-presets/", { params: { resource } }).then((r) => r.data),
  /** Mesmo nome na mesma lista substitui a anterior. */
  save: (body: PresetInput) => http.post<ExportPreset>("/export-presets/", body).then((r) => r.data),
  remove: (id: string) => http.delete(`/export-presets/${id}/`),
};
