/**
 * Validação de formulário gerada da descrição do cadastro (`FieldDef`).
 *
 * É a validação de CONVENIÊNCIA (avisar antes de enviar). A que vale é a do
 * backend: os erros por campo que ele devolve aparecem no mesmo lugar.
 */
import { z, type ZodType } from "zod";

import type { FieldDef } from "@/resources/types";

import { documentError } from "./documents";
import { questionProblem, questionsProblem } from "./jobForm";
import { boundsOf } from "./fieldHints";
import { formatOf, maskError } from "./formats";

const NUMERIC = new Set(["number", "money", "percent", "quantity", "measure"]);

/** Toda variante precisa de preço (zero vale: brinde, item de kit). */
const variants = z.array(z.record(z.string(), z.any())).optional().refine(
  (rows) => !rows || rows.every((row) => row.price !== null && row.price !== undefined && row.price !== ""),
  "Informe o preço de todas as variantes.",
);

type Row = Record<string, unknown>;
const rows = z.array(z.record(z.string(), z.any())).optional().nullable();

/**
 * Benefícios/encargos do funcionário: diz a LINHA e o que falta ("Linha 2 (Plano de saúde): informe o valor.").
 * As mesmas regras do backend (`PayItemInput`), mais o valor zerado, que só pode ser linha esquecida.
 */
export function payItemProblem(row: Row, index: number): string | null {
  const name = String(row.name ?? "").trim();
  const where = `Linha ${index + 1}${name ? ` (${name})` : ""}`;
  if (!name) return `${where}: informe o nome (ex.: Vale-transporte).`;
  if (row.kind !== "benefit" && row.kind !== "charge") return `${where}: escolha o tipo (benefício ou encargo).`;
  if (row.calc !== "fixed" && row.calc !== "percent") return `${where}: escolha o cálculo (R$ por mês ou % do salário).`;
  const value = row.value === null || row.value === undefined || row.value === "" ? NaN : Number(row.value);
  if (Number.isNaN(value)) return `${where}: informe o valor.`;
  if (value < 0) return `${where}: o valor não pode ser negativo.`;
  if (value === 0) return `${where}: o valor está zerado. Informe quanto é ou tire a linha.`;
  if (row.calc === "percent" && value > 100) return `${where}: a porcentagem vai até 100%.`;
  return null;
}

const listOf = (problem: (row: Row, index: number) => string | null) => rows.superRefine((list, ctx) => {
  for (const [index, row] of (list ?? []).entries()) {
    const message = problem(row, index);
    if (message) ctx.addIssue({ code: "custom", message });
  }
});

/** Tipos guardados como texto: só estes passam pela regra de texto (tamanho, máscara, documento). */
const TEXT = new Set(["text", "textarea", "email", "phone", "password", "color", "select", "relation", "date", "datetime",
                      "document", "cep", "richtext"]);

