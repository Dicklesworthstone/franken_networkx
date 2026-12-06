/**
 * Facts the page quotes from the repository's README and artifacts, with the date and workload each was measured
 * on. Numbers are copied exactly; where the README gives a range, so does the page.
 */
import reference from "./data/reference.json";

/** The tie-break orders recorded from NetworkX; the build stops unless the engine picks NetworkX's route in all. */
const ties = reference.tie.orders.length;

export const facts = {
  version: "0.4.1",
  released: "2026-11-21",
  pythonFloor: "3.10",
  networkx: "3.6.1",
  upstream: { passed: 6815, failed: 0, errors: 0, skipped: 80, plainPassed: 6816, plainSkipped: 78, date: "2026-09-24" },
  surface: { present: 4129, applicable: 4129, partial: 0, missing: 0, excluded: 796 },
  parity: { passed: 68318, failed: 0, files: 1101, date: "2026-09-24", filesNow: 1183 },
  fuzzTargets: 33,
  fuzzExecutions: "4.76 million",
  ledgers: 5,
  registered: { release: 421, main: 476 },
  crates: 12,
  gilSites: 826,
  algorithmLines: "106,504",
  algorithmFns: 687,
  witnessAlgorithms: 12,
  policies: 13,
} as const;

export type Family = "Centrality" | "Paths" | "Structure" | "Traversal" | "Build & I/O";
export interface Kernel {
  name: string;
  family: Family;
  /** NetworkX's wall time over FrankenNetworkX's. Where the README gives a range, `lo`–`x`. */
  x: number;
  lo?: number;
  /** What was measured, beyond the call's name: the workload, and the technique where it is worth knowing. Every
   * kernel on the chart is native Rust unless its note says otherwise. */
  note: string;
  /** Re-measured on 2026-07-31; the rest are the 2026-07-25 baseline. */
  again?: true;
}

