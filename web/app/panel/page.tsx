import Link from "next/link";
import AutoRefresh from "@/components/AutoRefresh";
import { getPanelQueries, type PanelReport } from "@/lib/db";
import { isReadonly } from "@/lib/env";
import { Card } from "@/components/ui/Card";
import { Pill } from "@/components/ui/Pill";
import { Avatar } from "@/components/ui/Avatar";
import { Icon } from "@/components/ui/Icon";
import { submitIdea } from "./actions";

export const dynamic = "force-dynamic";

// agent/panel.py writes buy/maybe/no as 0..100; segment.p_yes is 0..100 too
const pct = (v: number | undefined) => v ?? 0;

function Report({ r }: { r: PanelReport }) {
  const rows: [string, number, string][] = [
    ["Alır", pct(r.buy), "bg-accent"],
    ["Belki", pct(r.maybe), "bg-ink/40"],
    ["Hayır", pct(r.no), "bg-ink"],
  ];
  const seg = typeof r.segment === "string" ? r.segment : r.segment ? [r.segment.name ?? [r.segment.region, r.segment.motivation].filter(Boolean).join(" × "), r.segment.p_yes !== undefined ? `p_yes ${r.segment.p_yes.toFixed(0)}%` : "", r.segment.n ? `n=${r.segment.n}` : ""].filter(Boolean).join(" · ") : "–";
  return (
    <div className="mt-5 grid gap-8 md:grid-cols-2">
      <div>
        {rows.map(([name, v, c]) => (
          <div key={name} className="flex h-[28px] items-center gap-3">
            <span className="t13 w-12 font-medium">{name}</span>
            <div className="h-[10px] flex-1 overflow-hidden rounded-full bg-soft"><div className={`h-full rounded-full ${c}`} style={{ width: `${v}%` }} /></div>
            <span className="mono w-14 text-right text-[12px]">{v.toFixed(1)}%</span>
          </div>
        ))}
        <div className="t13 mb-1 mt-5 flex items-center gap-1.5 font-medium text-dim"><Icon name="users-group" size={14} />En güçlü segment</div>
        <div className="t14">{seg || "–"}</div>
      </div>
      <div className="space-y-5">
        <div>
          <div className="t13 mb-1 flex items-center gap-1.5 font-medium text-dim"><Icon name="message-report" size={14} />İtirazlar</div>
          {(r.objections ?? []).length === 0 && <div className="t14 text-dim">Yok.</div>}
          <ul className="t14 list-disc space-y-1 pl-4">
            {(r.objections ?? []).map((o, i) => <li key={i}>{typeof o === "string" ? o : `${o.text ?? ""}${o.count ? ` (${o.count})` : ""}`}</li>)}
          </ul>
        </div>
        <div>
          <div className="t13 mb-2 flex items-center gap-1.5 font-medium text-dim"><Icon name="phone-call" size={14} />Aranacak 3 kişi</div>
          {(r.top_leads ?? []).length === 0 && <div className="t14 text-dim">Yok.</div>}
          <ul className="space-y-2">
            {(r.top_leads ?? []).slice(0, 3).map((t, i) => {
              const id = typeof t === "string" ? t : t.lead_id;
              return (
                <li key={i} className="flex items-center gap-3">
                  <Avatar leadId={id} size={32} />
                  <div className="min-w-0">
                    <Link href={`/leads/${encodeURIComponent(id)}`} className="mono text-[13px] underline underline-offset-2">{id}</Link>
                    {typeof t !== "string" && t.why ? <div className="t13 text-dim">{t.why}</div> : null}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </div>
  );
}

export default async function PanelPage() {
  const queries = await getPanelQueries();
  const inFlight = queries.some((x) => x.status === "new" || x.status === "running");
  const readonly = isReadonly();
  return (
    <div className="max-w-4xl space-y-5">
      {inFlight && <AutoRefresh ms={2000} />}
      <div className="flex items-center justify-between gap-6">
        <div>
          <h1 className="t24 font-bold">Panel</h1>
          <p className="t14 mt-2 text-dim">Yüzdeler 1.000 ikizin cevap modelinden hesaplanır, LLM oylaması değildir.</p>
        </div>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/illustrations/panel.webp" alt="" className="h-28 w-auto flex-none rounded-[16px]" />
      </div>
      {!readonly && (
        <Card title="Fikir">
          <form action={submitIdea} className="space-y-3">
            <label className="sr-only" htmlFor="idea">Fikir</label>
            <textarea id="idea" name="idea" required minLength={5} maxLength={1000} rows={3} className="w-full" placeholder="Örn. Kurucular için Ankara'da 2 günlük yatırımcı buluşması, bilet 1 hafta önceden." />
            <button className="t14 inline-flex items-center gap-2 rounded-full bg-accent px-5 py-2 font-semibold text-ink"><Icon name="bulb" size={16} />Panele sor</button>
          </form>
        </Card>
      )}
      {queries.length === 0 && (
        <Card className="flex items-center gap-4">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/illustrations/empty.webp" alt="" className="h-20 w-auto flex-none" />
          <span className="t14 text-dim">Henüz soru yok.{readonly && " Fikirler operasyon adresinden gönderilir."}</span>
        </Card>
      )}
      {queries.map((x) => (
        <Card key={x.id}>
          <div className="flex justify-between gap-4">
            <p className="t14">{x.idea}</p>
            <Pill tone={x.status === "done" ? "accent" : x.status === "failed" ? "ink" : "muted"}>
              <span className="mono">#{x.id}</span> {x.status}
            </Pill>
          </div>
          {x.status === "failed" && <div className="mono mt-2 text-[12px] text-bad">{x.error}</div>}
          {(x.status === "new" || x.status === "running") && (
            <div className="t13 mt-2 flex items-center gap-1.5 text-dim"><Icon name="refresh" size={14} />Panel çalışıyor…</div>
          )}
          {x.status === "done" && x.report && <Report r={x.report} />}
        </Card>
      ))}
    </div>
  );
}
