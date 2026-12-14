<script setup lang="ts">
/** "Trabalhe conosco" da empresa: as vagas (formulários) abertas. É o link que vai no site e nas redes sociais. */
import { useQuery } from "@tanstack/vue-query";
import { computed } from "vue";
import { RouterLink, useRoute } from "vue-router";

import { toApiError } from "@/api/errors";
import { hrApi } from "@/api/hr";
import { date } from "@/utils/format";

const route = useRoute();
const slug = String(route.params.slug);
const query = useQuery({ queryKey: ["public-careers", slug], queryFn: () => hrApi.publicCompany(slug), retry: false });
const page = computed(() => query.data.value);
const failure = computed(() => (query.isError.value ? toApiError(query.error.value) : null));
</script>

<template>
  <main class="cc">
    <div class="cc__card">
      <header class="cc__head">
        <span class="cc__badge"><i class="pi pi-users" /></span>
        <div>
          <small>{{ page?.company ?? "" }}</small>
          <h1>Trabalhe conosco</h1>
        </div>
      </header>
      <p v-if="query.isPending.value" class="cc__muted">Carregando…</p>
      <p v-else-if="failure" class="cc__muted">{{ failure.message }}</p>
      <p v-else-if="page && !page.forms.length" class="cc__muted">Nenhuma vaga aberta no momento. Volte em breve!</p>
      <RouterLink v-for="f in page?.forms ?? []" :key="f.token" :to="`/vaga/${f.token}`" class="cc__job">
        <div>
          <strong>{{ f.title }}</strong>
          <span>{{ [f.position, f.place].filter(Boolean).join(" · ") }}</span>
          <span v-if="f.closes_at" class="cc__until">Recebe até {{ date(f.closes_at) }}</span>
        </div>
        <i class="pi pi-angle-right" />
      </RouterLink>
    </div>
    <p class="cc__foot">Starrp</p>
  </main>
</template>

<style scoped>
.cc { min-height: 100dvh; padding: 20px 14px 32px; background: var(--surface-ground); display: flex; flex-direction: column;
      align-items: center; gap: 12px; }
.cc__card { width: 100%; max-width: 620px; display: flex; flex-direction: column; gap: 12px; padding: 22px 20px;
            border-radius: 16px; background: var(--surface-card); border: 1px solid var(--border); box-shadow: var(--shadow-sm); }
.cc__head { display: flex; gap: 12px; align-items: center; margin-bottom: 4px; }
.cc__badge { width: 48px; height: 48px; border-radius: 12px; display: grid; place-items: center; background: var(--brand-subtle);
             color: var(--text-brand); font-size: 20px; flex: none; }
.cc__head small { font-size: 12px; font-weight: 700; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.04em; }
.cc__head h1 { margin: 2px 0 0; font: 800 22px/1.2 var(--font-sans); color: var(--text-strong); }
.cc__job { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 14px; border-radius: 12px;
           border: 1px solid var(--border); text-decoration: none; color: inherit; }
.cc__job:hover { border-color: var(--brand); background: var(--brand-subtle); }
.cc__job div { display: flex; flex-direction: column; gap: 2px; }
.cc__job strong { font-size: 15.5px; color: var(--text-strong); }
.cc__job span { font-size: 13px; color: var(--text-muted); }
.cc__until { font-size: 12px !important; }
.cc__job i { color: var(--text-muted); }
.cc__muted { margin: 0; color: var(--text-muted); font-size: 14px; }
.cc__foot { margin: 0; font-size: 11.5px; color: var(--text-subtle); }
</style>
