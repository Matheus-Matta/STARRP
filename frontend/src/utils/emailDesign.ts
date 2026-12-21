/**
 * Editor visual dos modelos de e-mail (`pages/MessageTemplatesPage.vue`): as escolhas da tela (cores, tamanhos, layout)
 * viram o CSS e o HTML do modelo, e voltam deles ao abrir.
 *
 * As escolhas vão num comentário no começo (`/* starrp:visual {...} *\/` no CSS, `<!-- starrp:visual {...} -->` no HTML),
 * seguidas do código gerado. No CSS, o que a pessoa escrever depois de `/* seu código *\/` continua ao mexer no visual.
 * Quem muda o código gerado à mão sai do visual: a tela avisa e só volta a ele se a pessoa pedir.
 */

export type StyleChoices = {
  fundo: string; cartao: string; texto: string; destaque: string; botaoTexto: string; rodape: string; linha: string;
  fonte: string; tamanho: number; raio: number; raioBotao: number; largura: number; margem: number;
};
export type LayoutChoices = {
  modelo: "cartao" | "simples" | "faixa";
  logo: "left" | "center" | "right";
  botao: "left" | "center";
  rodape: "left" | "center";
};

export const STYLE_DEFAULTS: StyleChoices = {
  // Cores do Starrp: o azul da marca e os cinzas da interface (slate).
  fundo: "#eff6ff", cartao: "#ffffff", texto: "#334155", destaque: "#2563eb", botaoTexto: "#ffffff", rodape: "#64748b",
  linha: "#dbeafe", fonte: "Arial, sans-serif", tamanho: 15, raio: 12, raioBotao: 8, largura: 560, margem: 24,
};
export const LAYOUT_DEFAULTS: LayoutChoices = { modelo: "cartao", logo: "center", botao: "center", rodape: "left" };

/** Fontes que todo programa de e-mail tem. */
export const FONTS = [
  { label: "Arial", value: "Arial, sans-serif" }, { label: "Helvetica", value: "Helvetica, Arial, sans-serif" },
  { label: "Verdana", value: "Verdana, sans-serif" }, { label: "Tahoma", value: "Tahoma, sans-serif" },
  { label: "Trebuchet", value: "'Trebuchet MS', sans-serif" }, { label: "Georgia", value: "Georgia, serif" },
  { label: "Times", value: "'Times New Roman', serif" },
];

const CSS_MARK = /^\/\* starrp:visual (\{.*?\}) \*\/\n/;
const HTML_MARK = /^<!-- starrp:visual (\{.*?\}) -->\n/;
const OWN_CSS = "/* seu código */";
const HEX = /^#[0-9a-f]{6}$/i;

function styleRules(s: StyleChoices) {
  return `.fundo { background: ${s.fundo}; }
.fundo--branco { background: ${s.cartao}; }
.margem { padding: ${s.margem}px 12px; }
.cartao { width: 100%; max-width: ${s.largura}px; background: ${s.cartao}; border-radius: ${s.raio}px; font-family: ${s.fonte}; }
.topo { padding: 28px 28px 0; }
.faixa { padding: 22px 28px; background: ${s.destaque}; border-radius: ${s.raio}px ${s.raio}px 0 0; }
.logo { border-radius: 10px; }
.conteudo { padding: 20px 28px 8px; font-size: ${s.tamanho}px; line-height: 1.6; color: ${s.texto}; }
.conteudo p { margin: 0 0 16px; }
.mensagem--rica p { margin: 0; }
.conteudo a { color: ${s.destaque}; }
.conteudo p.acao { margin: 28px 0 12px; }
/* "a.botao": sem o "a", a cor dos links (.conteudo a) ganharia e o texto do botão sumiria no fundo dele. */
.conteudo a.botao, a.botao { display: inline-block; padding: 12px 24px; border-radius: ${s.raioBotao}px; background: ${s.destaque}; color: ${s.botaoTexto}; font-weight: bold; text-decoration: none; }
.final { padding: 0 28px 24px; font-size: ${Math.max(11, s.tamanho - 2)}px; line-height: 1.5; color: ${s.rodape}; }
.rodape p { margin: 0; padding-top: 16px; border-top: 1px solid ${s.linha}; }`;
}

export function buildStyle(choices: StyleChoices, own = "") {
  const extra = own.trim() ? `\n\n${OWN_CSS}\n${own.trim()}` : "";
  return `/* starrp:visual ${JSON.stringify(choices)} */\n${styleRules(choices)}${extra}`;
}

