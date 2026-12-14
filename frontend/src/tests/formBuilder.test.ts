import { QueryClient, VueQueryPlugin } from "@tanstack/vue-query";
import { mount } from "@vue/test-utils";
import { createPinia } from "pinia";
import PrimeVue from "primevue/config";
import ToastService from "primevue/toastservice";
import { describe, expect, it } from "vitest";

import type { Question } from "@/api/hr";
import FormBuilderField from "@/components/hr/FormBuilderField.vue";

const DRAG = "application/x-starrp-question";

// jsdom não tem matchMedia (o Select do PrimeVue usa).
window.matchMedia ??= ((query: string) => ({
  matches: false, media: query, onchange: null, addEventListener: () => undefined, removeEventListener: () => undefined,
  addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
})) as typeof window.matchMedia;

/** O que o navegador entrega num arrastar: os tipos (durante) e o dado (ao soltar). */
function transfer(value = "") {
  const data = new Map<string, string>(value ? [[DRAG, value]] : []);
  return {
    get types() { return [...data.keys()]; },
    setData: (type: string, text: string) => data.set(type, text),
    getData: (type: string) => data.get(type) ?? "",
    effectAllowed: "all",
  };
}

/** O que o topo do montador mudou nos outros campos do cadastro (evento `patch`). */
const patches: Record<string, unknown>[] = [];
function mountBuilder(questions: Question[] = [], error?: string) {
  const wrapper = mount(FormBuilderField, {
    props: {
      modelValue: questions,
      error,
      "onUpdate:modelValue": (next: Question[]) => wrapper.setProps({ modelValue: next }),
      onPatch: (changes: Record<string, unknown>) => patches.push(changes),
      context: { title: "Vendedor(a) — Loja Centro", description: "Atendimento no balcão." },
    },
    global: { plugins: [PrimeVue, ToastService, createPinia(), [VueQueryPlugin, { queryClient: new QueryClient() }]] },
    attachTo: document.body,
  });
  return wrapper;
}
const current = (wrapper: ReturnType<typeof mountBuilder>) => wrapper.props("modelValue") as Question[];
const q = (id: string, label: string): Question => ({ id, type: "short_text", label, required: false });

