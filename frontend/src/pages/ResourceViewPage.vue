<script setup lang="ts">
/**
 * Endereço antigo de uma consulta do registro (`/cadastros/produtos/<id>/vendas`): as consultas agora são abas do
 * próprio formulário, então este endereço só abre o formulário já na aba dela (links salvos continuam valendo).
 */
import { useRoute, useRouter } from "vue-router";

const route = useRoute();
const router = useRouter();
void router.replace({ path: `/cadastros/${String(route.params.resource)}/${String(route.params.id)}`,
                      query: { aba: String(route.params.view) } });
</script>

<template>
  <section class="page" aria-busy="true" />
</template>
