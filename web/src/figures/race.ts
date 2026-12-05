/**
 * The race: NetworkX 3.6.1 on CPython (Pyodide, in a worker) against FrankenNetworkX's Rust kernels, both compiled
 * to WebAssembly and both in this tab. Each draws the same seeded small-world graph, the page checks the edges are
 * identical, both run the same algorithm, and the page checks the answers are identical before it shows a ratio.
 */
import race from "../data/race.json";
import { engine, type Engine } from "./engine";
import { sets, sha256 } from "./lab";
import { $, $$, reduced, seg } from "./lib";

type Algo = "closeness" | "betweenness" | "louvain";
const NAMES: Record<Algo, string> = { closeness: "closeness_centrality", betweenness: "betweenness_centrality", louvain: "louvain_communities" };
const ms = (v: number) => (v < 1 ? `${v.toFixed(2)} ms` : v < 100 ? `${v.toFixed(1)} ms` : `${Math.round(v).toLocaleString("en-US")} ms`);
const times = (x: number) => (x >= 10 ? Math.round(x).toLocaleString("en-US") : x.toFixed(1));

interface NxResult {
  gen_ms: number;
  run_ms: number;
  edges: number;
  sha256: string;
  result: [string, number][] | string[][];
  networkx: string;
  python: string;
}

