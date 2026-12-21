/**
 * A planilha aberta em conferência (janela por cima da tela, `components/imports/ImportOverlay.vue`).
 *
 * - as linhas chegam pelo WebSocket à medida que o worker lê; caiu, reconecta e recebe tudo de novo, sem duplicar
 *   (cada linha tem id e a hora da versão: a mais velha nunca cobre a mais nova);
 * - a célula corrigida aparece na hora e vai para o servidor numa fila, um envio por vez: o que a pessoa digitou
 *   continua na tela (`drafts`) até a resposta dele chegar, com os erros já conferidos de novo.
 */
import { defineStore } from "pinia";
import { computed, ref, shallowRef } from "vue";

import { toApiError } from "@/api/errors";
import { http } from "@/api/http";
import { type ImportChanged, type ImportJob, type ImportRow, importsApi, importSocketUrl } from "@/api/imports";

type ServerEvent =
  | { type: "job"; job: ImportJob }
  | { type: "rows"; rows: ImportRow[] }
  | { type: "reset" }
  | { type: "gone" }
  | { type: "pong" };

const RETRY_MAX = 15_000;
const MAX_CELLS = 1500; // por envio (o servidor aceita 2.000)
const MAX_LINES = 400; // por envio (o servidor aceita 500)

export const useImports = defineStore("imports", () => {
  const openId = ref<string | null>(null);
  const job = ref<ImportJob | null>(null);
  const rows = shallowRef<ImportRow[]>([]);
  const gone = ref(false);
  const online = ref(false);
  /** O que a pessoa digitou e o servidor ainda não devolveu: {linha: {campo: texto}}. */
  const drafts = ref<Record<string, Record<string, string>>>({});
  const saving = ref(false);
  const problem = ref("");

  let byId = new Map<string, ImportRow>();
  let removed = new Set<string>();
  let socket: WebSocket | null = null;
  let retry = 1000;
  let refreshed = false;
  let retryTimer: number | undefined;
  let pingTimer: number | undefined;
  let frame = 0;
  let flushing: Promise<void> | null = null;

  const busy = computed(() => job.value?.status === "reading" || job.value?.status === "saving");
  const editable = computed(() => job.value?.status === "review");

  // ── linhas ───────────────────────────────────────────────────────────────
  /** Junta os blocos que chegam juntos (lendo, são dezenas por segundo). Temporizador e não `requestAnimationFrame`: com a
   *  aba em segundo plano ou a janela coberta, o quadro não vem, e a contagem para aprovar ficaria velha. */
  function publish() {
    if (frame) return;
    frame = window.setTimeout(() => {
      frame = 0;
      rows.value = [...byId.values()].sort((a, b) => a.position - b.position);
    }, 50);
  }
  function merge(incoming: ImportRow[]) {
    for (const row of incoming) {
      const current = byId.get(row.id);
      if (!removed.has(row.id) && (!current || Date.parse(row.at) >= Date.parse(current.at))) byId.set(row.id, row);
    }
    publish();
  }
  function clearRows() {
    byId = new Map();
    removed = new Set();
    drafts.value = {};
    publish();
  }
  function apply(changed: ImportChanged) {
    job.value = changed.job;
    merge(changed.rows);
  }

  // ── conexão ──────────────────────────────────────────────────────────────
  function connect(id: string) {
    const ws = new WebSocket(importSocketUrl(id));
    socket = ws;
    let first = true;
    ws.onopen = () => {
      online.value = true;
      pingTimer = window.setInterval(() => ws.readyState === WebSocket.OPEN && ws.send('{"type":"ping"}'), 25_000);
    };
    ws.onmessage = (message) => {
      if (socket !== ws) return;
      const event = JSON.parse(String(message.data)) as ServerEvent;
      if (first) {
        // Conexão nova manda tudo desde a primeira linha: o que sobrou da anterior pode nem existir mais.
        first = false;
        retry = 1000;
        refreshed = false;
        byId = new Map();
        publish();
      }
      if (event.type === "job") job.value = event.job;
      else if (event.type === "rows") merge(event.rows);
      else if (event.type === "reset") clearRows();
      else if (event.type === "gone") gone.value = true;
    };
    ws.onclose = async (event) => {
      window.clearInterval(pingTimer);
      if (socket !== ws) return;
      socket = null;
      online.value = false;
      if (gone.value) return;
      if (event.code === 4403) {
        gone.value = true;
        return;
      }
      if (event.code === 4401 && !refreshed) {
        refreshed = true; // o `/me/` passa pela renovação do login do cliente HTTP
        const ok = await http.get("/me/").then(() => true).catch(() => false);
        if (!ok) return;
      }
      if (openId.value !== id || socket) return;
      retryTimer = window.setTimeout(() => openId.value === id && !socket && connect(id), retry);
      retry = Math.min(retry * 2, RETRY_MAX);
    };
  }
  function disconnect() {
    window.clearTimeout(retryTimer);
    window.clearInterval(pingTimer);
    const old = socket;
    socket = null;
    old?.close();
    online.value = false;
  }

  /** Abre a importação por cima da tela. `known`: a que o envio acabou de devolver (a janela já nasce com o nome). */
  function show(id: string, known?: ImportJob) {
    if (openId.value === id) return;
    disconnect();
    openId.value = id;
    job.value = known ?? null;
    gone.value = false;
    problem.value = "";
    retry = 1000;
    refreshed = false;
    clearRows();
    connect(id);
  }
  /** Fecha depois de guardar a última célula digitada. Falhou ao guardar: levanta o erro e continua aberta (`force` fecha). */
  async function close(force = false) {
    if (!force && editable.value) await flush();
    disconnect();
    openId.value = null;
    job.value = null;
    clearRows();
  }

  // ── correções ────────────────────────────────────────────────────────────
  const valueOf = (row: ImportRow, field: string) => drafts.value[row.id]?.[field] ?? row.values[field] ?? "";

  /** Guarda as células e manda para o servidor (fila de um envio por vez). */
  function edit(changes: { id: string; field: string; text: string }[]) {
    const next = { ...drafts.value };
    for (const { id, field, text } of changes) next[id] = { ...next[id], [field]: text };
    drafts.value = next;
    return flush();
  }
  /** Espera tudo o que foi digitado estar no servidor. Falhou: o texto continua na tela, para tentar de novo. */
  function flush(): Promise<void> {
    flushing ??= drain().finally(() => {
      flushing = null;
      saving.value = false;
    });
    return flushing;
  }
  async function drain() {
    while (openId.value && Object.keys(drafts.value).length) {
      const id = openId.value;
      const batch: Record<string, Record<string, string>> = {};
      let cells = 0;
      for (const [row, values] of Object.entries(drafts.value)) {
        const size = Object.keys(values).length;
        if (cells && (cells + size > MAX_CELLS || Object.keys(batch).length >= MAX_LINES)) break;
        batch[row] = { ...values };
        cells += size;
      }
      saving.value = true;
      let changed: ImportChanged;
      try {
        changed = await importsApi.edit(id, Object.entries(batch).map(([row, values]) => ({ id: row, values })));
        problem.value = "";
      } catch (error) {
        problem.value = toApiError(error).message;
        throw error;
      }
      if (openId.value !== id) return;
      apply(changed);
      // Sai só o que foi enviado: a célula digitada de novo enquanto isso fica para a próxima volta.
      const left: Record<string, Record<string, string>> = {};
      for (const [row, values] of Object.entries(drafts.value)) {
        const rest = Object.entries(values).filter(([field, text]) => batch[row]?.[field] !== text);
        if (rest.length) left[row] = Object.fromEntries(rest);
      }
      drafts.value = left;
    }
  }

  async function addRow() {
    if (!openId.value) return null;
    const changed = await importsApi.addRow(openId.value);
    apply(changed);
    return changed.rows[0] ?? null;
  }
  async function removeRows(ids: string[]) {
    if (!openId.value) return;
    await flush();
    const changed = await importsApi.removeRows(openId.value, ids);
    for (const id of ids) {
      removed.add(id);
      byId.delete(id);
    }
    drafts.value = Object.fromEntries(Object.entries(drafts.value).filter(([id]) => !removed.has(id)));
    apply(changed);
  }
  async function setColumn(index: number | null, field: string) {
    if (!openId.value) return;
    await flush();
    job.value = await importsApi.column(openId.value, index, field);
  }
  async function approve() {
    if (!openId.value) return;
    await flush();
    job.value = await importsApi.approve(openId.value);
  }
  async function reject() {
    if (!openId.value) return;
    drafts.value = {};
    job.value = await importsApi.reject(openId.value);
  }

  return { openId, job, rows, gone, online, drafts, saving, problem, busy, editable, show, close, valueOf, edit, flush, addRow,
           removeRows, setColumn, approve, reject };
});
