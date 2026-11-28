import type { ReactNode } from "react";

const TONE = { accent: "bg-accent text-ink", ink: "bg-ink text-white", muted: "bg-soft text-ink" } as const;

export function Pill({ tone = "muted", children }: { tone?: "accent" | "ink" | "muted"; children: ReactNode }) {
  return <span className={`t13 inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-[11px] py-[5px] font-medium ${TONE[tone]}`}>{children}</span>;
}
