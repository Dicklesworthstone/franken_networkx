/**
 * Tie-breaks on a 3 × 3 grid. NetworkX's route for each edge order was recorded in CPython; FrankenNetworkX's comes
 * from its Rust kernel, run here. Two hypothetical ports, computed in this module and labelled as such, show what
 * "a faster Dijkstra" usually does with the same ties.
 */
import ref from "../data/reference.json";
import { engine, type Engine, type Witness } from "./engine";
import { $, $$, frame, rng, shuffled } from "./lib";

const NAMES = "abcdefghi";
const at = (c: string) => {
  const i = NAMES.indexOf(c);
  return [60 + (i % 3) * 120, 50 + Math.floor(i / 3) * 120] as const;
};
const d = (path: string) => [...path].map((c, k) => `${k ? "L" : "M"}${at(c).join(" ")}`).join("");

/** Dijkstra that breaks equal distances by the smaller node name: the same route whatever the edge order. */
export function byName(edges: string[][]): string {
  const adj = new Map<string, string[]>([...NAMES].map((c) => [c, []]));
  for (const [u, v] of edges) adj.get(u!)!.push(v!), adj.get(v!)!.push(u!);
  return dijkstra(adj, (a, b) => a.d - b.d || (a.n < b.n ? -1 : 1));
}
/** Dijkstra over neighbours in hash-map order: a fresh hash seed each run reorders them. */
export function hashed(edges: string[][], seed: number): string {
  const adj = new Map<string, string[]>([...NAMES].map((c) => [c, []]));
  for (const [u, v] of edges) adj.get(u!)!.push(v!), adj.get(v!)!.push(u!);
  const draw = rng(seed);
  for (const [k, list] of adj) adj.set(k, shuffled(list, draw));
  let seq = 0;
  return dijkstra(adj, (a, b) => a.d - b.d || a.s - b.s, () => seq++);
}
function dijkstra(adj: Map<string, string[]>, cmp: (a: Item, b: Item) => number, next = (() => {
  let s = 0;
  return () => s++;
})()): string {
  const dist = new Map<string, number>([["a", 0]]);
  const pred = new Map<string, string>();
  const done = new Set<string>();
  const heap: Item[] = [{ d: 0, n: "a", s: next() }];
  while (heap.length) {
    heap.sort(cmp);
    const { d: du, n: u } = heap.shift()!;
    if (done.has(u)) continue;
    done.add(u);
    for (const v of adj.get(u)!) {
      const nd = du + 1;
      if (!dist.has(v) || nd < dist.get(v)!) {
        dist.set(v, nd);
        pred.set(v, u);
        heap.push({ d: nd, n: v, s: next() });
      }
    }
  }
  let path = "i";
  while (path[0] !== "a") path = pred.get(path[0]!)! + path;
  return path;
}
interface Item {
  d: number;
  n: string;
  s: number;
}
/** The line under FrankenNetworkX's route: the witness its kernel recorded. */
export const witnessLine = (w: Witness) => `witness: ${w.policy}, ${w.observed} operations, blake3 ${w.hash.slice(0, 20)}…`;

