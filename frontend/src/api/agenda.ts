/** Agenda (do sistema todo): eventos (só de quem criou e de quem foi marcado) e o calendário montado no servidor. */
import { http } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type EventCategory = "appointment" | "meeting" | "deadline" | "day_off" | "hr" | "training" | "interview";
export type CalendarEvent = {
  id: string; title: string; description: string; category: EventCategory; category_label: string; color: string;
  start_at: string; end_at: string; all_day: boolean; location: string; attendees: number[];
  attendee_list: { id: number; name: string }[]; remind_minutes: number | null; employee: string | null;
  employee_name: string | null; owner_name: string | null; mine: boolean;
};
/** Item do calendário: evento, prazo de tarefa ou férias. `url`: para onde o clique leva (tarefa, férias). */
export type AgendaItem = {
  key: string; kind: "event" | "task" | "vacation"; id: string; title: string; start: string; end: string | null;
  all_day: boolean; color: string; url?: string;
  // evento
  category?: EventCategory; category_label?: string; location?: string; description?: string; mine?: boolean;
  owner?: string | null; attendees?: { id: number; name: string }[]; remind_minutes?: number | null;
  employee?: string | null; employee_name?: string | null;
  // tarefa
  board?: string; board_id?: string; done?: boolean; priority?: string; assigned_to_me?: boolean;
};

export const EVENT_CATEGORIES: { value: EventCategory; label: string; color: string; icon: string }[] = [
  { value: "appointment", label: "Compromisso", color: "blue", icon: "pi pi-calendar" },
  { value: "meeting", label: "Reunião", color: "purple", icon: "pi pi-users" },
  { value: "deadline", label: "Prazo", color: "red", icon: "pi pi-flag" },
  { value: "day_off", label: "Folga ou feriado", color: "green", icon: "pi pi-sun" },
  { value: "hr", label: "RH", color: "teal", icon: "pi pi-id-card" },
  { value: "training", label: "Treinamento", color: "orange", icon: "pi pi-book" },
  { value: "interview", label: "Entrevista", color: "pink", icon: "pi pi-comments" },
];

export const REMINDERS: { value: number | null; label: string }[] = [
  { value: null, label: "Sem lembrete" }, { value: 0, label: "Na hora" }, { value: 15, label: "15 minutos antes" },
  { value: 30, label: "30 minutos antes" }, { value: 60, label: "1 hora antes" }, { value: 120, label: "2 horas antes" },
  { value: 1440, label: "1 dia antes" }, { value: 2880, label: "2 dias antes" }, { value: 10080, label: "1 semana antes" },
];

export const agendaApi = {
  feed: (start: string, end: string) => data(http.get<{ items: AgendaItem[] }>("/agenda/feed/", { params: { start, end } })),
  event: (id: string) => data(http.get<CalendarEvent>(`/agenda/events/${id}/`)),
  create: (body: Partial<CalendarEvent>) => data(http.post<CalendarEvent>("/agenda/events/", body)),
  update: (id: string, body: Partial<CalendarEvent>) => data(http.patch<CalendarEvent>(`/agenda/events/${id}/`, body)),
  remove: (id: string) => http.delete(`/agenda/events/${id}/`),
};
