"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Icon } from "@/components/ui/Icon";
import { nextPollDelay, prefersStill } from "@/lib/poll";
import type { StageData } from "@/lib/stage";
import type { Stage } from "./scene";
import "./stage.css";

type Mode = "static" | "still" | "live";
const REDUCE = "(prefers-reduced-motion: reduce)";
let webgl: boolean | undefined;

// `?stage=static|still` forces a mode (for verification); otherwise WebGL support and reduced motion decide.
function readMode(): Mode {
  const forced = new URLSearchParams(location.search).get("stage");
  if (forced === "static" || forced === "still") return forced;
  if (webgl === undefined) {
    const gl = document.createElement("canvas").getContext("webgl2") ?? document.createElement("canvas").getContext("webgl");
    webgl = !!gl;
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
  }
  return prefersStill(matchMedia(REDUCE).matches, webgl);
}
function subscribeMode(cb: () => void) {
  const mq = matchMedia(REDUCE);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
}

const fmt = (n: number | null) => (n === null ? "–" : n.toLocaleString("tr-TR"));

export default function DiasporaStage({ height = 560 }: { height?: number }) {
  const mode = useSyncExternalStore(subscribeMode, readMode, () => null);
  const box = useRef<HTMLElement>(null), canvasRef = useRef<HTMLCanvasElement>(null), labelsRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<Stage | null>(null), dataRef = useRef<StageData | null>(null), runningRef = useRef(false);
  const [data, setData] = useState<StageData | null>(null);
  const [running, setRunning] = useState(false);
  const [orders, setOrders] = useState<number | null>(null);
  const [ms, setMs] = useState({ n: 0, on: false });
  const [used, setUsed] = useState(false);
  const [broken, setBroken] = useState(false);
  const view = broken ? "static" : mode;

  // draw and poll only while the stage is on screen and the tab is visible
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let inView = false;
    const sync = () => setRunning(inView && !document.hidden);
    const io = new IntersectionObserver(([e]) => { inView = e.isIntersecting; sync(); });
    io.observe(el);
    document.addEventListener("visibilitychange", sync);
    return () => { io.disconnect(); document.removeEventListener("visibilitychange", sync); };
  }, []);

  useEffect(() => {
    runningRef.current = running;
    sceneRef.current?.setRunning(running);
  }, [running]);

  // poll chain: one request at a time, last data kept on error, backoff via nextPollDelay
  useEffect(() => {
    if (!running) return;
    const ac = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined, failures = 0;
    const tick = async () => {
      try {
        const r = await fetch("/api/stage", { signal: ac.signal, cache: "no-store" });
        if (!r.ok) throw new Error(`stage ${r.status}`);
        const d = (await r.json()) as StageData;
        if (!Array.isArray(d?.cities) || !Array.isArray(d?.signals)) throw new Error("stage payload");
        if (ac.signal.aborted) return;
        failures = 0; dataRef.current = d; setData(d); sceneRef.current?.update(d);
      } catch {
        if (ac.signal.aborted) return;
        failures++;
      }
      timer = setTimeout(() => void tick(), nextPollDelay(failures));
    };
    void tick();
    return () => { ac.abort(); clearTimeout(timer); };
  }, [running]);

  // three.js is loaded only when the stage is drawn
  useEffect(() => {
    if (mode !== "live" && mode !== "still") return;
    const canvas = canvasRef.current, labels = labelsRef.current;
    if (!canvas || !labels) return;
    let cancelled = false, prev: number | null = null, msTimer: ReturnType<typeof setTimeout> | undefined;
    const onCount = (n: number) => {
      if (prev !== null && Math.floor(n / 10) > Math.floor(prev / 10)) {
        setMs({ n: Math.floor(n / 10) * 10, on: true });
        clearTimeout(msTimer);
        msTimer = setTimeout(() => setMs((m) => ({ ...m, on: false })), 1600);
      }
      prev = n; setOrders(n);
    };
    import("./scene")
      .then(({ createScene }) => {
        if (cancelled) return;
        const s = createScene(canvas, labels, { still: mode === "still", onCount });
        sceneRef.current = s;
        if (dataRef.current) s.update(dataRef.current);
        s.setRunning(runningRef.current);
      })
      .catch(() => { if (!cancelled) setBroken(true); });
    return () => { cancelled = true; clearTimeout(msTimer); sceneRef.current?.dispose(); sceneRef.current = null; };
  }, [mode]);

  const total = data ? data.cities.reduce((s, c) => s + c.tickets, 0) : null;
  const reach = data ? data.reached : null;
  const shown = view === "static" ? total : orders;
  const league = data ? [...data.cities].sort((a, b) => b.tickets - a.tickets) : [];
  const mx = league[0]?.tickets || 1;

  return (
    <section ref={box} className="ds-stage w-full" style={{ height }} aria-label="Diaspora'dan İstanbul'a canlı bağlantı sahnesi"
      onPointerDown={() => setUsed(true)} onWheel={() => setUsed(true)}>
      {(view === "live" || view === "still") && <>
        <canvas ref={canvasRef} role="img" aria-label="Şehirlerden İstanbul'a mesaj ve satış izleri" />
        <div ref={labelsRef} className="ds-labels" />
      </>}
      <div className="ds-ov ds-title">
        <h2>Diaspora → İstanbul</h2>
        <p>Sarı yaylar satılan biletler, beyaz izler ajanın konuşmaları. Binalar şehrin potansiyeli, yanan pencereler hedefe yaklaşma.</p>
        <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginTop: 18 }}>
          <span className="ds-big">{fmt(shown)}</span>
          <span className="t14" style={{ color: "var(--night-dim)" }}>kurucu bağlandı<br />{fmt(reach)} kişiye ulaşıldı</span>
        </div>
      </div>
      {view === "static" ? (
        data ? (
          <ul className="ds-list">
            {league.map((c) => <li key={c.city}><b style={{ fontWeight: 500 }}>{c.city}</b><span className="mono">{c.tickets} / {c.goal} bilet</span></li>)}
          </ul>
        ) : <p className="ds-list t14" style={{ color: "var(--night-dim)" }}>Sahne verisi bekleniyor…</p>
      ) : view && <>
        <div className="ds-ov ds-glass ds-league">
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <b style={{ fontWeight: 600 }}>{data?.league === "bölge" ? "Bölge ligi" : "Şehir ligi"}</b>
            <span style={{ fontSize: 12, color: "var(--night-dim)" }}>bağlantı</span>
          </div>
          {league.slice(0, 3).map((c, i) => (
            <div className="row" key={c.city}>
              <span style={{ color: "var(--night-dim)" }}>{i + 1}</span><span>{c.city}</span>
              <b className="mono" style={{ fontWeight: 500 }}>{c.tickets}</b>
              <div className="b"><i style={{ width: `${(c.tickets / mx) * 100}%` }} /></div>
            </div>
          ))}
        </div>
        <div className="ds-ov ds-ctl">
          <button type="button" className="ds-glass" aria-label="Yakınlaş" onClick={() => sceneRef.current?.zoomBy(0.6)}><Icon name="plus" size={18} /></button>
          <button type="button" className="ds-glass" aria-label="Uzaklaş" onClick={() => sceneRef.current?.zoomBy(1.6)}><Icon name="minus" size={18} /></button>
          <button type="button" className="ds-glass" aria-label="Görünümü sıfırla" onClick={() => sceneRef.current?.home()}><Icon name="rotate" size={16} /></button>
        </div>
        <div className={`ds-ov ds-glass ds-hint${used ? " used" : ""}`}>
          <b>Sürükle</b> döndür · <b>Kaydır</b> yakınlaş · <b>Sağ tık</b> kaydır · <b>Şehre tıkla</b> odaklan
        </div>
        <div className={`ds-ov ds-ms${ms.on ? " on" : ""}`} aria-live="polite">
          <div>{ms.n}</div><span>kurucu İstanbul&apos;a bağlandı</span>
        </div>
      </>}
    </section>
  );
}
