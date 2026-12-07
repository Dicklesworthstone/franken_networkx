/**
 * Euler's city: Kaliningrad's streets (Königsberg, where graph theory began) with FrankenNetworkX answering live.
 * A worker (src/client/city-worker.ts) runs the engine; this module draws. The map is three stacked canvases: the
 * streets and water (drawn when the view changes), the current answer (drawn when it changes), and the moving
 * frontier (drawn only while a route animates). Nothing runs while the picture is still.
 */
import meta from "../data/city.json";
import { colourDistricts, decodeCity, districtName, incidence, junctionName, nearestFinder, type City, type Shape } from "./city-data";
import { $, clamp, loop, reduced, seg } from "./lib";

type Mode = "route" | "busy" | "cuts" | "districts";
const LIME = "#b5ec5c";
const RUST = "#ff8f57";
const GOLD = "#f2c94c";
const CORAL = "#ff7a8a";
/** The streets Dijkstra settled on its way to a route's end. */
const SETTLED = "rgba(181,236,92,.48)";
const DISTRICT = ["#b5ec5c", "#5cc8ff", "#ff8f57", "#ab9dff", "#f2c94c", "#4fe3c1", "#ff7a8a", "#e7a8ff", "#9fe8ff", "#ffd29e", "#86e08a", "#ffa8c5"];
/** Betweenness heat, coolest to hottest: colour and width in CSS pixels. */
const HEAT: [string, number][] = [
  ["rgba(70,100,150,.45)", 0.6],
  ["#3a5684", 0.8],
  ["#5b5c9f", 1],
  ["#8d5e9d", 1.25],
  ["#c8657f", 1.55],
  ["#ff8f57", 1.95],
  ["#f2c94c", 2.5],
  ["#fff1c2", 3.1],
];
const NX = meta.networkx;
// One formatter per precision, made once: toLocaleString builds a new one on every call.
const FORMATS = [0, 1, 2].map((d) => new Intl.NumberFormat("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
const fmt = (v: number, digits = 0) => FORMATS[digits]!.format(v);
const ms = (us: number) => (us < 100 ? "<0.1" : us < 1000 ? (us / 1000).toFixed(2) : fmt(us / 1000, us < 10_000 ? 2 : us < 100_000 ? 1 : 0));
const pct = (v: number) => `${(v * 100).toFixed(v < 0.01 ? 2 : 1)}%`;
const km = (m: number) => `${(m / 1000).toFixed(2)} km`;
const escapeHtml = (s: string) => s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

interface RouteAnswer {
  s: number;
  t: number;
  nodes: Int32Array;
  dist: Float64Array;
  pred: Int32Array;
  path: number[];
  length: number;
  us: number;
  order: string;
}
interface BusyAnswer {
  done: number;
  total: number;
  scores: Float64Array;
  us: number;
  final: boolean;
}
interface CutsAnswer {
  bridges: [number, number][];
  points: number[];
  cutOff: Int32Array;
  us: number;
  digest: { bridges: string; points: string };
}
interface DistrictsAnswer {
  groups: number[][];
  us: number;
  digest: string;
}

/** The shapes of a set of streets (by edge index) as one path, in metres. */
function streetsPath(c: City, edges: Iterable<number>) {
  const p = new Path2D();
  const { off, px, py } = c.geom;
  for (const e of edges) {
    p.moveTo(px[off[e]!]!, py[off[e]!]!);
    for (let k = off[e]! + 1; k < off[e + 1]!; k++) p.lineTo(px[k]!, py[k]!);
  }
  return p;
}
/** Every shape in a Shape list, open or closed. */
function shapesPath(s: Shape, close = false, only?: (i: number) => boolean) {
  const p = new Path2D();
  for (let i = 0; i + 1 < s.off.length; i++) {
    if (only && !only(i)) continue;
    p.moveTo(s.px[s.off[i]!]!, s.py[s.off[i]!]!);
    for (let k = s.off[i]! + 1; k < s.off[i + 1]!; k++) p.lineTo(s.px[k]!, s.py[k]!);
    if (close) p.closePath();
  }
  return p;
}

export default async function mount(root: HTMLElement) {
  const stage = $(root, "[data-stage]");
  const layers = $(root, "[data-layers]");
  const canvases = {
    base: $<HTMLCanvasElement>(root, 'canvas[data-layer="base"]'),
    over: $<HTMLCanvasElement>(root, 'canvas[data-layer="over"]'),
    fx: $<HTMLCanvasElement>(root, 'canvas[data-layer="fx"]'),
  };
  const ctx = {
    base: canvases.base.getContext("2d")!,
    over: canvases.over.getContext("2d")!,
    fx: canvases.fx.getContext("2d")!,
  };
  const out = {
    call: $(root, "[data-call]"),
    lead: $(root, "[data-lead]"),
    note: $(root, "[data-note]"),
    rank: $(root, "[data-rank]"),
    ms: $(root, "[data-ms]"),
    verdict: $(root, "[data-verdict]"),
    progress: $(root, "[data-progress]"),
    hint: $(root, "[data-hint]"),
    tip: $(root, "[data-tip]"),
  };
  const bar = $(out.progress, "i");
  const touch = matchMedia("(hover: none)").matches;
  out.lead.textContent = "Loading the city…";

  /* ---------- The map, the worker ---------- */
  const url = (name: string) => document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content;
  const [dataUrl, engineUrl, workerUrl] = [url("fnx-city"), url("fnx-engine"), url("city-worker")];
  if (!dataUrl || !engineUrl || !workerUrl) throw Error("This page has no address for the city, the engine or its worker.");
  const bytes = new Uint8Array(await (await fetch(dataUrl)).arrayBuffer());
  // The figure mounts while the reader may still be scrolling toward it, so its setup runs in short tasks, with the
  // page free to draw a frame between each.
  const pause = () => new Promise<void>((r) => setTimeout(r, 0));
  await pause();
  const c = decodeCity(bytes);
  await pause();
  const inc = incidence(c);
  const nearest = nearestFinder(c);
  await pause();
  const edgeOf = new Map<number, number>();
  for (let e = 0; e < c.m; e++) edgeOf.set(c.u[e]! * c.n + c.v[e]!, e), edgeOf.set(c.v[e]! * c.n + c.u[e]!, e);
  const edgeBetween = (a: number, b: number) => edgeOf.get(a * c.n + b) ?? -1;
  await pause();

  // The streets and water, built once in metres; the view's transform places them.
  const streets: Path2D[] = [];
  for (const k of [0, 1, 2, 3]) {
    streets.push(streetsPath(c, Array.from({ length: c.m }, (_, e) => e).filter((e) => c.cls[e] === k)));
    await pause();
  }
  const paths = {
    water: (() => {
      const p = new Path2D();
      for (const w of c.water) p.addPath(shapesPath(w, true));
      return p;
    })(),
    rivers: shapesPath(c.rivers),
    extras: shapesPath(c.extras),
    streets,
    bridges: shapesPath(c.bridges, false, (i) => !c.bridgeOnto[i]),
    onto: shapesPath(c.bridges, false, (i) => c.bridgeOnto[i] === 1),
    island: (() => {
      const p = new Path2D();
      meta.island.forEach(([x, y], i) => (i ? p.lineTo(x! * 0.5, y! * 0.5) : p.moveTo(x! * 0.5, y! * 0.5)));
      p.closePath();
      return p;
    })(),
  };

  /* ---------- The view: metres to CSS pixels, x * s + tx ---------- */
  let W = 0;
  let H = 0;
  let ratio = 1;
  const view = { s: 1, tx: 0, ty: 0 };
  let home = { s: 1, tx: 0, ty: 0 };
  let atHome = true;
  /** The whole city covers the stage, centred a little west of Kant Island on a narrow screen. */
  function homeView() {
    const s = Math.max(W / c.width, H / c.height);
    const cx = W < 640 ? 3300 : c.width / 2;
    const tx = clamp(W / 2 - cx * s, W - c.width * s, 0);
    const ty = clamp(H / 2 - (c.height / 2) * s, H - c.height * s, 0);
    return { s, tx, ty };
  }
  const minS = () => Math.min(W / c.width, H / c.height) * 0.92;
  const maxS = () => home.s * 14;
  /** Keeps some of the city on the stage, and centres it when it is smaller than the stage. */
  function clampView(v: { s: number; tx: number; ty: number }) {
    const mw = c.width * v.s;
    const mh = c.height * v.s;
    v.tx = mw <= W ? (W - mw) / 2 : clamp(v.tx, W - mw, 0);
    v.ty = mh <= H ? (H - mh) / 2 : clamp(v.ty, H - mh, 0);
    return v;
  }
  const toMap = (px: number, py: number) => [(px - view.tx) / view.s, (py - view.ty) / view.s] as const;
  const toScreen = (x: number, y: number) => [x * view.s + view.tx, y * view.s + view.ty] as const;
  /** Line widths grow a little as the map zooms in. */
  const grow = () => clamp((view.s / home.s) ** 0.4, 1, 2.6);
  const inMetres = (g: CanvasRenderingContext2D) => g.setTransform(ratio * view.s, 0, 0, ratio * view.s, ratio * view.tx, ratio * view.ty);
  const inPixels = (g: CanvasRenderingContext2D) => g.setTransform(ratio, 0, 0, ratio, 0, 0);
  const clear = (g: CanvasRenderingContext2D) => {
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, g.canvas.width, g.canvas.height);
  };
  const stroke = (g: CanvasRenderingContext2D, p: Path2D, colour: string, px: number) => {
    g.strokeStyle = colour;
    g.lineWidth = px / view.s;
    g.stroke(p);
  };

  function drawBase() {
    const g = ctx.base;
    clear(g);
    inMetres(g);
    g.lineCap = "round";
    g.lineJoin = "round";
    const k = grow();
    g.fillStyle = "#0a2340";
    g.fill(paths.water, "evenodd");
    stroke(g, paths.water, "rgba(92,200,255,.16)", 1);
    stroke(g, paths.rivers, "#0a2340", 2.6 * k);
    stroke(g, paths.extras, "rgba(120,150,205,.17)", 0.5 * k);
    stroke(g, paths.streets[0]!, "rgba(118,150,205,.36)", 0.6 * k);
    stroke(g, paths.streets[1]!, "rgba(140,178,232,.52)", 0.85 * k);
    stroke(g, paths.streets[2]!, "rgba(170,206,246,.66)", 1.1 * k);
    stroke(g, paths.streets[3]!, "rgba(92,200,255,.13)", 4.5 * k);
    stroke(g, paths.streets[3]!, "rgba(218,236,255,.86)", 1.45 * k);
  }

  /* ---------- What the city has been asked ---------- */
  let mode: Mode = "route";
  let routeAnswer: RouteAnswer | undefined;
  let busyAnswer: BusyAnswer | undefined;
  let cutsAnswer: CutsAnswer | undefined;
  let districtsAnswer: DistrictsAnswer | undefined;
  let picking: number | undefined;
  let hover: number | undefined;
  let ready = false;
  let asked = { busy: false, cuts: false, districts: false };
  let routeId = 0;
  // Paths for the current answers, built when the answer arrives.
  let settledPath: Path2D | undefined;
  let routePath: Path2D | undefined;
  let heat: Path2D[] = [];
  let top: number[] = [];
  let leaders: number[] = [];
  let cutPaths: { small: Path2D; mid: Path2D; big: Path2D; worst: Path2D; worstPiece: Path2D; worstAt: number } | undefined;
  let districtPaths: Path2D[] = [];

  /* ---------- The answer layer ---------- */
  // Setting a canvas font parses it every time, so each layer remembers the last one it was given (forgotten when a
  // resize resets the layers).
  const fonts = new Map<CanvasRenderingContext2D, string>();
  function label(g: CanvasRenderingContext2D, text: string, x: number, y: number, colour: string, font: string, align: CanvasTextAlign = "center") {
    if (fonts.get(g) !== font) g.font = font, fonts.set(g, font);
    g.textAlign = align;
    g.textBaseline = "middle";
    g.lineWidth = 3.5;
    g.strokeStyle = "rgba(4,7,13,.92)";
    g.strokeText(text, x, y);
    g.fillStyle = colour;
    g.fillText(text, x, y);
  }
  function ring(g: CanvasRenderingContext2D, x: number, y: number, r: number, colour: string, fill = false) {
    g.beginPath();
    g.arc(x, y, r, 0, Math.PI * 2);
    if (fill) {
      g.fillStyle = colour;
      g.fill();
    } else {
      g.lineWidth = 2;
      g.strokeStyle = colour;
      g.stroke();
    }
  }
  function marker(g: CanvasRenderingContext2D, node: number, colour: string) {
    const [x, y] = toScreen(c.x[node]!, c.y[node]!);
    // A soft halo drawn as a wide faint ring: a canvas shadow costs far more, every frame.
    g.globalAlpha = 0.28;
    g.beginPath();
    g.arc(x, y, 9.5, 0, Math.PI * 2);
    g.lineWidth = 6;
    g.strokeStyle = colour;
    g.stroke();
    g.globalAlpha = 1;
    ring(g, x, y, 7.5, colour);
    ring(g, x, y, 3, colour, true);
  }
  function drawLabels(g: CanvasRenderingContext2D) {
    inPixels(g);
    const small = W < 520;
    for (const l of meta.labels) {
      const [x, y] = toScreen(l.x * 0.5, l.y * 0.5);
      if (l.kind === "water") label(g, l.text, x, y, "rgba(140,200,255,.8)", `italic 500 ${small ? 11 : 12.5}px Inter, system-ui, sans-serif`);
      else label(g, l.text.toUpperCase(), x, y + (small ? 16 : 20), "rgba(225,245,200,.92)", `700 ${small ? 9 : 10}px Inter, system-ui, sans-serif`);
    }
  }

  function drawOver() {
    const g = ctx.over;
    clear(g);
    g.lineCap = "round";
    g.lineJoin = "round";
    const k = grow();
    if (mode !== "route") {
      inPixels(g);
      g.fillStyle = mode === "districts" ? "rgba(4,7,13,.5)" : "rgba(4,7,13,.58)";
      g.fillRect(0, 0, W, H);
    }
    inMetres(g);
    if (mode === "route") {
      if (settledPath) stroke(g, settledPath, SETTLED, 1.1 * k);
      if (routePath) {
        stroke(g, routePath, "rgba(255,143,87,.28)", 8 * k);
        stroke(g, routePath, RUST, 2.8 * k);
        stroke(g, routePath, "rgba(255,236,220,.9)", 0.9 * k);
      }
      inPixels(g);
      if (routeAnswer && !animating) {
        marker(g, routeAnswer.s, LIME);
        marker(g, routeAnswer.t, RUST);
      }
      if (picking !== undefined) marker(g, picking, LIME);
    } else if (mode === "busy" && busyAnswer) {
      heat.forEach((p, i) => {
        if (i >= 6) stroke(g, p, i === 7 ? "rgba(255,241,194,.22)" : "rgba(242,201,76,.16)", HEAT[i]![1] * 3.2 * k);
        stroke(g, p, HEAT[i]![0], HEAT[i]![1] * k);
      });
      inPixels(g);
      leaders.forEach((v, i) => {
        const [x, y] = toScreen(c.x[v]!, c.y[v]!);
        g.shadowColor = GOLD;
        g.shadowBlur = 14;
        ring(g, x, y, i ? 6 : 8.5, "#fff6d8");
        g.shadowBlur = 0;
        label(g, String(i + 1), x + (i ? 11 : 14), y - (i ? 9 : 12), "#fff6d8", "800 11px Inter, system-ui, sans-serif");
      });
    } else if (mode === "cuts") {
      stroke(g, paths.island, "rgba(181,236,92,.5)", 1.4 * k);
      stroke(g, paths.bridges, "rgba(242,201,76,.75)", 2.4 * k);
      stroke(g, paths.onto, "rgba(255,143,87,.3)", 9 * k);
      stroke(g, paths.onto, RUST, 3 * k);
      if (cutPaths) {
        // Dead ends faintly; the cuts that hold whole blocks on, and the worst of them, bright.
        const close = view.s / home.s > 2.5;
        stroke(g, cutPaths.small, close ? "rgba(255,122,138,.55)" : "rgba(255,122,138,.32)", 0.85 * k);
        stroke(g, cutPaths.worstPiece, "rgba(255,122,138,.6)", 1.3 * k);
        stroke(g, cutPaths.mid, "rgba(255,122,138,.85)", 1.5 * k);
        stroke(g, cutPaths.big, "rgba(255,122,138,.28)", 7 * k);
        stroke(g, cutPaths.big, CORAL, 2.4 * k);
        stroke(g, cutPaths.worst, "rgba(255,224,229,.35)", 9 * k);
        stroke(g, cutPaths.worst, "#ffe0e5", 2.8 * k);
        inPixels(g);
        g.fillStyle = close ? "rgba(255,122,138,.8)" : "rgba(255,122,138,.42)";
        const r = close ? clamp(1.3 * k, 1.3, 2.6) : W < 640 ? 0.9 : 1.15;
        g.beginPath();
        for (const v of cutsAnswer!.points) {
          const [x, y] = toScreen(c.x[v]!, c.y[v]!);
          if (x < -4 || y < -4 || x > W + 4 || y > H + 4) continue;
          g.moveTo(x + r, y);
          g.arc(x, y, r, 0, Math.PI * 2);
        }
        g.fill();
        const [wx, wy] = toScreen(c.x[cutPaths.worstAt]!, c.y[cutPaths.worstAt]!);
        label(g, `cuts off ${Math.max(...cutsAnswer!.cutOff)}`, wx, wy - 14, "#ffd0d6", "700 11px Inter, system-ui, sans-serif");
      }
      inPixels(g);
      const honey = c.names.indexOf("Honey Bridge");
      for (let i = 0; i < c.bridgeOnto.length; i++) {
        if (c.bridgeName[i] !== honey) continue;
        const k0 = c.bridges.off[i]!;
        const [x, y] = toScreen(c.bridges.px[k0]!, c.bridges.py[k0]!);
        // Above and to the right of the bridge, clear of the island's own label below it.
        label(g, "Honey Bridge", x + 8, y - 15, "#ffd2b8", "700 11px Inter, system-ui, sans-serif", "left");
        break;
      }
    } else if (mode === "districts" && districtsAnswer) {
      districtPaths.forEach((p, i) => stroke(g, p, DISTRICT[i]! + "26", 6 * k));
      districtPaths.forEach((p, i) => stroke(g, p, DISTRICT[i]!, 1.15 * k));
    }
    drawLabels(g);
    drawHover();
  }
  /** The junction under the pointer, ringed on the top layer, which is empty unless a route is animating. */
  function drawHover() {
    if (animating) return;
    const f = ctx.fx;
    clear(f);
    if (hover === undefined || touch) return;
    inPixels(f);
    const [x, y] = toScreen(c.x[hover]!, c.y[hover]!);
    ring(f, x, y, 5, "#fff");
  }

  /* ---------- The route, and the frontier that finds it ---------- */
  let animating = false;
  let anim: { a: RouteAnswer; start: number; dur: number; drawn: number; wave: [number, number][]; reveal: number } | undefined;
  const frames = loop(stage, frame, false);

  function settledEdges(a: RouteAnswer, upTo = a.nodes.length) {
    const list: number[] = [];
    for (let i = 0; i < upTo; i++) {
      const p = a.pred[i]!;
      if (p >= 0) {
        const e = edgeBetween(p, a.nodes[i]!);
        if (e >= 0) list.push(e);
      }
    }
    return list;
  }
  function routeEdges(path: number[]) {
    const list: number[] = [];
    for (let i = 1; i < path.length; i++) {
      const e = edgeBetween(path[i - 1]!, path[i]!);
      if (e >= 0) list.push(e);
    }
    return list;
  }
  /** The route's points in order, in metres, for drawing it as it is revealed. */
  function routePoints(path: number[]) {
    const pts: number[] = [];
    for (let i = 1; i < path.length; i++) {
      const a = path[i - 1]!;
      const e = edgeBetween(a, path[i]!);
      if (e < 0) continue;
      const { off, px, py } = c.geom;
      const forward = c.u[e] === a;
      for (let k = 0; k < off[e + 1]! - off[e]!; k++) {
        const at = forward ? off[e]! + k : off[e + 1]! - 1 - k;
        pts.push(px[at]!, py[at]!);
      }
    }
    return pts;
  }

  function showRoute(a: RouteAnswer, animate: boolean) {
    routeAnswer = a;
    settledPath = undefined;
    routePath = undefined;
    picking = undefined;
    explain();
    if (!animate || reduced || !a.path.length) {
      finishRoute();
      return;
    }
    animating = true;
    clear(ctx.over);
    drawOver();
    // The frontier spreads at a steady pace in metres, so it reads as distance from the start.
    anim = { a, start: performance.now(), dur: clamp(700 + a.length * 0.32, 1100, 2600), drawn: 0, wave: [], reveal: 0 };
    // Built as the frontier spreads, so the last frame has nothing left to build.
    growing = new Path2D();
    frames.running = true;
  }
  let growing: Path2D | undefined;
  function finishRoute() {
    const a = routeAnswer!;
    animating = false;
    settledPath = anim && growing && anim.drawn >= a.nodes.length ? growing : streetsPath(c, settledEdges(a));
    anim = undefined;
    growing = undefined;
    frames.running = false;
    routePath = streetsPath(c, routeEdges(a.path));
    clear(ctx.fx);
    drawOver();
  }
  let routePts: number[] = [];
  function frame(_dt: number, now: number) {
    if (!anim) return;
    const { a } = anim;
    const t = clamp((now - anim.start) / anim.dur, 0, 1);
    const reach = a.length * (1 - (1 - t) ** 2.2);
    const g = ctx.over;
    inMetres(g);
    g.lineCap = "round";
    g.strokeStyle = SETTLED;
    g.lineWidth = (1.1 * grow()) / view.s;
    g.beginPath();
    const { off, px, py } = c.geom;
    while (anim.drawn < a.nodes.length && (a.dist[anim.drawn]! <= reach || t >= 1)) {
      const p = a.pred[anim.drawn]!;
      const e = p >= 0 ? edgeBetween(p, a.nodes[anim.drawn]!) : -1;
      if (e >= 0) {
        g.moveTo(px[off[e]!]!, py[off[e]!]!);
        growing?.moveTo(px[off[e]!]!, py[off[e]!]!);
        for (let k = off[e]! + 1; k < off[e + 1]!; k++) g.lineTo(px[k]!, py[k]!), growing?.lineTo(px[k]!, py[k]!);
        anim.wave.push([e, now]);
      }
      anim.drawn++;
    }
    g.stroke();
    // The wavefront: what settled in the last quarter second, bright.
    const f = ctx.fx;
    clear(f);
    inMetres(f);
    f.lineCap = "round";
    anim.wave = anim.wave.filter(([, at]) => now - at < 260);
    if (anim.wave.length) {
      const glow = new Path2D();
      for (const [e] of anim.wave) {
        glow.moveTo(px[off[e]!]!, py[off[e]!]!);
        for (let k = off[e]! + 1; k < off[e + 1]!; k++) glow.lineTo(px[k]!, py[k]!);
      }
      stroke(f, glow, "rgba(181,236,92,.3)", 5 * grow());
      stroke(f, glow, "#f4ffd8", 1.3 * grow());
    }
    inPixels(f);
    marker(f, a.s, LIME);
    if (t < 1 || anim.wave.length) return;
    // Then the route, drawn from start to finish.
    if (!anim.reveal) {
      anim.reveal = now;
      routePts = routePoints(a.path);
    }
    const r = clamp((now - anim.reveal) / 650, 0, 1);
    const upTo = Math.max(2, Math.floor((routePts.length / 2) * (1 - (1 - r) ** 3)));
    inMetres(f);
    const p = new Path2D();
    p.moveTo(routePts[0]!, routePts[1]!);
    for (let i = 1; i < upTo; i++) p.lineTo(routePts[i * 2]!, routePts[i * 2 + 1]!);
    stroke(f, p, "rgba(255,143,87,.3)", 8 * grow());
    stroke(f, p, RUST, 2.8 * grow());
    inPixels(f);
    marker(f, a.t, RUST);
    if (r >= 1) finishRoute();
  }

  /* ---------- Answers into words ---------- */
  const streetName = (e: number) => c.names[c.name[e]!] ?? "";
  function mostly(path: number[]) {
    const by = new Map<string, number>();
    for (const e of routeEdges(path)) {
      const n = streetName(e);
      if (n) by.set(n, (by.get(n) ?? 0) + c.dm[e]!);
    }
    return [...by].sort((a, b) => b[1] - a[1])[0]?.[0];
  }
  const tick = '<span class="tick">✓</span>';
  function explain() {
    out.progress.hidden = true;
    out.rank.innerHTML = "";
    out.verdict.innerHTML = "";
    if (!ready) {
      out.lead.textContent = "Loading the city…";
      return;
    }
    if (mode === "route") {
      out.call.textContent = "Dijkstra, by street length";
      const a = routeAnswer;
      if (picking !== undefined) {
        out.lead.textContent = "Where to?";
        out.note.textContent = `From ${junctionName(c, inc, picking)}. ${touch ? "Tap" : "Click"} anywhere else on the map.`;
        out.ms.textContent = "—";
        return;
      }
      if (!a) {
        out.lead.textContent = `${fmt(c.n)} junctions`;
        out.note.textContent = `${fmt(c.m)} streets, loaded into Rust in this tab. Pick two places, or watch Dijkstra find its way to Kant Island.`;
        out.ms.textContent = "—";
        return;
      }
      if (!a.path.length) {
        out.lead.textContent = "No route";
        out.note.textContent = "Those two places aren't joined by streets.";
        out.ms.textContent = ms(a.us);
        return;
      }
      const via = mostly(a.path);
      out.lead.textContent = km(a.length);
      out.note.textContent = `${a.path.length - 1} streets${via ? `, mostly ${via}` : ""}. Dijkstra settled ${fmt(a.nodes.length)} of ${fmt(c.n)} junctions on the way.`;
      out.ms.textContent = ms(a.us);
      const rec = NX.routes.find((r) => Number(r.source) === a.s && Number(r.target) === a.t);
      if (rec) {
        const same = rec.order === a.order && rec.length === a.length && rec.settled === a.nodes.length && JSON.stringify(rec.path) === JSON.stringify(a.path.map(String));
        out.verdict.innerHTML = same
          ? `${tick}<span><b>NetworkX ${NX.version} agrees:</b> the same route, and the same ${fmt(a.nodes.length)} junctions settled in the same order.</span>`
          : `<span class="tick no">≠</span><span>NetworkX ${NX.version} recorded a different route.</span>`;
      } else out.verdict.innerHTML = `<span>A route you picked, computed live.</span>`;
    } else if (mode === "busy") {
      out.call.textContent = "Betweenness, by street length";
      const b = busyAnswer;
      if (!b) {
        out.lead.textContent = "Starting…";
        out.note.textContent = `Every junction against every other: ${fmt((c.n * (c.n - 1)) / 2)} pairs.`;
        out.ms.textContent = "—";
        return;
      }
      const lead = leaders[0]!;
      const share = b.scores[lead]!;
      out.lead.textContent = junctionName(c, inc, lead, true);
      out.note.textContent = b.final
        ? `The busiest junction: on ${pct(share)} of all shortest routes between other junctions.`
        : `Busiest so far. Shortest routes from ${fmt(b.done)} of ${fmt(b.total)} junctions…`;
      // The bar stays, full, once the run is done, and the verdict's place is held while it runs, so the card keeps
      // its height and nothing below it moves when the last slice lands.
      out.progress.hidden = false;
      bar.style.width = `${(b.done / b.total) * 100}%`;
      const max = share || 1;
      out.rank.innerHTML = leaders
        .map(
          (v, i) =>
            `<li><span class="n">${i + 1}</span><span class="who">${escapeHtml(junctionName(c, inc, v, true))}</span><span class="meter"><i style="width:${((b.scores[v]! / max) * 100).toFixed(1)}%"></i></span><span class="v">${pct(b.scores[v]!)}</span></li>`,
        )
        .join("");
      out.ms.textContent = ms(b.us);
      if (b.final) {
        let sum = 0;
        for (const v of b.scores) sum += v;
        const same = JSON.stringify(top.slice(0, 10).map(String)) === JSON.stringify(NX.betweenness.top) && Math.abs(sum - NX.betweenness.sum) <= 1e-9 * NX.betweenness.sum;
        out.verdict.innerHTML = same
          ? `${tick}<span><b>NetworkX ${NX.version} agrees:</b> the same ten busiest junctions, in the same order.</span>`
          : `<span class="tick no">≠</span><span>NetworkX ${NX.version} ranked them differently.</span>`;
      } else out.verdict.innerHTML = `<span class="tick wait">…</span><span>Checked against NetworkX ${NX.version}'s ten busiest junctions when the last slice is in.</span>`;
    } else if (mode === "cuts") {
      out.call.textContent = "Bridges and articulation points";
      const k = cutsAnswer;
      if (!k) {
        out.lead.textContent = "…";
        out.note.textContent = "";
        return;
      }
      const worst = Math.max(...k.cutOff);
      const island = new Set(meta.islandEdges);
      const cut = new Set(k.bridges.map(([u, v]) => edgeBetween(u, v)));
      const hangs = [...island].every((e) => cut.has(e));
      const names = [...new Set([...island].map(streetName).filter(Boolean))].join(" and ");
      out.lead.textContent = `${fmt(k.bridges.length)} bridges`;
      out.note.textContent = `Streets whose loss splits the city, and ${fmt(k.points.length)} junctions that do the same. Most guard a dead end; the worst cuts off ${worst} junctions.`;
      out.rank.innerHTML = `<li class="euler"><span class="sw onto"></span><span>${
        hangs && island.size === 1
          ? `Kant Island, Euler's Kneiphof, hangs on one of them: ${escapeHtml(names || "a single street")}.`
          : hangs
            ? `Kant Island, Euler's Kneiphof, hangs on ${island.size} of them.`
            : `Kant Island, Euler's Kneiphof, is reached by ${island.size} streets.`
      }</span></li>`;
      out.ms.textContent = ms(k.us);
      const same = k.digest.bridges === NX.bridges.order && k.digest.points === NX.articulation_points.order;
      out.verdict.innerHTML = same
        ? `${tick}<span><b>NetworkX ${NX.version} agrees:</b> the same ${fmt(k.bridges.length)} bridges and ${fmt(k.points.length)} articulation points, in the same order.</span>`
        : `<span class="tick no">≠</span><span>NetworkX ${NX.version} found different ones.</span>`;
    } else {
      out.call.textContent = "Louvain, seed 7";
      const d = districtsAnswer;
      if (!d) {
        out.lead.textContent = "…";
        out.note.textContent = "";
        return;
      }
      out.lead.textContent = `${d.groups.length} neighbourhoods`;
      out.note.textContent = `Found from the street pattern alone. The largest has ${fmt(d.groups[0]!.length)} junctions.`;
      out.rank.innerHTML = d.groups
        .slice(0, 5)
        .map((grp, i) => `<li class="grp"><span class="sw" style="background:${DISTRICT[hue[grp[0]!]! % DISTRICT.length]}"></span><span class="who">${escapeHtml(districtName(c, inc, grp) ?? `Neighbourhood ${i + 1}`)}</span><span class="v">${grp.length}</span></li>`)
        .join("");
      out.ms.textContent = ms(d.us);
      out.verdict.innerHTML =
        d.digest === NX.louvain.sets
          ? `${tick}<span><b>NetworkX ${NX.version} agrees:</b> the same ${d.groups.length} communities, junction for junction.</span>`
          : `<span class="tick no">≠</span><span>NetworkX ${NX.version} found different communities.</span>`;
    }
  }
  let hue: Int16Array = new Int16Array(0);
  /* ---------- Building each answer's paths ---------- */
  function buildHeat(scores: Float64Array) {
    let max = 0;
    for (const v of scores) max = Math.max(max, v);
    const levels: number[][] = HEAT.map(() => []);
    for (let e = 0; e < c.m; e++) {
      const h = Math.min(scores[c.u[e]!]!, scores[c.v[e]!]!) / (max || 1);
      levels[Math.min(HEAT.length - 1, Math.floor(Math.sqrt(h) * HEAT.length))]!.push(e);
    }
    heat = levels.map((list) => streetsPath(c, list));
    // The sixty highest, highest first (ties by node order), in one pass instead of a sort of every node.
    const order: number[] = [];
    for (let v = 0; v < scores.length; v++) {
      const s = scores[v]!;
      if (order.length === 60 && s <= scores[order[59]!]!) continue;
      let i = order.length;
      while (i > 0 && scores[order[i - 1]!]! < s) i--;
      order.splice(i, 0, v);
      if (order.length > 60) order.pop();
    }
    top = order.slice(0, 10);
    // The list names five different places: a dual carriageway's two junctions share a name and count once.
    const named = new Set<string>();
    leaders = [];
    for (const v of order) {
      const name = junctionName(c, inc, v, true);
      if (named.has(name) && name !== "an unnamed junction") continue;
      named.add(name);
      leaders.push(v);
      if (leaders.length === 5) break;
    }
  }
  function buildCuts(k: CutsAnswer) {
    const small: number[] = [];
    const mid: number[] = [];
    const big: number[] = [];
    let worstK = 0;
    k.bridges.forEach(([u, v], i) => {
      const e = edgeBetween(u, v);
      const n = k.cutOff[i]!;
      (n >= 20 ? big : n >= 3 ? mid : small).push(e);
      if (n > k.cutOff[worstK]!) worstK = i;
    });
    // The piece the worst bridge cuts off: everything reached from its far side without crossing it.
    const [wu, wv] = k.bridges[worstK]!;
    const cutE = edgeBetween(wu, wv);
    const side = (from: number) => {
      const seenSet = new Set([from]);
      const queue = [from];
      for (let i = 0; i < queue.length && seenSet.size <= k.cutOff[worstK]!; i++)
        for (let j = inc.start[queue[i]!]!; j < inc.start[queue[i]! + 1]!; j++) {
          const e = inc.list[j]!;
          if (e === cutE) continue;
          const w = c.u[e] === queue[i] ? c.v[e]! : c.u[e]!;
          if (!seenSet.has(w)) seenSet.add(w), queue.push(w);
        }
      return seenSet;
    };
    let piece = side(wv);
    let at = wu;
    if (piece.size !== k.cutOff[worstK]) (piece = side(wu)), (at = wv);
    const pieceEdges: number[] = [];
    for (const v of piece)
      for (let j = inc.start[v]!; j < inc.start[v + 1]!; j++) {
        const e = inc.list[j]!;
        if (e !== cutE && c.u[e] === v) pieceEdges.push(e);
      }
    cutPaths = { small: streetsPath(c, small), mid: streetsPath(c, mid), big: streetsPath(c, big), worst: streetsPath(c, [cutE]), worstPiece: streetsPath(c, pieceEdges), worstAt: at };
  }
  function buildDistricts(d: DistrictsAnswer) {
    hue = colourDistricts(c, d.groups, DISTRICT.length);
    const by: number[][] = DISTRICT.map(() => []);
    for (let e = 0; e < c.m; e++) {
      const h = hue[c.u[e]!]!;
      if (h >= 0 && h === hue[c.v[e]!]) by[h % DISTRICT.length]!.push(e);
    }
    districtPaths = by.map((list) => streetsPath(c, list));
  }

  /* ---------- The worker's answers ---------- */
  let pendingAnimate = false;
  let latest: BusyAnswer | undefined;
  let busyTimer = 0;
  function showBusy() {
    busyTimer = 0;
    if (!latest || latest === busyAnswer) return;
    busyAnswer = latest;
    buildHeat(busyAnswer.scores);
    // Built in this task, drawn in the next frame, so neither holds the page for long on a slow phone.
    requestAnimationFrame(() => {
      if (mode !== "busy") return;
      explain();
      drawOver();
    });
  }
  // Started here, with its listener attached in the same task, so that no answer can arrive before it is heard.
  const worker = new Worker(workerUrl, { type: "module" });
  worker.postMessage({ type: "init", engine: new URL(engineUrl, location.href).href, bytes }, [bytes.buffer]);
  worker.onmessage = (event: MessageEvent) => {
    const m = event.data;
    if (m.type === "ready") {
      ready = true;
      explain();
      maybeStart();
    } else if (m.type === "route") {
      if (m.id !== routeId) return;
      showRoute(m as RouteAnswer, pendingAnimate);
    } else if (m.type === "busy-progress" || m.type === "busy") {
      // Slices arrive faster than the picture needs to change: the latest is drawn at most every 400 ms, and the
      // last one at once.
      latest = { done: m.done, total: m.total, scores: m.scores, us: m.us, final: m.type === "busy" };
      if (latest.final) showBusy();
      else if (!busyTimer) busyTimer = window.setTimeout(showBusy, busyAnswer ? 400 : 0);
    } else if (m.type === "cuts") {
      cutsAnswer = m as CutsAnswer;
      buildCuts(cutsAnswer);
      if (mode === "cuts") explain(), drawOver();
    } else if (m.type === "districts") {
      districtsAnswer = m as DistrictsAnswer;
      buildDistricts(districtsAnswer);
      if (mode === "districts") explain(), drawOver();
    } else if (m.type === "error") {
      out.lead.textContent = "No answer";
      out.note.textContent = m.message;
      asked = { ...asked, [m.of]: false };
    }
  };
  function ask(s: number, t: number, animate = true) {
    pendingAnimate = animate;
    worker.postMessage({ type: "route", id: ++routeId, s, t });
  }

  /* ---------- Controls ---------- */
  const hints: Record<Mode, string> = {
    route: `${touch ? "Tap" : "Click"} two places to route between them.`,
    busy: "Brighter streets carry more of the city's shortest routes.",
    cuts: "Coral: streets and junctions that split the city if lost. Gold: bridges over water. Copper: the bridges onto Kant Island.",
    districts: "Each colour is one community Louvain found in the streets.",
  };
  const modes = seg(root, "cmode", (v) => setMode(v as Mode));
  function setMode(next: Mode) {
    mode = next;
    root.dataset.mode = next;
    picking = undefined;
    out.tip.hidden = true;
    out.hint.textContent = hints[next];
    if (next === "busy" && !asked.busy) (asked.busy = true), worker.postMessage({ type: "busy" });
    if (next === "cuts" && !asked.cuts) (asked.cuts = true), worker.postMessage({ type: "cuts" });
    if (next === "districts" && !asked.districts) (asked.districts = true), worker.postMessage({ type: "districts" });
    explain();
    drawOver();
  }
  $(root, "[data-new]").addEventListener("click", () => {
    if (!ready) return;
    // Two junctions on screen, at least a third of the screen apart.
    const span = Math.hypot(W, H) / view.s;
    const onScreen: number[] = [];
    for (let i = 0; i < c.n; i++) {
      const [x, y] = toScreen(c.x[i]!, c.y[i]!);
      if (x > 24 && y > 24 && x < W - 24 && y < H - 24) onScreen.push(i);
    }
    const pick = () => onScreen[Math.floor(Math.random() * onScreen.length)]!;
    let s = pick();
    let t = pick();
    for (let tries = 0; tries < 60 && Math.hypot(c.x[s]! - c.x[t]!, c.y[s]! - c.y[t]!) < span / 3; tries++) (s = pick()), (t = pick());
    if (mode !== "route") modes.set("route"), setMode("route");
    ask(s, t);
  });

  /* ---------- Pan, zoom, and taps ---------- */
  let gesture: { from: { s: number; tx: number; ty: number }; k: number; dx: number; dy: number } | undefined;
  const pointers = new Map<number, { x: number; y: number; x0: number; y0: number; t0: number }>();
  let moved = false;
  let pinch0 = 0;
  let mid0 = [0, 0];
  const box = () => stage.getBoundingClientRect();
  function preview() {
    if (!gesture) return;
    layers.style.transform = `translate(${gesture.dx}px, ${gesture.dy}px) scale(${gesture.k})`;
  }
  function commit(next: { s: number; tx: number; ty: number }) {
    Object.assign(view, clampView(next));
    atHome = Math.abs(view.s - home.s) < 1e-9 && Math.abs(view.tx - home.tx) < 0.5 && Math.abs(view.ty - home.ty) < 0.5;
    stage.dataset.zoomed = String(!atHome);
    layers.style.transform = "";
    drawBase();
    drawOver();
    if (animating) {
      // The frontier drawn so far is redrawn at the new scale.
      const a = anim!.a;
      inMetres(ctx.over);
      ctx.over.lineCap = "round";
      stroke(ctx.over, streetsPath(c, settledEdges(a, anim!.drawn)), SETTLED, 1.1 * grow());
    }
  }
  function zoomAt(px: number, py: number, factor: number) {
    const s = clamp(view.s * factor, minS(), maxS());
    commit({ s, tx: px - (px - view.tx) * (s / view.s), ty: py - (py - view.ty) * (s / view.s) });
  }
  const startGesture = () => (gesture = { from: { ...view }, k: 1, dx: 0, dy: 0 });
  function endGesture() {
    if (!gesture) return;
    const { from, k, dx, dy } = gesture;
    gesture = undefined;
    commit({ s: from.s * k, tx: from.tx * k + dx, ty: from.ty * k + dy });
  }
  stage.addEventListener("pointerdown", (event) => {
    if ((event.target as Element).closest("button, a, .city-card")) return;
    const b = box();
    const x = event.clientX - b.left;
    const y = event.clientY - b.top;
    pointers.set(event.pointerId, { x, y, x0: x, y0: y, t0: performance.now() });
    if (pointers.size === 1) moved = false;
    if (pointers.size === 2) {
      const [p, q] = [...pointers.values()];
      pinch0 = Math.hypot(p!.x - q!.x, p!.y - q!.y);
      mid0 = [(p!.x + q!.x) / 2, (p!.y + q!.y) / 2];
      endGesture();
      startGesture();
      moved = true;
    }
    stage.setPointerCapture?.(event.pointerId);
  });
  stage.addEventListener("pointermove", (event) => {
    const b = box();
    const x = event.clientX - b.left;
    const y = event.clientY - b.top;
    const p = pointers.get(event.pointerId);
    if (!p) {
      if (event.pointerType === "mouse") hoverAt(x, y);
      return;
    }
    p.x = x;
    p.y = y;
    if (pointers.size === 2 && gesture) {
      const [a, q] = [...pointers.values()];
      const d = Math.hypot(a!.x - q!.x, a!.y - q!.y);
      const mid = [(a!.x + q!.x) / 2, (a!.y + q!.y) / 2];
      const k = clamp((d / (pinch0 || 1)) * 1, minS() / gesture.from.s, maxS() / gesture.from.s);
      gesture.k = k;
      gesture.dx = mid[0]! - mid0[0]! * k;
      gesture.dy = mid[1]! - mid0[1]! * k;
      preview();
      return;
    }
    if (!moved && Math.hypot(x - p.x0, y - p.y0) > 6) {
      // A drag pans; on a touch screen only once zoomed in or sideways, so the page still scrolls under a finger.
      if (event.pointerType !== "mouse" && atHome && Math.abs(y - p.y0) > Math.abs(x - p.x0)) {
        pointers.delete(event.pointerId);
        return;
      }
      moved = true;
      startGesture();
      out.tip.hidden = true;
    }
    if (moved && gesture && pointers.size === 1) {
      gesture.dx = x - p.x0;
      gesture.dy = y - p.y0;
      preview();
    }
  });
  const release = (event: PointerEvent) => {
    const p = pointers.get(event.pointerId);
    pointers.delete(event.pointerId);
    if (!p) return;
    if (pointers.size === 1) {
      // A pinch became a one-finger pan: keep what the pinch did, and pan on from where the other finger is now.
      endGesture();
      const [rest] = [...pointers.values()];
      rest!.x0 = rest!.x;
      rest!.y0 = rest!.y;
      startGesture();
      return;
    }
    if (pointers.size > 0) return;
    if (moved) return endGesture();
    if (event.type === "pointerup" && performance.now() - p.t0 < 600) tap(p.x, p.y);
  };
  stage.addEventListener("pointerup", release);
  stage.addEventListener("pointercancel", (event) => {
    pointers.delete(event.pointerId);
    if (!pointers.size) endGesture();
  });
  stage.addEventListener("pointerleave", () => {
    if (hover !== undefined) (hover = undefined), (out.tip.hidden = true), drawHover();
  });
  // Ctrl or ⌘ with the wheel zooms, as does a trackpad pinch (which arrives as a wheel with ctrlKey); a plain wheel
  // scrolls the page.
  let wheelTimer = 0;
  stage.addEventListener(
    "wheel",
    (event) => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      const b = box();
      if (!gesture) startGesture();
      const g = gesture!;
      const px = event.clientX - b.left;
      const py = event.clientY - b.top;
      const k = clamp(g.k * Math.exp(-event.deltaY * 0.0025), minS() / g.from.s, maxS() / g.from.s);
      // Keep the point under the cursor still: screen = (map * s0 + t0) * k + d.
      g.dx = px - (px - g.dx) * (k / g.k);
      g.dy = py - (py - g.dy) * (k / g.k);
      g.k = k;
      preview();
      clearTimeout(wheelTimer);
      wheelTimer = window.setTimeout(endGesture, 140);
    },
    { passive: false },
  );
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-zoom]"))
    b.addEventListener("click", () => {
      const z = b.dataset.zoom;
      if (z === "reset") commit({ ...home });
      else zoomAt(W / 2, H / 2, z === "in" ? 1.6 : 1 / 1.6);
    });
  canvases.fx.addEventListener("keydown", (event) => {
    const step = 60;
    const keys: Record<string, () => void> = {
      ArrowLeft: () => commit({ ...view, tx: view.tx + step }),
      ArrowRight: () => commit({ ...view, tx: view.tx - step }),
      ArrowUp: () => commit({ ...view, ty: view.ty + step }),
      ArrowDown: () => commit({ ...view, ty: view.ty - step }),
      "+": () => zoomAt(W / 2, H / 2, 1.4),
      "=": () => zoomAt(W / 2, H / 2, 1.4),
      "-": () => zoomAt(W / 2, H / 2, 1 / 1.4),
      "0": () => commit({ ...home }),
    };
    const act = keys[event.key];
    if (!act) return;
    event.preventDefault();
    act();
  });

  function hoverAt(x: number, y: number) {
    const [mx, my] = toMap(x, y);
    const v = nearest(mx, my, 16 / view.s);
    const next = v >= 0 ? v : undefined;
    if (next === hover) return;
    hover = next;
    if (next === undefined) out.tip.hidden = true;
    else {
      out.tip.innerHTML = tipFor(next);
      out.tip.style.left = `${x}px`;
      out.tip.style.top = `${y}px`;
      out.tip.hidden = false;
    }
    drawHover();
  }
  function tipFor(v: number) {
    const name = `<b>${escapeHtml(junctionName(c, inc, v))}</b>`;
    if (mode === "busy" && busyAnswer) return `${name}<span>on ${pct(busyAnswer.scores[v]!)} of shortest routes</span>`;
    if (mode === "districts" && districtsAnswer) {
      const g = districtsAnswer.groups.findIndex((grp) => grp.includes(v));
      return `${name}<span>neighbourhood of ${fmt(districtsAnswer.groups[g]?.length ?? 0)} junctions</span>`;
    }
    if (mode === "cuts" && cutsAnswer?.points.includes(v)) return `${name}<span>losing it splits the city</span>`;
    return name;
  }
  function tap(x: number, y: number) {
    if (!ready) return;
    const [mx, my] = toMap(x, y);
    const v = nearest(mx, my, 40 / view.s);
    out.tip.hidden = true;
    if (v < 0) return;
    if (mode !== "route") {
      // Elsewhere a tap names the junction and its answer.
      out.tip.innerHTML = tipFor(v);
      out.tip.style.left = `${x}px`;
      out.tip.style.top = `${y}px`;
      out.tip.hidden = false;
      return;
    }
    if (picking === undefined || picking === v) {
      picking = v;
      explain();
      drawOver();
      return;
    }
    const s = picking;
    picking = undefined;
    ask(s, v);
  }

  /* ---------- Size and start ---------- */
  let sized = false;
  let firstDraw = 0;
  new ResizeObserver(() => {
    const w = stage.clientWidth;
    const h = stage.clientHeight;
    if (!w || !h || (w === W && h === H)) return;
    const wasHome = atHome || !sized;
    const centre = sized ? toMap(W / 2, H / 2) : undefined;
    const zoom = view.s / home.s;
    W = w;
    H = h;
    ratio = Math.min(devicePixelRatio || 1, w * h > 500_000 ? 1.5 : 2);
    for (const cv of Object.values(canvases)) {
      cv.width = Math.round(w * ratio);
      cv.height = Math.round(h * ratio);
    }
    fonts.clear();
    home = homeView();
    if (wasHome || !centre) Object.assign(view, home);
    else {
      const s = home.s * zoom;
      Object.assign(view, clampView({ s, tx: W / 2 - centre[0] * s, ty: H / 2 - centre[1] * s }));
    }
    atHome = wasHome;
    const first = !sized;
    sized = true;
    // The first size is reported in one of the page's frames, usually while the map is still below the screen and the
    // reader scrolling toward it, and drawing every street there (some 20 ms on a phone) would hold that frame up. Off
    // the screen, that first drawing waits for a task of its own; nothing shows the canvases until then. On the screen,
    // and for any later size, the map is drawn at once, in the frame that sized the canvases, so a cleared map is never
    // painted. (Layout is up to date here, so the stage's box costs nothing to read.)
    clearTimeout(firstDraw);
    const box = first ? stage.getBoundingClientRect() : undefined;
    if (box && (box.top >= innerHeight || box.bottom <= 0)) {
      firstDraw = window.setTimeout(() => {
        firstDraw = 0;
        drawBase();
        drawOver();
      }, 0);
      return;
    }
    drawBase();
    drawOver();
    if (anim) commit({ ...view });
  }).observe(stage);

  // The opening route plays once the reader has stopped on the map: at least half of it in view for 400 ms. A
  // scroll that only passes by draws nothing.
  let visible = false;
  let started = false;
  let settleTimer = 0;
  function maybeStart() {
    if (started || !ready || !visible) return;
    started = true;
    watchStill.disconnect();
    const [s, t] = meta.routes[0]!;
    ask(s!, t!, true);
  }
  const watchStill = new IntersectionObserver(
    ([e]) => {
      clearTimeout(settleTimer);
      const half = e!.intersectionRatio >= 0.5 || e!.intersectionRect.height >= innerHeight * 0.5;
      if (!e!.isIntersecting || !half) return void (visible = false);
      settleTimer = window.setTimeout(() => {
        visible = true;
        maybeStart();
      }, 400);
    },
    { threshold: [0, 0.25, 0.5, 0.75, 1] },
  );
  watchStill.observe(stage);
  out.hint.textContent = hints.route;
  explain();
}
