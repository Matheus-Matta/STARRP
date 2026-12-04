/** Gestão dos assinantes pela conta master (o backend responde 404 para qualquer outra conta). */
import { http } from "./http";

export type AccountState = "trial" | "active" | "blocked" | "suspended";
export type PlatformAccount = {
  id: string; name: string; document: string; email: string; phone: string; created_at: string;
  status: "active" | "suspended" | "canceled"; is_master: boolean; state: AccountState;
  trial_ends_at: string | null; trial_days_left: number | null;
  plan: { id: string; name: string; monthly_price: string } | null;
  subscription_status: "trial" | "active" | "past_due" | "canceled" | null;
  users: number; stores: number;
};
export type PlatformPlan = { id: string; code: string; name: string; monthly_price: string; trial_days: number };

export const platformApi = {
  accounts: (params: { search?: string; state?: string }) =>
    http.get<{ results: PlatformAccount[]; counts: Record<AccountState, number> }>("/platform/accounts/", { params })
      .then((r) => r.data),
  plans: () => http.get<{ results: PlatformPlan[] }>("/platform/plans/").then((r) => r.data.results),
  setPlan: (id: string, body: { plan: string; status: string; trial_days?: number }) =>
    http.post<PlatformAccount>(`/platform/accounts/${id}/plan/`, body).then((r) => r.data),
  extendTrial: (id: string, days: number) =>
    http.post<PlatformAccount>(`/platform/accounts/${id}/trial/`, { days }).then((r) => r.data),
  setStatus: (id: string, status: "active" | "suspended") =>
    http.post<PlatformAccount>(`/platform/accounts/${id}/status/`, { status }).then((r) => r.data),
};
