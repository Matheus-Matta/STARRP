<script setup lang="ts">
/**
 * Depois de enviar a candidatura: o topo do formulário e a mensagem que o RH escreveu ("Mensagem depois do envio").
 * Não tem botão de voltar ao formulário: a candidatura já foi (o mesmo CPF não se inscreve de novo nesta vaga).
 */
import { useQuery } from "@tanstack/vue-query";
import { computed } from "vue";
import { useRoute } from "vue-router";

import { hrApi } from "@/api/hr";
import JobFormHero from "@/components/hr/JobFormHero.vue";

import "@/components/hr/jobform.css";

const route = useRoute();
const token = String(route.params.token);
// Mesma chave da página do formulário: vindo de lá, já está em memória e abre na hora.
const query = useQuery({ queryKey: ["public-job-form", token], queryFn: () => hrApi.publicForm(token), retry: false });
const form = computed(() => query.data.value);
</script>

<template>
  <main class="jf">
    <div class="jf__card">
      <JobFormHero v-if="form" :title="form.title" :subtitle="form.subtitle" :cover-url="form.cover_url" :logo-url="form.logo_url" />
      <div class="jf__state jf__state--ok" role="status">
        <i class="pi pi-check-circle" />
        <h2>Candidatura enviada</h2>
        <p>{{ form?.success_message ?? "Recebemos a sua candidatura. Obrigado!" }}</p>
        <p class="jf__done-hint">Se o seu perfil combinar com a vaga, o RH{{ form ? ` de ${form.company}` : "" }} entra em contato
          pelo e-mail ou telefone informados. Você já pode fechar esta página.</p>
      </div>
    </div>
    <p class="jf__foot">Starrp</p>
  </main>
</template>
