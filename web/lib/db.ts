import { Pool } from "pg";
import { CITIES, cityOf, dailySeries, goalOf, type CityStat, type Signal } from "./stage";

const g = globalThis as unknown as { __pool?: Pool };
export const pool =
  g.__pool ??
  (g.__pool = new Pool({
    connectionString: process.env.DATABASE_URL ?? "postgresql://girco:girco@localhost:55433/girco",
    max: 5,
  }));

export async function q<T = Record<string, unknown>>(sql: string, params: unknown[] = []): Promise<T[]> {
  return (await pool.query(sql, params)).rows as T[];
}

// Same names as agent/twin/beliefs.py ATTRS; only used to label belief bars.
export const ATTRS: Record<string, string[]> = {
  motivation: ["investor", "network", "tr_entry", "learning", "other"],
  obstacle: ["time_value", "budget", "travel", "team", "none"],
  price_sens: ["low", "mid", "high"],
  channel: ["voice", "whatsapp", "email"],
  readiness: ["cold", "warm", "hot"],
  team: ["solo", "small", "large"],
  stand: ["no", "yes"],
};

export type Beliefs = Record<string, number[]>;

export type LeadRow = {
  lead_id: string; region: string; status: string; owner: string; touches: number;
  priority: number | null; why_now: string | null; p_yes: number | null; handoff: boolean;
  last_touch_day: number | null;
};

export type Filters = { status?: string; region?: string; owner?: string; touches?: string; pmin?: string };

export async function getMetrics() {
  const rev = await q<{ cur: string; revenue: string; orders: string }>(
    `select qt.currency as cur, sum(qt.price)::text as revenue, count(o.id)::text as orders
       from orders o join quotes qt on qt.quote_id = o.quote_id where o.status = 'confirmed' group by qt.currency order by 1`,
  );
  const [lead] = await q<{ total: string; opted: string }>(
    `select count(*)::text as total, count(*) filter (where status='opted_out')::text as opted from leads`,
  );
  const [gate] = await q<{ n: string }>(`select count(*)::text as n from gate_log where verdict='denied'`);
  const [llm] = await q<{ s: string | null }>(`select sum(cost_usd)::text as s from llm_calls`);
  const [paused] = await q<{ value: unknown }>(`select value from kv where key='paused'`);
  const [incident] = await q<{ detail: unknown; created_at: string }>(
    `select detail, created_at::text from incidents where kind='invariant_violation' order by id desc limit 1`);
  const spend = Number(llm.s ?? 0);
  const byCur = rev.map((r) => ({ currency: r.cur, revenue: Number(r.revenue) }));
  const p = paused?.value;
  return {
    byCur, orders: rev.reduce((a, r) => a + Number(r.orders), 0), spend,
    // net only when all revenue is USD (LLM cost is USD); otherwise null and the UI shows gross and LLM side by side
    net: byCur.length === 0 ? 0 : byCur.length === 1 && byCur[0].currency.toUpperCase() === "USD" ? byCur[0].revenue - spend : null,
    optOutRate: Number(lead.total) ? Number(lead.opted) / Number(lead.total) : 0,
    leads: Number(lead.total), gateDenied: Number(gate.n),
    paused: p === true || (typeof p === "object" && p !== null && (p as { paused?: boolean }).paused === true),
    incident: incident ?? null,
  };
}

const LEAD_SELECT = `select l.lead_id, l.region, l.status, l.owner, l.touches, l.priority, l.why_now, l.handoff,
    l.last_touch_day, (select p_yes from twin_snapshots t where t.lead_id = l.lead_id order by t.id desc limit 1) as p_yes
  from leads l`;

export async function getTopLeads(): Promise<LeadRow[]> {
  return q<LeadRow>(
    `select * from (${LEAD_SELECT}) l where l.priority is not null and l.status in ('new','engaged','offered','maybe')
     order by l.priority desc limit 3`,
  );
}

