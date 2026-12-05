/**
 * Facts the page quotes from the repository's README and artifacts, with the date and workload each was measured
 * on. Numbers are copied exactly; where the README gives a range, so does the page.
 */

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
  note: string;
}

/** README, "Per-family performance — current exact incumbent gates" (baseline 2026-07-25, re-measures 2026-07-31). */
export const kernels: Kernel[] = [
  { name: "closeness_centrality", family: "Centrality", x: 194.3093, note: "Native multi-source BFS. n = 220, m = 900." },
  { name: "k_core", family: "Structure", x: 127.6491, note: "Native core filter. n = 50,000, m = 800,000." },
  { name: "onion_layers", family: "Structure", x: 122.768, note: "Native peeling. n = 10,000, m = 640,000." },
  { name: "rich_club_coefficient", family: "Structure", x: 117.3619, note: "Native degree scan. n = 10,000, m = 40,000." },
  { name: "transitive_closure", family: "Paths", x: 92.3164, note: "Native descendant closure. Directed, n = 200, m = 800." },
  { name: "clustering", family: "Structure", x: 36.1146, note: "Native triangle counting, all nodes. n = 2,000, m = 8,000." },
  { name: "node_connectivity", family: "Structure", x: 30.1588, note: "Native max-flow. n = 220, m = 900." },
  { name: "triadic_census", family: "Structure", x: 20.4715, note: "Native census. Directed, n = 200, m = 800." },
  { name: "square_clustering", family: "Structure", x: 18.4067, note: "Native neighbour-pair scan. n = 10,000, m = 40,000." },
  { name: "triangles", family: "Structure", x: 14.3397, note: "Native triangle counting. n = 2,000, m = 8,000." },
  { name: "k_crust", family: "Structure", x: 13.2556, note: "Native core filter. Re-measured 2026-07-31." },
  { name: "erdos_renyi_graph", family: "Build & I/O", x: 13.15, lo: 12.87, note: "Native generator, n = 1,500. Re-measured 2026-07-31." },
  { name: "dijkstra_path", family: "Paths", x: 7.6077, note: "Weighted. Native bidirectional kernel with persistent dense node ids." },
  { name: "single_source_shortest_path_length", family: "Paths", x: 5.1868, note: "Native BFS, dict built in Rust. Re-measured 2026-07-31." },
  { name: "kosaraju_strongly_connected_components", family: "Structure", x: 4.8474, note: "Native SCC. Re-measured 2026-07-31." },
  { name: "all_pairs_shortest_path_length", family: "Paths", x: 4.5647, note: "n = 300. The algorithm dominates the cost." },
  { name: "single_source_shortest_path", family: "Paths", x: 3.8952, note: "Native BFS." },
  { name: "all_pairs_dijkstra_path_length", family: "Paths", x: 3.6658, note: "n = 300. The algorithm dominates the cost." },
  { name: "subgraph(view) → edges", family: "Build & I/O", x: 3.5212, note: "Native induced-subgraph walk." },
  { name: "faster_could_be_isomorphic", family: "Structure", x: 3.4961, note: "Native degree and triangle sequence. n = 1,200, m = 6,000." },
  { name: "dfs_tree", family: "Traversal", x: 3.3439, note: "Native traversal and result construction." },
  { name: "single_source_dijkstra_path_length", family: "Paths", x: 3.3325, note: "Native Dijkstra." },
  { name: "single_pair_shortest_path", family: "Paths", x: 3.3313, note: "Native BFS. Re-measured 2026-07-31." },
  { name: "bfs_tree", family: "Traversal", x: 3.2403, note: "Native traversal and result construction." },
  { name: "dfs_postorder_nodes", family: "Traversal", x: 3.0811, note: "Native traversal. n = 1,200, m = 6,000." },
  { name: "pagerank", family: "Centrality", x: 2.6361, note: "Native CSR build, then SciPy runs the same power iteration nx.pagerank runs." },
  { name: "to_scipy_sparse_array", family: "Build & I/O", x: 2.4758, note: "Native CSR assembly." },
  { name: "partition_spanning_tree", family: "Structure", x: 2.4612, note: "Native Kruskal with partition constraints." },
  { name: "jaccard_coefficient", family: "Centrality", x: 2.4536, note: "Native neighbour-set intersection, 300 pairs." },
  { name: "dfs_successors", family: "Traversal", x: 2.3223, note: "Native traversal." },
  { name: "MultiDiGraph.degree[node]", family: "Build & I/O", x: 2.2, note: "2,000 nodes, 512 lookups per sample. 95% CI 2.11–2.27×." },
  { name: "label_propagation_communities", family: "Centrality", x: 2.1827, note: "Native label counting. n = 1,200, m = 6,000." },
  { name: "minimum_spanning_tree", family: "Structure", x: 1.9947, note: "Native Kruskal. n = 1,200, m = 6,000." },
  { name: "to_dict_of_lists", family: "Build & I/O", x: 1.9662, note: "Native row walk." },
  { name: "shortest_path", family: "Paths", x: 1.8343, note: "Weighted. Native weighted-path kernel." },
  { name: "bidirectional_dijkstra", family: "Paths", x: 1.7916, note: "Native bidirectional kernel." },
  { name: "all_pairs_shortest_path", family: "Paths", x: 1.7624, note: "n = 300. Building the result dilutes the kernel's win." },
  { name: "read_graph6", family: "Build & I/O", x: 1.72, note: "Native decoder. read_sparse6: 1.69×." },
  { name: "edges(data=True)", family: "Build & I/O", x: 1.5555, note: "Re-measured 2026-07-31." },
  { name: "MultiGraph.degree[node]", family: "Build & I/O", x: 1.47, note: "2,000 nodes, 512 lookups per sample. 95% CI 1.44–1.53×." },
  { name: "all_simple_edge_paths", family: "Paths", x: 1.3384, note: "Native path enumeration." },
];

