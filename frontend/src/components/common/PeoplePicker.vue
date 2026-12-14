<script setup lang="ts">
/**
 * Escolher pessoas da conta (membros do quadro, responsáveis, quem avisar). Sem `options`, busca todas as pessoas
 * ativas da conta (`/people/`); com elas (ex.: só os membros do quadro), escolhe entre essas.
 */
import { useQuery } from "@tanstack/vue-query";
import MultiSelect from "primevue/multiselect";
import { computed } from "vue";

import { type Person, peopleApi } from "@/api/boards";

import PersonAvatar from "./PersonAvatar.vue";

const props = defineProps<{ options?: Person[]; placeholder?: string; invalid?: boolean; disabled?: boolean; inputId?: string;
  /** Quem não pode sair da lista (o dono do quadro). */
  locked?: number[] }>();
const model = defineModel<number[]>({ default: () => [] });

const query = useQuery({ queryKey: ["people"], queryFn: () => peopleApi.list(), enabled: computed(() => !props.options),
                         staleTime: 60_000 });
const people = computed(() => props.options ?? query.data.value?.results ?? []);
const value = computed({
  get: () => model.value ?? [],
  set: (ids: number[]) => {
    model.value = [...new Set([...(props.locked ?? []), ...ids])];
  },
});
</script>

<template>
  <MultiSelect v-model="value" :options="people" option-label="name" option-value="id" filter display="chip"
               :placeholder="placeholder ?? 'Escolha as pessoas'" :invalid="invalid" :disabled="disabled" :input-id="inputId"
               :loading="!options && query.isLoading.value" empty-filter-message="Ninguém com esse nome" fluid
               :max-selected-labels="6">
    <template #option="{ option }">
      <span class="pp__opt"><PersonAvatar :id="option.id" :name="option.name" size="sm" />{{ option.name }}
        <small v-if="locked?.includes(option.id)">(dono)</small></span>
    </template>
  </MultiSelect>
</template>

<style scoped>
.pp__opt { display: inline-flex; align-items: center; gap: 8px; }
.pp__opt small { color: var(--text-muted); }
</style>
