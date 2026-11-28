import { ChannelIcon } from "@/components/ui/ChannelIcon";
import { Icon } from "@/components/ui/Icon";
import type { RecentDecision } from "@/lib/db";
import { pct } from "@/lib/format";

const ACTION: Record<string, { label: string; doing: string }> = {
  offer: { label: "Teklif", doing: "teklif veriyor" },
  follow_up: { label: "Takip", doing: "takip ediyor" },
  call: { label: "Arama", doing: "arıyor" },
  ask: { label: "Soru", doing: "soru soruyor" },
  wait: { label: "Bekle", doing: "bekliyor" },
  confirm_order: { label: "Sipariş", doing: "siparişi onaylıyor" },
};
const act = (t: string) => ACTION[t] ?? ACTION[t.split(":")[0]] ?? { label: t, doing: "düşünüyor…" };

const OUTCOMES: [string, string][] = [["yes", "evet"], ["maybe", "belki"], ["no", "hayır"], ["silence", "sessiz"], ["opt_out", "çıkış"]];

// Sor = best ask:* value, Teklif = best of offer/follow_up, Bekle = wait. Values are raw utilities, bars are relative.
function scores(values: Record<string, number>) {
  const e = Object.entries(values ?? {}).map(([k, v]) => [k, Number(v)] as const).filter(([, v]) => Number.isFinite(v));
  const best = (f: (k: string) => boolean) => {
    const xs = e.filter(([k]) => f(k)).map(([, v]) => v);
    return xs.length ? Math.max(...xs) : null;
  };
  return [
    { k: "Sor", v: best((k) => k.startsWith("ask")) },
    { k: "Teklif", v: best((k) => k === "offer" || k === "follow_up") },
    { k: "Bekle", v: best((k) => k === "wait") },
  ];
}

// Deterministic jitter so the server-rendered fan is stable between refreshes.
const jit = (a: number, b: number) => { const s = Math.sin(a * 12.9898 + b * 78.233) * 43758.5453; return s - Math.floor(s) - 0.5; };

function Fan({ predicted }: { predicted: Record<string, number> }) {
  const W = 352, H = 152, ox = 10, oy = H / 2;
  const ps = OUTCOMES.map(([k, label]) => ({ k, label, p: Number(predicted?.[k] ?? 0) || 0 }));
  const win = ps.reduce((a, b) => (b.p > a.p ? b : a), ps[0]);
  const has = ps.some((o) => o.p > 0);
  const aria = has ? `Ajanın tarttığı olası gelecekler: ${ps.map((o) => `${o.label} ${pct(o.p)}`).join(", ")}` : "Olası gelecek dağılımı yok";
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block h-[76px] w-[176px]" role="img" aria-label={aria}>
      {has && ps.map((o, k) => {
        const ty = 16 + k * ((H - 32) / (ps.length - 1)), w = o === win, n = 3 + Math.round(o.p * 13), spread = w ? 10 : 22;
        return (
          <g key={o.k}>
            {Array.from({ length: n }, (_, j) => (
              <path key={j} fill="none" stroke={w ? "var(--accent)" : "var(--night-ink)"} strokeWidth={w ? 1.6 : 1}
                opacity={w ? 0.55 : 0.06 + 0.12 * o.p}
                d={`M${ox},${oy} C110,${oy + jit(k, j) * spread} 190,${ty + jit(j, k) * spread * 1.4} ${W - 30},${ty + jit(j + 9, k) * spread * 0.6}`} />
            ))}
            <circle cx={W - 22} cy={ty} r={w ? 7 : 4} fill={w ? "var(--accent)" : "var(--night-dim)"} opacity={w ? 1 : 0.5} />
          </g>
        );
      })}
      <circle cx={ox} cy={oy} r="5" fill="var(--accent)" />
    </svg>
  );
}

