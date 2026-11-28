import { ChannelIcon } from "@/components/ui/ChannelIcon";

type Row = { at: string; sim_day: number; channel: string | null; direction: string; text: string | null };

// Single merged timeline across voice / whatsapp / email. Outgoing: dark bubble on the right; incoming: white card on the left.
export default function Transcript({ rows }: { rows: Row[] }) {
  if (rows.length === 0) return <div className="text-dim">Henüz mesaj yok.</div>;
  return (
    <ol className="space-y-3">
      {rows.map((r, i) => {
        const out = r.direction === "out";
        return (
          <li key={i} className={`flex flex-col ${out ? "items-end" : "items-start"}`}>
            <div className="t13 mb-1 flex items-center gap-1.5 text-dim">
              {r.channel && <ChannelIcon channel={r.channel} size={14} />}
              <span>gün {r.sim_day} · {out ? "giden" : "gelen"}</span>
            </div>
            <div className={`max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-4 py-2.5 ${out ? "bg-ink text-white" : "bg-card text-ink shadow-[0_0_0_1px_var(--line)]"}`}>
              {r.text}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
