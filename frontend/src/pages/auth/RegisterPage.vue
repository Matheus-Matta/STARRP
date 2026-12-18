<script setup lang="ts">
/**
 * Criar conta pelo site: dados da empresa e do administrador. A conta nasce no teste grátis de 7 dias com tudo
 * liberado; depois do prazo, sem plano, o acesso é bloqueado. Ao criar, já entra.
 */
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Message from "primevue/message";
import Password from "primevue/password";
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { authApi } from "@/api/auth";
import { toApiError } from "@/api/errors";
import { useTheme } from "@/composables/useTheme";
import { useSession } from "@/stores/session";
import { signupTrackingActive, startSignupTracking, trackSignUp } from "@/utils/signupTracking";

const session = useSession();
const router = useRouter();
const route = useRoute();
const theme = useTheme();
const form = reactive({ company: "", document: "", phone: "", name: "", email: "", password: "", website: "" });
const confirm = ref("");
const error = ref("");
const fields = ref<Record<string, string>>({});
const loading = ref(false);

const mismatch = computed(() => Boolean(confirm.value) && confirm.value !== form.password);
const ready = computed(() => form.company.trim().length >= 2 && form.name.trim().length >= 2 && form.email.includes("@")
  && form.password.length >= 8 && confirm.value === form.password);

async function submit() {
  if (!ready.value) return;
  error.value = "";
  fields.value = {};
  loading.value = true;
  try {
    // Sem usuário: o servidor cria um a partir do e-mail, e a pessoa entra pelo e-mail.
    await authApi.register({ ...form, email: form.email.trim() });
    // A conta existe: conta a conversão mesmo que o login a seguir falhe.
    const sent = trackSignUp(typeof route.query.plano === "string" ? route.query.plano : "");
    const me = await session.login(form.email.trim(), form.password);
    const next = me ? "/" : "/login";
    if (signupTrackingActive()) {
      // Recarga completa: o Google tag (e a CSP que o permite) fica só no documento /cadastro.
      await sent;
      window.location.replace(next);
      return;
    }
    router.replace(next);
  } catch (e) {
    const apiError = toApiError(e);
    fields.value = apiError.fields;
    error.value = apiError.status === 429 ? "Muitos cadastros deste endereço. Tente de novo mais tarde." : apiError.message;
  } finally {
    loading.value = false;
  }
}

onMounted(() => startSignupTracking());
</script>

<template>
  <div class="register">
    <aside class="brand">
      <img src="/brand/logo-white.png" alt="Starrp" class="brand__logo" height="38" />
      <div class="brand__copy">
        <span class="badge"><i class="pi pi-gift" /> 7 dias grátis</span>
        <h1>Teste tudo, sem cartão.</h1>
        <p>PDV, estoque, financeiro, fiscal, ordens de serviço e a Cosmos liberados por 7 dias. Depois, escolha um plano para
          continuar.</p>
      </div>
      <small class="brand__foot">© {{ new Date().getFullYear() }} Starrp</small>
    </aside>

    <main class="form-side">
      <button type="button" class="theme" :title="theme.resolved.value === 'dark' ? 'Tema claro' : 'Tema escuro'" @click="theme.toggle">
        <i :class="theme.resolved.value === 'dark' ? 'pi pi-sun' : 'pi pi-moon'" />
      </button>
      <form class="box" @submit.prevent="submit">
        <h2>Criar conta</h2>
        <p class="muted">Leva um minuto. Você entra como administrador e convida a equipe depois.</p>
        <Message v-if="error" severity="error" :closable="false" icon="pi pi-exclamation-circle">{{ error }}</Message>

        <fieldset>
          <legend>Empresa</legend>
          <label class="field"><span>Nome da empresa</span>
            <InputText v-model="form.company" maxlength="150" autocomplete="organization" :invalid="!!fields.company" fluid />
            <small v-if="fields.company" class="err">{{ fields.company }}</small></label>
          <div class="row">
            <label class="field"><span>CPF ou CNPJ <small>(opcional)</small></span>
              <InputText v-model="form.document" maxlength="18" inputmode="numeric" :invalid="!!fields.document" fluid />
              <small v-if="fields.document" class="err">{{ fields.document }}</small></label>
            <label class="field"><span>Telefone <small>(opcional)</small></span>
              <InputText v-model="form.phone" maxlength="20" inputmode="tel" autocomplete="tel" fluid /></label>
          </div>
        </fieldset>

        <fieldset>
          <legend>Seu acesso</legend>
          <div class="row">
            <label class="field"><span>Seu nome</span>
              <InputText v-model="form.name" maxlength="150" autocomplete="name" :invalid="!!fields.name" fluid /></label>
            <label class="field"><span>E-mail</span>
              <InputText v-model="form.email" type="email" maxlength="254" autocomplete="username" :invalid="!!fields.email" fluid />
              <small :class="fields.email ? 'err' : 'hint'">{{ fields.email || "Você entra com este e-mail." }}</small></label>
          </div>
          <div class="row">
            <label class="field"><span>Senha</span>
              <Password v-model="form.password" :feedback="false" toggle-mask fluid :invalid="!!fields.password"
                        :input-props="{ autocomplete: 'new-password' }" />
              <small :class="fields.password ? 'err' : 'hint'">{{ fields.password || "No mínimo 8 caracteres." }}</small></label>
            <label class="field"><span>Repita a senha</span>
              <Password v-model="confirm" :feedback="false" toggle-mask fluid :invalid="mismatch"
                        :input-props="{ autocomplete: 'new-password' }" />
              <small v-if="mismatch" class="err">As senhas não conferem.</small></label>
          </div>
        </fieldset>
        <!-- Isca para robôs: a pessoa não vê nem preenche. -->
        <input v-model="form.website" class="trap" tabindex="-1" autocomplete="off" aria-hidden="true" name="website" />

        <Button type="submit" label="Criar conta e começar" icon="pi pi-arrow-right" icon-pos="right" :loading="loading"
                :disabled="!ready" size="large" fluid />
        <p class="back">Já tem conta? <RouterLink to="/login">Entrar</RouterLink></p>
      </form>
    </main>
  </div>
