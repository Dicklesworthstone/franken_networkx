/** Euler's city: the map file decodes to the graph NetworkX was asked about, and the figure's logic holds. */
import { beforeAll, describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import meta from "./data/city.json";
import cityNx from "./data/city-networkx.json";
import { cityGraph, colourDistricts, decodeCity, districtName, edgeList, incidence, junctionName, nearestFinder, type City } from "./figures/city-data";
import { brandes, cuts, districts, normalise, ranked, route } from "./figures/city-solve";
import { Engine } from "./figures/engine";
import { makeCloud } from "./figures/hero-net";
import { sha256 } from "./figures/lab";

const c: City = decodeCity(new Uint8Array(readFileSync(join(import.meta.dir, "data/city.bin"))));
const inc = incidence(c);

describe("the city file", () => {
  test("decodes to exactly the streets NetworkX was given", async () => {
    expect(c.n).toBe(cityNx.nodes);
    expect(c.m).toBe(cityNx.m);
    expect(c.n).toBe(meta.nodes);
    expect(await sha256(JSON.stringify(edgeList(c)))).toBe(cityNx.edges);
  });
  test("is a simple graph, edges sorted, every street with a length", () => {
    const seen = new Set<string>();
    for (let e = 0; e < c.m; e++) {
      expect(c.u[e]!).toBeLessThan(c.v[e]!);
      expect(c.dm[e]!).toBeGreaterThan(0);
      if (e) expect(c.u[e]! > c.u[e - 1]! || (c.u[e] === c.u[e - 1] && c.v[e]! > c.v[e - 1]!)).toBe(true);
      const key = `${c.u[e]} ${c.v[e]}`;
      expect(seen.has(key)).toBe(false);
      seen.add(key);
    }
  });
  test("draws each street from one end to the other, inside the map", () => {
    const { off, px, py } = c.geom;
    for (let e = 0; e < c.m; e++) {
      expect(px[off[e]!]).toBe(c.x[c.u[e]!]!);
      expect(py[off[e]!]).toBe(c.y[c.u[e]!]!);
      expect(px[off[e + 1]! - 1]).toBe(c.x[c.v[e]!]!);
      expect(py[off[e + 1]! - 1]).toBe(c.y[c.v[e]!]!);
    }
    for (let i = 0; i < px.length; i++) {
      expect(px[i]!).toBeGreaterThanOrEqual(0);
      expect(px[i]!).toBeLessThanOrEqual(c.width);
      expect(py[i]!).toBeGreaterThanOrEqual(0);
      expect(py[i]!).toBeLessThanOrEqual(c.height);
    }
  });
  test("holds water, rivers and the bridges onto Kant Island", () => {
    expect(c.water.length).toBeGreaterThan(10);
    expect(c.bridgeOnto.reduce((s, b) => s + b, 0)).toBeGreaterThan(0);
    expect(c.names).toContain("Honey Bridge");
    // The one street onto the island is the one over Honey Bridge.
    expect(meta.islandEdges.map((e) => c.names[c.name[e]!])).toEqual(["Honey Bridge"]);
  });
  test("throws on anything that isn't a city file", () => {
    expect(() => decodeCity(new Uint8Array([1, 2, 3, 4, 5]))).toThrow("Not a city file");
  });
});

describe("reading the map", () => {
  test("every street is listed under both its ends", () => {
    expect(inc.start[c.n]).toBe(2 * c.m);
    for (let v = 0; v < 200; v++)
      for (let k = inc.start[v]!; k < inc.start[v + 1]!; k++) {
        const e = inc.list[k]!;
        expect(c.u[e] === v || c.v[e] === v).toBe(true);
      }
  });
  test("the nearest junction to a junction is itself, or one on the same spot", () => {
    const nearest = nearestFinder(c);
    for (let v = 0; v < c.n; v += 37) {
      const w = nearest(c.x[v]!, c.y[v]!);
      expect(Math.hypot(c.x[w]! - c.x[v]!, c.y[w]! - c.y[v]!)).toBe(0);
    }
    expect(nearest(-5000, -5000, 10)).toBe(-1);
  });
  test("junctions are named after the streets that meet there", () => {
    const names = Array.from({ length: c.n }, (_, v) => junctionName(c, inc, v));
    expect(names.some((n) => n.includes(" × "))).toBe(true);
    expect(names.some((n) => n.startsWith("on "))).toBe(true);
    for (let v = 0; v < c.n; v++) expect(junctionName(c, inc, v, true).startsWith("on ")).toBe(false);
  });
  test("neighbouring communities never share a colour, and the palette is spread", () => {
    // Communities as vertical bands of the city, 400 m wide: each touches the bands either side.
    const groups: number[][] = [];
    for (let v = 0; v < c.n; v++) (groups[Math.floor(c.x[v]! / 400)] ??= []).push(v);
    const bands = groups.filter(Boolean);
    const hue = colourDistricts(c, bands, 6);
    for (let e = 0; e < c.m; e++) {
      const a = Math.floor(c.x[c.u[e]!]! / 400);
      const b = Math.floor(c.x[c.v[e]!]! / 400);
      if (a !== b) expect(hue[c.u[e]!]).not.toBe(hue[c.v[e]!]);
    }
    expect(new Set(hue).size).toBeGreaterThanOrEqual(3);
    expect(districtName(c, inc, bands[5]!)).toBeTruthy();
  });
});

describe("the city's questions, on the engine", () => {
  let engine: Engine;
  beforeAll(async () => {
    engine = await Engine.load(readFileSync(join(import.meta.dir, "../wasm/pkg/engine.wasm")));
  });
  test("a route runs along streets, each node settled after the one it came from", () => {
    const g = cityGraph(c);
    const [s, t] = meta.routes[0]!;
    const r = route(engine, g, s!, t!);
    expect(r.path[0]).toBe(s!);
    expect(r.path.at(-1)).toBe(t!);
    expect(r.nodes.at(-1)).toBe(t!);
    const settled = new Set<number>();
    r.nodes.forEach((v, i) => {
      if (r.pred[i]! >= 0) expect(settled.has(r.pred[i]!)).toBe(true);
      settled.add(v);
    });
    // The length is the streets' lengths added up along the route, in order.
    let length = 0;
    const between = new Map<string, number>();
    for (let e = 0; e < c.m; e++) between.set(`${c.u[e]} ${c.v[e]}`, c.dm[e]! / 10);
    for (let i = 1; i < r.path.length; i++) {
      const [a, b] = [r.path[i - 1]!, r.path[i]!];
      length += between.get(a < b ? `${a} ${b}` : `${b} ${a}`)!;
    }
    expect(r.length).toBe(length);
    expect(r.length).toBe(cityNx.routes[0]!.length);
  });
  test("bridges cut off what the bridge tree says, and the island hangs on one", () => {
    const k = cuts(engine, cityGraph(c));
    expect(k.bridges.length).toBe(cityNx.bridges.count);
    expect(Math.min(...k.cutOff)).toBeGreaterThanOrEqual(1);
    expect(Math.max(...k.cutOff)).toBeLessThan(c.n / 2);
    const cut = new Set(k.bridges.map(([u, v]) => (u < v ? `${u} ${v}` : `${v} ${u}`)));
    for (const e of meta.islandEdges) expect(cut.has(`${c.u[e]} ${c.v[e]}`)).toBe(true);
  });
  test("Louvain puts every junction in exactly one neighbourhood", () => {
    const d = districts(engine, cityGraph(c, false));
    expect(d.groups.length).toBe(cityNx.louvain.count);
    expect(d.groups.flat().sort((a, b) => a - b)).toEqual(Array.from({ length: c.n }, (_, i) => i));
  });
  test("betweenness in slices adds up the same whatever the slice", () => {
    const cloud = makeCloud(300, 7);
    const g = { nodes: Array.from({ length: cloud.n }, (_, i) => String(i)), edges: cloud.edges.map(([a, b, w]) => [String(a), String(b), w] as [string, string, number]) };
    const run = (slice: number) => {
      let half: Float64Array = new Float64Array(0);
      let steps = 0;
      for (const step of brandes(engine, g, slice)) (half = step.half), steps++;
      return { scores: normalise(half), steps };
    };
    const one = run(1000);
    const many = run(7);
    expect(one.steps).toBe(1);
    expect(many.steps).toBe(Math.ceil(cloud.n / 7));
    one.scores.forEach((v, i) => expect(Math.abs(v - many.scores[i]!)).toBeLessThanOrEqual(1e-12 * Math.max(v, 1e-300)));
    expect(ranked(one.scores, 5)).toEqual(ranked(many.scores, 5));
    // Shares of pairs: every score is between 0 and 1.
    for (const v of one.scores) expect(v >= 0 && v <= 1).toBe(true);
  });
});
