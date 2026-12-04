/**
 * Validação de formulário gerada da descrição do cadastro (`FieldDef`).
 *
 * É a validação de CONVENIÊNCIA (avisar antes de enviar). A que vale é a do
 * backend: os erros por campo que ele devolve aparecem no mesmo lugar.
 */
import { z, type ZodType } from "zod";

import type { FieldDef } from "@/resources/types";

import { documentError } from "./documents";
import { boundsOf } from "./fieldHints";
import { formatOf, maskError } from "./formats";

const NUMERIC = new Set(["number", "money", "percent", "quantity", "measure"]);

/** Toda variante precisa de preço (zero vale: brinde, item de kit). */
const variants = z.array(z.record(z.string(), z.any())).optional().refine(
  (rows) => !rows || rows.every((row) => row.price !== null && row.price !== undefined && row.price !== ""),
  "Informe o preço de todas as variantes.",
);

function fieldSchema(field: FieldDef): ZodType {
  if (field.type === "boolean") return z.boolean().optional();
  if (field.type === "variants") return variants;
  if (field.type === "grid" || field.type === "seo-preview") return z.any().optional();  // prévia não é dado (zod 4.6: z.any() sozinho recusa campo ausente)
  if (field.type === "metafields") return z.record(z.string(), z.any()).optional().nullable();  // conferido no backend (definições)
  if (["multirelation", "barcodes", "volumes", "tags", "multiselect", "stock-items", "installments", "installment-plan",
       "images", "addresses", "zip-ranges", "promotion-rules", "proposal-options", "service-order-items"]
    .includes(field.type)) {
    return z.array(z.any()).optional().nullable();
  }
  if (field.type === "segmented") return z.any().optional();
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
