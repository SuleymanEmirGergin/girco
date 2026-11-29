import type { getFunnel } from "@/lib/db";
import { pct } from "@/lib/format";

type F = Awaited<ReturnType<typeof getFunnel>>;
const nf = new Intl.NumberFormat("tr-TR");

export function Funnel({ f }: { f: F }) {
  const steps: [string, number][] = [["Lead", f.leads], ["Temas", f.engaged], ["Teklif", f.offered], ["Sipariş", f.won]];
  const base = Math.max(1, f.leads);
  return (
    <section className="mt-4 rounded-[20px] bg-card p-6 shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]">
      <div className="flex items-baseline justify-between">
        <h3 className="t17 font-semibold">{f.leads ? `${nf.format(f.leads)} kişiden ${nf.format(f.won)} siparişe` : "Henüz lead yok"}</h3>
        <span className="t13 font-medium text-dim">her adımda kapı kontrolü</span>
      </div>
      <div className="mt-[18px] grid grid-cols-4 items-end gap-2.5">
        {steps.map(([label, n], k) => {
          const win = k === steps.length - 1;
          return (
            <div key={label}>
              <div className={`rounded-[10px_10px_4px_4px] ${win ? "bg-accent shadow-[inset_0_0_0_2px_var(--ink)]" : "bg-soft shadow-[inset_0_0_0_1px_var(--line)]"}`}
                style={{ height: Math.round((72 * n) / base) + 8 }} />
              <div className="t24 mt-2.5 font-bold tabular-nums">{nf.format(n)}</div>
              <div className="t13 font-medium text-dim">{label}{k > 0 && f.leads > 0 ? ` · ${pct(n / f.leads)}` : ""}</div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
