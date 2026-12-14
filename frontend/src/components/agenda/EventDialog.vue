<script setup lang="ts">
/**
 * Criar, ver e ajustar um evento da agenda. Quem foi marcado só vê (só quem criou altera ou exclui). Marcar pessoas em
 * "Avisar" manda a notificação na hora; o lembrete vai antes do início. No RH, o evento pode ser de um funcionário.
 */
import Button from "primevue/button";
import DatePicker from "primevue/datepicker";
import Dialog from "primevue/dialog";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import Textarea from "primevue/textarea";
import ToggleSwitch from "primevue/toggleswitch";
import { useConfirm } from "primevue/useconfirm";
import { computed, ref, watch } from "vue";

import { agendaApi, type CalendarEvent, EVENT_CATEGORIES, type EventCategory, REMINDERS } from "@/api/agenda";
import { toApiError } from "@/api/errors";
import PeoplePicker from "@/components/common/PeoplePicker.vue";
import RelationSelect from "@/components/resource/RelationSelect.vue";
import { useNotify } from "@/composables/useNotify";
import { useSession } from "@/stores/session";
import { localDay } from "@/utils/calendar";
import { colorOf } from "@/utils/palette";

/** `eventId`: abre esse; sem ele, evento novo no `day` (e `category`, quando vem do RH). */
const props = defineProps<{ eventId?: string | null; day?: string; category?: EventCategory }>();
const open = defineModel<boolean>("open", { default: false });
const emit = defineEmits<{ saved: [] }>();
const notify = useNotify();
const confirm = useConfirm();
const session = useSession();

type Form = { title: string; category: EventCategory; all_day: boolean; startDay: Date | null; startTime: string;
              endDay: Date | null; endTime: string; location: string; attendees: number[]; remind_minutes: number | null;
              employee: string | null; description: string };
const form = ref<Form>(blank());
const event = ref<CalendarEvent | null>(null);
const errors = ref<Record<string, string>>({});
const saving = ref(false);
const loading = ref(false);
const readOnly = computed(() => Boolean(event.value && !event.value.mine));
const canHr = computed(() => session.hasModule("hr") && session.can("hr.view"));
const toDate = (day: string) => new Date(`${day}T00:00:00`);
const dayOf = (d: Date | null) => (d ? d.toLocaleDateString("sv-SE") : "");
const timeOfIso = (value: string) => new Date(value).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

function blank(): Form {
  const day = props.day ?? new Date().toLocaleDateString("sv-SE");
  return { title: "", category: props.category ?? "appointment", all_day: false, startDay: toDate(day), startTime: "09:00",
           endDay: toDate(day), endTime: "10:00", location: "", attendees: [], remind_minutes: 30, employee: null,
           description: "" };
}

watch(open, async (value) => {
  if (!value) return;
  errors.value = {};
  event.value = null;
  form.value = blank();
  if (!props.eventId) return;
  loading.value = true;
  try {
    const e = await agendaApi.event(props.eventId);
    event.value = e;
    form.value = { title: e.title, category: e.category, all_day: e.all_day, startDay: toDate(localDay(e.start_at)),
                   startTime: timeOfIso(e.start_at), endDay: toDate(localDay(e.end_at)), endTime: timeOfIso(e.end_at),
                   location: e.location, attendees: [...e.attendees], remind_minutes: e.remind_minutes, employee: e.employee,
                   description: e.description };
  } catch (error) {
    notify.error(error, "Não foi possível abrir o evento");
    open.value = false;
  } finally {
    loading.value = false;
  }
});

