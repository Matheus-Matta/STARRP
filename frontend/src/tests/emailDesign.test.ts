import { describe, expect, it } from "vitest";

import { buildLayout, buildStyle, LAYOUT_DEFAULTS, readLayout, readStyle, restartStyle, STYLE_DEFAULTS, toEditorHtml } from "@/utils/emailDesign";

const STANDARD_CSS = ".fundo { background: #f3f4f6; }";
const STANDARD_HTML = "<table>{logo}{mensagem}</table>";

describe("estilo visual do e-mail", () => {
  it("o padrão abre com as escolhas padrão", () => {
    expect(readStyle(STANDARD_CSS, STANDARD_CSS)).toEqual({ choices: STYLE_DEFAULTS, own: "" });
  });
  it("gera e lê de volta as mesmas escolhas", () => {
    const choices = { ...STYLE_DEFAULTS, destaque: "#c03366", tamanho: 17, fonte: "Georgia, serif" };
    const css = buildStyle(choices);
    expect(css).toContain("background: #c03366");
    expect(css).toContain("font-size: 17px");
    expect(readStyle(css, STANDARD_CSS)).toEqual({ choices, own: "" });
  });
  it("o CSS próprio no fim continua ao mexer no visual", () => {
    const css = buildStyle(STYLE_DEFAULTS, ".extra { color: red; }");
    const read = readStyle(css, STANDARD_CSS)!;
    expect(read.own).toBe(".extra { color: red; }");
    expect(buildStyle({ ...read.choices, raio: 0 }, read.own)).toContain(".extra { color: red; }");
  });
  it("mexido à mão no código gerado: sai do visual", () => {
    const css = buildStyle(STYLE_DEFAULTS).replace("font-weight: bold", "font-weight: 400");
    expect(readStyle(css, STANDARD_CSS)).toBeNull();
    expect(readStyle(".minha { }", STANDARD_CSS)).toBeNull();
  });
});

describe("voltar ao editor visual", () => {
  it("mantém as escolhas e só o \"seu código\"; a regra gerada mexida se perde", () => {
    const choices = { ...STYLE_DEFAULTS, destaque: "#c03366" };
    const edited = buildStyle(choices, ".extra { color: red; }").replace("font-weight: bold", "font-weight: 400");
    expect(readStyle(edited, STANDARD_CSS)).toBeNull();
    const back = restartStyle(edited);
    expect(readStyle(back, STANDARD_CSS)).toEqual({ choices, own: ".extra { color: red; }" });
  });
  it("CSS escrito do zero vai inteiro para o fim", () => {
    expect(readStyle(restartStyle(".minha { color: blue; }"), STANDARD_CSS)).toEqual({ choices: STYLE_DEFAULTS, own: ".minha { color: blue; }" });
  });
});

describe("layout visual do e-mail", () => {
  it("gera e lê de volta", () => {
    const choices = { ...LAYOUT_DEFAULTS, modelo: "faixa" as const, logo: "right" as const };
    const html = buildLayout(choices);
    expect(html).toContain('class="faixa" align="right"');
    expect(html).toContain("{mensagem}");
    expect(readLayout(html, STANDARD_HTML)).toEqual(choices);
    expect(readLayout(STANDARD_HTML, STANDARD_HTML)).toEqual(LAYOUT_DEFAULTS);
    expect(readLayout(html.replace("{botao}", ""), STANDARD_HTML)).toBeNull();
  });
});

describe("texto para o editor", () => {
  it("texto puro vira parágrafos, linha vazia como o editor grava", () => {
    expect(toEditorHtml("Olá, {cliente}!\n\nSaldo: {saldo}\nA < B")).toBe("<p>Olá, {cliente}!</p><p><br></p><p>Saldo: {saldo}</p><p>A &lt; B</p>");
  });
  it("o que já é do editor fica como está", () => expect(toEditorHtml("<p><strong>Oi</strong></p>")).toBe("<p><strong>Oi</strong></p>"));
});
