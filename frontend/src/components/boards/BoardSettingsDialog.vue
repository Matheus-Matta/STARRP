<script setup lang="ts">
/**
 * Criar ou ajustar um quadro: nome, cor, quem participa (só os membros veem o quadro), quem mais gerencia e as
 * etiquetas. O dono não sai dos membros; só ele escolhe membros e gestores, arquiva ou exclui. Gestor muda o resto.
 */
import { useQuery } from "@tanstack/vue-query";
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import InputText from "primevue/inputtext";
import Textarea from "primevue/textarea";
import { useConfirm } from "primevue/useconfirm";
import { computed, ref, watch } from "vue";

import { type Board, type BoardColor, type BoardLabel, boardsApi, peopleApi } from "@/api/boards";
import { toApiError } from "@/api/errors";
import PeoplePicker from "@/components/common/PeoplePicker.vue";
import { useNotify } from "@/composables/useNotify";
import { useSession } from "@/stores/session";
import { COLOR_LABELS, COLOR_NAMES, colorOf } from "@/utils/palette";

const props = defineProps<{ board?: Board | null }>();
const open = defineModel<boolean>("open", { default: false });
const emit = defineEmits<{ saved: [board: Board]; removed: [] }>();
const notify = useNotify();
const confirm = useConfirm();
const session = useSession();

type Form = { name: string; description: string; color: BoardColor; members: number[]; managers: number[]; labels: BoardLabel[] };
const blank = (): Form => ({ name: "", description: "", color: "blue", members: [], managers: [], labels: [
  { id: "", name: "Urgente", color: "red" }, { id: "", name: "Aguardando", color: "yellow" }] });
const form = ref<Form>(blank());
const errors = ref<Record<string, string>>({});
const saving = ref(false);
const editing = computed(() => Boolean(props.board));
const owner = computed(() => (props.board?.owner ?? session.me?.id ?? null) as number | null);
/** Quem participa e quem gerencia: só o dono escolhe (no quadro novo, quem cria é o dono). */
const isOwner = computed(() => !props.board || props.board.is_owner);
const people = useQuery({ queryKey: ["people"], queryFn: () => peopleApi.list(), staleTime: 60_000 });
/** Gestor sai dos membros do quadro (o dono já gerencia, não aparece). */
const managerOptions = computed(() => (people.data.value?.results ?? [])
  .filter((p) => form.value.members.includes(p.id) && p.id !== owner.value));
watch(() => form.value.members, (members) => {
  form.value.managers = form.value.managers.filter((id) => members.includes(id));
});

watch(open, (value) => {
  if (!value) return;
  errors.value = {};
  const b = props.board;
  form.value = b ? { name: b.name, description: b.description, color: b.color, members: [...b.members],
                     managers: [...(b.managers ?? [])], labels: b.labels.map((l) => ({ ...l })) } : blank();
});

function addLabel() {
  form.value.labels.push({ id: "", name: "", color: COLOR_NAMES[form.value.labels.length % COLOR_NAMES.length] as BoardColor });
}

async function save() {
  errors.value = {};
  if (!form.value.name.trim()) {
    errors.value = { name: "Dê um nome ao quadro." };
    return;
  }
  saving.value = true;
  try {
    const body: Partial<Form> = { ...form.value, name: form.value.name.trim() };
    if (!isOwner.value) {  // gestor não mexe em quem participa (o servidor recusaria)
      delete body.members;
      delete body.managers;
    }
    const saved = props.board ? await boardsApi.update(props.board.id, body) : await boardsApi.create(body);
    notify.success(props.board ? "Quadro salvo" : "Quadro criado", saved.name);
    emit("saved", saved);
    open.value = false;
  } catch (error) {
    const apiError = toApiError(error);
    errors.value = apiError.fields;
    if (!Object.keys(apiError.fields).length) notify.error(error, "Não foi possível salvar o quadro");
  } finally {
    saving.value = false;
  }
}

async function archive() {
  const b = props.board!;
  try {
    const saved = await boardsApi.update(b.id, { is_archived: !b.is_archived });
    notify.success(saved.is_archived ? "Quadro arquivado" : "Quadro reaberto", saved.name);
    emit("saved", saved);
    open.value = false;
  } catch (error) {
    notify.error(error);
  }
}

function remove() {
  const b = props.board!;
  confirm.require({
    header: "Excluir quadro", message: `Excluir "${b.name}" com todas as colunas e tarefas? Some para todos os membros.`,
    acceptProps: { label: "Excluir", severity: "danger" }, rejectProps: { label: "Cancelar", text: true },
    accept: async () => {
      try {
        await boardsApi.remove(b.id);
        notify.success("Quadro excluído", b.name);
        open.value = false;
        emit("removed");
      } catch (error) {
        notify.error(error);
      }
    },
  });
}
</script>

