// Pure helpers for /skor. No imports: the node test runner loads this file directly.

export function ageLabel(iso: string | undefined, nowMs: number): string {
  const t = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(t)) return "–";
  const min = Math.max(0, Math.floor((nowMs - t) / 60_000));
  if (min < 1) return "az önce";
  return min < 60 ? `${min} dk önce` : `${Math.floor(min / 60)} sa önce`;
}

// Older than two 15-minute slots plus a margin, or unreadable.
export function isStale(iso: string | undefined, nowMs: number): boolean {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) || nowMs - t > 35 * 60_000;
}

export function pctLabel(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? "–" : `${Math.round(v)}%`;
}

export function scoreLabel(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? "–" : String(Math.round(v * 100) / 100);
}

// SVG polyline points: x spread over 0..w, y = passed / max(total) with the top as 100%. Fewer than 2 points: "".
export function trendPoints(h: { passed: number; total: number }[], w: number, hgt: number): string {
  if (h.length < 2) return "";
  const max = Math.max(1, ...h.map((p) => p.total));
  const r = (n: number) => Math.round(n * 10) / 10;
  return h.map((p, i) => `${r((i / (h.length - 1)) * w)},${r(hgt - (p.passed / max) * hgt)}`).join(" ");
}
