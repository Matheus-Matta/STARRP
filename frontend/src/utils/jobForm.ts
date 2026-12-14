/**
 * Regras do "Trabalhe conosco", as MESMAS do backend (`services/recruitment.py`), para avisar no campo certo antes de
 * enviar:
 *
 * - candidato (pages/public/JobFormPage.vue): nome, e-mail, telefone e cada resposta → o motivo vai embaixo do campo;
 * - RH montando (components/hr/FormBuilderField.vue): cada pergunta → o motivo vai embaixo do input exato (o texto
 *   da pergunta, as opções ou os formatos).
 *
 * As mensagens não repetem o nome do campo: aparecem embaixo dele.
 */
import type { BlockType, Question, QuestionType } from "@/api/hr";

import { cpfOk } from "./documents";
import { applyMask, MASKS } from "./masks";

export const LIMITS = { questions: 40, fileQuestions: 5, options: 30, blocks: 30 } as const;
/** Tamanho máximo de cada resposta digitada (o mesmo `MAX_TEXT` do backend). */
export const MAX_TEXT: Partial<Record<string, number>> = { short_text: 300, long_text: 5000, email: 254, number: 30 };
/** Tamanho dos textos dos blocos (o mesmo do backend). */
export const MAX_BLOCK = { heading: 200, paragraph: 3000, notice: 500, caption: 120 } as const;

const BLOCKS: string[] = ["heading", "paragraph", "description", "notice", "image"] satisfies BlockType[];
/** Bloco de conteúdo (só se lê, sem resposta)? */
export const isBlock = (q: Pick<Question, "type">) => BLOCKS.includes(q.type);

/** Perguntas digitadas: têm texto de exemplo (placeholder). */
export const TYPED: Question["type"][] = ["short_text", "long_text", "email", "phone", "number"] satisfies QuestionType[];
const PLACEHOLDERS: Partial<Record<string, string>> = {
  short_text: "Sua resposta", long_text: "Escreva aqui…", email: "nome@email.com", phone: "(21) 99999-0000",
  number: "Ex.: 3",
};
/** O texto de exemplo da pergunta: o que o RH escreveu ou o padrão do tipo. */
export const placeholderOf = (q: Question) => q.placeholder?.trim() || PLACEHOLDERS[q.type] || "";

const digitsOf = (text: unknown) => String(text ?? "").replace(/\D/g, "");
/** Telefone no desenho certo: (21) 3333-4444 ou (21) 99999-0000. */
export const formatPhone = (text: unknown) => applyMask(text, digitsOf(text).length >= 11 ? MASKS.mobile : MASKS.phone);

/* ── Candidato ─────────────────────────────────────────────────────────────────────────────────────────────── */

export function nameProblem(text: string): string | null {
  const name = text.trim().replace(/\s+/g, " ");
  if (!name) return "Informe o seu nome completo.";
  if (name.split(" ").length < 2 || name.length < 5) return "Informe nome e sobrenome.";
  if (/\d/.test(name)) return "O nome não leva números.";
  return null;
}

/** CPF do candidato: obrigatório e com o dígito verificador certo (o servidor confere de novo). */
export function cpfProblem(text: string): string | null {
  const digits = digitsOf(text);
  if (!digits) return "Informe o seu CPF.";
  if (digits.length !== 11) return "O CPF tem 11 números.";
  return cpfOk(digits) ? null : "CPF inválido: confira os números.";
}
export const formatCpf = (text: unknown) => applyMask(digitsOf(text), MASKS.cpf);

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@.]{2,}$/;
/** Erros de digitação comuns no domínio: o e-mail "funciona", mas a resposta do RH nunca chegaria. */
const TYPOS: Record<string, string> = {
  "gmial.com": "gmail.com", "gmai.com": "gmail.com", "gmail.co": "gmail.com", "gmail.con": "gmail.com",
  "gamil.com": "gmail.com", "gnail.com": "gmail.com", "gmail.com.br": "gmail.com", "hotmial.com": "hotmail.com",
  "hotmail.con": "hotmail.com", "hotmal.com": "hotmail.com", "hotmail.co": "hotmail.com", "outlok.com": "outlook.com",
  "outlook.con": "outlook.com", "yahoo.con": "yahoo.com", "yaho.com": "yahoo.com", "yahoo.com.b": "yahoo.com.br",
};
export function emailProblem(text: string, required = true): string | null {
  const email = text.trim();
  if (!email) return required ? "Informe o seu e-mail." : null;
  if (!EMAIL.test(email)) return "E-mail inválido (ex.: nome@email.com).";
  const [user, domain = ""] = email.split("@");
  const fixed = TYPOS[domain.toLowerCase()];
  return fixed ? `Confira o e-mail: não seria ${user}@${fixed}?` : null;
}

/** Telefone brasileiro com DDD: 10 dígitos (fixo) ou 11 (celular, começa com 9). */
export function phoneProblem(text: string, required = true): string | null {
  const digits = digitsOf(text);
  if (!digits) return required ? "Informe um telefone com DDD." : null;
  if (digits.length !== 10 && digits.length !== 11) return "Telefone com DDD: 10 dígitos (fixo) ou 11 (celular).";
  if (digits.slice(0, 2).includes("0")) return "DDD inválido.";
  if (digits.length === 11 && digits[2] !== "9") return "Celular começa com 9 depois do DDD.";
  return null;
}

