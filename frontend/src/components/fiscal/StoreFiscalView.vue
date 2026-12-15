<script setup lang="ts">
/**
 * Aba "Nota fiscal" da filial: tudo que a emissão de NFC-e/NF-e precisa, no cadastro da filial.
 *
 * Grava nos dados fiscais vinculados (o emitente, um por CNPJ; cria pelo CNPJ da filial se faltar).
 * Os dois PDVs usam o mesmo cadastro:
 * - PDV web: o servidor manda emitente + certificado A1 + CSC, cifrados, ao comunicador em nuvem (Docker);
 * - PDV desktop: baixa o kit (emitente, ambiente, séries, perfis — sem segredo) e grava no Comunicador
 *   Fiscal do caixa só o CNPJ + certificado + CSC, uma vez ("Gravar certificado no comunicador").
 */
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Password from "primevue/password";
import Select from "primevue/select";
import SelectButton from "primevue/selectbutton";
import Skeleton from "primevue/skeleton";
import ToggleSwitch from "primevue/toggleswitch";
import { computed, onMounted, ref } from "vue";

import { storeFiscalApi, type StoreFiscal } from "@/api/fiscal";
import { useNotify } from "@/composables/useNotify";
import { crt, environment } from "@/resources/fiscal";
import { date } from "@/utils/format";

const props = defineProps<{ id: string; values: Record<string, unknown> }>();
const notify = useNotify();

const state = ref<StoreFiscal | null>(null);
const failed = ref("");
const saving = ref(false);
const form = ref({ environment: "2", crt: "1", local_fiscal_enabled: false, local_fiscal_contingency: false,
                   csc_id: "", csc_token: "", mei_consumer_without_invoice: false });
const file = ref<File | null>(null);
const password = ref("");
const sending = ref(false);

function fill(data: StoreFiscal) {
  state.value = data;
  const c = data.config;
  if (c) {
    form.value = { environment: c.environment, crt: c.crt, local_fiscal_enabled: c.local_fiscal_enabled,
                   local_fiscal_contingency: c.local_fiscal_contingency, csc_id: c.csc_id, csc_token: "",
                   mei_consumer_without_invoice: c.mei_consumer_without_invoice };
  }
}

async function load() {
  try {
    fill(await storeFiscalApi.get(props.id));
  } catch (error) {
    failed.value = error instanceof Error ? error.message : "Não foi possível carregar.";
  }
}
onMounted(load);

const config = computed(() => state.value?.config ?? null);
const checks = computed(() => state.value?.checks ?? []);
const pending = computed(() => checks.value.filter((c) => !c.ok && c.scope !== "cloud").length);
const certWarn = computed(() => (config.value?.certificate_days ?? 999) < 30);
/** Pendências primeiro; o que já está certo vem depois e fica recolhido. */
const missing = computed(() => checks.value.filter((c) => !c.ok));
const done = computed(() => checks.value.filter((c) => c.ok));
const showDone = ref(false);
const others = computed(() => (config.value?.stores ?? []).filter((s) => s !== props.values.name));

async function save() {
  saving.value = true;
  try {
    fill(await storeFiscalApi.save(props.id, { ...form.value }));
    notify.success(config.value ? "Nota fiscal da filial salva" : "Dados fiscais criados");
  } catch (error) {
    notify.error(error, "Não salvou");
  } finally {
    saving.value = false;
  }
}

function pick(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null;
}
async function sendCertificate() {
  if (!file.value) return;
  sending.value = true;
  try {
    fill(await storeFiscalApi.certificate(props.id, file.value, password.value));
    file.value = null;
    password.value = "";
    notify.success("Certificado guardado");
  } catch (error) {
    notify.error(error, "Certificado não aceito");
  } finally {
    sending.value = false;
  }
}
</script>