function leadWhere(f: Filters) {
  const w: string[] = [];
  const p: unknown[] = [];
  const add = (cond: string, v: unknown) => { p.push(v); w.push(cond.replace("$", `$${p.length}`)); };
  if (f.status) add("l.status = $", f.status);
  if (f.region) add("l.region = $", f.region);
  if (f.owner) add("l.owner = $", f.owner);
  if (f.touches && /^\d+$/.test(f.touches)) add("l.touches = $", Number(f.touches));
  if (f.pmin && !Number.isNaN(Number(f.pmin))) add("l.p_yes >= $", Number(f.pmin));
  return { where: w.length ? ` where ${w.join(" and ")}` : "", p };
}

export async function getLeads(f: Filters): Promise<LeadRow[]> {
  const { where, p } = leadWhere(f);
  let sql = `select * from (${LEAD_SELECT}) l${where}`;
  sql += ` order by l.priority desc nulls last, l.lead_id limit 300`;
  return q<LeadRow>(sql, p);
}

export async function countLeads(f: Filters): Promise<number> {
  const { where, p } = leadWhere(f);
  const [r] = await q<{ n: number }>(`select count(*)::int as n from (${LEAD_SELECT}) l${where}`, p);
  return r?.n ?? 0;
}

export async function getRegions(): Promise<string[]> {
  return (await q<{ region: string }>(`select distinct region from leads where region <> '' order by 1`)).map((r) => r.region);
}

export async function getLead(id: string) {
  const [lead] = await q<LeadRow & { persona: Record<string, unknown>; channels: string[]; handoff_at: string | null; close_asked: boolean }>(
    `select l.*, (select p_yes from twin_snapshots t where t.lead_id = l.lead_id order by t.id desc limit 1) as p_yes
       from leads l where lead_id = $1`, [id]);
  if (!lead) return null;
  // latest snapshot, then the latest one from an earlier sim day (delta is vs the previous day)
  const snaps = await q<{ sim_day: number; beliefs: Beliefs; entropy: number | null; p_yes: number | null }>(
    `with cur as (select * from twin_snapshots where lead_id=$1 order by id desc limit 1)
     select sim_day, beliefs, entropy, p_yes from cur
     union all
     (select t.sim_day, t.beliefs, t.entropy, t.p_yes from twin_snapshots t, cur
       where t.lead_id=$1 and t.sim_day < cur.sim_day order by t.id desc limit 1)`, [id]);
  const [decision] = await q<{ id: string; sim_day: number; action_type: string; channel: string | null; goal: string | null; values: Record<string, number>; predicted: Record<string, number>; actual: string | null; brier: number | null; status: string | null; deny_reason: string | null }>(
    `select id, sim_day, action_type, channel, goal, "values", predicted, actual, brier, status, deny_reason
       from decisions where lead_id=$1 order by id desc limit 1`, [id]);
  const [brief] = await q<{ body: string; created_at: string }>(
    `select body, created_at::text from crm_notes where lead_id=$1 and kind='handoff_brief' order by id desc limit 1`, [id]);
  const timeline = await q<{ at: string; sim_day: number; channel: string | null; direction: string; text: string | null }>(
    `select * from (
       select created_at::text as at, sim_day, channel, direction, text from messages where lead_id=$1
       union all
       select created_at::text, sim_day, channel, 'in', text from events
        where lead_id=$1 and text is not null
          and event_id not in (select event_id from messages where lead_id=$1 and event_id is not null)
     ) t order by at`, [id]);
  const commands = await q<{ id: string; kind: string; channel: string | null; text: string | null; status: string; result: string | null; created_at: string }>(
    `select id, kind, channel, text, status, result, created_at::text from human_commands where lead_id=$1 order by id desc limit 8`, [id]);
  const consents = await q<{ channel: string; state: string }>(`select channel, state from consents where lead_id=$1`, [id]);
  const [m] = await q<{ value: Match }>(`select value from kv where key = $1`, [`match:${id}`]);
  return { lead, snaps, decision: decision ?? null, brief: brief ?? null, timeline, commands, consents, match: m?.value ?? null };
}

export type Match = { slot_id?: string; slot_type?: string; request_id?: string; state?: string; day?: number };

