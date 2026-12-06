/**
 * Euler's city: Kaliningrad's streets (once Königsberg), from web/src/data/city.bin, written by web/tools/city.py.
 * Pure: no DOM, so the figure, its worker, the build's NetworkX gate and the tests all read the file the same way.
 *
 * Every number in the file is an unsigned LEB128 varint; deltas are zigzagged. The layout is documented in
 * `encode` in tools/city.py. Positions come back in metres east and south of the map's north-west corner.
 */

export interface Shape {
  /** Where each shape's points start in `px`/`py`; one more entry than there are shapes. */
  off: Uint32Array;
  px: Float32Array;
  py: Float32Array;
}

export interface City {
  /** The map's width and height, in metres. */
  width: number;
  height: number;
  /** Junctions and dead ends. */
  n: number;
  x: Float32Array;
  y: Float32Array;
  /** Streets: each joins `u` to `v` (u < v), `len` metres long, of class 0 (lanes) to 3 (arterials). */
  m: number;
  u: Uint32Array;
  v: Uint32Array;
  /** The street's length in decimetres, as stored: the engine and NetworkX are both given `dm / 10`. */
  dm: Uint32Array;
  cls: Uint8Array;
  name: Uint16Array;
  /** Each street's points from u to v, both ends included. */
  geom: Shape;
  names: string[];
  /** Streets drawn but outside the graph, with their class. */
  extras: Shape;
  extraCls: Uint8Array;
  /** Water: each polygon is a list of rings (fill even-odd). */
  water: Shape[];
  /** Rivers and canals as lines. */
  rivers: Shape;
  /** Bridges over water; `onto` marks the ones onto Kant Island. */
  bridges: Shape;
  bridgeOnto: Uint8Array;
  bridgeName: Uint16Array;
}

class Reader {
  pos = 0;
  constructor(readonly bytes: Uint8Array) {}
  vi(): number {
    let shift = 0;
    let value = 0;
    for (;;) {
      const b = this.bytes[this.pos++]!;
      value += (b & 0x7f) * 2 ** shift;
      if (b < 0x80) return value;
      shift += 7;
    }
  }
  zz(): number {
    const v = this.vi();
    return v % 2 ? -(v + 1) / 2 : v / 2;
  }
}

/** Reads `count` shapes, each a point count, its first point absolute, then deltas. */
function shapes(r: Reader, count: number, unit: number, before?: () => void): Shape {
  const off = new Uint32Array(count + 1);
  const xs: number[] = [];
  const ys: number[] = [];
  for (let s = 0; s < count; s++) {
    before?.();
    off[s] = xs.length;
    const k = r.vi();
    let x = 0;
    let y = 0;
    for (let i = 0; i < k; i++) {
      if (i === 0) (x = r.vi()), (y = r.vi());
      else (x += r.zz()), (y += r.zz());
      xs.push(x * unit);
      ys.push(y * unit);
    }
  }
  off[count] = xs.length;
  return { off, px: Float32Array.from(xs), py: Float32Array.from(ys) };
}

