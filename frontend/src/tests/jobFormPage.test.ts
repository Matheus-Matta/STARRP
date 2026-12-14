import { QueryClient, VueQueryPlugin } from "@tanstack/vue-query";
import { flushPromises, mount } from "@vue/test-utils";
import PrimeVue from "primevue/config";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";

import type { PublicJobForm } from "@/api/hr";
import JobFormPage from "@/pages/public/JobFormPage.vue";

/** Envios feitos e a resposta do "servidor" (sem vi.fn: o espião acusava a recusa como não tratada). */
const sent: unknown[][] = [];
let answer: () => Promise<unknown> = async () => ({ message: "ok" });
vi.mock("@/api/hr", async (original) => {
  const real = await original<typeof import("@/api/hr")>();
  const form: PublicJobForm = {
    company: "Loja Centro", title: "Vendedor(a)", subtitle: "Loja do centro, de segunda a sábado", description: "",
    position: null, place: null, closes_at: null, open: true, cover_url: null, logo_url: null, success_message: "Valeu!",
    max_file_mb: 5, max_total_mb: 9,
    questions: [
      { id: "b1", type: "heading", label: "Venha trabalhar com a gente" },
      { id: "b2", type: "notice", label: "", text: "Vagas para início imediato", tone: "warning" },
      { id: "exp", type: "short_text", label: "Experiência", required: true, placeholder: "Ex.: 3 anos em loja" },
      { id: "anos", type: "number", label: "Anos de experiência" },
    ],
  };
  return { ...real, hrApi: { ...real.hrApi, publicForm: vi.fn(async () => form), apply: (...args: unknown[]) => {
    sent.push(args);
    return answer();
  } } };
});

window.matchMedia ??= ((query: string) => ({
  matches: false, media: query, onchange: null, addEventListener: () => undefined, removeEventListener: () => undefined,
  addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
})) as typeof window.matchMedia;
Element.prototype.scrollIntoView ??= () => undefined;

const Done = { template: "<p>enviada</p>" };
let router: ReturnType<typeof createRouter>;
async function mountPage() {
  router = createRouter({ history: createMemoryHistory(), routes: [{ path: "/vaga/:token", component: JobFormPage },
                                                                    { path: "/vaga/:token/enviada", component: Done }] });
  await router.push("/vaga/abc");
  const wrapper = mount(JobFormPage, {
    global: { plugins: [router, PrimeVue, [VueQueryPlugin, { queryClient: new QueryClient() }]] },
    attachTo: document.body,
  });
  await flushPromises();
  return wrapper;
}
const errorOf = (wrapper: Awaited<ReturnType<typeof mountPage>>, field: string) =>
  wrapper.find(`[data-field="${field}"] .jf__err`);

