/**
 * Notificações do menu: o contador do sino (barra principal) e a lista (barra secundária) dividem o mesmo
 * estado. O contador é consultado a cada minuto, e só com a aba visível.
 */
import { onBeforeUnmount, onMounted, ref } from "vue";

import { type AppNotification, notificationsApi } from "@/api/notifications";

const unread = ref(0);
const items = ref<AppNotification[]>([]);
const loading = ref(false);

async function count() {
  unread.value = await notificationsApi.unreadCount().catch(() => unread.value);
}

async function load() {
  loading.value = true;
  const page = await notificationsApi.list().catch(() => null);
  if (page) items.value = page.results;
  loading.value = false;
  await count();
}

async function read(item: AppNotification) {
  if (item.read_at) return;
  item.read_at = (await notificationsApi.read(item.id)).read_at;
  unread.value = Math.max(0, unread.value - 1);
}

async function readAll() {
  await notificationsApi.readAll();
  unread.value = 0;
  const now = new Date().toISOString();
  items.value.forEach((item) => (item.read_at ??= now));
}

/** `poll`: quem chama mantém o contador atualizado (só o menu, uma vez). */
export function useNotifications(poll = false) {
  if (poll) {
    let timer: number | undefined;
    onMounted(() => {
      void count();
      // Aba escondida não consulta (várias abas abertas o dia todo não somam chamadas à toa).
      timer = window.setInterval(() => document.hidden || void count(), 60_000);
    });
    onBeforeUnmount(() => window.clearInterval(timer));
  }
  return { unread, items, loading, load, read, readAll };
}
