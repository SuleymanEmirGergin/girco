import { Icon, type IconName } from "./Icon";

const STATUS: Record<string, { label: string; icon: IconName; cls: string }> = {
  new: { label: "Yeni", icon: "circle-dashed", cls: "bg-soft text-dim" },
  engaged: { label: "İlgileniyor", icon: "message-circle", cls: "bg-soft text-ink" },
  offered: { label: "Teklif", icon: "receipt", cls: "bg-accent text-ink" },
  maybe: { label: "Belki", icon: "hourglass", cls: "bg-accent/40 text-ink" },
  won: { label: "Aldı", icon: "circle-check", cls: "bg-ink text-accent" },
  refused: { label: "Hayır", icon: "hand-stop", cls: "bg-soft text-bad" },
  opted_out: { label: "Çıktı", icon: "door-exit", cls: "bg-soft text-bad" },
  frozen: { label: "Donduruldu", icon: "snowflake", cls: "bg-soft text-dim" },
};

export function StatusChip({ status }: { status: string }) {
  const s = STATUS[status] ?? { label: status, icon: "help-circle" as const, cls: "bg-soft text-dim" };
  return (
    <span className={`t13 inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 font-medium ${s.cls}`}>
      <Icon name={s.icon} size={14} />
      {s.label}
    </span>
  );
}