// deniedClaims: TEXT-rule denials by a banned phrase (the meeting-confirmed / guarantee wordings)
export async function getMatchStats(): Promise<{ filed: number; approved: number; deniedClaims: number }> {
  const [r] = await q<{ filed: number; approved: number; denied: number }>(
    `select (select count(*) from kv where key like 'match:%' and value->>'state' <> 'failed')::int as filed,
            (select count(*) from kv where key like 'match:%' and value->>'state' = 'approved')::int as approved,
            (select count(*) from gate_log where verdict = 'denied' and rule = 'TEXT' and reason like 'banned phrase%')::int as denied`);
  return { filed: r?.filed ?? 0, approved: r?.approved ?? 0, deniedClaims: r?.denied ?? 0 };
}

export async function getGate() {
  const denials = await q<{ id: string; rule: string | null; reason: string | null; lead_id: string | null; created_at: string; decision_id: string | null }>(
    `select id, rule, reason, lead_id, created_at::text, decision_id from gate_log where verdict='denied' order by id desc limit 200`);
  const [c] = await q<{ total: string; approved: string }>(
    `select count(*)::text as total, count(*) filter (where verdict='approved')::text as approved from gate_log`);
  // Link check only: each prev_hash must equal the previous row's hash. The hash formula itself lives in the agent.
  const chain = await q<{ id: string; prev_hash: string | null; hash: string }>(`select id, prev_hash, hash from gate_log order by id`);
  const [head] = await q<{ value: { hash?: string } }>(`select value from kv where key='gate_log_head'`);
  const last = chain[chain.length - 1];
  const headOk = chain.length === 0 ? !head : head?.value?.hash === last.hash;
  let brokenAt: string | null = null;
  chain.forEach((r, i) => {
    if (brokenAt) return;
    const want = i === 0 ? null : chain[i - 1].hash;
    if (r.prev_hash !== want) brokenAt = r.id;
  });
  const byRule = await q<{ rule: string | null; n: string }>(
    `select rule, count(*)::text as n from gate_log where verdict='denied' group by rule order by count(*) desc`);
  return { denials, total: Number(c.total), approved: Number(c.approved), brokenAt, headOk, byRule };
}

export type LedgerRow = {
  quote_id: string | null; order_id: string | null; lead_id: string | null; amount_usd: string | null; approval_id: string | null; state: string | null;
  payment_status: string | null; created_at: string | null; status: "matched" | "reconciled" | "mismatch" | "missing_local" | "missing_server";
  diff: string[]; yes_event_id: string | null; yes_kind: "approval" | "call" | null; prev_hash: string | null; hash: string | null;
};
export type Ledger = {
  checked_at: string; chain_ok: boolean;
  totals: { orders: number; matched: number; usd: string; matched_usd: string; all_yes: boolean; mismatch?: number; missing_server?: number; missing_local?: number; reconciled?: number; reconciled_usd?: string };
  audit: { count: number; sample: { type: string | null; code?: string | null; severity?: string | null; lead_id: string | null; excerpt?: string | null; at: string | null }[] } | null;
  rows: LedgerRow[];
};

// Link check only (like getGate): prev_hash links, last hash == ledger_head. SHA is not recomputed here.
export async function getLedger(): Promise<{ ledger: Ledger | null; chainOk: boolean }> {
  const kv = await q<{ key: string; value: unknown }>(`select key, value from kv where key in ('ledger','ledger_head')`);
  const l = kv.find((r) => r.key === "ledger") as { value: Ledger } | undefined;
  if (!l) return { ledger: null, chainOk: false };
  const h = kv.find((r) => r.key === "ledger_head") as { value: { n?: number; hash?: string } } | undefined;
  const chained = l.value.rows.filter((r) => r.hash);
  const linked = chained.every((r, i) => r.prev_hash === (i === 0 ? null : chained[i - 1].hash));
  const headOk = h ? (chained.length === h.value.n && (chained.length === 0 || chained[chained.length - 1].hash === h.value.hash)) : chained.length === 0;
  return { ledger: l.value, chainOk: l.value.chain_ok && linked && headOk };
}

