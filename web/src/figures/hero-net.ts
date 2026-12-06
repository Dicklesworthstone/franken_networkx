/**
 * The 3D hero's network and what the console asks of it. Nodes fill an organic volume (a few overlapping lobes, with a
 * thin strand out to each of two small satellite clusters), each joined to the neighbours within a radius and weighted
 * by the distance. Every answer the scene draws comes from FrankenNetworkX's own Rust crates in WebAssembly (`solve`);
 * this module builds the graph and words the result. No DOM and no three.js, so the tests can run it.
 */
import type { Answer, Engine, GraphIn, Witness } from "./engine";
import { dur, fmt, rng } from "./lib";

export type Algo = "path" | "louvain" | "pagerank" | "betweenness" | "mst" | "cuts";

export interface Cloud {
  n: number;
  /** x, y, z of each node. */
  pos: Float32Array;
  /** [a, b, length], a < b. */
  edges: [number, number, number][];
  adj: number[][];
  /** The largest connected piece, so a random route always exists. */
  giant: number[];
  /** The radius within which nodes are joined. */
  reach: number;
  /** A ball about the origin that holds every node. */
  radius: number;
}

type V3 = [number, number, number];

/**
 * Scatters about `n` nodes through the volume with a minimum spacing, strings the strands, then joins every pair
 * closer than the radius that gives a mean degree of about seven.
 */
