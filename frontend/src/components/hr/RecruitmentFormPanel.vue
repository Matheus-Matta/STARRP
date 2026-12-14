<script setup lang="ts">
/**
 * O link público do formulário (copiar, abrir, mandar no WhatsApp), a página "Trabalhe conosco" da empresa (todas as
 * vagas abertas, para o site) e as candidaturas que chegaram por este formulário.
 */
import Button from "primevue/button";
import { computed } from "vue";
import { RouterLink } from "vue-router";

import { publicCompanyUrl, publicFormUrl } from "@/api/hr";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { useSession } from "@/stores/session";

const props = defineProps<{ ctx: FormActionContext }>();
const notify = useNotify();
const session = useSession();
const v = computed(() => props.ctx.values);
const url = computed(() => publicFormUrl(String(v.value.token ?? "")));
const company = computed(() => (session.me?.account?.slug ? publicCompanyUrl(session.me.account.slug) : ""));
const whatsapp = computed(() => `https://wa.me/?text=${encodeURIComponent(`${v.value.title}: candidate-se em ${url.value}`)}`);

async function copy(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    notify.success("Link copiado.");
  } catch {
    notify.warn("Não foi possível copiar", "Selecione o link e copie.");
  }
}
</script>

<template>
  <section class="rf">
    <div class="rf__link">
      <small><i class="pi pi-globe" /> Link deste formulário (sem login) — {{ v.accepting ? "recebendo candidaturas" : "fechado" }}</small>
      <code>{{ url }}</code>
      <span class="rf__actions">
        <Button label="Copiar" icon="pi pi-copy" size="small" severity="secondary" outlined @click="copy(url)" />
        <a :href="url" target="_blank" rel="noopener"><Button label="Abrir" icon="pi pi-external-link" size="small" severity="secondary" outlined /></a>
        <a :href="whatsapp" target="_blank" rel="noopener"><Button label="WhatsApp" icon="pi pi-whatsapp" size="small" severity="secondary" outlined /></a>
      </span>
      <small v-if="company" class="rf__company">
        <i class="pi pi-building" /> Todas as vagas abertas (para o site):
        <a :href="company" target="_blank" rel="noopener">{{ company }}</a>
        <button type="button" class="rf__copy" title="Copiar" aria-label="Copiar o link da página" @click="copy(company)">
          <i class="pi pi-copy" /></button>
      </small>
    </div>
    <RouterLink :to="{ path: '/cadastros/candidaturas', query: { form: String(v.id) } }" class="rf__apps">
      <strong>{{ v.application_count ?? 0 }}</strong>
      <span>candidatura(s)<template v-if="Number(v.new_count)"> · <b>{{ v.new_count }} nova(s)</b></template></span>
    </RouterLink>
  </section>
</template>

<style scoped>
.rf { display: grid; grid-template-columns: 1fr auto; gap: 16px; padding: 14px 16px; border-radius: 12px; border: 1px solid var(--border);
      background: var(--surface-card); align-items: center; }
.rf__link { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.rf__link small { font-size: 12px; color: var(--text-muted); font-weight: 600; display: flex; gap: 6px; align-items: center;
                  flex-wrap: wrap; }
.rf__link code { font-size: 13px; padding: 6px 10px; border-radius: 8px; background: var(--surface-sunken); overflow-wrap: anywhere; }
.rf__actions { display: flex; gap: 6px; flex-wrap: wrap; }
.rf__company { font-weight: 400 !important; padding-top: 4px; }
.rf__company a { color: var(--text-brand); overflow-wrap: anywhere; }
.rf__copy { border: 0; background: none; color: var(--text-muted); cursor: pointer; }
.rf__apps { display: flex; flex-direction: column; align-items: center; padding: 10px 18px; border-radius: 12px; text-decoration: none;
            background: var(--brand-subtle); color: var(--text-brand); }
.rf__apps strong { font: 800 26px var(--font-sans); }
.rf__apps span { font-size: 12.5px; }
@media (max-width: 760px) { .rf { grid-template-columns: 1fr; } }
</style>
