/**
 * The hero: a random geometric network (nodes scattered in space, each joined to the neighbours within a radius,
 * weighted by distance) with FrankenNetworkX's kernels run on it in WebAssembly. Routes, communities, rankings and
 * spanning trees all come back from the Rust crates; this module only draws them.
 */
import { engine, type Answer, type Engine, type Witness } from "./engine";
import { $, dur, fit, fmt, frame, loop, range, reduced, rng, seg, smooth } from "./lib";

type Algo = "path" | "louvain" | "pagerank" | "betweenness" | "mst" | "cuts";

interface Net {
  x: Float32Array;
  y: Float32Array;
  edges: [number, number, number][];
  adj: number[][];
  giant: number[];
}

/** Scatters n points with a minimum spacing, then joins every pair closer than the radius that gives degree ~7. */
export function makeNet(n: number, seed: number, aspect: number, left: number): Net {
  const draw = rng(seed);
  const w = (1 - left) * aspect;
  const area = w * 1;
  const r = Math.sqrt((7.2 * area) / (Math.PI * n));
  const spacing = r * 0.42;
  const cell = r;
  const cols = Math.ceil(w / cell) + 1;
  const rows = Math.ceil(1 / cell) + 1;
  const grid: number[][] = Array.from({ length: cols * rows }, () => []);
  const xs: number[] = [];
  const ys: number[] = [];
  const near = (px: number, py: number, d: number) => {
    const cx = Math.floor(px / cell);
    const cy = Math.floor(py / cell);
    for (let i = Math.max(0, cx - 1); i <= Math.min(cols - 1, cx + 1); i++)
      for (let j = Math.max(0, cy - 1); j <= Math.min(rows - 1, cy + 1); j++)
        for (const k of grid[j * cols + i]!) if ((xs[k]! - px) ** 2 + (ys[k]! - py) ** 2 < d * d) return true;
    return false;
  };
  for (let tries = 0; xs.length < n && tries < n * 40; tries++) {
    const px = draw() * w;
    const py = 0.04 + draw() * 0.92;
    if (near(px, py, spacing)) continue;
    grid[Math.floor(py / cell) * cols + Math.floor(px / cell)]!.push(xs.length);
    xs.push(px);
    ys.push(py);
  }
  const count = xs.length;
  const edges: [number, number, number][] = [];
  const adj: number[][] = Array.from({ length: count }, () => []);
  for (let a = 0; a < count; a++) {
    const cx = Math.floor(xs[a]! / cell);
    const cy = Math.floor(ys[a]! / cell);
    for (let i = Math.max(0, cx - 1); i <= Math.min(cols - 1, cx + 1); i++)
      for (let j = Math.max(0, cy - 1); j <= Math.min(rows - 1, cy + 1); j++)
        for (const b of grid[j * cols + i]!) {
          if (b <= a) continue;
          const d = Math.hypot(xs[a]! - xs[b]!, ys[a]! - ys[b]!);
          if (d < r) {
            edges.push([a, b, Math.round(d * 10000) / 10000]);
            adj[a]!.push(b);
            adj[b]!.push(a);
          }
        }
  }
  // The largest connected piece, so the demo's random routes always exist.
  const seenAt = new Int32Array(count).fill(-1);
  let giant: number[] = [];
  for (let s = 0; s < count; s++) {
    if (seenAt[s] !== -1) continue;
    const part = [s];
    seenAt[s] = s;
    for (let q = 0; q < part.length; q++) for (const t of adj[part[q]!]!) if (seenAt[t] === -1) (seenAt[t] = s), part.push(t);
    if (part.length > giant.length) giant = part;
  }
  return {
    x: Float32Array.from(xs, (v) => left * aspect + v),
    y: Float32Array.from(ys),
    edges,
    adj,
    giant,
  };
}

const HUES = ["#5cc8ff", "#4fe3c1", "#ff8f57", "#f2c94c", "#ab9dff", "#ff7a8a", "#9be36a", "#7ea6ff", "#ff9bd2", "#39d0d0", "#e0b6ff", "#ffd48a"];

