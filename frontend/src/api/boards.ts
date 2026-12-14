/** Tarefas (módulo `boards`): quadros estilo kanban, colunas, tarefas e comentários. Só os membros veem cada quadro. */
import { http, type Page } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type Person = { id: number; name: string };
export type BoardColor = "blue" | "green" | "orange" | "red" | "purple" | "pink" | "teal" | "yellow" | "gray";
export type BoardLabel = { id: string; name: string; color: BoardColor };
export type Board = {
  id: string; name: string; description: string; color: BoardColor; members: number[]; member_list: Person[];
  labels: BoardLabel[]; is_archived: boolean; owner: number | null; owner_name: string | null; is_owner: boolean;
  /** Membros que o dono deixou gerenciar; `can_manage`: quem está vendo muda o quadro e as colunas (dono ou gestor). */
  managers: number[]; can_manage: boolean;
  open_count: number; done_count: number; updated_at: string;
};
/** `color` vazio = a cor do quadro. */
export type BoardColumn = { id: string; board: string; name: string; color: BoardColor | ""; position: number; is_done: boolean;
  task_count?: number };
export type Priority = "low" | "normal" | "high" | "urgent";
export type ChecklistItem = { id?: string; text: string; done: boolean };
export type Task = {
  id: string; board: string; column: string; title: string; description: string; position: number;
  assignees: number[]; assignee_list: Person[]; start_date: string | null; due_date: string | null; due_time: string | null;
  priority: Priority; labels: string[]; checklist: ChecklistItem[]; completed_at: string | null; is_archived: boolean;
  board_name?: string; column_name?: string; comment_count: number; check_total: number; check_done: number; created_by_name: string | null; created_at: string;
  updated_at: string;
};
export type TaskComment = { id: string; text: string; author: number; author_name: string; created_at: string; mine: boolean };
export type BoardFull = { board: Board; columns: BoardColumn[]; tasks: Task[] };

export const PRIORITIES: { value: Priority; label: string; icon: string }[] = [
  { value: "low", label: "Baixa", icon: "pi pi-angle-down" },
  { value: "normal", label: "Normal", icon: "pi pi-minus" },
  { value: "high", label: "Alta", icon: "pi pi-angle-up" },
  { value: "urgent", label: "Urgente", icon: "pi pi-angle-double-up" },
];

export const boardsApi = {
  list: (params: Record<string, unknown> = {}) => data(http.get<Page<Board>>("/boards/", { params: { page_size: 200, ...params } })),
  create: (body: Partial<Board>) => data(http.post<Board>("/boards/", body)),
  update: (id: string, body: Partial<Board>) => data(http.patch<Board>(`/boards/${id}/`, body)),
  remove: (id: string) => http.delete(`/boards/${id}/`),
  full: (id: string, archived = false) => data(http.get<BoardFull>(`/boards/${id}/full/`, { params: archived ? { archived: 1 } : {} })),
  columnsOrder: (id: string, ids: string[]) => data(http.post<BoardColumn[]>(`/boards/${id}/columns-order/`, { ids })),

  createColumn: (body: Partial<BoardColumn>) => data(http.post<BoardColumn>("/boards/columns/", body)),
  updateColumn: (id: string, body: Partial<BoardColumn>) => data(http.patch<BoardColumn>(`/boards/columns/${id}/`, body)),
  removeColumn: (id: string) => http.delete(`/boards/columns/${id}/`),

  createTask: (body: Partial<Task>) => data(http.post<Task>("/boards/tasks/", body)),
  updateTask: (id: string, body: Partial<Task>) => data(http.patch<Task>(`/boards/tasks/${id}/`, body)),
  removeTask: (id: string) => http.delete(`/boards/tasks/${id}/`),
  task: (id: string) => data(http.get<Task>(`/boards/tasks/${id}/`)),
  move: (id: string, column: string, index: number) => data(http.post<Task>(`/boards/tasks/${id}/move/`, { column, index })),
  comments: (id: string) => data(http.get<TaskComment[]>(`/boards/tasks/${id}/comments/`)),
  comment: (id: string, text: string) => data(http.post<TaskComment[]>(`/boards/tasks/${id}/comments/`, { text })),
  removeComment: (id: string, comment: string) => http.delete(`/boards/tasks/${id}/comments/${comment}/`),
};

/** Pessoas ativas da conta (id e nome): membros, responsáveis e quem avisar. */
export const peopleApi = {
  list: (search = "") => data(http.get<Page<Person>>("/people/", { params: { page_size: 200, search: search || undefined } })),
};