/** README, "Per-family performance — current exact incumbent gates" (baseline 2026-07-25, re-measures 2026-07-31). */
export const kernels: Kernel[] = [
  { name: "closeness_centrality", family: "Centrality", x: 194.3093, note: "Multi-source BFS. 220 nodes, 900 edges." },
  { name: "k_core", family: "Structure", x: 127.6491, note: "50,000 nodes, 800,000 edges." },
  { name: "onion_layers", family: "Structure", x: 122.768, note: "10,000 nodes, 640,000 edges." },
  { name: "rich_club_coefficient", family: "Structure", x: 117.3619, note: "10,000 nodes, 40,000 edges." },
  { name: "transitive_closure", family: "Paths", x: 92.3164, note: "Directed, 200 nodes, 800 edges." },
  { name: "clustering", family: "Structure", x: 36.1146, note: "Every node; 2,000 nodes, 8,000 edges." },
  { name: "node_connectivity", family: "Structure", x: 30.1588, note: "Max-flow. 220 nodes, 900 edges." },
  { name: "triadic_census", family: "Structure", x: 20.4715, note: "Directed, 200 nodes, 800 edges." },
  { name: "square_clustering", family: "Structure", x: 18.4067, note: "10,000 nodes, 40,000 edges." },
  { name: "triangles", family: "Structure", x: 14.3397, note: "2,000 nodes, 8,000 edges." },
  { name: "k_crust", family: "Structure", x: 13.2556, note: "", again: true },
  { name: "erdos_renyi_graph", family: "Build & I/O", x: 13.15, lo: 12.87, note: "1,500 nodes.", again: true },
  { name: "dijkstra_path", family: "Paths", x: 7.6077, note: "Weighted, bidirectional, dense node ids." },
  { name: "single_source_shortest_path_length", family: "Paths", x: 5.1868, note: "Dict built in Rust.", again: true },
  { name: "kosaraju_strongly_connected_components", family: "Structure", x: 4.8474, note: "", again: true },
  { name: "all_pairs_shortest_path_length", family: "Paths", x: 4.5647, note: "300 nodes." },
  { name: "single_source_shortest_path", family: "Paths", x: 3.8952, note: "BFS." },
  { name: "all_pairs_dijkstra_path_length", family: "Paths", x: 3.6658, note: "300 nodes." },
  { name: "subgraph(view) → edges", family: "Build & I/O", x: 3.5212, note: "Induced-subgraph walk." },
  { name: "faster_could_be_isomorphic", family: "Structure", x: 3.4961, note: "1,200 nodes, 6,000 edges." },
  { name: "dfs_tree", family: "Traversal", x: 3.3439, note: "Tree built in Rust." },
  { name: "single_source_dijkstra_path_length", family: "Paths", x: 3.3325, note: "" },
  { name: "single_pair_shortest_path", family: "Paths", x: 3.3313, note: "BFS.", again: true },
  { name: "bfs_tree", family: "Traversal", x: 3.2403, note: "Tree built in Rust." },
  { name: "dfs_postorder_nodes", family: "Traversal", x: 3.0811, note: "1,200 nodes, 6,000 edges." },
  { name: "pagerank", family: "Centrality", x: 2.6361, note: "CSR built in Rust; SciPy runs nx.pagerank's power iteration." },
  { name: "to_scipy_sparse_array", family: "Build & I/O", x: 2.4758, note: "CSR assembly." },
  { name: "partition_spanning_tree", family: "Structure", x: 2.4612, note: "Kruskal with partition constraints." },
  { name: "jaccard_coefficient", family: "Centrality", x: 2.4536, note: "300 pairs." },
  { name: "dfs_successors", family: "Traversal", x: 2.3223, note: "" },
  { name: "MultiDiGraph.degree[node]", family: "Build & I/O", x: 2.2, note: "512 lookups on 2,000 nodes. 95% CI 2.11–2.27×." },
  { name: "label_propagation_communities", family: "Centrality", x: 2.1827, note: "1,200 nodes, 6,000 edges." },
  { name: "minimum_spanning_tree", family: "Structure", x: 1.9947, note: "Kruskal. 1,200 nodes, 6,000 edges." },
  { name: "to_dict_of_lists", family: "Build & I/O", x: 1.9662, note: "Row walk." },
  { name: "shortest_path", family: "Paths", x: 1.8343, note: "Weighted." },
  { name: "bidirectional_dijkstra", family: "Paths", x: 1.7916, note: "" },
  { name: "all_pairs_shortest_path", family: "Paths", x: 1.7624, note: "300 nodes, every path returned." },
  { name: "read_graph6", family: "Build & I/O", x: 1.72, note: "read_sparse6: 1.69×." },
  { name: "edges(data=True)", family: "Build & I/O", x: 1.5555, note: "", again: true },
  { name: "MultiGraph.degree[node]", family: "Build & I/O", x: 1.47, note: "512 lookups on 2,000 nodes. 95% CI 1.44–1.53×." },
  { name: "all_simple_edge_paths", family: "Paths", x: 1.3384, note: "Path enumeration." },
];
/** The kernels' speed-ups as a range, slowest to fastest, the way the README quotes it. */
export const kernelRange = `${Math.min(...kernels.map((k) => k.lo ?? k.x)).toFixed(1)}–${Math.max(...kernels.map((k) => k.x)).toFixed(0)}×`;

/** README, "Real-world end-to-end performance", SNAP ca-AstroPh prefixes, 21 alternating rounds (2026-07-29). */
export const jobs: { name: string; steps: string; x: number[] }[] = [
  { name: "Collaboration cohesion", steps: "load → components and cores → cohort subgraph → export", x: [1.4898, 1.3232, 1.2039] },
  { name: "Hub routing", steps: "load → hub rank → shortest paths and BFS tree → radius-2 subgraph → export", x: [1.5457, 1.1885, 1.2159] },
  { name: "Rich-club analysis", steps: "load → rich club and onion layers → leader subgraph → export", x: [2.1765, 1.8585, 1.8392] },
  { name: "Community detection", steps: "load → label propagation → largest community → assignments and export", x: [1.6538, 1.3622, 1.4318] },
];
export const jobSizes = [
  { n: "1,000", m: "13,410" },
  { n: "5,000", m: "77,598" },
  { n: "10,000", m: "143,680" },
];

