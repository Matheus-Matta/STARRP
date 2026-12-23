<script setup lang="ts">
/**
 * Menu em duas barras.
 * - Principal (estreita): marca, busca, notificações, Cosmos; Início (sem secundária), PDV, Tarefas (módulo
 *   `boards`) e a Agenda (abre por cima da tela, sem trocar de página nem abrir a secundária); o ícone
 *   de cada categoria (nome no tooltip), o botão de encolher a secundária e o usuário no rodapé.
 * - Secundária: a filial ativa, os itens da categoria escolhida (Financeiro → contas a pagar, a receber...) e,
 *   depois de um separador, os relatórios dela (Financeiro → DRE, fluxo de caixa...);
 *   o sino troca o conteúdo dela pela lista de notificações. Encolhida, fica estreita só com os ícones.
 * Ao trocar de tela, a secundária volta para a categoria da tela atual. Passar o mouse num item já busca
 * os dados da tela (a lista abre pronta).
 */
import { useQueryClient } from "@tanstack/vue-query";

import { authApi } from "@/api/auth";
import type { EmailAlerts } from "@/api/types";
import TieredMenu from "primevue/tieredmenu";
import Tooltip from "primevue/tooltip";
import { computed, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";

import AppIcon from "@/components/common/AppIcon.vue";
import { usePrefetch } from "@/composables/usePrefetch";
import { BRANDS, useTheme } from "@/composables/useTheme";
import { useNotify } from "@/composables/useNotify";
import { useAgenda } from "@/stores/agenda";
import { useCosmos } from "@/stores/cosmos";
import { LOGOUT_FAILED, useSession } from "@/stores/session";

import { buildNavigation, type NavGroup } from "./navigation";
import NotificationsPanel from "./NotificationsPanel.vue";
import StorePicker from "./StorePicker.vue";
import { useNotifications } from "./useNotifications";

const props = defineProps<{ secondaryOpen: boolean; mobileOpen: boolean }>();
const emit = defineEmits<{ close: []; search: []; secondary: [open: boolean] }>();
const vTooltip = Tooltip;
const session = useSession();
const cosmos = useCosmos();
const agenda = useAgenda();
const route = useRoute();
const router = useRouter();
const queryClient = useQueryClient();
const notify = useNotify();
const theme = useTheme();
const prefetch = usePrefetch();
const nav = computed(() => buildNavigation(session.can, session.hasModule));
const userMenu = ref<InstanceType<typeof TieredMenu>>();

/** "Operação" vira botões próprios na principal: Início (sem secundária) e PDV. Os relatórios ficam cada um na
 *  categoria do assunto (`reports`, abaixo dos itens dela). */
const operation = computed(() => nav.value.find((g) => g.label === "Operação")?.items ?? []);
const home = computed(() => operation.value.find((i) => i.to === "/"));
const pdv = computed(() => operation.value.find((i) => i.to === "/pdv"));
const groups = computed(() => nav.value.filter((g) => g.label !== "Operação"));

function matches(to: string) {
  if (to === "/") return route.path === to;
  return route.path === to || route.path.startsWith(`${to}/`);
}
/** O item do menu da tela atual: o caminho mais longo que casa ("/afiliado/novo-pedido" ganha de "/afiliado", que
 *  também casa). Sem isso, item com sub-rota de outro acendia os dois. */
const activeTo = computed(() => nav.value.flatMap((g) => [...g.items, ...(g.reports ?? [])]).map((i) => i.to)
  .filter(matches).sort((a, b) => b.length - a.length)[0] ?? null);
function isActive(to: string) {
  return activeTo.value ? to === activeTo.value : matches(to);
}
const owns = (group: NavGroup) => [...group.items, ...(group.reports ?? [])].some((item) => matches(item.to));

/** A categoria da tela atual; no Início nenhuma (a secundária fica fechada). */
const routeGroup = computed(() => groups.value.find(owns) ?? null);
const picked = ref<string | null>(null);
/** A secundária mostra o menu da categoria ou as notificações (o sino). */
const showing = ref<"menu" | "notifications">("menu");
const { unread, readAll } = useNotifications(true);
watch(() => route.path, () => {
  picked.value = null;
  showing.value = "menu";
});
const current = computed(() => groups.value.find((g) => g.label === picked.value) ?? routeGroup.value);
/** Encolhida, a secundária fica estreita, só com os ícones dos itens (nome no tooltip). */
const mini = computed(() => !props.secondaryOpen && !props.mobileOpen);
watch(mini, (value) => value && (showing.value = "menu"));
const sideShown = computed(() => showing.value === "notifications" || Boolean(current.value));
const atHome = computed(() => route.path === "/" && !picked.value && showing.value === "menu");

function choose(group: NavGroup) {
  if (showing.value === "menu" && current.value?.label === group.label && !mini.value && !props.mobileOpen) {
    emit("secondary", false);
    return;
  }
  picked.value = group.label;
  showing.value = "menu";
}

/** Início: a tela inicial sem a secundária. */
function goHome() {
  picked.value = null;
  showing.value = "menu";
  emit("close");
}

function toggleNotifications() {
  if (showing.value === "notifications" && props.secondaryOpen) {
    showing.value = "menu";
    return;
  }
  showing.value = "notifications";
  if (!props.secondaryOpen) emit("secondary", true);
}

const showCosmos = computed(() => !route.meta.hideCosmos && Boolean(session.me?.can_use_cosmos) && Boolean(cosmos.status?.can_use));
const cosmosAlerts = computed(() => cosmos.status?.open_alerts ?? 0);
const initials = computed(() => (session.me?.name ?? "?").split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase());
const roleName = computed(() => (session.me?.roles ?? []).map((r) => r.name).join(" + ") || session.me?.role?.name || "");

const EMAIL_ALERTS: { value: EmailAlerts; label: string }[] = [
  { value: "important", label: "Só os importantes" }, { value: "all", label: "Todos os avisos" },
  { value: "off", label: "Não receber" },
];
async function saveEmailAlerts(choice: EmailAlerts) {
  try {
    await authApi.saveEmailAlerts(choice);
    await session.load();
    notify.success("Avisos por e-mail", choice === "off" ? "Você não recebe mais avisos por e-mail."
      : `Chegam no seu e-mail${session.me?.email ? ` (${session.me.email})` : ""}: ${choice === "all" ? "todos os avisos" : "atenção e erro"}.`);
  } catch (error) {
    notify.error(error, "Não foi possível salvar");
  }
}

const userItems = computed(() => [
  { label: session.me?.name ?? "Usuário", icon: "pi pi-user", disabled: true },
  { separator: true },
  { label: theme.resolved.value === "dark" ? "Tema claro" : "Tema escuro",
    icon: theme.resolved.value === "dark" ? "pi pi-sun" : "pi pi-moon", command: theme.toggle },
  { label: "Cor do sistema", icon: "pi pi-palette", items: BRANDS.map((b) => ({
    label: b.label, icon: theme.brand.value === b.value ? "pi pi-check" : "pi pi-circle-fill", swatch: b.swatch,
    command: () => theme.setBrand(b.value),
  })) },
  { label: "Avisos por e-mail", icon: "pi pi-envelope", items: EMAIL_ALERTS.map((o) => ({
    label: o.label, icon: (session.me?.email_alerts ?? "important") === o.value ? "pi pi-check" : "pi pi-circle",
    command: () => saveEmailAlerts(o.value),
  })) },
  { label: "Abrir o PDV", icon: "pi pi-shopping-cart", command: () => router.push("/pdv") },
  { separator: true },
  { label: "Sair", icon: "pi pi-sign-out", command: async () => {
    try {
      await session.logout();
    } catch {
      return notify.warn("Você ainda está conectado", LOGOUT_FAILED);
    }
    queryClient.clear();
    router.push("/login");
  } },
]);
</script>

<template>
  <aside class="nav" :class="{ 'nav--open': mobileOpen }">
    <!-- Principal: só ícones. -->
    <div class="rail">
      <RouterLink to="/" class="rail__brand" aria-label="Painel" @click="emit('close')">
        <img src="/brand/mark.png" alt="Starrp" width="30" height="30" />
      </RouterLink>
      <div class="rail__tools">
        <button v-tooltip.right="'Buscar (Ctrl+K)'" type="button" class="rail-btn" aria-label="Buscar" @click="emit('search')">
          <i class="pi pi-search" />
        </button>
        <button v-tooltip.right="'Notificações'" type="button" class="rail-btn"
                :class="{ 'rail-btn--active': showing === 'notifications' }" aria-label="Notificações"
                :aria-pressed="showing === 'notifications'" @click="toggleNotifications">
          <i class="pi pi-bell" />
          <span v-if="unread" class="rail-badge">{{ unread > 99 ? "99+" : unread }}</span>
        </button>
        <button v-if="showCosmos" v-tooltip.right="'Cosmos'" type="button" class="rail-btn rail-btn--cosmos"
                :class="{ 'rail-btn--on': cosmos.open }" aria-label="Abrir a Cosmos" @click="cosmos.toggle()">
          <AppIcon name="cosmos" :size="19" />
          <span v-if="cosmosAlerts" class="rail-badge">{{ cosmosAlerts > 99 ? "99+" : cosmosAlerts }}</span>
        </button>
      </div>
      <hr class="sep" />
      <div class="rail__tools">
        <RouterLink v-if="home" v-tooltip.right="'Início'" to="/" class="rail-btn" :class="{ 'rail-btn--active': atHome }"
                    aria-label="Início" @click="goHome">
          <i class="pi pi-home" />
        </RouterLink>
        <RouterLink v-if="pdv" v-tooltip.right="'PDV'" :to="pdv.to" class="rail-btn" aria-label="PDV" @click="emit('close')">
          <i :class="pdv.icon" />
        </RouterLink>
        <RouterLink v-if="session.hasModule('boards')" v-tooltip.right="'Tarefas'" to="/tarefas" class="rail-btn"
                    :class="{ 'rail-btn--active': isActive('/tarefas') }" aria-label="Tarefas" @click="goHome">
          <i class="pi pi-check-square" />
        </RouterLink>
        <button v-tooltip.right="'Agenda'" type="button" class="rail-btn" :class="{ 'rail-btn--on': agenda.open }"
                aria-label="Abrir a agenda" :aria-pressed="agenda.open" @click="agenda.toggle(); emit('close')">
          <i class="pi pi-calendar" />
        </button>
      </div>
      <nav class="rail__groups" aria-label="Categorias">
        <button v-for="group in groups" :key="group.label" v-tooltip.right="group.label" type="button"
                class="rail-btn rail-btn--group" :class="{ 'rail-btn--active': showing === 'menu' && current?.label === group.label }"
                :aria-label="group.label" :aria-current="current?.label === group.label ? 'true' : undefined"
                @click="choose(group)">
          <i :class="group.icon" />
        </button>
      </nav>
      <button v-tooltip.right="secondaryOpen ? 'Encolher o menu' : 'Abrir o menu'" type="button" class="rail-btn rail__fold"
              :aria-label="secondaryOpen ? 'Encolher o menu' : 'Abrir o menu'" :aria-expanded="secondaryOpen"
              @click="emit('secondary', !secondaryOpen)">
        <i :class="secondaryOpen ? 'pi pi-angle-double-left' : 'pi pi-angle-double-right'" />
      </button>
      <button v-tooltip.right="roleName ? `${session.me?.name} · ${roleName}` : session.me?.name" type="button"
              class="rail__user" aria-haspopup="menu" aria-label="Menu do usuário" @click="userMenu?.toggle($event)">
        <span class="rail__avatar">{{ initials }}</span>
      </button>
      <TieredMenu ref="userMenu" :model="userItems" popup>
        <template #itemicon="{ item }">
          <i :class="item.icon" class="menu-icon" :style="item.swatch ? { color: item.swatch } : undefined" />
        </template>
      </TieredMenu>
    </div>

    <!-- Secundária: filial e os itens da categoria. -->
    <div v-if="sideShown" class="side" :class="{ 'side--mini': mini }">
      <div class="side__head">
        <i v-if="mini" v-tooltip.right="current?.label" :class="current?.icon" class="side__mark" />
        <strong v-else>{{ showing === "notifications" ? "Notificações" : current?.label }}</strong>
        <!-- "Ver tudo": marca todas as notificações como vistas. -->
        <button v-if="showing === 'notifications'" type="button" class="side__all" :disabled="!unread" @click="readAll">
          <i class="pi pi-check-circle" /> Ver tudo
        </button>
        <button type="button" class="side__close" aria-label="Fechar menu" @click="emit('close')"><i class="pi pi-times" /></button>
      </div>
      <NotificationsPanel v-if="showing === 'notifications'" @done="showing = 'menu'; emit('close')" />
      <template v-if="showing === 'menu'">
        <div class="side__store"><StorePicker :collapsed="mini" /></div>
        <hr class="sep" />
      </template>
      <nav v-if="showing === 'menu' && current" class="side__list" :aria-label="current.label">
        <template v-for="(item, index) in current.items" :key="item.to">
          <!-- Bloco de outra área dentro da categoria (Promoções em Catálogo): separador e título. -->
          <template v-if="item.section && item.section !== current.items[index - 1]?.section">
            <hr class="sep" />
            <span v-if="!mini" class="side__subhead">{{ item.section }}</span>
          </template>
          <RouterLink v-tooltip.right="mini ? item.label : undefined" :to="item.to"
                      class="side__item" :class="{ 'side__item--active': isActive(item.to) }" :aria-label="item.label"
                      @mouseenter="prefetch.route(item.to)" @focus="prefetch.route(item.to)" @click="emit('close')">
            <i :class="item.icon" />
            <span v-if="!mini">{{ item.label }}</span>
          </RouterLink>
        </template>
        <!-- Relatórios da categoria, depois de um separador. -->
        <template v-if="current.reports?.length">
          <hr class="sep" />
          <span v-if="!mini" class="side__subhead">Relatórios</span>
          <RouterLink v-for="item in current.reports" :key="item.to" v-tooltip.right="mini ? item.label : undefined" :to="item.to"
                      class="side__item side__item--report" :class="{ 'side__item--active': isActive(item.to) }"
                      :aria-label="item.label" @click="emit('close')">
            <i :class="item.icon" />
            <span v-if="!mini">{{ item.label }}</span>
          </RouterLink>
        </template>
      </nav>
    </div>
  </aside>
</template>

<style scoped>
.nav { flex-shrink: 0; height: 100vh; position: sticky; top: 0; z-index: 30; display: flex;
       background: var(--nav-bg); color: var(--nav-text); border-right: 1px solid var(--nav-border);
       transition: transform var(--dur-slow) var(--ease-out); }

/* Principal */
.rail { width: var(--rail-w); flex-shrink: 0; display: flex; flex-direction: column; align-items: center; gap: 4px;
        padding: 10px 0; border-right: 1px solid var(--nav-border); }
.rail__brand { display: grid; place-items: center; width: 36px; height: 36px; margin-bottom: 6px; border-radius: 9px; }
.rail__brand img { width: 30px; height: 30px; display: block; }
.rail__tools, .rail__groups { display: flex; flex-direction: column; align-items: center; gap: 4px; }
.rail__groups { flex: 1; min-height: 0; overflow-y: auto; width: 100%; padding-top: 2px; scrollbar-width: none; }
/* Separador entre seções: linha fina com 90% da largura, centralizada (sobra margem dos dois lados). */
.sep { flex-shrink: 0; width: 90%; height: 1px; margin: 6px auto; border: 0; background: var(--nav-border); }
.rail-btn {
  position: relative; width: 36px; height: 36px; flex-shrink: 0; display: grid; place-items: center; border-radius: 9px;
  border: 0; background: transparent; color: var(--nav-muted); cursor: pointer; font-size: 15px;
  transition: background-color var(--dur-fast) ease, color var(--dur-fast) ease;
}
.rail-btn:hover { background: var(--nav-hover); color: var(--nav-strong); }
.rail-btn--active, .rail-btn--active:hover { background: var(--nav-active); color: var(--nav-active-text); }
.rail-btn--on { background: var(--nav-hover); }
.rail-badge {
  position: absolute; top: -3px; right: -5px; min-width: 17px; height: 17px; padding: 0 4px; display: grid; place-items: center;
  border: 2px solid var(--nav-bg); border-radius: 9px; background: var(--danger); color: #fff; font-size: 9px; font-weight: 800;
}
.rail__fold { margin-top: 4px; }
.rail__user { border: 0; background: transparent; padding: 4px; border-radius: 50%; cursor: pointer; }
.rail__avatar { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center;
                font: 700 11px/1 var(--font-sans); color: var(--brand-950); background: var(--brand-300); }
.rail__user:hover .rail__avatar { box-shadow: 0 0 0 3px var(--nav-hover); }

/* Secundária */
.side { width: var(--sidebar-w); display: flex; flex-direction: column; min-width: 0;
        transition: width var(--dur-slow) var(--ease-out); }
.side--mini { width: var(--rail-w); }
.side--mini .side__head { justify-content: center; padding: 0; }
.side__mark { font-size: 14px; color: var(--nav-muted); }
.side--mini .side__store { padding: 0 6px 2px; }
.side--mini .side__store :deep(.picker__current--mini) { justify-content: center; padding: 6px 0; }
.side--mini .side__list { padding: 2px 6px 12px; }
.side--mini .side__item { justify-content: center; padding: 0; height: 36px; }
.side__head { height: 48px; flex-shrink: 0; display: flex; align-items: center; padding: 0 14px; }
.side__head strong { flex: 1; font-size: 14px; color: var(--nav-strong); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.side__all { display: inline-flex; align-items: center; gap: 5px; padding: 5px 8px; border: 0; border-radius: 6px; cursor: pointer;
             background: transparent; color: var(--nav-active-text); font: 600 12px/1 var(--font-sans); }
.side__all i { font-size: 11px; }
.side__all:enabled:hover { background: var(--nav-hover); }
.side__all:disabled { color: var(--nav-muted); cursor: default; }
.side__close { display: none; border: 0; background: transparent; color: var(--nav-muted); cursor: pointer; padding: 6px; border-radius: 6px; }
.side__close:hover { background: var(--nav-hover); color: var(--nav-strong); }
/* Filial: cartão baixo (uma linha de texto e ícone pequeno). */
.side__store { padding: 0 10px 2px; }
.side .sep { margin: 6px auto 8px; }
.side__store :deep(.picker__current) { padding: 5px 8px; gap: 8px; background: var(--nav-hover); border-color: var(--nav-border); }
.side__store :deep(.picker__icon) { width: 22px; height: 22px; font-size: 11px; background: var(--nav-active); color: var(--nav-active-text); }
.side__store :deep(.picker__text strong) { font-size: 12.5px; color: var(--nav-strong); }
.side__store :deep(.picker__text small) { display: none; }
.side__store :deep(.picker__current > .pi) { color: var(--nav-muted); font-size: 11px; }
.side__list { flex: 1; overflow-y: auto; padding: 2px 10px 12px; scrollbar-color: var(--nav-border) transparent; }
.side__item {
  display: flex; align-items: center; gap: 10px; min-height: 32px; padding: 0 10px; border-radius: 7px;
  color: var(--nav-text); font: 500 13px/1.2 var(--font-sans); transition: background-color var(--dur-fast) ease, color var(--dur-fast) ease;
}
.side__item i { font-size: 14px; width: 16px; text-align: center; color: var(--nav-muted); transition: color var(--dur-fast) ease; }
.side__item:hover { background: var(--nav-hover); color: var(--nav-strong); }
.side__item:hover i { color: var(--nav-text); }
.side__item--active, .side__item--active:hover { background: var(--nav-active); color: var(--nav-active-text); font-weight: 600; }
.side__item--active i, .side__item--active:hover i { color: var(--nav-active-text); }

.side__subhead { display: flex; align-items: center; gap: 6px; padding: 2px 10px 4px; font: 700 10px/1.4 var(--font-sans);
                 letter-spacing: 0.06em; text-transform: uppercase; color: var(--nav-muted); }
.side__subhead i { font-size: 10px; }
/* Nome do relatório inteiro (quebra linha em vez de cortar com "…"). */
.side__item--report { padding-top: 6px; padding-bottom: 6px; font-size: 12.5px; }
.side--mini .side__item--report { padding: 0; }

@media (max-width: 960px) {
  .nav { position: fixed; left: 0; transform: translateX(-100%); }
  .nav--open { transform: none; box-shadow: var(--shadow-lg); }
  .side__close { display: inline-flex; }
  .rail__fold { display: none; }
}
</style>
