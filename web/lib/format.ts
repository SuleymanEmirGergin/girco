// Display formatters. No imports: the node test runner loads this file directly.

const int = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });
const cents = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function money(v: number, cur: string): string {
  return `${int.format(v)} ${cur}`;
}

// net is null when revenue spans currencies (LLM spend is USD), so only gross is shown then.
export function heroMoney(m: { net: number | null; byCur: { currency: string; revenue: number }[]; spend: number }): {
  label: "Net kâr" | "Brüt gelir"; value: string; sub: string;
} {
  const gross = m.byCur.length ? m.byCur.map((c) => money(c.revenue, c.currency)).join(" + ") : money(0, "USD");
  const llm = `LLM ${cents.format(m.spend)} USD`;
  if (m.net !== null) return { label: "Net kâr", value: money(m.net, "USD"), sub: `Brüt ${gross} − ${llm}` };
  return { label: "Brüt gelir", value: gross, sub: llm };
}

export function pct(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? "–" : `${Math.round(v * 100)}%`;
}

export function levelOf(brier: number | null): number {
  if (brier === null) return 1;
  // epsilon keeps exact steps like 0.6 from flooring down on float error
  return Math.min(10, Math.max(1, 1 + Math.floor((0.8 - brier) / 0.05 + 1e-9)));
}

export function nextMilestone(orders: number): number {
  return (Math.floor(orders / 10) + 1) * 10;
}

// failed is never shown to the customer or the team: null hides the card
export function matchLabel(state: string | null | undefined): string | null {
  switch (state) {
    case "requested": return "Başvuruldu";
    case "approved": return "Organizatör onayladı";
    case "rejected": return "Reddedildi";
    default: return null;
  }
}