export default async function mount(root: HTMLElement) {
  const go = $<HTMLButtonElement>(root, "[data-go]");
  const status = $(root, "[data-status]");
  const bar = { fnx: $(root, '[data-bar="fnx"]'), nx: $(root, '[data-bar="nx"]') };
  const time = { fnx: $(root, '[data-t="fnx"]'), nx: $(root, '[data-t="nx"]') };
  const lane = { fnx: $(root, ".lane.fnx"), nx: $(root, ".lane.nx") };
  const x = $(root, "[data-x]");
  const xNote = $(root, "[data-xnote]");
  const check = { edges: $(root, '[data-check="edges"]'), answer: $(root, '[data-check="answer"]'), gen: $(root, '[data-check="gen"]') };
  const log = $(root, "[data-log]");
  const algo = seg(root, "ralgo", () => undefined);
  const size = seg(root, "rsize", () => undefined);
  const workerUrl = document.querySelector<HTMLMetaElement>('meta[name="nx-worker"]')?.content;
  let worker: Worker | undefined;
  let fnx: Engine | undefined;
  let next = 0;
  const pending = new Map<number, { resolve(r: NxResult): void; reject(e: Error): void }>();
  let running = false;
  let nxStarted = 0;
  let scale = 100;

  const setCheck = (el: HTMLElement, state: "wait" | "yes" | "no" | "idle", text: string) => {
    el.dataset.state = state;
    $(el, "span").textContent = text;
  };

  function callNx(req: Record<string, unknown>): Promise<NxResult> {
    if (!worker) {
      if (!workerUrl) return Promise.reject(Error("this page was built without the NetworkX worker"));
      worker = new Worker(workerUrl, { type: "module" });
      worker.onmessage = (event: MessageEvent) => {
        const m = event.data as { type: string; id?: number; text?: string; message?: string } & NxResult;
        if (m.type === "status") {
          status.textContent = m.text ?? "";
          if (m.text?.startsWith("NetworkX is running")) {
            nxStarted = performance.now();
            lane.nx.dataset.state = "running";
          }
        } else if (m.type === "result") pending.get(m.id!)?.resolve(m), pending.delete(m.id!);
        else if (m.type === "error") pending.get(m.id!)?.reject(Error(m.message)), pending.delete(m.id!);
      };
      worker.onerror = (event) => {
        for (const p of pending.values()) p.reject(Error(event.message || "the worker stopped"));
        pending.clear();
        worker = undefined;
      };
    }
    const id = ++next;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      worker!.postMessage({ id, req });
    });
  }

  // While NetworkX works, its bar grows with the clock; FrankenNetworkX's is already done.
  let fnxMs = 0;
  const tick = () => {
    if (!running) return;
    if (nxStarted) {
      const elapsed = performance.now() - nxStarted;
      scale = Math.max(scale, elapsed * 1.15);
      bar.nx.style.width = `${Math.min(100, (elapsed / scale) * 100)}%`;
      time.nx.textContent = ms(elapsed);
    }
    if (fnxMs) bar.fnx.style.width = `${Math.max(0.6, (fnxMs / scale) * 100)}%`;
    requestAnimationFrame(tick);
  };

  go.addEventListener("click", async () => {
    if (running) return;
    running = true;
    go.disabled = true;
    const a = algo.value as Algo;
    const w = race.workloads.find((r) => String(r.n) === size.value) ?? race.workloads[1]!;
    const req = { kind: w.kind, n: w.n, k: w.k, p: w.p, seed: w.seed, algo: a };
    fnxMs = 0;
    nxStarted = 0;
    scale = 100;
    for (const k of ["fnx", "nx"] as const) {
      bar[k].style.width = "0%";
      time[k].textContent = "—";
      lane[k].dataset.state = "waiting";
    }
    x.textContent = "…";
    xNote.textContent = `${NAMES[a]} on a ${w.n.toLocaleString("en-US")}-node small-world graph`;
    setCheck(check.edges, "wait", "Same random graph?");
    setCheck(check.answer, "wait", "Same answer?");
    setCheck(check.gen, "idle", "Generators");
    status.textContent = worker ? "NetworkX is running…" : "Loading NetworkX into this tab: CPython 3.14 and NetworkX 3.6.1 from jsDelivr, about 7 MB, once.";
    const nx = callNx(req);
    requestAnimationFrame(tick);
    try {
      // FrankenNetworkX: draw the graph with its port of NetworkX's generator, then run the kernel.
      fnx ??= await engine();
      lane.fnx.dataset.state = "running";
      const g0 = performance.now();
      const g = fnx.call<{ nodes: string[]; edges: [string, string][] }>("generate", { kind: w.kind, n: w.n, k: w.k, p: w.p, seed: w.seed });
      const genMs = performance.now() - g0;
      const run = a === "louvain" ? fnx.run<{ communities: string[][] }>("louvain", g, { seed: 7 }) : fnx.run<{ scores: [string, number][] }>(a, g);
      fnxMs = run.algo_us / 1000;
      lane.fnx.dataset.state = "done";
      time.fnx.textContent = ms(fnxMs);
      const edgesSha = await sha256(JSON.stringify(g.edges));
      const theirs = await nx;
      running = false;
      lane.nx.dataset.state = "done";
      // The final picture: both bars on NetworkX's measured time.
      scale = theirs.run_ms;
      bar.nx.style.width = "100%";
      bar.fnx.style.width = `${Math.max(0.6, (fnxMs / scale) * 100)}%`;
      time.nx.textContent = ms(theirs.run_ms);
      const sameEdges = edgesSha === theirs.sha256;
      setCheck(check.edges, sameEdges ? "yes" : "no", sameEdges ? `Same random graph: ${theirs.edges.toLocaleString("en-US")} edges, identical` : "The two graphs differ");
      const mine = "communities" in run.result ? run.result.communities : run.result.scores;
      let sameAnswer: boolean;
      let what: string;
      if (a === "louvain") {
        sameAnswer = JSON.stringify(sets(mine as string[][])) === JSON.stringify(theirs.result);
        what = `${(mine as string[][]).length} communities`;
      } else {
        const m = mine as [string, number][];
        const t = theirs.result as [string, number][];
        sameAnswer = m.length === t.length && m.every(([n, v], i) => n === t[i]![0] && v === t[i]![1]);
        what = `${m.length.toLocaleString("en-US")} scores, bit for bit, in the same order`;
      }
      setCheck(check.answer, sameAnswer ? "yes" : "no", sameAnswer ? `Same answer: ${what}` : "The answers differ");
      const gx = theirs.gen_ms / genMs;
      setCheck(check.gen, "yes", `Generator: ${ms(genMs)} vs ${ms(theirs.gen_ms)}${gx >= 1.5 ? `, ${times(gx)}× faster` : ""}`);
      const speedup = theirs.run_ms / fnxMs;
      x.textContent = `${times(speedup)}×`;
      root.dataset.done = "";
      status.textContent = `NetworkX ${theirs.networkx} on CPython ${theirs.python}, timed inside Python; FrankenNetworkX's kernel timed inside Rust. Both compiled to WebAssembly, both in this tab.`;
      const li = document.createElement("li");
      li.innerHTML = `<b>${times(speedup)}×</b><span>${NAMES[a]} · ${w.n.toLocaleString("en-US")} nodes</span><span>${ms(fnxMs)} vs ${ms(theirs.run_ms)}</span><span class="${sameAnswer && sameEdges ? "ok" : "no"}">${sameAnswer && sameEdges ? "✓ identical" : "≠"}</span>`;
      log.prepend(li);
      while (log.children.length > 5) log.lastElementChild!.remove();
    } catch (error) {
      running = false;
      lane.nx.dataset.state = "waiting";
      status.textContent = `NetworkX couldn't run in this tab (${error instanceof Error ? error.message : String(error)}).${fnxMs ? ` FrankenNetworkX finished in ${ms(fnxMs)}.` : ""}`;
      x.textContent = "—";
    } finally {
      go.disabled = false;
      running = false;
      if (reduced) for (const el of $$(root, ".track i")) el.style.transition = "none";
    }
  });
}
