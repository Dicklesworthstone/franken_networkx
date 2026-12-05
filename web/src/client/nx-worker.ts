/**
 * NetworkX in a worker: Pyodide (CPython 3.14 compiled to WebAssembly) and NetworkX 3.6.1, the version the rest of
 * the page is checked against, loaded from jsDelivr on the first race. NetworkX is installed on its own, without
 * the optional NumPy and Matplotlib, which none of the race's algorithms use.
 */
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
const scope = self as unknown as { postMessage(m: unknown): void; onmessage: ((e: MessageEvent) => void) | null };

/** The race, in Python: draw NetworkX's seeded graph, rebuild it the way the page builds it for Rust, run one algorithm. */
const RACE = `
import hashlib, json, sys, time
import networkx as nx

def race(request):
    req = json.loads(request)
    t = time.perf_counter()
    G0 = nx.watts_strogatz_graph(req["n"], req["k"], req["p"], seed=req["seed"])
    gen_ms = (time.perf_counter() - t) * 1000
    nodes = [str(v) for v in G0.nodes()]
    edges = [[str(u), str(v)] for u, v in G0.edges()]
    H = nx.Graph()
    H.add_nodes_from(nodes)
    H.add_edges_from(edges)
    algo = req["algo"]
    t = time.perf_counter()
    if algo == "closeness":
        r = nx.closeness_centrality(H)
    elif algo == "betweenness":
        r = nx.betweenness_centrality(H)
    else:
        r = nx.community.louvain_communities(H, seed=7)
    run_ms = (time.perf_counter() - t) * 1000
    result = [[k, v] for k, v in r.items()] if isinstance(r, dict) else sorted(sorted(c) for c in r)
    return json.dumps({
        "gen_ms": gen_ms,
        "run_ms": run_ms,
        "edges": len(edges),
        "sha256": hashlib.sha256(json.dumps(edges, separators=(",", ":")).encode()).hexdigest(),
        "result": result,
        "networkx": nx.__version__,
        "python": sys.version.split()[0],
    })
`;

interface Py {
  loadPackage(names: string | string[]): Promise<unknown>;
  runPython(code: string): unknown;
  globals: { get(name: string): (arg: string) => string };
}
let ready: Promise<Py> | undefined;

async function boot(): Promise<Py> {
  scope.postMessage({ type: "status", text: "Downloading CPython 3.14 for the browser (Pyodide)…" });
  const url = `${PYODIDE}pyodide.mjs`;
  const { loadPyodide } = (await import(url)) as { loadPyodide(o: { indexURL: string }): Promise<Py> };
  const py = await loadPyodide({ indexURL: PYODIDE });
  scope.postMessage({ type: "status", text: "Installing NetworkX 3.6.1…" });
  await py.loadPackage(`${PYODIDE}networkx-3.6.1-py3-none-any.whl`);
  py.runPython(RACE);
  return py;
}

scope.onmessage = async (event: MessageEvent) => {
  const { id, req } = event.data as { id: number; req: Record<string, unknown> };
  try {
    ready ??= boot();
    const py = await ready;
    scope.postMessage({ type: "status", text: "NetworkX is running…" });
    const out = JSON.parse(py.globals.get("race")(JSON.stringify(req)));
    scope.postMessage({ type: "result", id, ...out });
  } catch (error) {
    ready = undefined;
    scope.postMessage({ type: "error", id, message: error instanceof Error ? error.message : String(error) });
  }
};
