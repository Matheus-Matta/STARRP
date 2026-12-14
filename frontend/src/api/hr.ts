/** RH: custo do funcionário, férias e faltas, contratação pela candidatura e o "Trabalhe conosco" público. */
import { http } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type PayItemRow = { id?: string; name: string; kind: "charge" | "benefit"; calc: "percent" | "fixed"; value: string };
export type MonthlyCost = {
  salary: string; charges: string; benefits: string; total: string;
  lines: { name: string; kind: "charge" | "benefit"; origin: "default" | "employee"; amount: string }[];
};

export type QuestionType = "short_text" | "long_text" | "email" | "phone" | "number" | "date" | "select" | "checkboxes" | "file";
/** Blocos de conteúdo: só se leem (título, parágrafo, o "Sobre a vaga", aviso, imagem de fundo). Sem resposta. */
export type BlockType = "heading" | "paragraph" | "description" | "notice" | "image";
export type NoticeTone = "info" | "success" | "warning" | "danger";
export type ImageSize = "sm" | "md" | "lg";
/**
 * Um item do formulário, na ordem da página: pergunta ou bloco. Blocos usam `label` (título, texto sobre a imagem),
 * `text` (parágrafo, aviso), `tone` (aviso) e `image` + `size` (imagem; `url` vem do servidor na leitura).
 */
export type Question = { id: string; type: QuestionType | BlockType; label: string; help?: string; required?: boolean;
  options?: string[]; accept?: string[]; placeholder?: string; text?: string; tone?: NoticeTone; image?: string;
  size?: ImageSize; url?: string | null };
export type Answer = { id: string; label: string; type: QuestionType; value: string | string[] | null };

export const QUESTION_TYPES: { value: QuestionType; label: string; icon: string }[] = [
  { value: "short_text", label: "Texto curto", icon: "pi pi-minus" },
  { value: "long_text", label: "Texto longo", icon: "pi pi-align-left" },
  { value: "select", label: "Escolha única", icon: "pi pi-circle" },
  { value: "checkboxes", label: "Várias escolhas", icon: "pi pi-check-square" },
  { value: "email", label: "E-mail", icon: "pi pi-envelope" },
  { value: "phone", label: "Telefone", icon: "pi pi-phone" },
  { value: "number", label: "Número", icon: "pi pi-hashtag" },
  { value: "date", label: "Data", icon: "pi pi-calendar" },
  { value: "file", label: "Arquivo", icon: "pi pi-paperclip" },
];

export const CONTENT_TYPES: { value: BlockType; label: string; icon: string }[] = [
  { value: "heading", label: "Título", icon: "pi pi-bookmark" },
  { value: "paragraph", label: "Parágrafo", icon: "pi pi-align-justify" },
  { value: "description", label: "Descrição da vaga", icon: "pi pi-briefcase" },
  { value: "notice", label: "Aviso", icon: "pi pi-info-circle" },
  { value: "image", label: "Imagem", icon: "pi pi-image" },
];
export const NOTICE_TONES: { value: NoticeTone; label: string; icon: string }[] = [
  { value: "info", label: "Informação", icon: "pi pi-info-circle" },
  { value: "success", label: "Positivo", icon: "pi pi-check-circle" },
  { value: "warning", label: "Atenção", icon: "pi pi-exclamation-triangle" },
  { value: "danger", label: "Importante", icon: "pi pi-exclamation-circle" },
];
export const IMAGE_SIZES: { value: ImageSize; label: string }[] = [
  { value: "sm", label: "Baixa" }, { value: "md", label: "Média" }, { value: "lg", label: "Alta" },
];

/** Os únicos formatos que o servidor aceita (documento e imagem comuns; nada que execute ou tenha macro). */
export const SAFE_FORMATS: { value: string; label: string }[] = [
  { value: ".pdf", label: "PDF" }, { value: ".doc", label: "Word (.doc)" }, { value: ".docx", label: "Word (.docx)" },
  { value: ".odt", label: "LibreOffice (.odt)" }, { value: ".rtf", label: "RTF" }, { value: ".txt", label: "Texto (.txt)" },
  { value: ".jpg", label: "JPG" }, { value: ".jpeg", label: "JPEG" }, { value: ".png", label: "PNG" },
];
export const DEFAULT_ACCEPT = [".pdf", ".doc", ".docx", ".odt"];

export type PublicJobForm = {
  company: string; title: string; subtitle: string; description: string; position: string | null; place: string | null;
  cover_url: string | null; logo_url: string | null; success_message: string;
  closes_at: string | null; open: boolean; questions: Question[]; max_file_mb: number; max_total_mb: number;
};
export type PublicCompany = { company: string; forms: { token: string; title: string; position: string | null;
  place: string | null; closes_at: string | null }[] };

/** Período aquisitivo (12 meses de casa) com o saldo: `state` diz se ainda está correndo, se pode tirar ou se venceu. */
export type LeaveState = "acquiring" | "available" | "expiring" | "expired" | "done" | "lost";
export type LeavePeriod = {
  start: string; end: string; deadline: string; unjustified: number; inss_days: number; entitled: number; used: number;
  sold: number; parts: number; longest: number; remaining: number; state: LeaveState; state_label: string;
};
export type LeaveSummary = {
  periods: LeavePeriod[]; available_days: number; expired: number; first_vacation_from: string | null;
  next: { id: string; start_date: string; end_date: string; days: number } | null;
  absences_12m: { kind: string; label: string; count: number; days: number; hours: number }[];
};

export const hrApi = {
  /** Aba "Férias e faltas" e o saldo no formulário de férias. */
  leaveSummary: (employee: string) => data(http.get<LeaveSummary>(`/hr/employees/${employee}/leave-summary/`)),
  hire: (id: string) => data(http.post<{ employee: string; name: string }>(`/hr/applications/${id}/hire/`, {})),
  newLink: (id: string) => data(http.post(`/hr/recruitment-forms/${id}/new-link/`, {})),
  /** Imagem da capa ou de um bloco do formulário (vai para o acervo de imagens da conta). */
  uploadImage: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return data(http.post<{ id: string; url: string }>("/hr/recruitment-forms/images/", form, { timeout: 120_000 }));
  },
  publicCompany: (slug: string) => data(http.get<PublicCompany>(`/public/careers/company/${slug}/`)),
  publicForm: (token: string) => data(http.get<PublicJobForm>(`/public/careers/forms/${token}/`)),
  /** Respostas em `data` (JSON) e cada arquivo em `file_<id da pergunta>`. */
  apply: (token: string, payload: Record<string, unknown>, files: Record<string, File>) => {
    const form = new FormData();
    form.append("data", JSON.stringify(payload));
    for (const [id, file] of Object.entries(files)) form.append(`file_${id}`, file);
    return data(http.post<{ message: string }>(`/public/careers/forms/${token}/`, form, { timeout: 120_000 }));
  },
};

/** Endereço público do formulário (o que vai no site, no WhatsApp, no Instagram). */
export const publicFormUrl = (token: string) => `${window.location.origin}/vaga/${token}`;
export const publicCompanyUrl = (slug: string) => `${window.location.origin}/trabalhe-conosco/${slug}`;
