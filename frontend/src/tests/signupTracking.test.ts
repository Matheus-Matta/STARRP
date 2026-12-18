import { afterEach, describe, expect, it } from "vitest";

import {
  resetSignupTrackingForTests, signupTrackingActive, signupTrackingAllowed, startSignupTracking, trackSignUp,
} from "@/utils/signupTracking";

const tagScripts = () => document.querySelectorAll('script[src*="googletagmanager.com/gtag/js"]');

describe("medição do cadastro vindo do site", () => {
  afterEach(() => {
    resetSignupTrackingForTests();
    tagScripts().forEach((s) => s.remove());
    delete window.gtag;
    delete window.dataLayer;
  });

  it("sem o aceite de cookies do site não carrega nada", () => {
    expect(signupTrackingAllowed("?plano=pro&utm_source=google")).toBe(false);
    expect(signupTrackingAllowed("?consent=denied")).toBe(false);
    expect(startSignupTracking("?plano=pro")).toBe(false);
    expect(signupTrackingActive()).toBe(false);
    expect(tagScripts()).toHaveLength(0);
    expect(window.gtag).toBeUndefined();
  });

  it("com o aceite carrega o GA4 uma vez, com linker e consentimento concedido", () => {
    expect(startSignupTracking("?consent=granted&plano=pro")).toBe(true);
    expect(startSignupTracking("?consent=granted")).toBe(true);
    expect(tagScripts()).toHaveLength(1);
    const commands = (window.dataLayer ?? []).map((args) => Array.from(args as ArrayLike<unknown>));
    expect(commands[0]).toEqual(["consent", "default", expect.objectContaining({ analytics_storage: "granted" })]);
    expect(commands).toContainEqual(["set", "linker", { domains: ["starrp.com.br", "rp.star.dev.br"], accept_incoming: true }]);
    expect(commands.some(([cmd, id]) => cmd === "config" && /^G-/.test(String(id)))).toBe(true);
  });

  it("envia sign_up com o plano e resolve quando o GA confirma", async () => {
    startSignupTracking("?consent=granted");
    const sent = trackSignUp("pro");
    const event = (window.dataLayer ?? []).map((args) => Array.from(args as ArrayLike<unknown>)).find(([cmd]) => cmd === "event");
    expect(event?.[1]).toBe("sign_up");
    const params = event?.[2] as { plan_code: string; event_callback: () => void };
    expect(params.plan_code).toBe("pro");
    params.event_callback();
    await expect(sent).resolves.toBeUndefined();
  });

  it("sem medição ativa, sign_up não faz nada e não segura o cadastro", async () => {
    await expect(trackSignUp("pro")).resolves.toBeUndefined();
    expect(window.dataLayer).toBeUndefined();
  });
});
