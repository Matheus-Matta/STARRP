import { describe, expect, it } from "vitest";

import type { LeavePeriod } from "@/api/hr";
import { absences, vacations } from "@/resources/hr";
import { openPeriods, startProblem, vacationDates } from "@/utils/leave";
import { validate } from "@/utils/validation";

const period = (state: LeavePeriod["state"], remaining: number, start = "2025-01-10"): LeavePeriod => ({
  start, end: "2026-01-09", deadline: "2027-01-09", unjustified: 0, inss_days: 0, entitled: 30, used: 30 - remaining, sold: 0,
  parts: 0, longest: 0, remaining, state, state_label: "",
});

describe("férias na tela", () => {
  it("calcula o último dia e a volta (virando o mês e o ano)", () => {
    expect(vacationDates("2026-12-14", 30)).toEqual({ end: "2027-01-12", back: "2027-01-13" });
    expect(vacationDates("2026-02-02", 5)).toEqual({ end: "2026-02-06", back: "2026-02-07" });
    expect(vacationDates("", 30)).toBeNull();
    expect(vacationDates("2026-12-14", 0)).toBeNull();
  });

  it("avisa início na sexta ou no sábado", () => {
    expect(startProblem("2026-12-11")).toContain("sexta");  // sexta
    expect(startProblem("2026-12-12")).toContain("sexta");  // sábado
    expect(startProblem("2026-12-14")).toBeNull();          // segunda
    expect(startProblem(null)).toBeNull();
  });

  it("períodos com saldo, do mais antigo", () => {
    const list = [period("expired", 10), period("done", 0), period("available", 30, "2026-01-10"), period("acquiring", 30)];
    expect(openPeriods(list).map((p) => p.state)).toEqual(["expired", "available"]);
  });

  it("o saldo é só prévia: não vai como erro nem bloqueia o formulário", () => {
    const errors = validate(vacations.fields, { employee: "1", start_date: "2026-12-14", days: 30, sold_days: 0,
                                                leave_balance: null });
    expect(errors).toEqual({});
  });

  it("falta pede funcionário, tipo e início; atraso mostra horas no lugar do último dia", () => {
    expect(Object.keys(validate(absences.fields, { kind: null })).sort()).toEqual(["employee", "kind", "start_date"]);
    const late = absences.fields.filter((f) => !f.visible || f.visible({ kind: "late" })).map((f) => f.name);
    expect(late).toContain("hours");
    expect(late).not.toContain("end_date");
    const day = absences.fields.filter((f) => !f.visible || f.visible({ kind: "medical" })).map((f) => f.name);
    expect(day).toContain("end_date");
    expect(day).not.toContain("hours");
  });
});
