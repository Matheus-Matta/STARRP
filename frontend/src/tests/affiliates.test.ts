import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";

import type { Me } from "@/api/types";
import { buildNavigation } from "@/components/layout/navigation";
import { findResource, findResourceByEndpoint } from "@/resources";
import { useSession } from "@/stores/session";

const AFFILIATE = ["catalog.view", "affiliate_portal.view", "affiliate_portal.create", "affiliate_portal.update",
                   "affiliate_portal.manage"];

function login(permissions: string[], modules = ["affiliates", "proposals"]) {
  const session = useSession();
  session.me = { permissions, account: { id: "a", name: "Loja", modules, logo_url: null } } as unknown as Me;
  return session;
}

describe("afiliado", () => {
  beforeEach(() => setActivePinia(createPinia()));

  it("o menu do login do afiliado: o painel, os orçamentos e os clientes dele, nada da loja", () => {
    const session = login(AFFILIATE);
    const groups = buildNavigation(session.can, session.hasModule);
    const all = groups.flatMap((g) => g.items.map((i) => i.to));
    expect(groups.find((g) => g.label === "Afiliado")?.items.map((i) => i.label))
      .toEqual(["Painel do afiliado", "Novo pedido", "Meus pedidos", "Meus orçamentos", "Clientes"]);
    expect(all).not.toContain("/");
    expect(all).not.toContain("/pdv");
    expect(all).not.toContain("/cadastros/vendas");
    expect(all).not.toContain("/cadastros/clientes");
    expect(all).not.toContain("/cadastros/produtos");  // vê o catálogo pelo orçamento, mas não vira menu
    expect(groups.map((g) => g.label)).toEqual(["Afiliado"]);
  });

  it("sem orçamentos no plano: só o painel e os clientes", () => {
    const session = login(AFFILIATE, ["affiliates"]);
    const items = buildNavigation(session.can, session.hasModule).find((g) => g.label === "Afiliado")?.items ?? [];
    expect(items.map((i) => i.label)).toEqual(["Painel do afiliado", "Novo pedido", "Meus pedidos", "Clientes"]);
  });

  it("o administrador (tudo) não vê o painel do afiliado, e vê o cadastro dos afiliados", () => {
    const session = login(["*"]);
    expect(session.can("affiliate_portal.view")).toBe(false);
    const groups = buildNavigation(session.can, session.hasModule);
    expect(groups.find((g) => g.label === "Afiliado")).toBeUndefined();
    const group = groups.find((g) => g.label === "Afiliação");
    expect(group?.items.map((i) => i.label)).toEqual(["Afiliados", "Comissões de afiliados", "Vendas de afiliados",
                                                      "Clientes indicados"]);
    expect(group?.reports?.map((r) => r.to)).toEqual(["/relatorios/afiliados", "/relatorios/comissoes-de-afiliados",
                                                      "/relatorios/clientes-indicados"]);
    expect(groups.find((g) => g.label === "Vendas")?.items.map((i) => i.label)).not.toContain("Afiliados");
  });

  it("orçamento do afiliado: sem gerar contas; cliente novo pelo campo vai para o cadastro dele", () => {
    const mine = findResource("meus-orcamentos")!;
    expect(mine.permission).toBe("affiliate_portal");
    expect((mine.formActions ?? []).map((a) => a.label)).not.toContain("Gerar contas");
    expect((mine.formActions ?? []).every((a) => a.permission === "affiliate_portal.update")).toBe(true);
    expect(mine.fields.find((f) => f.name === "customer")?.creatable).toBe(true);
    // O campo "Afiliado" é da equipe (o afiliado não tem `affiliates.view`).
    expect(mine.fields.find((f) => f.name === "affiliate")?.permission).toBe("affiliates.view");
  });

  it("cadastro rápido de cliente: o afiliado cai no cadastro dele, a equipe no da loja", () => {
    expect(findResourceByEndpoint("/customers/", undefined, (r) => login(AFFILIATE).can(`${r.permission}.create`))?.name)
      .toBe("meus-clientes");
    setActivePinia(createPinia());
    expect(findResourceByEndpoint("/customers/", undefined, (r) => login(["partners.create"]).can(`${r.permission}.create`))
      ?.name).toBe("clientes");
  });

  it("cliente da loja aberto pelo afiliado: travado, só acrescenta endereço", () => {
    const res = findResource("meus-clientes")!;
    expect(res.lockedWhen?.({ can_edit: false })).toBe(true);
    expect(res.lockedWhen?.({ can_edit: true })).toBe(false);
    expect(res.formActions?.find((a) => a.label === "Adicionar endereço")?.visible?.({ can_edit: false })).toBe(true);
  });
});
