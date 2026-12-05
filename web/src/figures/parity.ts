/**
 * The parity battery: FrankenNetworkX's Rust kernels on Zachary's karate club, each answer set beside the one
 * NetworkX 3.6.1 gave for the same graph (web/tools/reference.py, run in CPython when the data was made).
 *
 * The figure runs it live in the page. `bun run build` runs the same code against the same module and stops if any
 * row fails, so the page cannot show a verdict the build has not seen.
 */
import type { Engine } from "./engine";

export interface Reference {
  networkx: string;
  python: string;
  karate: {
    nodes: string[];
    edges: [string, string, number][];
    club: Record<string, string>;
    answers: Record<string, unknown>;
  };
}

export type Verdict = "identical" | "same set" | "same values";
export interface Row {
  id: string;
  /** What was asked, as a NetworkX caller would write it. */
  call: string;
  /** How the two answers are compared. */
  rule: string;
  verdict: Verdict | "different";
  detail: string;
  us: number;
}

type Pairs = [string, number][];
const J = JSON.stringify;
const sorted = (groups: string[][]) => groups.map((g) => [...g].sort()).sort((a, b) => (J(a) < J(b) ? -1 : 1));
const undirected = (edges: string[][]) => edges.map(([u, v]) => (u! < v! ? `${u}–${v}` : `${v}–${u}`)).sort();

function exact(a: unknown, b: unknown, what: string): [Verdict | "different", string] {
  return J(a) === J(b) ? ["identical", what] : ["different", "The two answers differ."];
}
function asSet(a: string[][], b: string[][], what: string): [Verdict | "different", string] {
  return J(sorted(a)) === J(sorted(b)) ? ["same set", what] : ["different", "The groups differ."];
}
function values(a: Pairs, b: Pairs, tol: number): [Verdict | "different", string] {
  if (J(a.map((p) => p[0])) !== J(b.map((p) => p[0]))) return ["different", "The nodes come back in a different order."];
  const theirs = new Map(b);
  let worst = 0;
  for (const [k, v] of a) worst = Math.max(worst, Math.abs(v - (theirs.get(k) ?? Number.NaN)));
  if (!(worst <= tol)) return ["different", `Largest difference ${worst.toExponential(2)}.`];
  return worst === 0
    ? ["identical", `${a.length} scores, same order, every digit equal.`]
    : ["same values", `${a.length} scores, same order; largest difference ${worst.toExponential(1)}.`];
}