describe("página do candidato", () => {
  beforeEach(() => {
    sent.length = 0;
    answer = async () => ({ message: "ok" });
  });

  it("mostra o topo e os blocos, com os dados pessoais antes da primeira pergunta", async () => {
    const wrapper = await mountPage();
    expect(wrapper.find(".jf__hero h1").text()).toBe("Vendedor(a)");
    expect(wrapper.find(".jf__sub").text()).toBe("Loja do centro, de segunda a sábado");
    expect(wrapper.find(".jf__h2").text()).toBe("Venha trabalhar com a gente");
    expect(wrapper.find(".jf__notice--warning").text()).toBe("Vagas para início imediato");
    const order = wrapper.findAll(".jf__h2, .jf__notice, [data-field]").map((el) => el.attributes("data-field") ?? el.classes()[0]);
    expect(order).toEqual(["jf__h2", "jf__notice", "name", "cpf", "email", "phone", "exp", "anos"]);
    wrapper.unmount();
  });

  it("mostra o texto de exemplo do RH e confere o campo ao sair dele", async () => {
    const wrapper = await mountPage();
    expect(wrapper.find("#jf-exp").attributes("placeholder")).toBe("Ex.: 3 anos em loja");
    await wrapper.find("#jf-email").setValue("carla@gmail.con");
    await wrapper.find("#jf-email").trigger("blur");
    expect(errorOf(wrapper, "email").text()).toBe("Confira o e-mail: não seria carla@gmail.com?");
    await wrapper.find("#jf-email").setValue("carla@gmail.com");  // corrigiu: o aviso some na hora
    expect(errorOf(wrapper, "email").exists()).toBe(false);
    wrapper.unmount();
  });

  it("número só aceita algarismos", async () => {
    const wrapper = await mountPage();
    await wrapper.find("#jf-anos").setValue("3 anos");
    expect((wrapper.find("#jf-anos").element as HTMLInputElement).value).toBe("3");
    wrapper.unmount();
  });

  it("ao enviar, cada erro vai embaixo do seu campo e nada é enviado", async () => {
    const wrapper = await mountPage();
    await wrapper.find("#jf-name").setValue("Carla");
    await wrapper.find(".jf__send").trigger("click");
    await flushPromises();
    expect(errorOf(wrapper, "name").text()).toBe("Informe nome e sobrenome.");
    expect(errorOf(wrapper, "cpf").text()).toBe("Informe o seu CPF.");
    expect(errorOf(wrapper, "email").text()).toBe("Informe o seu e-mail.");
    expect(errorOf(wrapper, "phone").text()).toBe("Informe um telefone com DDD.");
    expect(errorOf(wrapper, "exp").text()).toBe("Responda esta pergunta.");
    expect(errorOf(wrapper, "anos").exists()).toBe(false);
    expect(wrapper.find('[data-field="name"]').classes()).toContain("jf__q--bad");
    expect(wrapper.text()).toContain("5 campos precisam de atenção");
    expect(document.activeElement?.id).toBe("jf-name");  // o cursor vai para o primeiro erro
    expect(sent).toHaveLength(0);
    wrapper.unmount();
  });

  it("erro que volta do servidor cai no campo certo", async () => {
    // O que o axios entrega quando o servidor recusa (toApiError reconhece pelo `isAxiosError`).
    const refused = { isAxiosError: true, response: { status: 422, data: { success: false,
      error: { code: "business_rule", message: { answers: { exp: "Até 300 caracteres (você escreveu 400)." } } } } } };
    answer = () => Promise.reject(refused);
    const wrapper = await mountPage();
    await wrapper.find("#jf-name").setValue("Carla Souza");
    await wrapper.find("#jf-cpf").setValue("52998224725");
    await wrapper.find("#jf-email").setValue("carla@gmail.com");
    await wrapper.find("#jf-phone").setValue("(21) 99999-0000");
    await wrapper.find("#jf-exp").setValue("3 anos");
    await wrapper.find(".jf__send").trigger("click");
    await flushPromises();
    expect(sent).toHaveLength(1);
    expect(sent[0]![1]).toMatchObject({ name: "Carla Souza", cpf: "529.982.247-25", phone: "(21) 99999-0000",
                                         answers: { exp: "3 anos" } });
    expect(errorOf(wrapper, "exp").text()).toBe("Até 300 caracteres (você escreveu 400).");
    wrapper.unmount();
  });

  it("CPF ganha a máscara e é conferido; enviou, vai para a página de confirmação", async () => {
    const wrapper = await mountPage();
    await wrapper.find("#jf-cpf").setValue("12345678900");
    await wrapper.find("#jf-cpf").trigger("blur");
    expect((wrapper.find("#jf-cpf").element as HTMLInputElement).value).toBe("123.456.789-00");
    expect(errorOf(wrapper, "cpf").text()).toBe("CPF inválido: confira os números.");
    await wrapper.find("#jf-cpf").setValue("529.982.247-25");
    expect(errorOf(wrapper, "cpf").exists()).toBe(false);
    await wrapper.find("#jf-name").setValue("Carla Souza");
    await wrapper.find("#jf-email").setValue("carla@gmail.com");
    await wrapper.find("#jf-phone").setValue("(21) 99999-0000");
    await wrapper.find("#jf-exp").setValue("3 anos");
    await wrapper.find(".jf__send").trigger("click");
    await flushPromises();
    expect(sent).toHaveLength(1);
    expect(router.currentRoute.value.fullPath).toBe("/vaga/abc/enviada");
    wrapper.unmount();
  });
});
