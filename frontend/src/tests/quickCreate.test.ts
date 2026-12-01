import { describe, expect, it } from "vitest";

import { findResourceByEndpoint } from "@/resources";

describe("criar registro relacionado sem sair da página", () => {
  it("acha o cadastro do campo de relação", () => {
    expect(findResourceByEndpoint("/customers/")?.name).toBe(findResourceByEndpoint("customers")?.name);
    expect(findResourceByEndpoint("/customers/")?.endpoint).toBe("/customers/");
    expect(findResourceByEndpoint("/suppliers/")).toBeTruthy();
    expect(findResourceByEndpoint("/catalog/categories/")).toBeTruthy();
    // Parâmetros a mais do filtro do campo não atrapalham.
    expect(findResourceByEndpoint("/finance/accounts/", { is_active: "true" })).toBeTruthy();
  });

  it("não oferece criar onde a lista não tem Novo ou o endpoint é ambíguo", () => {
    expect(findResourceByEndpoint("/stock/balances/")).toBeUndefined();
    expect(findResourceByEndpoint("/inexistente/")).toBeUndefined();
    // A pagar × a receber: só com o tipo fixo.
    expect(findResourceByEndpoint("/finance/titles/")).toBeUndefined();
    expect(findResourceByEndpoint("/finance/titles/", { kind: "payable" })?.params?.kind).toBe("payable");
  });
});
