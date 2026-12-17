import type { EmailAlerts, Me } from "./types";
import { http } from "./http";

export type RegisterInput = { company: string; document: string; phone: string; name: string; email: string;
                              username?: string; password: string; website: string };

export const authApi = {
  login: (username: string, password: string) => http.post("/auth/login/", { username, password }),
  logout: () => http.post("/auth/logout/", {}),
  me: (storeId?: string | null) =>
    http.get<Me>("/me/", { headers: storeId ? { "X-Store-ID": storeId } : {} }).then((r) => r.data),
  /** Preferência da própria pessoa: os avisos do sino também por e-mail. */
  saveEmailAlerts: (email_alerts: EmailAlerts) => http.patch<Me>("/me/", { email_alerts }).then((r) => r.data),
  requestReset: (email: string) => http.post("/auth/password-reset/", { email }),
  register: (data: RegisterInput) => http.post<{ username: string; account: string }>("/auth/register/", data),
  confirmReset: (token: string, password: string) => http.post("/auth/password-reset/confirm/", { token, password }),
};