/** Each row: the call a NetworkX user writes, the kernel that answers it here, and how the answers are compared. */
export const battery: {
  id: string;
  call: string;
  rule: string;
  algo: string;
  args?: Record<string, unknown>;
  check: (fnx: any, nx: any, answers: Record<string, any>) => [Verdict | "different", string];
}[] = [
  {
    id: "shortest_path",
    call: 'shortest_path(G, "16", "25", weight="weight")',
    rule: "Same path, node for node",
    algo: "shortest_path",
    args: { source: "16", target: "25" },
    check: (f, n) => exact(f.path, n, f.path ? f.path.join(" → ") : "No path came back."),
  },
  {
    id: "dijkstra_order",
    call: 'single_source_dijkstra(G, "0")',
    rule: "Same distances, in the order Dijkstra settles them",
    algo: "dijkstra",
    args: { source: "0" },
    check: (f, n) => exact(f.order.map((o: unknown[]) => [o[0], o[1]]), n, `${n.length} nodes, settled in the same order.`),
  },
  {
    id: "bfs_edges",
    call: 'bfs_edges(G, "0")',
    rule: "Same tree edges, in the same order",
    algo: "bfs_edges",
    args: { source: "0" },
    check: (f, n) => exact(f.edges, n, `${n.length} edges in the same order.`),
  },
  {
    id: "bfs_layers",
    call: 'bfs_layers(G, "0")',
    rule: "Same layers, same order within each",
    algo: "bfs_layers",
    args: { source: "0" },
    check: (f, n) => exact(f.layers, n, `${n.length} layers: ${n.map((l: string[]) => l.length).join(" + ")} nodes.`),
  },
  {
    id: "components",
    call: "connected_components(G)",
    rule: "Same groups of nodes",
    algo: "components",
    check: (f, n) => asSet(f.components, n, `${n.length} component of ${n[0]?.length} nodes.`),
  },
  {
    id: "betweenness",
    call: "betweenness_centrality(G)",
    rule: "Same scores, same node order",
    algo: "betweenness",
    check: (f, n) => values(f.scores, n, 1e-12),
  },
  {
    id: "closeness",
    call: "closeness_centrality(G)",
    rule: "Same scores, same node order",
    algo: "closeness",
    check: (f, n) => values(f.scores, n, 1e-12),
  },
  {
    id: "clustering",
    call: "clustering(G)",
    rule: "Same coefficients, same node order",
    algo: "clustering",
    check: (f, n) => values(f.scores, n, 1e-12),
  },
  {
    id: "pagerank",
    call: "pagerank(G, weight=None)",
    rule: "Same ranks to within the solver tolerance",
    algo: "pagerank",
    // Both run power iteration to tol=1e-6 over n nodes, so agreement is to about that, not to the last digit.
    check: (f, n) => values(f.scores, n, 1e-6),
  },
  {
    id: "triangles",
    call: "triangles(G)",
    rule: "Same counts, same node order",
    algo: "triangles",
    check: (f, n) => exact(f.counts, n, `${n.reduce((s: number, p: [string, number]) => s + p[1], 0) / 3} triangles.`),
  },
  {
    id: "core_number",
    call: "core_number(G)",
    rule: "Same cores, same node order",
    algo: "core_number",
    check: (f, n) => exact(f.cores, n, `Deepest core: ${Math.max(...n.map((p: [string, number]) => p[1]))}.`),
  },
  {
    id: "louvain",
    call: "louvain_communities(G, seed=7)",
    rule: "Same communities for the same seed",
    algo: "louvain",
    args: { seed: 7 },
    check: (f, n) => asSet(f.communities, n, `${n.length} communities of ${n.map((c: string[]) => c.length).join(", ")}.`),
  },
  {
    id: "mst",
    call: "minimum_spanning_tree(G)",
    rule: "Same tree edges and total weight",
    algo: "mst",
    check: (f, n, all) =>
      J(undirected(f.edges)) === J(undirected(n)) && f.total === all.mst_total
        ? ["same set", `${n.length} edges, total weight ${all.mst_total}.`]
        : ["different", "The trees differ."],
  },
  {
    id: "articulation_points",
    call: "articulation_points(G)",
    rule: "Same nodes, same order",
    algo: "articulation_points",
    check: (f, n) => exact(f.nodes, n, `Cut vertex: ${n.join(", ")}.`),
  },
  {
    id: "bridges",
    call: "bridges(G)",
    rule: "Same edges, same order",
    algo: "bridges",
    check: (f, n) => exact(f.edges, n, `Bridge: ${n.map((e: string[]) => e.join("–")).join(", ")}.`),
  },
  {
    id: "max_weight_matching",
    call: "max_weight_matching(G)",
    rule: "Same pairs",
    algo: "max_weight_matching",
    check: (f, n) => asSet(f.pairs, n, `${n.length} pairs.`),
  },
];

/** Runs the battery. Graph construction is part of each call, as it would be for a caller. */
export function runBattery(engine: Engine, ref: Reference): Row[] {
  const graph = { nodes: ref.karate.nodes, edges: ref.karate.edges };
  const answers = ref.karate.answers as Record<string, any>;
  return battery.map((b) => {
    try {
      const got = engine.run<any>(b.algo, graph, b.args);
      const [verdict, detail] = b.check(got.result, answers[b.id], answers);
      return { id: b.id, call: b.call, rule: b.rule, verdict, detail, us: got.algo_us };
    } catch (error) {
      return { id: b.id, call: b.call, rule: b.rule, verdict: "different", detail: String(error), us: 0 };
    }
  });
}
