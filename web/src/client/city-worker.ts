/**
 * Euler's city's engine, off the main thread: FrankenNetworkX's crates compiled to WebAssembly (the same module as
 * the rest of the page), answering the figure's questions about Kaliningrad's streets. Betweenness runs in slices of
 * sources and reports after each one, so the page shows it filling in and never waits on it; between slices any
 * other question is answered first.
 */
import { cityGraph, decodeCity } from "../figures/city-data";
import { brandes, cuts, districts, normalise, route } from "../figures/city-solve";
import { Engine, type GraphIn } from "../figures/engine";
import { sets, sha256 } from "../figures/lab";

const scope = self as unknown as {
  postMessage(m: unknown, transfer?: Transferable[]): void;
  onmessage: ((e: MessageEvent) => void) | null;
};

interface Ready {
  fnx: Engine;
  g: GraphIn;
  gu: GraphIn;
}
let ready: Promise<Ready> | undefined;
/** Betweenness is worked out once and kept; asked again while running, it answers when done. */
let busy: Promise<void> | undefined;
const tick = () => new Promise<void>((r) => setTimeout(r, 0));

async function start(engineUrl: string, bytes: Uint8Array): Promise<Ready> {
  const fnx = await Engine.load(engineUrl);
  const c = decodeCity(bytes);
  return { fnx, g: cityGraph(c), gu: cityGraph(c, false) };
}

async function runBusy({ fnx, g }: Ready) {
  for (const step of brandes(fnx, g)) {
    const scores = normalise(step.half);
    const last = step.done === step.total;
    scope.postMessage({ type: last ? "busy" : "busy-progress", done: step.done, total: step.total, scores, us: step.us }, [scores.buffer]);
    // Lets a route or another question in between slices.
    if (!last) await tick();
  }
}

scope.onmessage = async (event: MessageEvent) => {
  const m = event.data as { type: string; id?: number; engine?: string; bytes?: Uint8Array; s?: number; t?: number };
  try {
    if (m.type === "init") {
      ready = start(m.engine!, m.bytes!);
      const { fnx } = await ready;
      scope.postMessage({ type: "ready", version: fnx.version });
      return;
    }
    const r = await ready!;
    if (m.type === "route") {
      const a = route(r.fnx, r.g, m.s!, m.t!);
      const order = await sha256(JSON.stringify(Array.from(a.nodes, String)));
      scope.postMessage({ type: "route", id: m.id, s: m.s, t: m.t, nodes: a.nodes, dist: a.dist, pred: a.pred, path: a.path, length: a.length, us: a.us, order }, [
        a.nodes.buffer,
        a.dist.buffer,
        a.pred.buffer,
      ]);
    } else if (m.type === "busy") {
      busy ??= runBusy(r).catch((error) => {
        busy = undefined;
        throw error;
      });
      await busy;
    } else if (m.type === "cuts") {
      const k = cuts(r.fnx, r.g);
      const [bridges, points] = await Promise.all([
        sha256(JSON.stringify(k.bridges.map(([u, v]) => [String(u), String(v)]))),
        sha256(JSON.stringify(k.points.map(String))),
      ]);
      scope.postMessage({ type: "cuts", id: m.id, bridges: k.bridges, points: k.points, cutOff: k.cutOff, us: k.us, digest: { bridges, points } }, [k.cutOff.buffer]);
    } else if (m.type === "districts") {
      const d = districts(r.fnx, r.gu);
      const digest = await sha256(JSON.stringify(sets(d.raw)));
      scope.postMessage({ type: "districts", id: m.id, groups: d.groups, us: d.us, digest });
    }
  } catch (error) {
    scope.postMessage({ type: "error", id: m.id, of: m.type, message: error instanceof Error ? error.message : String(error) });
  }
};
