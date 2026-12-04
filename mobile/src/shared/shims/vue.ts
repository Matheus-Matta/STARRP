/** Substituto do Vue para os arquivos da retaguarda: diálogo/tela própria vira um marcador. */
export const WEB_ONLY = "__starrpWebOnly";

export function defineAsyncComponent(_loader: unknown) {
  return { [WEB_ONLY]: true };
}

/** Componente montado na própria definição (ex.: o mesmo diálogo em modos diferentes): também só na retaguarda. */
export function defineComponent(_options: unknown) {
  return { [WEB_ONLY]: true };
}

/** Só usado dentro de `defineComponent` (que aqui nem chega a renderizar). */
export function h(..._args: unknown[]) {
  return null;
}
