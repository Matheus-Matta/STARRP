<script setup lang="ts">
/** Bolinha com as iniciais da pessoa (a cor sai do id: a mesma pessoa tem sempre a mesma cor). */
import { computed } from "vue";

import { colorOf, COLOR_NAMES } from "@/utils/palette";

const props = defineProps<{ id: number | string; name: string; size?: "sm" | "md" }>();
const initials = computed(() => props.name.split(/\s+/).filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase() || "?");
const color = computed(() => colorOf(COLOR_NAMES[Math.abs(Number(String(props.id).replace(/\D/g, "") || 0)) % COLOR_NAMES.length]));
</script>

<template>
  <span class="pa" :class="`pa--${size ?? 'md'}`" :style="{ background: color }" :title="name" :aria-label="name">{{ initials }}</span>
</template>

<style scoped>
.pa { display: inline-grid; place-items: center; flex-shrink: 0; border-radius: 50%; color: #fff; font-weight: 700;
      font-family: var(--font-sans); border: 2px solid var(--surface-card); }
.pa--md { width: 28px; height: 28px; font-size: 11px; }
.pa--sm { width: 22px; height: 22px; font-size: 9.5px; }
</style>
