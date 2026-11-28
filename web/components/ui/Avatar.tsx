"use client";
import Image from "next/image";
import { useState } from "react";
import { hash32 } from "@/lib/stage";

// Illustrated avatars only (no real people); falls back to initials if the image fails.
// shortcut: unoptimized because proxy.ts Basic Auth blocks the optimizer's internal fetch (401); ship downscaled PNGs if 500KB avatars hurt.
export function Avatar({ leadId, size = 40 }: { leadId: string; size?: number }) {
  const [failed, setFailed] = useState(false);
  const initials = leadId.replace(/[^A-Za-z]/g, "").slice(0, 2).toUpperCase() || leadId.slice(-2);
  return (
    <span className="relative inline-grid flex-none place-items-center overflow-hidden rounded-full bg-ink font-semibold text-accent"
      style={{ width: size, height: size, fontSize: Math.max(10, size * 0.3) }}>
      {failed ? initials : (
        <Image src={`/avatars/a${1 + (hash32(leadId) % 5)}.png`} alt="" width={size} height={size} unoptimized
          className="h-full w-full object-cover" onError={() => setFailed(true)} />
      )}
    </span>
  );
}
