"""Real networks for the Lab, and NetworkX's answers about them; fingerprints of NetworkX's results for the race.

Run with NetworkX 3.6.1 and scipy installed:

    python3 web/tools/networks.py

It writes web/src/data/networks.json (the four graphs NetworkX ships, a layout for each, and NetworkX's answers
to every question the Lab asks) and web/src/data/race.json (for each race workload, the edges NetworkX's seeded
generator draws and a fingerprint of NetworkX's result). Every graph is rebuilt nodes first, then edges in the
order listed, exactly as the page builds it for the Rust engine; `bun run build` checks the engine against both
files and stops on any difference.
"""

import hashlib
import json
import math
import pathlib
import platform
import time

import networkx as nx

assert nx.__version__ == "3.6.1", nx.__version__
OUT = pathlib.Path(__file__).resolve().parent.parent / "src" / "data"


def build(nodes, edges):
    G = nx.Graph()
    G.add_nodes_from(nodes)
    for e in edges:
        if len(e) == 3:
            G.add_edge(e[0], e[1], weight=e[2])
        else:
            G.add_edge(e[0], e[1])
    return G


def pairs(d, digits=None):
    return [[k, v if digits is None else round(v, digits)] for k, v in d.items()]


def sets(groups):
    return sorted(sorted(g) for g in groups)


def fingerprint(scores):
    """Order and values of a node -> number result, summed the same way the page's TypeScript sums them."""
    names = hashlib.sha256(json.dumps([n for n, _ in scores], separators=(",", ":")).encode()).hexdigest()
    total = weighted = squares = 0.0
    for i, (_, v) in enumerate(scores):
        v = float(v)
        total += v
        weighted += (i + 1) * v
        squares += v * v
    return {"count": len(scores), "names": names, "sum": total, "weighted": weighted, "squares": squares}


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def layout(G, seed):
    pos = nx.kamada_kawai_layout(G, pos=nx.spring_layout(G, seed=seed), weight=None)
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
    span = max(hi_x - lo_x, hi_y - lo_y)
    return {n: [round((p[0] - lo_x) / span, 4), round((p[1] - lo_y) / span, 4)] for n, p in pos.items()}


# ---------- The graphs NetworkX ships ----------
sources = []
K = nx.karate_club_graph()
sources.append(
    (
        "karate",
        "Karate club",
        "34 members of a university karate club and who met outside it, before the club split in two (Zachary, 1977).",
        "karate_club_graph()",
        [str(n) for n in K.nodes()],
        [[str(u), str(v), float(d["weight"])] for u, v, d in K.edges(data=True)],
        {str(n): ("Mr. Hi" if n == 0 else "Officer" if n == 33 else f"#{n}") for n in K.nodes()},
        {str(n): K.nodes[n]["club"] for n in K.nodes()},
        ("16", "25"),
    )
)
L = nx.les_miserables_graph()
sources.append(
    (
        "lesmis",
        "Les Misérables",
        "77 characters of Victor Hugo's novel, linked when they share a chapter, weighted by how often (Knuth, 1993).",
        "les_miserables_graph()",
        list(L.nodes()),
        [[u, v, float(d["weight"])] for u, v, d in L.edges(data=True)],
        {n: n for n in L.nodes()},
        {},
        ("Napoleon", "Cosette"),
    )
)
F = nx.florentine_families_graph()
sources.append(
    (
        "florentine",
        "Florentine families",
        "15 leading families of 15th-century Florence, linked by marriage (Padgett and Ansell, 1993).",
        "florentine_families_graph()",
        list(F.nodes()),
        [[u, v] for u, v in F.edges()],
        {n: n for n in F.nodes()},
        {},
        ("Pazzi", "Lamberteschi"),
    )
)
D = nx.davis_southern_women_graph()
sources.append(
    (
        "davis",
        "Southern women",
        "18 women in 1930s Natchez, Mississippi, and the 14 social events each attended (Davis, Gardner and Gardner, 1941).",
        "davis_southern_women_graph()",
        list(D.nodes()),
        [[u, v] for u, v in D.edges()],
        {n: n for n in D.nodes()},
        {n: ("woman" if D.nodes[n]["bipartite"] == 0 else "event") for n in D.nodes()},
        ("Evelyn Jefferson", "Flora Price"),
    )
)

networks = []
for key, title, about, call, nodes, edges, labels, groups, route in sources:
    G = build(nodes, edges)
    networks.append(
        {
            "id": key,
            "title": title,
            "about": about,
            "call": call,
            "nodes": nodes,
            "edges": edges,
            "labels": labels,
            "groups": groups,
            "pos": layout(G, 7),
            "route": list(route),
            "answers": {
                "betweenness": pairs(nx.betweenness_centrality(G)),
                # The Rust kernel ranks the unweighted graph, so networkx is asked for the same.
                "pagerank": pairs(nx.pagerank(G, weight=None)),
                "louvain": sets(nx.community.louvain_communities(G, seed=7)),
                "core_number": pairs(nx.core_number(G)),
                "clustering": pairs(nx.clustering(G)),
                "articulation_points": list(nx.articulation_points(G)),
                "bridges": [list(e) for e in nx.bridges(G)],
                "route": nx.shortest_path(G, route[0], route[1]),
            },
        }
    )

# ---------- The race: NetworkX's seeded small-world graphs, and its results on them ----------
ALGOS = {
    "betweenness": lambda H: fingerprint(pairs(nx.betweenness_centrality(H))),
    "closeness": lambda H: fingerprint(pairs(nx.closeness_centrality(H))),
    "clustering": lambda H: fingerprint(pairs(nx.clustering(H))),
    "core_number": lambda H: fingerprint(pairs(nx.core_number(H))),
    "louvain": lambda H: digest(sets(nx.community.louvain_communities(H, seed=7))),
}
race = []
for n in (500, 1000, 2000):
    params = {"kind": "watts_strogatz", "n": n, "k": 6, "p": 0.1, "seed": 11}
    G0 = nx.watts_strogatz_graph(n, 6, 0.1, seed=11)
    nodes = [str(v) for v in G0.nodes()]
    edges = [[str(u), str(v)] for u, v in G0.edges()]
    H = build(nodes, edges)
    entry = {**params, "m_edges": len(edges), "sha256": digest(edges), "results": {}, "cpython_ms": {}}
    for name, fn in ALGOS.items():
        t = time.perf_counter()
        entry["results"][name] = fn(H)
        entry["cpython_ms"][name] = round((time.perf_counter() - t) * 1000, 1)
    race.append(entry)

meta = {"networkx": nx.__version__, "python": platform.python_version()}
(OUT / "networks.json").write_text(json.dumps({**meta, "networks": networks}, ensure_ascii=False, separators=(",", ":")) + "\n")
(OUT / "race.json").write_text(json.dumps({**meta, "workloads": race}, indent=1) + "\n")
print(f"wrote {len(networks)} networks and {len(race)} race workloads")
for w in race:
    print(w["n"], w["m_edges"], w["cpython_ms"])
