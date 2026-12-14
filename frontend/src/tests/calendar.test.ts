import { describe, expect, it } from "vitest";

import type { AgendaItem } from "@/api/agenda";
import { byDay, itemDays, localDay, monthGrid, shiftMonth, timeOf } from "@/utils/calendar";

const item = (over: Partial<AgendaItem>): AgendaItem => ({
  key: "k", kind: "event", id: "1", title: "Reunião", start: "2026-12-10T09:00:00", end: "2026-12-10T10:00:00",
  all_day: false, color: "blue", ...over,
});

describe("calendário", () => {
  it("monta 6 semanas a partir do domingo antes do dia 1", () => {
    const grid = monthGrid("2026-12-17");
    expect(grid.start).toBe("2026-11-29");  // 01/12/2026 é terça
    expect(grid.weeks).toHaveLength(6);
    expect(grid.weeks.every((w) => w.length === 7)).toBe(true);
    expect(grid.end).toBe("2027-01-09");
    expect(grid.weeks[0]![2]).toBe("2026-12-01");
  });

  it("anda de mês (inclusive virando o ano)", () => {
    expect(shiftMonth("2026-12-31", 1)).toBe("2027-01-01");
    expect(shiftMonth("2026-03-31", -1)).toBe("2026-02-01");
  });

  it("evento de vários dias aparece em todos; tarefa num dia só", () => {
    const multi = item({ all_day: true, start: "2026-12-24T00:00:00", end: "2026-12-26T23:59:00" });
    expect(itemDays(multi)).toEqual(["2026-12-24", "2026-12-25", "2026-12-26"]);
    expect(itemDays(item({ kind: "task", start: "2026-12-15", end: null, all_day: true }))).toEqual(["2026-12-15"]);
    expect(localDay("2026-12-15")).toBe("2026-12-15");
  });

  it("no dia: dia inteiro primeiro, depois pela hora", () => {
    const list = byDay([
      item({ key: "a", title: "Tarde", start: "2026-12-10T15:00:00" }),
      item({ key: "b", title: "Férias", start: "2026-12-10", end: "2026-12-10", all_day: true, kind: "vacation" }),
      item({ key: "c", title: "Manhã", start: "2026-12-10T08:30:00" }),
    ]).get("2026-12-10")!;
    expect(list.map((i) => i.title)).toEqual(["Férias", "Manhã", "Tarde"]);
    expect(timeOf(list[1]!)).toBe("08:30");
    expect(timeOf(list[0]!)).toBe("");
  });
});