function fieldSchema(field: FieldDef): ZodType {
  if (field.type === "boolean") return z.boolean().optional();
  if (field.type === "variants") return variants;
  if (field.type === "pay-items") return listOf(payItemProblem);
  if (field.type === "form-builder") {
    return listOf((q, index) => questionProblem(q, index)).superRefine((list, ctx) => {
      const message = questionsProblem(list ?? []);
      if (message) ctx.addIssue({ code: "custom", message });
    });
  }
  if (field.type === "grid" || field.type === "seo-preview" || field.type === "leave-balance" || field.type === "barcode-lookup") return z.any().optional();  // prévia não é dado (zod 4.6: z.any() sozinho recusa campo ausente)
  if (field.type === "metafields") return z.record(z.string(), z.any()).optional().nullable();  // conferido no backend (definições)
  if (["multirelation", "barcodes", "volumes", "tags", "multiselect", "stock-items", "installments", "installment-plan",
       "images", "addresses", "zip-ranges", "promotion-rules", "proposal-options", "service-order-items"]
    .includes(field.type)) {
    return z.array(z.any()).optional().nullable();
  }
  if (field.type === "segmented") return z.any().optional();
  // Tipo que guarda lista/objeto e não tem regra própria (matriz de permissões...): quem confere é o backend.
  // Antes caía na regra de texto e todo valor virava "Valor inválido.".
  if (!TEXT.has(field.type) && !NUMERIC.has(field.type) && field.type !== "time") return z.any().optional();
  // Horário: a API devolve "12:00:00"; a tela mostra e manda "12:00".
  if (field.type === "time") {
    return z.union([z.string(), z.null()]).optional().superRefine((v, ctx) => {
      if (!v) return field.required ? ctx.addIssue({ code: "custom", message: "Campo obrigatório." }) : undefined;
      if (!/^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(v)) ctx.addIssue({ code: "custom", message: "Horário inválido (ex.: 14:00)." });
    });
  }
  if (NUMERIC.has(field.type)) {
    const { min, max } = boundsOf(field);
    return z.union([z.number(), z.string(), z.null()]).optional().superRefine((v, ctx) => {
      const fail = (message: string) => ctx.addIssue({ code: "custom", message });
      if (v === null || v === undefined || v === "") return field.required ? fail("Campo obrigatório.") : undefined;
      const n = Number(v);
      if (Number.isNaN(n)) return fail("Número inválido.");
      if (min !== undefined && n < min) return fail(min === 0 ? "Não pode ser negativo." : `Mínimo ${min}.`);
      if (max !== undefined && n > max) fail(`Máximo ${max.toLocaleString("pt-BR")}${field.type === "percent" ? " %" : ""}.`);
    });
  }
  let text = z.string({ error: "Valor inválido." });
  if (field.maxLength) text = text.max(field.maxLength, `Máximo de ${field.maxLength} caracteres.`);
  if (field.type === "email") return text.email("E-mail inválido.").or(z.literal("")).optional();
  const schema: ZodType<string | null | undefined> = field.required
    ? text.min(1, "Campo obrigatório.") : text.optional().nullable();
  if (field.type === "document") {
    return schema.refine((v) => !v || documentError(String(v)) === null, {
      error: (issue) => documentError(String(issue.input)) ?? "Documento inválido.",
    });
  }
  // Máscara (CEP, telefone, NCM, CFOP...): incompleto ou código que não confere não sai daqui.
  const format = formatOf(field);
  const mask = field.mask ?? format?.mask;
  if (mask) {
    return schema.refine((v) => !maskError(v, mask, format), {
      error: (issue) => maskError(issue.input as string | null | undefined, mask, format) ?? "",
    });
  }
  return schema;
}

/** Mapa de erros com `key` trocado: com mensagem, põe; sem, tira. */
export function withError(errors: Record<string, string>, key: string, message?: string) {
  const next = { ...errors };
  if (message) next[key] = message;
  else delete next[key];
  return next;
}

/**
 * Erro do servidor dentro de uma lista ("pay_items.1.value") vai para o campo da lista, que é o que aparece na tela,
 * dizendo a linha: "Linha 2: Porcentagem até 100%.".
 */
export function byField(fields: FieldDef[], errors: Record<string, string>): Record<string, string> {
  const names = new Set(fields.map((f) => f.name));
  const out: Record<string, string> = {};
  for (const [key, message] of Object.entries(errors)) {
    const [base, index] = key.split(".");
    const inside = !names.has(key) && names.has(base!);
    const text = message || "Confira este campo.";
    out[inside ? base! : key] ||= inside && index && /^\d+$/.test(index) ? `Linha ${Number(index) + 1}: ${text}` : text;
  }
  return out;
}

/**
 * Erros que nenhum campo da tela mostra (campo escondido, sem permissão, que não está no formulário): o aviso do
 * topo cita o nome de cada um, senão a pessoa lê "1 campo precisa de atenção" e não acha qual.
 */
export function unshownErrors(fields: FieldDef[], shown: Set<string>, errors: Record<string, string>): string[] {
  const labels = new Map(fields.map((f) => [f.name, f.label]));
  return Object.entries(errors)
    .filter(([key]) => !shown.has(key) && key !== "non_field_errors" && key !== "detail")
    .map(([key, message]) => `${labels.get(key) ?? key}: ${message}`);
}

/** Erro de UM campo agora (ao sair dele, ao corrigir), sem esperar o "Salvar". */
export function validateField(field: FieldDef, values: Record<string, unknown>): string | undefined {
  return validate([field], values)[field.name];
}

export function validate(fields: FieldDef[], values: Record<string, unknown>): Record<string, string> {
  const visible = fields.filter((f) => !f.visible || f.visible(values));
  const shape = Object.fromEntries(visible.map((f) => [f.name, fieldSchema(f)]));
  const result = z.object(shape).safeParse(values);
  if (result.success) return {};
  const errors: Record<string, string> = {};
  for (const issue of result.error.issues) {
    const key = String(issue.path[0]);
    errors[key] ??= issue.message;
  }
  return errors;
}
