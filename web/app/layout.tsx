import type { Metadata } from "next";
import Link from "next/link";
import { LivePill } from "@/components/ui/LivePill";
import { NavPills } from "@/components/ui/NavPills";
import { Pill } from "@/components/ui/Pill";
import { isReadonly } from "@/lib/env";
import "./globals.css";

export const metadata: Metadata = {
  title: "Homing",
  description: "Bilet satış ajanı için operatör konsolu",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="tr">
      <body className="min-h-screen">
        <div className="mx-auto max-w-[1440px] px-8">
          <header className="flex h-[68px] items-center gap-7">
            <Link href="/" className="flex items-center gap-2.5 text-[19px] font-bold tracking-[-0.45px]">
              {/* plain img: next/image would 401 behind Basic Auth */}
              <img src="/brand/homing-icon.svg" alt="" width={30} height={30} className="h-[30px] w-[30px] rounded-[9px]" />
              Homing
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
