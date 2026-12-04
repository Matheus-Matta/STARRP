/** Abas comuns do formulário de qualquer cadastro: Documentos (anexos), Compartilhamento (responsável) e as tags do topo. */
import { http } from "./http";

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export type RecordDocument = {
  id: string; name: string; size: number; content_type: string; note: string; inline: boolean; created_at: string;
  by: string | null;
};
export type Person = { id: string; name: string };
export type RecordSharing = {
  created_by: string | null; created_at: string | null; updated_by: string | null; updated_at: string | null;
  responsible: Person | null; followers: Person[]; people: Person[];
  /** `null` = o cadastro não tem tags. */
  tags: string[] | null; tag_scope: string | null;
};

/** `endpoint`: o do cadastro ("/customers/"); `id`: o registro. */
export const recordsApi = {
  documents: (endpoint: string, id: string) => data(http.get<RecordDocument[]>(`${endpoint}${id}/documents/`)),
  addDocument: (endpoint: string, id: string, file: File, note = "") => {
    const form = new FormData();
    form.append("file", file);
    if (note) form.append("note", note);
    return data(http.post<RecordDocument>(`${endpoint}${id}/documents/`, form, { timeout: 120_000 }));
  },
  /** O arquivo (só pela API, com login). */
  documentFile: (endpoint: string, id: string, doc: string, download = false) =>
    http.get<Blob>(`${endpoint}${id}/documents/${doc}/`, { params: download ? { download: 1 } : {},
                                                           responseType: "blob", timeout: 120_000 }),
  removeDocument: (endpoint: string, id: string, doc: string) =>
    data(http.post(`${endpoint}${id}/documents/${doc}/remove/`, {})),
  sharing: (endpoint: string, id: string) => data(http.get<RecordSharing>(`${endpoint}${id}/sharing/`)),
  share: (endpoint: string, id: string, body: { responsible?: string | null; followers?: string[]; tags?: string[]; resource: string }) =>
    data(http.post<RecordSharing>(`${endpoint}${id}/sharing/`, body)),
};
