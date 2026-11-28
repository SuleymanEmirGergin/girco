import Link from "next/link";
import { countLeads, getLeads, getRegions, type Filters } from "@/lib/db";
import { pct } from "@/lib/format";
import { Avatar } from "@/components/ui/Avatar";
import { Card } from "@/components/ui/Card";
import { Pill } from "@/components/ui/Pill";
import { StatusChip } from "@/components/ui/StatusChip";

export const dynamic = "force-dynamic";

const STATUSES = ["new", "engaged", "offered", "maybe", "won", "refused", "opted_out", "frozen"];
const HEADS = ["Lead", "Durum", "Bölge", "Sahip", "Temas", "p(evet)", "Öncelik", "Neden şimdi"];

export default async function Leads({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const raw = await searchParams;
  // repeated query params arrive as arrays; keep the first
  const f = Object.fromEntries(Object.entries(raw).map(([k, v]) => [k, Array.isArray(v) ? v[0] : v])) as Filters;
  const [leads, total, regions] = await Promise.all([getLeads(f), countLeads(f), getRegions()]);
  return (
    <div className="space-y-6">
      <h1 className="t24 font-semibold">Leadler</h1>
      <Card title={`Filtre · ${total > leads.length ? `ilk ${leads.length} / ${total.toLocaleString("tr-TR")}` : total.toLocaleString("tr-TR")} lead`}>
        <form className="flex flex-wrap items-center gap-2">
          <select name="status" defaultValue={f.status ?? ""} aria-label="Durum">
            <option value="">durum: hepsi</option>
            {STATUSES.map((s) => <option key={s}>{s}</option>)}
          </select>
          <select name="region" defaultValue={f.region ?? ""} aria-label="Bölge">
            <option value="">bölge: hepsi</option>
            {regions.map((r) => <option key={r}>{r}</option>)}
          </select>
          <select name="owner" defaultValue={f.owner ?? ""} aria-label="Sahip">
            <option value="">sahip: hepsi</option>
            <option>agent</option><option>human</option>
          </select>
          <select name="touches" defaultValue={f.touches ?? ""} aria-label="Temas">
            <option value="">temas: hepsi</option>
            {[0, 1, 2, 3, 4, 5].map((n) => <option key={n}>{n}</option>)}
          </select>
          <input name="pmin" defaultValue={f.pmin ?? ""} placeholder="p(evet) ≥ 0.3" aria-label="En düşük p(evet)" className="w-32" />
          <button className="btn btn-amber">Filtrele</button>
          <Link href="/leads" className="t13 text-dim underline-offset-2 hover:underline">sıfırla</Link>
        </form>
      </Card>

      <div className="overflow-x-auto rounded-[20px] bg-card shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]">
        <table className="w-full text-left">
          <thead>
            <tr className="t13 text-dim">
              {HEADS.map((h) => <th key={h} className="px-4 py-3 font-medium">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {leads.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-10 text-center text-dim">Eşleşen lead yok.</td></tr>
            )}
            {leads.map((l) => {
              const p = l.p_yes === null ? null : Number(l.p_yes);
              return (
                <tr key={l.lead_id} className="row border-t border-line">
                  <td className="px-4 py-2.5">
                    <Link href={`/leads/${encodeURIComponent(l.lead_id)}`} className="flex items-center gap-3 font-medium hover:underline">
                      <Avatar leadId={l.lead_id} size={32} />
                      <span className="mono">{l.lead_id}</span>
                    </Link>
                  </td>
                  <td className="px-4 py-2.5"><StatusChip status={l.status} /></td>
                  <td className="px-4 py-2.5">{l.region || "–"}</td>
                  <td className="px-4 py-2.5">{l.owner === "human" ? <Pill tone="ink">İnsan</Pill> : <Pill>Ajan</Pill>}</td>
                  <td className="px-4 py-2.5">{l.touches}</td>
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 w-16 rounded-full bg-soft">
                        <div className="h-full rounded-full bg-ink" style={{ width: `${p === null || Number.isNaN(p) ? 0 : Math.round(Math.min(1, Math.max(0, p)) * 100)}%` }} />
                      </div>
                      <span className="w-9">{pct(p)}</span>
                    </div>
                  </td>
                  <td className="px-4 py-2.5">{l.priority === null ? "–" : Number(l.priority).toFixed(2)}</td>
                  <td className="max-w-[360px] truncate px-4 py-2.5 text-dim">{l.why_now ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
