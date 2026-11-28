import Link from "next/link";
import { getGate } from "@/lib/db";
import { Card } from "@/components/ui/Card";
import { Stat } from "@/components/ui/Stat";
import { Pill } from "@/components/ui/Pill";
import { Icon } from "@/components/ui/Icon";

export const dynamic = "force-dynamic";

export default async function GatePage() {
  const g = await getGate();
  const ok = g.brokenAt === null && g.headOk;
  const denied = g.total - g.approved;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="t24 font-bold">Kapı</h1>
        <Pill tone={ok ? "accent" : "ink"}>
          <Icon name={ok ? "lock" : "shield-x"} size={14} />
          {ok ? "Zincir sağlam" : "Zincir kopuk"}
        </Pill>
      </div>
      <Card>
        <div className="grid grid-cols-3 gap-6">
          <Stat label="Kayıt" value={String(g.total)} />
          <Stat label="Onay" value={String(g.approved)} tone="good" />
          <Stat label="Ret" value={String(denied)} tone={denied > 0 ? "bad" : "neutral"} />
        </div>
        <p className="t13 mt-4 flex items-center gap-1.5 text-dim">
          <Icon name="link" size={14} />
          {ok ? "Bağlantı ve head kontrol edildi." : g.brokenAt ? `İlk kopuk satır #${g.brokenAt}.` : "Head uyuşmuyor (kuyruk silinmiş olabilir)."}
        </p>
      </Card>
      {g.byRule.length > 0 && (
        <Card title="Kural bazında ret">
          <div className="flex flex-wrap gap-2">
            {g.byRule.map((r) => <Pill key={r.rule ?? "?"}>{r.rule ?? "?"} <span className="mono font-semibold">{r.n}</span></Pill>)}
          </div>
        </Card>
      )}
      <Card title="Son 200 ret" className="overflow-x-auto">
        <table className="t14 w-full text-left">
          <thead><tr className="t13 text-dim">{["#", "Zaman", "Kural", "Sebep", "Lead"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {g.denials.length === 0 && <tr><td colSpan={5} className="px-3 py-10 text-center text-dim">Henüz ret yok.</td></tr>}
            {g.denials.map((d) => (
              <tr key={d.id} className="border-t border-line">
                <td className="mono px-3 py-2 text-dim">{d.id}</td>
                <td className="mono px-3 py-2 text-dim">{d.created_at.slice(0, 19)}</td>
                <td className="mono px-3 py-2">{d.rule}</td>
                <td className="px-3 py-2">{d.reason}</td>
                <td className="mono px-3 py-2">{d.lead_id ? <Link href={`/leads/${encodeURIComponent(d.lead_id)}`} className="underline underline-offset-2">{d.lead_id}</Link> : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
