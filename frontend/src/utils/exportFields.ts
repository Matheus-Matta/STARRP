/**
 * O que dá para exportar de uma lista: as colunas da tela (já marcadas, como antes) e os outros campos simples do
 * cadastro (desmarcados). Usado na janela de exportação e na impressão (`?colunas=` em `print/docs/ListPrint.vue`).
 */
import type { ColumnDef, ColumnType, FieldDef, FieldType } from "@/resources/types";

export type ExportChoice = ColumnDef & { standard: boolean };

/** Campo do formulário → como a coluna sai. O que não está aqui (relação, foto, texto rico, grade...) não vira coluna. */
const SIMPLE: Partial<Record<FieldType, ColumnType>> = {
  text: "text", textarea: "text", email: "text", phone: "text", document: "text", cep: "text", color: "text",
  number: "quantity", measure: "quantity", quantity: "quantity", money: "money", percent: "percent",
  date: "date", datetime: "datetime", boolean: "boolean", select: "tag", segmented: "tag",
};

export function exportChoices(columns: ColumnDef[], fields: FieldDef[] = []): ExportChoice[] {
  const shown = columns.filter((c) => c.type !== "image").map((c) => ({ ...c, standard: true }));
  const keys = new Set(shown.map((c) => c.key));
  const extra: ExportChoice[] = [];
  for (const field of fields) {
    const type = SIMPLE[field.type];
    if (!type || keys.has(field.name) || field.createOnly || field.type === "password") continue;
    keys.add(field.name);
    const map = field.options ? Object.fromEntries(field.options.map((o) => [String(o.value), o.label])) : undefined;
    extra.push({ key: field.name, label: field.label, type, map, standard: false });
  }
  return [...shown, ...extra];
}

/** Para a planilha: rótulo, tradução ("simple" → "Simples") e tipo. */
export const sheetColumns = (choices: ColumnDef[]) =>
  choices.map((c) => ({ key: c.key, label: c.label, map: c.map, type: c.type }));

/** As escolhidas, na ordem da lista (`?colunas=a,b,c`). Sem nada escolhido, o padrão. */
export function pickColumns(choices: ExportChoice[], keys: string[] | null): ExportChoice[] {
  if (!keys?.length) return choices.filter((c) => c.standard);
  const wanted = new Set(keys);
  const picked = choices.filter((c) => wanted.has(c.key));
  return picked.length ? picked : choices.filter((c) => c.standard);
}
