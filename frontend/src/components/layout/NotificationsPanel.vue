<script setup lang="ts">
/**
 * Notificações na barra secundária (o sino da principal abre esta lista no lugar dos itens do menu).
 * Lista compacta: um ponto com a cor do nível, categoria e quando, título e até duas linhas do texto.
 * Não lida tem fundo destacado e o título em negrito. "Ver tudo" (marca todas como vistas) fica no cabeçalho.
 */
import { onMounted } from "vue";
import { useRouter } from "vue-router";

import type { AppNotification } from "@/api/notifications";
import { NOTIFICATION_CATEGORIES, NOTIFICATION_LEVELS, notificationRelative } from "@/utils/notifications";

import { useNotifications } from "./useNotifications";

const emit = defineEmits<{ done: [] }>();
const router = useRouter();
const { unread, items, loading, load, read } = useNotifications();

onMounted(() => void load());

async function open(item: AppNotification) {
  await read(item);
  if (!item.url) return;
  emit("done");
  await router.push(item.url);
}
</script>

<template>
  <section class="notes" aria-label="Notificações recentes">
    <div class="notes__bar">
      <small>{{ unread ? `${unread} ${unread === 1 ? "não lida" : "não lidas"}` : "Tudo em dia" }}</small>
    </div>
    <hr class="notes__sep" />
    <div class="notes__list">
      <p v-if="loading && !items.length" class="notes__empty"><i class="pi pi-spin pi-spinner" /> Carregando…</p>
      <p v-else-if="!items.length" class="notes__empty"><i class="pi pi-check-circle" /> Nenhuma notificação.</p>
      <button v-for="item in items" :key="item.id" type="button" class="note" :class="{ 'note--unread': !item.read_at }"
              :title="item.url ? 'Abrir' : undefined" @click="open(item)">
        <span class="note__dot" :class="`note__dot--${item.level}`" :title="NOTIFICATION_LEVELS[item.level].label" />
        <span class="note__copy">
          <span class="note__meta">
            {{ NOTIFICATION_CATEGORIES[item.category].label }} ·
            <time :datetime="item.created_at">{{ notificationRelative(item.created_at) }}</time>
          </span>
          <strong>{{ item.title }}</strong>
          <span v-if="item.body" class="note__body">{{ item.body }}</span>
        </span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.notes { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.notes__bar { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-height: 24px; padding: 0 14px; }
.notes__bar small { font-size: 11.5px; color: var(--nav-muted); }
.notes__sep { flex-shrink: 0; width: 90%; height: 1px; margin: 6px auto; border: 0; background: var(--nav-border); }
.notes__list { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 8px 12px;
               display: flex; flex-direction: column; gap: 2px; scrollbar-color: var(--nav-border) transparent; }
.notes__empty { margin: 24px 0; display: flex; align-items: center; justify-content: center; gap: 6px;
                color: var(--nav-muted); font-size: 12.5px; }
.note { width: 100%; display: flex; align-items: flex-start; gap: 9px; padding: 8px 8px; border: 0; border-radius: 7px;
        background: transparent; color: var(--nav-text); text-align: left; cursor: pointer;
        transition: background-color var(--dur-fast) ease; }
.note:hover { background: var(--nav-hover); }
.note--unread { background: color-mix(in srgb, var(--brand) 7%, transparent); }
.note__dot { width: 7px; height: 7px; margin-top: 5px; flex-shrink: 0; border-radius: 50%; background: var(--info); }
.note__dot--success { background: var(--success); }
.note__dot--warning { background: var(--warning); }
.note__dot--error { background: var(--danger); }
.note__copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
.note__meta { font-size: 10.5px; color: var(--nav-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.note__copy strong { font-size: 12.5px; font-weight: 500; line-height: 1.3; color: var(--nav-text); }
.note--unread .note__copy strong { font-weight: 650; color: var(--nav-strong); }
.note__body { display: -webkit-box; overflow: hidden; font-size: 11.5px; line-height: 1.35; color: var(--nav-muted);
              -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
</style>
