"""What NetworkX and FrankenNetworkX print for the same snippets, for the figure that sets them side by side.

Run with networkx 3.6.1 and franken-networkx installed:

    python3 web/tools/contract.py > web/src/data/contract.json

Each snippet runs twice in a fresh namespace, once with `nx` bound to networkx and once with it bound to
franken_networkx. The last line is evaluated; its repr, or the exception's class and message, is recorded verbatim.
"""

import json
import platform
import sys

import franken_networkx
import networkx

SNIPPETS = [
    {
        "id": "nopath",
        "title": "No path",
        "note": "Same exception class, same message. Code that catches NetworkXNoPath and reads str(e) keeps working.",
        "code": 'G = nx.Graph([("a", "b")])\nG.add_node("z")\nnx.shortest_path(G, "a", "z")',
    },
    {
        "id": "missing",
        "title": "Missing node",
        "note": "NodeNotFound is not a NetworkXError subclass in NetworkX, and it is not one here either.",
        "code": 'G = nx.Graph([("a", "b")])\nnx.shortest_path(G, "a", "q")',
    },
    {
        "id": "cycle",
        "title": "A cycle",
        "note": "topological_sort is a generator, so the error arrives when it is consumed, as in NetworkX.",
        "code": "D = nx.DiGraph([(1, 2), (2, 3), (3, 1)])\nlist(nx.topological_sort(D))",
    },
    {
        "id": "generator",
        "title": "Return types",
        "note": "A generator stays a generator. Nothing is collected into a list behind your back.",
        "code": "G = nx.cycle_graph(4)\npaths = nx.all_shortest_paths(G, 0, 2)\ntype(paths).__name__, list(paths)",
    },
    {
        "id": "order",
        "title": "Insertion order",
        "note": "Nodes, edges and adjacency iterate in the order you built the graph.",
        "code": 'G = nx.Graph()\nG.add_edges_from([("c", "a"), ("b", "c"), ("a", "b")])\nlist(G.nodes), list(G.edges), list(G["c"])',
    },
    {
        "id": "components",
        "title": "Component order",
        "note": "Components come out in the order NetworkX finds them, not sorted and not hashed.",
        "code": "G = nx.Graph([(5, 6), (1, 2), (3, 4), (6, 7)])\n[sorted(c) for c in nx.connected_components(G)]",
    },
    {
        "id": "tie",
        "title": "Tie-break",
        "note": "Two routes cost 2. NetworkX's heap pops equal distances first in, first out; so does this.",
        "code": 'G = nx.Graph()\nG.add_weighted_edges_from([("a", "n", 1), ("n", "z", 1), ("a", "m", 1), ("m", "z", 1)])\nnx.dijkstra_path(G, "a", "z")',
    },
    {
        "id": "identity",
        "title": "Node identity",
        "note": "The node you get back is the object you put in, not a copy rebuilt from a string.",
        "code": 't = ("a", 1)\nG = nx.Graph()\nG.add_node(t)\nnext(iter(G)) is t',
    },
    {
        "id": "keys",
        "title": "Edge keys",
        "note": "0, 0.0 and False are one dict key in Python, so they name one parallel edge.",
        "code": "M = nx.MultiGraph()\nfor k in (0, 0.0, False):\n    M.add_edge(1, 2, key=k)\nM.number_of_edges()",
    },
]


def run(module, code):
    lines = code.split("\n")
    head, last = "\n".join(lines[:-1]), lines[-1]
    scope = {"nx": module}
    try:
        exec(head, scope)
        value = eval(last, scope)
        return {"kind": "value", "text": repr(value)}
    except Exception as e:  # noqa: BLE001 - every exception is the point here
        return {"kind": "error", "text": f"{type(e).__name__}: {e}", "module": type(e).__module__}


rows = []
for s in SNIPPETS:
    a = run(networkx, s["code"])
    b = run(franken_networkx, s["code"])
    rows.append({**s, "networkx": a, "fnx": b, "same": a == b})

json.dump(
    {
        "networkx": networkx.__version__,
        "fnx": franken_networkx.__version__,
        "python": platform.python_version(),
        "made_by": "web/tools/contract.py",
        "rows": rows,
    },
    sys.stdout,
    separators=(",", ":"),
)
