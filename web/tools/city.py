"""Euler's city: Kaliningrad's street network (once Königsberg) for the Lab, and NetworkX's answers about it.

Run with NetworkX 3.6.1 installed:

    python3 web/tools/city.py --raw DIR      # read the OpenStreetMap extracts in DIR
    python3 web/tools/city.py --fetch DIR    # download them into DIR first, then read them

DIR holds Overpass API answers for the box 54.690,20.455,54.735,20.560 (south, west, north, east), made by the
queries in QUERIES: `kaliningrad.json` (street ways and their nodes), `kaliningrad-tags.json` (the same ways' tags,
read when the first file has none), `kaliningrad-water.json` (water areas, rivers and canals: ways and multipolygon
relations) and `kaliningrad-bridges.json` (street ways tagged as bridges, with their geometry). Map data ©
OpenStreetMap contributors, under the ODbL.

It writes three files into web/src/data/:

- `city.bin`: the map the page draws and the graph it hands the engine, packed (see `encode`). Junctions and dead
  ends are the nodes; the street between two of them is an edge, weighted by its length in metres to the decimetre.
  Only the largest connected piece is the graph; the few streets outside it are drawn and nothing more.
- `city.json`: what the page says about the map: counts, labels, the fixed routes.
- `city-networkx.json`: NetworkX's answers on the graph exactly as the page decodes it (node i is the string "i",
  edges added in file order): Dijkstra from the fixed routes' sources, the bridges and articulation points in
  NetworkX's order, Louvain with seed 7, and weighted betweenness for every node. `bun run build` asks the engine
  the same questions and stops on any difference.
"""

import argparse
import hashlib
import json
import math
import pathlib
import platform
import random
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict

import networkx as nx

assert nx.__version__ == "3.6.1", nx.__version__
OUT = pathlib.Path(__file__).resolve().parent.parent / "src" / "data"

SOUTH, WEST, NORTH, EAST = 54.690, 20.455, 54.735, 20.560
LAT0 = (SOUTH + NORTH) / 2
# Metres per degree at the box's middle latitude (the WGS 84 series).
PHI = math.radians(LAT0)
M_LAT = 111132.954 - 559.822 * math.cos(2 * PHI) + 1.175 * math.cos(4 * PHI)
M_LON = 111412.84 * math.cos(PHI) - 93.5 * math.cos(3 * PHI)
UNIT = 0.5  # metres per stored coordinate unit
WM = (EAST - WEST) * M_LON
HM = (NORTH - SOUTH) * M_LAT

USER_AGENT = "franken_networkx-agent (+https://github.com/Dicklesworthstone/franken_networkx)"
OVERPASS = "https://overpass-api.de/api/interpreter"
BOX = f"({SOUTH},{WEST},{NORTH},{EAST})"
STREETS = (
    "motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link"
    "|unclassified|residential|living_street|service|pedestrian|road|busway"
)
QUERIES = {
    "kaliningrad.json": f'[out:json][timeout:180];way["highway"~"^({STREETS})$"]{BOX};out body;>;out skel qt;',
    "kaliningrad-tags.json": f'[out:json][timeout:180];way["highway"~"^({STREETS})$"]{BOX};out tags;',
    "kaliningrad-water.json": (
        f'[out:json][timeout:180];(way["natural"="water"]{BOX};way["waterway"~"^(river|riverbank|canal)$"]{BOX};'
        f'relation["natural"="water"]{BOX};relation["waterway"="riverbank"]{BOX};);out body;>;out skel qt;'
    ),
    "kaliningrad-bridges.json": f'[out:json][timeout:180];way["highway"]["bridge"]{BOX};out tags geom;',
}

