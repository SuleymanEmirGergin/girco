import Link from "next/link";

const dec = (v: number) => v.toFixed(2).replace(".", ",");

// Daily mean Brier as a line, first scored day -> last scored day.
export function BrierCard({ brier }: { brier: (number | null)[] }) {
  const pts = brier.flatMap((v, i) => (v !== null && Number.isFinite(v) ? [{ d: i + 1, v }] : []));
  const first = pts[0], last = pts[pts.length - 1];
  const change = pts.length >= 2 && first.v > 0 ? (last.v - first.v) / first.v : null;
  const W = 400, H = 140, T = 30, B = 10;
  const yMax = Math.max(1e-9, ...pts.map((p) => p.v)) * 1.1;
  const span = pts.length >= 2 ? Math.max(1, last.d - first.d) : 1;
  const X = (d: number) => 4 + ((d - (first?.d ?? 1)) / span) * (W - 8);
  const Y = (v: number) => T + (1 - v / yMax) * (H - T - B);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${X(p.d).toFixed(1)},${Y(p.v).toFixed(1)}`).join(" ");

  return (
    <section className="flex flex-col rounded-[20px] bg-card p-6 shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]">
      <div className="flex items-baseline justify-between">
        <h3 className="t17 font-semibold">{change !== null && change < 0 ? "Neden bu kadar iyi?" : "Tahmin isabeti"}</h3>
        <Link href="/calibration" className="t13 font-medium text-dim hover:text-ink">kalibrasyon →</Link>
      </div>
      <p className="mt-1 text-dim">İkiz her cevaptan sonra müşteriyi daha iyi tahmin ediyor.</p>
      {pts.length < 2 ? (
        <>
          <div className="mt-3.5 flex items-baseline gap-3">
            <span className="text-[56px] font-bold leading-none tracking-[-1.8px] tabular-nums text-dim">–</span>
            <span className="t13 font-medium text-dim">tahmin hatası (Brier)<br />ilk skor bekleniyor</span>
          </div>
          <svg viewBox={`0 0 ${W} ${H}`} className="mt-auto w-full pt-3" aria-hidden>
            <line x1="0" y1={H - B} x2={W} y2={H - B} stroke="var(--line)" />
            <path d="M4,70 L396,70" fill="none" stroke="var(--line)" strokeWidth="3" strokeLinecap="round" strokeDasharray="2 10" />
          </svg>
          <p className="t13 mt-2 text-dim">Çizgi, iki gün skorlandığında çıkar.</p>
        </>
      ) : (
        <>
          <div className="mt-3.5 flex items-baseline gap-3">
            <span className="text-[56px] font-bold leading-none tracking-[-1.8px] tabular-nums">
              {change === null ? "–" : `${change < 0 ? "−" : "+"}${Math.abs(Math.round(change * 100))}%`}
            </span>
            <span className="t13 font-medium text-dim">tahmin hatası (Brier)<br />gün {first.d} → gün {last.d}</span>
          </div>
          <svg viewBox={`0 0 ${W} ${H}`} className="mt-auto w-full pt-3" role="img"
            aria-label={`Günlere göre tahmin hatası: gün ${first.d} ${dec(first.v)}, gün ${last.d} ${dec(last.v)}`}>
            <line x1="0" y1={H - B} x2={W} y2={H - B} stroke="var(--line)" />
            <path d={path} fill="none" stroke="var(--ink)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
            <circle cx={X(last.d)} cy={Y(last.v)} r="4" fill="var(--ink)" />
            <text x={Math.max(60, X(last.d) - 4)} y={Y(last.v) - 12} textAnchor="end" fontSize="12" fontWeight="600" fill="var(--ink)">
              gün {last.d} · {dec(last.v)}
            </text>
          </svg>
        </>
      )}
    </section>
  );
}