export function AgentConsole({ decisions, paused, orders, stopped }: {
  decisions: RecentDecision[]; paused: boolean; orders: number; stopped: number;
}) {
  const glow = { backgroundImage: "radial-gradient(600px 120px at 18% 0%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 70%)" };
  if (decisions.length === 0) {
    return (
      <section aria-label="Ajanın canlı konsolu" className="mt-4 flex items-center gap-4 rounded-[24px] bg-night px-[22px] py-6 text-night-ink" style={glow}>
        <Icon name="sparkles" size={22} className="text-accent" />
        <span className="t17 font-semibold">Ajan ilk turu bitirince burada</span>
        <span className="t13 text-night-dim">karar, olası gelecekler ve skorlar canlı akar</span>
      </section>
    );
  }
  const cur = decisions.find((d) => Object.keys(d.predicted ?? {}).length > 0) ?? decisions[0];
  const sc = scores(cur.values);
  const top = Math.max(1e-9, ...sc.map((s) => s.v ?? 0));
  const winK = sc.reduce<{ k: string; v: number } | null>((a, s) => (s.v !== null && (!a || s.v > a.v) ? { k: s.k, v: s.v } : a), null)?.k;
  const likely = OUTCOMES.map(([k, label]) => ({ label, p: Number(cur.predicted?.[k] ?? 0) || 0 })).sort((a, b) => b.p - a.p)[0];
  const denied = cur.status === "denied";
  const state = paused ? "duraklatıldı" : denied ? "kapı durdurdu" : act(cur.action_type).doing;
  const why = denied
    ? `Kapı durdurdu${cur.deny_reason ? `: ${cur.deny_reason}` : ""}. Başka yol aranıyor.`
    : `Gün ${cur.sim_day} · ${act(cur.action_type).label}${cur.channel ? ` · ${cur.channel}` : ""}${likely.p > 0 ? ` · en olası sonuç: ${likely.label} ${pct(likely.p)}` : ""}`;

  return (
    <section aria-label="Ajanın canlı konsolu" style={glow}
      className="mt-4 grid grid-cols-[auto_1.25fr_1fr] items-center gap-7 overflow-hidden rounded-[24px] bg-night px-[22px] py-[18px] text-night-ink">
      <div className="flex items-center gap-3.5">
        <div className="flex flex-col gap-1">
          <Fan predicted={cur.predicted} />
          <small className="text-[11px] tracking-[0.2px] text-night-dim">paralel gelecekler</small>
        </div>
        <div>
          <b className="t17 block font-semibold">Ajan</b>
          <span className="t13 text-night-dim">{state}</span>
          <div className="mt-2 flex gap-4 text-xs text-night-dim">
            <span><b className="font-semibold text-night-ink">{orders}</b> sipariş</span>
            <span><b className="font-semibold text-night-ink">{stopped}</b> durduruldu</span>
          </div>
        </div>
      </div>

      <div className="border-l border-night-line pl-7">
        <div className="t13 mb-2.5 text-night-dim">Şu an: <b className="font-semibold text-night-ink">{cur.lead_id}</b></div>
        <div className="grid grid-cols-3 gap-2.5">
          {sc.map((s) => {
            const w = s.k === winK;
            return (
              <div key={s.k}>
                <div className={`t13 flex justify-between ${w ? "font-semibold text-accent" : ""}`}>
                  <span>{s.k}</span>
                  <span className="mono">{s.v === null ? "–" : s.v.toFixed(1).replace(".", ",")}</span>
                </div>
                <div className="mt-1.5 h-1.5 overflow-hidden rounded-[3px] bg-night-line">
                  <i className={`block h-full rounded-[3px] ${w ? "bg-accent" : "bg-[#5A5A5F]"}`}
                    style={{ width: `${s.v === null ? 0 : Math.round((Math.max(0, s.v) / top) * 100)}%` }} />
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-2.5 min-h-[17px] text-xs text-night-dim">{why}</div>
      </div>

      <ol className="h-[120px] overflow-hidden border-l border-night-line pl-7 [mask-image:linear-gradient(#000_60%,transparent)]" aria-label="Son kararlar">
        {decisions.map((d) => {
          const stop = d.status === "denied", sale = d.action_type === "confirm_order";
          return (
            <li key={d.id} className="t13 flex h-[30px] items-center gap-2.5">
              <span className="flex-none text-night-dim">
                {stop ? <Icon name="shield-x" size={18} className="text-[#FF8A6E]" /> : sale ? <Icon name="ticket" size={18} /> : d.channel ? <ChannelIcon channel={d.channel} /> : <Icon name="message-circle" size={18} />}
              </span>
              <span className="truncate">{d.lead_id}{d.channel ? ` · ${d.channel}` : ""}</span>
              <span className="text-xs text-night-dim">gün {d.sim_day}</span>
              <span className={`ml-auto flex-none rounded-full px-2 py-0.5 text-xs font-semibold ${stop ? "bg-[rgba(255,93,58,.16)] text-[#FF8A6E]" : sale ? "bg-accent text-ink" : "bg-night-line text-night-ink"}`}>
                {stop ? "durduruldu" : act(d.action_type).label}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