/** crates/fnx-cgse: the V1 policy registry. */
export const registry: [algorithm: string, family: string, policy: string, term: string][] = [
  ["dijkstra", "shortest_path", "weight_then_insertion_order", "n + m·log n"],
  ["bellman_ford", "shortest_path", "insertion_order", "n·m"],
  ["bfs", "traversal", "insertion_order", "n + m"],
  ["dfs", "traversal", "insertion_order", "n + m"],
  ["max_weight_matching", "matching", "weight_then_lex", "n·m·α(n, m)"],
  ["min_weight_matching", "matching", "weight_then_lex", "n·m·α(n, m)"],
  ["connected_components", "connectivity", "lex_min", "n + m"],
  ["strongly_connected_components", "connectivity", "insertion_order", "n + m"],
  ["kruskal", "trees", "weight_then_lex", "m·log m"],
  ["prim", "trees", "weight_then_lex", "m·log n"],
  ["eulerian_circuit", "euler", "insertion_order", "m"],
  ["topological_sort", "dag", "insertion_order", "n + m"],
];
export const policyMeaning: Record<string, string> = {
  weight_then_insertion_order: "Lightest first; equal weights in the order they were pushed, as NetworkX's heap counter does.",
  insertion_order: "Neighbours in the order the edges were added.",
  weight_then_lex: "Lightest first; equal weights by the smaller label.",
  lex_min: "The smallest label first.",
};

/** The twelve workspace crates. All are on crates.io at 0.4.1. */
export const crates: [name: string, job: string, detail: string][] = [
  ["fnx-classes", "Graph, DiGraph, MultiGraph, MultiDiGraph", "Insertion-ordered slot storage; a removal tombstones a slot instead of renumbering."],
  ["fnx-algorithms", "The algorithms", "106,504 lines with inline tests; 687 public functions."],
  ["fnx-cgse", "Canonical Graph Semantics Engine", "13 tie-break policies, complexity witnesses, Blake3 decision-path hashes."],
  ["fnx-runtime", "Strict and hardened modes", "The decision rule, decision records and the evidence ledger."],
  ["fnx-python", "PyO3 bindings", "One ABI3 wheel for Python 3.10 and up. Releases the GIL at 826 call sites."],
  ["fnx-generators", "Graph generators", "Seeded through a port of CPython's random module, the Mersenne Twister NetworkX's seeds drive."],
  ["fnx-readwrite", "File formats", "Edge list, adjacency list, GraphML, GML, node-link JSON, Pajek, GEXF."],
  ["fnx-views", "Views", "Borrowed snapshots and revision-tracked cached views."],
  ["fnx-convert", "Conversions", "Dict-of-dicts, dict-of-lists, NumPy, SciPy and pandas round trips."],
  ["fnx-dispatch", "Dispatch", "Backend registry and fail-closed routing."],
  ["fnx-conformance", "Differential harness", "Replays fixtures against the NetworkX oracle and writes structured reports."],
  ["fnx-durability", "RaptorQ sidecars", "Erasure-coded copies of long-lived evidence, with scrub and decode proofs."],
];

/** README, "How a Call Flows Through the System". */
export const flow: { layer: number; title: string; where: string; text: string }[] = [
  {
    layer: 0,
    title: "You call it",
    where: "your code",
    text: "fnx.connected_components(G), or nx.connected_components(G) with the backend switched on. In backend mode NetworkX first converts G (once, if its cache is on).",
  },
  {
    layer: 1,
    title: "The Python wrapper checks the call",
    where: "python/franken_networkx/__init__.py",
    text: "It validates the arguments with NetworkX's exceptions and wording. A call shape the native path doesn't take, such as a user callable, goes to an exact NetworkX-compatible route instead.",
  },
  {
    layer: 2,
    title: "PyO3 hands over the graph and lets go of the GIL",
    where: "crates/fnx-python/src/algorithms.rs",
    text: "The binding borrows the Rust graph inside the Python object, so nothing is copied, and releases the GIL. Other Python threads keep running.",
  },
  {
    layer: 3,
    title: "The Rust kernel runs",
    where: "crates/fnx-algorithms",
    text: "It works on dense node indices taken from the insertion-ordered adjacency, so it meets nodes in NetworkX's order. Reference kernels record each tie-break into a witness.",
  },
  {
    layer: 2,
    title: "Results become Python objects",
    where: "crates/fnx-python",
    text: "With the GIL back, each component goes out as a Python set straight from Rust, in the order Rust found it. No intermediate list.",
  },
  {
    layer: 1,
    title: "You get NetworkX's type and order",
    where: "python/franken_networkx",
    text: "A generator stays a generator. For the 24 wrapper-patched functions listed in docs/raw_vs_public_audit.md, the wrapper fixes up ordering here.",
  },
];

