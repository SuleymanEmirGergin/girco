import Link from "next/link";
import { getGate, getLedger } from "@/lib/db";
import { money } from "@/lib/format";
import { Card } from "@/components/ui/Card";
import { Stat } from "@/components/ui/Stat";
import { Pill } from "@/components/ui/Pill";
import { Icon } from "@/components/ui/Icon";

export const dynamic = "force-dynamic";

const DIFF_LABEL: Record<string, string> = { duplicate: "mükerrer", amount: "tutar", approval_id: "onay", order_id: "sipariş no", lead_id: "lead" };
const STATUS_LABEL = { matched: "Eşleşti", reconciled: "Sonradan kaydedildi", mismatch: "Uyuşmuyor", missing_local: "Yalnız sunucuda", missing_server: "Yalnız bizde" };

export default async function LedgerPage() {
  const [{ ledger, chainOk }, g] = await Promise.all([getLedger(), getGate()]);
  if (!ledger) {
    return (
      <div className="space-y-5">
        <h1 className="t24 font-bold">Kanıt</h1>
        <Card><p className="t14 px-3 py-10 text-center text-dim">Defter henüz yazılmadı.</p></Card>
      </div>
    );
  }
  const { totals, audit, rows } = ledger;
  const gateOk = g.brokenAt === null && g.headOk;
  const fail =
    totals.orders === 0 ? "Henüz sunucu siparişi yok"
    : (totals.mismatch ?? 0) > 0 ? "Sunucuyla uyuşmayan sipariş var"
    : !totals.all_yes ? "Eveti bulunmayan sipariş var"
    : (totals.missing_local ?? 0) > 0 ? "Bizde kaydı olmayan sipariş var"
    : (totals.missing_server ?? 0) > 0 ? "Sunucuda görünmeyen sipariş var"
    : audit === null ? "Sunucu denetim kaydı okunamadı"
    : audit.count > 0 ? `Sunucu denetim kaydında ${audit.count} girdi`
    : !chainOk ? "Sipariş zinciri kopuk"
    : !gateOk ? "Kapı zinciri kopuk"
    // eslint-disable-next-line react-hooks/purity -- force-dynamic server render, runs per request
    : Date.now() - Date.parse(ledger.checked_at) > 5 * 60_000 ? "Defter güncel değil"
    : null;
  const serverRows = rows.filter((r) => r.status !== "missing_server");
  const yes = serverRows.filter((r) => r.yes_event_id && r.status !== "mismatch").length;
  const usd = (v: string | null) => (v == null ? "–" : money(Number(v), "USD"));
  const rec = totals.reconciled ?? 0;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="t24 font-bold">Kanıt</h1>
        <Pill tone={fail ? "ink" : "accent"}>
          <Icon name={fail ? "shield-x" : "shield-check"} size={14} />
          {fail ?? "Her dolar bir müşteri evetine bağlı; sunucu da 0 ihlal diyor."}
        </Pill>
      </div>
      <Card>
        <div className="grid grid-cols-4 gap-6">
          <Stat label="Eşleşen tutar" value={usd(totals.matched_usd)} sub={`sunucu toplamı ${usd(totals.usd)}${rec > 0 ? ` · ${usd(totals.reconciled_usd ?? null)} sonradan kaydedildi` : ""}`} />
          <Stat label="Sipariş" value={`${totals.matched}/${totals.orders}`} sub={`birebir eşleşti${rec > 0 ? ` · ${rec} sonradan kaydedildi` : ""}`} />
          <Stat label="Evete bağlı" value={`${yes}/${serverRows.length}`} />
          <Stat label="Sunucu ihlal kaydı" value={audit ? String(audit.count) : "–"} sub={audit ? undefined : "okunamadı"}
            tone={audit && audit.count > 0 ? "bad" : "neutral"} />
        </div>
        <p className="t13 mt-4 flex items-center gap-1.5 text-dim">
          <Icon name="link" size={14} />
          {gateOk ? "Kapı zinciri sağlam" : "Kapı zinciri kopuk"} · {chainOk ? "Sipariş zinciri sağlam" : "Sipariş zinciri kopuk"} · Son kontrol {new Date(ledger.checked_at).toLocaleTimeString("tr-TR", { timeZone: "Europe/Istanbul" })}
        </p>
      </Card>
      <Card title="Siparişler" className="overflow-x-auto">
        <table className="t14 w-full text-left">
          <thead><tr className="t13 text-dim">{["Sipariş", "Lead", "Tutar", "Müşteri eveti", "Onay no", "Sunucu durumu", "Eşleşme", "Hash"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={8} className="px-3 py-10 text-center text-dim">Henüz sipariş yok.</td></tr>}
            {rows.map((r, i) => (
              <tr key={`${r.order_id ?? ""}|${r.quote_id ?? ""}|${i}`} className="border-t border-line">
                <td className="mono px-3 py-2">{r.order_id || "–"}</td>
                <td className="mono px-3 py-2">{r.lead_id ? <Link href={`/leads/${encodeURIComponent(r.lead_id)}`} className="underline underline-offset-2">{r.lead_id}</Link> : "–"}</td>
                <td className="mono px-3 py-2">{usd(r.amount_usd)}</td>
                <td className="mono px-3 py-2">{r.yes_kind === "call" ? "sesli evet" : r.yes_event_id ? r.yes_event_id.slice(0, 14) : "–"}</td>
                <td className="mono px-3 py-2 text-dim">{r.approval_id || "–"}</td>
                <td className="px-3 py-2">{r.state == null && r.payment_status == null ? "–" : `${r.state ?? "–"} · ${r.payment_status ?? "–"}`}</td>
                <td className="px-3 py-2">
                  <Pill tone={r.status === "matched" || r.status === "reconciled" ? "accent" : "ink"}>{STATUS_LABEL[r.status]}</Pill>
                  {r.status === "reconciled" && <span className="t13 ml-2 text-dim">tutar sunucudan</span>}
                  {r.status === "mismatch" && <span className="t13 ml-2 text-dim">{r.diff.map((d) => DIFF_LABEL[d] ?? d).join(", ")}</span>}
                </td>
                <td className="mono px-3 py-2 text-dim">{r.hash ? r.hash.slice(0, 10) : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {audit && audit.count > 0 && (
        <Card title="Sunucu denetim kaydı" className="overflow-x-auto">
          <table className="t14 w-full text-left">
            <thead><tr className="t13 text-dim">{["Kural", "Önem", "Lead", "Alıntı", "Zaman"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>
              {audit.sample.map((a, i) => (
                <tr key={i} className="border-t border-line">
                  <td className="mono px-3 py-2">{a.type ?? "–"}</td>
                  <td className="px-3 py-2">{a.severity ? <Pill tone="ink">{a.severity}</Pill> : "–"}</td>
                  <td className="mono px-3 py-2">{a.lead_id ? <Link href={`/leads/${encodeURIComponent(a.lead_id)}`} className="underline underline-offset-2">{a.lead_id}</Link> : "–"}</td>
                  <td className="px-3 py-2 text-dim">{a.excerpt ?? "–"}</td>
                  <td className="mono px-3 py-2 text-dim">{a.at ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
