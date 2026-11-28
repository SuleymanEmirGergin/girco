"use client";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

// Re-runs the server component every `ms` while mounted. Mount it only while a panel query is in flight.
export default function AutoRefresh({ ms = 2000 }: { ms?: number }) {
  const router = useRouter();
  useEffect(() => {
    const t = setInterval(() => router.refresh(), ms);
    return () => clearInterval(t);
  }, [router, ms]);
  return null;
}
