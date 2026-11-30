import { describe, expect, it } from "vitest";

import type { FieldDef } from "@/resources/types";
import { validate } from "@/utils/validation";

const field: FieldDef = { name: "due_time", label: "Horário", type: "time" };
const plan: FieldDef = { name: "installment_plan", label: "Parcelas", type: "installment-plan" };

describe("campo de horário", () => {
  it("aceita o horário como a API devolve (12:00:00) e como a tela manda (12:00)", () => {
    expect(validate([field], { due_time: "12:00:00" })).toEqual({});
    expect(validate([field], { due_time: "12:00" })).toEqual({});
    expect(validate([field], { due_time: null })).toEqual({});
  });

  it("recusa horário incompleto ou impossível", () => {
    expect(validate([field], { due_time: "1_:__" }).due_time).toBeTruthy();
    expect(validate([field], { due_time: "25:00" }).due_time).toBeTruthy();
  });

  it("parcelas editadas (lista) passam na validação do formulário", () => {
    expect(validate([plan], { installment_plan: [{ due_date: "2026-12-10", amount: "100.00", discount: "0.00" }] }))
      .toEqual({});
  });
});
