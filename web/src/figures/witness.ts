/**
 * A complexity witness, live. The graph comes from FrankenNetworkX's seeded generator, and its edge list is hashed
 * here and checked against the hash of the edges networkx drew for the same seed. The reference kernel then runs
 * inside fnx_cgse::collect_witnesses, and its receipt is shown field by field.
 */
import { engine, type Engine, type GraphIn, type Witness } from "./engine";
import { $, fmt, rng, seg, shuffled } from "./lib";

export interface Preset {
  kind: string;
  n: number;
  seed: number;
  m?: number;
  k?: number;
  p?: number;
  m_edges: number;
  sha256: string;
}
export const ALGO: Record<string, { op: string; label: string; directed?: boolean; weighted?: boolean; args?: (g: GraphIn) => Record<string, unknown> }> = {
  // Halfway round the node list: on a Watts–Strogatz ring the last node is the first node's neighbour.
  dijkstra: { op: "shortest_path", label: "dijkstra", weighted: true, args: (g) => ({ source: g.nodes![0], target: g.nodes![Math.floor(g.nodes!.length / 2)] }) },
  bfs: { op: "bfs_edges", label: "bfs", args: (g) => ({ source: g.nodes![0] }) },
  components: { op: "components", label: "connected_components" },
  kruskal: { op: "mst", label: "kruskal", weighted: true },
  matching: { op: "max_weight_matching", label: "max_weight_matching", weighted: true },
  topo: { op: "topological_sort", label: "topological_sort", directed: true },
};
const TERM: Record<string, string> = {
  n_plus_m: "n + m",
  n_plus_m_log_n: "n + m·log₂ n",
  m_log_m: "m·log₂ m",
  m_log_n: "m·log₂ n",
  n_m_alpha: "n·m·α",
  n_m: "n·m",
  m: "m",
};

