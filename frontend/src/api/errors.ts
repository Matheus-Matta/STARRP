/**
 * Erro da API já traduzido do envelope do backend:
 *   {"success": false, "status_code": 409, "error": {"code": "...", "message": ...}}
 *
 * `message` pode ser texto ou um objeto {campo: [erros]} (validação).
 */
import type { AxiosError } from "axios";

/** O mesmo teste do `isAxiosError` do axios, sem importar o pacote: o app (mobile) reaproveita este arquivo e
 *  não tem axios. O import acima é só de tipo e some no bundle. */
function isAxiosError(error: unknown): error is AxiosError {
  return typeof error === "object" && error !== null && (error as { isAxiosError?: unknown }).isAxiosError === true;
}

export type FieldErrors = Record<string, string>;

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: FieldErrors = {},
  ) {
    super(message);
  }

  /** O backend pede autorização de um superior (desconto, cancelamento...). */
  get needsApproval() {
    return this.status === 403 && this.code.endsWith("approval_required");
  }
}

/** O primeiro texto de erro: numa lista de itens (`[{}, {"value": [...]}]`), o do primeiro item que tem erro. */
function firstText(value: unknown): string {
  if (typeof value === "string") return value;
  const inner = Array.isArray(value) ? value : value && typeof value === "object" ? Object.values(value) : [];
  for (const item of inner) {
    const text = firstText(item);
    if (text) return text;
  }
  return "";
}

function flatten(value: unknown, prefix = ""): FieldErrors {
  const out: FieldErrors = {};
  if (!value || typeof value !== "object" || Array.isArray(value)) return out;
  for (const [key, inner] of Object.entries(value)) {
    const name = prefix ? `${prefix}.${key}` : key;
    if (inner && typeof inner === "object" && !Array.isArray(inner)) Object.assign(out, flatten(inner, name));
    // Lista de linhas (`[{}, {"value": [...]}]`): cada linha com erro vira "<campo>.<índice>.<subcampo>".
    else if (Array.isArray(inner) && inner.some((row) => row && typeof row === "object" && !Array.isArray(row))) {
      inner.forEach((row, index) => Object.assign(out, flatten(row, `${name}.${index}`)));
    } else out[name] = firstText(inner);
  }
  return out;
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  if (isAxiosError(error) && !error.response && error.code === "ECONNABORTED") {
    return new ApiError(0, "timeout", "O servidor demorou demais para responder. Tente de novo em instantes.");
  }
  if (!isAxiosError(error) || !error.response) {
    return new ApiError(0, "network", "Sem conexão com o servidor. Verifique a internet e tente novamente.");
  }
  const { status, data } = error.response;
  const envelope = (data as { error?: { code?: string; message?: unknown } })?.error;
  const raw = envelope?.message ?? (data as { detail?: unknown })?.detail ?? data;
  const fields = typeof raw === "object" ? flatten(raw) : {};
  const message = typeof raw === "string" ? raw : firstText(raw) || "Não foi possível concluir a operação.";
  return new ApiError(status, envelope?.code ?? "error", message, fields);
}

function blobText(blob: Blob): Promise<string> {
  if (typeof blob.text === "function") return blob.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

/** Download (`responseType: "blob"`) que deu erro: o corpo é o JSON do envelope dentro de um Blob.
 *  Lê o texto para a mensagem do backend aparecer (e não "Não foi possível..."). */
export async function readBlobError(error: unknown) {
  if (!isAxiosError(error) || !(error.response?.data instanceof Blob)) return;
  const blob = error.response.data;
  if (!blob.type.includes("json")) return;
  try {
    error.response.data = JSON.parse(await blobText(blob));
  } catch {
    // corpo não é JSON: fica a mensagem genérica
  }
}
