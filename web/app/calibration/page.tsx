import BrierChart from "@/components/BrierChart";
import { getBrierSeries, getOutcomeDist } from "@/lib/db";
import { Card } from "@/components/ui/Card";
import { Stat } from "@/components/ui/Stat";

export const dynamic = "force-dynamic";

function Dist({ title, data, total }: { title: string; data: Record<string, number>; total: number }) {
  const keys = Object.keys(data).sort((a, b) => data[b] - data[a]);
  return (
    <div>
      <div className="t13 mb-2 font-medium text-dim">{title}</div>
      {keys.length === 0 && <div className="t14 text-dim">Veri yok.</div>}
      {keys.map((k) => {
        const p = total ? data[k] / total : 0;
        return (
          <div key={k} className="flex h-[26px] items-center gap-3">
            <span className="mono w-20 text-[12px]">{k}</span>
            <div className="h-[8px] flex-1 overflow-hidden rounded-full bg-soft"><div className="h-full rounded-full bg-accent" style={{ width: `${p * 100}%` }} /></div>
            <span className="mono w-14 text-right text-[12px]">{(p * 100).toFixed(1)}%</span>
          </div>
        );
      })}
    </div>
  );
}

export default async function CalibrationPage() {
  const [series, dist] = await Promise.all([getBrierSeries(), getOutcomeDist()]);
  const actualTotal = Object.values(dist.actual).reduce((a, b) => a + b, 0);
  const last = series[series.length - 1];
  return (
    <div className="space-y-5">
      <h1 className="t24 font-bold">Kalibrasyon</h1>
      <Card>
        <div className="grid grid-cols-3 gap-6">
          <Stat label="Skorlanan sonuç" value={String(dist.scored)} />
          <Stat label="Son gün ort. Brier" value={last ? last.avg.toFixed(3) : "–"} />
          <Stat label="Refit" value={dist.refitDay !== null ? `gün ${dist.refitDay}` : `${dist.scored}/200`} />
        </div>
      </Card>
      <Card title="Simülasyon gününe göre ortalama Brier" action="düşük = iyi">
        <BrierChart series={series} refitDay={dist.refitDay} />
      </Card>
      <Card>
        <div className="grid gap-8 md:grid-cols-2">
          <Dist title="Tahmin edilen sonuç dağılımı (ort. olasılık)" data={dist.predictedSum} total={dist.predN} />
          <Dist title="Gerçekleşen sonuç dağılımı" data={dist.actual} total={actualTotal} />
        </div>
      </Card>
    </div>
  );
}