export default async function mount(root: HTMLElement) {
  const svg = $<SVGSVGElement>(root, "svg.grid");
  const routeNx = $<SVGPathElement>(svg, ".route.nx");
  const routeFnx = $<SVGPathElement>(svg, ".route.fnx");
  const edgeEls = new Map($$<SVGGElement>(svg, ".edge").map((g) => [g.dataset.e!, g]));
  const out = (name: string) => $(root, `[data-path="${name}"]`);
  const hash = $(root, "[data-hash]");
  const orderText = $(root, "[data-order]");
  const tried = $$(root, "[data-tried]");
  const agree = { fnx: $(root, '[data-agree="fnx"]'), lex: $(root, '[data-agree="lex"]'), hashed: $(root, '[data-agree="hashed"]') };
  const cards = { nx: $(root, ".answer.nx"), fnx: $(root, ".answer.fnx"), lex: $(root, ".answer.lex"), hashed: $(root, ".answer.hashmap") };
  const orders = ref.tie.orders;
  const score = { n: 0, fnx: 0, lex: 0, hashed: 0 };
  let k = 0;
  let fnx: Engine;
  let hashSeed = (Math.random() * 2 ** 31) | 0;

  const pretty = (p: string) => [...p].join(" → ");
  function show(o: (typeof orders)[number], answers: { fnx: string; lex: string; hashed: string; witness?: string }, count = true) {
    o.edges.forEach(([u, v], i) => {
      const g = edgeEls.get(`${u}${v}`) ?? edgeEls.get(`${v}${u}`);
      if (!g) return;
      g.querySelector("text")!.textContent = String(i + 1);
      g.classList.toggle("first", i < 2);
    });
    orderText.textContent = o.edges
      .slice(0, 5)
      .map(([u, v]) => `${u}–${v}`)
      .concat("…")
      .join(", ");
    routeNx.setAttribute("d", d(o.dijkstra));
    // Until the engine has answered, FrankenNetworkX's route and verdict stay empty rather than borrowing NetworkX's.
    routeFnx.setAttribute("d", answers.fnx ? d(answers.fnx) : "");
    out("nx").textContent = pretty(o.dijkstra);
    for (const key of ["fnx", "lex", "hashed"] as const) {
      const said = answers[key];
      out(key).textContent = said ? pretty(said) : "…";
      if (said) cards[key].dataset.match = said === o.dijkstra ? "yes" : "no";
      else delete cards[key].dataset.match;
    }
    if (answers.witness) hash.textContent = answers.witness;
    if (count) {
      score.n++;
      score.fnx += +(answers.fnx === o.dijkstra);
      score.lex += +(answers.lex === o.dijkstra);
      score.hashed += +(answers.hashed === o.dijkstra);
      for (const t of tried) t.textContent = String(score.n);
      agree.fnx.textContent = String(score.fnx);
      agree.lex.textContent = String(score.lex);
      agree.hashed.textContent = String(score.hashed);
    }
  }
  function solve(o: (typeof orders)[number]) {
    const graph = { nodes: ref.tie.nodes, edges: o.edges.map(([u, v]) => [u!, v!, 1.0] as [string, string, number]) };
    const a = fnx.run<{ path: string[] }>("shortest_path", graph, { source: "a", target: "i" });
    const w = a.witnesses[0];
    return {
      fnx: a.result.path.join(""),
      lex: byName(o.edges),
      hashed: hashed(o.edges, hashSeed++),
      witness: w ? witnessLine(w) : undefined,
    };
  }

  // Before the engine arrives, the grid shows the first order and NetworkX's answer; FrankenNetworkX's is pending.
  show(orders[0]!, { fnx: "", lex: byName(orders[0]!.edges), hashed: hashed(orders[0]!.edges, hashSeed++) }, false);
  try {
    fnx = await engine();
  } catch (error) {
    hash.textContent = "The engine didn't load, so there is no FrankenNetworkX answer to compare.";
    throw error;
  }
  show(orders[0]!, solve(orders[0]!));

  const shuffle = $<HTMLButtonElement>(root, "[data-shuffle]");
  const all = $<HTMLButtonElement>(root, "[data-all]");
  shuffle.addEventListener("click", () => {
    k = (k + 1) % orders.length;
    show(orders[k]!, solve(orders[k]!));
  });
  all.addEventListener("click", async () => {
    all.disabled = shuffle.disabled = true;
    score.n = score.fnx = score.lex = score.hashed = 0;
    for (let i = 0; i < orders.length; i++) {
      const o = orders[i]!;
      show(o, solve(o));
      if (i % 8 === 7) await frame();
    }
    k = orders.length - 1;
    all.disabled = shuffle.disabled = false;
  });
}
