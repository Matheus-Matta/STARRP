<script setup lang="ts">
/**
 * Ordem de serviço impressa. `?via=entrada` (padrão): o comprovante que o cliente leva ao deixar o objeto — o que é,
 * defeito relatado, acessórios, estado e o aviso do prazo de retirada. `?via=saida`: o que foi feito, os itens e a
 * retirada. As duas com espaço para as assinaturas.
 */
import { useQuery } from "@tanstack/vue-query";
import { computed, ref } from "vue";
import { useRoute } from "vue-router";

import { resourceApi } from "@/api/resource";
import { serviceOrderStatus } from "@/resources/serviceOrders";
import type { ColumnDef } from "@/resources/types";
import { date, dateTime, money } from "@/utils/format";

import PrintMeta from "../PrintMeta.vue";
import PrintShell, { type PrintFormat } from "../PrintShell.vue";
import PrintTable from "../PrintTable.vue";

type Row = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const props = defineProps<{ id: string; initialFormat?: PrintFormat }>();
const route = useRoute();
const exit = computed(() => route.query.via === "saida");
const format = ref<PrintFormat>(props.initialFormat ?? "a4");
const query = useQuery({ queryKey: ["print-service-order", props.id], queryFn: () => resourceApi.get<Row>("/service-orders/", props.id) });
const o = computed(() => query.data.value);
const items = computed(() => (o.value?.items ?? []).map((i: Row) => ({
  ...i, name: i.description || i.variant_name, total: (Number(i.quantity) * Number(i.unit_price)).toFixed(2) })));
const work = computed(() => (o.value?.entries ?? []).filter((e: Row) => e.kind !== "status"));
const columns: ColumnDef[] = [
  { key: "name", label: "Peça ou serviço" }, { key: "quantity", label: "Qtd.", type: "quantity" },
  { key: "unit_price", label: "Preço", type: "money" }, { key: "total", label: "Total", type: "money" },
];
</script>

<template>
  <PrintShell v-model:format="format" :title="`Ordem de serviço nº ${o?.number ?? ''}`" :formats="['a4', '80mm']" :ready="!!o"
              :store-id="o?.store" :filename="`os-${o?.number ?? id}-${exit ? 'saida' : 'entrada'}`"
              :subtitle="exit ? 'Comprovante de saída' : 'Comprovante de entrada'">
    <template v-if="o">
      <PrintMeta :columns="3" :items="[
        ['Cliente', o.customer_name], ['Telefone', o.customer_phone], ['Entrada', dateTime(o.created_at)],
        ['Equipamento', [o.item, o.brand, o.model_name].filter(Boolean).join(' · ')], ['Nº de série', o.serial],
        ['Recebido por', o.received_by_name], ['Previsão', date(o.expected_at)], ['Técnico', o.assignee_name],
        ['Situação', serviceOrderStatus.map[o.status]],
      ]" />
      <section class="doc-section">
        <h2>Defeito relatado</h2>
        <p>{{ o.reported_problem }}</p>
      </section>
      <section class="doc-section">
        <h2>Acessórios e estado</h2>
        <p><b>Acessórios:</b> {{ (o.accessories ?? []).join(", ") || "nenhum" }}</p>
        <p v-if="o.condition"><b>Estado na entrada:</b> {{ o.condition }}</p>
      </section>

      <template v-if="exit">
        <section v-if="o.diagnosis" class="doc-section"><h2>Diagnóstico</h2><p>{{ o.diagnosis }}</p></section>
        <section v-if="items.length" class="doc-section">
          <h2>Peças e serviços</h2>
          <PrintTable :columns="columns" :rows="items" :totals="{ name: 'Total', total: o.total }" />
        </section>
        <section v-if="work.length" class="doc-section">
          <h2>Serviço realizado</h2>
          <p v-for="e in work" :key="e.id" class="doc-note">{{ date(e.at) }} · {{ e.kind_label }}: {{ e.text }}</p>
        </section>
        <p class="doc-note"><b>Retirado por:</b> {{ o.delivered_to || "________________________" }}
          <template v-if="o.delivered_at"> em {{ dateTime(o.delivered_at) }}</template></p>
        <div class="doc-signatures"><div>Loja</div><div>Cliente (recebi o equipamento e os acessórios)</div></div>
      </template>
      <template v-else>
        <p class="doc-note">
          Guarde este comprovante: ele é necessário para retirar o equipamento. Depois de pronto (ou de avisado que não há
          conserto), o equipamento fica à disposição por <b>{{ o.pickup_days }} dias</b>; sem retirada nesse prazo, poderá ser
          descartado. Total do orçamento, quando houver: {{ Number(o.total) ? money(o.total) : "a definir após o diagnóstico" }}.
        </p>
        <div class="doc-signatures"><div>Recebido por (loja)</div><div>Cliente</div></div>
      </template>
    </template>
  </PrintShell>
</template>
