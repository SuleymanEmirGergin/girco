import Link from "next/link";
import BeliefBars from "@/components/BeliefBars";
import DecisionScores from "@/components/DecisionScores";
import Transcript from "@/components/Transcript";
import { Avatar } from "@/components/ui/Avatar";
import { Card } from "@/components/ui/Card";
import { ChannelIcon } from "@/components/ui/ChannelIcon";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import { StatusChip } from "@/components/ui/StatusChip";
import { getLead } from "@/lib/db";
import { isReadonly } from "@/lib/env";
import { matchLabel, pct } from "@/lib/format";
import { releaseLead, sendHumanMessage, takeLead } from "./actions";

export const dynamic = "force-dynamic";

const CMD_TONE: Record<string, string> = { denied: "text-bad", done: "text-good" };

export default async function LeadPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params; // Next already decodes route params
  const data = await getLead(id);
  // In-app empty state instead of Next's unstyled 404 (fresh deploy, or a stale link).
  if (!data) return (
    <div className="space-y-6">
      <Link href="/leads" className="t13 inline-flex items-center gap-1 text-dim hover:underline">
        <Icon name="arrow-back-up" size={14} /> Leadler
      </Link>
      <Card><p className="t14 py-6 text-center text-dim">Lead <span className="mono">{id}</span> bulunamadı. Ajan henüz bu leadi yüklememiş olabilir.</p></Card>
    </div>
  );
  const { lead, snaps, decision, brief, timeline, commands, consents, match } = data;
  const matchState = matchLabel(match?.state);
  const ro = isReadonly();
  const human = lead.owner === "human";
  const channels = consents.filter((c) => c.state === "ok").map((c) => c.channel);
  const idHidden = <input type="hidden" name="lead_id" value={lead.lead_id} />;
  return (
    <div className="space-y-6">
      <Link href="/leads" className="t13 inline-flex items-center gap-1 text-dim hover:underline">
        <Icon name="arrow-back-up" size={14} /> Leadler
      </Link>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Avatar leadId={lead.lead_id} size={56} />
        <h1 className="t24 mono font-semibold">{lead.lead_id}</h1>
        <StatusChip status={lead.status} />
        <Pill tone={human ? "ink" : "muted"}>{human ? "İnsan" : "Ajan"}</Pill>
        <span className="t14 text-dim">{lead.region || "–"} · temas {lead.touches} · p(evet) {pct(lead.p_yes)}</span>
        <span className="flex flex-wrap items-center gap-1.5">
          {consents.length === 0 ? <span className="t13 text-dim">izin kaydı yok</span> : consents.map((c) => (
            <Pill key={c.channel} tone={c.state === "ok" ? "accent" : "muted"}>
              <ChannelIcon channel={c.channel} size={14} />
              {c.channel} · {c.state === "ok" ? "izinli" : c.state}
            </Pill>
          ))}
        </span>
      </div>
      {lead.why_now && <p className="t17 border-l-4 border-accent pl-4">{lead.why_now}</p>}

      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <div className="space-y-6">
          <Card title="Konuşma dökümü"><Transcript rows={timeline} /></Card>
          <Card title="İnanç çubukları" action="son snapshot, önceki güne göre puan farkı">
            {snaps.length === 0 ? <div className="text-dim">Henüz snapshot yok.</div> : (
              <>
                <BeliefBars now={snaps[0].beliefs} prev={snaps[1]?.beliefs} />
                <div className="t13 mt-4 text-dim">
                  gün {snaps[0].sim_day}{snaps[1] ? ` (önceki: gün ${snaps[1].sim_day})` : ""} · entropi {snaps[0].entropy?.toFixed(2) ?? "–"} bit
                </div>
              </>
            )}
          </Card>
        </div>
        <div className="space-y-6">
          <Card title="Devir">
            {ro ? <div className="text-dim">Salt okunur demo: devralma kapalı.</div> : (
              <>
                <div className="mb-3 flex items-center gap-3">
                  {human ? (
                    <form action={releaseLead}>{idHidden}<button className="btn">Bırak</button></form>
                  ) : (
                    <form action={takeLead}>{idHidden}<button className="btn btn-amber">Devral</button></form>
                  )}
                  <span className="t13 text-dim">komut kuyruğa yazılır, ajan işleyince sahip değişir</span>
                </div>
                {human && (
                  <form action={sendHumanMessage} className="mb-3 space-y-2">
                    {idHidden}
                    {channels.length === 0 ? <div className="t13 text-bad">İzinli kanal yok.</div> : <select name="channel" aria-label="Kanal">{channels.map((c) => <option key={c}>{c}</option>)}</select>}
                    <textarea name="text" required maxLength={2000} rows={3} className="w-full" aria-label="Mesaj" placeholder="Mesaj (fiyat/yüzde yazma; kapı denetler)" />
                    <button className="btn btn-amber" disabled={channels.length === 0}>Gönder</button>
                  </form>
                )}
              </>
            )}
            {commands.length > 0 && (
              <ul className="t13 space-y-1">
                {commands.map((c) => (
                  <li key={c.id} className="text-dim">
                    #{c.id} {c.kind}{c.channel ? `/${c.channel}` : ""} ·{" "}
                    <span className={`font-medium ${CMD_TONE[c.status] ?? "text-ink"}`}>{c.status}</span>
                    {c.result ? ` · ${c.result}` : ""}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {match && matchState && (
            <Card title="Eşleşme başvurusu">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="t14">{match.slot_type ?? "–"}</span>
                <Pill tone={match.state === "approved" ? "accent" : "muted"}>{matchState}</Pill>
              </div>
              <p className="t13 text-dim">Başvurudur, kesinleşmiş görüşme değildir.</p>
            </Card>
          )}
          <Card title="Devir brifingi">
            {brief ? <p className="whitespace-pre-wrap leading-relaxed">{brief.body}</p> : <div className="text-dim">Brifing henüz üretilmedi.</div>}
          </Card>
          <Card title="Son karar">
            {decision ? <DecisionScores d={decision} /> : <div className="text-dim">Henüz karar yok.</div>}
          </Card>
        </div>
      </div>
    </div>
  );
}
