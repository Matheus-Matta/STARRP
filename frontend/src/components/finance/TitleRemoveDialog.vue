<script setup lang="ts">
/**
 * Exclui o título JÁ cancelado. Pede sempre usuário e senha de quem pode excluir no financeiro
 * (pode ser você mesmo, digitando a sua) e o motivo, que fica na auditoria. A senha do caixa não vale aqui.
 */
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Password from "primevue/password";
import Textarea from "primevue/textarea";
import { ref } from "vue";
import { useRouter } from "vue-router";

import { financeApi } from "@/api/operations";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";
import { useSession } from "@/stores/session";

const props = defineProps<{ ctx: FormActionContext }>();
const emit = defineEmits<{ done: []; close: [] }>();
const notify = useNotify();
const router = useRouter();
const session = useSession();

const username = ref(session.me?.username ?? "");
const password = ref("");
const reason = ref("");
const saving = ref(false);

async function remove() {
  if (!username.value.trim() || !password.value || !reason.value.trim()) return;
  saving.value = true;
  try {
    await financeApi.removeTitle(props.ctx.id, { reason: reason.value.trim(),
                                                 approval: { username: username.value.trim(), password: password.value } });
    notify.success("Título excluído");
    emit("close");
    await router.replace(`/cadastros/${props.ctx.values.kind === "receivable" ? "contas-a-receber" : "contas-a-pagar"}`);
  } catch (error) {
    password.value = "";
    notify.error(error, "Não foi possível excluir");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <form class="form" @submit.prevent="remove">
    <p class="muted">
      O título <strong>{{ ctx.values.description }}</strong> e as parcelas dele saem das listas e dos relatórios.
      A exclusão fica registrada no histórico com quem pediu, quem autorizou e o motivo.
    </p>
    <div class="field"><label>Motivo<span class="req">*</span></label>
      <Textarea v-model="reason" rows="2" auto-resize maxlength="500" placeholder="Ex.: lançado em dobro" fluid /></div>
    <div class="grid">
      <div class="field"><label>Usuário de quem autoriza<span class="req">*</span></label>
        <InputText v-model="username" autocomplete="off" fluid /></div>
      <div class="field"><label>Senha<span class="req">*</span></label>
        <Password v-model="password" :feedback="false" toggle-mask autocomplete="off" fluid /></div>
    </div>
    <p class="muted hint">Quem autoriza precisa ter a permissão de excluir no financeiro.</p>
    <div class="actions">
      <Button label="Voltar" severity="secondary" text @click="emit('close')" />
      <Button type="submit" label="Excluir título" icon="pi pi-trash" severity="danger" :loading="saving"
              :disabled="!username.trim() || !password || !reason.trim()" />
    </div>
  </form>
</template>

<style scoped>
.form { display: flex; flex-direction: column; gap: 0.75rem; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.75rem; }
.field { display: flex; flex-direction: column; gap: 0.3rem; }
.hint { margin: 0; font-size: 12px; }
.actions { display: flex; justify-content: flex-end; gap: 0.5rem; }
@media (max-width: 560px) { .grid { grid-template-columns: 1fr; } }
</style>
