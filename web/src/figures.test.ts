/** What the figures assume, checked: `bun test src` (part of `bun run test`). */
import { beforeAll, describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import contract from "./data/contract.json";
import dispatch from "./data/dispatch.json";
import ref from "./data/reference.json";
import { agrees, chapters, contractMatrix } from "./chapters";
import { excerpt, road, route } from "./figures/dispatch-path";
import { home } from "./home";
import { Engine, type Answer } from "./figures/engine";
import { action, edges } from "./figures/gate";
import { makeNet } from "./figures/hero";
import { colourGroups, graphOf, makeCloud, solve, tally } from "./figures/hero-net";
import { runBattery, type Reference } from "./figures/parity";
import { byName, hashed } from "./figures/ties";
import { constellation, seedOf } from "./parts";

describe("the decision rule (fnx-runtime's RuntimePolicy::action_for)", () => {
  test("thresholds are the ones the safety chapter quotes", () => {
    expect(edges("strict")).toEqual([0.25, 1 - 25 / 60]);
    expect(edges("hardened")).toEqual([0.25, 1 - 30 / 70]);
    expect(action(0.08, "strict").pick).toBe("allow");
    expect(action(0.22, "strict").pick).toBe("allow");
    expect(action(0.4, "strict").pick).toBe("full_validate");
    expect(action(0.58, "strict").pick).toBe("full_validate");
    expect(action(0.58, "hardened").pick).toBe("fail_closed");
    expect(action(0.9, "strict").pick).toBe("fail_closed");
  });
  test("ties go to the earlier action, as in the Rust", () => {
    expect(action(0.25, "strict").pick).toBe("allow");
  });
});

describe("the tie-break figure's contrast ports", () => {
  test("breaking ties by name gives one route whatever the edge order", () => {
    const routes = new Set(ref.tie.orders.map((o) => byName(o.edges)));
    expect([...routes]).toEqual(["abcfi"]);
  });
  test("the hash-map port always returns a shortest route", () => {
    for (const o of ref.tie.orders.slice(0, 50)) {
      const r = hashed(o.edges, 1);
      expect(r.length).toBe(5);
      expect(r[0]).toBe("a");
      expect(r.at(-1)).toBe("i");
    }
  });
});

describe("the hero's network", () => {
  test("is the same for the same seed", () => {
    const a = makeNet(400, 7, 1.6, 0.36);
    const b = makeNet(400, 7, 1.6, 0.36);
    expect(a.edges).toEqual(b.edges);
    expect(a.giant.length).toBeGreaterThan(300);
  });
});

describe("the 3D hero's cloud", () => {
  test("is the same for the same seed, and another for another", () => {
    const a = makeCloud(600, 7);
    const b = makeCloud(600, 7);
    expect(Array.from(a.pos)).toEqual(Array.from(b.pos));
    expect(a.edges).toEqual(b.edges);
    expect(makeCloud(600, 8).edges).not.toEqual(a.edges);
  });
  test("is one big piece, a few links a node, at every size the slider offers", () => {
    for (const n of [200, 600, 1200, 3000]) {
      const c = makeCloud(n, 7);
      expect(c.n).toBe(n);
      expect(c.pos.length).toBe(n * 3);
      expect(c.giant.length / n).toBeGreaterThan(0.95);
      const degree = (2 * c.edges.length) / n;
      expect(degree).toBeGreaterThan(5);
      expect(degree).toBeLessThan(8);
      for (const [a, b, w] of c.edges) {
        expect(a).not.toBe(b);
        expect(w).toBeGreaterThan(0);
        expect(w).toBeLessThanOrEqual(c.reach + 1e-4);
      }
    }
  });
});

describe("the 3D hero's community colours", () => {
  test("neighbouring communities never share a colour", () => {
    // Three communities in a ring of links, and a fourth touching only one of them.
    const groups = [[0, 1], [2, 3], [4], [5]];
    const links: [number, number, number][] = [[1, 2, 1], [3, 4, 1], [4, 0, 1], [5, 0, 1], [0, 1, 1]];
    const hue = colourGroups(groups, links, 6, 12);
    expect(new Set([hue[0], hue[2], hue[4]]).size).toBe(3);
    expect(hue[5]).not.toBe(hue[0]);
    expect(hue[0]).toBe(hue[1]);
    expect(colourGroups([[0]], [], 2, 12)[1]).toBe(-1);
  });
});

describe("the 3D hero's tally", () => {
  test("reads the kernel's time the way the flat hero did", () => {
    const at = (us: number) => tally({ algo_us: us } as Answer<unknown>);
    expect(at(40)).toBe("<0.1");
    expect(at(250)).toBe("0.25");
    expect(at(1500)).toBe("1.50");
    expect(at(23_456)).toBe("23.5");
  });
});

describe("the dispatch figure's routes, read from the recorded logs", () => {
  const routes = Object.fromEntries(dispatch.rows.map((r) => [r.id, route(r.log)]));
  const places = (id: string) => {
    const r = routes[id]!;
    return [...r.steps.flatMap((s) => s.hops), ...r.back].map(([, to]) => to);
  };
  test("every hop runs along a road both maps draw, from where the last one ended", () => {
    const html = home({ engineKb: "0" });
    for (const [id, r] of Object.entries(routes)) {
      let at = "call";
      for (const [from, to] of [...r.steps.flatMap((s) => s.hops), ...r.back]) {
        expect(`${id}: ${from}`).toBe(`${id}: ${at}`);
        const way = road(from, to);
        expect(way, `${id}: ${from} → ${to}`).toBeDefined();
        // Both layouts, wide and tall, draw the road.
        expect(html.split(`data-e="${way!.road}"`).length - 1, way!.road).toBe(2);
        at = to;
      }
      expect(at, id).toBe("result");
      // Every log line is a step, in the order it was logged.
      expect(r.steps.map((s) => s.line).filter(Boolean)).toEqual(dispatch.rows.find((row) => row.id === id)!.log);
    }
  });
  test("the first call converts and caches; later calls on the same graph skip the conversion", () => {
    expect(places("shortest_path")).toEqual(["dispatch", "fork", "convert", "cache", "rust", "result"]);
    for (const id of ["pagerank", "connected_components", "betweenness_centrality"]) {
      expect(places(id), id).toEqual(["dispatch", "fork", "cache", "rust", "result"]);
      expect(routes[id]!.steps.map((s) => s.kind), id).toContain("cached");
    }
  });
  test("estrada_index falls back to NetworkX, which hands its to_numpy_array step to Rust", () => {
    const p = places("estrada_index");
    expect(p.indexOf("nx")).toBeLessThan(p.indexOf("rust"));
    expect(p.slice(-2)).toEqual(["nx", "result"]);
    expect(routes.estrada_index!.steps.filter((s) => s.kind === "no").length).toBe(2);
  });
  test("relabel_nodes never asks a backend", () => {
    expect(places("relabel_nodes")).toEqual(["dispatch", "nx", "result"]);
  });
  test("each excerpt is the line's own words", () => {
    for (const r of Object.values(routes))
      for (const s of r.steps.filter((s) => s.line))
        for (const piece of excerpt(s.kind, s.line).split(" … ")) expect(s.line).toContain(piece.replace(/^… | …$/g, ""));
  });
});

describe("the contract figure's match matrix", () => {
  test("every recorded case tests something, and each cell agrees with the outputs NetworkX and FrankenNetworkX printed", () => {
    const matrix = contractMatrix();
    expect(matrix.length).toBe(contract.rows.length);
    for (const m of matrix) {
      const r = contract.rows.find((row) => row.id === m.id)!;
      expect(m.cells.some((c) => c !== null), m.id).toBe(true);
      // A case agrees on everything it tests exactly when the recording found the two outputs identical.
      expect(m.cells.every((c) => c !== false), m.id).toBe(r.same);
    }
  });
  test("an exception that differs in class or wording is caught on that aspect alone", () => {
    const a = { kind: "error", text: "NetworkXNoPath: No path between a and z.", module: "networkx.exception" };
    expect(agrees("Type", a, { ...a, text: "NodeNotFound: No path between a and z." })).toBe(false);
    expect(agrees("Message", a, { ...a, text: "NodeNotFound: No path between a and z." })).toBe(true);
    expect(agrees("Message", a, { ...a, text: "NetworkXNoPath: no path from a to z" })).toBe(false);
    expect(agrees("Type", a, { ...a, module: "franken_networkx.exception" })).toBe(false);
    expect(agrees("Value", { kind: "value", text: "[1, 2]" }, { kind: "value", text: "[2, 1]" })).toBe(false);
  });
});

describe("the chapter motifs", () => {
  test("each one has a lit route", () => {
    for (const c of chapters) expect(constellation(seedOf(c.id))).toContain('class="route"');
  });
});

describe("the engine", () => {
  let engine: Engine;
  beforeAll(async () => {
    engine = await Engine.load(readFileSync(join(import.meta.dir, "../wasm/pkg/engine.wasm")));
  });
  test("agrees with NetworkX on every row of the parity battery", () => {
    for (const row of runBattery(engine, ref as unknown as Reference)) expect(`${row.id}: ${row.verdict}`).not.toContain("different");
  });
  test("returns NetworkX's route for every recorded edge order", () => {
    for (const o of ref.tie.orders) {
      const got = engine.run<{ path: string[] }>("shortest_path", { nodes: ref.tie.nodes, edges: o.edges.map(([u, v]) => [u!, v!, 1.0] as [string, string, number]) }, { source: "a", target: "i" });
      expect(got.result.path.join("")).toBe(o.dijkstra);
    }
  });
  test("lights every console algorithm on the 3D hero's cloud", () => {
    const c = makeCloud(600, 7);
    const g = graphOf(c);
    const ends: [number, number] = [c.giant[0]!, c.giant.at(-1)!];
    const path = solve(engine, g, c.n, "path", ends);
    expect(path.route[0]).toBe(ends[0]);
    expect(path.route.at(-1)).toBe(ends[1]);
    // Dijkstra settles the whole piece it starts in, every node after the one it reached it from.
    expect(path.order.length).toBe(c.giant.length);
    const settled = new Set<number>();
    for (const o of path.order) {
      if (o.pred >= 0) expect(settled.has(o.pred)).toBe(true);
      settled.add(o.node);
    }
    const louvain = solve(engine, g, c.n, "louvain", ends);
    expect(louvain.groups.flat().sort((a, b) => a - b)).toEqual(Array.from({ length: c.n }, (_, i) => i));
    const of = new Int32Array(c.n);
    louvain.groups.forEach((group, i) => group.forEach((v) => (of[v] = i)));
    const hue = colourGroups(louvain.groups, c.edges, c.n, 12);
    for (const [a, b] of c.edges) if (of[a] !== of[b]) expect(hue[a]).not.toBe(hue[b]);
    for (const algo of ["pagerank", "betweenness"] as const) {
      const r = solve(engine, g, c.n, algo, ends);
      expect(r.weight[r.top]).toBe(1);
      expect(Math.max(...r.weight)).toBe(1);
    }
    const mst = solve(engine, g, c.n, "mst", ends);
    expect(mst.tree.length).toBeGreaterThanOrEqual(c.giant.length - 1);
    expect(mst.tree.length).toBeLessThan(c.n);
    // The cloud's satellites hang on single strands, so there is always something to cut.
    const cuts = solve(engine, g, c.n, "cuts", ends);
    expect(cuts.cutNodes.length).toBeGreaterThan(0);
    expect(cuts.cutEdges.length).toBeGreaterThan(0);
  });
  test("refuses a node that isn't in the graph with a message, not a crash", () => {
    expect(() => engine.run("shortest_path", { nodes: ["a"], edges: [] }, { source: "a", target: "zz" })).toThrow("node zz is not in the graph");
    // And it still answers afterwards.
    expect(engine.call<{ engine: string }>("version").engine).toBe("fnx-web-wasm");
  });
});