<template>
  <div class="sf">
    <p v-if="failed" class="sf__error">{{ failed }}</p>
    <div v-else-if="!state" class="sf__stack"><Skeleton v-for="i in 5" :key="i" height="2.4rem" /></div>
    <div v-else class="sf__layout">
      <!-- Coluna principal: o que se preenche -->
      <div class="sf__main">
        <section class="sf__card">
          <header class="sf__head">
            <span class="sf__icon"><i class="pi pi-send" /></span>
            <div><h3>Emissão</h3><p>Vale para toda nota desta filial, no PDV web e no desktop.</p></div>
          </header>

          <div class="sf__row">
            <div class="sf__field sf__span3"><span>Ambiente</span>
              <SelectButton v-model="form.environment" :options="environment.options" option-label="label"
                            option-value="value" :allow-empty="false" /></div>
            <label class="sf__field sf__span3"><span>Regime tributário</span>
              <Select v-model="form.crt" :options="crt.options" option-label="label" option-value="value" fluid /></label>
          </div>

          <div class="sf__switches">
            <label class="sf__switch"><ToggleSwitch v-model="form.local_fiscal_enabled" />
              <span><strong>Emitir nota no PDV</strong><small>NFC-e/NF-e pelo Comunicador Fiscal (ACBr).</small></span></label>
            <label class="sf__switch" :class="{ off: !form.local_fiscal_enabled }">
              <ToggleSwitch v-model="form.local_fiscal_contingency" :disabled="!form.local_fiscal_enabled" />
              <span><strong>Contingência offline</strong>
                <small>Sem SEFAZ, o PDV desktop emite em contingência e transmite depois.</small></span></label>
            <!-- MEI, a partir de 1º/01/2027 (Resolução CGSN 195/2026, facultativo): a DASN-Simei vale como documento
                 fiscal na venda a pessoa física sem CNPJ. -->
            <label v-if="form.crt === '4'" class="sf__switch"><ToggleSwitch v-model="form.mei_consumer_without_invoice" />
              <span><strong>Pessoa física sem nota automática (DASN-Simei)</strong>
                <small>A partir de 2027: venda a consumidor sem CNPJ não emite sozinha. Para CNPJ, ou se o cliente pedir,
                  a nota sai.</small></span></label>
          </div>

          <h4 class="sf__sub">CSC da NFC-e <small>Gerado no portal da SEFAZ do seu estado.</small></h4>
          <div class="sf__row">
            <label class="sf__field sf__span2"><span>ID do CSC</span>
              <InputText v-model="form.csc_id" maxlength="6" inputmode="numeric" placeholder="000001" fluid /></label>
            <label class="sf__field sf__span4"><span>CSC (código)</span>
              <Password v-model="form.csc_token" :feedback="false" toggle-mask fluid
                        :placeholder="config?.has_csc_token ? 'Guardado — em branco mantém' : 'Código do portal da SEFAZ'" /></label>
          </div>

          <footer class="sf__foot">
            <small v-if="!config">Salvar cria os dados fiscais com o CNPJ, a razão social, a IE e o endereço da filial.</small>
            <Button :label="config ? 'Salvar' : 'Criar dados fiscais e salvar'" icon="pi pi-check" :loading="saving"
                    @click="save" />
          </footer>
        </section>

        <section class="sf__card">
          <header class="sf__head">
            <span class="sf__icon"><i class="pi pi-shield" /></span>
            <div><h3>Certificado digital A1</h3>
              <p>Fica guardado no servidor. No PDV desktop, grave-o no Comunicador Fiscal do caixa.</p></div>
          </header>

          <div v-if="config?.has_certificate" class="sf__cert" :class="{ warn: certWarn }">
            <i :class="certWarn ? 'pi pi-exclamation-triangle' : 'pi pi-verified'" />
            <div><strong>{{ config.certificate_name || "Certificado A1" }}</strong>
              <small>CNPJ {{ config.certificate_cnpj || "—" }} · válido até {{ date(config.certificate_valid_until) }}
                <template v-if="config.certificate_days !== null">
                  ({{ config.certificate_days < 0 ? "vencido" : `${config.certificate_days} dias` }})</template></small></div>
          </div>

          <div class="sf__row sf__row--end">
            <label class="sf__drop sf__span3" :class="{ chosen: file }">
              <input type="file" accept=".pfx,.p12" @change="pick">
              <i :class="file ? 'pi pi-file' : 'pi pi-upload'" />
              <span>{{ file ? file.name : config?.has_certificate ? "Escolha o novo .pfx" : "Escolha o arquivo .pfx" }}</span>
            </label>
            <label class="sf__field sf__span2"><span>Senha do certificado</span>
              <Password v-model="password" :feedback="false" toggle-mask fluid @keydown.enter="sendCertificate" /></label>
            <Button class="sf__span1" :label="config?.has_certificate ? 'Trocar' : 'Enviar'" icon="pi pi-upload"
                    severity="secondary" :loading="sending" :disabled="!file" @click="sendCertificate" />
          </div>
        </section>

        <details class="sf__card sf__help">
          <summary><i class="pi pi-question-circle" /> Como os PDVs usam estes dados</summary>
          <div class="sf__flow">
            <div><h4><i class="pi pi-globe" /> PDV web</h4>
              <p>Monta a nota e manda ao servidor. O servidor junta emitente, certificado e CSC e envia, cifrado, ao
                Comunicador Fiscal em nuvem. Nada sensível passa pelo navegador.</p></div>
            <div><h4><i class="pi pi-desktop" /> PDV desktop</h4>
              <p>Baixa o <strong>kit fiscal</strong> (emitente, UF, ambiente, séries, perfis — sem segredo). No
                Comunicador Fiscal do caixa ficam só <strong>CNPJ, certificado e CSC</strong>: em Configurações → Nota
                fiscal → <em>Gravar certificado no comunicador</em> (uma vez, e de novo ao trocar o certificado ou o
                CSC). Emite mesmo sem internet; mudou ambiente, endereço ou série, ele baixa o kit de novo ao abrir.</p></div>
          </div>
        </details>
      </div>

      <!-- Coluna lateral: a situação -->
      <aside class="sf__side">
        <div class="sf__status" :class="state.ready ? 'is-ok' : 'is-pending'">
          <i :class="state.ready ? 'pi pi-check-circle' : 'pi pi-exclamation-triangle'" />
          <strong>{{ state.ready ? "Pronta para emitir" : `Falta${pending > 1 ? "m" : ""} ${pending} ${pending > 1 ? "itens" : "item"}` }}</strong>
        </div>

        <dl v-if="config" class="sf__facts">
          <div><dt>Emitente</dt><dd>{{ config.legal_name || "—" }}</dd></div>
          <div><dt>CNPJ</dt><dd>{{ config.cnpj || "—" }}</dd></div>
          <div><dt>UF</dt><dd>{{ config.state || "—" }}</dd></div>
          <div><dt>Ambiente</dt><dd>{{ config.environment === "1" ? "Produção" : "Homologação" }}</dd></div>
          <div v-if="others.length"><dt>Também usado por</dt><dd>{{ others.join(", ") }}</dd></div>
        </dl>
        <p v-else class="sf__muted">A filial ainda não tem dados fiscais.</p>
        <RouterLink v-if="config" :to="`/cadastros/dados-fiscais/${config.id}`" class="sf__link">
          Dados fiscais completos <i class="pi pi-arrow-right" />
        </RouterLink>

        <ul v-if="missing.length" class="sf__checks">
          <li v-for="c in missing" :key="c.key" :class="{ cloud: c.scope === 'cloud' }">
            <i :class="c.scope === 'cloud' ? 'pi pi-info-circle' : 'pi pi-times-circle'" />
            <span><strong>{{ c.label }}</strong><small v-if="c.message">{{ c.message }}</small></span>
          </li>
        </ul>
        <button v-if="done.length" type="button" class="sf__toggle-done" @click="showDone = !showDone">
          <i :class="showDone ? 'pi pi-chevron-up' : 'pi pi-chevron-down'" />
          {{ done.length }} {{ done.length > 1 ? "itens conferidos" : "item conferido" }}
        </button>
        <ul v-if="showDone" class="sf__checks">
          <li v-for="c in done" :key="c.key" class="ok">
            <i class="pi pi-check-circle" /><span><strong>{{ c.label }}</strong></span>
          </li>
        </ul>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.sf__stack { display: flex; flex-direction: column; gap: 8px; }
