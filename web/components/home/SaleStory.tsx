import Image from "next/image";
import Link from "next/link";
import { ChannelIcon } from "@/components/ui/ChannelIcon";
import { Icon, WhatsAppMark } from "@/components/ui/Icon";
import type { getStory } from "@/lib/db";

type Story = Awaited<ReturnType<typeof getStory>>;
const CH: Record<string, string> = { email: "e-posta", whatsapp: "WhatsApp", voice: "arama", phone: "arama" };
const clip = (s: string, n = 70) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);

export function SaleStory({ story }: { story: Story }) {
  // Last 5 touches, then the sale itself as the 6th stop (İstanbul).
  const steps = story ? story.timeline.slice(-5) : [];
  const lastDay = steps.length ? steps[steps.length - 1].sim_day : null;
  return (
    <section className="mt-4 rounded-[20px] bg-card p-6 shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]">
      <div className="flex items-baseline justify-between">
        <h3 className="t17 font-semibold">Bir satışın hikâyesi{story ? ` · Lead ${story.lead_id}` : ""}</h3>
        {story && <Link href={`/leads/${encodeURIComponent(story.lead_id)}`} className="t13 font-medium text-dim hover:text-ink">tüm konuşma →</Link>}
      </div>
      {!story ? (
        <div className="mt-4 flex items-center gap-4">
          <Image src="/illustrations/empty.webp" alt="" width={96} height={72} unoptimized className="h-[72px] w-24 rounded-xl object-cover" />
          <p className="text-dim">Henüz kapanan satış yok. İlk sipariş geldiğinde yolculuğu burada adım adım görünür.</p>
        </div>
      ) : (
        <ol className="relative mt-5 grid" style={{ gridTemplateColumns: `repeat(${steps.length + 1}, minmax(0, 1fr))` }}>
          <span aria-hidden className="absolute top-[21px] h-0.5 bg-ink" style={{ left: `${50 / (steps.length + 1)}%`, right: `${50 / (steps.length + 1)}%` }} />
          {steps.map((s, i) => {
            const ch = (s.channel ?? "").toLowerCase();
            return (
              <li key={i} className="relative px-2 text-center">
                <div className="mx-auto mb-2.5 grid h-11 w-11 place-items-center rounded-full bg-ink text-white shadow-[0_0_0_5px_var(--card)]">
                  {ch === "whatsapp" ? <WhatsAppMark size={44} /> : ch ? <ChannelIcon channel={ch} size={20} /> : <Icon name="message-circle" size={20} />}
                </div>
                <b className="t13 font-semibold">Gün {s.sim_day}{ch ? ` · ${CH[ch] ?? ch}` : ""}</b>
                <p className="t13 text-dim">{s.direction === "out" ? "Ajan yazdı" : "Müşteri cevap verdi"}</p>
                {s.text && <q className="t13 mt-1.5 block">{clip(s.text)}</q>}
              </li>
            );
          })}
          <li className="relative px-2 text-center">
            <div className="mx-auto mb-2.5 h-11 w-[72px] overflow-hidden rounded-full bg-accent shadow-[0_0_0_5px_var(--card),0_0_0_7px_var(--accent)]">
              <Image src="/illustrations/istanbul.webp" alt="İstanbul" width={72} height={44} unoptimized className="h-full w-full object-cover" />
            </div>
            <b className="t13 font-semibold">{lastDay ? `Gün ${lastDay} · ` : ""}sipariş</b>
            <p className="t13 text-dim">Kapı onayladı: evet + geçerli teklif</p>
            <span className="t13 mt-1.5 inline-flex items-center gap-1"><Icon name="ticket" size={14} />İstanbul&apos;a bağlandı</span>
          </li>
        </ol>
      )}
    </section>
  );
}
