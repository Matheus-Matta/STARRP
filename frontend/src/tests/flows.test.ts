import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/errors";
import { buildNavigation } from "@/components/layout/navigation";
import { ApprovalCancelled, useApprovalDialog, withApproval } from "@/composables/useApproval";
import { resources } from "@/resources";

const needsManager = () => new ApiError(403, "discount_approval_required", "Acima do limite");

describe("autorização de gerente", () => {
  it("repete a MESMA ação com a autorização informada", async () => {
    const calls: unknown[] = [];
    const action = async (approval?: unknown) => {
      calls.push(approval);
      if (!approval) throw needsManager();
      return "ok";
    };
    const result = withApproval(action);
    await Promise.resolve();
    useApprovalDialog().answer({ approval: { username: "gerente", password: "x" }, reason: "" });

    expect(await result).toBe("ok");
    expect(calls).toEqual([undefined, { username: "gerente", password: "x" }]);
  });

  it("com justificativa, pede já de saída e entrega a justificativa", async () => {
    const calls: unknown[] = [];
    const result = withApproval(async (approval, reason) => {
      calls.push([approval, reason]);
      return "ok";
    }, { reason: "Justificativa" });
    await Promise.resolve();
    expect(useApprovalDialog().pending.value?.reasonLabel).toBe("Justificativa");
    useApprovalDialog().answer({ approval: { cash_password: "4321" }, reason: "Troco errado" });

    expect(await result).toBe("ok");
    expect(calls).toEqual([[{ cash_password: "4321" }, "Troco errado"]]);
  });

  it("fechar o diálogo cancela a operação", async () => {
    const result = withApproval(async () => {
      throw needsManager();
    });
    await Promise.resolve();
    useApprovalDialog().answer(null);

    await expect(result).rejects.toBeInstanceOf(ApprovalCancelled);
  });

  it("erro comum não abre diálogo", async () => {
    await expect(withApproval(async () => {
      throw new ApiError(409, "conflict", "Venda fechada");
    })).rejects.toMatchObject({ code: "conflict" });
    expect(useApprovalDialog().pending.value).toBeNull();
  });
});

describe("menu", () => {
  it("só mostra o que o perfil de acesso pode ver e o que o plano tem", () => {
    const can = (code?: string) => !code || code.startsWith("catalog.") || code === "sales.manage";
    const groups = buildNavigation(can, (module) => module !== "finance");
    const labels = groups.flatMap((g) => g.items.map((i) => i.label));

    expect(labels).toContain("Produtos");
    expect(labels).toContain("PDV");
    expect(labels).not.toContain("Clientes");
    expect(labels).not.toContain("Contas financeiras");
  });

  it("RH: cargo da empresa no RH, perfil de acesso nas configurações e encargos só com ver salários", () => {
    const granted = new Set(["hr.view", "users.view"]);
    const can = (code?: string): boolean => !code || code.split("&").every((c) => granted.has(c));
    const rh = (codes: Set<string>) => {
      codes.forEach((c) => granted.add(c));
      return buildNavigation(can, (module) => module === "hr").find((g) => g.label === "RH")?.items.map((i) => i.label) ?? [];
    };
    expect(rh(new Set())).toEqual(expect.arrayContaining(["Funcionários", "Cargos", "Setores", "Candidaturas"]));
    expect(rh(new Set())).not.toContain("Encargos e benefícios");
    expect(rh(new Set(["hr.view_salaries"]))).toContain("Encargos e benefícios");
    const settings = buildNavigation(can, () => true).find((g) => g.label === "Configurações")?.items.map((i) => i.label);
    expect(settings).toContain("Perfis de acesso");
    expect(buildNavigation(can, () => false).find((g) => g.label === "RH")).toBeUndefined();
  });

  it("todo cadastro tem nome de rota único", () => {
    const names = resources.map((r) => r.name);
    expect(new Set(names).size).toBe(names.length);
  });
});