.sf__error { color: var(--danger-text); }
.sf__layout { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 16px; align-items: start; }
@media (max-width: 1100px) { .sf__layout { grid-template-columns: minmax(0, 1fr); } .sf__side { order: -1; position: static; } }
.sf__main { display: flex; flex-direction: column; gap: 16px; min-width: 0; }

.sf__card { border: 1px solid var(--border); border-radius: 12px; padding: 18px; background: var(--surface-card);
            display: flex; flex-direction: column; gap: 16px; }
.sf__head { display: flex; gap: 12px; align-items: center; }
.sf__icon { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 10px; flex: none;
            background: var(--brand-subtle, var(--surface-hover)); color: var(--brand); }
.sf__head h3 { margin: 0; font-size: 15px; }
.sf__head p { margin: 2px 0 0; font-size: 13px; color: var(--text-muted); }

.sf__row { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 12px; }
.sf__row--end { align-items: end; }
.sf__span1 { grid-column: span 1; }
.sf__span2 { grid-column: span 2; }
.sf__span3 { grid-column: span 3; }
.sf__span4 { grid-column: span 4; }
@media (max-width: 700px) { .sf__row > * { grid-column: 1 / -1; } }
.sf__field { display: flex; flex-direction: column; gap: 6px; font-size: 13px; font-weight: 600; min-width: 0; }

