<script setup lang="ts">
/** Tarefas: os quadros de que a pessoa é membro (só eles aparecem), o novo quadro e os arquivados. */
import { useQuery, useQueryClient } from "@tanstack/vue-query";
import Button from "primevue/button";
import SelectButton from "primevue/selectbutton";
import { computed, ref } from "vue";
import { useRouter } from "vue-router";

import { type Board, boardsApi } from "@/api/boards";
import BoardSettingsDialog from "@/components/boards/BoardSettingsDialog.vue";
import EmptyState from "@/components/common/EmptyState.vue";
import PageHeader from "@/components/common/PageHeader.vue";
import PersonAvatar from "@/components/common/PersonAvatar.vue";
import { colorOf, softOf } from "@/utils/palette";

const router = useRouter();
const queryClient = useQueryClient();
const show = ref<"open" | "archived">("open");
const query = useQuery({
  queryKey: computed(() => ["boards", show.value]),
  queryFn: () => boardsApi.list({ is_archived: show.value === "archived" }),
});
const rows = computed(() => query.data.value?.results ?? []);
const creating = ref(false);

function saved(board: Board) {
  queryClient.invalidateQueries({ queryKey: ["boards"] });
  if (!board.is_archived) router.push(`/tarefas/${board.id}`);
}
const progress = (b: Board) => (b.open_count + b.done_count ? Math.round((b.done_count / (b.open_count + b.done_count)) * 100) : 0);
</script>

<template>
  <div class="page boards">
    <PageHeader title="Tarefas" icon="pi pi-check-square"
                subtitle="Quadros com colunas e cartões. Cada quadro só aparece para os membros dele.">
      <SelectButton v-model="show" :options="[{ label: 'Abertos', value: 'open' }, { label: 'Arquivados', value: 'archived' }]"
                    option-label="label" option-value="value" :allow-empty="false" size="small" />
      <Button label="Novo quadro" icon="pi pi-plus" @click="creating = true" />
    </PageHeader>

    <div v-if="query.isLoading.value" class="boards__grid">
      <div v-for="n in 3" :key="n" class="bcard bcard--skeleton" />
    </div>
    <EmptyState v-else-if="!rows.length" icon="pi pi-check-square"
                :title="show === 'open' ? 'Nenhum quadro ainda' : 'Nenhum quadro arquivado'"
                :description="show === 'open' ? 'Crie um quadro para organizar as tarefas da equipe em colunas (A fazer, Fazendo, Feito).' : undefined" />
    <div v-else class="boards__grid">
      <RouterLink v-for="b in rows" :key="b.id" :to="`/tarefas/${b.id}`" class="bcard"
                  :style="{ '--board': colorOf(b.color), '--board-soft': softOf(b.color) }">
        <span class="bcard__stripe" />
        <strong class="bcard__name">{{ b.name }}</strong>
        <p v-if="b.description" class="bcard__desc">{{ b.description }}</p>
        <div class="bcard__progress" :aria-label="`${progress(b)}% concluído`">
          <span :style="{ width: `${progress(b)}%` }" />
        </div>
        <div class="bcard__foot">
          <span class="bcard__count"><i class="pi pi-circle" /> {{ b.open_count }} abertas · <i class="pi pi-check" /> {{ b.done_count }}</span>
          <span class="bcard__people">
            <PersonAvatar v-for="m in b.member_list.slice(0, 5)" :id="m.id" :key="m.id" :name="m.name" size="sm" />
            <small v-if="b.member_list.length > 5">+{{ b.member_list.length - 5 }}</small>
          </span>
        </div>
      </RouterLink>
      <button v-if="show === 'open'" type="button" class="bcard bcard--new" @click="creating = true">
        <i class="pi pi-plus" /> Novo quadro
      </button>
    </div>

    <BoardSettingsDialog v-model:open="creating" @saved="saved" />
  </div>
</template>

<style scoped>
.boards__grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 14px; }
.bcard { position: relative; display: flex; flex-direction: column; gap: 8px; min-height: 150px; padding: 16px 16px 14px;
         border-radius: 14px; border: 1px solid var(--border); background: var(--board-soft, var(--surface-card));
         color: inherit; text-decoration: none; overflow: hidden; transition: transform .12s ease, box-shadow .12s ease; }
.bcard:hover { transform: translateY(-2px); box-shadow: 0 6px 20px rgba(0, 0, 0, .08); }
.bcard__stripe { position: absolute; inset: 0 0 auto 0; height: 5px; background: var(--board); }
.bcard__name { font-size: 16px; color: var(--text-strong); }
.bcard__desc { margin: 0; font-size: 13px; color: var(--text-muted); display: -webkit-box; -webkit-line-clamp: 2;
               -webkit-box-orient: vertical; overflow: hidden; }
.bcard__progress { margin-top: auto; height: 5px; border-radius: 3px; background: var(--border-subtle); overflow: hidden; }
.bcard__progress span { display: block; height: 100%; background: var(--board); }
.bcard__foot { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.bcard__count { font-size: 12px; color: var(--text-muted); }
.bcard__count i { font-size: 10px; }
.bcard__people { display: flex; align-items: center; }
.bcard__people > * + * { margin-left: -6px; }
.bcard__people small { margin-left: 4px; font-size: 11px; color: var(--text-muted); }
.bcard--new { align-items: center; justify-content: center; flex-direction: row; border-style: dashed; background: transparent;
              color: var(--text-muted); font: 600 14px var(--font-sans); cursor: pointer; }
.bcard--new:hover { color: var(--brand); border-color: var(--brand); }
.bcard--skeleton { background: var(--surface-hover); border-color: transparent; animation: pulse 1.2s ease-in-out infinite; }
@keyframes pulse { 50% { opacity: .5; } }
</style>
