type P = { sim_day: number; avg: number; n: string };

const MONO = "var(--font-mono-stack)";

// Plain SVG area/line chart for the light theme. Y axis grows with the data (minimum 0..1), rounded up to 0.1.
export default function BrierChart({ series, refitDay }: { series: P[]; refitDay: number | null }) {
  const W = 760, H = 260, L = 40, R = 16, T = 12, B = 28;
  if (series.length === 0) return <div className="t14 py-10 text-dim">Henüz skorlanmış sonuç yok.</div>;
  const x0 = series[0].sim_day, x1 = Math.max(series[series.length - 1].sim_day, x0 + 1);
  const yMax = Math.max(1, Math.ceil(Math.max(...series.map((s) => s.avg)) * 10) / 10);
  const X = (d: number) => L + ((d - x0) / (x1 - x0)) * (W - L - R);
  const Y = (v: number) => T + (1 - v / yMax) * (H - T - B);
  const pts = series.map((s) => `${X(s.sim_day).toFixed(1)},${Y(s.avg).toFixed(1)}`);
  const line = `M${pts.join(" L")}`;
  const area = `${line} L${X(series[series.length - 1].sim_day).toFixed(1)},${Y(0)} L${X(series[0].sim_day).toFixed(1)},${Y(0)} Z`;
  const ticks = [0, yMax / 2, yMax];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Simülasyon gününe göre ortalama Brier">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={Y(t)} y2={Y(t)} stroke="var(--line)" />
          <text x={L - 6} y={Y(t) + 3} textAnchor="end" fontSize="11" fill="var(--ink)" fontFamily={MONO}>{t.toFixed(2)}</text>
        </g>
      ))}
      <text x={L} y={H - 8} fontSize="11" fill="var(--ink)" fontFamily={MONO}>gün {x0}</text>
      <text x={W - R} y={H - 8} textAnchor="end" fontSize="11" fill="var(--ink)" fontFamily={MONO}>gün {x1}</text>
      <path d={area} fill="var(--accent)" fillOpacity="0.45" />
      {refitDay !== null && (
        <g>
          <line x1={X(refitDay)} x2={X(refitDay)} y1={T} y2={H - B} stroke="var(--ink)" strokeDasharray="4 3" />
          <text x={X(refitDay) + 5} y={T + 10} fontSize="11" fill="var(--ink)" fontFamily={MONO}>refit: ilk 200 sonuç</text>
        </g>
      )}
      <path d={line} fill="none" stroke="var(--accent)" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round" />
      {series.map((s) => <circle key={s.sim_day} cx={X(s.sim_day)} cy={Y(s.avg)} r="3" fill="var(--accent)" stroke="var(--ink)" strokeWidth="1.5"><title>{`gün ${s.sim_day}: ${s.avg.toFixed(3)} (n=${s.n})`}</title></circle>)}
    </svg>
  );
}
