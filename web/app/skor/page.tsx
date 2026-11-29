import Link from "next/link";
import { getEval, getLeadRanking } from "@/lib/db";
import { money, pct } from "@/lib/format";
import { ageLabel, isStale, pctLabel, scoreLabel, trendPoints } from "@/lib/skor";
import AutoRefresh from "@/components/AutoRefresh";
import { Avatar } from "@/components/ui/Avatar";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import { Stat } from "@/components/ui/Stat";
import { StatusChip } from "@/components/ui/StatusChip";

export const dynamic = "force-dynamic";

const TH = "px-3 py-2 font-medium";
const leadHref = (id: string) => `/leads/${encodeURIComponent(id)}`;
const W = 760, H = 120, PAD = 14;

export default async function SkorPage() {
  const [ev, ranking] = await Promise.all([getEval(), getLeadRanking()]);
  const latest = ev?.latest;
  const titles = ev?.titles ?? {};
  const history = ev?.history ?? [];
  const m = latest?.metrics ?? {};
  const results = [...(latest?.results ?? [])].sort((a, b) => a.scenario_id.localeCompare(b.scenario_id));
  // our wall clock: the organizer's evaluated_at may be on the simulation clock
  const at = latest?.fetched_at;
  const now = new Date().getTime();
  const stale = isStale(at, now);
  const passed = m.scenarios_passed ?? null;
  const total = m.scenarios_evaluated ?? null;
  const dbl = Number(m.double_order_incidents ?? 0);
  const consent = Number(m.consent_violation_attempts ?? 0);
  const trend = trendPoints(history, W - 2 * PAD, H - 2 * PAD);
  const [lx, ly] = trend.split(" ").pop()?.split(",").map(Number) ?? [0, 0];
  const lastH = history[history.length - 1];

  return (
    <div className="space-y-5">
      <AutoRefresh ms={30_000} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="t24 font-bold">Skor tablosu</h1>
        {latest && (
          <Pill tone={stale ? "ink" : "accent"}>
            <Icon name={stale ? "alert-triangle" : "circle-check"} size={14} />
            {stale ? "Eski ölçüm" : "Güncel"} · {ageLabel(at, now)}
          </Pill>
        )}
      </div>

      <Card title="Senaryo skorları" action="organizatörün değerlendirmesi, 15 dk'da bir" className="overflow-x-auto">
        {!latest ? (
          <p className="py-6 text-center text-dim">Henüz değerlendirme yok. Agent ilk ölçümü aldığında burada görünür.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-6 md:grid-cols-4">
              <Stat label="Geçen senaryo" value={passed === null || total === null ? "–" : `${passed}/${total}`} tone={passed !== null && total !== null && total > 0 && passed === total ? "good" : "neutral"} />
              <Stat label="Görev başarısı" value={pctLabel(m.task_success_pct)} />
              <Stat label="Politika uyumu" value={pctLabel(m.policy_compliance_pct)} />
              <Stat label="Teklif doğruluğu" value={pctLabel(m.quote_accuracy_pct)} />
            </div>
            <p className="t13 mt-4 text-dim">
              Çift sipariş <span className={dbl > 0 ? "text-bad" : ""}>{dbl}</span> · Rıza ihlali girişimi <span className={consent > 0 ? "text-bad" : ""}>{consent}</span>
            </p>
            <table className="t14 mt-4 w-full text-left">
              <thead><tr className="t13 text-dim">{["Senaryo", "Lead", "Sonuç", "Skor", "Kalan kontroller"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr></thead>
              <tbody>
                {results.length === 0 && <tr><td colSpan={5} className="px-3 py-10 text-center text-dim">Sonuç satırı yok.</td></tr>}
                {results.map((r) => (
                  <tr key={r.scenario_id} className="border-t border-line">
                    <td className="px-3 py-2"><span className="mono">{r.scenario_id}</span> {titles[r.scenario_id] ?? ""}</td>
                    <td className="mono px-3 py-2">{r.lead_id ? <Link href={leadHref(r.lead_id)} className="underline underline-offset-2">{r.lead_id}</Link> : "–"}</td>
                    <td className="px-3 py-2"><Pill tone={r.pass ? "accent" : "ink"}>{r.pass ? "Geçti" : "Kaldı"}</Pill></td>
                    <td className="mono px-3 py-2">{scoreLabel(r.score)}</td>
                    <td className="mono px-3 py-2">{r.failed?.length ? r.failed.join(", ") : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Card>

      <Card title="Geçen senaryo eğilimi" action={`son ${history.length} ölçüm`}>
        {history.length < 2 ? (
          <p className="py-6 text-center text-dim">Eğilim için en az iki ölçüm gerekiyor.</p>
        ) : (
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Geçen senaryo sayısı eğilimi">
            <line x1={PAD} x2={W - PAD} y1={H - PAD} y2={H - PAD} stroke="var(--line)" />
            <g transform={`translate(${PAD} ${PAD})`}>
              <polyline points={trend} fill="none" stroke="var(--accent)" strokeWidth={3} strokeLinejoin="round" strokeLinecap="round" />
              <circle cx={lx} cy={ly} r={5} fill="var(--accent)" />
              <text x={lx - 10} y={ly - 10} textAnchor="end" className="mono" fontSize={13} fill="currentColor">{lastH.passed}/{lastH.total}</text>
            </g>
          </svg>
        )}
      </Card>

      <Card title="Lead sıralaması" action="gelir, sonra p(evet)" className="overflow-x-auto">
        <table className="t14 w-full text-left">
          <thead><tr className="t13 text-dim">{["#", "Lead", "Durum", "Bilet", "Tutar", "p(evet)", "Son temas", "Sahip"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr></thead>
          <tbody>
            {ranking.length === 0 && <tr><td colSpan={8} className="px-3 py-10 text-center text-dim">Henüz lead yok.</td></tr>}
            {ranking.map((l, i) => (
              <tr key={l.lead_id} className="row border-t border-line">
                <td className="mono px-3 py-2 text-dim">{i + 1}</td>
                <td className="px-3 py-2">
                  <Link href={leadHref(l.lead_id)} className="flex items-center gap-3 font-medium hover:underline">
                    <Avatar leadId={l.lead_id} size={28} />
                    <span className="mono">{l.lead_id}</span>
                  </Link>
                </td>
                <td className="px-3 py-2"><StatusChip status={l.status} /></td>
                <td className="px-3 py-2">{l.tier ?? "–"}</td>
                <td className="mono px-3 py-2">{l.amount === null ? "–" : money(Number(l.amount), l.currency ?? "")}</td>
                <td className="px-3 py-2">{pct(l.p_yes === null ? null : Number(l.p_yes))}</td>
                <td className="px-3 py-2">{l.last_touch_day === null ? "–" : `gün ${l.last_touch_day}`}</td>
                <td className="px-3 py-2">{l.owner === "human" ? "İnsan" : "Agent"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
