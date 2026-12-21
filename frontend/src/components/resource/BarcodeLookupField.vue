<script setup lang="ts">
/**
 * Cadastro pelo código de barras: lê (ou digita) o EAN e o servidor procura o produto. Já existe na conta: mostra o
 * link para ele. Achou fora: preenche nome, marca, NCM e foto, sem apagar o que a pessoa já digitou. Não achou: só
 * guarda o código na variante. Não é dado do produto (não vai no salvar).
 */
import Button from "primevue/button";
import InputText from "primevue/inputtext";
import { ref } from "vue";

import { http } from "@/api/http";
import { resourceApi, type Row } from "@/api/resource";
import { useNotify } from "@/composables/useNotify";
import { withBarcode } from "@/utils/productLookup";

type Found = { source: string; name: string; brand: string; ncm: string; image_url: string };
type Lookup = { code: string; existing: { id: string; name: string } | null; found: Found | null };
type Photo = { id: string; url: string; alt_text: string; width: number; height: number };

const props = defineProps<{ context?: Record<string, unknown>; disabled?: boolean }>();
const emit = defineEmits<{ patch: [values: Record<string, unknown>] }>();
const notify = useNotify();
const code = ref("");
const busy = ref(false);
const result = ref<Lookup | null>(null);

async function search() {
  if (!code.value.trim() || busy.value) return;
  busy.value = true;
  result.value = null;
  try {
    const { data } = await http.get<Lookup>("/catalog/products/lookup/", { params: { code: code.value.trim() } });
    result.value = data;
    if (!data.existing) await apply(data);
  } catch (error) {
    notify.error(error, "Código não pesquisado");
  } finally {
    busy.value = false;
  }
}

async function apply({ code: barcode, found }: Lookup) {
  // Sempre o valor de agora: a pessoa pode ter digitado enquanto a marca ou a foto chegava.
  const now = (name: string) => props.context?.[name];
  const changes: Record<string, unknown> = { variants: withBarcode(now("variants"), barcode) };
  if (found) {
    if (!now("name")) changes.name = found.name;
    if (!now("ncm") && found.ncm) changes.ncm = found.ncm;
  }
  emit("patch", changes);
  if (!found) return;
  // Marca e foto são extras: se uma falhar, o resto do cadastro segue preenchido.
  if (found.brand && !now("brand")) {
    const brand = await brandId(found.brand).catch(() => null);
    if (brand && !now("brand")) emit("patch", { brand });
  }
  if (found.image_url && !(now("images") as unknown[] | undefined ?? []).length) {
    try {
      const { data: photo } = await http.post<Photo>("/catalog/products/lookup-image/", { code: barcode });
      emit("patch", { images: [{ image: photo.id, url: photo.url, alt: photo.alt_text, width: photo.width, height: photo.height }] });
    } catch {
      notify.warn("A foto não pôde ser baixada", "Os outros dados foram preenchidos.");
    }
  }
}

/** A marca da conta com este nome, ou uma nova. */
async function brandId(name: string) {
  const same = (row: Row) => String(row.name).localeCompare(name, "pt-BR", { sensitivity: "base" }) === 0;
  const found = (await resourceApi.list<Row>("/catalog/brands/", { search: name, page_size: 50 })).results.find(same);
  const brand = found ?? await resourceApi.create<Row>("/catalog/brands/", { name });
  return String(brand.id);
}
</script>

<template>
  <div class="lookup">
    <div class="lookup__row">
      <InputText v-model="code" inputmode="numeric" placeholder="Leia ou digite o código de barras para preencher o cadastro" fluid
                 aria-label="Código de barras" :disabled="disabled || busy" @keydown.enter.prevent="search" />
      <Button label="Buscar" icon="pi pi-search" severity="secondary" outlined :loading="busy" :disabled="disabled || !code.trim()" @click="search" />
    </div>
    <p v-if="result?.existing" class="warn"><i class="pi pi-exclamation-triangle" /> Este código já é do produto
      <RouterLink :to="`/cadastros/produtos/${result.existing.id}`">{{ result.existing.name }}</RouterLink>.</p>
    <p v-else-if="result?.found" class="ok"><i class="pi pi-check-circle" /> Achamos {{ result.found.name }}. Confira os dados e informe o preço.</p>
    <p v-else-if="result"><i class="pi pi-info-circle" /> Não achamos este código nas bases de produtos. Ele já ficou no cadastro: preencha o resto.</p>
  </div>
</template>

<style scoped>
.lookup { display: flex; flex-direction: column; gap: 6px; }
.lookup__row { display: flex; gap: 8px; }
p { margin: 0; font-size: 12.5px; color: var(--text-muted); }
.ok { color: var(--success-text); }
.warn { color: var(--warning-text); }
.warn a { font-weight: 700; color: inherit; text-decoration: underline; }
</style>
