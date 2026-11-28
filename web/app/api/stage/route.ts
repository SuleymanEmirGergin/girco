import { getCityStats, getReached, getSignals, getSimDay } from "@/lib/db";
import type { StageData } from "@/lib/stage";

export const dynamic = "force-dynamic";

// Stays behind the Basic Auth in proxy.ts (it has no matcher, so every route is covered).
export async function GET() {
  try {
    const [simDay, cities, signals, reached] = await Promise.all([getSimDay(), getCityStats(), getSignals(), getReached()]);
    const data: StageData = { simDay, league: cities.every((c) => c.inferred) ? "bölge" : "şehir", cities, signals, reached };
    return Response.json(data, { headers: { "Cache-Control": "no-store" } });
  } catch (e) {
    console.error("/api/stage failed", e);
    return Response.json({ error: "unavailable" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
}
