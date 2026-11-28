import { ATTRS, type Beliefs } from "@/lib/db";

// One row per attribute; each value is a horizontal bar. Delta vs the previous snapshot is shown in percentage points.
export default function BeliefBars({ now, prev }: { now: Beliefs; prev?: Beliefs }) {
  return (
    <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
      {[...Object.keys(ATTRS), ...Object.keys(now).filter((k) => !(k in ATTRS))].filter((k) => now[k]).map((attr) => {
        const probs = now[attr];
        const names = ATTRS[attr] ?? probs.map((_, i) => String(i));
        const top = probs.indexOf(Math.max(...probs));
        return (
          <div key={attr}>
            <div className="label mb-1.5">{attr}</div>
            {probs.map((p, i) => {
              const d = prev?.[attr]?.[i] !== undefined ? (p - prev[attr][i]) * 100 : null;
              return (
                <div key={i} className="flex items-center gap-2 h-[18px]">
                  <span className={`num w-20 truncate text-[11px] ${i === top ? "text-ink" : "text-dim"}`}>{names[i] ?? i}</span>
                  <div className="flex-1 h-[7px] rounded-full bg-soft">
                    <div className={`h-full rounded-full ${i === top ? "bg-ink" : "bg-dim/40"}`} style={{ width: `${Math.round(p * 100)}%` }} />
                  </div>
                  <span className="num w-9 text-right text-[11px]">{(p * 100).toFixed(0)}%</span>
                  <span className={`num w-10 text-right text-[10px] ${d === null || Math.abs(d) < 0.5 ? "text-dim" : d > 0 ? "text-good" : "text-bad"}`}>
                    {d === null ? "" : Math.abs(d) < 0.5 ? "·" : `${d > 0 ? "+" : ""}${d.toFixed(0)}`}
                  </span>
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}
