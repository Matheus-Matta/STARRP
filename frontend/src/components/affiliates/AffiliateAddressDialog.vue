<script setup lang="ts">
/**
 * Acrescenta UM endereço ao cliente (`/customers/<id>/add-address/`), sem mexer nos que existem. O afiliado usa em
 * qualquer cliente da base (inclusive os que não cadastrou, que ele não edita): é o endereço da entrega do pedido.
 * Serve de ação do formulário (`ctx`) e de diálogo na tela de pedido (`customer`).
 */
import Button from "primevue/button";
import { ref } from "vue";

import { http } from "@/api/http";
import AddressListField, { type Address } from "@/components/resource/AddressListField.vue";
import { useNotify } from "@/composables/useNotify";
import type { FormActionContext } from "@/resources/types";

const props = defineProps<{ ctx?: FormActionContext; customer?: string }>();
const emit = defineEmits<{ done: [address?: Address] }>();
const notify = useNotify();

const rows = ref<Address[]>([{ label: "", zip_code: "", street: "", number: "", complement: "", district: "", city: "",
                                state: "", reference: "", is_default: false }]);
const saving = ref(false);

async function save() {
  const row = rows.value[0];
  if (!row || row.zip_code.replace(/\D/g, "").length !== 8 || !row.street || !row.number || !row.city || !row.state) {
    notify.warn("Preencha CEP, logradouro, número, cidade e UF.");
    return;
  }
  saving.value = true;
  try {
    const id = props.customer ?? props.ctx!.id;
    const { data } = await http.post<Address>(`/customers/${id}/add-address/`, row);
    notify.success("Endereço adicionado");
    await props.ctx?.reload();
    emit("done", data);
  } catch (error) {
    notify.error(error, "Endereço não salvo");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="dlg">
    <AddressListField v-model="rows" />
    <footer>
      <Button label="Adicionar endereço" icon="pi pi-check" :loading="saving" :disabled="!rows.length" @click="save" />
    </footer>
  </div>
</template>

<style scoped>
.dlg { display: flex; flex-direction: column; gap: 12px; min-width: min(560px, 90vw); }
footer { display: flex; justify-content: flex-end; }
</style>
