<script setup lang="ts">
/** Topo da página do candidato: capa, logo, título e subtítulo (o slot recebe as etiquetas, como "Inscrições até"). */
import { backgroundOf } from "@/utils/jobForm";

import "./jobform.css";

defineProps<{ title: string; subtitle?: string | null; coverUrl?: string | null; logoUrl?: string | null }>();
</script>

<template>
  <header class="jf__hero" :class="{ 'jf__hero--cover': coverUrl }">
    <div v-if="coverUrl" class="jf__cover" :style="backgroundOf(coverUrl)" />
    <div class="jf__hero-body">
      <img v-if="logoUrl" :src="logoUrl" alt="" class="jf__logo" />
      <h1>{{ title }}</h1>
      <p v-if="subtitle" class="jf__sub">{{ subtitle }}</p>
      <slot />
    </div>
  </header>
</template>
