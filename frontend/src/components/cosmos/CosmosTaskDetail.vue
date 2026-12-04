<script setup lang="ts">
/** Página da tarefa na central "Trabalho da Cosmos": o mesmo cartão da conversa, com etapas, relatório e histórico abertos. */
import type { FormActionContext } from "@/resources/types";

import CosmosTaskCard from "./CosmosTaskCard.vue";

defineProps<{ ctx: FormActionContext }>();
</script>

<template>
  <CosmosTaskCard :task-id="ctx.id" detail />
</template>
