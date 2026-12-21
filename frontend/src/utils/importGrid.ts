/** Contas da grade da importação (`components/imports/ImportGrid.vue`), sem tela: colar do Excel e os avisos da linha. */
import type { ImportColumn, ImportField, ImportRow } from "@/api/imports";
import { REPEATED, ROW_ERROR } from "@/api/imports";

/** O que o Excel põe na área de transferência: colunas por tabulação, linhas por quebra, aspas quando há quebra dentro. */
export function parseClipboard(text: string): string[][] {
  const lines: string[][] = [[]];
  let cell = "";
  let quoted = false;
  const source = text.replace(/\r\n?/g, "\n").replace(/\n$/, "");
  for (let i = 0; i < source.length; i++) {
    const char = source[i]!;
    if (quoted) {
      if (char !== '"') cell += char;
      else if (source[i + 1] === '"') {
        cell += '"';
        i++;
      } else quoted = false;
    } else if (char === '"' && !cell) quoted = true;
    else if (char === "\t" || char === "\n") {
      lines.at(-1)!.push(cell);
      cell = "";
      if (char === "\n") lines.push([]);
    } else cell += char;
  }
  lines.at(-1)!.push(cell);
  return lines;
}

export const hasError = (row: ImportRow) => Object.keys(row.errors).length > 0;

/** O que a linha tem de errado e não aparece em nenhuma célula: erro da linha toda ou de um campo sem coluna. */
export function rowProblems(row: ImportRow, columns: ImportColumn[], fields: ImportField[]): string[] {
  const shown = new Set(columns.map((c) => c.field).filter(Boolean));
  return Object.entries(row.errors).filter(([name]) => !shown.has(name)).map(([name, text]) => {
    const label = name === ROW_ERROR || name === REPEATED ? "" : fields.find((f) => f.name === name)?.label;
    return label ? `${label}: ${text}` : text;
  });
}

/** Campos obrigatórios sem coluna que estão segurando linhas. */
export function missingFields(rows: ImportRow[], columns: ImportColumn[], fields: ImportField[]): ImportField[] {
  const shown = new Set(columns.map((c) => c.field));
  return fields.filter((f) => f.required && !shown.has(f.name) && rows.some((row) => row.errors[f.name]));
}

const WIDTHS: Record<string, number> = { long: 300, money: 130, cost: 130, quantity: 130, integer: 110, boolean: 120, date: 130,
                                         document: 180, phone: 160, email: 240, digits: 120, barcode: 170, state: 100, url: 260,
                                         relation: 200, choice: 160, variant: 180 };
export const columnWidth = (field?: ImportField) =>
  (!field ? 170 : field.name === "name" ? 280 : WIDTHS[field.kind] ?? 180);

// ── o editor de cada célula ──────────────────────────────────────────────────
/** Como a célula é editada: lista de opções, número, data ou texto (com o teclado certo no celular). */
export type CellEditor = { kind: "select"; options: string[] } | { kind: "number"; step: string } | { kind: "date" }
  | { kind: "text"; input: "text" | "email" | "tel" | "url" };

const STATES = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR", "RJ",
                "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"];

export function editorOf(field?: ImportField): CellEditor {
  if (!field) return { kind: "text", input: "text" };
  if (field.kind === "state") return { kind: "select", options: STATES };
  if (field.options.length) return { kind: "select", options: field.options };
  if (field.kind === "integer") return { kind: "number", step: "1" };
  if (["money", "cost"].includes(field.kind)) return { kind: "number", step: "0.01" };
  if (field.kind === "quantity") return { kind: "number", step: "any" };
  if (field.kind === "date") return { kind: "date" };
  const input = ({ email: "email", phone: "tel", url: "url" } as const)[field.kind as "email" | "phone" | "url"];
  return { kind: "text", input: input ?? "text" };
}

/** O texto da célula (do jeito brasileiro) no formato do campo: "R$ 1.099,90" → "1099.90"; "02/11/2026" → "2026-11-02".
 *  O que não dá para converter ("caro", "ontem") começa vazio: a pessoa digita de novo. */
export function toEditor(editor: CellEditor, text: string): string {
  const value = text.trim();
  if (editor.kind === "number") {
    let raw = value.replace(/R\$|\s|%/g, "");
    if (raw.includes(",")) raw = raw.replace(/\./g, "").replace(",", ".");
    else if (/^-?\d{1,3}(\.\d{3})+$/.test(raw)) raw = raw.replace(/\./g, "");
    return /^-?\d+(\.\d+)?$/.test(raw) ? raw : "";
  }
  if (editor.kind === "date") {
    const br = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(value);
    if (br) return `${br[3]}-${br[2]}-${br[1]}`;
    return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : "";
  }
  if (editor.kind === "select") {
    // "sim" → "Sim", "sp" → "SP": a opção como está na lista; o que não está nela continua o texto da planilha.
    return editor.options.find((o) => o.toLowerCase() === value.toLowerCase()) ?? value;
  }
  return text;
}

/** De volta para a célula: vírgula decimal ("1099,9", e não "1099.9", que o servidor leria como milhar) e data dd/mm/aaaa. */
export function fromEditor(editor: CellEditor, value: string): string {
  if (editor.kind === "number") return value.trim().replace(".", ",");
  if (editor.kind === "date") {
    const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    return iso ? `${iso[3]}/${iso[2]}/${iso[1]}` : value;
  }
  return value;
}