export interface Loss {
  name: string;
  x: number;
  lo?: number;
  why: string;
}
/** README, "Known remaining measured losses" and "Known Performance Trade-offs". */
export const losses: Loss[] = [
  { name: "G.adj", x: 0.9009, why: "Descriptor access from Python. The README marks this figure stale, awaiting a fresh measurement." },
  { name: "read_gml", x: 0.92, why: "The GML parse path." },
  { name: "louvain_communities, weighted", x: 0.92, why: "Weighted input takes a slower route than the native kernel." },
  { name: "n in G, absent key", x: 0.8797, why: "A miss pays a set probe, then the canonical key path." },
  { name: "preferential_attachment", x: 0.8635, why: "Per-call boundary cost; NetworkX's work per pair is two degree lookups." },
  { name: "read_multiline_adjlist", x: 0.7981, why: "The parser is not native." },
  { name: "G.add_edge(u, v, weight=w)", x: 0.71, lo: 0.66, why: "Each call converts its keyword dict into the native attribute map." },
  { name: "G.has_node(n), absent key", x: 0.661, why: "A miss falls through to rebuilding the canonical key." },
  { name: "MultiGraph.get_edge_data(u, v)", x: 0.62, lo: 0.57, why: "A registry lookup per call where NetworkX does two dict lookups." },
  { name: "MultiGraph G[u][v]", x: 0.5, lo: 0.42, why: "Stacked Python view layers per subscript." },
  { name: "MultiDiGraph.remove_node", x: 0.51, lo: 0.32, why: "A String-keyed store that frees about seven blocks per incident edge." },
];

/** Losses too far off the chart's scale, or not a ratio, shown as text. */
export const otherCosts: [what: string, figure: string, why: string][] = [
  ["Memory, attributed graphs", "3.4×", "NetworkX's resident memory, because edge attributes are stored twice: natively and as the Python dict you see. Without attributes, 0.63×."],
  ["copy.copy(G), 10,000 nodes", "0.0031×", "FrankenNetworkX copies the structure where NetworkX's shallow copy aliases it."],
  ["Backend mode, conversion cache off", "0.026–0.40×", "Every call converts the NetworkX graph first. With NetworkX's default cache on, the same calls win 1.7–17×."],
  ["Graph.remove_node, 1,600 nodes", "0.52×", "A flat 2.5–3.5 µs per call. It wins 1.75× at 25,600 nodes, where NetworkX's removal grows."],
];

