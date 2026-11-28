type D = {
  sim_day: number; action_type: string; channel: string | null; goal: string | null; status: string | null;
  deny_reason: string | null; values: Record<string, number>; predicted: Record<string, number>;
  actual: string | null; brier: number | null;
};

// Candidate values as a ranked bar list (can be negative), then predicted vs actual outcome.
export default function DecisionScores({ d }: { d: D }) {
  const vals = Object.entries(d.values ?? {}).map(([k, v]) => [k, Number(v)] as const).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1e-9, ...vals.map(([, v]) => Math.abs(v)));
  const pred = Object.entries(d.predicted ?? {}).sort((a, b) => b[1] - a[1]);
  return (
    <div className="space-y-4">
      <div className="num text-[11px] text-dim">
        gün {d.sim_day} · {d.action_type}{d.channel ? ` / ${d.channel}` : ""}{d.goal ? ` · ${d.goal}` : ""} ·{" "}
        <span className={d.status === "denied" || d.status === "dead" ? "text-bad" : "text-ink"}>{d.status ?? "kapıda"}</span>
        {d.deny_reason ? <span className="text-bad"> ({d.deny_reason})</span> : null}
      </div>
      <div>
        <div className="label mb-1">aday değerleri</div>
        {vals.length === 0 && <div className="text-dim">Aday değeri yok.</div>}
        {vals.map(([k, v], i) => (
          <div key={k} className="flex items-center gap-2 h-[18px]">
            <span className={`num w-44 truncate text-[11px] ${i === 0 ? "text-ink font-semibold" : "text-dim"}`}>{k}</span>
            <div className="flex-1 h-[7px] rounded-full bg-soft relative overflow-hidden">
              <div className={`absolute h-full ${v >= 0 ? "bg-ink" : "bg-bad"}`} style={{ width: `${(Math.abs(v) / max) * 100}%` }} />
            </div>
            <span className="num w-14 text-right text-[11px]">{v.toFixed(3)}</span>
          </div>
        ))}
      </div>
      <div>
        <div className="label mb-1">tahmin vs gerçek</div>
        {pred.length === 0 && <div className="text-dim">Tahmin yok.</div>}
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {pred.map(([k, p]) => (
            <span key={k} className={`num text-[11px] ${d.actual === k ? "text-good" : "text-dim"}`}>
              {k} {(p * 100).toFixed(0)}%{d.actual === k ? " · gerçek" : ""}
            </span>
          ))}
        </div>
        <div className="num text-[11px] mt-1 text-dim">
          gerçek: <span className="text-ink">{d.actual ?? "bekleniyor"}</span>
          {d.brier !== null && <> · brier <span className="text-ink">{Number(d.brier).toFixed(3)}</span></>}
        </div>
      </div>
    </div>
  );
}