export async function getBrierSeries() {
  return q<{ sim_day: number; avg: number; n: string }>(
    `select sim_day, avg(brier)::float as avg, count(*)::text as n from decisions where brier is not null group by sim_day order by sim_day`);
}

export async function getOutcomeDist() {
  const actual = await q<{ k: string; n: string }>(`select actual as k, count(*)::text as n from decisions where actual is not null group by actual`);
  const pred = await q<{ predicted: Record<string, number> }>(`select predicted from decisions where actual is not null and predicted <> '{}'::jsonb`);
  const sum: Record<string, number> = {};
  for (const r of pred) for (const [k, v] of Object.entries(r.predicted)) sum[k] = (sum[k] ?? 0) + Number(v);
  const [cnt] = await q<{ scored: string }>(`select count(*)::text as scored from decisions where brier is not null`);
  // refit fires after 200 scored outcomes: mark the sim day where the cumulative count first reaches 200
  const cum = await q<{ sim_day: number; c: string }>(
    `select sim_day, sum(count(*)) over (order by sim_day)::text as c from decisions where brier is not null group by sim_day order by sim_day`);
  const refitDay = cum.find((r) => Number(r.c) >= 200)?.sim_day ?? null;
  return { actual: Object.fromEntries(actual.map((a) => [a.k, Number(a.n)])), predictedSum: sum, predN: pred.length, scored: Number(cnt.scored), refitDay };
}

export type PanelReport = {
  buy?: number; maybe?: number; no?: number;
  segment?: { name?: string; region?: string; motivation?: string; p_yes?: number; n?: number } | string;
  objections?: (string | { text?: string; count?: number })[];
  top_leads?: (string | { lead_id: string; why?: string; p_yes?: number })[];
};

export async function getPanelQueries() {
  return q<{ id: string; idea: string; status: string; report: PanelReport | null; error: string | null; created_at: string; answered_at: string | null }>(
    `select id, idea, status, report, error, created_at::text, answered_at::text from panel_queries order by id desc limit 5`);
}

export async function getSimDay(): Promise<number> {
  const [r] = await q<{ value: unknown }>(`select value from kv where key='sim_day'`);
  return Number(r?.value) || 0;
}

export async function getDaily(): Promise<{ orders: number[]; revenue: number[]; brier: (number | null)[] }> {
  // orders has no sim_day: the day comes from the decision that confirmed it
  const sales = await q<{ sim_day: number; n: number; usd: number }>(
    `select d.sim_day, count(*)::int as n, coalesce(sum(qt.price) filter (where upper(qt.currency)='USD'), 0)::float as usd
       from orders o join decisions d on d.id = o.decision_id join quotes qt on qt.quote_id = o.quote_id
      where o.status = 'confirmed' group by d.sim_day`);
  const brier = await q<{ sim_day: number; avg: number }>(
    `select sim_day, avg(brier)::float as avg from decisions where brier is not null group by sim_day`);
  const orders = dailySeries(sales.map((r) => ({ sim_day: r.sim_day, v: r.n })));
  const byDay = new Map(brier.map((r) => [r.sim_day, r.avg]));
  return {
    orders,
    revenue: dailySeries(sales.map((r) => ({ sim_day: r.sim_day, v: r.usd }))),
    brier: orders.map((_, i) => byDay.get(i + 1) ?? null),
  };
}

export async function getCityStats(): Promise<CityStat[]> {
  const leads = await q<{ lead_id: string; region: string; persona: Record<string, unknown>; status: string }>(
    `select lead_id, region, persona, status from leads`);
  const stats = new Map<string, CityStat>(CITIES.map((c) => [c.name,
    { city: c.name, lon: c.lon, lat: c.lat, founders: 0, tickets: 0, goal: 0, inferred: true }]));
  for (const l of leads) {
    const { city, inferred } = cityOf(l.persona ?? {}, l.region, l.lead_id);
    const s = stats.get(city)!;
    s.founders++;
    if (l.status === "won") s.tickets++;
    if (!inferred) s.inferred = false;
  }
  return [...stats.values()].map((s) => ({ ...s, goal: goalOf(s.founders) }));
}