/** README, "Real-world end-to-end performance", SNAP ca-AstroPh prefixes, 21 alternating rounds (2026-07-29). */
export const jobs: { name: string; steps: string; x: (number | null)[] }[] = [
  { name: "Collaboration cohesion", steps: "load → components and cores → cohort subgraph → export", x: [1.4898, 1.3232, 1.2039] },
  { name: "Hub routing", steps: "load → hub rank → shortest paths and BFS tree → radius-2 subgraph → export", x: [1.5457, 1.1885, 1.2159] },
  { name: "Rich-club analysis", steps: "load → rich club and onion layers → leader subgraph → export", x: [2.1765, 1.8585, 1.8392] },
  { name: "Link recommendations", steps: "load → core rank → Jaccard and preferential scores → export", x: [1.0973, null, 1.2422] },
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
export const skipWhen = [
  "Your graphs are small (under about 10,000 nodes) and you run each analysis once. NetworkX is excellent there.",
  "You need a GPU. Look at cuGraph.",
  "You want a different model, such as igraph's integer vertex indices, and aren't tied to NetworkX's behaviour.",
  "You're on Python older than 3.10, or need a graph database rather than in-memory graphs.",
];

/**
 * "What changes for you": everyday graph work, how it goes without FrankenNetworkX, how it goes with it, and the
 * part of the page that backs the claim. The snippets were run against franken-networkx 0.4.1.
 */
export const uses: {
  title: string;
  today: string;
  now: string;
  code?: [source: string, lang: string];
  big: string;
  label: string;
  to: [text: string, href: string];
}[] = [
  {
    title: "Speed up code you already have",
    today:
      "Faster graph libraries such as igraph and graph-tool have their own APIs, so moving to one means rewriting the code and checking every result again.",
    now: "Install the wheel and add one line at startup. Calls FrankenNetworkX supports run on Rust kernels; every other call stays in NetworkX.",
    code: ['import networkx as nx\nnx.config.backend_priority = ["franken_networkx"]', "python"],
    big: "1.3–194×",
    label: "faster kernels in the gated benchmarks; whole jobs 1.1–2.2×",
    to: ["See the timings", "#kernels"],
  },
  {
    title: "Get the same answer every run",
    today:
      "When several answers are equally right, a port that walks hash maps can return a different one on each run. Snapshot tests flake and diffs fill with noise.",
    now: "Ties break the way NetworkX breaks them, by the order you built the graph in, so the same input gives the same output on every run.",
    big: "400/400",
    label: "shuffled edge orders where the Rust kernel picked NetworkX's route",
    to: ["Shuffle it yourself", "#ties"],
  },
  {
    title: "Keep the error handling you wrote",
    today:
      "Another library raises its own exceptions, so `except nx.NetworkXNoPath` stops catching, generators come back as lists, and messages your logs match on change.",
    now: "The same exception classes with the same messages, generators that stay generators, and the return types NetworkX's callers expect.",
    code: ['try:\n    nx.shortest_path(G, "a", "z")\nexcept nx.NetworkXNoPath as e:\n    print(e)  # No path between a and z.', "python"],
    big: facts.upstream.passed.toLocaleString("en-US"),
    label: "of NetworkX's own tests pass with it as the backend; none fail",
    to: ["Compare the outputs", "#contract"],
  },
  {
    title: "Serve queries from many threads",
    today:
      "NetworkX's algorithms are Python code, so on a standard CPython build the threads of one process take turns holding the interpreter lock.",
    now: "Kernels release the GIL while they run, so a thread pool can query one shared graph at once. Reads only: keep writes to a shared graph on one thread.",
    code: [
      "from concurrent.futures import ThreadPoolExecutor\n\nwith ThreadPoolExecutor() as pool:\n    dist = list(pool.map(\n        lambda s: fnx.single_source_dijkstra_path_length(G, s), sources))",
      "python",
    ],
    big: facts.gilSites.toLocaleString("en-US"),
    label: "call sites in the bindings that release the GIL",
    to: ["Follow one call", "#flow"],
  },
  {
    title: "Explain a result after the fact",
    today: "When two runs of an analysis disagree, nothing recorded which choices each run made, so you diff the outputs and guess.",
    now: "Twelve reference algorithms write a receipt: a Blake3 hash of every tie-break they made, an operation count, and the bound it has to stay under.",
    code: [
      "from franken_networkx._fnx import cgse\n\npath, receipts = cgse.collect_witnesses(\n    lambda: fnx.dijkstra_path(G, 0, 33))\nreceipts[0].decision_path_hash  # same graph, same hash",
      "python",
    ],
    big: "12",
    label: "algorithms that hash every tie-break they make",
    to: ["Run one twice", "#witness"],
  },
  {
    title: "Run the same kernels from Rust",
    today: "A Rust service that has to agree with a Python prototype reproduces NetworkX's choices by hand, one tie-break at a time.",
    now: "All twelve crates are on crates.io: the graph classes, algorithms, generators and readers, with NetworkX's semantics and no Python.",
    code: ["cargo add fnx-classes fnx-algorithms", "bash"],
    big: "12",
    label: "crates on crates.io at 0.4.1",
    to: ["Meet the crates", "#crates"],
  },
];