</template>

<style scoped>
.register { min-height: 100%; display: grid; grid-template-columns: minmax(340px, 0.9fr) minmax(460px, 1.1fr); background: var(--surface-ground); }
.brand {
  position: relative; overflow: hidden; display: flex; flex-direction: column; gap: 2rem; padding: 3rem; color: #e6fffb;
  background: radial-gradient(120% 90% at 0% 0%, var(--brand-400) 0%, var(--brand-700) 45%, var(--brand-950) 100%);
}
.brand__logo { height: 38px; width: auto; align-self: flex-start; }
.brand__copy { margin-top: auto; margin-bottom: auto; }
.badge { display: inline-flex; gap: 6px; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700;
         background: rgba(255, 255, 255, 0.14); color: #fff; }
.brand h1 { margin-top: 14px; color: #fff; font: 800 34px/1.15 var(--font-sans); letter-spacing: -0.02em; max-width: 420px; }
.brand p { margin-top: 12px; color: rgba(230, 255, 251, 0.82); font-size: 15px; max-width: 420px; line-height: 1.5; }
.brand__foot { color: rgba(230, 255, 251, 0.55); }
.form-side { position: relative; display: grid; place-items: center; padding: 2rem; }
.theme { position: absolute; top: 20px; right: 20px; width: 40px; height: 40px; border-radius: 10px; border: 1px solid var(--border); background: var(--surface-card); color: var(--text-muted); cursor: pointer; }
.box { width: min(520px, 100%); display: flex; flex-direction: column; gap: 1rem; }
.box h2 { font: 800 28px/1.1 var(--font-sans); letter-spacing: -0.02em; }
.box > p.muted { margin-top: -0.5rem; }
fieldset { border: 0; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.8rem; }
legend { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-muted); margin-bottom: 0.6rem; }
.row { display: grid; grid-template-columns: 1fr 1fr; gap: 0.8rem; align-items: start; }
.field { display: flex; flex-direction: column; gap: 0.35rem; font-size: 13px; font-weight: 600; color: var(--text-strong); min-width: 0; }
.field small { font-weight: 400; }
.field .hint { color: var(--text-subtle); }
.field .err { color: var(--danger-text, var(--p-red-500)); }
.trap { position: absolute; left: -9999px; width: 1px; height: 1px; opacity: 0; }
.back { text-align: center; font-size: 13px; color: var(--text-muted); }
.back a { color: var(--brand-600); font-weight: 600; }
@media (max-width: 900px) {
  .register { grid-template-columns: 1fr; }
  .brand { display: none; }
}
@media (max-width: 520px) { .row { grid-template-columns: 1fr; } }
</style>
