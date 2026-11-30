import { describe, expect, it } from "vitest";

import { defaultPlan, dueDates, splitCents, toPlan } from "@/utils/installmentPlan";

describe("parcelas calculadas na tela (mesma regra do backend)", () => {
  it("vencimentos por frequência atravessam o ano", () => {
    expect(dueDates("2026-10-01", 4, "monthly", 10)).toEqual(["2026-10-10", "2026-11-10", "2026-12-10", "2027-01-10"]);
    expect(dueDates("2026-01-15", 2, "monthly", 31)).toEqual(["2026-01-31", "2026-02-28"]);
    expect(dueDates("2026-10-20", 1, "monthly", 10)).toEqual(["2026-11-10"]);
    // 20/11/2026 é sexta; 0 = segunda
    expect(dueDates("2026-11-20", 2, "weekly", null, 0)).toEqual(["2026-11-23", "2026-11-30"]);
    expect(dueDates("2026-12-31", 2, "daily")).toEqual(["2026-12-31", "2027-01-01"]);
  });

  it("divide o total com o centavo que sobra na 1ª", () => {
    expect(splitCents(10000, 3)).toEqual([3334, 3333, 3333]);
    expect(splitCents(15, 10).reduce((a, b) => a + b, 0)).toBe(15);
  });

  it("plano padrão do formulário e o que vai para a API", () => {
    const rows = defaultPlan({ total: "300.00", payment_mode: "installments", installment_count: 3, first_due: "2026-12-10" });
    expect(rows.map((r) => [r.due_date, r.amount])).toEqual([["2026-12-10", 100], ["2027-01-10", 100], ["2027-02-10", 100]]);
    expect(toPlan([{ id: "x", due_date: "2026-12-10", amount: 99.9, discount: 10 }]))
      .toEqual([{ id: "x", due_date: "2026-12-10", amount: "99.90", discount: "10.00" }]);
    expect(defaultPlan({ total: "50", payment_mode: "single", first_due: "2026-12-01" })).toHaveLength(1);
  });
});
