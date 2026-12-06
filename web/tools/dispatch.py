"""What NetworkX's dispatcher logs when franken_networkx is installed and first in line, call by call.

Run with networkx 3.6.1 and franken-networkx installed:

    python3 web/tools/dispatch.py > web/src/data/dispatch.json

The log lines are NetworkX's own (logger "networkx" at DEBUG), recorded verbatim apart from object addresses.
"""

import io
import json
import logging
import platform
import re
import sys
import warnings

import franken_networkx
import networkx as nx
from fnx_backend_info import get_backend_info

warnings.simplefilter("ignore")
buffer = io.StringIO()
handler = logging.StreamHandler(buffer)
logger = logging.getLogger("networkx")
logger.setLevel(logging.DEBUG)
logger.addHandler(handler)

G = nx.barabasi_albert_graph(2000, 3, seed=1)
for u, v in G.edges():
    G[u][v]["weight"] = 1.0 + ((u * 7 + v) % 5)

CALLS = [
    {
        "id": "shortest_path",
        "code": 'nx.shortest_path(G, 0, 1999, weight="weight")',
        "says": "First call: convert once, cache it, answer in Rust.",
        "run": lambda: nx.shortest_path(G, 0, 1999, weight="weight"),
    },
    {
        "id": "pagerank",
        "code": "nx.pagerank(G)",
        "says": "Cache hit: straight to Rust.",
        "run": lambda: nx.pagerank(G),
    },
    {
        "id": "connected_components",
        "code": "list(nx.connected_components(G))",
        "says": "Same cache: the algorithm is the whole cost.",
        "run": lambda: list(nx.connected_components(G)),
    },
    {
        "id": "betweenness_centrality",
        "code": "nx.betweenness_centrality(G, k=200, seed=7)",
        "says": "Seed 7: every score equals NetworkX's, asserted at recording.",
        "run": lambda: nx.betweenness_centrality(G, k=200, seed=7),
    },
    {
        "id": "estrada_index",
        "code": "nx.estrada_index(nx.karate_club_graph())",
        "says": "NetworkX runs it; its to_numpy_array step runs in Rust.",
        "run": lambda: nx.estrada_index(nx.karate_club_graph()),
    },
    {
        "id": "relabel_nodes",
        "code": 'nx.relabel_nodes(G, {0: "hub"}, copy=False)',
        "says": "It edits G in place, so NetworkX runs it as always.",
        "run": lambda: nx.relabel_nodes(G.copy(), {0: "hub"}, copy=False),
    },
]

# The page says the seeded sample gives NetworkX's exact answer; hold that to account here.
plain = nx.betweenness_centrality(G, k=200, seed=7, backend="networkx")
with nx.config(backend_priority=["franken_networkx"]):
    routed = nx.betweenness_centrality(G, k=200, seed=7)
assert plain == routed and list(plain) == list(routed), "seeded sampled betweenness differs from NetworkX"

rows = []
with nx.config(backend_priority=["franken_networkx"]):
    for call in CALLS:
        buffer.truncate(0)
        buffer.seek(0)
        call["run"]()
        lines = [re.sub(r" at 0x[0-9a-f]+", "", line) for line in buffer.getvalue().splitlines() if line.strip()]
        rows.append({k: call[k] for k in ("id", "code", "says")} | {"log": lines})

json.dump(
    {
        "networkx": nx.__version__,
        "fnx": franken_networkx.__version__,
        "python": platform.python_version(),
        "registered": len(get_backend_info()["functions"]),
        "made_by": "web/tools/dispatch.py",
        "rows": rows,
    },
    sys.stdout,
    separators=(",", ":"),
)
