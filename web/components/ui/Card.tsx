import type { ReactNode } from "react";

export function Card({ title, action, tone = "light", className = "", children }: {
  title?: string; action?: ReactNode; tone?: "light" | "night"; className?: string; children: ReactNode;
}) {
  const skin = tone === "night" ? "bg-night text-night-ink" : "bg-card text-ink shadow-[0_1px_0_rgba(0,0,0,.03),0_0_0_1px_var(--line)]";
  return (
    <section className={`rounded-[20px] p-6 ${skin} ${className}`}>
      {(title || action) && (
        <div className="mb-4 flex items-baseline justify-between gap-4">
          {title && <h3 className="t17 font-semibold">{title}</h3>}
          {action && <div className={`t13 ${tone === "night" ? "text-night-dim" : "text-dim"}`}>{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
}