/** Mudou o início: o fim acompanha (mesma duração) se ficaria antes dele. */
watch(() => [form.value.startDay, form.value.startTime], () => {
  const f = form.value;
  if (!f.startDay || !f.endDay) return;
  const start = `${dayOf(f.startDay)}T${f.startTime || "00:00"}`;
  const end = `${dayOf(f.endDay)}T${f.endTime || "00:00"}`;
  if (end < start) {
    f.endDay = f.startDay;
    const [h = 0, m = 0] = (f.startTime || "09:00").split(":").map(Number);
    f.endTime = `${String(Math.min(h + 1, 23)).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  }
});

function body(): Partial<CalendarEvent> {
  const f = form.value;
  return {
    title: f.title.trim(), category: f.category, all_day: f.all_day, location: f.location.trim(), attendees: f.attendees,
    remind_minutes: f.remind_minutes, description: f.description, employee: canHr.value ? f.employee : undefined,
    start_at: `${dayOf(f.startDay)}T${f.all_day ? "00:00" : f.startTime || "00:00"}`,
    end_at: `${dayOf(f.endDay ?? f.startDay)}T${f.all_day ? "23:59" : f.endTime || f.startTime || "00:00"}`,
  };
}

async function save() {
  errors.value = {};
  if (!form.value.title.trim()) errors.value.title = "Escreva o título do evento.";
  if (!form.value.startDay) errors.value.start_at = "Escolha o dia.";
  if (Object.keys(errors.value).length) return;
  saving.value = true;
  try {
    if (event.value) await agendaApi.update(event.value.id, body());
    else await agendaApi.create(body());
    notify.success(event.value ? "Evento salvo" : "Evento criado", form.value.attendees.length
      ? "Quem foi marcado recebeu o aviso." : undefined);
    emit("saved");
    open.value = false;
  } catch (error) {
    const apiError = toApiError(error);
    errors.value = apiError.fields;
    if (!Object.keys(apiError.fields).length) notify.error(error, "Não foi possível salvar o evento");
  } finally {
    saving.value = false;
  }
}

function remove() {
  const e = event.value;
  if (!e) return;
  confirm.require({
    header: "Excluir evento", message: `Excluir "${e.title}"? Some da agenda de todos que foram marcados.`,
    acceptProps: { label: "Excluir", severity: "danger" }, rejectProps: { label: "Cancelar", text: true },
    accept: async () => {
      try {
        await agendaApi.remove(e.id);
        notify.success("Evento excluído", e.title);
        emit("saved");
        open.value = false;
      } catch (error) {
        notify.error(error);
      }
    },
  });
}
const categoryColor = (value: string) => colorOf(EVENT_CATEGORIES.find((c) => c.value === value)?.color);
</script>

<template>
  <Dialog v-model:visible="open" modal :header="event ? (readOnly ? event.title : 'Ajustar evento') : 'Novo evento'"
          :style="{ width: '600px' }" :breakpoints="{ '680px': '97vw' }" :draggable="false">
    <p v-if="loading" class="ev__muted"><i class="pi pi-spin pi-spinner" /> Carregando…</p>
    <form v-else class="ev" novalidate @submit.prevent="save">
      <p v-if="readOnly" class="ev__note"><i class="pi pi-info-circle" /> Evento de <b>{{ event?.owner_name }}</b>: você foi marcado.
        Só quem criou altera.</p>
      <label class="ev__field">
        <span>Título</span>
        <InputText v-model="form.title" :disabled="readOnly" maxlength="200" :invalid="!!errors.title" fluid autofocus
                   placeholder="Ex.: Reunião de metas, Exame periódico da Carla, Inventário" />
        <small v-if="errors.title" class="ev__err">{{ errors.title }}</small>
      </label>
      <div class="ev__row">
        <label class="ev__field">
          <span>Tipo</span>
          <Select v-model="form.category" :options="EVENT_CATEGORIES" option-label="label" option-value="value" :disabled="readOnly" fluid>
            <template #value="{ value }">
              <span class="ev__cat"><i class="ev__dot" :style="{ background: categoryColor(value) }" />
                {{ EVENT_CATEGORIES.find((c) => c.value === value)?.label }}</span>
            </template>
            <template #option="{ option }">
              <span class="ev__cat"><i class="ev__dot" :style="{ background: colorOf(option.color) }" />{{ option.label }}</span>
            </template>
          </Select>
        </label>
        <label class="ev__field ev__switch">
          <span>Dia inteiro</span>
          <ToggleSwitch v-model="form.all_day" :disabled="readOnly" />
        </label>
      </div>
      <div class="ev__row">
        <label class="ev__field">
          <span>Início</span>
          <div class="ev__when">
            <DatePicker v-model="form.startDay" date-format="dd/mm/yy" show-icon :disabled="readOnly" :invalid="!!errors.start_at" fluid />
            <InputText v-if="!form.all_day" v-model="form.startTime" type="time" :disabled="readOnly" aria-label="Hora de início" />
          </div>
          <small v-if="errors.start_at" class="ev__err">{{ errors.start_at }}</small>
        </label>
        <label class="ev__field">
          <span>Fim</span>
          <div class="ev__when">
            <DatePicker v-model="form.endDay" date-format="dd/mm/yy" show-icon :disabled="readOnly" :invalid="!!errors.end_at" fluid />
            <InputText v-if="!form.all_day" v-model="form.endTime" type="time" :disabled="readOnly" aria-label="Hora do fim" />
          </div>
          <small v-if="errors.end_at" class="ev__err">{{ errors.end_at }}</small>
        </label>
      </div>
      <div class="ev__field">
        <span>Avisar</span>
        <PeoplePicker v-model="form.attendees" :disabled="readOnly" :invalid="!!errors.attendees"
                      placeholder="Quem deve ser avisado (e vê o evento)" />
        <small v-if="errors.attendees" class="ev__err">{{ errors.attendees }}</small>
        <small v-else class="ev__hint">Só você e quem for marcado aqui veem o evento. Eles recebem uma notificação agora.</small>
      </div>
      <div class="ev__row">
        <label class="ev__field">
          <span>Lembrete</span>
          <Select v-model="form.remind_minutes" :options="REMINDERS" option-label="label" option-value="value" :disabled="readOnly"
                  :invalid="!!errors.remind_minutes" fluid />
        </label>
        <label class="ev__field">
          <span>Local</span>
          <InputText v-model="form.location" :disabled="readOnly" maxlength="200" placeholder="Sala, endereço ou link" fluid />
        </label>
      </div>
      <div v-if="canHr" class="ev__field">
        <span>Funcionário (RH)</span>
        <RelationSelect v-model="form.employee" :relation="{ endpoint: '/hr/employees/', params: { status__in: 'active,vacation,leave' } }"
                        :disabled="readOnly" :invalid="!!errors.employee" placeholder="Opcional: de quem é o evento" />
        <small v-if="errors.employee" class="ev__err">{{ errors.employee }}</small>
      </div>
      <label class="ev__field">
        <span>Descrição</span>
        <Textarea v-model="form.description" :disabled="readOnly" rows="3" auto-resize fluid placeholder="Pauta, o que levar…" />
      </label>
      <p v-if="event && readOnly && event.attendee_list.length" class="ev__muted">
        Marcados: {{ event.attendee_list.map((p) => p.name).join(", ") }}</p>
    </form>
    <template #footer>
      <div class="ev__foot">
        <Button v-if="event && !readOnly" icon="pi pi-trash" text severity="danger" aria-label="Excluir evento" title="Excluir evento"
                @click="remove" />
        <span class="ev__grow" />
        <Button :label="readOnly ? 'Fechar' : 'Cancelar'" text severity="secondary" @click="open = false" />
        <Button v-if="!readOnly" :label="event ? 'Salvar' : 'Criar evento'" icon="pi pi-check" :loading="saving" @click="save" />
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.ev { display: flex; flex-direction: column; gap: 12px; }
.ev__row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.ev__field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.ev__field > span { font-size: 13px; font-weight: 600; color: var(--text-strong); }
.ev__switch { justify-content: flex-start; }
.ev__when { display: grid; grid-template-columns: 1fr 110px; gap: 6px; }
.ev__when:has(> :only-child) { grid-template-columns: 1fr; }
.ev__cat { display: inline-flex; align-items: center; gap: 8px; }
.ev__dot { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.ev__err { color: var(--danger-text); font-size: 12.5px; }
.ev__hint, .ev__muted { color: var(--text-muted); font-size: 12.5px; margin: 0; }
.ev__note { margin: 0; padding: 8px 12px; border-radius: 10px; background: var(--surface-hover); font-size: 13px; }
.ev__foot { display: flex; align-items: center; gap: 6px; width: 100%; }
.ev__grow { flex: 1; }
@media (max-width: 560px) { .ev__row { grid-template-columns: 1fr; } }
</style>
