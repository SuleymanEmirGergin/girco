import Link from "next/link";
import { Icon } from "@/components/ui/Icon";
import { getMatchStats, type getGate } from "@/lib/db";

type Gate = Awaited<ReturnType<typeof getGate>>;
const CAP = 130, WARN = 104;
const usd = (v: number, d = 2) => `$${v.toLocaleString("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
const card = "rounded-[20px] bg-card p-6 shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]";

export async function GateCard({ gate, denied }: { gate: Gate; denied: number }) {
  const ok = gate.brokenAt === null && gate.headOk;
  const rules = gate.byRule.slice(0, 4).map((r) => ({ rule: r.rule ?? "diğer", n: Number(r.n) || 0 }));
  const max = Math.max(1, ...rules.map((r) => r.n));
  const match = await getMatchStats();
  return (
    <section className={card}>
      <div className="flex items-baseline justify-between">
        <h3 className="t17 font-semibold">Kapı</h3>
        <Link href="/gate" className="t13 font-medium text-dim hover:text-ink">kayıt →</Link>
      </div>
      <div className="mb-4 mt-2.5 flex items-baseline gap-3">
        <span className="text-[56px] font-bold leading-none tracking-[-1.8px] tabular-nums">{denied}</span>
        <span className="t13 font-medium text-dim">riskli aksiyon<br />gönderilmeden durduruldu</span>
      </div>
      <span className={`t13 inline-flex items-center gap-1.5 rounded-full px-[11px] py-[5px] font-medium ${ok ? "bg-soft text-good" : "bg-soft text-bad"}`}>
        <Icon name={ok ? "shield-check" : "shield-x"} size={14} />
        {ok ? `Zincir sağlam · ${gate.total} kayıt` : `Zincir kırık${gate.brokenAt ? ` · #${gate.brokenAt}` : " · baş hash uyuşmuyor"}`}
      </span>
      <div className="mt-4 flex flex-col gap-[11px]">
        {rules.length === 0 && <p className="t13 text-dim">Henüz ret yok.</p>}
        {rules.map((r) => (
          <div key={r.rule}>
            <div className="t13 mb-1.5 flex justify-between font-medium text-dim">
              <span className="mono truncate">{r.rule}</span><span className="mono text-ink">{r.n}</span>
            </div>
            <div className="h-2 overflow-hidden rounded bg-soft"><i className="block h-full rounded bg-ink" style={{ width: `${(r.n / max) * 100}%` }} /></div>
          </div>
        ))}
      </div>
      <p className="t13 mt-4 font-medium text-dim">Söz yerine başvuru: {match.filed} · reddedilen iddia: {match.deniedClaims}</p>
    </section>
  );
}

export function BudgetCard({ spend, leads, orders }: { spend: number; leads: number; orders: number }) {
  const hot = spend > WARN;
  const unit = (v: number) => usd(v, v > 0 && v < 1 ? 3 : 2);
  return (
    <section className={card}>
      <h3 className="t17 font-semibold">Bütçe</h3>
      <div className="mb-4 mt-2.5 flex items-baseline gap-3">
        <span className={`text-[56px] font-bold leading-none tracking-[-1.8px] tabular-nums ${hot ? "text-bad" : ""}`}>{usd(spend)}</span>
        <span className="t13 font-medium text-dim">LLM harcaması<br />tavan ${CAP}</span>
      </div>
      <div className="h-3.5 overflow-hidden rounded-[7px] bg-soft" role="meter" aria-valuemin={0} aria-valuemax={CAP} aria-valuenow={Math.round(spend)} aria-label="LLM bütçe kullanımı">
        <i className={`block h-full shadow-[inset_-2px_0_0_var(--ink)] ${hot ? "bg-bad" : "bg-accent"}`} style={{ width: `${Math.min(100, (spend / CAP) * 100)}%` }} />
      </div>
      {hot && <p className="t13 mt-2 font-medium text-bad">${WARN} uyarı eşiği aşıldı</p>}
      <div className="t13 mt-4 flex justify-between font-medium text-dim"><span>lead başı maliyet</span><span className="mono text-ink">{leads ? unit(spend / leads) : "–"}</span></div>
      <div className="t13 mt-1.5 flex justify-between font-medium text-dim"><span>sipariş başı maliyet</span><span className="mono text-ink">{orders ? unit(spend / orders) : "–"}</span></div>
    </section>
  );
}
