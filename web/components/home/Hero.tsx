import Image from "next/image";
import { setPaused } from "@/app/actions";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import type { getMetrics } from "@/lib/db";
import { heroMoney, money, pct } from "@/lib/format";

type Metrics = Awaited<ReturnType<typeof getMetrics>>;
const DAYS = 21;

// "12.480 USD" -> big number with a small currency; mixed-currency gross keeps every part.
function BigMoney({ value }: { value: string }) {
  const parts = value.split(" + ");
  return (
    <div className={parts.length > 1 ? "text-[56px] font-bold leading-none tracking-[-1px] tabular-nums" : "t-hero"}>
      {parts.map((p, i) => {
        const k = p.lastIndexOf(" ");
        return (
          <span key={i}>
            {i > 0 && <span className="text-dim"> + </span>}
            {p.slice(0, k)}
            <small className="ml-2 text-[32px] font-semibold tracking-[-0.5px] text-dim">{p.slice(k + 1)}</small>
          </span>
        );
      })}
    </div>
  );
}

export function Hero({ m, orders, revenue, simDay, readonly }: {
  m: Metrics; orders: number[]; revenue: number[]; simDay: number; readonly: boolean;
}) {
  const hero = heroMoney(m);
  const today = Math.min(DAYS, Math.max(0, simDay)); // 0 = run not started
  const total = orders.reduce((a, n) => a + n, 0);
  const max = Math.max(1, ...orders);
  const todayRev = today ? revenue[today - 1] ?? 0 : 0;

  return (
    <section className="relative rounded-[20px] bg-card p-6 shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]">
      <style>{`@keyframes hero-scan{from{transform:translateY(100%)}to{transform:translateY(-100%)}}
.hero-now:after{content:"";position:absolute;inset:0;background:linear-gradient(transparent,rgba(255,255,255,.55),transparent);animation:hero-scan 2.2s ease-in-out infinite}
@media (prefers-reduced-motion: reduce){.hero-now:after{animation:none;display:none}}`}</style>
      <div className="flex items-center justify-between gap-4">
        <span className="t13 font-medium text-dim">{hero.label} · {hero.sub}</span>
        <div className="flex items-center gap-2">
          {todayRev > 0 && <Pill tone="accent"><Icon name="trending-up" size={14} />bugün +{money(todayRev, "USD")}</Pill>}
          {!readonly && (
            <form action={setPaused}>
              <input type="hidden" name="paused" value={m.paused ? "false" : "true"} />
              <button className={`btn inline-flex items-center gap-1.5 ${m.paused ? "btn-amber" : ""}`}>
                <Icon name={m.paused ? "player-play" : "player-pause"} size={14} />
                {m.paused ? "Devam" : "Duraklat"}
              </button>
            </form>
          )}
        </div>
      </div>

      <div className="mt-3.5 flex items-center justify-between gap-6">
        <div className="min-w-0">
          <BigMoney value={hero.value} />
          <div className="mt-3 flex flex-wrap gap-2">
            <Pill tone="ink">{m.orders} sipariş</Pill>
            <Pill>{m.incident ? "ihlal kaydı var" : "0 ihlal"}</Pill>
            <Pill>opt-out {pct(m.optOutRate)}</Pill>
            {m.net !== null && m.leads > 0 && <Pill>lead başı {money(m.net / m.leads, "USD")}</Pill>}
          </div>
        </div>
        <Image src="/illustrations/istanbul.webp" alt="İstanbul minyatür şehir illüstrasyonu" width={224} height={140} unoptimized
          className="hidden h-[140px] w-[224px] flex-none rounded-2xl object-cover xl:block" />
      </div>

      <div className="relative mt-[22px] grid h-16 grid-cols-[repeat(21,1fr)] items-end gap-[5px]" aria-label="21 günlük sipariş histogramı">
        {Array.from({ length: DAYS }, (_, k) => {
          const day = k + 1, n = orders[k] ?? 0;
          if (day === today) {
            return (
              <span key={k} title={`Gün ${day} · sürüyor · ${n} sipariş`}
                className="hero-now relative h-16 overflow-hidden rounded shadow-[inset_0_0_0_1.5px_var(--ink)]">
                <i className="absolute inset-x-0 bottom-0 bg-accent transition-[height] duration-700" style={{ height: `${Math.round((n / max) * 100)}%` }} />
              </span>
            );
          }
          if (day < today && total > 0) {
            return (
              <span key={k} title={`Gün ${day} · ${n} sipariş · +${money(revenue[k] ?? 0, "USD")}`}
                className="rounded bg-ink hover:bg-[#3A3A3D]" style={{ height: n ? Math.round(10 + (n / max) * 54) : 4 }} />
            );
          }
          return <span key={k} title={day < today ? `Gün ${day} · 0 sipariş` : `Gün ${day} · henüz başlamadı`} className="h-16 rounded shadow-[inset_0_0_0_1.5px_var(--line)]" />;
        })}
      </div>
      <div className="t13 mt-2 flex justify-between font-medium text-dim">
        <span>gün 1</span>
        <span>{total === 0 ? "İlk satış bekleniyor" : today ? "günlük sipariş · bugün dolmaya devam ediyor" : "günlük sipariş"}</span>
        <span>gün 21</span>
      </div>
    </section>
  );
}
