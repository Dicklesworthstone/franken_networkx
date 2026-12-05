"""NetworkX's own answers, for the figures that set FrankenNetworkX's answer beside NetworkX's.

Run with NetworkX 3.6.1 (and scipy) installed:

    python3 web/tools/reference.py > web/src/data/reference.json

Every graph uses string node labels, built nodes first and then edges in the order listed, exactly as the page
builds it for the Rust engine. `bun run build` checks the engine against this file and stops on any difference
the figure would hide.
"""

import hashlib
import json
import platform
import random
import sys

import networkx as nx

assert nx.__version__ == "3.6.1", nx.__version__


def build(nodes, edges):
    G = nx.Graph()
    G.add_nodes_from(nodes)
    for e in edges:
        if len(e) == 3:
            G.add_edge(e[0], e[1], weight=e[2])
        else:
            G.add_edge(e[0], e[1])
    return G


def pairs(d):
    return [[k, v] for k, v in d.items()]


def sets(groups):
    return sorted(sorted(g) for g in groups)


# ---------- Zachary's karate club, as networkx ships it ----------
K = nx.karate_club_graph()
k_nodes = [str(n) for n in K.nodes()]
k_edges = [[str(u), str(v), float(d["weight"])] for u, v, d in K.edges(data=True)]
club = {str(n): K.nodes[n]["club"] for n in K.nodes()}
G = build(k_nodes, k_edges)

dist, paths = nx.single_source_dijkstra(G, "0")
T = nx.minimum_spanning_tree(G)
karate = {
    "nodes": k_nodes,
    "edges": k_edges,
    "club": club,
    "answers": {
        "shortest_path": nx.shortest_path(G, "16", "25", weight="weight"),
        "shortest_path_hops": nx.shortest_path(G, "16", "25"),
        "dijkstra_order": [[n, d] for n, d in dist.items()],
        "bfs_layers": [list(layer) for layer in nx.bfs_layers(G, "0")],
        "bfs_edges": [list(e) for e in nx.bfs_edges(G, "0")],
        "components": sets(nx.connected_components(G)),
        # The Rust kernel ranks the unweighted graph, so networkx is asked for the same.
        "pagerank": pairs(nx.pagerank(G, weight=None)),
        "betweenness": pairs(nx.betweenness_centrality(G)),
        "closeness": pairs(nx.closeness_centrality(G)),
        "clustering": pairs(nx.clustering(G)),
        "triangles": pairs(nx.triangles(G)),
        "core_number": pairs(nx.core_number(G)),
        "louvain": sets(nx.community.louvain_communities(G, seed=7)),
        "mst": [[u, v, d["weight"]] for u, v, d in T.edges(data=True)],
        "mst_total": T.size(weight="weight"),
        "articulation_points": list(nx.articulation_points(G)),
        "bridges": [list(e) for e in nx.bridges(G)],
        "max_weight_matching": sorted(sorted(p) for p in nx.max_weight_matching(G)),
    },
}

# ---------- Tie-breaks: a 3 x 3 grid, every edge weight 1, corner to corner ----------
# Six shortest routes of four steps each. Which one networkx returns depends on the order the edges went in.
names = "abcdefghi"
grid_edges = []
for r in range(3):
    for c in range(3):
        i = r * 3 + c
        if c < 2:
            grid_edges.append([names[i], names[i + 1]])
        if r < 2:
            grid_edges.append([names[i], names[i + 3]])
rng = random.Random(20261204)
orders = []
for _ in range(400):
    order = grid_edges[:]
    rng.shuffle(order)
    H = build(list(names), [[u, v, 1.0] for u, v in order])
    orders.append(
        {
            "edges": order,
            "dijkstra": "".join(nx.dijkstra_path(H, "a", "i")),
            "bfs": "".join(nx.shortest_path(H, "a", "i")),
        }
    )
tie = {"nodes": list(names), "edges": grid_edges, "orders": orders}

# ---------- Seeded generators: networkx draws these edges for these seeds ----------
generated = []
for kind, n, params, seed in [
    ("barabasi_albert", 300, {"m": 2}, 7),
    ("barabasi_albert", 1000, {"m": 3}, 42),
    ("watts_strogatz", 400, {"k": 4, "p": 0.1}, 11),
    ("gnp", 300, {"p": 0.02}, 5),
]:
    if kind == "barabasi_albert":
        H = nx.barabasi_albert_graph(n, params["m"], seed=seed)
    elif kind == "watts_strogatz":
        H = nx.watts_strogatz_graph(n, params["k"], params["p"], seed=seed)
    else:
        H = nx.gnp_random_graph(n, params["p"], seed=seed)
    edges = [[str(u), str(v)] for u, v in H.edges()]
    digest = hashlib.sha256(json.dumps(edges, separators=(",", ":")).encode()).hexdigest()
    generated.append({"kind": kind, "n": n, "seed": seed, **params, "m_edges": len(edges), "sha256": digest})

json.dump(
    {
        "networkx": nx.__version__,
        "python": platform.python_version(),
        "made_by": "web/tools/reference.py",
        "karate": karate,
        "tie": tie,
        "generated": generated,
    },
    sys.stdout,
    separators=(",", ":"),
)
