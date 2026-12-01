import { describe, expect, it } from "vitest";

import type { FieldDef } from "@/resources/types";
import { validate } from "@/utils/validation";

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