.sf__switches { display: flex; flex-direction: column; border: 1px solid var(--border-subtle); border-radius: 10px; }
.sf__switch { display: flex; gap: 12px; align-items: center; padding: 12px 14px; cursor: pointer; }
.sf__switch + .sf__switch { border-top: 1px solid var(--border-subtle); }
.sf__switch.off { opacity: .6; }
.sf__switch span { display: flex; flex-direction: column; gap: 2px; font-size: 13px; }
.sf__switch small { color: var(--text-muted); font-weight: 400; }

.sf__sub { margin: 4px 0 -4px; font-size: 13px; display: flex; gap: 8px; align-items: baseline; }
.sf__sub small { font-weight: 400; color: var(--text-muted); }

.sf__foot { display: flex; gap: 12px; align-items: center; justify-content: flex-end; padding-top: 14px;
            border-top: 1px solid var(--border-subtle); }
.sf__foot small { color: var(--text-muted); margin-right: auto; }

.sf__cert { display: flex; gap: 12px; align-items: center; padding: 12px 14px; border-radius: 10px; background: var(--success-subtle); }
.sf__cert > i { font-size: 20px; color: var(--success-text); }
.sf__cert.warn { background: var(--warning-subtle); }
.sf__cert.warn > i { color: var(--warning-text); }
.sf__cert div { display: flex; flex-direction: column; gap: 2px; }
.sf__cert small { color: var(--text-muted); }
.sf__drop { display: flex; gap: 8px; align-items: center; justify-content: center; min-height: 40px; padding: 8px 12px;
            border: 1px dashed var(--border); border-radius: 8px; cursor: pointer; font-size: 13px; min-width: 0; }
.sf__drop span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sf__drop:hover, .sf__drop.chosen { border-color: var(--brand); color: var(--brand); }
.sf__drop input { display: none; }

.sf__help { gap: 0; }
.sf__help summary { cursor: pointer; font-size: 14px; font-weight: 600; display: flex; gap: 8px; align-items: center; }
.sf__help[open] summary { margin-bottom: 14px; }
.sf__flow { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; }
.sf__flow h4 { margin: 0 0 4px; font-size: 14px; display: flex; gap: 6px; align-items: center; }
.sf__flow p { margin: 0; font-size: 13px; color: var(--text-muted); line-height: 1.5; }

.sf__side { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 12px; padding: 16px;
            border: 1px solid var(--border); border-radius: 12px; background: var(--surface-card); }
.sf__status { display: flex; gap: 10px; align-items: center; padding: 10px 12px; border-radius: 10px; font-size: 14px; }
.sf__status > i { font-size: 20px; }
.sf__status.is-ok { background: var(--success-subtle); color: var(--success-text); }
.sf__status.is-pending { background: var(--warning-subtle); color: var(--warning-text); }
.sf__facts { margin: 0; display: flex; flex-direction: column; gap: 8px; font-size: 13px; }
.sf__facts div { display: flex; justify-content: space-between; gap: 12px; }
.sf__facts dt { color: var(--text-muted); }
.sf__facts dd { margin: 0; font-weight: 600; text-align: right; min-width: 0; overflow-wrap: anywhere; }
.sf__muted { margin: 0; font-size: 13px; color: var(--text-muted); }
.sf__link { font-size: 13px; font-weight: 600; }
.sf__checks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.sf__checks li { display: flex; gap: 8px; align-items: flex-start; font-size: 13px; }
.sf__checks li > i { margin-top: 2px; color: var(--danger-text); }
.sf__checks li.ok > i { color: var(--success-text); }
.sf__checks li.cloud > i { color: var(--info-text); }
.sf__checks span { display: flex; flex-direction: column; gap: 1px; }
.sf__checks small { color: var(--text-muted); }
.sf__toggle-done { all: unset; cursor: pointer; font-size: 13px; color: var(--text-muted); display: flex; gap: 6px; align-items: center; }
.sf__toggle-done:hover { color: var(--text); }
</style>