export function decodeCity(bytes: Uint8Array): City {
  if (String.fromCharCode(...bytes.subarray(0, 4)) !== "FNXC" || bytes[4] !== 1) throw Error("Not a city file (FNXC, version 1).");
  const r = new Reader(bytes);
  r.pos = 5;
  const W = r.vi();
  const H = r.vi();
  const unit = r.vi() / 1000;
  const n = r.vi();
  const x = new Float32Array(n);
  const y = new Float32Array(n);
  const xu = new Uint32Array(n);
  const yu = new Uint32Array(n);
  for (let i = 0; i < n; i++) {
    xu[i] = r.vi();
    yu[i] = r.vi();
    x[i] = xu[i]! * unit;
    y[i] = yu[i]! * unit;
  }
  const m = r.vi();
  const u = new Uint32Array(m);
  const v = new Uint32Array(m);
  const dm = new Uint32Array(m);
  const cls = new Uint8Array(m);
  const name = new Uint16Array(m);
  const off = new Uint32Array(m + 1);
  const px: number[] = [];
  const py: number[] = [];
  let lastU = 0;
  for (let e = 0; e < m; e++) {
    lastU += r.vi();
    u[e] = lastU;
    v[e] = r.vi();
    dm[e] = r.vi();
    cls[e] = r.vi();
    name[e] = r.vi();
    off[e] = px.length;
    let qx = xu[lastU]!;
    let qy = yu[lastU]!;
    px.push(x[lastU]!);
    py.push(y[lastU]!);
    const k = r.vi();
    for (let i = 0; i < k; i++) {
      qx += r.zz();
      qy += r.zz();
      px.push(qx * unit);
      py.push(qy * unit);
    }
    px.push(x[v[e]!]!);
    py.push(y[v[e]!]!);
  }
  off[m] = px.length;
  const names = [""];
  const decoder = new TextDecoder();
  for (let i = r.vi(); i > 0; i--) {
    const len = r.vi();
    names.push(decoder.decode(bytes.subarray(r.pos, r.pos + len)));
    r.pos += len;
  }
  const extraCount = r.vi();
  const extraCls = new Uint8Array(extraCount);
  let e = 0;
  const extras = shapes(r, extraCount, unit, () => (extraCls[e++] = r.vi()));
  const water: Shape[] = [];
  for (let p = r.vi(); p > 0; p--) water.push(shapes(r, r.vi(), unit));
  const rivers = shapes(r, r.vi(), unit);
  const bridgeCount = r.vi();
  const bridgeOnto = new Uint8Array(bridgeCount);
  const bridgeName = new Uint16Array(bridgeCount);
  let b = 0;
  const bridges = shapes(r, bridgeCount, unit, () => {
    bridgeOnto[b] = r.vi() & 1;
    bridgeName[b++] = r.vi();
  });
  if (r.pos !== bytes.length) throw Error(`The city file has ${bytes.length - r.pos} bytes left over.`);
  return {
    width: W * unit,
    height: H * unit,
    n,
    x,
    y,
    m,
    u,
    v,
    dm,
    cls,
    name,
    geom: { off, px: Float32Array.from(px), py: Float32Array.from(py) },
    names,
    extras,
    extraCls,
    water,
    rivers,
    bridges,
    bridgeOnto,
    bridgeName,
  };
}

/** The graph as the engine takes it, and as tools/city.py builds it for NetworkX: node i is "i", edges in file order. */
export function cityGraph(c: City, weighted = true): { nodes: string[]; edges: ([string, string] | [string, string, number])[] } {
  const nodes = Array.from({ length: c.n }, (_, i) => String(i));
  const edges: ([string, string] | [string, string, number])[] = new Array(c.m);
  for (let e = 0; e < c.m; e++) edges[e] = weighted ? [nodes[c.u[e]!]!, nodes[c.v[e]!]!, c.dm[e]! / 10] : [nodes[c.u[e]!]!, nodes[c.v[e]!]!];
  return { nodes, edges };
}

/** The edge list the tool digests: `[[u, v, decimetres], ...]`. */
export const edgeList = (c: City) => Array.from({ length: c.m }, (_, e) => [c.u[e]!, c.v[e]!, c.dm[e]!]);

/** Each node's streets, as edge indices. */
export function incidence(c: City): { start: Uint32Array; list: Uint32Array } {
  const start = new Uint32Array(c.n + 1);
  for (let e = 0; e < c.m; e++) start[c.u[e]! + 1]!++, start[c.v[e]! + 1]!++;
  for (let i = 0; i < c.n; i++) start[i + 1]! += start[i]!;
  const fill = start.slice(0, c.n);
  const list = new Uint32Array(2 * c.m);
  for (let e = 0; e < c.m; e++) (list[fill[c.u[e]!]!++] = e), (list[fill[c.v[e]!]!++] = e);
  return { start, list };
}

/**
 * A junction's name from its streets: the two most important names that meet there ("A × B"), or the one it is on
 * ("on A", or just "A" when `bare`).
 */
export function junctionName(c: City, inc: { start: Uint32Array; list: Uint32Array }, node: number, bare = false): string {
  const seen = new Map<number, number>();
  for (let k = inc.start[node]!; k < inc.start[node + 1]!; k++) {
    const e = inc.list[k]!;
    const id = c.name[e]!;
    if (!id) continue;
    seen.set(id, Math.max(seen.get(id) ?? 0, c.cls[e]! * 1e6 + c.dm[e]!));
  }
  const best = [...seen].sort((a, b) => b[1] - a[1]).map(([id]) => c.names[id]!);
  return best.length >= 2 ? `${best[0]} × ${best[1]}` : best[0] ? (bare ? best[0] : `on ${best[0]}`) : "an unnamed junction";
}

