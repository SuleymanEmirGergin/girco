import Image from "next/image";
import Link from "next/link";
import { Avatar } from "@/components/ui/Avatar";
import type { LeadRow } from "@/lib/db";
import { pct } from "@/lib/format";

export function HandoffList({ leads }: { leads: LeadRow[] }) {
  return (
    <section className="rounded-[20px] bg-card p-6 shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]">
      <div className="flex items-baseline justify-between">
        <h3 className="t17 font-semibold">Şimdi bir insan konuşsun</h3>
        <Link href="/leads" className="t13 font-medium text-dim hover:text-ink">tüm lead&apos;ler →</Link>
      </div>
      {leads.length === 0 ? (
        <div className="mt-4 flex items-center gap-4">
          <Image src="/illustrations/empty.webp" alt="" width={96} height={72} unoptimized className="h-[72px] w-24 rounded-xl object-cover" />
          <p className="text-dim">Henüz öncelikli lead yok. Ajan ilk turu bitirince ikizin önerisi burada görünür.</p>
        </div>
      ) : (
        <ul className="mt-2.5">
          {leads.map((l) => (
            <li key={l.lead_id} className="flex items-center gap-3 border-t border-line py-3">
              <Avatar leadId={l.lead_id} size={48} />
              <div className="min-w-0">
                <b className="font-semibold">{l.lead_id}{l.region ? ` · ${l.region}` : ""}</b>
                <span className="t13 ml-2 text-dim">p(evet) {pct(l.p_yes)}</span>
                <div className="t13 line-clamp-2 font-medium text-dim">{l.why_now ?? "Gerekçe henüz yok."}</div>
              </div>
              <Link href={`/leads/${encodeURIComponent(l.lead_id)}`}
                className="t13 ml-auto flex-none rounded-full bg-ink px-3.5 py-2 font-semibold text-white hover:bg-accent hover:text-ink">
                Aç
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