/** As escolhas guardadas no CSS. `null`: o CSS foi mexido à mão (ou não é do editor visual). */
export function readStyle(css: string, standard: string): { choices: StyleChoices; own: string } | null {
  if (css.trim() === standard.trim()) return { choices: { ...STYLE_DEFAULTS }, own: "" };
  const mark = CSS_MARK.exec(css);
  if (!mark) return null;
  let choices: StyleChoices;
  try {
    choices = { ...STYLE_DEFAULTS, ...(JSON.parse(mark[1]!) as Partial<StyleChoices>) };
  } catch {
    return null;
  }
  const rest = css.slice(mark[0].length);
  const at = rest.indexOf(OWN_CSS);
  const generated = (at < 0 ? rest : rest.slice(0, at)).trim();
  if (generated !== styleRules(choices).trim()) return null;
  return { choices, own: at < 0 ? "" : rest.slice(at + OWN_CSS.length).trim() };
}

/** "Usar o editor visual" num CSS mexido à mão. Com as escolhas guardadas (veio do visual), elas continuam e só o que
 *  estava em "seu código" fica no fim: o que foi mudado nas regras geradas se perde (senão ficaria por cima do visual).
 *  CSS escrito todo à mão vai inteiro para "seu código". */
export function restartStyle(css: string) {
  const mark = CSS_MARK.exec(css);
  if (!mark) return buildStyle({ ...STYLE_DEFAULTS }, css);
  let choices: StyleChoices = { ...STYLE_DEFAULTS };
  try {
    choices = { ...STYLE_DEFAULTS, ...(JSON.parse(mark[1]!) as Partial<StyleChoices>) };
  } catch {
    // escolhas ilegíveis: recomeça do padrão
  }
  const at = css.indexOf(OWN_CSS);
  return buildStyle(choices, at < 0 ? "" : css.slice(at + OWN_CSS.length));
}

function layoutHtml(l: LayoutChoices) {
  const outer = l.modelo === "simples" ? "fundo--branco" : "fundo";
  const top = l.modelo === "faixa" ? `<td class="faixa" align="${l.logo}">{logo}</td>` : `<td class="topo" align="${l.logo}">{logo}</td>`;
  // Com <tbody>, como a limpeza do servidor (nh3) escreve: o HTML salvo volta igual e o visual o reconhece.
  return `<table class="${outer}" role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tbody><tr>
    <td class="margem" align="center">
      <table class="cartao" role="presentation" width="100%" cellpadding="0" cellspacing="0">
        <tbody><tr>${top}</tr>
        <tr><td class="conteudo">{mensagem}<div align="${l.botao}">{botao}</div></td></tr>
        <tr><td class="final" align="${l.rodape}">{rodape}</td></tr>
      </tbody></table>
    </td>
  </tr>
</tbody></table>`;
}

export const buildLayout = (choices: LayoutChoices) => `<!-- starrp:visual ${JSON.stringify(choices)} -->\n${layoutHtml(choices)}`;

export function readLayout(html: string, standard: string): LayoutChoices | null {
  if (html.trim() === standard.trim()) return { ...LAYOUT_DEFAULTS };
  const mark = HTML_MARK.exec(html);
  if (!mark) return null;
  try {
    const choices = { ...LAYOUT_DEFAULTS, ...(JSON.parse(mark[1]!) as Partial<LayoutChoices>) };
    return html.slice(mark[0].length).trim() === layoutHtml(choices).trim() ? choices : null;
  } catch {
    return null;
  }
}

/** Cor digitada à mão: só #rrggbb (o seletor do navegador também só entende essa). */
export const isHex = (value: string) => HEX.test(value);

// ── texto ────────────────────────────────────────────────────────────────────
const RICH = /<\/?(p|br|div|h[1-6]|ul|ol|li|strong|em|b|i|u|s|a|span|blockquote)(\s[^<>]*)?\/?>/i; // tag fechada: "A < B" não é marcação
const escape = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** O texto puro (o padrão, ou o que estava salvo antes do editor) no formato do editor: uma linha por parágrafo,
 *  linha vazia como `<p><br></p>` (é assim que o editor grava, e o "alterado?" não acusa só por abrir). */
export function toEditorHtml(text: string) {
  if (!text || RICH.test(text)) return text;
  return text.split("\n").map((line) => (line.trim() ? `<p>${escape(line)}</p>` : "<p><br></p>")).join("");
}
