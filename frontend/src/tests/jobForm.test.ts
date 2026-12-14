import { describe, expect, it } from "vitest";

import type { Question } from "@/api/hr";
import {
  answerProblem, emailProblem, formatPhone, nameProblem, phoneProblem, placeholderOf, questionIssue,
} from "@/utils/jobForm";

const q = (extra: Partial<Question>): Question => ({ id: "a", type: "short_text", label: "Pergunta", ...extra });
const file = (name: string, size = 1000) => new File([new Uint8Array(size)], name);

describe("candidato: nome, e-mail e telefone", () => {
  it("nome pede nome e sobrenome", () => {
    expect(nameProblem("")).toBe("Informe o seu nome completo.");
    expect(nameProblem("Carla")).toBe("Informe nome e sobrenome.");
    expect(nameProblem("Carla 2 Souza")).toBe("O nome não leva números.");
    expect(nameProblem("  Carla   Souza ")).toBeNull();
  });

  it("e-mail: formato e erro de digitação comum no domínio", () => {
    expect(emailProblem("")).toBe("Informe o seu e-mail.");
    expect(emailProblem("carla@")).toBe("E-mail inválido (ex.: nome@email.com).");
    expect(emailProblem("carla@gmail.con")).toBe("Confira o e-mail: não seria carla@gmail.com?");
    expect(emailProblem("carla@empresa.com.br")).toBeNull();
  });

  it("telefone: DDD, fixo ou celular com 9", () => {
    expect(phoneProblem("")).toBe("Informe um telefone com DDD.");
    expect(phoneProblem("2199999")).toBe("Telefone com DDD: 10 dígitos (fixo) ou 11 (celular).");
    expect(phoneProblem("01999990000")).toBe("DDD inválido.");
    expect(phoneProblem("21899990000")).toBe("Celular começa com 9 depois do DDD.");
    expect(phoneProblem("2133334444")).toBeNull();
    expect(formatPhone("21999990000")).toBe("(21) 99999-0000");
    expect(formatPhone("2133334444")).toBe("(21) 3333-4444");
  });
});

describe("candidato: respostas", () => {
  it("obrigatória em branco diz o que fazer pelo tipo", () => {
    expect(answerProblem(q({ required: true }), "  ")).toBe("Responda esta pergunta.");
    expect(answerProblem(q({ type: "select", options: ["A"], required: true }), "")).toBe("Escolha uma opção.");
    expect(answerProblem(q({ type: "checkboxes", options: ["A"], required: true }), [])).toBe("Escolha pelo menos uma opção.");
    expect(answerProblem(q({ type: "file", accept: [".pdf"], required: true }), null, null)).toBe("Envie o arquivo.");
    expect(answerProblem(q({}), "")).toBeNull();
  });

  it("confere o formato de cada tipo", () => {
    expect(answerProblem(q({ type: "number" }), "3 anos")).toBe("Digite só números (ex.: 3 ou 2,5).");
    expect(answerProblem(q({ type: "number" }), "2,5")).toBeNull();
    expect(answerProblem(q({ type: "date" }), "2026-02-31")).toBe("Data inválida.");
    expect(answerProblem(q({ type: "date" }), "1995-06-15")).toBeNull();
    expect(answerProblem(q({ type: "email" }), "x@")).toBe("E-mail inválido (ex.: nome@email.com).");
    expect(answerProblem(q({ type: "phone" }), "2189999000")).toBeNull();
    expect(answerProblem(q({}), "x".repeat(301))).toBe("Até 300 caracteres (você escreveu 301).");
  });

  it("arquivo: formato e tamanho", () => {
    const cv = q({ type: "file", accept: [".pdf", ".docx"] });
    expect(answerProblem(cv, null, file("cv.exe"))).toBe("Formato não aceito: envie PDF, DOCX.");
    expect(answerProblem(cv, null, file("cv.pdf", 6 * 1024 * 1024), 5))
      .toBe("O arquivo passa de 5 MB. Envie um menor (PDF costuma ser o menor).");
    expect(answerProblem(cv, null, file("cv.PDF"))).toBeNull();
  });

  it("texto de exemplo: o do RH ou o padrão do tipo", () => {
    expect(placeholderOf(q({ placeholder: "Ex.: 3 anos em loja" }))).toBe("Ex.: 3 anos em loja");
    expect(placeholderOf(q({ type: "email" }))).toBe("nome@email.com");
  });
});

describe("RH montando: onde está o problema da pergunta", () => {
  it("aponta o input certo", () => {
    expect(questionIssue(q({ label: "" }))?.part).toBe("label");
    expect(questionIssue(q({ type: "select", options: ["A", ""] }))).toEqual({ part: "options",
      message: "Tem opção em branco: escreva ou tire." });
    expect(questionIssue(q({ type: "file", accept: [] }))?.part).toBe("accept");
    expect(questionIssue(q({}))).toBeNull();
  });
});
