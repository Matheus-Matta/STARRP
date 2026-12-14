/**
 * Cores de quadros, etiquetas e eventos: o servidor guarda o NOME (blue, green...), a tela escolhe o tom. O fundo
 * suave sai da mesma cor misturada com a superfície (funciona no claro e no escuro).
 */
export const PALETTE: Record<string, string> = {
  blue: "#3b82f6", green: "#22a06b", orange: "#f97316", red: "#e5484d", purple: "#8b5cf6", pink: "#e93d82",
  teal: "#12a594", yellow: "#d4a300", gray: "#8b8d98",
};
export const COLOR_NAMES = Object.keys(PALETTE);
export const COLOR_LABELS: Record<string, string> = {
  blue: "Azul", green: "Verde", orange: "Laranja", red: "Vermelho", purple: "Roxo", pink: "Rosa", teal: "Turquesa",
  yellow: "Amarelo", gray: "Cinza",
};

export const colorOf = (name?: string | null) => PALETTE[name ?? ""] ?? PALETTE.blue!;
/** Fundo suave (12%) da cor sobre a superfície do tema. */
export const softOf = (name?: string | null, percent = 14) =>
  `color-mix(in srgb, ${colorOf(name)} ${percent}%, var(--surface-card))`;