export function makeCloud(n: number, seed: number): Cloud {
  const draw = rng(seed * 7919 + 13);
  const spin = draw() * Math.PI * 2;
  // The body: three or four flattened lobes about the origin, overlapping, so the whole has waists between them.
  const lobes: { c: V3; a: V3 }[] = [];
  const count = 3 + Math.floor(draw() * 2);
  for (let i = 0; i < count; i++) {
    const ang = spin + (i / count) * Math.PI * 2 + (draw() - 0.5) * 0.8;
    const out = i === 0 ? 0.08 : 0.42 + draw() * 0.22;
    lobes.push({
      c: [Math.cos(ang) * out * 1.25, (draw() - 0.5) * 0.28, Math.sin(ang) * out * 0.95],
      a: [0.46 + draw() * 0.2, 0.3 + draw() * 0.12, 0.4 + draw() * 0.18],
    });
  }
  const inBody = (x: number, y: number, z: number) =>
    lobes.some(({ c, a }) => ((x - c[0]) / a[0]) ** 2 + ((y - c[1]) / a[1]) ** 2 + ((z - c[2]) / a[2]) ** 2 < 1);
  // Two satellites, on either side, far enough out that a strand of single nodes reaches them.
  const sats: { c: V3; r: number }[] = [];
  for (let i = 0; i < 2; i++) {
    const ang = spin + 0.6 + i * Math.PI + (draw() - 0.5) * 0.9;
    const out = 1.3 + draw() * 0.18;
    sats.push({ c: [Math.cos(ang) * out, (draw() - 0.5) * 0.5, Math.sin(ang) * out * 0.8], r: 0.15 + draw() * 0.06 });
  }
  const inSat = (x: number, y: number, z: number) => sats.some(({ c, r }) => (x - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2 < r * r);
  const inside = (x: number, y: number, z: number) => inBody(x, y, z) || inSat(x, y, z);

  // The volume, by sampling, sets the joining radius: a mean of eight neighbours in the open, a little under seven
  // with the surface counted.
  const B: V3 = [1.75, 0.85, 1.5];
  let hits = 0;
  const SAMPLES = 12000;
  const probe = rng(seed * 31 + 5);
  for (let i = 0; i < SAMPLES; i++) if (inside((probe() * 2 - 1) * B[0], (probe() * 2 - 1) * B[1], (probe() * 2 - 1) * B[2])) hits++;
  const volume = (hits / SAMPLES) * 8 * B[0] * B[1] * B[2];
  const reach = Math.cbrt((8.6 * 3 * volume) / (4 * Math.PI * n));
  const spacing = reach * 0.5;

  const cell = reach;
  const dims: V3 = [Math.ceil((2 * B[0]) / cell) + 1, Math.ceil((2 * B[1]) / cell) + 1, Math.ceil((2 * B[2]) / cell) + 1];
  const grid: number[][] = Array.from({ length: dims[0] * dims[1] * dims[2] }, () => []);
  const cellOf = (x: number, y: number, z: number): V3 => [
    Math.min(dims[0] - 1, Math.max(0, Math.floor((x + B[0]) / cell))),
    Math.min(dims[1] - 1, Math.max(0, Math.floor((y + B[1]) / cell))),
    Math.min(dims[2] - 1, Math.max(0, Math.floor((z + B[2]) / cell))),
  ];
  const xs: number[] = [];
  const near = (x: number, y: number, z: number, d: number, each?: (k: number) => void) => {
    const [cx, cy, cz] = cellOf(x, y, z);
    for (let i = Math.max(0, cx - 1); i <= Math.min(dims[0] - 1, cx + 1); i++)
      for (let j = Math.max(0, cy - 1); j <= Math.min(dims[1] - 1, cy + 1); j++)
        for (let k = Math.max(0, cz - 1); k <= Math.min(dims[2] - 1, cz + 1); k++)
          for (const m of grid[(k * dims[1] + j) * dims[0] + i]!) {
            if ((xs[m * 3]! - x) ** 2 + (xs[m * 3 + 1]! - y) ** 2 + (xs[m * 3 + 2]! - z) ** 2 >= d * d) continue;
            if (!each) return true;
            each(m);
          }
    return false;
  };
  const place = (x: number, y: number, z: number) => {
    const [i, j, k] = cellOf(x, y, z);
    grid[(k * dims[1] + j) * dims[0] + i]!.push(xs.length / 3);
    xs.push(x, y, z);
  };

  // The strands first: single nodes in a line from each satellite's edge to the body's, each within reach of the next
  // and out of reach of the one after, so every link on the way is a bridge.
  for (const s of sats) {
    const len = Math.hypot(...s.c);
    const dir: V3 = [-s.c[0] / len, -s.c[1] / len, -s.c[2] / len];
    // A sideways direction for the jitter.
    const side: V3 = [-dir[2], 0, dir[0]];
    let t = s.r + reach * 0.45;
    for (let guard = 0; guard < 64; guard++) {
      const wob = (draw() - 0.5) * reach * 0.24;
      const x = s.c[0] + dir[0] * t + side[0] * wob;
      const y = s.c[1] + dir[1] * t + (draw() - 0.5) * reach * 0.2;
      const z = s.c[2] + dir[2] * t + side[2] * wob;
      if (inBody(x, y, z)) break;
      place(x, y, z);
      t += reach * 0.7;
    }
  }
  for (let tries = 0; xs.length < n * 3 && tries < n * 60; tries++) {
    const x = (draw() * 2 - 1) * B[0];
    const y = (draw() * 2 - 1) * B[1];
    const z = (draw() * 2 - 1) * B[2];
    if (!inside(x, y, z) || near(x, y, z, spacing)) continue;
    place(x, y, z);
  }

  const total = xs.length / 3;
  const edges: [number, number, number][] = [];
  const adj: number[][] = Array.from({ length: total }, () => []);
  for (let a = 0; a < total; a++)
    near(xs[a * 3]!, xs[a * 3 + 1]!, xs[a * 3 + 2]!, reach, (b) => {
      if (b <= a) return;
      const d = Math.hypot(xs[a * 3]! - xs[b * 3]!, xs[a * 3 + 1]! - xs[b * 3 + 1]!, xs[a * 3 + 2]! - xs[b * 3 + 2]!);
      edges.push([a, b, Math.round(d * 10000) / 10000]);
      adj[a]!.push(b);
      adj[b]!.push(a);
    });
  const seenAt = new Int32Array(total).fill(-1);
  let giant: number[] = [];
  for (let s = 0; s < total; s++) {
    if (seenAt[s] !== -1) continue;
    const part = [s];
    seenAt[s] = s;
    for (let q = 0; q < part.length; q++) for (const t of adj[part[q]!]!) if (seenAt[t] === -1) (seenAt[t] = s), part.push(t);
    if (part.length > giant.length) giant = part;
  }
  let radius = 0;
  for (let i = 0; i < total; i++) radius = Math.max(radius, Math.hypot(xs[i * 3]!, xs[i * 3 + 1]!, xs[i * 3 + 2]!));
  return { n: total, pos: Float32Array.from(xs), edges, adj, giant, reach, radius };
}

/** The graph as the engine takes it: nodes by number, in order, then the weighted edges. */
export const graphOf = (c: Cloud): GraphIn => ({
  nodes: Array.from({ length: c.n }, (_, i) => String(i)),
  edges: c.edges.map(([a, b, w]) => [String(a), String(b), w] as [string, string, number]),
});

/** What one run of the console left to draw. */
export interface Solved {
  algo: Algo;
  /** The run whose time and receipt the console shows. */
  answer: Answer<unknown>;
  text: string;
  /** Dijkstra from the route's source: every node it settled, in NetworkX's heap order, with its distance. */
  order: { node: number; d: number; pred: number }[];
  maxD: number;
  route: number[];
  ends: [number, number];
  groups: number[][];
  /** Scores divided by the largest; empty unless ranked. */
  weight: Float32Array;
  top: number;
  best: number;
  /** Spanning-tree edges in the order Kruskal accepted them. */
  tree: [number, number][];
  cutNodes: number[];
  cutEdges: [number, number][];
}

/** Runs one algorithm of the console on the graph, in the engine. */
export function solve(fnx: Engine, g: GraphIn, n: number, algo: Algo, ends: [number, number]): Solved {
  const s: Solved = { algo, answer: undefined as unknown as Answer<unknown>, text: "", order: [], maxD: 1, route: [], ends, groups: [], weight: new Float32Array(0), top: -1, best: 0, tree: [], cutNodes: [], cutEdges: [] };
  if (algo === "path") {
    const [a, b] = ends;
    const full = fnx.run<{ order: [string, number, string | null][] }>("dijkstra", g, { source: String(a) });
    const p = fnx.run<{ path: string[] | null }>("shortest_path", g, { source: String(a), target: String(b) });
    s.order = full.result.order.map(([v, d, pred]) => ({ node: Number(v), d, pred: pred === null ? -1 : Number(pred) }));
    s.maxD = s.order.reduce((m, o) => Math.max(m, o.d), 1e-9);
    s.route = (p.result.path ?? []).map(Number);
    s.answer = p;
    s.text = s.route.length
      ? `Dijkstra, node ${a} to node ${b}: ${s.route.length - 1} hops along the shortest weighted route. From node ${a} it settled ${fmt(s.order.length)} nodes, in NetworkX's heap order.`
      : `No route from node ${a} to node ${b}: they sit in different pieces of the network.`;
  } else if (algo === "louvain") {
    const r = fnx.run<{ communities: string[][] | null }>("louvain", g, { seed: 7 });
    s.groups = (r.result.communities ?? []).map((c) => c.map(Number));
    s.answer = r;
    s.text = s.groups.length
      ? `Louvain with seed 7: ${s.groups.length} communities. The largest has ${fmt(Math.max(...s.groups.map((c) => c.length)))} nodes.`
      : "Louvain returned no partition for this graph.";
  } else if (algo === "pagerank" || algo === "betweenness") {
    const r = fnx.run<{ scores: [string, number][]; converged?: boolean }>(algo, g);
    s.weight = new Float32Array(n);
    s.best = -1;
    for (const [k, v] of r.result.scores) {
      s.weight[Number(k)] = v;
      if (v > s.best) (s.best = v), (s.top = Number(k));
    }
    const hi = s.best || 1;
    for (let i = 0; i < n; i++) s.weight[i] = s.weight[i]! / hi;
    s.answer = r;
    s.text =
      algo === "pagerank"
        ? `PageRank: node ${s.top} ranks first with ${s.best.toFixed(5)}. ${r.result.converged ? "Converged" : "Stopped"} within 100 iterations at tolerance 10⁻⁶.`
        : `Betweenness: node ${s.top} lies on ${(s.best * 100).toFixed(1)}% of all shortest paths between other pairs.`;
  } else if (algo === "mst") {
    const r = fnx.run<{ edges: [string, string, number][]; total: number }>("mst", g);
    s.tree = r.result.edges.map(([u, v]) => [Number(u), Number(v)]);
    s.answer = r;
    s.text = `Kruskal: ${fmt(s.tree.length)} edges, the lightest set that keeps every piece of the network connected, drawn in the order Kruskal accepted them.`;
  } else {
    const p = fnx.run<{ nodes: string[] }>("articulation_points", g);
    const b = fnx.run<{ edges: [string, string][] }>("bridges", g);
    s.cutNodes = p.result.nodes.map(Number);
    s.cutEdges = b.result.edges.map(([u, v]) => [Number(u), Number(v)]);
    s.answer = { ...p, algo_us: p.algo_us + b.algo_us };
    s.text = `${fmt(s.cutNodes.length)} cut vertices and ${fmt(s.cutEdges.length)} bridges. Removing any one of them splits the network.`;
  }
  return s;
}

/** The kernel's time as the tally shows it. The page's clock is rounded to 0.1 ms unless cross-origin isolated. */
export const tally = (a: Answer<unknown>) =>
  a.algo_us < 100 ? "<0.1" : a.algo_us < 1000 ? (a.algo_us / 1000).toFixed(2) : fmt(a.algo_us / 1000, a.algo_us < 10_000 ? 2 : 1);

/** The receipt line: the run's witness, or what was built. HTML. */
export function receipt(a: Answer<unknown>) {
  const w: Witness | undefined = a.witnesses[0];
  return w
    ? `witness · ${w.policy} · ${fmt(w.observed)} ops ≤ ${fmt(w.admitted ?? 0)} · blake3 <b>${w.hash.slice(0, 16)}</b>…`
    : `${fmt(a.n)} nodes · ${fmt(a.m)} edges · graph built in ${dur(a.build_us)}`;
}

/**
 * A colour for each community, greedily, so that neighbouring communities differ: an index into a palette of
 * `hues`, for each node (-1 for none).
 */
export function colourGroups(groups: number[][], edges: [number, number, number][], n: number, hues: number): Int16Array {
  const of = new Int32Array(n).fill(-1);
  groups.forEach((g, i) => g.forEach((v) => (of[v] = i)));
  const touch: Set<number>[] = groups.map(() => new Set());
  for (const [a, b] of edges) if (of[a] !== of[b] && of[a]! >= 0 && of[b]! >= 0) touch[of[a]!]!.add(of[b]!), touch[of[b]!]!.add(of[a]!);
  const hue = new Int32Array(groups.length).fill(-1);
  const bySize = groups.map((_, i) => i).sort((p, q) => groups[q]!.length - groups[p]!.length);
  for (const g of bySize) {
    const used = new Set([...touch[g]!].map((h) => hue[h]));
    let h = 0;
    while (used.has(h)) h++;
    hue[g] = h % hues;
  }
  return Int16Array.from(of, (g) => (g >= 0 ? hue[g]! : -1));
}