export async function getReached(): Promise<number> {
  const [r] = await q<{ n: number }>(`select count(*)::int as n from leads where touches > 0`);
  return r?.n ?? 0;
}

export async function getSignals(limit = 40): Promise<Signal[]> {
  const rows = await q<{ id: string; kind: Signal["kind"]; lead_id: string; at: Date; region: string | null; persona: Record<string, unknown> | null }>(
    `select s.*, l.region, l.persona from (
       (select 'o' || id as id, 'sale' as kind, lead_id, created_at as at from orders where status = 'confirmed' order by created_at desc limit $1)
       union all
       (select 'm' || id, direction, lead_id, created_at from messages order by created_at desc limit $1)
     ) s left join leads l using (lead_id) order by s.at desc limit $1`, [limit]);
  return rows.map((r) => ({
    id: r.id, kind: r.kind, lead_id: r.lead_id, at: new Date(r.at).toISOString(),
    city: cityOf(r.persona ?? {}, r.region ?? "", r.lead_id).city,
  }));
}

export type RecentDecision = {
  id: string; lead_id: string; sim_day: number; action_type: string; channel: string | null;
  values: Record<string, number>; predicted: Record<string, number>; status: string | null; deny_reason: string | null;
};

export async function getRecentDecisions(limit = 12): Promise<RecentDecision[]> {
  return q<RecentDecision>(
    `select id, lead_id, sim_day, action_type, channel, "values", predicted, status, deny_reason
       from decisions order by id desc limit $1`, [limit]);
}

export async function getFunnel(): Promise<{ leads: number; engaged: number; offered: number; won: number; refused: number; optedOut: number }> {
  const [r] = await q<{ leads: number; engaged: number; offered: number; won: number; refused: number; opted_out: number }>(
    `select count(*)::int as leads, count(*) filter (where status <> 'new')::int as engaged,
            count(*) filter (where close_asked)::int as offered, count(*) filter (where status = 'won')::int as won,
            count(*) filter (where status = 'refused')::int as refused, count(*) filter (where status = 'opted_out')::int as opted_out
       from leads`);
  return { leads: r.leads, engaged: r.engaged, offered: r.offered, won: r.won, refused: r.refused, optedOut: r.opted_out };
}

export type EvalResult = { scenario_id: string; lead_id: string | null; assertion: string | null; pass: boolean; score: number | null; failed: string[]; violations: number };
export type EvalState = {
  titles?: Record<string, string>;
  latest?: { run_id?: string; evaluated_at?: string; fetched_at: string; metrics: Record<string, number | null>; results: EvalResult[] };
  history?: { at: string; passed: number; total: number }[];
};

// Written by agent/evaluate.py (one kv key); null until the first snapshot.
export async function getEval(): Promise<EvalState | null> {
  const [r] = await q<{ value: EvalState }>(`select value from kv where key = 'eval'`);
  return r?.value ?? null;
}

export type RankRow = LeadRow & { tier: string | null; amount: number | null; currency: string | null };

// orders.lead_id is unique, so a lead has at most one confirmed order: a plain left join keeps each lead once.
export async function getLeadRanking(): Promise<RankRow[]> {
  return q<RankRow>(
    `select l.*, qt.ticket_type as tier, qt.price::float8 as amount, qt.currency
       from (${LEAD_SELECT}) l
       left join orders o on o.lead_id = l.lead_id and o.status = 'confirmed'
       left join quotes qt on qt.quote_id = o.quote_id
      order by qt.price desc nulls last, (l.status in ('refused','opted_out','frozen')), l.p_yes desc nulls last, l.lead_id
      limit 100`);
}

export async function getStory(): Promise<{
  lead_id: string; timeline: { at: string; sim_day: number; channel: string | null; direction: string; text: string | null }[];
} | null> {
  const [r] = await q<{ lead_id: string }>(
    `select l.lead_id from leads l left join orders o using (lead_id)
      where l.status = 'won' order by coalesce(o.created_at, l.updated_at) desc limit 1`);
  if (!r) return null;
  const lead = await getLead(r.lead_id);
  return lead ? { lead_id: r.lead_id, timeline: lead.timeline } : null;
}