const formatsOf = (q: Question) => (q.accept ?? []).map((a) => a.replace(".", "").toUpperCase()).join(", ");

/** Motivo da resposta estar errada (ou faltar), ou null. `file`: o arquivo escolhido na pergunta de arquivo. */
export function answerProblem(q: Question, value: unknown, file?: File | null, maxFileMb = 5): string | null {
  if (q.type === "file") {
    if (!file) return q.required ? "Envie o arquivo." : null;
    const ext = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
    if (!(q.accept ?? []).includes(ext)) return `Formato não aceito: envie ${formatsOf(q)}.`;
    if (file.size > maxFileMb * 1024 * 1024) return `O arquivo passa de ${maxFileMb} MB. Envie um menor (PDF costuma ser o menor).`;
    if (!file.size) return "O arquivo está vazio.";
    return null;
  }
  if (q.type === "checkboxes") {
    return Array.isArray(value) && value.length ? null : q.required ? "Escolha pelo menos uma opção." : null;
  }
  const text = String(value ?? "").trim();
  if (!text) return q.required ? (q.type === "select" ? "Escolha uma opção." : "Responda esta pergunta.") : null;
  const limit = MAX_TEXT[q.type];
  if (limit && text.length > limit) return `Até ${limit} caracteres (você escreveu ${text.length}).`;
  if (q.type === "email") return emailProblem(text, false);
  if (q.type === "phone") return phoneProblem(text, false);
  if (q.type === "number" && !/^-?\d+([.,]\d+)?$/.test(text)) return "Digite só números (ex.: 3 ou 2,5).";
  if (q.type === "date") {
    const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    const real = day && new Date(`${text}T12:00:00`).getDate() === Number(day[3]);
    if (!day || !real || Number(day[1]) < 1900 || Number(day[1]) > 2100) return "Data inválida.";
  }
  return null;
}

/* ── RH montando o formulário ──────────────────────────────────────────────────────────────────────────────── */

/** Onde está o problema: no texto da pergunta (ou do título), nas opções, nos formatos, no texto ou na imagem do bloco. */
export type QuestionIssue = { part: "label" | "options" | "accept" | "text" | "image"; message: string };

export function questionIssue(q: Partial<Question>): QuestionIssue | null {
  if (q.type && isBlock({ type: q.type })) {
    if (q.type === "heading" && !String(q.label ?? "").trim()) return { part: "label", message: "Escreva o título." };
    if ((q.type === "paragraph" || q.type === "notice") && !String(q.text ?? "").trim()) {
      return { part: "text", message: "Escreva o texto." };
    }
    if (q.type === "image" && !q.image) return { part: "image", message: "Envie a imagem." };
    return null;
  }
  if (!String(q.label ?? "").trim()) return { part: "label", message: "Escreva a pergunta." };
  if (q.type === "select" || q.type === "checkboxes") {
    const options = (q.options ?? []).map((o) => String(o).trim());
    if (!options.some(Boolean)) return { part: "options", message: "Escreva pelo menos uma opção." };
    if (options.some((o) => !o)) return { part: "options", message: "Tem opção em branco: escreva ou tire." };
    const repeated = options.find((o, i) => options.findIndex((other) => other.toLowerCase() === o.toLowerCase()) !== i);
    if (repeated) return { part: "options", message: `A opção "${repeated}" está repetida.` };
    if (options.length > LIMITS.options) return { part: "options", message: `Até ${LIMITS.options} opções.` };
  }
  if (q.type === "file" && !(q.accept ?? []).length) return { part: "accept", message: "Marque pelo menos um formato." };
  return null;
}

/**
 * O mesmo problema numa linha só, para o aviso do topo: 'Pergunta 2 ("Turno"): escreva pelo menos uma opção.' ou
 * 'Bloco 3: escreva o texto.' — `index` conta a lista inteira (perguntas e blocos), como o servidor.
 */
export function questionProblem(q: Partial<Question>, index: number): string | null {
  const issue = questionIssue(q);
  if (!issue) return null;
  const text = issue.message[0]!.toLowerCase() + issue.message.slice(1);
  if (q.type && isBlock({ type: q.type })) return `Bloco ${index + 1}: ${text}`;
  const label = String(q.label ?? "").trim();
  return `Pergunta ${index + 1}${label ? ` ("${label}")` : ""}: ${text}`;
}

/** Limites do formulário inteiro (o backend recusa acima disso). */
export function questionsProblem(questions: Partial<Question>[]): string | null {
  const blocks = questions.filter((q) => q.type && isBlock({ type: q.type })).length;
  if (questions.length - blocks > LIMITS.questions) return `Até ${LIMITS.questions} perguntas por formulário.`;
  if (blocks > LIMITS.blocks) return `Até ${LIMITS.blocks} blocos de texto ou imagem por formulário.`;
  if (questions.filter((q) => q.type === "file").length > LIMITS.fileQuestions) {
    return `Até ${LIMITS.fileQuestions} perguntas de arquivo por formulário.`;
  }
  return null;
}

/** Imagem como fundo de um bloco: a URL vem do servidor (montada por ele), entre aspas para não quebrar o CSS. */
export const backgroundOf = (url: string | null | undefined) => (url ? { backgroundImage: `url(${JSON.stringify(url)})` } : {});