<template>
  <Dialog v-model:visible="open" modal :header="editing ? 'Ajustar quadro' : 'Novo quadro'" :style="{ width: '560px' }"
          :breakpoints="{ '640px': '96vw' }" :draggable="false">
    <form class="bs" novalidate @submit.prevent="save">
      <label class="bs__field">
        <span>Nome</span>
        <InputText v-model="form.name" placeholder="Ex.: Lançamento da coleção, Reforma da loja" :invalid="!!errors.name" autofocus
                   maxlength="120" fluid />
        <small v-if="errors.name" class="bs__err">{{ errors.name }}</small>
      </label>
      <label class="bs__field">
        <span>Descrição</span>
        <Textarea v-model="form.description" rows="2" auto-resize placeholder="Para que serve o quadro (opcional)" fluid />
      </label>
      <div class="bs__field">
        <span>Cor</span>
        <div class="bs__colors" role="radiogroup" aria-label="Cor do quadro">
          <button v-for="c in COLOR_NAMES" :key="c" type="button" class="bs__swatch" role="radio" :aria-checked="form.color === c"
                  :aria-label="COLOR_LABELS[c]" :title="COLOR_LABELS[c]" :style="{ background: colorOf(c) }"
                  :class="{ 'bs__swatch--on': form.color === c }" @click="form.color = c as BoardColor">
            <i v-if="form.color === c" class="pi pi-check" />
          </button>
        </div>
      </div>
      <div class="bs__field">
        <span>Membros</span>
        <PeoplePicker v-model="form.members" :locked="owner ? [owner] : []" :invalid="!!errors.members" :disabled="!isOwner"
                      placeholder="Quem participa do quadro" />
        <small v-if="errors.members" class="bs__err">{{ errors.members }}</small>
        <small v-else class="bs__hint">Só os membros veem o quadro e trabalham nos cartões.
          {{ editing ? (isOwner ? "" : `Só ${board?.owner_name ?? "o dono"} (dono) muda quem participa.`) : "Você entra como dono." }}</small>
      </div>
      <div class="bs__field">
        <span>Podem gerenciar</span>
        <PeoplePicker v-model="form.managers" :options="managerOptions" :invalid="!!errors.managers" :disabled="!isOwner"
                      placeholder="Só você (dono)" />
        <small v-if="errors.managers" class="bs__err">{{ errors.managers }}</small>
        <small v-else class="bs__hint">Gerenciar = mudar o quadro (nome, cor, etiquetas) e as colunas. Escolha entre os
          membros; os outros mexem só nos cartões.</small>
      </div>
      <div class="bs__field">
        <span>Etiquetas</span>
        <ul class="bs__labels">
          <li v-for="(label, i) in form.labels" :key="i">
            <select v-model="label.color" class="bs__labelcolor" :style="{ background: colorOf(label.color) }"
                    :aria-label="`Cor da etiqueta ${i + 1}`">
              <option v-for="c in COLOR_NAMES" :key="c" :value="c">{{ COLOR_LABELS[c] }}</option>
            </select>
            <InputText v-model="label.name" placeholder="Nome da etiqueta" maxlength="40" size="small" fluid />
            <Button icon="pi pi-times" text rounded size="small" severity="secondary" :aria-label="`Tirar a etiqueta ${i + 1}`"
                    @click="form.labels.splice(i, 1)" />
          </li>
        </ul>
        <Button label="Etiqueta" icon="pi pi-plus" text size="small" :disabled="form.labels.length >= 30" @click="addLabel" />
        <small v-if="errors.labels" class="bs__err">{{ errors.labels }}</small>
      </div>
    </form>
    <template #footer>
      <div class="bs__foot">
        <template v-if="board?.is_owner">
          <Button icon="pi pi-trash" text severity="danger" aria-label="Excluir quadro" title="Excluir quadro" @click="remove" />
          <Button :label="board.is_archived ? 'Reabrir' : 'Arquivar'" :icon="board.is_archived ? 'pi pi-replay' : 'pi pi-inbox'"
                  text severity="secondary" @click="archive" />
        </template>
        <span class="bs__grow" />
        <Button label="Cancelar" text severity="secondary" @click="open = false" />
        <Button :label="editing ? 'Salvar' : 'Criar quadro'" icon="pi pi-check" :loading="saving" @click="save" />
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.bs { display: flex; flex-direction: column; gap: 14px; }
.bs__field { display: flex; flex-direction: column; gap: 6px; }
.bs__field > span { font-size: 13px; font-weight: 600; color: var(--text-strong); }
.bs__err { color: var(--danger-text); font-size: 12.5px; }
.bs__hint { color: var(--text-muted); font-size: 12.5px; }
.bs__colors { display: flex; gap: 8px; flex-wrap: wrap; }
.bs__swatch { width: 30px; height: 30px; border-radius: 8px; border: 2px solid transparent; cursor: pointer; color: #fff;
              display: grid; place-items: center; }
.bs__swatch--on { border-color: var(--text-strong); }
.bs__labels { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.bs__labels li { display: grid; grid-template-columns: 110px 1fr auto; gap: 6px; align-items: center; }
.bs__labelcolor { height: 32px; border-radius: 6px; border: 0; color: #fff; font-weight: 600; padding: 0 6px; cursor: pointer; }
.bs__labelcolor option { color: var(--text-strong); background: var(--surface-card); }
.bs__foot { display: flex; align-items: center; gap: 6px; width: 100%; }
.bs__grow { flex: 1; }
</style>
