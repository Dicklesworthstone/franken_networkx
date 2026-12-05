/**
 * The Lab's shared logic: the questions it asks of a graph, how the engine answers each, how NetworkX's recorded
 * answer is compared with the engine's, and the fingerprint the race and the build use to compare large results.
 */
import type { Engine } from "./engine";

export interface Network {
  id: string;
  title: string;
  about: string;
  call: string;
  nodes: string[];
  edges: ([string, string] | [string, string, number])[];
  labels: Record<string, string>;
  groups: Record<string, string>;
  pos: Record<string, [number, number]>;
  route: [string, string];
  answers: {
    betweenness: [string, number][];
    pagerank: [string, number][];
    louvain: string[][];
    core_number: [string, number][];
    clustering: [string, number][];
    articulation_points: string[];
    bridges: [string, string][];
    route: string[];
  };
}

export type Question = "betweenness" | "pagerank" | "louvain" | "core_number" | "clustering" | "cuts" | "route";
export const QUESTIONS: { id: Question; ask: string; call: string; tell: string }[] = [
  { id: "betweenness", ask: "Who brokers?", call: "betweenness_centrality(G)", tell: "share of shortest paths through each node" },
  { id: "pagerank", ask: "Who matters most?", call: "pagerank(G, weight=None)", tell: "PageRank score" },
  { id: "louvain", ask: "Which groups form?", call: "louvain_communities(G, seed=7)", tell: "communities found" },
  { id: "core_number", ask: "Who is in the core?", call: "core_number(G)", tell: "k-core each node belongs to" },
  { id: "clustering", ask: "Whose friends know each other?", call: "clustering(G)", tell: "share of a node's neighbours that are linked" },
  { id: "cuts", ask: "Where would it break?", call: "articulation_points(G), bridges(G)", tell: "cut nodes and bridges" },
  { id: "route", ask: "How are two linked?", call: "shortest_path(G, a, b)", tell: "fewest hops between two nodes" },
];

export const sets = (groups: string[][]) => groups.map((g) => [...g].sort()).sort((a, b) => (a.join("\u0000") < b.join("\u0000") ? -1 : 1));

export interface Answer {
  /** A number per node, in NetworkX's node order, where the question has one. */
  scores?: [string, number][];
  communities?: string[][];
  cutNodes?: string[];
  bridges?: [string, string][];
  path?: string[];
  /** Wall time of the call, and the kernel's own time in microseconds. */
  ms: number;
  us: number;
}

/** Asks the engine one question about a graph. */
export function ask(engine: Engine, q: Question, graph: { nodes: string[]; edges: Network["edges"] }, route?: [string, string]): Answer {
  const g = { nodes: graph.nodes, edges: graph.edges };
  switch (q) {
    case "betweenness":
    case "pagerank":
    case "clustering": {
      const r = engine.run<{ scores: [string, number][] }>(q, g);
      return { scores: r.result.scores, ms: r.ms, us: r.algo_us };
    }
    case "core_number": {
      const r = engine.run<{ cores: [string, number][] }>("core_number", g);
      return { scores: r.result.cores, ms: r.ms, us: r.algo_us };
    }
    case "louvain": {
      const r = engine.run<{ communities: string[][] }>("louvain", g, { seed: 7 });
      return { communities: r.result.communities, ms: r.ms, us: r.algo_us };
    }
    case "cuts": {
      const a = engine.run<{ nodes: string[] }>("articulation_points", g);
      const b = engine.run<{ edges: [string, string][] }>("bridges", g);
      return { cutNodes: a.result.nodes, bridges: b.result.edges, ms: a.ms + b.ms, us: a.algo_us + b.algo_us };
    }
    case "route": {
      const [source, target] = route ?? [graph.nodes[0]!, graph.nodes.at(-1)!];
      const r = engine.run<{ path: string[] }>("shortest_path", g, { source, target, weighted: false });
      return { path: r.result.path, ms: r.ms, us: r.algo_us };
    }
  }
}

/** True when the engine's answer is NetworkX's: the same values, in the same order where NetworkX's has one. */
export function same(q: Question, mine: Answer, theirs: Network["answers"], route?: string[]): boolean {
  const eqPairs = (a?: [string, number][], b?: [string, number][]) =>
    !!a && !!b && a.length === b.length && a.every(([n, v], i) => n === b[i]![0] && (v === b[i]![1] || Math.abs(v - b[i]![1]) <= 1e-12 * Math.max(1, Math.abs(v))));
  switch (q) {
    case "betweenness":
    case "clustering":
    case "core_number":
      return eqPairs(mine.scores, theirs[q]);
    case "pagerank":
      // Both solvers stop once the change falls below 1e-6, so agreement is promised to that tolerance.
      return !!mine.scores && mine.scores.length === theirs.pagerank.length && mine.scores.every(([n, v], i) => n === theirs.pagerank[i]![0] && Math.abs(v - theirs.pagerank[i]![1]) < 1e-6);
    case "louvain":
      return JSON.stringify(sets(mine.communities ?? [])) === JSON.stringify(theirs.louvain);
    case "cuts":
      return JSON.stringify(mine.cutNodes) === JSON.stringify(theirs.articulation_points) && JSON.stringify(mine.bridges) === JSON.stringify(theirs.bridges);
    case "route":
      return JSON.stringify(mine.path) === JSON.stringify(route ?? theirs.route);
  }
}

/** Order and values of a node → number result, summed exactly as tools/networks.py sums them. */
export async function fingerprint(scores: [string, number][]) {
  const bytes = new TextEncoder().encode(JSON.stringify(scores.map(([n]) => n)));
  const names = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
  let sum = 0;
  let weighted = 0;
  let squares = 0;
  scores.forEach(([, v], i) => {
    sum += v;
    weighted += (i + 1) * v;
    squares += v * v;
  });
  return { count: scores.length, names, sum, weighted, squares };
}

export async function sha256(text: string) {
  const bytes = new TextEncoder().encode(text);
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
}