describe("montador do Trabalhe conosco", () => {
  it("mostra o formulário como o candidato vê (título, texto e os campos fixos)", () => {
    const wrapper = mountBuilder();
    expect((wrapper.find(".fb__h1").element as HTMLInputElement).value).toBe("Vendedor(a) — Loja Centro");
    expect((wrapper.find(".jf__about").element as HTMLTextAreaElement).value).toBe("Atendimento no balcão.");
    expect(wrapper.text()).toContain("Nome completo");
    expect(wrapper.text()).toContain("CPF");
    expect(wrapper.text()).toContain("Arraste uma pergunta ou um bloco");
    wrapper.unmount();
  });

  it("o topo se edita direto: título e subtítulo vão para os campos do cadastro", async () => {
    patches.length = 0;
    const wrapper = mountBuilder();
    await wrapper.find(".fb__h1").setValue("Caixa — Loja Norte");
    await wrapper.find(".fb__sub").setValue("Turno da tarde");
    expect(patches).toEqual([{ title: "Caixa — Loja Norte" }, { subtitle: "Turno da tarde" }]);
    wrapper.unmount();
  });

  it("bloco de conteúdo entra pela paleta, edita no lugar e fica acima dos dados pessoais quando vem antes", async () => {
    const wrapper = mountBuilder([q("a", "Experiência")]);
    const add = (label: string) => wrapper.findAll(".fb__tool").find((tool) => tool.text().includes(label))!.trigger("click");
    await add("Aviso");
    await wrapper.find(".jf__notice textarea").setValue("Início imediato");
    const list = current(wrapper);
    expect(list.map((item) => item.type)).toEqual(["short_text", "notice"]);
    expect(list[1]).toMatchObject({ text: "Início imediato", tone: "info" });
    // A descrição da vaga só entra uma vez: a paleta trava depois.
    await add("Descrição da vaga");
    const description = wrapper.findAll(".fb__tool").find((tool) => tool.text().includes("Descrição da vaga"))!;
    expect(description.classes()).toContain("fb__tool--off");
    // Bloco no começo: os dados pessoais (Sempre pedidos) ficam depois dele.
    await wrapper.setProps({ modelValue: [{ id: "h", type: "heading", label: "Bem-vindo" }, q("a", "Experiência")] });
    const order = wrapper.findAll(".fb__h2, .fb__fixed, .fb__q:not(.fb__content)").map((el) =>
      el.classes().includes("fb__fixed") ? "who" : el.classes().includes("fb__h2") ? "heading" : "question");
    expect(order).toEqual(["heading", "who", "question"]);
    wrapper.unmount();
  });

  it("clicar num tipo da paleta põe a pergunta no fim, já com opções quando é escolha", async () => {
    const wrapper = mountBuilder([q("a", "Experiência")]);
    const select = wrapper.findAll(".fb__tool").find((tool) => tool.text().includes("Escolha única"))!;
    await select.trigger("click");
    const list = current(wrapper);
    expect(list.map((item) => item.type)).toEqual(["short_text", "select"]);
    expect(list[1]!.options).toEqual(["Opção 1"]);
    wrapper.unmount();
  });

  it("soltar um tipo arrastado entra onde a linha azul aparece", async () => {
    const wrapper = mountBuilder([q("a", "Primeira"), q("b", "Segunda")]);
    const data = transfer("new:file");
    const first = wrapper.findAll(".fb__q")[0]!;
    // Em cima da metade de baixo da primeira pergunta: entra entre a primeira e a segunda.
    first.element.getBoundingClientRect = () => ({ top: 0, height: 100 }) as DOMRect;
    await first.trigger("dragover", { dataTransfer: data, clientY: 80 });
    expect(wrapper.find(".fb__drop").exists()).toBe(true);
    await wrapper.find(".fb__card").trigger("drop", { dataTransfer: data });
    const list = current(wrapper);
    expect(list.map((item) => item.label || item.type)).toEqual(["Primeira", "file", "Segunda"]);
    expect(list[1]!.accept).toEqual([".pdf", ".doc", ".docx", ".odt"]);
    expect(wrapper.find(".fb__drop").exists()).toBe(false);
    wrapper.unmount();
  });

  it("arrastar pela alça muda a ordem; as setas também", async () => {
    const wrapper = mountBuilder([q("a", "A"), q("b", "B"), q("c", "C")]);
    const data = transfer("move:0");
    const last = wrapper.findAll(".fb__q")[2]!;
    last.element.getBoundingClientRect = () => ({ top: 0, height: 100 }) as DOMRect;
    await last.trigger("dragover", { dataTransfer: data, clientY: 90 });
    await wrapper.find(".fb__card").trigger("drop", { dataTransfer: data });
    expect(current(wrapper).map((item) => item.label)).toEqual(["B", "C", "A"]);

    await wrapper.findAll(".fb__q")[2]!.trigger("click");  // abre a barra da pergunta
    await wrapper.find('[aria-label="Subir"]').trigger("click");
    expect(current(wrapper).map((item) => item.label)).toEqual(["B", "A", "C"]);
    wrapper.unmount();
  });

  it("arquivo do computador arrastado por cima não vira pergunta", async () => {
    const wrapper = mountBuilder([q("a", "A")]);
    const files = { types: ["Files"], getData: () => "", setData: () => undefined };
    await wrapper.find(".fb__card").trigger("drop", { dataTransfer: files });
    expect(current(wrapper)).toHaveLength(1);
    wrapper.unmount();
  });

  it("edita o texto da pergunta no próprio lugar", async () => {
    const wrapper = mountBuilder([q("a", "")]);
    await wrapper.find(".fb-inline--label").setValue("Por que quer trabalhar aqui?");
    expect(current(wrapper)[0]!.label).toBe("Por que quer trabalhar aqui?");
    // Enter no texto da pergunta não envia o formulário da página.
    const enter = new KeyboardEvent("keydown", { key: "Enter", cancelable: true });
    wrapper.find(".fb-inline--label").element.dispatchEvent(enter);
    expect(enter.defaultPrevented).toBe(true);
    wrapper.unmount();
  });

  it("depois de tentar salvar, o erro aparece no input exato da pergunta", async () => {
    const wrapper = mountBuilder([
      q("a", "Experiência"),
      { id: "b", type: "select", label: "Turno", options: ["Manhã", ""] },
      { id: "c", type: "file", label: "Currículo", accept: [] },
    ], 'Pergunta 2 ("Turno"): tem opção em branco: escreva ou tire.');
    await wrapper.vm.$nextTick();
    const [first, second, third] = wrapper.findAll(".fb__q");
    expect(first!.find(".jf__err").exists()).toBe(false);
    expect(second!.find(".jf__err").text()).toBe("Tem opção em branco: escreva ou tire.");
    expect(second!.findAll(".fb__opt-bad")).toHaveLength(1);  // só a opção em branco
    expect(third!.find(".fb__formats--bad .jf__err").text()).toBe("Marque pelo menos um formato.");
    // Sem erro (antes de tentar salvar), nada fica vermelho enquanto a pessoa monta.
    await wrapper.setProps({ error: undefined });
    expect(wrapper.findAll(".jf__err")).toHaveLength(0);
    wrapper.unmount();
  });

  it("texto de exemplo da pergunta aparece no campo, como o candidato verá", async () => {
    const wrapper = mountBuilder([q("a", "Experiência")]);
    await wrapper.find(".fb__q").trigger("click");
    await wrapper.find('.fb__ph input').setValue("Ex.: 3 anos em loja");
    expect(current(wrapper)[0]!.placeholder).toBe("Ex.: 3 anos em loja");
    expect(wrapper.find(".fb__q .p-inputtext[disabled]").attributes("placeholder")).toBe("Ex.: 3 anos em loja");
    wrapper.unmount();
  });
});
