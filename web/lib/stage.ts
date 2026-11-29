// Pure stage helpers and shared types. No imports: the node test runner loads this file directly.

export type Region = "US" | "EU" | "other";
export type City = { name: string; lon: number; lat: number; region: Region };

export type CityStat = { city: string; lon: number; lat: number; founders: number; tickets: number; goal: number; inferred: boolean };
export type Signal = { id: string; kind: "sale" | "out" | "in"; lead_id: string; city: string; at: string };
export type StageData = { simDay: number; league: "şehir" | "bölge"; cities: CityStat[]; signals: Signal[]; reached: number };

// Same names and coordinates as the `cities` array in docs/design/diaspora-3d.html.
export const CITIES: City[] = [
  { name: "New York", lon: -74, lat: 40.7, region: "US" },
  { name: "San Francisco", lon: -122.4, lat: 37.8, region: "US" },
  { name: "Austin", lon: -97.7, lat: 30.3, region: "US" },
  { name: "Boston", lon: -71, lat: 42.4, region: "US" },
  { name: "Seattle", lon: -122.3, lat: 47.6, region: "US" },
  { name: "Chicago", lon: -87.6, lat: 41.9, region: "US" },
  { name: "Los Angeles", lon: -118.2, lat: 34, region: "US" },
  { name: "Miami", lon: -80.2, lat: 25.8, region: "US" },
  { name: "Toronto", lon: -79.4, lat: 43.7, region: "other" },
  { name: "Berlin", lon: 13.4, lat: 52.5, region: "EU" },
  { name: "Londra", lon: -0.1, lat: 51.5, region: "EU" },
  { name: "Amsterdam", lon: 4.9, lat: 52.4, region: "EU" },
  { name: "Münih", lon: 11.6, lat: 48.1, region: "EU" },
  { name: "Paris", lon: 2.35, lat: 48.9, region: "EU" },
  { name: "Zürih", lon: 8.5, lat: 47.4, region: "EU" },
  { name: "Stockholm", lon: 18.1, lat: 59.3, region: "EU" },
  { name: "Viyana", lon: 16.4, lat: 48.2, region: "EU" },
  { name: "Brüksel", lon: 4.35, lat: 50.85, region: "EU" },
  { name: "Dubai", lon: 55.3, lat: 25.2, region: "other" },
  { name: "Doha", lon: 51.5, lat: 25.3, region: "other" },
  { name: "Bakü", lon: 49.9, lat: 40.4, region: "other" },
  { name: "Tiflis", lon: 44.8, lat: 41.7, region: "other" },
];

export const IST = { lon: 28.97, lat: 41.01 };

// English spellings of cities whose CITIES name is Turkish.
const ALIASES: Record<string, string> = {
  london: "Londra", munich: "Münih", zurich: "Zürih", vienna: "Viyana", brussels: "Brüksel", baku: "Bakü", tbilisi: "Tiflis",
  munchen: "Münih", wien: "Viyana", bruxelles: "Brüksel",
  // organizer cities not on the 22-city globe snap to the nearest hub
  houston: "Austin", dallas: "Austin", washington: "New York", philadelphia: "New York", jersey: "New York",
  "san jose": "San Francisco", phoenix: "Los Angeles", atlanta: "Miami", rotterdam: "Amsterdam",
};
// Lowercase and strip diacritics so "München" and "Zürich" match.
const fold = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
const NAMES: [string, string][] = [
  ...CITIES.map((c): [string, string] => [fold(c.name), c.name]),
  ...Object.entries(ALIASES).map(([k, v]): [string, string] => [fold(k), v]),
];

/** FNV-1a, unsigned 32 bit, over UTF-16 code units. */
export function hash32(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 0x01000193);
  return h >>> 0;
}

export function normRegion(r: string): Region {
  const k = r.trim().toLowerCase();
  if (["us", "usa", "united states", "north america", "na"].includes(k)) return "US";
  if (["eu", "europe", "uk", "gb", "united kingdom"].includes(k)) return "EU";
  return "other";
}

function findCity(v: unknown): string | null {
  if (typeof v !== "string") return null;
  const s = fold(v);
  return NAMES.find(([k]) => s.includes(k))?.[1] ?? null;
}

export function cityOf(persona: Record<string, unknown>, region: string, leadId: string): { city: string; inferred: boolean } {
  // The organizer sends location as {city, state, country, time_zone}; older rows had a string.
  const loc = persona.location;
  const locCity = loc && typeof loc === "object" ? (loc as Record<string, unknown>).city : loc;
  const named = findCity(locCity) ?? findCity(persona.city) ?? findCity(loc);
  if (named) return { city: named, inferred: false };
  const r = normRegion(region);
  const regional = CITIES.filter((c) => c.region === r);
  const pool = regional.length ? regional : CITIES;
  return { city: pool[hash32(leadId) % pool.length].name, inferred: true };
}

export function goalOf(founders: number): number {
  return founders === 0 ? 0 : Math.max(1, Math.round(founders * 0.3));
}

/** Per-day totals, index 0 = sim day 1; days outside 1..days are dropped. */
export function dailySeries(rows: { sim_day: number; v: number }[], days = 21): number[] {
  const out: number[] = Array(days).fill(0);
  for (const r of rows) if (Number.isInteger(r.sim_day) && r.sim_day >= 1 && r.sim_day <= days) out[r.sim_day - 1] += r.v;
  return out;
}
