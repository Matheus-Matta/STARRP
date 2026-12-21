import { describe, expect, it } from "vitest";

import type { LoyaltyProgram } from "@/api/loyalty";
import { parseDays, simulate, whatsappLink } from "@/utils/loyalty";

const rules: LoyaltyProgram = {
  cashback_enabled: true, cashback_percent: "5.00", cashback_tiers: [{ min: "200.00", percent: "7.00" }, { min: "500.00", percent: "10.00" }],
  cashback_methods: { card: "1.00", plan: "0.00" }, cashback_min_sale: "50.00", cashback_max_amount: "60.00", cashback_days: 60,
  points_enabled: true, points_spend: "2.00", points_skip_methods: ["plan"], points_days: 365, points_block: 100,
  points_value: "5.00", points_credit_days: 60, credit_days: 0, reminder_days: [7, 5, 3], winback_days: 45,
};

describe("simulação da fidelidade (os mesmos casos do servidor)", () => {
  it.each([[40, "pix", 0], [100, "pix", 5], [200, "pix", 14], [500, "pix", 50], [900, "pix", 60], [100, "card", 1], [100, "plan", 0]])(
    "R$ %s em %s dá R$ %s", (total, method, cashback) => expect(simulate(rules, total, method).cashback).toBe(cashback));
  it("pontos para baixo, fora das formas que não pontuam", () => {
    expect(simulate(rules, 99.99, "pix").points).toBe(49);
    expect(simulate(rules, 100, "plan").points).toBe(0);
  });
  it("não perde um centavo no ponto flutuante", () => {
    expect(simulate({ ...rules, cashback_percent: "1.00", cashback_min_sale: "0" }, 29, "pix").cashback).toBe(0.29);
  });
});

it("dias do lembrete: texto livre vira lista", () => {
  expect(parseDays("3, 7 e 5 7")).toEqual([7, 5, 3]);
  expect(parseDays("sem")).toEqual([]);
  expect(parseDays("900 1")).toEqual([1]);
});

it("link do WhatsApp: põe o 55 só quando falta", () => {
  expect(whatsappLink("(81) 99999-0000", "Oi & tchau")).toBe("https://wa.me/5581999990000?text=Oi%20%26%20tchau");
  expect(whatsappLink("5581999990000", "a")).toContain("/5581999990000?");
  expect(whatsappLink("55999990000", "a")).toContain("/5555999990000?");
  expect(whatsappLink("", "a")).toBe("https://wa.me/?text=a");
});
