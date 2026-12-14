/**
 * Férias pela CLT na tela: a data de volta e os avisos que dá para dar antes de salvar. A regra completa (saldo por
 * período, partes, abono) é a do backend (`services/leave.py`), que confere ao gravar e devolve o motivo no campo.
 */
import type { LeavePeriod, LeaveState } from "@/api/hr";

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

/** "2026-12-07" → Date local (sem o fuso puxar um dia para trás). */
export function parseDay(value: unknown): Date | null {
  const match = ISO.exec(String(value ?? ""));
  if (!match) return null;
  const day = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Number.isNaN(day.getTime()) ? null : day;
}

export const isoDay = (day: Date) =>
  `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;

export function addDays(day: Date, days: number) {
  const out = new Date(day);
  out.setDate(out.getDate() + days);
  return out;
}

/** Último dia e o dia de voltar ao trabalho, ou null sem início/dias. */
export function vacationDates(start: unknown, days: unknown): { end: string; back: string } | null {
  const first = parseDay(start);
  const count = Number(days);
  if (!first || !Number.isInteger(count) || count < 1) return null;
  return { end: isoDay(addDays(first, count - 1)), back: isoDay(addDays(first, count)) };
}

/** Início na sexta ou no sábado: são os 2 dias antes do descanso semanal (CLT, art. 134 §3º). */
export function startProblem(start: unknown): string | null {
  const day = parseDay(start);
  if (!day) return null;
  return day.getDay() === 5 || day.getDay() === 6
    ? "Férias não começam na sexta nem no sábado (CLT, art. 134). Escolha outro dia." : null;
}

/** Períodos com dias para tirar (o mais antigo primeiro: é dele que as férias saem). */
export const OPEN: LeaveState[] = ["expired", "expiring", "available"];
export const openPeriods = (periods: LeavePeriod[]) => periods.filter((p) => OPEN.includes(p.state) && p.remaining > 0);

export const STATE_TONE: Record<LeaveState, "neutral" | "info" | "success" | "warning" | "danger"> = {
  acquiring: "neutral", available: "success", expiring: "warning", expired: "danger", done: "info", lost: "neutral",
};
