const TONE = { good: "text-good", bad: "text-bad", neutral: "text-ink" } as const;

export function Stat({ label, value, sub, tone = "neutral" }: { label: string; value: string; sub?: string; tone?: "good" | "bad" | "neutral" }) {
  return (
    <div>
      <div className="t13 font-medium text-dim">{label}</div>
      <div className={`mt-1 text-[40px] font-bold leading-none tracking-[-0.8px] tabular-nums ${TONE[tone]}`}>{value}</div>
      {sub && <div className="t13 mt-1 text-dim">{sub}</div>}
    </div>
  );
}
