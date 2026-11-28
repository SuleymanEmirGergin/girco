import type { ReactNode } from "react";
import { Icon } from "@/components/ui/Icon";
import { levelOf, nextMilestone } from "@/lib/format";

function Badge({ mark, markClass, children }: { mark: ReactNode; markClass: string; children: ReactNode }) {
  return (
    <div className="t13 flex items-center gap-2.5 rounded-full bg-night py-2 pl-2 pr-3.5 text-night-ink">
      <i className={`grid h-[26px] w-[26px] flex-none place-items-center rounded-full text-[13px] font-bold not-italic ${markClass}`}>{mark}</i>
      <span>{children}</span>
    </div>
  );
}

// Gate denials are the gate working, not violations: only an invariant_violation incident breaks the streak.
export function Badges({ clean, simDay, said, lastBrier, orders }: {
  clean: boolean; simDay: number; said: number; lastBrier: number | null; orders: number;
}) {
  const next = nextMilestone(orders);
  return (
    <section aria-label="Rozetler" className="mt-4 flex flex-wrap gap-2.5">
      <Badge mark={clean ? simDay : <Icon name="alert-triangle" size={14} />} markClass={clean ? "bg-accent text-ink" : "bg-[#FF8A6E] text-ink"}>
        {clean ? <><b className="font-semibold">Temiz seri</b> · 0 ihlal</> : <><b className="font-semibold">Seri bozuldu</b> · ihlal kaydı var</>}
      </Badge>
      <Badge mark={<Icon name="hand-stop" size={14} />} markClass="bg-[#FF8A6E] text-ink">
        <b className="font-semibold">{said}</b> &quot;hayır&quot;a saygı
      </Badge>
      <Badge mark={<Icon name="star" size={14} />} markClass="bg-night-ink text-ink">
        Seviye <b className="font-semibold">{levelOf(lastBrier)}</b> / 10
        {lastBrier !== null && ` · tahmin hatası ${lastBrier.toFixed(2).replace(".", ",")}`}
      </Badge>
      <Badge mark={<Icon name="trophy" size={14} />} markClass="bg-accent text-ink">
        Sonraki kilometre taşı <b className="font-semibold">{next}</b> sipariş · {next - orders} kaldı
      </Badge>
    </section>
  );
}
