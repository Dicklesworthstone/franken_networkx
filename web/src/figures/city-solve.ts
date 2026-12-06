/**
 * What Euler's city asks of FrankenNetworkX, and how each answer is read. Every call goes to the engine (the crates
 * compiled to WebAssembly); the page runs these in a worker, and the build runs the very same functions against
 * NetworkX's recorded answers. No DOM.
 */
import type { Engine, GraphIn } from "./engine";

/** Dijkstra from `s`, stopping once `t` settles: networkx's `single_source_dijkstra(G, s, t, weight="weight")`. */
export interface Route {
  /** Nodes in the order Dijkstra settled them, with each one's distance and the node it was reached from. */
  nodes: Int32Array;
  dist: Float64Array;
  pred: Int32Array;
  /** The route from s to t, read back along the predecessors. Empty when t is out of reach. */
  path: number[];
  /** Metres, or Infinity. */
  length: number;
  us: number;
}

export function route(fnx: Engine, g: GraphIn, s: number, t: number): Route {
  const r = fnx.run<{ nodes: number[]; dist: number[]; pred: number[] }>("settle", g, { source: String(s), target: String(t) });
  const nodes = Int32Array.from(r.result.nodes);
  const dist = Float64Array.from(r.result.dist);
  const pred = Int32Array.from(r.result.pred);
  const k = nodes.length;
  const reached = k > 0 && nodes[k - 1] === t;
  const path: number[] = [];
  if (reached) {
    const from = new Map<number, number>();
    for (let i = 0; i < k; i++) from.set(nodes[i]!, pred[i]!);
    for (let v = t; v >= 0; v = from.get(v)!) path.unshift(v);
  }
  return { nodes, dist, pred, path, length: reached ? dist[k - 1]! : Infinity, us: r.algo_us };
}

/** Sources per call when betweenness runs in slices: each slice is one engine call, so the page can show progress. */
export const SLICE = 160;

export interface BrandesStep {
  done: number;
  total: number;
  /** Brandes's half-sums so far, by node: the shares of the sources done. */
  half: Float64Array;
  /** Kernel time so far, in microseconds. */
  us: number;
}

/**
 * Weighted betweenness in slices of `slice` sources, in node order. Each slice is the engine's Brandes from those
 * sources to every node (`betweenness_centrality_subset` with every node a target, unnormalised); the slices add up
 * to the whole. Yields after every slice.
 */
export function* brandes(fnx: Engine, g: GraphIn, slice = SLICE): Generator<BrandesStep> {
  const n = g.nodes!.length;
  const half = new Float64Array(n);
  let us = 0;
  for (let at = 0; at < n; at += slice) {
    const r = fnx.run<{ values: number[] }>("betweenness", g, { weight: true, sources: g.nodes!.slice(at, at + slice) });
    const values = r.result.values;
    for (let i = 0; i < n; i++) half[i]! += values[i]!;
    us += r.algo_us;
    yield { done: Math.min(n, at + slice), total: n, half, us };
  }
}

/**
 * networkx's normalisation, `normalized=True`: the share of all pairs of other nodes whose shortest routes pass
 * through each node. The half-sums are doubled back (exactly) and scaled as networkx scales its sum.
 */
export function normalise(half: Float64Array): Float64Array {
  const n = half.length;
  const scale = n > 2 ? 1 / ((n - 1) * (n - 2)) : 1;
  return Float64Array.from(half, (v) => v * 2 * scale);
}

/** Nodes by score, highest first; ties by node order. */
export const ranked = (scores: Float64Array, k: number) =>
  Array.from(scores.keys())
    .sort((a, b) => scores[b]! - scores[a]! || a - b)
    .slice(0, k);

export interface Cuts {
  /** Bridges (cut edges) in the engine's order, which is networkx's. */
  bridges: [number, number][];
  /** Articulation points in the engine's order. */
  points: number[];
  /** For each bridge, how many nodes its loss cuts off from the larger side. */
  cutOff: Int32Array;
  us: number;
}

/**
 * Bridges and articulation points, then the pieces the city falls into with every bridge removed (the engine's
 * connected components), so each bridge can say how much it holds on.
 */
export function cuts(fnx: Engine, g: GraphIn): Cuts {
  const b = fnx.run<{ edges: [string, string][] }>("bridges", g);
  const a = fnx.run<{ nodes: string[] }>("articulation_points", g);
  const bridges = b.result.edges.map(([u, v]) => [Number(u), Number(v)] as [number, number]);
  const cut = new Set(bridges.map(([u, v]) => (u < v ? `${u} ${v}` : `${v} ${u}`)));
  const rest: GraphIn = {
    nodes: g.nodes,
    edges: g.edges.filter(([u, v]) => !cut.has(Number(u) < Number(v) ? `${u} ${v}` : `${v} ${u}`)),
  };
  const c = fnx.run<{ components: string[][] }>("components", rest);
  // The bridge tree: one vertex per piece, one edge per bridge. Rooted at the largest piece, a bridge cuts off
  // whatever hangs below it.
  const n = g.nodes!.length;
  const piece = new Int32Array(n);
  const size: number[] = [];
  c.result.components.forEach((part, i) => {
    for (const v of part) piece[Number(v)] = i;
    size.push(part.length);
  });
  const adj: [number, number][][] = size.map(() => []);
  bridges.forEach(([u, v], k) => {
    adj[piece[u]!]!.push([piece[v]!, k]);
    adj[piece[v]!]!.push([piece[u]!, k]);
  });
  const root = size.indexOf(Math.max(...size));
  const below = Int32Array.from(size);
  const parentEdge = new Int32Array(size.length).fill(-1);
  const order: number[] = [root];
  const seen = new Uint8Array(size.length);
  seen[root] = 1;
  for (let i = 0; i < order.length; i++)
    for (const [w, k] of adj[order[i]!]!)
      if (!seen[w]) {
        seen[w] = 1;
        parentEdge[w] = k;
        order.push(w);
      }
  const cutOff = new Int32Array(bridges.length);
  const parentOf = (w: number) => {
    const [u, v] = bridges[parentEdge[w]!]!;
    return piece[u] === w ? piece[v]! : piece[u]!;
  };
  for (let i = order.length - 1; i > 0; i--) {
    const w = order[i]!;
    below[parentOf(w)]! += below[w]!;
    cutOff[parentEdge[w]!] = below[w]!;
  }
  return { bridges, points: a.result.nodes.map(Number), cutOff, us: b.algo_us + a.algo_us + c.algo_us };
}

export interface Districts {
  /** Communities, each a list of nodes, largest first. */
  groups: number[][];
  /** The engine's communities as it returned them, for comparison with networkx. */
  raw: string[][];
  us: number;
}

/** Louvain with seed 7 on the street pattern alone (every street weighs 1). */
export function districts(fnx: Engine, unweighted: GraphIn): Districts {
  const r = fnx.run<{ communities: string[][] }>("louvain", unweighted, { seed: 7 });
  const groups = r.result.communities.map((c) => c.map(Number)).sort((a, b) => b.length - a.length);
  return { groups, raw: r.result.communities, us: r.algo_us };
}
