<script setup lang="ts">
/**
 * Telefone com máscara: fixo "(21) 3333-4444" ou, chegando o 11º dígito, celular "(21) 99999-0000". Guarda só os
 * dígitos (quem envia formata com `formatPhone`). Usado na página pública do "Trabalhe conosco".
 */
import InputMask from "primevue/inputmask";
import { computed } from "vue";

import { MASKS } from "@/utils/masks";

const model = defineModel<string>({ default: "" });
defineProps<{ id?: string; invalid?: boolean; placeholder?: string; describedby?: string }>();
const emit = defineEmits<{ blur: [] }>();

const mask = computed(() => (String(model.value ?? "").replace(/\D/g, "").length >= 11 ? MASKS.mobile : MASKS.phone));
</script>

<template>
  <InputMask :id="id" v-model="model" :mask="mask" unmask :auto-clear="false" slot-char="_" inputmode="tel" autocomplete="tel"
             :placeholder="placeholder ?? '(21) 99999-0000'" :invalid="invalid" :aria-invalid="invalid || undefined"
             :aria-describedby="describedby" fluid @blur="emit('blur')" />
</template>
