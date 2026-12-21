import { describe, expect, it } from "vitest";

import type { ImportColumn, ImportField, ImportRow } from "@/api/imports";
import { editorOf, fromEditor, missingFields, parseClipboard, rowProblems, toEditor } from "@/utils/importGrid";

const field = (name: string, required = false): ImportField => ({ name, label: name.toUpperCase(), kind: "text", required, hint: "", options: [] });
const row = (errors: Record<string, string>): ImportRow => ({
  id: "1", position: 2, values: {}, raw: {}, errors, notes: {}, action: "create", status: "pending", at: "2026-12-20T10:00:00Z",
});
const columns: ImportColumn[] = [{ index: 0, header: "Código", field: "sku" }, { index: 1, header: "Cor", field: "" }];
const fields = [field("name", true), field("sku")];

describe("colar do Excel na grade", () => {
  it("separa colunas e linhas, com a quebra final do Excel", () => {
    expect(parseClipboard("a\tb\r\nc\t\r\n")).toEqual([["a", "b"], ["c", ""]]);
  });
  it("uma célula só continua uma célula", () => expect(parseClipboard("Arroz")).toEqual([["Arroz"]]));
  it("aspas guardam quebra de linha e aspas dobradas", () => {
    expect(parseClipboard('"linha 1\nlinha 2"\t"tela 15"""\nx\ty')).toEqual([["linha 1\nlinha 2", 'tela 15"'], ["x", "y"]]);
  });
  it("aspas no meio do texto são só aspas", () => expect(parseClipboard('TV 50"\t1')).toEqual([['TV 50"', "1"]]));
});

describe("problemas da linha", () => {
  it("mostra na linha só o que não aparece em nenhuma célula", () => {
    const errors = { sku: "na célula", name: "Obrigatório.", _: "Da linha toda.", _repeated: "Repetida." };
    expect(rowProblems(row(errors), columns, fields)).toEqual(["NAME: Obrigatório.", "Da linha toda.", "Repetida."]);
  });
  it("aponta o campo obrigatório que não tem coluna", () => {
    expect(missingFields([row({ name: "Obrigatório." })], columns, fields).map((f) => f.name)).toEqual(["name"]);
    expect(missingFields([row({})], columns, fields)).toEqual([]);
  });
});

describe("editor de cada coluna", () => {
  const money = editorOf({ ...field("price"), kind: "money" });
  const day = editorOf({ ...field("born"), kind: "date" });
  it("escolhe pelo tipo do campo", () => {
    expect(editorOf({ ...field("type"), kind: "choice", options: ["Simples", "Kit"] })).toEqual({ kind: "select", options: ["Simples", "Kit"] });
    expect(editorOf({ ...field("uf"), kind: "state" }).kind).toBe("select");
    expect(editorOf({ ...field("mail"), kind: "email" })).toEqual({ kind: "text", input: "email" });
    expect(money).toEqual({ kind: "number", step: "0.01" });
  });
  it("número: do jeito brasileiro para o campo e de volta com vírgula (ponto seria milhar no servidor)", () => {
    expect(toEditor(money, "R$ 1.099,90")).toBe("1099.90");
    expect(toEditor(money, "1.500")).toBe("1500");
    expect(toEditor(money, "caro")).toBe("");
    expect(fromEditor(money, "1099.9")).toBe("1099,9");
  });
  it("data: dd/mm/aaaa <-> aaaa-mm-dd", () => {
    expect(toEditor(day, "02/11/2026")).toBe("2026-11-02");
    expect(toEditor(day, "ontem")).toBe("");
    expect(fromEditor(day, "2026-11-02")).toBe("02/11/2026");
  });
  it("lista: acha a opção sem diferenciar maiúscula", () => {
    expect(toEditor({ kind: "select", options: ["Sim", "Não"] }, "sim")).toBe("Sim");
    expect(toEditor({ kind: "select", options: ["Sim", "Não"] }, "talvez")).toBe("talvez");
  });
});
