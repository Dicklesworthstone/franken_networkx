/** What the figures assume, checked: `bun test src` (part of `bun run test`). */
import { beforeAll, describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import ref from "./data/reference.json";
import { chapters } from "./chapters";
import { Engine } from "./figures/engine";
import { action, edges } from "./figures/gate";
import { makeNet } from "./figures/hero";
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
  test("refuses a node that isn't in the graph with a message, not a crash", () => {
    expect(() => engine.run("shortest_path", { nodes: ["a"], edges: [] }, { source: "a", target: "zz" })).toThrow("node zz is not in the graph");
    // And it still answers afterwards.
    expect(engine.call<{ engine: string }>("version").engine).toBe("fnx-web-wasm");
  });
});