# Street classes, faint to bright: 3 arterials, 2 secondary, 1 tertiary, 0 everything else.
CLASS = {
    "motorway": 3, "motorway_link": 3, "trunk": 3, "trunk_link": 3, "primary": 3, "primary_link": 3,
    "secondary": 2, "secondary_link": 2, "tertiary": 1, "tertiary_link": 1,
}
BRIDGE_NAME = 1e6  # weight that lets a bridge's name beat the longer street it is part of
NOT_STREETS = {"parking_aisle", "driveway", "drive-through", "emergency_access", "slipway"}
# The cathedral on Kneiphof (Kant Island), the island at the middle of Euler's problem.
KNEIPHOF = (54.70635, 20.51105)
# The page's fixed routes, as (latitude, longitude) pairs snapped to the nearest junction. The first opens the figure:
# from the north-west to the cathedral on Kant Island.
ROUTES = [
    ((54.7255, 20.4800), KNEIPHOF),
    ((54.7270, 20.4925), (54.6975, 20.4985)),
    ((54.7158, 20.4668), (54.7016, 20.5468)),
    ((54.6950, 20.4630), (54.7290, 20.5480)),
    ((54.7100, 20.5300), (54.7230, 20.4700)),
]
# Where the map's few labels sit.
LABELS = [
    ("Pregel", (54.7050, 20.5305), "water"),
    ("Kant Island", (54.70575, 20.51150), "island"),
]
# English names OpenStreetMap doesn't carry.
ENGLISH = {"Медовый мост": "Honey Bridge"}
SEED = 1736  # the node order is a seeded shuffle, so a run over the sources in order samples the whole city


def fetch(directory: pathlib.Path):
    directory.mkdir(parents=True, exist_ok=True)
    for name, query in QUERIES.items():
        body = urllib.parse.urlencode({"data": query}).encode()
        for attempt in range(6):
            request = urllib.request.Request(OVERPASS, data=body, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=240) as r:
                    data = r.read()
                json.loads(data)
                (directory / name).write_bytes(data)
                print(f"fetched {name}: {len(data):,} bytes")
                break
            except Exception as error:  # the public server sheds load with 429/504: back off and retry
                wait = 10 * 2**attempt
                print(f"{name}: {error}; retrying in {wait} s", file=sys.stderr)
                time.sleep(wait)
        else:
            raise SystemExit(f"could not fetch {name}")


# ---------- Geometry, in metres east and south of the box's north-west corner ----------


def project(lat, lon):
    return ((lon - WEST) * M_LON, (NORTH - lat) * M_LAT)


def inside(lat, lon):
    return SOUTH <= lat <= NORTH and WEST <= lon <= EAST


