<script setup lang="ts">
/**
 * Aba "Compartilhamento" de qualquer cadastro: quem criou e quem alterou por último, o responsável e quem acompanha.
 * Quem entra é avisado nas notificações. Não muda quem pode ver o registro (isso continua pelo cargo).
 * Cada troca salva na hora (não depende do "Salvar" do formulário) e vai para o histórico.
 */
import MultiSelect from "primevue/multiselect";
import Select from "primevue/select";
import { computed, onMounted, ref } from "vue";

import { type RecordSharing, recordsApi } from "@/api/records";
import { useNotify } from "@/composables/useNotify";
import type { ResourceDef } from "@/resources/types";
import { useSession } from "@/stores/session";
import { dateTime } from "@/utils/format";

const props = defineProps<{ resource: ResourceDef; id: string; values: Record<string, unknown> }>();
const notify = useNotify();
const session = useSession();
const state = ref<RecordSharing | null>(null);
const saving = ref(false);
const canEdit = computed(() => !props.resource.readOnly && session.can(`${props.resource.permission}.update`));
const responsible = computed(() => state.value?.responsible?.id ?? null);
const followers = computed(() => state.value?.followers.map((f) => f.id) ?? []);

onMounted(async () => {
  try {
    state.value = await recordsApi.sharing(props.resource.endpoint, props.id);
  } catch (error) {
    notify.error(error, "Não foi possível carregar o compartilhamento");
  }
});

async function save(body: { responsible?: string | null; followers?: string[] }) {
  saving.value = true;
  try {
    state.value = await recordsApi.share(props.resource.endpoint, props.id, { ...body, resource: props.resource.name });
    notify.success("Compartilhamento salvo");
  } catch (error) {
    notify.error(error, "Não foi possível salvar o compartilhamento");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section class="share">
    <p v-if="!state" class="muted"><i class="pi pi-spin pi-spinner" /> Carregando…</p>
    <template v-else>
      <div class="share__grid">
        <div class="share__item">
          <span class="share__label">Criado por</span>
          <strong>{{ state.created_by ?? "—" }}</strong>
          <small v-if="state.created_at">{{ dateTime(state.created_at) }}</small>
        </div>
        <div class="share__item">
          <span class="share__label">Alterado por último</span>
          <strong>{{ state.updated_by ?? "—" }}</strong>
          <small v-if="state.updated_at">{{ dateTime(state.updated_at) }}</small>
        </div>
      </div>

      <div class="share__grid">
        <label class="field">
          <span class="share__label">Responsável</span>
          <Select :model-value="responsible" :options="state.people" option-label="name" option-value="id" filter show-clear
                  placeholder="Ninguém" :disabled="!canEdit || saving" @update:model-value="save({ responsible: $event ?? null })" />
          <small class="muted">Quem cuida deste registro. É avisado nas notificações.</small>
        </label>
        <label class="field">
          <span class="share__label">Acompanham</span>
          <MultiSelect :model-value="followers" :options="state.people" option-label="name" option-value="id" filter
                       display="chip" placeholder="Ninguém" :max-selected-labels="6" :disabled="!canEdit || saving"
                       @update:model-value="save({ followers: $event ?? [] })" />
          <small class="muted">Quem precisa acompanhar. Também é avisado.</small>
        </label>
      </div>
      <p class="muted note"><i class="pi pi-info-circle" /> Quem pode ver o registro continua definido pelo cargo de cada usuário.</p>
    </template>
  </section>
</template>

<style scoped>
.share { display: flex; flex-direction: column; gap: 16px; }
.share__grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px 16px; }
.share__item { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border: 1px solid var(--border-subtle);
               border-radius: 8px; background: var(--surface-card); }
.share__item strong { font-size: 13px; color: var(--text-strong); }
.share__item small { font-size: 11.5px; color: var(--text-muted); }
.share__label { font-size: 12px; font-weight: 500; color: var(--text-muted); }
.field { display: flex; flex-direction: column; gap: 4px; }
.muted { color: var(--text-muted); font-size: 11.5px; }
.note { display: flex; align-items: center; gap: 6px; font-size: 12px; }
</style>
