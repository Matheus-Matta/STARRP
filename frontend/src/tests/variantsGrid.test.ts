import { mount } from "@vue/test-utils";
import PrimeVue from "primevue/config";
import { describe, expect, it } from "vitest";

import VariantsField, { type VariantRow } from "@/components/resource/VariantsField.vue";

window.matchMedia ??= ((query: string) => ({
  matches: false, media: query, onchange: null, addEventListener: () => undefined, removeEventListener: () => undefined,
  addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
})) as typeof window.matchMedia;

function mountField(rows: VariantRow[]) {
  const wrapper = mount(VariantsField, {
    props: {
      modelValue: rows,
      "onUpdate:modelValue": (next: VariantRow[]) => wrapper.setProps({ modelValue: next }),
      context: { type: "variable", reference: "CAM", grid: undefined },
    },
    global: { plugins: [PrimeVue], stubs: { FormField: true } },
  });
  return wrapper;
}
const rows = (wrapper: ReturnType<typeof mountField>) => wrapper.props("modelValue") as VariantRow[];
const setGrid = (wrapper: ReturnType<typeof mountField>, grid: Record<string, string[]>) =>
  wrapper.setProps({ context: { type: "variable", reference: "CAM", grid } });

describe("variantes com grade dinâmica", () => {
  it("com um valor só, a linha já é a combinação (não fica \"Nova\")", async () => {
    const wrapper = mountField([{ sku: "", price: "49.90", is_default: true, barcodes: [], volumes: [] }]);
    await setGrid(wrapper, { Tamanho: ["P"] });
    expect(rows(wrapper)).toHaveLength(1);
    expect(rows(wrapper)[0]).toMatchObject({ price: "49.90", is_default: true, combo: { Tamanho: "P" } });
    expect(wrapper.text()).toContain("P");
    expect(wrapper.text()).not.toContain("Nova");
    expect(wrapper.find('input[aria-label="SKU"]').attributes("placeholder")).toBe("CAM-P");
    wrapper.unmount();
  });

  it("cada combinação vira linha na hora, com SKU editável antes de salvar; o que sai e volta mantém o digitado", async () => {
    const wrapper = mountField([{ sku: "", price: "50.00", is_default: true, barcodes: [], volumes: [] }]);
    await setGrid(wrapper, { Tamanho: ["P", "M"] });
    expect(rows(wrapper).map((r) => r.combo)).toEqual([{ Tamanho: "P" }, { Tamanho: "M" }]);
    expect(rows(wrapper)[1]).toMatchObject({ price: "50.00", is_default: false });  // nasce com o preço da padrão

    await wrapper.findAll('input[aria-label="SKU"]')[1]!.setValue("CAM-MEDIA");
    await setGrid(wrapper, { Tamanho: ["P", "M"], Cor: ["Azul", "Preto"] });
    const names = rows(wrapper).map((r) => (r.options ?? []).map((o) => o.value).join("/"));
    expect(names).toEqual(["P/Azul", "P/Preto", "M/Azul", "M/Preto"]);
    expect(rows(wrapper)[2]!.sku).toBe("CAM-MEDIA");  // a M ganhou o 1º valor do eixo novo e manteve o SKU

    await setGrid(wrapper, { Tamanho: ["P"], Cor: ["Azul", "Preto"] });  // tirou o M
    expect(rows(wrapper)).toHaveLength(2);
    await setGrid(wrapper, { Tamanho: ["P", "M"], Cor: ["Azul", "Preto"] });  // voltou: volta com o que tinha
    expect(rows(wrapper).find((r) => r.combo && (r.combo as Record<string, string>).Tamanho === "M"
      && (r.combo as Record<string, string>).Cor === "Azul")!.sku).toBe("CAM-MEDIA");
    expect(rows(wrapper).filter((r) => r.is_default)).toHaveLength(1);
    wrapper.unmount();
  });
});
