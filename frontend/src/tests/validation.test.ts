import { describe, expect, it } from "vitest";

import type { FieldDef } from "@/resources/types";
import { byField, unshownErrors, validate } from "@/utils/validation";

describe("validação do formulário", () => {
  it("campo sem dado (prévia, grade, segmentado) vazio não trava o cadastro novo", () => {
    // zod 4.6: z.any() sozinho recusava o campo ausente ("expected nonoptional, received undefined").
    const fields = [
      { name: "name", label: "Nome", type: "text", required: true },
      { name: "seo", label: "Prévia", type: "seo-preview" },
      { name: "grid", label: "Grade", type: "grid" },
      { name: "mode", label: "Modo", type: "segmented" },
    ] as unknown as FieldDef[];
    expect(validate(fields, { name: "Camiseta" })).toEqual({});
    expect(validate(fields, {})).toEqual({ name: "Valor inválido." });
  });
});

describe("erro do servidor em campo que não está na tela", () => {
  const fields = [
    { name: "is_seller", label: "É vendedor", type: "boolean" },
    { name: "commission_percent", label: "Comissão (%)", type: "percent" },
    { name: "pay_items", label: "Encargos e benefícios", type: "pay-items" },
  ] as unknown as FieldDef[];

  it("erro de item de lista vai para o campo da lista", () => {
    expect(byField(fields, { "pay_items.1.value": "Porcentagem até 100%.", other: "" }))
      .toEqual({ pay_items: "Linha 2: Porcentagem até 100%.", other: "Confira este campo." });
  });

  it("o aviso do topo diz qual campo escondido tem erro", () => {
    const errors = { commission_percent: "Preencha este campo.", is_seller: "x", detail: "geral" };
    expect(unshownErrors(fields, new Set(["is_seller"]), errors)).toEqual(["Comissão (%): Preencha este campo."]);
  });
});

describe("listas do RH e dos perfis de acesso", () => {
  const fields = [
    { name: "salary", label: "Salário", type: "money" },
    { name: "pay_items", label: "Benefícios", type: "pay-items" },
    { name: "questions", label: "Perguntas", type: "form-builder" },
    { name: "permissions", label: "Permissões", type: "permission-matrix" },
  ] as unknown as FieldDef[];
  const item = (extra: Record<string, unknown>) => ({ name: "Vale-transporte", kind: "benefit", calc: "fixed", value: "220.00", ...extra });

  it("lista preenchida não é mais 'Valor inválido.' (antes caía na regra de texto)", () => {
    expect(validate(fields, {
      pay_items: [item({})], permissions: ["sales.view"],
      questions: [{ id: "a", type: "select", label: "Turno", options: ["Manhã"] }],
    })).toEqual({});
  });

  it("benefício diz a linha e o que falta", () => {
    const check = (row: Record<string, unknown>) => validate(fields, { pay_items: [item({}), row] }).pay_items;
    expect(check(item({ name: "" }))).toBe("Linha 2: informe o nome (ex.: Vale-transporte).");
    expect(check(item({ name: "Plano de saúde", value: "0.00" })))
      .toBe("Linha 2 (Plano de saúde): o valor está zerado. Informe quanto é ou tire a linha.");
    expect(check(item({ calc: "percent", value: "150" }))).toBe("Linha 2 (Vale-transporte): a porcentagem vai até 100%.");
    expect(check(item({ kind: null }))).toBe("Linha 2 (Vale-transporte): escolha o tipo (benefício ou encargo).");
  });

  it("pergunta diz o número e o que falta", () => {
    const check = (q: Record<string, unknown>) => validate(fields, { questions: [q] }).questions;
    expect(check({ id: "a", type: "short_text", label: " " })).toBe("Pergunta 1: escreva a pergunta.");
    expect(check({ id: "a", type: "checkboxes", label: "Turno", options: [""] }))
      .toBe('Pergunta 1 ("Turno"): escreva pelo menos uma opção.');
    expect(check({ id: "a", type: "select", label: "Turno", options: ["Manhã", "manhã"] }))
      .toBe('Pergunta 1 ("Turno"): a opção "manhã" está repetida.');
    expect(check({ id: "a", type: "file", label: "Currículo", accept: [] }))
      .toBe('Pergunta 1 ("Currículo"): marque pelo menos um formato.');
    const many = Array.from({ length: 6 }, (_, i) => ({ id: `f${i}`, type: "file", label: `Arquivo ${i}`, accept: [".pdf"] }));
    expect(validate(fields, { questions: many }).questions).toBe("Até 5 perguntas de arquivo por formulário.");
  });
});
