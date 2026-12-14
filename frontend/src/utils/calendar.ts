/**
 * Contas do calendário (puras, testáveis): a grade do mês (6 semanas começando no domingo), em que dias cada item
 * aparece (evento de vários dias aparece em todos), a hora e o rótulo do mês.
 */
import type { AgendaItem } from "@/api/agenda";

export const WEEKDAYS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

const iso = (d: Date) => d.toLocaleDateString("sv-SE");
export const parseIso = (day: string) => new Date(`${day.slice(0, 10)}T12:00:00`);

export function addDaysIso(day: string, n: number) {
  const d = parseIso(day);
  d.setDate(d.getDate() + n);
  return iso(d);
}

export function shiftMonth(day: string, n: number) {
  const d = parseIso(day);
  return iso(new Date(d.getFullYear(), d.getMonth() + n, 1, 12));
}

/** As 6 semanas que mostram o mês de `day` (do domingo antes do dia 1 em diante). */
export function monthGrid(day: string): { start: string; end: string; weeks: string[][] } {
  const d = parseIso(day);
  const first = new Date(d.getFullYear(), d.getMonth(), 1, 12);
  const start = iso(new Date(first.getFullYear(), first.getMonth(), 1 - first.getDay(), 12));
  const weeks = Array.from({ length: 6 }, (_, w) => Array.from({ length: 7 }, (_, i) => addDaysIso(start, w * 7 + i)));
  return { start, end: weeks[5]![6]!, weeks };
}

/** Dia local de um momento da API: "2026-12-10T09:00:00-03:00" ou só "2026-12-10". */
export function localDay(value: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : iso(new Date(value));
}

export function itemDays(item: AgendaItem): string[] {
  const first = localDay(item.start);
  const last = item.end ? localDay(item.end) : first;
  const days: string[] = [];
  for (let day = first; day <= last && days.length < 370; day = addDaysIso(day, 1)) days.push(day);
  return days;
}

/** "09:00" (ou vazio no item de dia inteiro). */
export function timeOf(item: AgendaItem) {
  if (item.all_day || /^\d{4}-\d{2}-\d{2}$/.test(item.start)) return "";
  return new Date(item.start).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
}

/** Itens por dia: dia inteiro primeiro, depois pela hora. */
export function byDay(items: AgendaItem[]): Map<string, AgendaItem[]> {
  const out = new Map<string, AgendaItem[]>();
  for (const item of items) for (const day of itemDays(item)) out.set(day, [...(out.get(day) ?? []), item]);
  for (const list of out.values()) {
    list.sort((a, b) => Number(!a.all_day) - Number(!b.all_day) || timeOf(a).localeCompare(timeOf(b)) || a.title.localeCompare(b.title));
  }
  return out;
}

export const monthLabel = (day: string) => parseIso(day).toLocaleDateString("pt-BR", { month: "long", year: "numeric" });
export const dayLabel = (day: string) => parseIso(day).toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