/** README, "When to Use FrankenNetworkX (and When Not To)". */
export const useWhen = [
  "You have NetworkX code and per-call time dominates. Switch on the backend and leave the code alone.",
  "You need the same output on every run: same input and version, same order, same tie-breaks.",
  "Your pipeline is long-lived, and a change in iteration order would be a silent bug downstream.",
  "You parse graphs from sources you don't trust and want a parser that refuses or records, never guesses.",
];

/**
 * "What changes for you": everyday graph work, how it goes without FrankenNetworkX and with it, in a few words each,
 * the number that backs it and the part of the page that shows it. `art` names the card's picture (src/jobart.ts).
 * The snippets were run against franken-networkx 0.4.1.
 */
export const uses: {
  title: string;
  art: "speed" | "same" | "catch" | "threads" | "receipt" | "crates";
  before: string;
  after: string;
  code?: [source: string, lang: string];
  big: string;
  label: string;
  to: [text: string, href: string];
}[] = [
  {
    title: "Speed up code you already have",
    art: "speed",
    before: "Port to a new API",
    after: "Add one line",
    code: ['import networkx as nx\nnx.config.backend_priority = ["franken_networkx"]', "python"],
    big: kernelRange,
    label: "faster kernels",
    to: ["See the timings", "#kernels"],
  },
  {
    title: "Get the same answer every run",
    art: "same",
    before: "Hash-order ties flake",
    after: "NetworkX's pick, every run",
    big: `${ties}/${ties}`,
    label: "tie-break orders match NetworkX",
    to: ["Shuffle it yourself", "#ties"],
  },
  {
    title: "Keep the error handling you wrote",
    art: "catch",
    before: "New exceptions",
    after: "NetworkX's classes and words",
    code: ['try:\n    nx.shortest_path(G, "a", "z")\nexcept nx.NetworkXNoPath as e:\n    print(e)  # No path between a and z.', "python"],
    big: facts.upstream.passed.toLocaleString("en-US"),
    label: "NetworkX tests pass, none fail",
    to: ["Compare the outputs", "#contract"],
  },
  {
    title: "Serve queries from many threads",
    art: "threads",
    before: "Threads queue for the GIL",
    after: "Kernels release it",
    code: [
      "from concurrent.futures import ThreadPoolExecutor\n\nwith ThreadPoolExecutor() as pool:\n    dist = list(pool.map(\n        lambda s: fnx.single_source_dijkstra_path_length(G, s), sources))",
      "python",
    ],
    big: facts.gilSites.toLocaleString("en-US"),
    label: "call sites release the GIL",
    to: ["Follow one call", "#flow"],
  },
  {
    title: "Explain a result after the fact",
    art: "receipt",
    before: "Diff outputs and guess",
    after: "Read the receipt",
    code: [
      "from franken_networkx._fnx import cgse\n\npath, receipts = cgse.collect_witnesses(\n    lambda: fnx.dijkstra_path(G, 0, 33))\nreceipts[0].decision_path_hash  # same graph, same hash",
      "python",
    ],
    big: String(facts.witnessAlgorithms),
    label: "algorithms hash every tie-break",
    to: ["Run one twice", "#witness"],
  },
  {
    title: "Run the same kernels from Rust",
    art: "crates",
    before: "Hand-port tie-breaks",
    after: "Same semantics, no Python",
    code: ["cargo add fnx-classes fnx-algorithms", "bash"],
    big: String(facts.crates),
    label: `crates on crates.io at ${facts.version}`,
    to: ["Meet the crates", "#crates"],
  },
];
