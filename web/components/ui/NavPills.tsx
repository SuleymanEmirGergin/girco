"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Icon, type IconName } from "./Icon";

const NAV: { href: string; label: string; icon: IconName }[] = [
  { href: "/", label: "Genel bakış", icon: "layout-dashboard" },
  { href: "/leads", label: "Leadler", icon: "users" },
  { href: "/gate", label: "Kapı", icon: "shield-check" },
  { href: "/ledger", label: "Kanıt", icon: "receipt" },
  { href: "/skor", label: "Skor", icon: "trophy" },
  { href: "/calibration", label: "Kalibrasyon", icon: "target-arrow" },
  { href: "/panel", label: "Panel", icon: "bulb" },
];

export function NavPills() {
  const path = usePathname();
  return (
    <nav className="flex gap-0.5 rounded-xl bg-soft p-1">
      {NAV.map(({ href, label, icon }) => {
        const on = href === "/" ? path === "/" : path === href || path.startsWith(`${href}/`);
        return (
          <Link key={href} href={href} aria-current={on ? "page" : undefined}
            className={`t13 flex items-center gap-1.5 rounded-[9px] px-3.5 py-[7px] font-medium transition-colors ${on ? "bg-card text-ink shadow-[0_1px_2px_rgba(0,0,0,.06)]" : "text-dim hover:text-ink"}`}>
            <Icon name={icon} size={16} />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
