/**
 * Simulação do programa de fidelidade na tela de configuração. A conta que vale é a do servidor
 * (services/loyalty.py); aqui é só para o dono ver o efeito do que está digitando, antes de salvar.
 */
import type { LoyaltyProgram } from "@/api/loyalty";

/** Arredonda para baixo em centavos, sem perder 1 centavo por causa do ponto flutuante (0,29 × 100 = 28,999…). */
const floorCents = (value: number) => Math.floor(Number((value * 100).toFixed(6))) / 100;

export function simulate(rules: LoyaltyProgram, total: number, method: string) {
  const reached = rules.cashback_tiers.filter((t) => Number(t.min) > 0 && Number(t.min) <= total)
    .sort((a, b) => Number(b.min) - Number(a.min))[0];
  const percent = Number(rules.cashback_methods[method] ?? reached?.percent ?? rules.cashback_percent) || 0;
  let cashback = rules.cashback_enabled && total >= Number(rules.cashback_min_sale) ? floorCents(total * percent / 100) : 0;
  if (Number(rules.cashback_max_amount) > 0) cashback = Math.min(cashback, Number(rules.cashback_max_amount));
  const scores = rules.points_enabled && Number(rules.points_spend) > 0 && !rules.points_skip_methods.includes(method);
  return { percent, cashback, points: scores ? Math.floor(Number((total / Number(rules.points_spend)).toFixed(6))) : 0 };
}

/** "7, 5 e 3" → [7, 5, 3]: só números de 0 a 365, sem repetir, do maior para o menor. */
export function parseDays(text: string) {
  return [...new Set((text.match(/\d+/g) ?? []).map(Number).filter((n) => n <= 365))].sort((a, b) => b - a).slice(0, 10);
}

/** Link do WhatsApp com a mensagem pronta; sem telefone, a pessoa escolhe a conversa. */
export function whatsappLink(phone: string, text: string) {
  const digits = phone.replace(/\D/g, "");
  const number = digits.length >= 10 && digits.length <= 11 ? `55${digits}` : digits;
  return `https://wa.me/${number}?text=${encodeURIComponent(text)}`;
}
