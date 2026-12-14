<script setup lang="ts">
/** Bloco de conteúdo do formulário, como o candidato vê: título, parágrafo, "Sobre a vaga", aviso ou imagem. */
import { computed } from "vue";

import { NOTICE_TONES, type Question } from "@/api/hr";
import { backgroundOf } from "@/utils/jobForm";

import "./jobform.css";

const props = defineProps<{ block: Question; description?: string }>();
const icon = computed(() => NOTICE_TONES.find((t) => t.value === props.block.tone)?.icon ?? "pi pi-info-circle");
</script>

<template>
  <h2 v-if="block.type === 'heading'" class="jf__h2">{{ block.label }}</h2>
  <p v-else-if="block.type === 'paragraph'" class="jf__para">{{ block.text }}</p>
  <p v-else-if="block.type === 'description' && description" class="jf__para">{{ description }}</p>
  <div v-else-if="block.type === 'notice'" class="jf__notice" :class="`jf__notice--${block.tone ?? 'info'}`" role="note">
    <i :class="icon" /><span>{{ block.text }}</span>
  </div>
  <div v-else-if="block.type === 'image' && block.url" class="jf__img" :class="`jf__img--${block.size ?? 'md'}`"
       :style="backgroundOf(block.url)" role="img" :aria-label="block.label || 'Imagem'">
    <span v-if="block.label" class="jf__caption">{{ block.label }}</span>
  </div>
</template>