/**
 * A colour for each community so that neighbouring communities differ, spreading the palette evenly: each community,
 * largest first, takes the least-used colour (by junctions) that none of its neighbours has. Returns the colour of
 * each node, -1 for none.
 */
export function colourDistricts(c: City, groups: number[][], hues: number): Int16Array {
  const of = new Int32Array(c.n).fill(-1);
  groups.forEach((g, i) => g.forEach((v) => (of[v] = i)));
  const touch = groups.map(() => new Set<number>());
  for (let e = 0; e < c.m; e++) {
    const a = of[c.u[e]!]!;
    const b = of[c.v[e]!]!;
    if (a !== b && a >= 0 && b >= 0) touch[a]!.add(b), touch[b]!.add(a);
  }
  const hue = new Int32Array(groups.length).fill(-1);
  const used = new Array<number>(hues).fill(0);
  const bySize = groups.map((_, i) => i).sort((p, q) => groups[q]!.length - groups[p]!.length || p - q);
  for (const g of bySize) {
    const taken = new Set([...touch[g]!].map((h) => hue[h]));
    let best = -1;
    for (let h = 0; h < hues; h++) if (!taken.has(h) && (best < 0 || used[h]! < used[best]!)) best = h;
    if (best < 0) best = used.indexOf(Math.min(...used));
    hue[g] = best;
    used[best]! += groups[g]!.length;
  }
  return Int16Array.from(of, (g) => (g >= 0 ? hue[g]! : -1));
}

/**
 * A community's name: the street most its own, by its length inside the community times the share of the whole
 * street that lies there, so a long avenue through many districts names none of them unless one holds most of it.
 */
export function districtName(c: City, inc: { start: Uint32Array; list: Uint32Array }, group: number[]): string | undefined {
  const total = new Map<number, number>();
  for (let e = 0; e < c.m; e++) if (c.name[e]) total.set(c.name[e]!, (total.get(c.name[e]!) ?? 0) + c.dm[e]!);
  const inside = new Set(group);
  const here = new Map<number, number>();
  for (const v of group)
    for (let k = inc.start[v]!; k < inc.start[v + 1]!; k++) {
      const e = inc.list[k]!;
      if (c.u[e] !== v || !inside.has(c.v[e]!) || !c.name[e]) continue;
      here.set(c.name[e]!, (here.get(c.name[e]!) ?? 0) + c.dm[e]!);
    }
  let best: number | undefined;
  let score = 0;
  for (const [id, len] of here) {
    const s = (len * len) / total.get(id)!;
    if (s > score) (score = s), (best = id);
  }
  return best === undefined ? undefined : c.names[best];
}

/** The nearest node to a point, in metres; a grid keeps it quick. */
export function nearestFinder(c: City, cell = 120) {
  const cols = Math.ceil(c.width / cell) + 1;
  const rows = Math.ceil(c.height / cell) + 1;
  const head = new Int32Array(cols * rows).fill(-1);
  const next = new Int32Array(c.n);
  for (let i = 0; i < c.n; i++) {
    const k = Math.min(rows - 1, Math.max(0, Math.floor(c.y[i]! / cell))) * cols + Math.min(cols - 1, Math.max(0, Math.floor(c.x[i]! / cell)));
    next[i] = head[k]!;
    head[k] = i;
  }
  return (px: number, py: number, within = Infinity): number => {
    const cx = Math.floor(px / cell);
    const cy = Math.floor(py / cell);
    let best = -1;
    let bestD = within * within;
    for (let ring = 0; ring < Math.max(cols, rows); ring++) {
      for (let j = cy - ring; j <= cy + ring; j++)
        for (let i = cx - ring; i <= cx + ring; i++) {
          if (i < 0 || j < 0 || i >= cols || j >= rows) continue;
          if (Math.max(Math.abs(i - cx), Math.abs(j - cy)) !== ring) continue;
          for (let k = head[j * cols + i]!; k >= 0; k = next[k]!) {
            const d = (c.x[k]! - px) ** 2 + (c.y[k]! - py) ** 2;
            if (d < bestD) (bestD = d), (best = k);
          }
        }
      // Anything in a further ring is at least `ring * cell` away.
      if (best >= 0 && ring * cell >= Math.sqrt(bestD)) break;
      if (ring * cell > within) break;
    }
    return best;
  };
}
