import { mount } from "@vue/test-utils";
import PrimeVue from "primevue/config";
import { describe, expect, it } from "vitest";

import VariantsField, { type VariantRow } from "@/components/resource/VariantsField.vue";
import { findResource } from "@/resources";

window.matchMedia ??= ((query: string) => ({
  matches: false, media: query, onchange: null, addEventListener: () => undefined, removeEventListener: () => undefined,
  addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
})) as typeof window.matchMedia;

describe("cadastro aberto sem mexer não pergunta se quer descartar", () => {
  it("o produto novo já começa com a variante padrão que o campo criaria: o campo não muda nada ao aparecer", async () => {
    const field = findResource("produtos")!.fields.find((f) => f.name === "variants")!;
    const initial = structuredClone(field.default) as VariantRow[];
    expect(initial).toHaveLength(1);
    expect(initial[0]).toMatchObject({ is_default: true, is_active: true });

    const updates: unknown[] = [];
    const wrapper = mount(VariantsField, {
      props: { modelValue: initial, "onUpdate:modelValue": (next: VariantRow[]) => updates.push(next),
               context: { type: "simple" } },
      global: { plugins: [PrimeVue], stubs: { FormField: true } },
    });
    await wrapper.vm.$nextTick();
    expect(updates).toEqual([]);  // mudou sozinho = o formulário ficaria "alterado" sem a pessoa mexer
    wrapper.unmount();
  });

  it("sem variante nenhuma o campo ainda cria a padrão (registro antigo continua funcionando)", async () => {
    const updates: VariantRow[][] = [];
    const wrapper = mount(VariantsField, {
      props: { modelValue: [], "onUpdate:modelValue": (next: VariantRow[]) => updates.push(next), context: { type: "simple" } },
      global: { plugins: [PrimeVue], stubs: { FormField: true } },
    });
    await wrapper.vm.$nextTick();
    const field = findResource("produtos")!.fields.find((f) => f.name === "variants")!;
    expect(updates.at(-1)).toEqual(field.default);
    wrapper.unmount();
  });
});
