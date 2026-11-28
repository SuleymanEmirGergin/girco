import type { Metadata } from "next";
import Link from "next/link";
import { LivePill } from "@/components/ui/LivePill";
import { NavPills } from "@/components/ui/NavPills";
import { Pill } from "@/components/ui/Pill";
import { isReadonly } from "@/lib/env";
import "./globals.css";

export const metadata: Metadata = {
  title: "GirCo",
  description: "Bilet satış ajanı için operatör konsolu",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="tr">
      <body className="min-h-screen">
        <div className="mx-auto max-w-[1440px] px-8">
          <header className="flex h-[68px] items-center gap-7">
            <Link href="/" className="flex items-center gap-2.5 text-[19px] font-bold tracking-[-0.45px]">
              <span className="grid h-[30px] w-[30px] place-items-center rounded-[9px] bg-ink text-[15px] text-accent">G</span>
              GirCo
            </Link>
            <NavPills />
            <div className="ml-auto flex items-center gap-2">
              {isReadonly() && <Pill tone="accent">Demo · salt okunur</Pill>}
              <LivePill />
            </div>
          </header>
          <main className="pb-16 pt-4">{children}</main>
        </div>
      </body>
    </html>
  );
}