/**
 * The hero: the network in 3D (hero3d.ts, with three.js, loaded only now) where WebGL 2 can draw it, and the flat
 * network below where it can't, or if the 3D scene doesn't start.
 */
export default async function mount(root: HTMLElement) {
  const live =
    typeof WebGL2RenderingContext === "function" &&
    (await import("./hero3d").then(
      (m) => m.default(root),
      (error) => (console.warn("The 3D hero didn't load, so the flat one runs instead:", error), false),
    ));
  if (!live) await flat(root);
}

/** The flat hero, on a 2D canvas. */
async function flat(root: HTMLElement) {
  const canvas = $<HTMLCanvasElement>(root, "canvas");
  const tip = $(root, "[data-tip]");
  const out = {
    ms: $(root, '[data-out="ms"]'),
    what: $(root, '[data-out="what"]'),
    receipt: $(root, '[data-out="receipt"]'),
  };
  const ctx = canvas.getContext("2d")!;
  const wide = () => innerWidth >= 1000;
  let W = 0;
  let H = 0;
  let net: Net;
  let seed = 7;
  let size = wide() ? 1200 : 600;
  let algo: Algo = "path";
  let fnx: Engine | undefined;
  let busy = false;
  let paused = reduced;
  let touched = false;

  // What the last run left to draw.
  let started = 0;
  let order: { node: number; d: number; pred: number }[] = [];
  let maxD = 1;
  let route: number[] = [];
  let colour: string[] = [];
  let weight = new Float32Array(0);
  let tree: [number, number][] = [];
  let cutNodes = new Set<number>();
  let cutEdges: [number, number][] = [];
  let ends: [number, number] = [0, 0];
  /** The ends of the route on screen, which change only when its new route arrives. */
  let drawnEnds: [number, number] = [0, 0];
  let picked: number | undefined;
  let hover = -1;

  const toPx = (i: number): [number, number] => [(net.x[i]! / (W / H)) * W, net.y[i]! * H];

  function build() {
    const aspect = W / H || 1.6;
    net = makeNet(size, seed, aspect, wide() ? 0.36 : 0.02);
    // The last run's answers name nodes of the old network; drop them so nothing is drawn on the wrong nodes.
    weight = new Float32Array(net.x.length);
    colour = [];
    order = [];
    route = [];
    tree = [];
    cutNodes = new Set();
    cutEdges = [];
    picked = undefined;
    hover = -1;
  }
  const graph = () => ({ nodes: Array.from({ length: net.x.length }, (_, i) => String(i)), edges: net.edges.map(([a, b, w]) => [String(a), String(b), w] as [string, string, number]) });

  function receipt(a: Answer<unknown>) {
    const w: Witness | undefined = a.witnesses[0];
    return w
      ? `witness · ${w.policy} · ${fmt(w.observed)} ops ≤ ${fmt(w.admitted ?? 0)} · blake3 <b>${w.hash.slice(0, 16)}</b>…`
      : `${fmt(a.n)} nodes · ${fmt(a.m)} edges · graph built in ${dur(a.build_us)}`;
  }
  /** Two far-apart nodes in the open part of the field: clear of the headline, the header and the console. */
  const pickEnds = (): [number, number] => {
    const [x0, y0, y1] = wide() ? [0.56, 0.14, 0.7] : [0.04, 0.12, 0.88];
    const open = net.giant.filter((i) => {
      const [x, y] = toPx(i);
      return x > x0 * W && x < 0.97 * W && y > y0 * H && y < y1 * H;
    });
    const g = open.length > 10 ? open : net.giant;
    const draw = rng(seed * 31 + Math.floor(performance.now()));
    let best: [number, number] = [g[0]!, g[0]!];
    let far = -1;
    for (let k = 0; k < 24; k++) {
      const a = g[Math.floor(draw() * g.length)]!;
      const b = g[Math.floor(draw() * g.length)]!;
      const d = Math.hypot(net.x[a]! - net.x[b]!, net.y[a]! - net.y[b]!);
      if (d > far) (far = d), (best = [a, b]);
    }
    return best;
  };

  /** Set when a run is asked for while one is in progress, so the latest choice is the one drawn. */
  let again = false;
  async function run() {
    follow();
    if (!fnx) return;
    if (busy) {
      again = true;
      return;
    }
    busy = true;
    // Only the slow kernels on big graphs say they're working; quick reruns keep the last description until the next.
    if ((algo === "betweenness" || algo === "louvain") && net.x.length > 1500) out.what.textContent = "Running…";
    await frame();
    try {
      const g = graph();
      started = performance.now();
      draw.running = !reduced;
      route = [];
      tree = [];
      cutNodes = new Set();
      cutEdges = [];
      colour = [];
      weight.fill(0);
      if (algo === "path") {
        const [s, t] = ends;
        const full = fnx.run<{ order: [string, number, string | null][] }>("dijkstra", g, { source: String(s) });
        const a = fnx.run<{ path: string[] | null }>("shortest_path", g, { source: String(s), target: String(t) });
        order = full.result.order.map(([n, d, p]) => ({ node: Number(n), d, pred: p === null ? -1 : Number(p) }));
        drawnEnds = [s, t];
        maxD = Math.max(...order.map((o) => o.d), 1e-9);
        route = (a.result.path ?? []).map(Number);
        show(
          a,
          route.length
            ? `Dijkstra, node ${s} to node ${t}: ${route.length - 1} hops along the shortest weighted route. From node ${s} it settled ${fmt(order.length)} nodes, in NetworkX's heap order.`
            : `No route from node ${s} to node ${t}: they sit in different pieces of the network.`,
        );
      } else if (algo === "louvain") {
        const a = fnx.run<{ communities: string[][] | null }>("louvain", g, { seed: 7 });
        const groups = (a.result.communities ?? []).map((c) => c.map(Number));
        colour = paint(groups);
        show(
          a,
          groups.length
            ? `Louvain with seed 7: ${groups.length} communities. The largest has ${fmt(Math.max(...groups.map((c) => c.length)))} nodes.`
            : "Louvain returned no partition for this graph.",
        );
      } else if (algo === "pagerank" || algo === "betweenness") {
        const a = fnx.run<{ scores: [string, number][]; converged?: boolean }>(algo, g);
        let top = 0;
        let best = -1;
        for (const [k, v] of a.result.scores) {
          weight[Number(k)] = v;
          if (v > best) (best = v), (top = Number(k));
        }
        const hi = best || 1;
        for (let i = 0; i < weight.length; i++) weight[i] = weight[i]! / hi;
        picked = top;
        show(
          a,
          algo === "pagerank"
            ? `PageRank: node ${top} ranks first with ${best.toFixed(5)}. ${a.result.converged ? "Converged" : "Stopped"} within 100 iterations at tolerance 10⁻⁶.`
            : `Betweenness: node ${top} lies on ${(best * 100).toFixed(1)}% of all shortest paths between other pairs.`,
        );
      } else if (algo === "mst") {
        const a = fnx.run<{ edges: [string, string, number][]; total: number }>("mst", g);
        tree = a.result.edges.map(([u, v]) => [Number(u), Number(v)]);
        show(a, `Kruskal: ${fmt(tree.length)} edges, the lightest set that keeps every piece of the network connected, drawn in the order Kruskal accepted them.`);
      } else {
        const p = fnx.run<{ nodes: string[] }>("articulation_points", g);
        const b = fnx.run<{ edges: [string, string][] }>("bridges", g);
        cutNodes = new Set(p.result.nodes.map(Number));
        cutEdges = b.result.edges.map(([u, v]) => [Number(u), Number(v)]);
        show(
          { ...p, algo_us: p.algo_us + b.algo_us },
          `${fmt(cutNodes.size)} cut vertices and ${fmt(cutEdges.length)} bridges. Removing any one of them splits the network.`,
        );
      }
    } catch (error) {
      out.what.textContent = String(error instanceof Error ? error.message : error);
    } finally {
      busy = false;
      draw.poke();
      if (again) {
        again = false;
        void run();
      }
    }
  }
  function show(a: Answer<unknown>, what: string) {
    // The page's clock is rounded to 0.1 ms unless it is cross-origin isolated, so quicker runs read as under that.
    out.ms.textContent = a.algo_us < 100 ? "<0.1" : a.algo_us < 1000 ? (a.algo_us / 1000).toFixed(2) : fmt(a.algo_us / 1000, a.algo_us < 10_000 ? 2 : 1);
    out.what.textContent = what;
    out.receipt.innerHTML = receipt(a);
  }
  /** Greedy colouring of the communities' own adjacency, so neighbouring communities differ. */
  function paint(groups: number[][]): string[] {
    const of = new Int32Array(net.x.length).fill(-1);
    groups.forEach((g, i) => g.forEach((v) => (of[v] = i)));
    const touch: Set<number>[] = groups.map(() => new Set());
    for (const [a, b] of net.edges) if (of[a] !== of[b] && of[a]! >= 0 && of[b]! >= 0) touch[of[a]!]!.add(of[b]!), touch[of[b]!]!.add(of[a]!);
    const hue = new Int32Array(groups.length).fill(-1);
    const byOrder = groups.map((_, i) => i).sort((p, q) => groups[q]!.length - groups[p]!.length);
    for (const g of byOrder) {
      const used = new Set([...touch[g]!].map((h) => hue[h]));
      let h = 0;
      while (used.has(h)) h++;
      hue[g] = h % HUES.length;
    }
    return Array.from(of, (g) => (g >= 0 ? HUES[hue[g]!]! : "#5cc8ff"));
  }

  /* ---------- Drawing ---------- */
  // Node positions in canvas pixels, kept until the network or the canvas size changes.
  let px = new Float32Array(0);
  let py = new Float32Array(0);
  let placedFor: unknown[] = [];
  // When each node settles in the current route's Dijkstra order, as a share of the farthest distance (2: never).
  let settledAt = new Float32Array(0);
  let settledFor: unknown[] = [];
  /**
   * Everything the last picture was drawn from. The picture is a function of these alone, time included only
   * through how far each animation has got, so a frame whose inputs all match the last one would paint the same
   * pixels again and is skipped. Anything new the picture reads belongs in the list. (The weights are refilled in
   * place, but only by a run, which also moves `started`.)
   */
  let drawn: unknown[] = [];
  const alike = (a: unknown[], b: unknown[]) => a.length === b.length && a.every((v, i) => v === b[i]);
  /**
   * The loop sleeps once an animation's picture is final (see `settled` below), where it once ran on for 2.6 s after
   * every run. A change that comes without a frame of its own (another algorithm, a new graph or node count, or the
   * second node of a route, each drawn at the next frame while its run is still being worked out; a restored context)
   * showed at the next frame throughout those 2.6 s, so in that time it asks for the frame itself, and looks the same.
   */
  const follow = () => {
    if (!reduced && performance.now() - started <= 2600) draw.poke();
  };
  // A restored context starts blank, so the next frame draws whatever its inputs.
  canvas.addEventListener("contextrestored", () => {
    drawn = [];
    follow();
  });
  const draw = loop(root, (_, now) => {
    if (!net) return;
    const t = (now - started) / 1000;
    const n = net.x.length;
    const scale = devicePixelRatio > 2 ? 2 : devicePixelRatio || 1;
    // How far each animation has got.
    const T = reduced ? 0 : 1.7;
    const spread = algo === "path" && order.length ? (T ? Math.min(1, t / T) : 1) : 1;
    const grow = smooth(t * 1.4);
    const rise = smooth(t * 1.2);
    const shown = reduced ? tree.length : Math.floor(tree.length * smooth(t / 2.2));
    const phase = algo === "path" ? spread : algo === "louvain" ? grow : algo === "mst" ? shown : algo === "cuts" ? 0 : rise;
    // Once the phase is where its animation ends, every later frame would find the same inputs and draw nothing, so
    // the loop sleeps rather than wake for them; whatever changes the picture after that asks for a frame of its own.
    // A frame that finds the phase still on its way (a click that turns to a route mid-animation) wakes it again.
    const settled = phase === (algo === "mst" ? tree.length : algo === "cuts" ? 0 : 1);
    const awake = !reduced && !settled;
    if (draw.running !== awake) draw.running = awake;
    const inputs = [net, W, H, canvas.width, canvas.height, scale, algo, phase, order, maxD, route, drawnEnds, colour, weight, tree, cutNodes, cutEdges, picked, hover, started];
    if (alike(inputs, drawn)) return;
    drawn = inputs;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.clearRect(0, 0, W, H);
    if (!alike(placedFor, [net, W, H])) {
      placedFor = [net, W, H];
      px = new Float32Array(n);
      py = new Float32Array(n);
      for (let i = 0; i < n; i++) [px[i], py[i]] = toPx(i);
    }
    const dim = algo === "mst" || algo === "cuts" || algo === "path" ? 0.12 : 0.16;
    ctx.lineWidth = 0.8;
    if (algo === "louvain" && colour.length) {
      for (const [a, b] of net.edges) {
        const same = colour[a] === colour[b];
        ctx.strokeStyle = same ? colour[a]! : "rgba(150,180,230,0.07)";
        ctx.globalAlpha = same ? 0.34 * grow : 1;
        ctx.beginPath();
        ctx.moveTo(px[a]!, py[a]!);
        ctx.lineTo(px[b]!, py[b]!);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    } else {
      ctx.strokeStyle = `rgba(150,190,255,${dim})`;
      ctx.beginPath();
      for (const [a, b] of net.edges) {
        ctx.moveTo(px[a]!, py[a]!);
        ctx.lineTo(px[b]!, py[b]!);
      }
      ctx.stroke();
    }
    // Dijkstra's frontier: each node lights at the moment its distance is settled, then the route draws in copper.
    if (algo === "path" && order.length) {
      ctx.strokeStyle = "rgba(92,200,255,0.35)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (const o of order) {
        if (o.pred < 0 || o.d / maxD > spread) continue;
        ctx.moveTo(px[o.pred]!, py[o.pred]!);
        ctx.lineTo(px[o.node]!, py[o.node]!);
      }
      ctx.stroke();
    }
    if (algo === "mst" && tree.length) {
      ctx.strokeStyle = "rgba(79,227,193,0.75)";
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      for (let k = 0; k < shown; k++) {
        const [a, b] = tree[k]!;
        ctx.moveTo(px[a]!, py[a]!);
        ctx.lineTo(px[b]!, py[b]!);
      }
      ctx.stroke();
    }
    if (algo === "cuts" && cutEdges.length) {
      ctx.strokeStyle = "#ff7a8a";
      ctx.lineWidth = 2.4;
      ctx.shadowColor = "#ff7a8a";
      ctx.shadowBlur = 10;
      ctx.beginPath();
      for (const [a, b] of cutEdges) {
        ctx.moveTo(px[a]!, py[a]!);
        ctx.lineTo(px[b]!, py[b]!);
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
    }
    // Nodes.
    if (!alike(settledFor, [net, order, maxD])) {
      settledFor = [net, order, maxD];
      settledAt = new Float32Array(n).fill(2);
      for (const o of order) settledAt[o.node] = o.d / maxD;
    }
    for (let i = 0; i < n; i++) {
      let r = 1.8;
      let fill = "rgba(130,190,255,0.7)";
      if (algo === "louvain" && colour.length) {
        fill = colour[i]!;
        r = 2;
      } else if ((algo === "pagerank" || algo === "betweenness") && weight[i]! > 0) {
        const v = Math.sqrt(weight[i]!) * rise;
        r = 1.3 + v * (algo === "pagerank" ? 6 : 7.5);
        fill = algo === "pagerank" ? `rgba(92,200,255,${0.35 + v * 0.65})` : `rgba(255,143,87,${0.3 + v * 0.7})`;
      } else if (algo === "path" && settledAt[i]! <= spread) {
        fill = "rgba(163,223,255,0.95)";
        r = 1.9;
      } else if (algo === "cuts" && cutNodes.has(i)) {
        fill = "#ff7a8a";
        r = 3.4;
      }
      ctx.fillStyle = fill;
      ctx.beginPath();
      ctx.arc(px[i]!, py[i]!, r, 0, Math.PI * 2);
      ctx.fill();
    }
    if (algo === "cuts")
      for (const i of cutNodes) {
        ctx.strokeStyle = "rgba(255,122,138,0.6)";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.arc(px[i]!, py[i]!, 7, 0, Math.PI * 2);
        ctx.stroke();
      }
    // The route, once the frontier reaches the target.
    if (algo === "path" && route.length > 1 && spread >= (settledAt[route.at(-1)!] ?? 1)) {
      ctx.strokeStyle = "#ff9a62";
      ctx.lineWidth = 3.2;
      ctx.lineJoin = "round";
      ctx.shadowColor = "#ff8f57";
      ctx.shadowBlur = 14;
      ctx.beginPath();
      route.forEach((v, k) => (k ? ctx.lineTo(px[v]!, py[v]!) : ctx.moveTo(px[v]!, py[v]!)));
      ctx.stroke();
      ctx.shadowBlur = 0;
    }
    const ring = (i: number, c: string, rad = 7) => {
      ctx.strokeStyle = c;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(px[i]!, py[i]!, rad, 0, Math.PI * 2);
      ctx.stroke();
    };
    if (algo === "path" && order.length) {
      ring(drawnEnds[0], "#fff", 6);
      ring(drawnEnds[1], "#ff9a62", 7);
    }
    if (algo === "path" && picked !== undefined) ring(picked, "#fff", 9);
    if (picked !== undefined && algo !== "path" && algo !== "louvain" && algo !== "mst" && algo !== "cuts") ring(picked, "#fff", 10);
    if (hover >= 0) ring(hover, "rgba(255,255,255,0.8)", 5);
  }, !reduced);

  /* ---------- Size, input ---------- */
  fit(canvas, (w, h) => {
    const rebuild = !net || Math.abs(w / h - W / H) > 0.15;
    W = w;
    H = h;
    // Resizing the canvas clears it, even back to a size it had before.
    drawn = [];
    if (rebuild) {
      build();
      ends = pickEnds();
      void run();
    }
    draw.poke();
  });

  const nearest = (e: PointerEvent) => {
    const box = canvas.getBoundingClientRect();
    const mx = e.clientX - box.left;
    const my = e.clientY - box.top;
    let best = -1;
    let bd = 18 * 18;
    for (let i = 0; i < net.x.length; i++) {
      const [x, y] = toPx(i);
      const d = (x - mx) ** 2 + (y - my) ** 2;
      if (d < bd) (bd = d), (best = i);
    }
    return { best, mx, my };
  };
  canvas.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return;
    const { best, mx, my } = nearest(e);
    hover = best;
    if (best < 0) tip.hidden = true;
    else {
      const extra =
        (algo === "pagerank" || algo === "betweenness") && weight[best]! > 0
          ? `<span>${algo === "pagerank" ? "rank" : "betweenness"}, relative to the top: ${(weight[best]! * 100).toFixed(1)}%</span>`
          : `<span>Click to route ${picked === undefined ? "from" : "to"} here</span>`;
      tip.innerHTML = `<b>node ${best}</b><span>${net.adj[best]!.length} neighbours</span>${extra}`;
      tip.hidden = false;
      tip.style.left = `${Math.min(mx + 14, canvas.clientWidth - tip.offsetWidth - 8)}px`;
      tip.style.top = `${Math.max(8, my - tip.offsetHeight - 10)}px`;
    }
    draw.poke();
  });
  canvas.addEventListener("pointerleave", () => {
    hover = -1;
    tip.hidden = true;
    draw.poke();
  });
  // Results are announced to screen readers once the visitor is driving; the demo's own reruns stay quiet.
  const liveOut = $(root, ".console-out");
  const engage = () => liveOut.setAttribute("aria-live", "polite");
  canvas.addEventListener("click", (e) => {
    const { best } = nearest(e as PointerEvent);
    if (best < 0) return;
    touched = true;
    engage();
    if (algo !== "path" || picked === undefined) {
      picked = best;
      if (algo !== "path") algoSeg.set("path");
      algo = "path";
      ends = [best, ends[1]];
      out.what.textContent = `From node ${best}. Now pick where to go.`;
      draw.poke();
      return;
    }
    ends = [picked, best];
    picked = undefined;
    void run();
  });

  const algoSeg = seg(root, "algo", (v) => {
    engage();
    algo = v as Algo;
    picked = undefined;
    void run();
  });
  range(
    root,
    "nodes",
    (v) => fmt(v),
    () => undefined,
    (v) => {
      engage();
      size = v;
      build();
      ends = pickEnds();
      void run();
    },
  ).set(size);
  $(root, "[data-new]").addEventListener("click", () => {
    engage();
    seed += 1;
    build();
    ends = pickEnds();
    void run();
  });
  const pause = $(root, "[data-pause]");
  const setPaused = (p: boolean) => {
    paused = p;
    pause.setAttribute("aria-pressed", String(p));
    pause.setAttribute("aria-label", p ? "Resume picking new routes" : "Stop picking new routes");
  };
  setPaused(paused);
  pause.addEventListener("click", () => setPaused(!paused));

  // A new route every few seconds, until someone picks their own. Working one out is a long moment on a phone, so a
  // route that falls due while the page is scrolling waits until the scrolling has been still for a quarter of a
  // second, and never lands in the middle of a scroll. On a page at rest it runs on the tick, as it always has. A hero
  // off the screen skips its tick before any of that, so scrolling elsewhere on the page sets nothing waiting.
  // Scrolling is listened for only while the hero is within a screen of the viewport, not on every scroll event of
  // the whole page. If the page scrolled while nothing was listening, its coming back within reach counts as scrolling
  // then; and a hero found on the screen before the observer has said it is near has just been scrolled to.
  const QUIET = 250;
  let scrolledAt = -Infinity;
  const scrolling = () => (scrolledAt = performance.now());
  let listening = true;
  let leftAt = NaN;
  addEventListener("scroll", scrolling, { passive: true });
  new IntersectionObserver(
    ([entry]) => {
      if (entry!.isIntersecting === listening) return;
      listening = entry!.isIntersecting;
      if (listening) {
        addEventListener("scroll", scrolling, { passive: true });
        if (entry!.boundingClientRect.top !== leftAt) scrolledAt = performance.now();
      } else {
        removeEventListener("scroll", scrolling);
        leftAt = entry!.boundingClientRect.top;
      }
    },
    { rootMargin: "100% 0px" },
  ).observe(root);
  let deferred = 0;
  const autoRoute = () => {
    deferred = 0;
    if (paused || touched || busy || algo !== "path" || document.hidden) return;
    const box = root.getBoundingClientRect();
    if (box.bottom < 0 || box.top > innerHeight) return;
    const still = listening ? performance.now() - scrolledAt : 0;
    if (still < QUIET) return void (deferred = window.setTimeout(autoRoute, QUIET - still));
    ends = pickEnds();
    void run();
  };
  setInterval(() => deferred || autoRoute(), 5200);

  out.what.textContent = "Loading FrankenNetworkX…";
  try {
    fnx = await engine();
    out.receipt.textContent = `fnx-web-wasm · fnx ${fnx.version.fnx} · built from ${fnx.version.commit}`;
    await run();
  } catch (error) {
    out.what.textContent = `The engine didn't load (${error instanceof Error ? error.message : error}). Reloading the page usually fixes it.`;
  }
}
