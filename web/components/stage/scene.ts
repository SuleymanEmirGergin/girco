// Diaspora -> İstanbul stage, style B: each city is a small night building cluster; signals stay the subject.
// Ported from docs/design/diaspora-3d.html; the values there are the reference.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CITIES, IST, hash32, type Signal, type StageData } from "@/lib/stage";
import { newSignals } from "@/lib/poll";
import { landGrid } from "./land";

export type Stage = { update(d: StageData): void; setRunning(on: boolean): void; home(): void; zoomBy(f: number): void; dispose(): void };
export type StageOptions = { still?: boolean; onCount?: (orders: number) => void };

type RGB = [number, number, number];
type ArcOpt = { color: THREE.Color; head: RGB; op: number; size: number; trail: number; linger: number };
type Arc = { line: THREE.Line<THREE.BufferGeometry, THREE.LineBasicMaterial>; pts: THREE.Vector3[]; N: number; t: number; dur: number; onArrive: (() => void) | null; arrived: boolean; o: ArcOpt };
type Pts = THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>;

THREE.ColorManagement.enabled = false; // hex values render as written; must run before the colours below are built

const D = Math.PI / 180, FOV = 35, MAX_TRAILS = 24, SPREAD_S = 5, REPLAY_S = 20, HEADS = 900;
const ACC = new THREE.Color("#FFE45C"), WHITE = new THREE.Color("#FFFFFF"), LAND = new THREE.Color("#3A3A40");
const DIMF = new THREE.Color("#8C8672"), WOFF = new THREE.Color("#1C1B19");
const BODY0 = new THREE.Color("#4A4740"), BODY1 = new THREE.Color("#5C584E"), ROOF0 = new THREE.Color("#7A7566"), ROOF1 = new THREE.Color("#8A8474");
const MSG_OUT: ArcOpt = { color: new THREE.Color("#BFC8D6"), head: [0.85, 0.9, 1], op: 0.28, size: 0.028, trail: 5, linger: 0.5 };
const MSG_IN: ArcOpt = { color: new THREE.Color("#E8E2CC"), head: [1, 0.96, 0.85], op: 0.32, size: 0.03, trail: 6, linger: 0.6 };
const SALE: ArcOpt = { color: ACC, head: [1, 0.97, 0.8], op: 1, size: 0.075, trail: 18, linger: 2.4 };
const ease = (k: number) => (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2);
const esc = (s: string) => s.replace(/[&<>"]/g, (ch) => `&#${ch.charCodeAt(0)};`);

const rng = (seed: number) => { let s = (seed % 2147483646) + 1; return () => (s = (s * 16807) % 2147483647) / 2147483647; };

/** Deterministic scatter around a city, seeded by its name (the API sends no per-lead positions). */
function scatter(name: string, lon: number, lat: number, n: number): [number, number][] {
  const rnd = rng(hash32(name));
  const out: [number, number][] = [];
  for (let k = 0; k < n; k++) {
    const a = rnd() * 6.283, d = Math.sqrt(rnd());
    out.push([lon + Math.cos(a) * d * 3.4, lat + Math.sin(a) * d * 2.4]);
  }
  return out;
}

export function createScene(canvas: HTMLCanvasElement, overlay: HTMLElement, opts: StageOptions = {}): Stage {
  const still = !!opts.still;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setClearColor(0x0b0b0c, 1);
  let W = 1, H = 1;

  // ---------- shared GL helpers ----------
  const mats: THREE.ShaderMaterial[] = [];
  function ptMat(add: boolean, far: number, maxPx: number) {
    const m = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: add ? THREE.AdditiveBlending : THREE.NormalBlending,
      uniforms: { uScale: { value: 1 }, uFar: { value: far }, uMax: { value: maxPx } },
      vertexShader: `uniform float uScale;uniform float uFar;uniform float uMax;attribute vec3 color;attribute float alpha;attribute float size;varying vec3 vC;varying float vA;
        void main(){vC=color;vec4 mv=modelViewMatrix*vec4(position,1.);float z=-mv.z;vA=alpha*(1.-smoothstep(uFar*.55,uFar,z));gl_PointSize=min(size*uScale/z,uMax);gl_Position=projectionMatrix*mv;}`,
      fragmentShader: `varying vec3 vC;varying float vA;void main(){float r=length(gl_PointCoord-.5);float a=smoothstep(.5,.3,r)*vA;if(a<.004)discard;gl_FragColor=vec4(vC,a);}`,
    });
    m.userData.maxPx = maxPx; mats.push(m); return m;
  }
  function pointsGeo(n: number) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    g.setAttribute("alpha", new THREE.BufferAttribute(new Float32Array(n), 1));
    g.setAttribute("size", new THREE.BufferAttribute(new Float32Array(n), 1));
    return g;
  }
  function makePoints(n: number, add: boolean, far = 100, maxPx = 64): Pts {
    const p = new THREE.Points(pointsGeo(n), ptMat(add, far, maxPx)); p.frustumCulled = false; return p;
  }
  const attrs = (p: Pts) => p.geometry.attributes as Record<"position" | "color" | "alpha" | "size", THREE.BufferAttribute>;
  const touch = (p: Pts) => { const a = attrs(p); a.position.needsUpdate = a.color.needsUpdate = a.alpha.needsUpdate = a.size.needsUpdate = true; };
  function fillStatic(points: Pts, list: THREE.Vector3[], color: THREE.Color, alpha: number, size: number) {
    const a = attrs(points);
    list.forEach((p, i) => { a.position.setXYZ(i, p.x, p.y, p.z); a.color.setXYZ(i, color.r, color.g, color.b); a.alpha.setX(i, alpha); a.size.setX(i, size); });
  }
  function glow(stops: [number, string][], scale: number) {
    const c = document.createElement("canvas"); c.width = c.height = 256;
    const x = c.getContext("2d")!, g = x.createRadialGradient(128, 128, 0, 128, 128, 128);
    stops.forEach(([o, col]) => g.addColorStop(o, col)); x.fillStyle = g; x.fillRect(0, 0, 256, 256);
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
    s.scale.setScalar(scale); return s;
  }

  // ---------- scene ----------
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(FOV, 1, 0.03, 60);
  const k = 0.034, P = (lon: number, lat: number, y = 0) => new THREE.Vector3((lon + 33) * k, y, -(lat - 40) * k * 1.2);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x1a1a1e, 1.25));
  const sun = new THREE.DirectionalLight(0xffffff, 1.5); sun.position.set(-2, 5, 3); scene.add(sun);
  const land = landGrid().map(([lon, lat]) => P(lon, lat, 0));
  const lp = makePoints(land.length, false, 16, 4); fillStatic(lp, land, LAND, 1, 0.0125); scene.add(lp);

  const NC = CITIES.length, cityIdx = new Map(CITIES.map((c, i) => [c.name, i]));
  const founders = new Array<number>(NC).fill(0), goals = new Array<number>(NC).fill(0), tickets = new Array<number>(NC).fill(0);
  const pending = new Array<number>(NC).fill(0), freshT = new Array<number>(NC).fill(9);
  const shownTickets = (ci: number) => Math.max(0, tickets[ci] - pending[ci]);
  const fresh = (ci: number) => { const e = Math.max(0, 1 - freshT[ci] / 1.2); return e * e; }; // ~1.2 s ease-out sale flash
  const U = 0.017, flat = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));

  // lead dots (rebuilt when a city's founder count changes); first `shownTickets` dots of a city are sold
  const lpts = makePoints(0, false, 16, 7); scene.add(lpts);
  let dotStart: number[] = new Array(NC).fill(0), dotPos: THREE.Vector3[] = [], flash = new Float32Array(0);

  // city footprint: soft disc + rim sized by founders; invisible hit cylinder for hover / click
  const discM = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.045, depthWrite: false });
  const rimM = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.09, depthWrite: false, side: THREE.DoubleSide });
  const discG = new THREE.CircleGeometry(1, 48), rimG = new THREE.RingGeometry(0.97, 1, 64);
  const hitM = new THREE.MeshBasicMaterial({ visible: false }), hitG = new THREE.CylinderGeometry(0.075, 0.075, 1, 10).translate(0, 0.5, 0);

  // building cluster per city: 4-10 boxes, count and height by founders, lit windows = share of the goal reached.
  // One InstancedMesh each for bodies, roofs and windows across all cities; hover / click still use the hit cylinders.
  const MAXB = 10, WROWS = 6, YAX = new THREE.Vector3(0, 1, 0);
  const boxG = new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0), bldM = new THREE.MeshLambertMaterial({ color: 0xffffff, flatShading: true });
  const bodyIM = new THREE.InstancedMesh(boxG, bldM, NC * MAXB), roofIM = new THREE.InstancedMesh(boxG, bldM, NC * MAXB);
  const winIM = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial({ color: 0xffffff }), NC * MAXB * 4 * WROWS);
  for (const m of [bodyIM, roofIM, winIM]) { m.setColorAt(0, WOFF); m.count = 0; m.frustumCulled = false; scene.add(m); }
  const plans = CITIES.map((c) => {
    const rnd = rng(hash32(c.name + "/b")), rot = rnd() * Math.PI, slots: number[][] = [];
    for (let i = -2; i <= 2; i++) for (let j = -2; j <= 2; j++) slots.push([i, j, Math.hypot(i, j) + rnd() * 1.1]);
    slots.sort((p, q) => p[2] - q[2]);
    const blds = slots.slice(0, MAXB).map(([i, j], s) => ({
      x: i + (rnd() - 0.5) * 0.25, z: j + (rnd() - 0.5) * 0.25, w: 0.56 + 0.24 * rnd(), d: 0.56 + 0.24 * rnd(),
      hf: s ? 0.28 + 0.62 * rnd() * (1 - (s / MAXB) * 0.5) : 1, tone: rnd(),
    }));
    return { q: new THREE.Quaternion().setFromAxisAngle(YAX, rot), rot, blds };
  });
  const m4 = new THREE.Matrix4(), fq = new THREE.Quaternion(), bp = new THREE.Vector3(), wp = new THREE.Vector3(), sv = new THREE.Vector3(), bc = new THREE.Color();

  const ist = P(IST.lon, IST.lat, 0);
  const chanCurve = (from: THREE.Vector3, lift = 1) => {
    const d = from.distanceTo(ist), mid = from.clone().add(ist).multiplyScalar(0.5); mid.y = (0.32 + d * 0.2) * lift;
    return new THREE.QuadraticBezierCurve3(from, mid, ist.clone().setY(0.02));
  };

  const cities = CITIES.map((c, ci) => {
    const base = P(c.lon, c.lat), foot = P(c.lon, c.lat, 0.001);
    const disc = new THREE.Mesh(discG, discM); disc.position.copy(foot); disc.quaternion.copy(flat);
    const rim = new THREE.Mesh(rimG, rimM); rim.position.copy(foot).setY(0.0015); rim.quaternion.copy(flat);
    const hit = new THREE.Mesh(hitG, hitM); hit.position.copy(foot); hit.userData.ci = ci;
    scene.add(disc, rim, hit);
    // standing channel to İstanbul
    const curve = chanCurve(P(c.lon, c.lat, 0.005)), pts = curve.getPoints(64);
    const m = new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.07, depthWrite: false, blending: THREE.AdditiveBlending });
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), m); line.frustumCulled = false; scene.add(line);
    return { c, base, disc, rim, hit, w: 0.8, h: 0, top: 0.012, b0: 0, nb: 0, win: [] as number[], nOn: -1, f: -1, curve, pts, m, hot: 0, k: 2 };
  });
  const top = (ci: number) => cities[ci].top;

  function buildClusters() {
    let nb = 0, nw = 0;
    cities.forEach((it, ci) => {
      const t = Math.min(1, Math.sqrt(founders[ci] / 120)), plan = plans[ci], sp = 0.021 * it.w, count = 4 + Math.round(6 * t);
      it.top = Math.max(0.012, Math.min(0.03 + 0.14 * t, goals[ci] * U * 2)); // never taller than 2x the old tube
      it.hit.scale.y = it.top + 0.1; it.b0 = nb; it.nb = count; it.nOn = -1;
      const win: number[] = [];
      for (const b of plan.blds.slice(0, count)) {
        const h = it.top * b.hf, w = b.w * sp, d = b.d * sp;
        bp.set(b.x * sp, 0, b.z * sp).applyQuaternion(plan.q).add(it.base);
        bodyIM.setMatrixAt(nb, m4.compose(bp, plan.q, sv.set(w, h, d))); bodyIM.setColorAt(nb, bc.copy(BODY0).lerp(BODY1, b.tone));
        roofIM.setMatrixAt(nb, m4.compose(wp.copy(bp).setY(h), plan.q, sv.set(w * 1.08, 0.004, d * 1.08))); nb++;
        const rows = Math.min(WROWS, Math.max(1, Math.floor(h / 0.016))), step = h / (rows + 1);
        for (let f = 0; f < 4; f++) {
          fq.setFromAxisAngle(YAX, plan.rot + (f * Math.PI) / 2);
          const half = (f % 2 ? w : d) / 2 + 0.0006, fw = (f % 2 ? d : w) * 0.4;
          for (let r = 0; r < rows; r++) {
            winIM.setMatrixAt(nw, m4.compose(wp.set(0, step * (r + 0.8), half).applyQuaternion(fq).add(bp), fq, sv.set(fw, step * 0.45, 0.001)));
            win.push(nw++);
          }
        }
      }
      // fixed per-city lighting order, keyed by local index so other cities' changes don't reshuffle it
      it.win = win.map((wi, k) => [hash32(it.c.name + k), wi]).sort((p, q) => p[0] - q[0]).map((p) => p[1]);
    });
    bodyIM.count = roofIM.count = nb; winIM.count = nw;
    for (const m of [bodyIM, roofIM, winIM]) m.instanceMatrix.needsUpdate = true;
    bodyIM.instanceColor!.needsUpdate = true;
  }

  const flowPts = makePoints(0, true, 16, 5); scene.add(flowPts);
  let phase = new Float32Array(0);

  let built = false;
  function layout(d: StageData) {
    let changed = !built;
    built = true;
    for (const s of d.cities) {
      const ci = cityIdx.get(s.city); if (ci === undefined) continue;
      const n = Math.max(0, Math.floor(Number(s.founders) || 0));
      if (n !== founders[ci]) { founders[ci] = n; changed = true; }
      goals[ci] = Math.max(0, Number(s.goal) || 0); tickets[ci] = Math.max(0, Number(s.tickets) || 0);
      pending[ci] = Math.min(pending[ci], tickets[ci]);
    }
    cities.forEach((it, ci) => {
      const n = founders[ci], rr = 0.035 + Math.sqrt(n) * 0.0045;
      it.disc.scale.setScalar(rr); it.rim.scale.setScalar(rr);
      it.w = 0.8 + Math.sqrt(n / 120) * 0.7;
      it.k = 2 + Math.round(Math.sqrt(n) / 2);
    });
    if (!changed) return;
    buildClusters();
    dotPos = []; dotStart = [];
    CITIES.forEach((c, ci) => { dotStart.push(dotPos.length); for (const [lon, lat] of scatter(c.name, c.lon, c.lat, founders[ci])) dotPos.push(P(lon, lat, 0.004)); });
    flash = new Float32Array(dotPos.length);
    lpts.geometry.dispose(); lpts.geometry = pointsGeo(dotPos.length);
    const a = attrs(lpts); dotPos.forEach((p, i) => a.position.setXYZ(i, p.x, p.y, p.z));
    const nflow = cities.reduce((s, it) => s + it.k, 0);
    flowPts.geometry.dispose(); flowPts.geometry = pointsGeo(nflow);
    phase = Float32Array.from({ length: nflow }, () => Math.random());
  }
  layout({ simDay: 0, league: "şehir", cities: [], signals: [], reached: 0 }); // empty-city scales until the first poll lands

  function leadVisuals() {
    const a = attrs(lpts), base = 0.016;
    CITIES.forEach((_, ci) => {
      const sold = shownTickets(ci);
      for (let j = 0; j < founders[ci]; j++) {
        const i = dotStart[ci] + j, f = flash[i];
        if (j < sold) { a.color.setXYZ(i, ACC.r, ACC.g, ACC.b); a.alpha.setX(i, 1); a.size.setX(i, base * 1.7 * (1 + f * 1.2)); }
        else { a.color.setXYZ(i, 1, 1, 1); a.alpha.setX(i, 0.2 + f * 0.75); a.size.setX(i, base * (1 + f * 1.3)); }
      }
    });
    touch(lpts);
  }

  const col = new THREE.Color(), fv = new THREE.Vector3();
  function flowUpdate(dt: number) {
    const a = attrs(flowPts); let n = 0;
    for (const ch of cities) {
      ch.hot = Math.max(0, ch.hot - dt * 0.45);
      ch.m.opacity = 0.07 + ch.hot * 0.5; ch.m.color.copy(WHITE).lerp(ACC, ch.hot);
      for (let j = 0; j < ch.k && n < phase.length; j++, n++) {
        if (!still) phase[n] = (phase[n] + dt * (0.11 + ch.hot * 0.35)) % 1;
        const u = phase[n] * 64, i = Math.floor(u);
        fv.lerpVectors(ch.pts[i], ch.pts[Math.min(64, i + 1)], u - i);
        const c = ch.hot > 0.05 ? col.copy(WHITE).lerp(ACC, ch.hot) : WHITE;
        a.position.setXYZ(n, fv.x, fv.y, fv.z); a.color.setXYZ(n, c.r, c.g, c.b);
        a.alpha.setX(n, (0.22 + ch.hot * 0.6) * Math.sin(phase[n] * Math.PI)); a.size.setX(n, 0.014 + ch.hot * 0.012);
      }
    }
    touch(flowPts);
  }

  function clustersUpdate(dt: number) {
    let dirty = false;
    cities.forEach((it, ci) => {
      const frac = goals[ci] ? Math.min(1, shownTickets(ci) / goals[ci]) : 0;
      it.h += (frac - it.h) * Math.min(1, dt * 4);
      const on = Math.round(it.h * it.win.length), f = fresh(ci);
      if (on === it.nOn && f === it.f) return;
      it.nOn = on; it.f = f; dirty = true;
      // a sale lights windows and roofs for a moment, then the cluster sinks back into the background
      it.win.forEach((wi, k) => winIM.setColorAt(wi, bc.copy(k < on ? DIMF : WOFF).lerp(ACC, f)));
      for (let k = 0; k < it.nb; k++) roofIM.setColorAt(it.b0 + k, bc.copy(ROOF0).lerp(ROOF1, plans[ci].blds[k].tone).lerp(ACC, f));
    });
    if (dirty) winIM.instanceColor!.needsUpdate = roofIM.instanceColor!.needsUpdate = true;
  }

  // İstanbul: beam, glow, ground ring
  const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.004, 0.004, 0.42, 12).translate(0, 0.21, 0), new THREE.MeshBasicMaterial({ color: ACC, transparent: true, opacity: 0.7 }));
  beam.position.copy(ist); scene.add(beam);
  const beamGlow = glow([[0, "rgba(255,236,140,.75)"], [0.22, "rgba(255,228,92,.25)"], [1, "rgba(0,0,0,0)"]], 0.6); beamGlow.position.copy(ist).setY(0.05); scene.add(beamGlow);
  const pulseG = new THREE.RingGeometry(0.86, 1, 72);
  const ring = new THREE.Mesh(pulseG, new THREE.MeshBasicMaterial({ color: ACC, transparent: true, opacity: 0.5, side: THREE.DoubleSide }));
  ring.position.copy(ist).setY(0.002); ring.quaternion.copy(flat); ring.scale.setScalar(0.07); scene.add(ring);

  // ---------- trails (arcs with a comet head) and pulses ----------
  const heads = makePoints(HEADS, true); scene.add(heads);
  let arcs: Arc[] = [];
  function addArc(curve: THREE.Curve<THREE.Vector3>, onArrive: (() => void) | null, dur: number, o: ArcOpt) {
    const N = 90, pts = curve.getPoints(N), g = new THREE.BufferGeometry().setFromPoints(pts); g.setDrawRange(0, 0);
    const line = new THREE.Line(g, new THREE.LineBasicMaterial({ color: o.color, transparent: true, opacity: o.op, depthWrite: false, blending: THREE.AdditiveBlending }));
    line.frustumCulled = false; scene.add(line); arcs.push({ line, pts, N, t: 0, dur, onArrive, arrived: false, o });
  }
  function arcsUpdate(dt: number) {
    const a = attrs(heads); let h = 0;
    arcs = arcs.filter((r) => {
      r.t += dt; const kk = Math.min(1, r.t / r.dur), i = Math.floor(ease(kk) * r.N), o = r.o;
      r.line.geometry.setDrawRange(0, Math.max(2, i + 1));
      if (kk < 1) for (let j = 0; j <= o.trail && h < HEADS; j++) {
        const p = r.pts[Math.max(0, i - j * 2)], f = 1 - j / (o.trail + 1);
        a.position.setXYZ(h, p.x, p.y, p.z); a.color.setXYZ(h, ...o.head); a.alpha.setX(h, f * (j ? 0.55 : 1)); a.size.setX(h, o.size * (j ? 0.35 + f * 0.45 : 1)); h++;
      }
      if (kk >= 1 && !r.arrived) { r.arrived = true; r.onArrive?.(); }
      if (kk >= 1) {
        const f = 1 - (r.t - r.dur) / o.linger; r.line.material.opacity = o.op * Math.max(0, f);
        if (f <= 0) { scene.remove(r.line); r.line.geometry.dispose(); r.line.material.dispose(); return false; }
      }
      return true;
    });
    for (; h < HEADS; h++) a.alpha.setX(h, 0);
    touch(heads);
  }
  let pulses: { m: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>; t: number }[] = [];
  function pulsesUpdate(dt: number) {
    pulses = pulses.filter((p) => {
      p.t += dt; const kk = p.t / 1.3; p.m.scale.setScalar(0.42 * (0.15 + kk * 1.9)); p.m.material.opacity = 0.85 * (1 - kk);
      if (kk >= 1) { scene.remove(p.m); p.m.material.dispose(); return false; } return true;
    });
  }

  // ---------- signals ----------
  let seen = new Set<string>(), primed = false, clock = 0, beat = 0, lastCount = -1;
  const queue: { at: number; s: Signal }[] = [];
  const reportCount = () => {
    const n = cities.reduce((s, _, ci) => s + shownTickets(ci), 0);
    if (n !== lastCount) { lastCount = n; opts.onCount?.(n); }
  };
  const leadDot = (ci: number, leadId: string) => (founders[ci] ? dotStart[ci] + (hash32(leadId) % founders[ci]) : -1);
  function arrive(ci: number, dot: number) {
    pending[ci] = Math.max(0, pending[ci] - 1); freshT[ci] = 0; beat = 1;
    if (dot >= 0) flash[dot] = 1;
    reportCount(); refreshLabels();
  }
  function launch(s: Signal) {
    const ci = cityIdx.get(s.city); if (ci === undefined) return;
    const dot = leadDot(ci, s.lead_id), to = dot >= 0 ? dotPos[dot].clone().setY(0.005) : P(CITIES[ci].lon, CITIES[ci].lat, 0.005);
    if (s.kind === "sale") {
      if (arcs.length >= MAX_TRAILS) { arrive(ci, dot); return; }
      const ch = cities[ci]; ch.hot = 1;
      addArc(chanCurve(to, 1.08), () => {
        arrive(ci, dot);
        const m = new THREE.Mesh(pulseG, new THREE.MeshBasicMaterial({ color: ACC, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false }));
        m.position.copy(ist).setY(0.004); m.quaternion.copy(flat); scene.add(m); pulses.push({ m, t: 0 });
      }, 1.3 + ch.curve.v0.distanceTo(ist) * 0.22, SALE);
      return;
    }
    if (arcs.length >= MAX_TRAILS) return;
    if (dot >= 0) flash[dot] = 1;
    // agent writes from İstanbul (out); the lead answers back along the same path (in)
    const d = to.distanceTo(ist), mid = to.clone().add(ist).multiplyScalar(0.5), from = ist.clone().setY(0.02);
    mid.y = 0.18 + d * 0.13;
    if (s.kind === "out") addArc(new THREE.QuadraticBezierCurve3(from, mid, to), null, 0.9 + d * 0.12, MSG_OUT);
    else addArc(new THREE.QuadraticBezierCurve3(to, mid.setY(mid.y * 1.15), from), null, 0.9 + d * 0.12, MSG_IN);
  }

  // ---------- labels (HTML, so typography stays the site's) and info card ----------
  const v3 = new THREE.Vector3();
  const mkLabel = (name: string, cls: string) => {
    const el = document.createElement("div"); el.className = "ds-lab " + cls;
    el.innerHTML = `<b>${esc(name)}</b>`; overlay.appendChild(el);
    const span = cls ? null : el.appendChild(document.createElement("span"));
    span?.classList.add("mono");
    return { el, span };
  };
  const istLabel = { ...mkLabel("İstanbul", "ist"), ci: -1, on: true, world: (v: THREE.Vector3) => v.copy(ist).setY(0.5) };
  const cityLabels = CITIES.map((c, ci) => ({ ...mkLabel(c.name, ""), ci, on: false, world: (v: THREE.Vector3) => v.copy(P(c.lon, c.lat, top(ci) + 0.045)) }));
  const labels = [istLabel, ...cityLabels]; // İstanbul first so it always wins a collision
  function refreshLabels() {
    const topSet = new Set(CITIES.map((_, ci) => ci).sort((a, b) => shownTickets(b) - shownTickets(a)).slice(0, 6));
    cityLabels.forEach((L) => { L.on = topSet.has(L.ci); if (L.span) L.span.textContent = String(shownTickets(L.ci)); });
  }
  function placeLabels() {
    const placed: [number, number][] = [];
    for (const L of labels) {
      if (!L.on) { L.el.style.opacity = "0"; continue; }
      L.world(v3); v3.project(camera);
      const x = (v3.x + 1) / 2 * W, y = (1 - v3.y) / 2 * H;
      L.el.style.transform = `translate(${x - 2.5}px,${y}px) translateY(-50%)`;
      // the .ds-league panel covers the bottom-left corner
      const show = v3.z < 1 && !(x < 300 && y > H - 240) && !placed.some((q) => Math.abs(q[0] - x) < 90 && Math.abs(q[1] - y) < 16);
      if (show) placed.push([x, y]);
      L.el.style.opacity = show ? "1" : "0";
    }
  }
  const tip = document.createElement("div"); tip.className = "ds-tip"; overlay.appendChild(tip);
  function showTip(ci: number, x: number, y: number) {
    const c = CITIES[ci], won = shownTickets(ci), n = founders[ci], gl = goals[ci];
    const bar = gl ? Math.min(100, (won / gl) * 100) : 0, conv = n ? `%${Math.round((won / n) * 100)}` : "–";
    tip.innerHTML = `<b>${esc(c.name)}</b><div class="tr"><span>Bilet</span><b class="mono">${won}</b></div><div class="tr"><span>Hedef</span><b class="mono">${gl}</b></div>`
      + `<div class="bar"><i style="width:${bar}%"></i></div><div class="tr"><span>Kurucu</span><b class="mono">${n}</b></div>`
      + `<div class="tr"><span>Dönüşüm</span><b class="mono">${conv}</b></div><small>Odaklanmak için tıkla</small>`;
    tip.style.transform = `translate(${x + 16}px,${y + 16}px)`; tip.classList.add("on");
  }

  // ---------- interaction: orbit, zoom to cursor, pan on the ground, hover, click to focus ----------
  const controls = new OrbitControls(camera, canvas);
  Object.assign(controls, { enableDamping: true, dampingFactor: 0.08, zoomToCursor: true, screenSpacePanning: false, minDistance: 0.35, maxDistance: 8, minPolarAngle: 0.1, maxPolarAngle: 1.36, rotateSpeed: 0.6, zoomSpeed: 0.9 });
  const HOME = { pos: new THREE.Vector3(0, 3.05, 4.5), tgt: new THREE.Vector3(0, 0.1, -0.3) };
  camera.position.copy(HOME.pos); controls.target.copy(HOME.tgt); camera.lookAt(HOME.tgt);
  let user = false, swayT = 0, hover = -1, down: [number, number] | null = null;
  let fly: { p0: THREE.Vector3; t0: THREE.Vector3; p1: THREE.Vector3; t1: THREE.Vector3; t: number; dur: number; after: () => void } | null = null;
  const onStart = () => { user = true; fly = null; };
  controls.addEventListener("start", onStart);
  const flyTo = (pos: THREE.Vector3, tgt: THREE.Vector3, dur: number, after: () => void) => { fly = { p0: camera.position.clone(), t0: controls.target.clone(), p1: pos, t1: tgt, t: 0, dur, after }; };
  const focus = (ci: number) => { const c = CITIES[ci], tgt = P(c.lon, c.lat, top(ci) / 2 + 0.02); flyTo(tgt.clone().add(new THREE.Vector3(0.35, 0.55, 0.75)), tgt, 1.1, () => (user = true)); };
  const home = () => flyTo(HOME.pos.clone(), HOME.tgt.clone(), 1.2, () => { user = false; swayT = 0; });
  const zoomBy = (f: number) => {
    const off = camera.position.clone().sub(controls.target).multiplyScalar(f);
    off.setLength(THREE.MathUtils.clamp(off.length(), controls.minDistance, controls.maxDistance));
    flyTo(controls.target.clone().add(off), controls.target.clone(), 0.45, () => (user = true));
  };
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), hits = cities.map((c) => c.hit);
  const mouse = { x: 0, y: 0, tx: 0, ty: 0 };
  const onMove = (e: PointerEvent) => {
    const rc = canvas.getBoundingClientRect(), px = e.clientX - rc.left, py = e.clientY - rc.top;
    mouse.tx = (px / rc.width) * 2 - 1; mouse.ty = (py / rc.height) * 2 - 1;
    ndc.set(mouse.tx, -mouse.ty); ray.setFromCamera(ndc, camera);
    const hit = ray.intersectObjects(hits)[0]; hover = hit ? (hit.object.userData.ci as number) : -1;
    canvas.style.cursor = hover >= 0 ? "pointer" : down ? "grabbing" : "grab";
    if (hover >= 0) showTip(hover, px, py); else tip.classList.remove("on");
  };
  const onLeave = () => { tip.classList.remove("on"); hover = -1; mouse.tx = mouse.ty = 0; };
  const onDown = (e: PointerEvent) => { down = [e.clientX, e.clientY]; };
  const onUp = (e: PointerEvent) => { if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5 && hover >= 0) focus(hover); down = null; };
  const onDbl = () => { if (hover < 0) home(); };
  canvas.addEventListener("pointermove", onMove); canvas.addEventListener("pointerleave", onLeave);
  canvas.addEventListener("pointerdown", onDown); canvas.addEventListener("pointerup", onUp); canvas.addEventListener("dblclick", onDbl);
  canvas.style.cursor = "grab";

  function resize() {
    W = canvas.clientWidth || 1; H = canvas.clientHeight || 1; renderer.setSize(W, H, false);
    camera.aspect = W / H; camera.updateProjectionMatrix();
    const sc = (renderer.getPixelRatio() * H) / (2 * Math.tan((FOV / 2) * D));
    mats.forEach((m) => { m.uniforms.uScale.value = sc; m.uniforms.uMax.value = m.userData.maxPx * renderer.getPixelRatio(); });
  }
  const ro = new ResizeObserver(resize); ro.observe(canvas); resize();

  function step(dt: number) {
    clock += dt; const t = still ? 0 : clock;
    while (queue.length && queue[0].at <= clock) launch(queue.shift()!.s);
    mouse.x += (mouse.tx - mouse.x) * Math.min(1, dt * 3); mouse.y += (mouse.ty - mouse.y) * Math.min(1, dt * 3);
    if (fly) {
      fly.t += dt; const e = ease(Math.min(1, fly.t / fly.dur));
      camera.position.lerpVectors(fly.p0, fly.p1, e); controls.target.lerpVectors(fly.t0, fly.t1, e); camera.lookAt(controls.target);
      if (fly.t >= fly.dur) { const a = fly.after; fly = null; a(); }
    } else if (user) controls.update();
    else if (still) { camera.position.copy(HOME.pos); controls.target.copy(HOME.tgt); camera.lookAt(HOME.tgt); }
    else {
      swayT += dt; const rr = Math.min(1, swayT);
      camera.position.set(HOME.pos.x + Math.sin(swayT * 0.06) * 1.1 + mouse.x * 0.5 * rr, HOME.pos.y - mouse.y * 0.35 * rr, HOME.pos.z);
      controls.target.copy(HOME.tgt); camera.lookAt(HOME.tgt);
    }
    for (let i = 0; i < NC; i++) freshT[i] += dt;
    for (let i = 0; i < flash.length; i++) if (flash[i] > 0) flash[i] = Math.max(0, flash[i] - dt * 0.8);
    beat = Math.max(0, beat - dt * 1.4); beam.material.opacity = 0.55 + beat * 0.45; beamGlow.scale.setScalar(0.5 + beat * 0.5 + Math.sin(t * 2.4) * 0.04);
    clustersUpdate(dt); leadVisuals(); flowUpdate(dt); arcsUpdate(dt); pulsesUpdate(dt);
    renderer.render(scene, camera); placeLabels();
  }

  let raf = 0, last = 0;
  const frame = (now: number) => { raf = requestAnimationFrame(frame); const dt = last ? Math.min(0.05, (now - last) / 1000) : 0; last = now; step(dt); };
  refreshLabels();

  return {
    update(d) {
      layout(d);
      const fresh = newSignals(seen, d.signals);
      // the API returns a sliding window of the newest signals, so ids that left it never come back
      seen = new Set(d.signals.map((s) => s.id));
      if (!still) {
        // first load replays the existing window (newest MAX_TRAILS) over REPLAY_S so a finished sim is still alive
        const batch = primed ? fresh : fresh.slice(-MAX_TRAILS), span = primed ? SPREAD_S : REPLAY_S;
        batch.forEach((s, i) => {
          queue.push({ at: clock + (i * span) / batch.length, s });
          const ci = cityIdx.get(s.city);
          if (s.kind === "sale" && ci !== undefined) pending[ci] = Math.min(tickets[ci], pending[ci] + 1);
        });
      }
      primed = true;
      reportCount(); refreshLabels();
    },
    setRunning(on) {
      if (on && !raf) { last = 0; raf = requestAnimationFrame(frame); }
      else if (!on && raf) { cancelAnimationFrame(raf); raf = 0; }
    },
    home,
    zoomBy,
    dispose() {
      cancelAnimationFrame(raf); raf = 0; ro.disconnect();
      canvas.removeEventListener("pointermove", onMove); canvas.removeEventListener("pointerleave", onLeave);
      canvas.removeEventListener("pointerdown", onDown); canvas.removeEventListener("pointerup", onUp); canvas.removeEventListener("dblclick", onDbl);
      controls.removeEventListener("start", onStart); controls.dispose();
      bodyIM.dispose(); roofIM.dispose(); winIM.dispose();
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        for (const mat of ([] as THREE.Material[]).concat(m.material ?? [])) { (mat as THREE.SpriteMaterial).map?.dispose(); mat.dispose(); }
      });
      renderer.dispose(); overlay.replaceChildren();
    },
  };
}