async function sha256(text: string) {
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// What the figure writes, as functions of what it computed. The page is built with the first run's laid out, unseen,
// so the figure keeps its size when it runs here.
/** The graph an algorithm is given: directed ones point from the smaller node, weighted ones weigh every edge 1. */
export function graphFor(algo: string, nodes: string[], edges: string[][]): GraphIn {
  const a = ALGO[algo]!;
  if (a.directed) return { nodes, edges: edges.map(([u, v]) => (Number(u) < Number(v) ? [u!, v!] : [v!, u!])) };
  return { nodes, edges: a.weighted ? edges.map(([u, v]) => [u!, v!, 1.0] as [string, string, number]) : (edges as [string, string][]) };
}
/** Whether the generated graph is NetworkX's: its edges' SHA-256 (`mine`) against the hash recorded from NetworkX. */
export function seedLine(preset: Preset, mine: string, edges: number) {
  const call =
    preset.kind === "gnp" ? `gnp_random_graph(${preset.n}, ${preset.p}, seed=${preset.seed})` : `watts_strogatz_graph(${preset.n}, ${preset.k}, ${preset.p}, seed=${preset.seed})`;
  return mine === preset.sha256
    ? `<b>✓ Same graph as NetworkX.</b> fnx-generators drew ${fmt(edges)} edges; their SHA-256, ${mine.slice(0, 12)}…, matches the edges <code>networkx.${call}</code> draws.`
    : `The generated edges (SHA-256 ${mine.slice(0, 12)}…) differ from NetworkX's for this seed.`;
}
/** The receipt's fields for a witness. */
export const fields = (wit: Witness) => ({
  policy: wit.policy.replaceAll("_", "_<wbr>"),
  term: `O(${TERM[wit.term] ?? wit.term})`,
  nm: `${fmt(wit.n)}, ${fmt(wit.m)}`,
  observed: fmt(wit.observed),
});
/** A run's line in the log. */
export const logLine = (n: number, hash: string, label: string) => `<span class="n">#${n}</span><code>${hash.slice(0, 16)}…</code><span>${label}</span>`;

export default async function mount(root: HTMLElement) {
  const box = $(root, ".witness");
  const presets: Preset[] = JSON.parse(box.dataset.presets!);
  const w = (k: string) => $(root, `[data-w="${k}"]`);
  const log = $(root, "[data-log]");
  let fnx: Engine;
  let algo = "dijkstra";
  let preset = presets[0]!;
  let base: string[][] = [];
  let nodes: string[] = [];
  let edges: string[][] = [];
  let label = "original order";
  let shuffles = 0;
  let runs = 0;
  let last: { hash: string; label: string } | undefined;
  const byLabel = new Map<string, string>();
  const firstRun = new Map<string, number>();

  async function load() {
    const g = fnx.call<{ nodes: string[]; edges: string[][] }>("generate", { kind: preset.kind, n: preset.n, seed: preset.seed, m: preset.m, k: preset.k, p: preset.p });
    nodes = g.nodes;
    base = g.edges;
    edges = base;
    label = "original order";
    const mine = await sha256(JSON.stringify(base));
    w("seed").innerHTML = seedLine(preset, mine, base.length);
  }
  function run() {
    const a = ALGO[algo]!;
    const g = graphFor(algo, nodes, edges);
    const answer = fnx.run<unknown>(a.op, g, a.args?.(g));
    const wit: Witness | undefined = answer.witnesses[0];
    runs++;
    if (!wit) {
      w("status").textContent = "no witness";
      return;
    }
    const f = fields(wit);
    w("policy").innerHTML = f.policy;
    w("term").textContent = f.term;
    w("nm").textContent = f.nm;
    w("observed").textContent = f.observed;
    const allowed = wit.admitted;
    (w("bar") as HTMLElement).style.width = allowed ? `${Math.min(100, (wit.observed / allowed) * 100)}%` : "0";
    w("bound").textContent = allowed
      ? `${fmt(wit.observed)} of ${fmt(allowed)} allowed · ${wit.within ? "within bound" : "over bound"}`
      : `${fmt(wit.observed)} operations · no closed-form bound for ${wit.term}`;
    // Mark the characters that changed since the last run, so a new hash is visible at a glance.
    const prev = last?.hash ?? "";
    w("hash").innerHTML = [...wit.hash].map((c, i) => (prev && prev[i] !== c ? `<span class="chg">${c}</span>` : c)).join("");
    // Judge each run against the first run of the same edge order, and a new order against the original's.
    const stamp = w("status");
    const before = byLabel.get(label);
    const original = byLabel.get("original order");
    let verdict: string;
    let same: boolean;
    if (before !== undefined) {
      same = before === wit.hash;
      verdict = same ? `same order, same hash as run #${firstRun.get(label)}` : "same order, different hash";
    } else if (original !== undefined) {
      same = original === wit.hash;
      verdict = same
        ? "reordered, same hash: this run's tie-breaks didn't depend on the edge order"
        : "reordered, new hash: the ties came in a different order";
    } else {
      same = true;
      verdict = "first run";
    }
    if (before === undefined) {
      byLabel.set(label, wit.hash);
      firstRun.set(label, runs);
    }
    stamp.className = `stamp ${same ? "ok" : "new"}`;
    stamp.textContent = verdict === "first run" ? "recorded" : same ? "identical" : "changed";
    last = { hash: wit.hash, label };
    const li = document.createElement("li");
    li.innerHTML = logLine(runs, wit.hash, label);
    li.title = verdict;
    w("verdict").textContent = verdict;
    // The line the page was built with, held unseen for the first run, gives way to it.
    log.querySelector(":scope > .unseen")?.remove();
    log.prepend(li);
    while (log.children.length > 6) log.lastElementChild!.remove();
  }
  const reset = () => {
    last = undefined;
    byLabel.clear();
    firstRun.clear();
    runs = 0;
    log.replaceChildren();
  };

  fnx = await engine();
  await load();
  // The figure starts up to 900px below the screen, usually while the page is still scrolling toward it, and making
  // the graph and running the kernel in one task took some 50 ms on a phone. Below the screen, the run waits for a
  // task of its own; on the screen it follows at once, as before. (Reading where the figure is lays out the line just
  // written: work the next frame would do anyway.)
  const shown = root.getBoundingClientRect();
  if (shown.top >= innerHeight || shown.bottom <= 0) await new Promise((r) => setTimeout(r, 0));
  run();
  seg(root, "algo", (v) => {
    algo = v;
    edges = base;
    label = "original order";
    reset();
    run();
  });
  seg(root, "graph", async (v) => {
    preset = presets.find((p) => `${p.kind}:${p.n}:${p.seed}` === v)!;
    reset();
    await load();
    run();
  });
  $(root, "[data-again]").addEventListener("click", run);
  $(root, "[data-shuffle]").addEventListener("click", () => {
    shuffles++;
    edges = shuffled(base, rng(shuffles * 7919));
    label = `shuffle ${shuffles}`;
    run();
  });
  $(root, "[data-restore]").addEventListener("click", () => {
    edges = base;
    label = "original order";
    run();
  });
}
