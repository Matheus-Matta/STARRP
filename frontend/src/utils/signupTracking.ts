/**
 * Medição do cadastro vindo do site (starrp.com.br) no Google Analytics 4.
 *
 * Só na tela /cadastro e só com o aceite de cookies feito no site: o consentimento fica no
 * localStorage de starrp.com.br, então o site manda `consent=granted` no link. Sem ele, nada é
 * carregado. O Caddy libera o Google na CSP apenas para o documento /cadastro; depois de criar a
 * conta o app recarrega a página, e o restante do sistema segue sem nenhum script de terceiros.
 */

const GA4_ID = String(import.meta.env.VITE_GA4_ID ?? "G-SVJDX6YMXQ").trim();
/** Mesmo linker do site: preserva a sessão/campanha de quem veio de starrp.com.br. */
const LINKER_DOMAINS = ["starrp.com.br", "rp.star.dev.br"];
/** O GA4 confirma em ~100 ms; se o script foi bloqueado (extensão), não segura a pessoa. */
const SEND_TIMEOUT_MS = 1500;

type Gtag = (...args: unknown[]) => void;
declare global {
  interface Window {
    dataLayer?: unknown[];
    gtag?: Gtag;
  }
}

let active = false;

/** O link do site trouxe o aceite de cookies e há um ID do GA4 válido? */
export function signupTrackingAllowed(search = window.location.search) {
  return /^G-[A-Z0-9]+$/.test(GA4_ID) && new URLSearchParams(search).get("consent") === "granted";
}

/** Carrega o Google tag na tela de cadastro, se permitido. Devolve se ficou ativo. */
export function startSignupTracking(search = window.location.search) {
  if (active) return true;
  if (!signupTrackingAllowed(search)) return false;
  active = true;
  window.dataLayer = window.dataLayer || [];
  window.gtag = window.gtag || function gtag() {
    // O gtag.js exige o objeto `arguments`, não um array.
    // eslint-disable-next-line prefer-rest-params
    window.dataLayer!.push(arguments);
  };
  const granted = "granted";
  window.gtag("consent", "default", {
    analytics_storage: granted, ad_storage: granted, ad_user_data: granted, ad_personalization: granted,
  });
  window.gtag("set", "linker", { domains: LINKER_DOMAINS, accept_incoming: true });
  window.gtag("js", new Date());
  window.gtag("config", GA4_ID);

  const script = document.createElement("script");
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(GA4_ID)}`;
  document.head.appendChild(script);
  return true;
}

export function signupTrackingActive() {
  return active;
}

/** Envia o `sign_up` (evento principal no GA4). Resolve quando o GA confirma ou no tempo limite. */
export function trackSignUp(plan = "") {
  if (!active || !window.gtag) return Promise.resolve();
  const gtag = window.gtag;
  return new Promise<void>((resolve) => {
    const timer = window.setTimeout(resolve, SEND_TIMEOUT_MS);
    gtag("event", "sign_up", {
      method: "site",
      ...(plan ? { plan_code: plan } : {}),
      event_callback: () => {
        window.clearTimeout(timer);
        resolve();
      },
    });
  });
}

/** Só para os testes. */
export function resetSignupTrackingForTests() {
  active = false;
}
