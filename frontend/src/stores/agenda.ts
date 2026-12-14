/**
 * O calendário abre por cima da tela atual (ícone da barra principal, link da notificação `/?agenda=AAAA-MM-DD`),
 * sem trocar de página. Aqui só o estado: aberto e o dia em foco.
 */
import { defineStore } from "pinia";
import { ref } from "vue";

export const todayIso = () => new Date().toLocaleDateString("sv-SE");

export const useAgenda = defineStore("agenda", () => {
  const open = ref(false);
  const focus = ref(todayIso());

  function openAt(day?: string) {
    if (day && /^\d{4}-\d{2}-\d{2}$/.test(day)) focus.value = day;
    open.value = true;
  }
  function toggle() {
    open.value = !open.value;
  }
  function close() {
    open.value = false;
  }
  return { open, focus, openAt, toggle, close };
});
