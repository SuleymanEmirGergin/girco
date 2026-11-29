import { connection } from "next/server";
import { q } from "@/lib/db";

// Server component in the shell of every page: one cheap kv read, and a DB failure must not 500 the page.
export async function LivePill() {
  await connection();
  let day = 0, paused = false;
  try {
    const rows = await q<{ key: string; value: unknown }>(`select key, value from kv where key in ('sim_day', 'paused')`);
    const kv = Object.fromEntries(rows.map((r) => [r.key, r.value]));
    day = Number(kv.sim_day) || 0;
    // same rule as getMetrics().paused
    const p = kv.paused;
    paused = p === true || (typeof p === "object" && p !== null && (p as { paused?: boolean }).paused === true);
  } catch {
    return <div className="t13 flex items-center gap-2 rounded-full border border-line bg-card px-3.5 py-[7px] font-medium text-dim"><span className="h-2 w-2 rounded-full bg-dim" />Bağlantı yok</div>;
  }
  return (
    <div className="t13 flex items-center gap-2 rounded-full border border-line bg-card px-3.5 py-[7px] font-medium">
      {paused ? (
        <><span className="h-2 w-2 rounded-full bg-bad" />Duraklatıldı</>
      ) : day === 0 ? (
        <><span className="h-2 w-2 rounded-full bg-dim" /><span className="text-dim">Beklemede · <span className="mono">gün 0/21</span></span></>
      ) : (
        <><span className="live-dot" /><span>Canlı · <span className="mono text-dim">gün {day}/21</span></span></>
      )}
    </div>
  );
}
