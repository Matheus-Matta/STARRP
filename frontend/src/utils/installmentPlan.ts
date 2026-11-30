/**
 * Parcelas de um título calculadas na tela, com a MESMA regra do backend (`services/finance.py`):
 * vencimentos pela frequência (todo mês no dia X — 31 = último dia —, toda semana no dia Y, todo dia)
 * e o total dividido igual, com o centavo que sobra na 1ª. Contas em centavos (inteiros).
 */
import type { PlanRow } from "@/api/operations";

export type EditableRow = { id?: string | null; due_date: string; amount: number; discount: number };

const iso = (d: Date) => d.toLocaleDateString("sv-SE");
const parse = (text: string) => new Date(`${text}T00:00:00`);
const lastDay = (year: number, month: number) => new Date(year, month + 1, 0).getDate();

export const toCents = (value: unknown) => Math.round(Number(value || 0) * 100);
export const fromCents = (cents: number) => (cents / 100).toFixed(2);

export function dueDates(start: string, count: number, frequency = "monthly", dueDay?: number | null,
                         dueWeekday?: number | null): string[] {
  const first = parse(start);
  const out: string[] = [];
  if (frequency === "daily" || frequency === "weekly") {
    const step = frequency === "daily" ? 1 : 7;
    const day = new Date(first);
    if (frequency === "weekly") {
      // getDay(): domingo = 0; o backend usa segunda = 0.
      const weekday = dueWeekday ?? (first.getDay() + 6) % 7;
      day.setDate(day.getDate() + ((weekday - (first.getDay() + 6) % 7) + 7) % 7);
    }
    for (let i = 0; i < count; i++) {
      out.push(iso(day));
      day.setDate(day.getDate() + step);
    }
    return out;
  }
  const wanted = dueDay || first.getDate();
  let year = first.getFullYear();
  let month = first.getMonth();
  while (out.length < count) {
    const day = new Date(year, month, Math.min(wanted, lastDay(year, month)));
    if (day >= first) out.push(iso(day));
    month += 1;
    if (month > 11) { month = 0; year += 1; }
  }
  return out;
}

/** Valores que somam exatamente o total (o centavo que sobra vai na 1ª). */
export function splitCents(totalCents: number, count: number): number[] {
  if (count <= 0) return [];
  const base = Math.floor(totalCents / count);
  const parts = Array<number>(count).fill(base);
  parts[0] = base + (totalCents - base * count);
  return parts;
}

/** O plano padrão do formulário do título (o que o backend faria sem o plano editado). */
export function defaultPlan(values: Record<string, unknown>): EditableRow[] {
  const total = toCents(values.total);
  const count = values.payment_mode === "installments" ? Math.max(1, Math.min(420, Number(values.installment_count) || 1)) : 1;
  const start = String(values.first_due || new Date().toLocaleDateString("sv-SE"));
  const dates = values.payment_mode === "installments"
    ? dueDates(start, count, String(values.frequency || "monthly"), values.due_day as number | null,
               values.due_weekday as number | null)
    : [start];
  return splitCents(total, count).map((cents, i) => ({ due_date: dates[i] ?? start, amount: cents / 100, discount: 0 }));
}

export function toPlan(rows: EditableRow[]): PlanRow[] {
  return rows.map((r) => ({ ...(r.id ? { id: r.id } : {}), due_date: r.due_date,
                            amount: fromCents(toCents(r.amount)), discount: fromCents(toCents(r.discount)) }));
}
