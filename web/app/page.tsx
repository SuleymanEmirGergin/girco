import AutoRefresh from "@/components/AutoRefresh";
import { AgentConsole } from "@/components/home/AgentConsole";
import { Badges } from "@/components/home/Badges";
import { BrierCard } from "@/components/home/BrierCard";
import { Funnel } from "@/components/home/Funnel";
import { BudgetCard, GateCard } from "@/components/home/GateBudget";
import { HandoffList } from "@/components/home/HandoffList";
import { Hero } from "@/components/home/Hero";
import { SaleStory } from "@/components/home/SaleStory";
import DiasporaStage from "@/components/stage/DiasporaStage";
import { getDaily, getFunnel, getGate, getMetrics, getRecentDecisions, getSimDay, getStory, getTopLeads } from "@/lib/db";
import { isReadonly } from "@/lib/env";

export const dynamic = "force-dynamic";

export default async function Home() {
  const [m, top, gate, simDay, daily, decisions, funnel, story] = await Promise.all([
    getMetrics(), getTopLeads(), getGate(), getSimDay(), getDaily(), getRecentDecisions(12), getFunnel(), getStory(),
  ]);
  const lastBrier = daily.brier.findLast((b) => b !== null) ?? null;
  return (
    <>
      <AutoRefresh ms={10_000} />
      <div className="grid grid-cols-[1.55fr_1fr] gap-4">
        <Hero m={m} orders={daily.orders} revenue={daily.revenue} simDay={simDay} readonly={isReadonly()} />
        <BrierCard brier={daily.brier} />
      </div>
      <AgentConsole decisions={decisions} paused={m.paused} orders={m.orders} stopped={m.gateDenied} />
      <div className="mt-4"><DiasporaStage height={500} /></div>
      <Funnel f={funnel} />
      <div className="mt-4 grid grid-cols-[1.3fr_1fr_1fr] gap-4">
        <HandoffList leads={top} />
        <GateCard gate={gate} denied={m.gateDenied} />
        <BudgetCard spend={m.spend} leads={m.leads} orders={m.orders} />
      </div>
      <SaleStory story={story} />
      <Badges clean={m.incident === null} simDay={simDay} said={funnel.refused + funnel.optedOut} lastBrier={lastBrier} orders={m.orders} />
    </>
  );
}