def haversine(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p1, p2 = math.radians(la1), math.radians(la2)
    dp, dl = p2 - p1, math.radians(lo2 - lo1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(h))


def simplify(points, tol):
    """Douglas-Peucker, keeping both ends."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = points[i], points[j]
        dx, dy = x2 - x1, y2 - y1
        span = math.hypot(dx, dy)
        best, at = -1.0, -1
        for k in range(i + 1, j):
            px, py = points[k]
            d = abs(dy * (px - x1) - dx * (py - y1)) / span if span else math.hypot(px - x1, py - y1)
            if d > best:
                best, at = d, k
        if best > tol:
            keep[at] = True
            stack += [(i, at), (at, j)]
    return [p for p, k in zip(points, keep) if k]


def clip_ring(ring):
    """Sutherland-Hodgman against the box."""
    def cut(pts, inside_fn, cross):
        out = []
        for i, cur in enumerate(pts):
            prev = pts[i - 1]
            if inside_fn(cur):
                if not inside_fn(prev):
                    out.append(cross(prev, cur))
                out.append(cur)
            elif inside_fn(prev):
                out.append(cross(prev, cur))
        return out

    def at_x(x):
        return lambda a, b: (x, a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))

    def at_y(y):
        return lambda a, b: (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)

    pts = ring[:-1] if ring[0] == ring[-1] else ring
    for test, cross in (
        (lambda p: p[0] >= 0, at_x(0)),
        (lambda p: p[0] <= WM, at_x(WM)),
        (lambda p: p[1] >= 0, at_y(0)),
        (lambda p: p[1] <= HM, at_y(HM)),
    ):
        if not pts:
            return []
        pts = cut(pts, test, cross)
    return pts


def clip_line(points):
    """Splits a polyline into the runs inside the box (Liang-Barsky per segment)."""
    runs, run = [], []
    for a, b in zip(points, points[1:]):
        t0, t1 = 0.0, 1.0
        dx, dy = b[0] - a[0], b[1] - a[1]
        ok = True
        for p, q in ((-dx, a[0]), (dx, WM - a[0]), (-dy, a[1]), (dy, HM - a[1])):
            if p == 0:
                if q < 0:
                    ok = False
                    break
            else:
                r = q / p
                if p < 0:
                    t0 = max(t0, r)
                else:
                    t1 = min(t1, r)
        if not ok or t0 > t1:
            if len(run) > 1:
                runs.append(run)
            run = []
            continue
        start = (a[0] + t0 * dx, a[1] + t0 * dy)
        end = (a[0] + t1 * dx, a[1] + t1 * dy)
        if not run or run[-1] != start:
            if len(run) > 1:
                runs.append(run)
            run = [start]
        run.append(end)
        if t1 < 1:
            runs.append(run)
            run = []
    if len(run) > 1:
        runs.append(run)
    return runs


def in_rings(p, rings):
    """Even-odd point in polygon."""
    x, y = p
    hit = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > y) != (y2 > y) and x < x1 + (x2 - x1) * (y - y1) / (y2 - y1):
                hit = not hit
    return hit


def dist_to_ring(p, ring):
    best = math.inf
    for a, b in zip(ring, ring[1:] + ring[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
        best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
    return best


def assemble(ways):
    """Joins member ways end to end into closed rings."""
    pending = [list(w) for w in ways if len(w) > 1]
    rings = []
    while pending:
        ring = pending.pop(0)
        changed = True
        while ring[0] != ring[-1] and changed:
            changed = False
            for i, w in enumerate(pending):
                if w[0] == ring[-1]:
                    ring += w[1:]
                elif w[-1] == ring[-1]:
                    ring += w[::-1][1:]
                elif w[-1] == ring[0]:
                    ring = w + ring[1:]
                elif w[0] == ring[0]:
                    ring = w[::-1] + ring[1:]
                else:
                    continue
                pending.pop(i)
                changed = True
                break
        rings.append(ring)
    return rings


# ---------- Names, in Latin letters ----------

LETTERS = dict(
    zip(
        "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
        ["a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u",
         "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"],
    )
)
KINDS = {
    "улица": "St", "проспект": "Prospekt", "площадь": "Square", "набережная": "Embankment", "переулок": "Lane",
    "бульвар": "Boulevard", "аллея": "Alley", "проезд": "Passage", "шоссе": "Highway", "мост": "Bridge",
    "тупик": "Close", "спуск": "Descent", "дорога": "Road", "сквер": "Garden", "линия": "Line", "въезд": "Way",
}


def latin(name):
    words = name.split()
    kind = next((KINDS[w.lower()] for w in words if w.lower() in KINDS), None)
    rest = [w for w in words if w.lower() not in KINDS]
    out = []
    for w in rest:
        low = w.lower()
        if low.endswith(("ий", "ый")) and len(low) > 3:
            low = low[:-2] + "y"
        t = "".join(LETTERS.get(c, c) for c in low)
        out.append(t[:1].upper() + t[1:] if w[:1].isupper() or w[:1].isalpha() else t)
    return " ".join(out + ([kind] if kind else []))


def english(tags):
    if not tags:
        return ""
    if tags.get("name:en"):
        return tags["name:en"]
    name = tags.get("name", "")
    if name in ENGLISH:
        return ENGLISH[name]
    return latin(name) if name else ""


# ---------- Reading OpenStreetMap ----------


def read(raw: pathlib.Path):
    streets = json.loads((raw / "kaliningrad.json").read_text())["elements"]
    tags_file = raw / "kaliningrad-tags.json"
    extra_tags = {e["id"]: e.get("tags", {}) for e in json.loads(tags_file.read_text())["elements"]} if tags_file.exists() else {}
    water = json.loads((raw / "kaliningrad-water.json").read_text())["elements"]
    bridges = json.loads((raw / "kaliningrad-bridges.json").read_text())["elements"]
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in streets if e["type"] == "node"}
    ways = [
        (e["id"], e["nodes"], e.get("tags") or extra_tags.get(e["id"], {}))
        for e in streets
        if e["type"] == "way"
    ]
    return nodes, ways, water, bridges


def build_streets(nodes, ways):
    """The street network as a multigraph between junctions and dead ends, then merged, then made simple."""
    pieces, aisles = [], []
    for wid, refs, tags in ways:
        cls = CLASS.get(tags.get("highway", ""), 0)
        name = english(tags)
        if tags.get("service") in NOT_STREETS:
            # Parking aisles and driveways are drawn, for the texture of the courtyards, but are not streets.
            run = [r for r in refs if r in nodes and inside(*nodes[r])]
            if len(run) >= 2:
                aisles.append((run, cls))
            continue
        run = []
        for r in refs + [None]:
            if r is not None and r in nodes and inside(*nodes[r]):
                run.append(r)
                continue
            if len(run) >= 2:
                pieces.append((run, cls, name, tags.get("bridge", "no") != "no"))
            run = []
    uses = defaultdict(int)
    ends = set()
    for run, *_ in pieces:
        ends.add(run[0])
        ends.add(run[-1])
        for r in run:
            uses[r] += 1
    junction = {r for r, k in uses.items() if k > 1} | ends

    # Edges: [a, b, refs from a to b, class, {name: length}, length in metres]
    edges = {}
    nid = 0
    for run, cls, name, bridge in pieces:
        start = 0
        for i in range(1, len(run)):
            if run[i] in junction:
                seg = run[start : i + 1]
                length = sum(haversine(nodes[p], nodes[q]) for p, q in zip(seg, seg[1:]))
                # A street that crosses a named bridge goes by the bridge's name.
                edges[nid] = [seg[0], seg[-1], seg, cls, {name: length + (BRIDGE_NAME if bridge else 0)} if name else {}, length]
                nid += 1
                start = i
    incident = defaultdict(set)
    for k, (a, b, *_rest) in edges.items():
        incident[a].add(k)
        incident[b].add(k)

    # A junction where only two streets meet, neither a loop, is a bend: join the two into one street.
    merged = True
    while merged:
        merged = False
        for v in list(incident):
            ks = incident.get(v)
            if not ks or len(ks) != 2:
                continue
            k1, k2 = sorted(ks)
            e1, e2 = edges[k1], edges[k2]
            if e1[0] == e1[1] or e2[0] == e2[1]:
                continue
            s1 = e1[2] if e1[1] == v else e1[2][::-1]
            s2 = e2[2] if e2[0] == v else e2[2][::-1]
            names = dict(e1[4])
            for n, L in e2[4].items():
                names[n] = names.get(n, 0) + L
            a, b = s1[0], s2[-1]
            edges[k1] = [a, b, s1 + s2[1:], max(e1[3], e2[3]), names, e1[5] + e2[5]]
            del edges[k2]
            del incident[v]
            incident[b].discard(k2)
            incident[b].add(k1)
            incident[a].add(k1)
            merged = True

    # Simple graph: a loop is drawn but kept out of the graph; a second street between the same two junctions is
    # split at a bend so that both stay in the graph (dropping one would make the other look like a cut).
    simple, extra = [], []
    seen = set()
    for k in sorted(edges):
        a, b, seq, cls, names, length = edges[k]
        if a == b:
            extra.append((seq, cls))
            continue
        key = frozenset((a, b))
        if key not in seen:
            seen.add(key)
            simple.append((a, b, seq, cls, names, length))
            continue
        if len(seq) < 3:
            continue  # the same straight segment twice
        mid = len(seq) // 2
        for part in (seq[: mid + 1], seq[mid:]):
            L = sum(haversine(nodes[p], nodes[q]) for p, q in zip(part, part[1:]))
            seen.add(frozenset((part[0], part[-1])))
            simple.append((part[0], part[-1], part, cls, {n: L for n in names}, L))

    # The largest connected piece is the graph.
    adj = defaultdict(list)
    for e in simple:
        adj[e[0]].append(e[1])
        adj[e[1]].append(e[0])
    best = set()
    done = set()
    for s in sorted(adj):
        if s in done:
            continue
        part, stack = {s}, [s]
        while stack:
            for t in adj[stack.pop()]:
                if t not in part:
                    part.add(t)
                    stack.append(t)
        done |= part
        if len(part) > len(best):
            best = part
    graph = [e for e in simple if e[0] in best]
    extra += [(e[2], e[3]) for e in simple if e[0] not in best]
    extra += aisles
    return graph, extra, sorted(best)


def build_water(water):
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in water if e["type"] == "node"}
    ways = {e["id"]: e["nodes"] for e in water if e["type"] == "way"}
    members = set()
    polygons = []
    for rel in (e for e in water if e["type"] == "relation"):
        outer = [ways[m["ref"]] for m in rel["members"] if m["type"] == "way" and m["role"] != "inner" and m["ref"] in ways]
        inner = [ways[m["ref"]] for m in rel["members"] if m["type"] == "way" and m["role"] == "inner" and m["ref"] in ways]
        members |= {m["ref"] for m in rel["members"]}
        rings = [(r, False) for r in assemble(outer)] + [(r, True) for r in assemble(inner)]
        polygons.append([(r, hole) for r, hole in rings if r[0] == r[-1] and len(r) > 3])
    lines = []
    for wid, refs in ways.items():
        if wid in members:
            continue
        if refs[0] == refs[-1] and len(refs) > 3:
            polygons.append([(refs, False)])
        else:
            lines.append(refs)
    poly_m, holes_m = [], []
    for poly in polygons:
        rings = []
        for refs, hole in poly:
            pts = [project(*nodes[r]) for r in refs if r in nodes]
            if hole:
                holes_m.append(pts)
            clipped = clip_ring(pts)
            if len(clipped) >= 3:
                s = simplify(clipped + clipped[:1], 2.0)[:-1]
                if len(s) >= 3:
                    rings.append(s)
        if rings:
            poly_m.append(rings)
    line_m = []
    for refs in lines:
        pts = [project(*nodes[r]) for r in refs if r in nodes]
        for run in clip_line(pts):
            s = simplify(run, 2.0)
            if len(s) >= 2:
                line_m.append(s)
    return poly_m, line_m, holes_m


# ---------- Packing ----------


def varint(out: bytearray, v: int):
    assert v >= 0, v
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)


def zigzag(v: int):
    return v * 2 if v >= 0 else -v * 2 - 1


def q(p):
    return (min(max(round(p[0] / UNIT), 0), round(WM / UNIT)), min(max(round(p[1] / UNIT), 0), round(HM / UNIT)))


def points(out: bytearray, pts, first_absolute=True, origin=(0, 0)):
    """A count, then each point as a zigzag delta from the one before (the first from `origin`, or absolute)."""
    varint(out, len(pts))
    px, py = (0, 0) if first_absolute else origin
    for i, (x, y) in enumerate(pts):
        if i == 0 and first_absolute:
            varint(out, x)
            varint(out, y)
        else:
            varint(out, zigzag(x - px))
            varint(out, zigzag(y - py))
        px, py = x, y


def encode(city):
    """
    city.bin, version 1. Every number is an unsigned LEB128 varint unless marked; deltas are zigzagged.
      "FNXC" 1 | W H (units) | unit in mm
      n | n × (x, y)                                        nodes, in graph order
      m | m × (du, v, decimetres, class, name, k, k × (dx, dy))   edges, u < v, sorted; du from the last edge's u;
                                                            the k bends run from u's position toward v's
      names | names × (bytes, utf-8)                        index 0 means no name
      extras | each: class, k, first (x, y), deltas         streets drawn but not in the graph
      polygons | each: rings, each: k, first (x, y), deltas water areas (fill even-odd)
      lines | each: k, first (x, y), deltas                  rivers and canals drawn as lines
      bridges | each: flags (1: onto Kant Island), name, k, first (x, y), deltas   bridges over water
    """
    out = bytearray(b"FNXC\x01")
    for v in (round(WM / UNIT), round(HM / UNIT), round(UNIT * 1000)):
        varint(out, v)
    varint(out, len(city["nodes"]))
    for x, y in city["nodes"]:
        varint(out, x)
        varint(out, y)
    varint(out, len(city["edges"]))
    last_u = 0
    for u, v, dm, cls, name, bends in city["edges"]:
        varint(out, u - last_u)
        last_u = u
        varint(out, v)
        varint(out, dm)
        varint(out, cls)
        varint(out, name)
        points(out, bends, first_absolute=False, origin=city["nodes"][u])
    varint(out, len(city["names"]))
    for n in city["names"]:
        b = n.encode()
        varint(out, len(b))
        out += b
    varint(out, len(city["extras"]))
    for cls, pts in city["extras"]:
        varint(out, cls)
        points(out, pts)
    varint(out, len(city["polygons"]))
    for rings in city["polygons"]:
        varint(out, len(rings))
        for ring in rings:
            points(out, ring)
    varint(out, len(city["lines"]))
    for pts in city["lines"]:
        points(out, pts)
    varint(out, len(city["bridges"]))
    for flags, name, pts in city["bridges"]:
        varint(out, flags)
        varint(out, name)
        points(out, pts)
    return bytes(out)


def decode(data: bytes):
    """The page's decoder (src/figures/city-data.ts), again, so NetworkX is asked about exactly what the page reads."""
    pos = 5
    assert data[:5] == b"FNXC\x01"

    def vi():
        nonlocal pos
        shift = value = 0
        while True:
            b = data[pos]
            pos += 1
            value |= (b & 0x7F) << shift
            if b < 0x80:
                return value
            shift += 7

    def zz():
        v = vi()
        return (v >> 1) ^ -(v & 1)

    W, H, unit = vi(), vi(), vi()
    nodes = [(vi(), vi()) for _ in range(vi())]
    edges = []
    u = 0
    for _ in range(vi()):
        u += vi()
        v, dm, cls, name = vi(), vi(), vi(), vi()
        x, y = nodes[u]
        bends = []
        for _ in range(vi()):
            x += zz()
            y += zz()
            bends.append((x, y))
        edges.append((u, v, dm, cls, name, bends))
    return {"W": W, "H": H, "unit": unit, "nodes": nodes, "edges": edges}


# ---------- NetworkX's answers ----------


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def sets(groups):
    return sorted(sorted(g) for g in groups)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", type=pathlib.Path, help="directory holding the Overpass extracts")
    ap.add_argument("--fetch", type=pathlib.Path, help="download the extracts into this directory first")
    ap.add_argument("--skip-betweenness", action="store_true", help="keep the recorded betweenness (minutes in Python)")
    ap.add_argument("--out", type=pathlib.Path, default=OUT, help="where to write the three files (default web/src/data)")
    args = ap.parse_args()
    out_dir = args.out
    raw = args.fetch or args.raw
    if not raw:
        ap.error("give --raw DIR or --fetch DIR")
    if args.fetch:
        fetch(args.fetch)

    osm_nodes, ways, water, bridge_ways = read(raw)
    graph, extra, members = build_streets(osm_nodes, ways)

    # Node order: a seeded shuffle of the junctions.
    order = list(members)
    random.Random(SEED).shuffle(order)
    index = {r: i for i, r in enumerate(order)}
    node_q = [q(project(*osm_nodes[r])) for r in order]

    names = sorted({n for e in graph for n in e[4]} - {""})
    name_index = {n: i + 1 for i, n in enumerate(names)}
    edges = []
    for a, b, seq, cls, street_names, length in graph:
        u, v = index[a], index[b]
        if u > v:
            u, v, seq = v, u, seq[::-1]
        pts = simplify([project(*osm_nodes[r]) for r in seq], 1.0)
        bends = [q(p) for p in pts[1:-1]]
        name = max(street_names.items(), key=lambda kv: kv[1])[0] if street_names else ""
        edges.append((u, v, max(1, round(length * 10)), cls, name_index.get(name, 0), bends))
    edges.sort(key=lambda e: (e[0], e[1]))

    extras = []
    for seq, cls in extra:
        pts = [q(p) for p in simplify([project(*osm_nodes[r]) for r in seq], 1.0)]
        extras.append((cls, pts))

    polygons, lines, holes = build_water(water)
    poly_q = [[[q(p) for p in ring] for ring in rings] for rings in polygons]
    line_q = [[q(p) for p in pts] for pts in lines]

    # Kant Island: the hole in the river that holds the cathedral. Bridges over water, and which of them reach it.
    cathedral = project(*KNEIPHOF)
    island = next((h for h in holes if in_rings(cathedral, [h])), None)
    assert island, "no island ring holds the cathedral"
    water_rings = [ring for rings in polygons for ring in rings]
    bridges = []
    for b in bridge_ways:
        geom = [(g["lat"], g["lon"]) for g in b.get("geometry", [])]
        if len(geom) < 2:
            continue
        pts = [project(*g) for g in geom]
        mid = pts[len(pts) // 2] if len(pts) > 2 else ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
        if not in_rings(mid, water_rings):
            continue
        onto = min(dist_to_ring(pts[0], island), dist_to_ring(pts[-1], island)) < 45
        name = english(b.get("tags"))
        if name and name not in name_index:
            names.append(name)
            name_index[name] = len(names)
        clipped = clip_line(pts)
        for run in clipped:
            bridges.append((1 if onto else 0, name_index.get(name, 0), [q(p) for p in simplify(run, 0.5)]))

    city = {"nodes": node_q, "edges": edges, "names": names, "extras": extras, "polygons": poly_q, "lines": line_q, "bridges": bridges}
    blob = encode(city)
    back = decode(blob)
    assert back["nodes"] == node_q and [e[:5] for e in back["edges"]] == [e[:5] for e in edges]

    # The graph exactly as the page hands it to the engine.
    n = len(back["nodes"])
    G = nx.Graph()
    G.add_nodes_from(str(i) for i in range(n))
    for u, v, dm, *_ in back["edges"]:
        G.add_edge(str(u), str(v), weight=dm / 10)
    Gu = nx.Graph()
    Gu.add_nodes_from(str(i) for i in range(n))
    Gu.add_edges_from((str(u), str(v)) for u, v, *_ in back["edges"])
    edge_digest = digest([[u, v, dm] for u, v, dm, *_ in back["edges"]])

    def nearest(latlon):
        x, y = q(project(*latlon))
        return min(range(n), key=lambda i: (back["nodes"][i][0] - x) ** 2 + (back["nodes"][i][1] - y) ** 2)

    times = {}
    routes = []
    for a, b in ROUTES:
        s, t = str(nearest(a)), str(nearest(b))
        started = time.perf_counter()
        dist, paths = nx.single_source_dijkstra(G, s, weight="weight")
        times.setdefault("single_source_dijkstra", []).append(round((time.perf_counter() - started) * 1000, 2))
        settle = list(dist)
        k = settle.index(t) + 1
        total = 0.0
        for v in settle[:k]:
            total += dist[v]
        routes.append({"source": s, "target": t, "settled": k, "order": digest(settle[:k]), "dsum": total, "length": dist[t], "path": paths[t]})
        print(f"route {s} -> {t}: {dist[t] / 1000:.2f} km, {len(paths[t]) - 1} streets, {k} settled")

    started = time.perf_counter()
    cut_edges = [[u, v] for u, v in nx.bridges(G)]
    times["bridges"] = round((time.perf_counter() - started) * 1000, 2)
    started = time.perf_counter()
    cut_nodes = list(nx.articulation_points(G))
    times["articulation_points"] = round((time.perf_counter() - started) * 1000, 2)
    started = time.perf_counter()
    louvain = nx.community.louvain_communities(Gu, seed=7)
    times["louvain"] = round((time.perf_counter() - started) * 1000, 2)

    gate_file = out_dir / "city-networkx.json"
    old = json.loads(gate_file.read_text()) if gate_file.exists() else {}
    if args.skip_betweenness and old.get("edges") == edge_digest:
        betweenness = old["betweenness"]
        times["betweenness"] = old.get("times", {}).get("betweenness")
    elif args.skip_betweenness:
        print("warning: no recorded betweenness for this graph; writing none (the build gate will fail)", file=sys.stderr)
        betweenness = [0.0] * n
    else:
        print(f"betweenness over {n:,} nodes; this takes a few minutes in Python")
        started = time.perf_counter()
        bc = nx.betweenness_centrality(G, weight="weight")
        times["betweenness"] = round((time.perf_counter() - started) * 1000, 2)
        betweenness = [bc[str(i)] for i in range(n)]

    top = sorted(range(n), key=lambda i: -betweenness[i])[:10]
    # The junctions on Kant Island, and the streets that reach it from the rest of the city.
    on_island = [i for i, (x, y) in enumerate(back["nodes"]) if in_rings((x * UNIT, y * UNIT), [island])]
    landing = set(on_island)
    island_edges = [k for k, e in enumerate(back["edges"]) if (e[0] in landing) != (e[1] in landing)]
    labels =[{"text": t, "x": q(project(*ll))[0], "y": q(project(*ll))[1], "kind": kind} for t, ll, kind in LABELS]
    meta = {
        "source": "OpenStreetMap contributors, ODbL",
        "box": [SOUTH, WEST, NORTH, EAST],
        "osm": json.loads((raw / "kaliningrad.json").read_text())["osm3s"]["timestamp_osm_base"],
        "nodes": n,
        "edges": len(edges),
        "km": round(sum(e[2] for e in edges) / 10000, 1),
        "routes": [[int(r["source"]), int(r["target"])] for r in routes],
        "labels": labels,
        "island": [q(p) for p in simplify(island + island[:1], 2.0)[:-1]],
        "islandNodes": on_island,
        "islandEdges": island_edges,
        # What the page checks live against its own answers; the build checks everything in city-networkx.json.
        "networkx": {
            "version": nx.__version__,
            "routes": [{k: r[k] for k in ("source", "target", "settled", "order", "length", "path")} for r in routes],
            "bridges": {"count": len(cut_edges), "order": digest(cut_edges)},
            "articulation_points": {"count": len(cut_nodes), "order": digest(cut_nodes)},
            "louvain": {"count": len(louvain), "sets": digest(sets(louvain))},
            "betweenness": {"top": [str(i) for i in top], "sum": math.fsum(betweenness)},
        },
    }
    gate = {
        "networkx": nx.__version__,
        "python": platform.python_version(),
        "edges": edge_digest,
        "nodes": n,
        "m": len(edges),
        "routes": routes,
        "bridges": {"count": len(cut_edges), "order": digest(cut_edges)},
        "articulation_points": {"count": len(cut_nodes), "order": digest(cut_nodes)},
        "louvain": {"seed": 7, "count": len(louvain), "sets": digest(sets(louvain)), "sizes": sorted((len(c) for c in louvain), reverse=True)},
        "betweenness": betweenness,
        "top": [str(i) for i in top],
        "times": times,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "city.bin").write_bytes(blob)
    (out_dir / "city.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
    gate_file.write_text(json.dumps(gate, ensure_ascii=False, separators=(",", ":")) + "\n")
    import gzip

    print(
        f"{n:,} junctions, {len(edges):,} streets ({meta['km']} km), {len(names)} names, {len(extras)} extra streets, "
        f"{len(poly_q)} water areas, {len(line_q)} water lines, {len(bridges)} bridges over water "
        f"({sum(b[0] for b in bridges)} onto Kant Island)."
    )
    print(f"city.bin: {len(blob):,} bytes, {len(gzip.compress(blob, 9)):,} gzipped")
    print(f"NetworkX: {len(cut_edges)} bridges, {len(cut_nodes)} articulation points, {len(louvain)} Louvain communities; times {times}")


if __name__ == "__main__":
    main()
