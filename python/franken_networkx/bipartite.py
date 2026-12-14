"""FrankenNetworkX bipartite submodule.

Re-exports the upstream ``networkx.algorithms.bipartite`` surface so
existing ``franken_networkx.bipartite.*`` call sites keep working, but
overrides specific functions with fnx-native implementations as the
native port lands.

Current native overrides:

- ``collaboration_weighted_projected_graph`` — Newman's collaboration
  weighted projection (franken_networkx-f2e8).
- ``generic_weighted_projected_graph`` — returns fnx.Graph
- ``overlap_weighted_projected_graph`` — returns fnx.Graph
"""

from __future__ import annotations

import networkx as _nx
from networkx.algorithms.bipartite import *  # noqa: F401,F403
import networkx.algorithms.bipartite as _nx_bipartite
from networkx.exception import AmbiguousSolution as _AmbiguousSolution
from networkx.utils import open_file as _nx_open_file

import franken_networkx as _fnx
from franken_networkx.readwrite import _from_nx_graph

__all__ = list(
    getattr(_nx_bipartite, "__all__", ())
    or [name for name in dir(_nx_bipartite) if not name.startswith("_")]
)


# br-r37-c1-2qsqf: ``from networkx.algorithms.bipartite import *`` above left
# ``is_bipartite`` bound to networkx's implementation, so
# ``fnx.bipartite.is_bipartite`` silently resolved to nx's instead of fnx's
# native version. Route it to the fnx top-level function (the many bipartite
# helpers below are already explicit overrides). Call-time reference keeps it
# import-order robust.
def is_bipartite(G, *, backend=None, **backend_kwargs):
    """Return True if graph G is bipartite (fnx-native).

    See ``networkx.algorithms.bipartite.is_bipartite`` for semantics.
    """
    import franken_networkx as _fnx_top

    return _fnx_top.is_bipartite(G, backend=backend, **backend_kwargs)


def _matching_nx_view(B):
    """Lightweight fnx->nx conversion (nodes + edges, no attributes) for the
    bipartite matching algorithms, which only read adjacency.

    br-r37-c1-bipmatch: the matching functions were re-exported straight from
    networkx, so calling ``fnx.bipartite.hopcroft_karp_matching(F)`` ran nx's
    algorithm directly over the fnx graph -- every adjacency access pays the
    String-keyed PyO3 substrate cost, and Hopcroft-Karp/Eppstein sweep the
    adjacency many times, so it was 3-6x SLOWER than networkx. Convert ONCE to a
    plain nx graph (node order + ``B.edges()`` order preserved, so adj[u] matches
    a directly-built nx graph -> byte-identical matching) and let nx's C-speed
    adjacency carry the repeated sweeps. nx-typed inputs are returned as-is.
    """
    if isinstance(B, _nx.Graph):  # already a networkx graph
        return B
    if B.is_multigraph():
        G = _nx.MultiDiGraph() if B.is_directed() else _nx.MultiGraph()
        G.add_nodes_from(B)
        G.add_edges_from(B.edges(keys=True))
    else:
        G = _nx.DiGraph() if B.is_directed() else _nx.Graph()
        G.add_nodes_from(B)
        G.add_edges_from(B.edges())
    return G


def _matching_plain_partition(top_nodes):
    """Whether reading a supplied partition cannot run a user protocol."""
    if type(top_nodes) is range:
        return True
    return type(top_nodes) in (list, tuple, set, frozenset) and all(
        type(node) in (str, int, float, bool) for node in top_nodes
    )


def _matching_same_node_representation(left, right):
    """Primitive equality alone loses bool/float aliases and signed zero."""
    return type(left) is type(right) and (
        type(left) is not float or left.hex() == right.hex()
    )


def _matching_native_graph_nodes(G):
    """Return plain native node order without flattening a graph provider."""
    if type(G) is not _fnx.Graph or _fnx._has_networkx_private_storage(G):
        return None
    storage = vars(G)
    if any(name in storage for name in (
        "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
        "nbunch_iter", "neighbors", "adjacency", "__iter__", "__getitem__", "__len__",
    )) or any(
        name in storage and storage[name] is not storage.get(f"_fnx_view_{name}")
        for name in ("nodes", "adj")
    ):
        return None
    nodes = list(G)
    if any(type(node) not in (str, int, float, bool) for node in nodes):
        return None
    return nodes


def _native_hopcroft_karp(G, top_nodes):
    """br-r37-c1-bngez: byte-exact native Hopcroft-Karp for an fnx simple Graph.

    nx's algorithm starts from ``bipartite_sets(G, top_nodes)`` whose left/right
    SET iteration order (CPython set order) drives both which augmenting paths
    are found and the result-dict key order — un-reproducible in Rust. When
    ``top_nodes`` is supplied we replicate nx's ``X = set(top_nodes);
    Y = set(G) - X`` directly (cheap, no BFS), then the native kernel does the
    matching over ``neighbors_indices``. Returns ``None`` (caller delegates) for
    any shape the fast path can't own: nx-typed / multigraph / directed inputs,
    or ``top_nodes is None`` (that path needs nx's BFS 2-colouring, whose set
    order we don't reconstruct here).
    """
    if top_nodes is None or not _matching_plain_partition(top_nodes):
        return None
    node_list = _matching_native_graph_nodes(G)
    if node_list is None:
        return None
    native = getattr(_fnx._fnx, "bipartite_hopcroft_karp_matching", None)
    if native is None:
        return None
    index = {node: i for i, node in enumerate(node_list)}
    try:
        left_set = set(top_nodes)
        # Mirror nx.bipartite.sets: X = set(top_nodes); Y = set(G) - X. An unknown
        # top node KeyErrors in the index lookup -> fall back to nx (its own error).
        left_idx = [index[x] for x in left_set]
        right_idx = [index[y] for y in (set(G) - left_set)]
    except (KeyError, TypeError):
        return None
    if any(
        not _matching_same_node_representation(node_list[index[node]], node)
        for node in left_set
    ):
        return None
    # The indexed kernel assumes a valid left/right partition. A supplied
    # partition is not validated by NetworkX's sets(); its matching walk raises
    # KeyError upon seeing a neighbor outside the right set. Keep that behavior
    # on the owned Python route instead of passing an invalid partition to Rust.
    if any(
        neighbor in left_set
        or not _matching_same_node_representation(node_list[index[neighbor]], neighbor)
        for node in left_set for neighbor in G[node]
    ):
        return None
    return native(G, left_idx, right_idx)


def _derive_top_nodes(G, top_nodes):
    """br-r37-c1-hknotop (cc): when ``top_nodes`` is None, derive the bipartition
    natively via :func:`sets` (~0.03ms) so :func:`_native_hopcroft_karp` can own the
    no-top_nodes case instead of falling to the fnx->nx conversion (0.33x vs nx).

    nx's ``bipartite_sets(G, None)`` returns ``X = {n for n,c in color(G) if c}``;
    :func:`sets` reproduces that left set byte-for-byte. CPython set iteration order
    is hash-determined for a fixed element set, so ``set(sets(G)[0])`` inside the
    kernel iterates identically to nx's ``X`` -> byte-identical matching (verified).
    On ANY failure (nx-typed / multigraph / directed / disconnected / non-bipartite)
    return None so the caller's original path raises nx's exact error contract.
    """
    if top_nodes is not None:
        return top_nodes
    if _matching_native_graph_nodes(G) is None:
        return None
    try:
        return sets(G)[0]
    except Exception:
        return None


def _hopcroft_karp_inprocess(G, top_nodes=None):
    import collections as _collections
    import itertools as _itertools

    INFINITY = float("inf")
    left, right = sets(G, top_nodes)
    leftmatches = {v: None for v in left}
    rightmatches = {v: None for v in right}
    distances = {}
    queue = _collections.deque()

    def breadth_first_search():
        for v in left:
            if leftmatches[v] is None:
                distances[v] = 0
                queue.append(v)
            else:
                distances[v] = INFINITY
        distances[None] = INFINITY
        while queue:
            v = queue.popleft()
            if distances[v] < distances[None]:
                for u in G[v]:
                    if distances[rightmatches[u]] is INFINITY:
                        distances[rightmatches[u]] = distances[v] + 1
                        queue.append(rightmatches[u])
        return distances[None] is not INFINITY

    def depth_first_search(v):
        if v is not None:
            for u in G[v]:
                if distances[rightmatches[u]] == distances[v] + 1:
                    if depth_first_search(rightmatches[u]):
                        rightmatches[u] = v
                        leftmatches[v] = u
                        return True
            distances[v] = INFINITY
            return False
        return True

    while breadth_first_search():
        for v in left:
            if leftmatches[v] is None:
                depth_first_search(v)

    leftmatches = {k: v for k, v in leftmatches.items() if v is not None}
    rightmatches = {k: v for k, v in rightmatches.items() if v is not None}
    return dict(_itertools.chain(leftmatches.items(), rightmatches.items()))


def hopcroft_karp_matching(G, top_nodes=None, *, backend=None, **backend_kwargs):
    """Maximum-cardinality matching of bipartite ``G`` (Hopcroft-Karp)."""
    _fnx._validate_backend_dispatch_keywords(
        "hopcroft_karp_matching", backend, backend_kwargs
    )
    derived = _derive_top_nodes(G, top_nodes)
    result = _native_hopcroft_karp(G, derived)
    if result is not None:
        return result
    return _hopcroft_karp_inprocess(G, top_nodes)


def maximum_matching(G, top_nodes=None, *, backend=None, **backend_kwargs):
    """Alias of :func:`hopcroft_karp_matching` (matches networkx)."""
    _fnx._validate_backend_dispatch_keywords("maximum_matching", backend, backend_kwargs)
    derived = _derive_top_nodes(G, top_nodes)
    result = _native_hopcroft_karp(G, derived)
    if result is not None:
        return result
    return _hopcroft_karp_inprocess(G, top_nodes)


def eppstein_matching(G, top_nodes=None, *, backend=None, **backend_kwargs):
    """Maximum-cardinality matching of bipartite ``G`` (Eppstein)."""
    _fnx._validate_backend_dispatch_keywords("eppstein_matching", backend, backend_kwargs)
    left, right = sets(G, top_nodes)
    adj = {}
    for u, v in G.edges(left):
        u_nbrs = adj.setdefault(u, {})
        adj.setdefault(v, {})
        u_nbrs[v] = None
    matching = {}
    for u in adj:
        for v in adj[u]:
            if v not in matching:
                matching[v] = u
                break
    while True:
        preds = {}
        unmatched = []
        pred = {u: unmatched for u in adj}
        for v in matching:
            del pred[matching[v]]
        layer = list(pred)

        while layer and not unmatched:
            new_layer = {}
            for u in layer:
                for v in adj[u]:
                    if v not in preds:
                        new_layer.setdefault(v, []).append(u)
            layer = []
            for v in new_layer:
                preds[v] = new_layer[v]
                if v in matching:
                    layer.append(matching[v])
                    pred[matching[v]] = v
                else:
                    unmatched.append(v)

        if not unmatched:
            for key in matching.copy():
                matching[matching[key]] = key
            return matching

        def recurse(v):
            if v in preds:
                L = preds.pop(v)
                for u in L:
                    if u in pred:
                        pu = pred.pop(u)
                        if pu is unmatched or recurse(pu):
                            matching[v] = u
                            return True
            return False

        for v in unmatched:
            recurse(v)


def _is_connected_by_alternating_path(G, v, matched_edges, unmatched_edges, targets):
    def _alternating_dfs(u, along_matched=True):
        visited = set()
        initial_depth = 0 if along_matched else 1
        stack = [(u, iter(G[u]), initial_depth)]
        while stack:
            parent, children, depth = stack[-1]
            valid_edges = matched_edges if depth % 2 else unmatched_edges
            try:
                child = next(children)
                if child not in visited:
                    if (parent, child) in valid_edges or (child, parent) in valid_edges:
                        if child in targets:
                            return True
                        visited.add(child)
                        stack.append((child, iter(G[child]), depth + 1))
            except StopIteration:
                stack.pop()
        return False

    return _alternating_dfs(v, along_matched=True) or _alternating_dfs(
        v, along_matched=False
    )


def _connected_by_alternating_paths(G, matching, targets):
    edge_sets = {frozenset((u, v)) for u, v in matching.items()}
    matched_edges = {tuple(edge) for edge in edge_sets}
    unmatched_edges = {
        (u, v) for (u, v) in G.edges() if frozenset((u, v)) not in edge_sets
    }
    return {
        v
        for v in G
        if v in targets
        or _is_connected_by_alternating_path(
            G, v, matched_edges, unmatched_edges, targets
        )
    }


def _vertex_cover_alternating_reachable(G, matching, left, targets):
    """Find the alternating region once for an ordinary bipartite matching."""
    if (
        type(matching) is not dict
        or type(G) not in (_nx.Graph, _nx.MultiGraph, _fnx.Graph, _fnx.MultiGraph)
        or any(not _fnx._view_filter_node_key_is_stable(node) for node in left)
        or any(
            not _fnx._view_filter_node_key_is_stable(node)
            or not _fnx._view_filter_node_key_is_stable(partner)
            for node, partner in matching.items()
        )
        or _fnx._connectivity_uses_live_python_rows(G)
    ):
        return None

    nodes = list(G)
    node_set = set(nodes)
    if not left <= node_set or any(
        node not in node_set or partner not in node_set or matching.get(partner) != node
        for node, partner in matching.items()
    ):
        return None
    adjacency = {node: set(G[node]) for node in nodes}
    if any(
        (node in left) == (neighbor in left)
        for node, neighbors in adjacency.items() for neighbor in neighbors
    ) or any(partner not in adjacency[node] for node, partner in matching.items()):
        # Supplied partitions and matchings are not validated by the public
        # API. Keep its established traversal for malformed inputs.
        return None

    # Starting at unmatched left vertices, every alternating path takes an
    # unmatched edge to the right and a matched edge back to the left. Each
    # reached left row is scanned once, including when no starting vertex
    # exists (a perfect matching). Repeating DFS from every vertex is quadratic
    # even on a chain with a single unmatched endpoint.
    reached = set(targets)
    pending = list(targets)
    while pending:
        node = pending.pop()
        partner = matching.get(node)
        for neighbor in adjacency[node]:
            if neighbor == partner or neighbor in reached:
                continue
            reached.add(neighbor)
            partner_left = matching.get(neighbor)
            if partner_left is not None and partner_left not in reached:
                reached.add(partner_left)
                pending.append(partner_left)
    # The reference builds this set in graph iteration order, which can affect
    # the final cover's iteration order when ordinary node hashes collide.
    return {node for node in nodes if node in reached}


def to_vertex_cover(G, matching, top_nodes=None, *, backend=None, **backend_kwargs):
    """Return the minimum vertex cover corresponding to the given maximum matching."""
    _fnx._validate_backend_dispatch_keywords("to_vertex_cover", backend, backend_kwargs)
    L, R = sets(G, top_nodes)
    unmatched_vertices = set(G) - set(matching)
    U = unmatched_vertices & L
    Z = _vertex_cover_alternating_reachable(G, matching, L, U)
    if Z is None:
        Z = _connected_by_alternating_paths(G, matching, U)
    return (L - Z) | (R & Z)


def maximal_extendability(G, *, backend=None, **backend_kwargs):
    """Compute the extendability of a bipartite graph."""
    _fnx._validate_backend_dispatch_keywords(
        "maximal_extendability", backend, backend_kwargs
    )
    if G.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")
    if G.is_directed():
        raise _fnx.NetworkXNotImplemented("not implemented for directed type")
    if not _fnx.is_connected(G):
        raise _fnx.NetworkXError("Graph G is not connected")
    if not is_bipartite(G):
        raise _fnx.NetworkXError("Graph G is not bipartite")

    U, V = sets(G)
    max_matching = hopcroft_karp_matching(G)
    if not _fnx.is_perfect_matching(G, max_matching):
        raise _fnx.NetworkXError("Graph G does not contain a perfect matching")

    pm = [(node, max_matching[node]) for node in V & max_matching.keys()]
    directed_edges = [
        (x, y) if (x in V and (x, y) in pm) or (x in U and (y, x) not in pm) else (y, x)
        for x, y in G.edges
    ]

    residual_G = _fnx.DiGraph()
    residual_G.add_nodes_from(G)
    residual_G.add_edges_from(directed_edges)

    if not _fnx.is_strongly_connected(residual_G):
        raise _fnx.NetworkXError("The residual graph of G is not strongly connected")

    k = float("inf")
    for u in U:
        for v in V:
            num_paths = sum(1 for _ in _fnx.node_disjoint_paths(residual_G, u, v))
            k = k if k < num_paths else num_paths
    return k


def _clean_personalization_dict(personalization):
    if personalization is None:
        return {}
    if any(value < 0 for value in personalization.values()):
        raise _fnx.NetworkXAlgorithmError(
            "Personalization values must be non-negative."
        )
    return {node: value for node, value in personalization.items() if value != 0}


def birank(
    G,
    nodes,
    *,
    alpha=None,
    beta=None,
    top_personalization=None,
    bottom_personalization=None,
    max_iter=100,
    tol=1.0e-6,
    weight="weight",
    backend=None,
    **backend_kwargs,
):
    """Compute the BiRank score for nodes in a bipartite network."""
    import itertools as _itertools
    import numpy as np
    import scipy as sp

    _fnx._validate_backend_dispatch_keywords("birank", backend, backend_kwargs)
    top = set(nodes)
    bottom = set(G) - top
    top_count = len(top)
    bottom_count = len(bottom)

    if top_count == 0 or bottom_count == 0:
        raise _fnx.NetworkXAlgorithmError(
            "The BiRank algorithm requires a bipartite graph with at least one"
            "node in each set."
        )

    top_personalization = _clean_personalization_dict(top_personalization)
    bottom_personalization = _clean_personalization_dict(bottom_personalization)

    if alpha is None:
        alpha = 0.8 if top_personalization else 1
    if beta is None:
        beta = 0.8 if bottom_personalization else 1

    if alpha < 0 or alpha > 1:
        raise _fnx.NetworkXAlgorithmError("alpha must be in the interval [0, 1]")
    if beta < 0 or beta > 1:
        raise _fnx.NetworkXAlgorithmError("beta must be in the interval [0, 1]")

    p0 = np.array([top_personalization.get(n, 0) for n in top], dtype=float)
    u0 = np.array([bottom_personalization.get(n, 0) for n in bottom], dtype=float)

    W = biadjacency_matrix(G, bottom, top, weight=weight, dtype=float)
    p_degrees = W.sum(axis=0, dtype=float)
    p_degrees[p_degrees == 0] = 1.0
    D_p = sp.sparse.dia_array(
        ([1.0 / np.sqrt(p_degrees)], [0]),
        shape=(top_count, top_count),
        dtype=float,
    )
    u_degrees = W.sum(axis=1, dtype=float)
    u_degrees[u_degrees == 0] = 1.0
    D_u = sp.sparse.dia_array(
        ([1.0 / np.sqrt(u_degrees)], [0]),
        shape=(bottom_count, bottom_count),
        dtype=float,
    )
    S = D_u.tocsr() @ W @ D_p.tocsr()
    S_T = S.T

    p = np.ones(top_count, dtype=float) / top_count
    u = beta * (S @ p) + (1 - beta) * u0

    for _ in range(max_iter):
        p_last = p
        u_last = u
        p = alpha * (S_T @ u) + (1 - alpha) * p0
        u = beta * (S @ p) + (1 - beta) * u0

        err_u = np.absolute((u_last - u) / np.maximum(1.0, u_last)).sum()
        if err_u >= len(u) * tol:
            continue
        err_p = np.absolute((p_last - p) / np.maximum(1.0, p_last)).sum()
        if err_p >= len(p) * tol:
            continue

        if alpha == 1 and beta == 1:
            p = p / np.linalg.norm(p, 1)
            u = u / np.linalg.norm(u, 1)

        return dict(
            zip(
                _itertools.chain(top, bottom),
                map(float, _itertools.chain(p, u)),
            )
        )

    raise _fnx.PowerIterationFailedConvergence(max_iter)


def min_edge_cover(G, matching_algorithm=None, *, backend=None, **backend_kwargs):
    """Return a bipartite minimum edge cover using fnx-native matching."""
    _fnx._validate_backend_dispatch_keywords(
        "min_edge_cover", backend, backend_kwargs
    )
    if G.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")
    if G.is_directed():
        raise _fnx.NetworkXNotImplemented("not implemented for directed type")
    if len(G) == 0:
        return set()
    if any(degree == 0 for _, degree in G.degree()):
        raise _fnx.NetworkXException(
            "Graph has a node with no edge incident on it, so no edge cover exists."
        )
    if matching_algorithm is None:
        matching_algorithm = hopcroft_karp_matching
    maximum_matching = matching_algorithm(G)
    try:
        min_cover = set(maximum_matching.items())
        bipartite_cover = True
    except AttributeError:
        min_cover = set(maximum_matching)
        bipartite_cover = False

    covered = {node for edge in min_cover for node in edge}
    for v in set(G) - covered:
        u = next(iter(G[v]))
        min_cover.add((u, v))
        if bipartite_cover:
            min_cover.add((v, u))
    return min_cover


def generate_edgelist(G, delimiter=" ", data=True):
    """Generate bipartite edgelist lines from ``bipartite=0`` nodes."""
    if G.is_directed():
        raise _fnx.NetworkXNotImplemented("not implemented for directed type")
    try:
        part0 = [node for node, attrs in G.nodes.items() if attrs["bipartite"] == 0]
    except BaseException as err:
        raise AttributeError("Missing node attribute `bipartite`") from err

    def _lines():
        if data is True or data is False:
            for node in part0:
                for edge in G.edges(node, data=data):
                    yield delimiter.join(map(str, edge))
        else:
            for node in part0:
                for u, v, attrs in G.edges(node, data=True):
                    edge = [u, v]
                    try:
                        edge.extend(attrs[key] for key in data)
                    except KeyError:
                        pass
                    yield delimiter.join(map(str, edge))

    return _lines()


def _open_bipartite_file(path, mode="rb"):
    from os.path import splitext as _splitext
    from pathlib import Path as _Path

    if isinstance(path, str):
        ext = _splitext(path)[1]
    elif isinstance(path, _Path):
        ext = path.suffix
        path = str(path)
    else:
        return path, False

    if ext == ".gz":
        import gzip as _gzip

        return _gzip.open(path, mode=mode), True
    if ext == ".bz2":
        import bz2 as _bz2

        return _bz2.open(path, mode=mode), True
    return open(path, mode=mode), True


def write_edgelist(
    G, path, comments="#", delimiter=" ", data=True, encoding="utf-8"
):
    """Write a bipartite edgelist using local ``generate_edgelist``."""
    fobj, should_close = _open_bipartite_file(path, mode="wb")
    try:
        for line in generate_edgelist(G, delimiter, data):
            line += "\n"
            fobj.write(line.encode(encoding))
    finally:
        if should_close:
            fobj.close()


def density(B, nodes, *, backend=None, **backend_kwargs):
    """Return the density of bipartite graph ``B``.

    br-r37-c1-bipdense: networkx's bipartite.density is re-exported as an
    ``@nx._dispatchable``; calling it on an fnx graph paid ~4ms of dispatch +
    substrate overhead for an O(1) formula (~80x slower than nx on a native
    graph). Computed directly here (networkx's exact formula) so it is
    byte-identical and ~20x FASTER than networkx. Works on fnx and nx inputs.
    """
    _fnx._validate_backend_dispatch_keywords("density", backend, backend_kwargs)
    n = len(B)
    m = B.number_of_edges()
    nb = len(nodes)
    nt = n - nb
    if m == 0:  # includes n == 0 / n == 1
        return 0.0
    return m / (2 * nb * nt) if B.is_directed() else m / (nb * nt)



def degrees(B, nodes, weight=None, *, backend=None, **backend_kwargs):
    """Return ``(degX, degY)`` for the two bipartite node sets of ``B``.

    br-r37-c1-bipdeg: re-exported from networkx as an ``@nx._dispatchable``, so
    calling it on an fnx graph round-trips the WHOLE graph through ``_fnx_to_nx``
    (full O(V+E) conversion) just to build two lazy DegreeViews — ~62x slower than
    nx for an O(1) view construction. Run networkx's exact algorithm directly on
    ``B`` so the result is byte-identical (same two DegreeView objects, same node
    sets/order) with no conversion. ``nodes`` is one set (the Y set); the first
    returned view is the OTHER set (X = B - nodes).
    """
    _fnx._validate_backend_dispatch_keywords("degrees", backend, backend_kwargs)
    bottom = set(nodes)
    top = set(B) - bottom
    return (B.degree(top, weight=weight), B.degree(bottom, weight=weight))


def biadjacency_matrix(
    G,
    row_order,
    column_order=None,
    dtype=None,
    weight="weight",
    format="csr",
    *,
    backend=None,
    **backend_kwargs,
):
    """Return the biadjacency matrix (``row_order`` x ``column_order``) of ``B``.

    br-r37-c1-r2h3w: re-exported from networkx as an ``@nx._dispatchable``, so
    calling it on an fnx graph round-trips the WHOLE graph through ``_fnx_to_nx``
    (full O(V+E) conversion) before building the sparse matrix -- ~4x slower than
    nx. Build the COO directly from ``B``'s edges (no conversion). Preserve
    the selected row/edge order, including COO coordinates, and the default
    column ordering ``list(set(B) - set(row_order))`` reproduces nx's
    arbitrary-but-deterministic CPython set order exactly (same node values ->
    same set). Directed graphs use successors only, matching nx's
    ``B.edges(row_order)``.
    """
    import itertools

    import scipy as sp

    _fnx._validate_backend_dispatch_keywords(
        "biadjacency_matrix", backend, backend_kwargs
    )
    B = G
    nlen = len(row_order)
    if nlen == 0:
        raise _nx.NetworkXError("row_order is empty list")
    if len(row_order) != len(set(row_order)):
        raise _nx.NetworkXError(
            "Ambiguous ordering: `row_order` contained duplicates."
        )
    if column_order is None:
        column_order = list(set(B) - set(row_order))
    mlen = len(column_order)
    if len(column_order) != len(set(column_order)):
        raise _nx.NetworkXError(
            "Ambiguous ordering: `column_order` contained duplicates."
        )

    # br-r37-c1-18cp7: native rectangular-COO kernel — emit (row_pos, col_pos,
    # weight) over the row-node adjacency in Rust, eliminating the per-edge
    # ``B.edges(row_order, data=True)`` PyO3 iteration floor. The kernel reports
    # ``all_int`` so we reproduce nx's dtype inference exactly (int64 for an
    # all-integer non-empty matrix, float64 otherwise); coo canonicalisation
    # makes CSR/CSC values order-independent. COO keeps the public row/edge
    # order, and overlapping partitions orient an undirected edge according
    # to the first selected row; both require the public edge walk. Selectors,
    # graph readers and literal None attribute keys must keep their original
    # protocols too; custom dtypes must be parsed only by the public SciPy
    # constructor. The shared unit-weight admission inspects native mirrors
    # without running attribute readers or comparing arbitrary keys to None.
    native = getattr(_fnx._fnx, "biadjacency_coo", None)
    if (
        native is not None
        and weight is None
        and type(B) is _fnx.Graph
        and type(format) is str
        and format in ("csr", "csc")
        and any(dtype is value for value in (None, int, float, bool, complex))
        and type(row_order) in (list, tuple)
        and type(column_order) in (list, tuple)
        and all(type(node) in (str, int, bool) for node in row_order)
        and all(type(node) in (str, int, bool) for node in column_order)
        and set(row_order).isdisjoint(column_order)
        and vars(_fnx.Graph).get("nbunch_iter") is _fnx._graph_nbunch_iter
        and _fnx._can_use_unit_none_weight(B)
    ):
        res = native(B, row_order, column_order, weight)
        if res is not None:
            import numpy as _np

            rows_a, cols_a, data_a, all_int = res
            if dtype is not None:
                arr = _np.array(data_a, dtype=dtype)
            elif all_int and data_a:
                arr = _np.array(data_a, dtype=_np.int64)
            else:
                arr = _np.array(data_a)
            A = sp.sparse.coo_array(
                (arr, (rows_a, cols_a)), shape=(nlen, mlen), dtype=dtype
            )
            try:
                return A.asformat(format)
            except ValueError as err:
                raise _nx.NetworkXError(
                    f"Unknown sparse array format: {format}"
                ) from err

    row_index = dict(zip(row_order, itertools.count()))
    col_index = dict(zip(column_order, itertools.count()))

    row, col, data = [], [], []
    if B.number_of_edges() != 0:
        for u, v, d in B.edges(row_order, data=True):
            ri = row_index.get(u)
            ci = col_index.get(v)
            if ri is not None and ci is not None:
                row.append(ri)
                col.append(ci)
                data.append(d.get(weight, 1))
    A = sp.sparse.coo_array((data, (row, col)), shape=(nlen, mlen), dtype=dtype)
    try:
        return A.asformat(format)
    except ValueError as err:
        raise _nx.NetworkXError(f"Unknown sparse array format: {format}") from err


def robins_alexander_clustering(G, *, backend=None, **backend_kwargs):
    """Robins & Alexander bipartite clustering ``4*C_4 / L_3`` of ``G``."""
    _fnx._validate_backend_dispatch_keywords(
        "robins_alexander_clustering", backend, backend_kwargs
    )
    native = getattr(_fnx._fnx, "robins_alexander_counts", None)
    if (
        native is not None
        and not isinstance(G, _nx.Graph)
        and not G.is_directed()
        and not G.is_multigraph()
    ):
        counts = native(G)
        if counts is not None:
            if G.order() < 4 or G.size() < 3:
                return 0
            c4_numer, l3_numer = counts
            L_3 = l3_numer / 2
            if L_3 == 0:
                return 0
            C_4 = c4_numer / 4
            return (4.0 * C_4) / L_3
    if G.order() < 4 or G.size() < 3:
        return 0
    paths = 0
    for v in G:
        for u in G[v]:
            for w in set(G[u]) - {v}:
                paths += len(set(G[w]) - {v, u})
    L_3 = paths / 2
    if L_3 == 0:
        return 0
    cycles = 0
    seen = set()
    G_adj = G._adj
    for v in G:
        seen.add(v)
        v_neighbors = set(G_adj[v])
        if len(v_neighbors) < 2:
            continue
        two_hop_neighbors = set().union(*(G_adj[u] for u in v_neighbors))
        two_hop_neighbors -= seen
        for x in two_hop_neighbors:
            p2 = len(v_neighbors.intersection(G_adj[x]))
            cycles += p2 * (p2 - 1)
    C_4 = cycles / 4
    return (4.0 * C_4) / L_3


def latapy_clustering(G, nodes=None, mode="dot", *, backend=None, **backend_kwargs):
    """Bipartite clustering coefficient (br-r37-c1-bipclust, cc).

    nx re-materialises ``set(G[u])`` for every (v, second-order-neighbour u) pair, i.e.
    O(V * |N(N(v))|) adjacency-view materialisations — the dominant cost on an fnx graph
    (the re-export ran nx's loop over the slow fnx views -> 0.84x). Snapshot each node's
    neighbour set ONCE (O(V)) and reuse it. Neighbour lists keep G's adjacency order, so
    ``nbrs2`` (a set comprehension) and the float-accumulation order are byte-identical to
    nx.
    """

    _fnx._validate_backend_dispatch_keywords(
        "latapy_clustering", backend, backend_kwargs
    )
    if not is_bipartite(G):
        raise _nx.NetworkXError("Graph is not bipartite")

    def cc_dot(nu, nv):
        return len(nu & nv) / len(nu | nv)

    def cc_min(nu, nv):
        return len(nu & nv) / min(len(nu), len(nv))

    def cc_max(nu, nv):
        return len(nu & nv) / max(len(nu), len(nv))

    modes = {"dot": cc_dot, "min": cc_min, "max": cc_max}
    try:
        cc_func = modes[mode]
    except KeyError as err:
        raise _nx.NetworkXError(
            "Mode for bipartite clustering must be: dot, min or max"
        ) from err

    adj = {n: list(nbrs) for n, nbrs in G.adjacency()}
    adj_set = {n: set(lst) for n, lst in adj.items()}
    if nodes is None:
        nodes = G
    ccs = {}
    for v in nodes:
        cc = 0.0
        nbrs2 = {u for nbr in adj[v] for u in adj[nbr]} - {v}
        for u in nbrs2:
            cc += cc_func(adj_set[u], adj_set[v])
        if cc > 0.0:  # len(nbrs2)>0
            cc /= len(nbrs2)
        ccs[v] = cc
    return ccs


def clustering(G, nodes=None, mode="dot", *, backend=None, **backend_kwargs):
    """Return bipartite clustering coefficients."""
    _fnx._validate_backend_dispatch_keywords("clustering", backend, backend_kwargs)
    return latapy_clustering(G, nodes=nodes, mode=mode)


def average_clustering(G, nodes=None, mode="dot", *, backend=None, **backend_kwargs):
    """Average bipartite clustering coefficient (br-r37-c1-bipclust, cc).

    Re-exported from nx it ran nx's slow latapy_clustering (0.86x); routing through the
    concrete fast ``latapy_clustering`` above makes it a win. Byte-identical: same per-node
    ccs, same ``sum(...)/len(nodes)`` reduction.
    """
    _fnx._validate_backend_dispatch_keywords(
        "average_clustering", backend, backend_kwargs
    )
    if nodes is None:
        nodes = G
    ccs = latapy_clustering(G, nodes=nodes, mode=mode)
    return sum(ccs[v] for v in nodes) / len(nodes)


def degree_centrality(G, nodes, *, backend=None, **backend_kwargs):
    """Bipartite degree centrality (br-r37-c1-bipdc, cc).

    nx calls ``G.degree(top)`` then ``G.degree(bottom)`` — two per-nbunch DegreeView
    walks (~30us each on fnx) — re-export ran that at 0.41x. One batch ``dict(G.degree())``
    is native (~12us); filter it in G-node order, which is exactly the order nx's
    ``G.degree(nbunch)`` (nbunch_iter) yields, so the result dict is byte-identical.
    """
    _fnx._validate_backend_dispatch_keywords(
        "degree_centrality", backend, backend_kwargs
    )
    top = set(nodes)
    bottom = set(G) - top
    all_deg = dict(G.degree())
    s = 1.0 / len(bottom)
    # nx yields G.degree(top) in nbunch_iter order = set(top) iteration order (filtered to
    # G), then G.degree(bottom); mirror that exactly so the result dict is byte-identical.
    centrality = {n: all_deg[n] * s for n in top if n in all_deg}
    s = 1.0 / len(top)
    centrality.update({n: all_deg[n] * s for n in bottom if n in all_deg})
    return centrality


def node_redundancy(G, nodes=None, *, backend=None, **backend_kwargs):
    """Node redundancy coefficients ``{node: rc(v)}`` for bipartite ``G``."""
    _fnx._validate_backend_dispatch_keywords(
        "node_redundancy", backend, backend_kwargs
    )
    native = getattr(_fnx._fnx, "node_redundancy_overlaps", None)
    if (
        native is not None
        and nodes is None
        and not isinstance(G, _nx.Graph)
        and not G.is_directed()
        and not G.is_multigraph()
    ):
        counts = native(G)
        if counts is not None:
            if any(deg < 2 for (_overlap, deg) in counts):
                raise _nx.NetworkXError(
                    "Cannot compute redundancy coefficient for a node"
                    " that has fewer than two neighbors."
                )
            return {
                node: (2 * overlap) / (deg * (deg - 1))
                for node, (overlap, deg) in zip(G, counts)
            }
    from itertools import combinations as _combinations

    if nodes is None:
        nodes = G
    if any(len(G[v]) < 2 for v in nodes):
        raise _nx.NetworkXError(
            "Cannot compute redundancy coefficient for a node"
            " that has fewer than two neighbors."
        )
    result = {}
    for v in nodes:
        n_deg = len(G[v])
        overlap = sum(
            1 for (u, w) in _combinations(G[v], 2) if (set(G[u]) & set(G[w])) - {v}
        )
        result[v] = (2 * overlap) / (n_deg * (n_deg - 1))
    return result


def minimum_weight_full_matching(
    G, top_nodes=None, weight="weight", *, backend=None, **backend_kwargs
):
    """Minimum-weight full matching of bipartite ``G`` (rectangular LAP)."""
    _fnx._validate_backend_dispatch_keywords(
        "minimum_weight_full_matching", backend, backend_kwargs
    )
    import numpy as _np
    import scipy as _sp

    left, right = sets(G, top_nodes)
    U = list(left)
    V = list(right)
    weights_sparse = biadjacency_matrix(
        G, row_order=U, column_order=V, weight=weight, format="coo"
    )
    weights = _np.full(weights_sparse.shape, _np.inf)
    weights[weights_sparse.row, weights_sparse.col] = weights_sparse.data
    left_matches = _sp.optimize.linear_sum_assignment(weights)
    d = {U[u]: V[v] for u, v in zip(*left_matches)}
    d.update({v: u for u, v in d.items()})
    return d


def spectral_bipartivity(
    G, nodes=None, weight="weight", *, backend=None, **backend_kwargs
):
    """Spectral bipartivity measure of bipartite ``G``."""
    _fnx._validate_backend_dispatch_keywords(
        "spectral_bipartivity", backend, backend_kwargs
    )
    import numpy as _np

    if G.is_directed() or G.is_multigraph() or isinstance(G, _nx.Graph):
        import scipy as _sp

        nodelist = list(G)
        A = _fnx.to_numpy_array(G, nodelist, weight=weight)
        expA = _sp.linalg.expm(A)
        expmA = _sp.linalg.expm(-A)
        coshA = 0.5 * (expA + expmA)
        if nodes is None:
            return float(coshA.diagonal().sum() / expA.diagonal().sum())
        index = dict(zip(nodelist, range(len(nodelist))))
        return {n: coshA.item(index[n], index[n]) / expA.item(index[n], index[n]) for n in nodes}
    if len(G) > 0:
        try:
            color(G)
        except _nx.NetworkXError:
            pass
        else:
            if nodes is None:
                return 1.0
            present = set(G)
            result = {}
            for node in nodes:
                if node not in present:
                    raise KeyError(node)
                result[node] = 1.0
            return result
    nodelist = list(G)
    A = _fnx.to_numpy_array(G, nodelist, weight=weight)
    if nodes is None:
        lam = _np.linalg.eigvalsh(A)
        return float(_np.cosh(lam).sum() / _np.exp(lam).sum())
    lam, V = _np.linalg.eigh(A)
    v2 = V * V
    exp_diag = v2 @ _np.exp(lam)
    cosh_diag = v2 @ _np.cosh(lam)
    index = {n: i for i, n in enumerate(nodelist)}
    return {n: cosh_diag[index[n]] / exp_diag[index[n]] for n in nodes}


def color(G, *, backend=None, **backend_kwargs):
    """Return a two-coloring ``{node: 0|1}`` of bipartite graph ``G``.

    br-r37-c1-r175x: re-exported nx ``@nx._dispatchable`` -> ~8.6x slower on an
    fnx graph (whole-graph _fnx_to_nx conversion). networkx's exact BFS coloring
    run in-process (using fnx-native ``isolates``) -- byte-identical (values and
    BFS-order dict keys). Raises NetworkXError on a non-bipartite graph exactly
    as nx does.
    """
    _fnx._validate_backend_dispatch_keywords("color", backend, backend_kwargs)
    # br-r37-c1-bipcolor-native (cc): for an exact simple FNX Graph, do the whole
    # stack-BFS 2-coloring natively (integer-CSR, no Python adjacency snapshot —
    # the snapshot alone was ~39% of the call). Colors are BFS-distance parity
    # (root=1), identical to nx; raises NetworkXError on an odd cycle.
    _nbc = (
        getattr(G, "_native_bipartite_color", None)
        if (type(G) is _fnx.Graph and not G.is_directed())
        else None
    )
    if _nbc is not None:
        return _nbc()
    # br-r37-c1-bipcolor: for an exact simple FNX Graph, snapshot the key-only
    # adjacency ONCE via native ``_native_adjacency_keys`` (yields ``(node,
    # [nbrs])`` in G's node + neighbour order) and run nx's BFS coloring on the
    # plain dict, avoiding the per-node ``G[n]`` / ``G.neighbors`` fnx-view
    # overhead (was 0.61x vs nx on complete_bipartite). Byte-identical: node
    # order, neighbour order and BFS discovery all match ``G.adjacency()``.
    # Directed / non-simple graphs keep the live views.
    _nak = (
        getattr(G, "_native_adjacency_keys", None)
        if (type(G) is _fnx.Graph and not G.is_directed())
        else None
    )
    if _nak is not None:
        _adj = dict(_nak())
        node_iter = _adj
        neighbors = _adj.__getitem__

        def _degree(n):
            return len(_adj[n])

    elif G.is_directed():
        import itertools

        def neighbors(v):
            return itertools.chain.from_iterable(
                [G.predecessors(v), G.successors(v)]
            )

        node_iter = G

        def _degree(n):
            return len(G[n])

    else:
        neighbors = G.neighbors
        node_iter = G

        def _degree(n):
            return len(G[n])

    color = {}
    for n in node_iter:  # handle disconnected graphs
        if n in color or _degree(n) == 0:  # skip isolates
            continue
        queue = [n]
        color[n] = 1
        while queue:
            v = queue.pop()
            c = 1 - color[v]
            for w in neighbors(v):
                if w in color:
                    if color[w] == color[v]:
                        raise _nx.NetworkXError("Graph is not bipartite.")
                else:
                    color[w] = c
                    queue.append(w)
    color.update(dict.fromkeys(_fnx.isolates(G), 0))
    return color


def sets(G, top_nodes=None, *, backend=None, **backend_kwargs):
    """Return the two bipartite node sets ``(X, Y)`` of ``G``.

    br-r37-c1-r175x: re-exported nx ``@nx._dispatchable`` -> ~142x slower on an
    fnx graph (the whole-graph conversion dwarfs the O(V) set split). networkx's
    exact algorithm in-process (fnx-native connectivity check + :func:`color`).
    Same AmbiguousSolution (disconnected, no top_nodes) / NetworkXError contracts.
    """
    _fnx._validate_backend_dispatch_keywords("sets", backend, backend_kwargs)
    is_connected = _fnx.is_weakly_connected if G.is_directed() else _fnx.is_connected
    if top_nodes is not None:
        X = set(top_nodes)
        Y = set(G) - X
    else:
        if not is_connected(G):
            raise _AmbiguousSolution(
                "Disconnected graph: Ambiguous solution for bipartite sets."
            )
        c = color(G)
        X = {n for n, is_top in c.items() if is_top}
        Y = {n for n, is_top in c.items() if not is_top}
    return (X, Y)


def is_bipartite_node_set(G, nodes, *, backend=None, **backend_kwargs):
    """Return True iff ``nodes`` and ``G - nodes`` are a bipartition of ``G``.

    br-r37-c1-r175x: re-exported nx ``@nx._dispatchable`` -> whole-graph
    conversion per call. networkx's exact algorithm in-process (fnx-native
    ``connected_components`` + the local :func:`sets`). Same AmbiguousSolution
    on duplicate input nodes.
    """
    _fnx._validate_backend_dispatch_keywords(
        "is_bipartite_node_set", backend, backend_kwargs
    )
    S = set(nodes)
    if len(S) < len(nodes):
        raise _AmbiguousSolution(
            "The input node set contains duplicates.\n"
            "This may lead to incorrect results when using it in bipartite algorithms.\n"
            "Consider using set(nodes) as the input"
        )
    for cc in _fnx.connected_components(G):
        component = G.subgraph(cc).copy()
        X, Y = sets(component)
        if not (
            (X.issubset(S) and Y.isdisjoint(S))
            or (Y.issubset(S) and X.isdisjoint(S))
        ):
            return False
    return True


def betweenness_centrality(G, nodes, *, backend=None, **backend_kwargs):
    """Bipartite betweenness centrality, computed via the fnx-native kernel.

    br-r37-c1-kp3o0: networkx's ``bipartite.betweenness_centrality`` is
    re-exported and internally calls ``nx.betweenness_centrality`` — the
    pure-Python Brandes algorithm — directly over the fnx graph's String-keyed
    PyO3 adjacency (~108ms / ~1.0x: nx-on-fnx-substrate). The bipartite layer
    only adds a closed-form rescaling on top of the *unnormalized* betweenness
    values, so we route the heavy Brandes computation through fnx's own native
    ``betweenness_centrality`` kernel (``normalized=False``) and apply the exact
    same bipartite normalization.

    The native kernel is fnx's standard, shipped betweenness implementation —
    its float accumulation order differs from networkx at the ~1e-16 level (the
    established fnx betweenness contract; the top-level ``betweenness_centrality``
    already diverges from nx by ~1e-13), so this makes the bipartite variant
    *consistent* with fnx's own betweenness rather than introducing any new
    divergence. Dict key order is byte-identical to nx and the result is
    deterministic across runs. ~28-31x FASTER than the re-exported path.
    """
    _fnx._validate_backend_dispatch_keywords(
        "betweenness_centrality", backend, backend_kwargs
    )
    top = set(nodes)
    bottom = set(G) - top
    n = len(top)
    m = len(bottom)
    s, t = divmod(n - 1, m)
    bet_max_top = (
        ((m**2) * ((s + 1) ** 2))
        + (m * (s + 1) * (2 * t - s - 1))
        - (t * ((2 * s) - t + 3))
    ) / 2.0
    p, r = divmod(m - 1, n)
    bet_max_bot = (
        ((n**2) * ((p + 1) ** 2))
        + (n * (p + 1) * (2 * r - p - 1))
        - (r * ((2 * p) - r + 3))
    ) / 2.0
    betweenness = _fnx.betweenness_centrality(G, normalized=False, weight=None)
    for node in top:
        betweenness[node] /= bet_max_top
    for node in bottom:
        betweenness[node] /= bet_max_bot
    return betweenness


def closeness_centrality(
    G, nodes, normalized=True, *, backend=None, **backend_kwargs
):
    """Bipartite closeness centrality, computed via fnx-native BFS.

    br-r37-c1-kp3o0: networkx's ``bipartite.closeness_centrality`` is
    re-exported and runs a Python ``single_source_shortest_path_length``
    BFS from *every* node directly over the fnx graph's String-keyed PyO3
    adjacency (the per-access substrate tax made it ~1.2x slower than nx).
    This reproduces networkx's exact algorithm but sources each BFS from
    ``fnx.single_source_shortest_path_length`` (native kernel). Every value
    derives from integer hop-count sums (``totsp = sum(sp.values())``) and
    integer set cardinalities, so the result is byte-identical to networkx
    (values and dict key order) while running ~2.3-2.9x FASTER.
    """
    closeness = {}
    path_length = _fnx.single_source_shortest_path_length
    _fnx._validate_backend_dispatch_keywords(
        "closeness_centrality", backend, backend_kwargs
    )
    top = set(nodes)
    bottom = set(G) - top
    n = len(top)
    m = len(bottom)
    len_G = len(G)
    for node in top:
        sp = dict(path_length(G, node))
        totsp = sum(sp.values())
        if totsp > 0.0 and len_G > 1:
            closeness[node] = (m + 2 * (n - 1)) / totsp
            if normalized:
                s = (len(sp) - 1) / (len_G - 1)
                closeness[node] *= s
        else:
            closeness[node] = 0.0
    for node in bottom:
        sp = dict(path_length(G, node))
        totsp = sum(sp.values())
        if totsp > 0.0 and len_G > 1:
            closeness[node] = (n + 2 * (m - 1)) / totsp
            if normalized:
                s = (len(sp) - 1) / (len_G - 1)
                closeness[node] *= s
        else:
            closeness[node] = 0.0
    return closeness


def _weighted_projection_inprocess(
    B, nodes, weight_fn, *, nbrs2_form="minus", allow_directed=False
):
    """br-r37-c1-0y2fn: in-process weighted bipartite projection for a simple
    undirected fnx Graph (else None to fall back). Snapshots B's adjacency ONCE
    via the native key-only binding instead of paying either an nx round-trip +
    ``_from_nx_graph`` (the delegated weighted/overlap/generic wrappers) or
    per-access ``B[u]``/``B[nbr]`` AtlasView lookups (the native-port
    collaboration wrapper). ``weight_fn(unbrs, vnbrs, adj)`` returns each edge
    weight; the adjacency rows are Python sets so ``&``/``|``/``min`` and the
    ``len(adj[k])`` degree lookups are exactly nx's computations.

    br-r37-c1-bpprojorder: the projected EDGE ORDER is set-iteration-order
    sensitive and networkx builds ``nbrs2`` two DIFFERENT ways — weighted /
    overlap / generic use ``{...} - {u}`` (``nbrs2_form='minus'``) while
    collaboration uses ``{... if n != u}`` (``nbrs2_form='filter'``). Those two
    comprehensions produce different CPython set layouts -> different edge order,
    so each caller must request the form its nx counterpart uses. The inner
    neighbour loop also iterates the ORDER-PRESERVING adjacency LIST (native key
    order == ``B[nbr]`` AtlasView order) rather than a set, so nbrs2's construction
    order matches nx exactly (a set inner-row diverged in hash-collision cases).

    br-r37-c1-bpprojdir: ``allow_directed=True`` also de-delegates DiGraph B (result
    is a DiGraph; ``_native_adjacency_keys`` yields successors = nx's ``B[u]`` and
    the vnbrs row is ``B.pred[v]``). Used by weighted / overlap / generic, whose
    weights are integer counts / order-free ratios -> byte-exact. Collaboration
    keeps ``allow_directed=False`` (its float SUM over ``un & vn`` is set-iteration-
    order-locked for directed B and must stay delegated).
    """
    nak = getattr(B, "_native_adjacency_keys", None)
    if nak is None or type(B) not in (_fnx.Graph, _fnx.DiGraph) or B.is_multigraph():
        return None
    directed = type(B) is _fnx.DiGraph
    if directed and not allow_directed:
        return None
    adj_list = {node: list(nbrs) for node, nbrs in nak()}
    adj = {node: set(lst) for node, lst in adj_list.items()}
    vrow = {n: set(B.pred[n]) for n in B} if directed else adj
    G = _fnx.DiGraph() if directed else _fnx.Graph()
    G.graph.update(B.graph)
    G.add_nodes_from((n, B.nodes[n]) for n in nodes)
    edges = []
    for u in nodes:
        unbrs = adj[u]
        if nbrs2_form == "minus":
            nbrs2 = {n for nbr in unbrs for n in adj_list[nbr]} - {u}
        else:
            nbrs2 = {n for nbr in unbrs for n in adj_list[nbr] if n != u}
        for v in nbrs2:
            edges.append((u, v, {"weight": weight_fn(unbrs, vrow[v], adj)}))
    G.add_edges_from(edges)
    return G


def collaboration_weighted_projected_graph(B, nodes, *, backend=None, **backend_kwargs):
    r"""Native port of Newman's collaboration-weighted bipartite projection.

    Produces the same graph as
    ``networkx.bipartite.collaboration_weighted_projected_graph`` without
    delegating to NetworkX. Both undirected and directed bipartite graphs
    are supported; multigraph inputs are rejected matching upstream.

    Edge weight between ``u`` and ``v`` is the sum over shared neighbors
    ``k`` of ``1 / (deg_B(k) - 1)``, where ``deg_B(k)`` is the degree of
    ``k`` in the bipartite graph ``B``.

    br-r37-c1-bk-submod: backend dispatch surface match nx.
    """
    _fnx._validate_backend_dispatch_keywords(
        "collaboration_weighted_projected_graph", backend, backend_kwargs
    )
    if B.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")

    # br-r37-c1-0y2fn: snapshot adjacency once instead of per-access B[u]/pred[v].
    # collaboration is the one caller whose nx builds nbrs2 as ``{... if n != u}``
    # (br-r37-c1-bpprojorder) -> request the 'filter' form for byte-exact edge order.
    _fast = _weighted_projection_inprocess(
        B,
        nodes,
        lambda un, vn, adj: sum(
            1.0 / (len(adj[n]) - 1) for n in (un & vn) if len(adj[n]) > 1
        ),
        nbrs2_form="filter",
    )
    if _fast is not None:
        return _fast

    if B.is_directed():
        pred = B.pred
        G = _fnx.DiGraph()
    else:
        pred = B.adj
        G = _fnx.Graph()

    # br-r37-c1-collabbatch: the undirected case takes the snapshot fast path
    # above; this fallback (directed B, since _weighted_projection_inprocess bails
    # on type(B) is not Graph) still paid a per-node ``add_node`` + per-edge
    # ``add_edge`` PyO3 round-trip (the construction tax). Collect the (node, attrs)
    # and (u, v, weight-dict) tuples and commit them via add_nodes_from /
    # add_edges_from in one bulk pass each — identical node/edge order and weights,
    # only the construction is batched. Code-only; bench deferred (disk-low).
    G.graph.update(B.graph)
    G.add_nodes_from((node, dict(B.nodes[node])) for node in nodes)

    edges = []
    for u in nodes:
        unbrs = set(B[u])
        nbrs2 = {n for nbr in unbrs for n in B[nbr] if n != u}
        for v in nbrs2:
            vnbrs = set(pred[v])
            common_degree = (len(B[n]) for n in unbrs & vnbrs)
            weight = sum(1.0 / (deg - 1) for deg in common_degree if deg > 1)
            edges.append((u, v, {"weight": weight}))
    G.add_edges_from(edges)
    return G


def projected_graph(B, nodes, multigraph=False, *, backend=None, **backend_kwargs):
    """Return the projection of B onto one of its node sets."""
    return _fnx.projected_graph(
        B,
        nodes,
        multigraph=multigraph,
        backend=backend,
        **backend_kwargs,
    )



def weighted_projected_graph(B, nodes, ratio=False, *, backend=None, **backend_kwargs):
    """Return a weighted projection of B onto one of its node sets."""
    _fnx._validate_backend_dispatch_keywords(
        "weighted_projected_graph", backend, backend_kwargs
    )
    if B.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")
    if type(B) in (_fnx.Graph, _fnx.DiGraph):
        n_top = len(B) - len(nodes)
        if n_top >= 1:
            if ratio:
                wf = lambda un, vn, adj: len(un & vn) / n_top
            else:
                wf = lambda un, vn, adj: len(un & vn)
            _fast = _weighted_projection_inprocess(B, nodes, wf, allow_directed=True)
            if _fast is not None:
                return _fast
    if B.is_directed():
        pred = B.pred
        G = _fnx.DiGraph()
    else:
        pred = B.adj
        G = _fnx.Graph()
    G.graph.update(B.graph)
    G.add_nodes_from((n, dict(B.nodes[n])) for n in nodes)
    n_top = len(B) - len(nodes)
    if n_top < 1:
        raise _fnx.NetworkXAlgorithmError(
            f"the size of the nodes to project onto ({len(nodes)}) is >= the graph size ({len(B)}).\n"
            "They are either not a valid bipartite partition or contain duplicates"
        )
    edges = []
    for u in nodes:
        unbrs = set(B[u])
        nbrs2 = {n for nbr in unbrs for n in B[nbr]} - {u}
        for v in nbrs2:
            vnbrs = set(pred[v])
            common = unbrs & vnbrs
            weight = len(common) if not ratio else len(common) / n_top
            edges.append((u, v, {"weight": weight}))
    G.add_edges_from(edges)
    return G


def generic_weighted_projected_graph(B, nodes, weight_function=None, *, backend=None, **backend_kwargs):
    """Return a weighted projection of B with a user-specified weight function."""
    _fnx._validate_backend_dispatch_keywords(
        "generic_weighted_projected_graph", backend, backend_kwargs
    )
    if B.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")
    if weight_function is None:
        _fast = _weighted_projection_inprocess(
            B, nodes, lambda un, vn, adj: len(un & vn), allow_directed=True
        )
        if _fast is not None:
            return _fast
    if B.is_directed():
        pred = B.pred
        G = _fnx.DiGraph()
    else:
        pred = B.adj
        G = _fnx.Graph()
    if weight_function is None:
        def weight_function(G_arg, u, v):
            return len(set(G_arg[u]) & set(pred[v]))
    G.graph.update(B.graph)
    G.add_nodes_from((n, dict(B.nodes[n])) for n in nodes)
    edges = []
    for u in nodes:
        nbrs2 = {n for nbr in set(B[u]) for n in B[nbr]} - {u}
        for v in nbrs2:
            weight = weight_function(B, u, v)
            edges.append((u, v, {"weight": weight}))
    G.add_edges_from(edges)
    return G


def overlap_weighted_projected_graph(B, nodes, jaccard=True, *, backend=None, **backend_kwargs):
    """Return a weighted projection of B using overlap/Jaccard coefficients."""
    _fnx._validate_backend_dispatch_keywords(
        "overlap_weighted_projected_graph", backend, backend_kwargs
    )
    if B.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")
    if jaccard:
        wf = lambda un, vn, adj: len(un & vn) / len(un | vn)
    else:
        wf = lambda un, vn, adj: len(un & vn) / min(len(un), len(vn))
    _fast = _weighted_projection_inprocess(B, nodes, wf, allow_directed=True)
    if _fast is not None:
        return _fast
    if B.is_directed():
        pred = B.pred
        G = _fnx.DiGraph()
    else:
        pred = B.adj
        G = _fnx.Graph()
    G.graph.update(B.graph)
    G.add_nodes_from((n, dict(B.nodes[n])) for n in nodes)
    edges = []
    for u in nodes:
        unbrs = set(B[u])
        nbrs2 = {n for nbr in unbrs for n in B[nbr]} - {u}
        for v in nbrs2:
            vnbrs = set(pred[v])
            if jaccard:
                wt = len(unbrs & vnbrs) / len(unbrs | vnbrs)
            else:
                wt = len(unbrs & vnbrs) / min(len(unbrs), len(vnbrs))
            edges.append((u, v, {"weight": wt}))
    G.add_edges_from(edges)
    return G


def random_graph(n, m, p, seed=None, directed=False, *, backend=None, **backend_kwargs):
    """Return a bipartite random graph."""
    _fnx._validate_backend_dispatch_keywords(
        "random_graph", backend, backend_kwargs
    )
    import math as _math

    rng = _fnx._generator_random_state(seed)
    G = _fnx.DiGraph() if directed else _fnx.Graph()
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(n))
    G.add_nodes_from((v, {"bipartite": 1}) for v in range(n, n + m))
    G.graph["name"] = f"fast_gnp_random_graph({n},{m},{p})"
    if p <= 0:
        return G
    if p >= 1:
        return complete_bipartite_graph(n, m)
    lp = _math.log(1.0 - p)
    edges = []
    v = 0
    w = -1
    while v < n:
        lr = _math.log(1.0 - rng.random())
        w = w + 1 + int(lr / lp)
        while w >= m and v < n:
            w = w - m
            v = v + 1
        if v < n:
            edges.append((v, n + w))
    if directed:
        v = 0
        w = -1
        while v < n:
            lr = _math.log(1.0 - rng.random())
            w = w + 1 + int(lr / lp)
            while w >= m and v < n:
                w = w - m
                v = v + 1
            if v < n:
                edges.append((n + w, v))
    G.add_edges_from(edges)
    return G


def gnmk_random_graph(n, m, k, seed=None, directed=False, *, backend=None, **backend_kwargs):
    """Return a random bipartite graph G_{n,m,k}."""
    _fnx._validate_backend_dispatch_keywords(
        "gnmk_random_graph", backend, backend_kwargs
    )
    rng = _fnx._generator_random_state(seed)
    G = _fnx.DiGraph() if directed else _fnx.Graph()
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(n))
    G.add_nodes_from((v, {"bipartite": 1}) for v in range(n, n + m))
    G.graph["name"] = f"bipartite_gnm_random_graph({n},{m},{k})"
    if n == 1 or m == 1:
        return G
    max_edges = n * m
    if k >= max_edges:
        return complete_bipartite_graph(n, m, create_using=G)
    top = [x for x, d in G.nodes(data=True) if d["bipartite"] == 0]
    bottom = list(set(G) - set(top))
    nbrs = {u: set() for u in top}
    edges = []
    edge_count = 0
    while edge_count < k:
        u = rng.choice(top)
        v = rng.choice(bottom)
        if v in nbrs[u]:
            continue
        nbrs[u].add(v)
        edges.append((u, v))
        edge_count += 1
    G.add_edges_from(edges)
    return G


def alternating_havel_hakimi_graph(aseq, bseq, create_using=None, *, backend=None, **backend_kwargs):
    """Return a bipartite graph from two degree sequences using alternating Havel-Hakimi."""
    _fnx._validate_backend_dispatch_keywords(
        "alternating_havel_hakimi_graph", backend, backend_kwargs
    )
    G = _fnx.empty_graph(0, create_using, default=_fnx.MultiGraph)
    if G.is_directed():
        raise _fnx.NetworkXError("Directed Graph not supported")
    naseq, nbseq = len(aseq), len(bseq)
    suma, sumb = sum(aseq), sum(bseq)
    if suma != sumb:
        raise _fnx.NetworkXError(
            f"invalid degree sequences, sum(aseq)!=sum(bseq),{suma},{sumb}"
        )
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(naseq))
    G.add_nodes_from((v, {"bipartite": 1}) for v in range(naseq, naseq + nbseq))
    if naseq == 0 or max(aseq) == 0:
        return G
    edges = []
    astubs = [[aseq[v], v] for v in range(naseq)]
    bstubs = [[bseq[v - naseq], v] for v in range(naseq, naseq + nbseq)]
    while astubs:
        astubs.sort()
        (degree, u) = astubs.pop()
        if degree == 0:
            break
        bstubs.sort()
        small = bstubs[0 : degree // 2]
        large = bstubs[(-degree + degree // 2) :]
        stubs = [x for z in zip(large, small) for x in z]
        if len(stubs) < len(small) + len(large):
            stubs.append(large.pop())
        for target in stubs:
            v = target[1]
            edges.append((u, v))
            target[0] -= 1
            if target[0] == 0:
                bstubs.remove(target)
    G.add_edges_from(edges)
    G.graph["name"] = "bipartite_alternating_havel_hakimi_graph"
    return G


def complete_bipartite_graph(n1, n2, create_using=None, *, backend=None, **backend_kwargs):
    """Return the complete bipartite graph K_{n1,n2}."""
    return _fnx.complete_bipartite_graph(
        n1,
        n2,
        create_using=create_using,
        backend=backend,
        **backend_kwargs,
    )


def configuration_model(aseq, bseq, create_using=None, seed=None, *, backend=None, **backend_kwargs):
    """Return a random bipartite graph from two degree sequences."""
    _fnx._validate_backend_dispatch_keywords(
        "configuration_model", backend, backend_kwargs
    )
    rng = _fnx._generator_random_state(seed)
    G = _fnx.empty_graph(0, create_using, default=_fnx.MultiGraph)
    if G.is_directed():
        raise _fnx.NetworkXError("Directed Graph not supported")
    lena, lenb = len(aseq), len(bseq)
    suma, sumb = sum(aseq), sum(bseq)
    if suma != sumb:
        raise _fnx.NetworkXError(
            f"invalid degree sequences, sum(aseq)!=sum(bseq),{suma},{sumb}"
        )
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(lena))
    G.add_nodes_from((v, {"bipartite": 1}) for v in range(lena, lena + lenb))
    if lena == 0 or max(aseq) == 0:
        return G
    stubs = [[v] * aseq[v] for v in range(lena)]
    astubs = [x for subseq in stubs for x in subseq]
    stubs = [[v] * bseq[v - lena] for v in range(lena, lena + lenb)]
    bstubs = [x for subseq in stubs for x in subseq]
    rng.shuffle(astubs)
    rng.shuffle(bstubs)
    G.add_edges_from([astubs[i], bstubs[i]] for i in range(suma))
    G.graph["name"] = "bipartite_configuration_model"
    return G


def havel_hakimi_graph(aseq, bseq, create_using=None, *, backend=None, **backend_kwargs):
    """Return a bipartite graph from two degree sequences using Havel-Hakimi."""
    _fnx._validate_backend_dispatch_keywords(
        "havel_hakimi_graph", backend, backend_kwargs
    )
    G = _fnx.empty_graph(0, create_using, default=_fnx.MultiGraph)
    if G.is_directed():
        raise _fnx.NetworkXError("Directed Graph not supported")
    naseq, nbseq = len(aseq), len(bseq)
    suma, sumb = sum(aseq), sum(bseq)
    if suma != sumb:
        raise _fnx.NetworkXError(
            f"invalid degree sequences, sum(aseq)!=sum(bseq),{suma},{sumb}"
        )
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(naseq))
    G.add_nodes_from((v, {"bipartite": 1}) for v in range(naseq, naseq + nbseq))
    if naseq == 0 or max(aseq) == 0:
        return G
    edges = []
    astubs = [[aseq[v], v] for v in range(naseq)]
    bstubs = [[bseq[v - naseq], v] for v in range(naseq, naseq + nbseq)]
    astubs.sort()
    while astubs:
        (degree, u) = astubs.pop()
        if degree == 0:
            break
        bstubs.sort()
        for target in bstubs[-degree:]:
            v = target[1]
            edges.append((u, v))
            target[0] -= 1
            if target[0] == 0:
                bstubs.remove(target)
    G.add_edges_from(edges)
    G.graph["name"] = "bipartite_havel_hakimi_graph"
    return G


def preferential_attachment_graph(aseq, p, create_using=None, seed=None, *, backend=None, **backend_kwargs):
    """Create a bipartite graph with preferential attachment model."""
    _fnx._validate_backend_dispatch_keywords(
        "preferential_attachment_graph", backend, backend_kwargs
    )
    rng = _fnx._generator_random_state(seed)
    G = _fnx.empty_graph(0, create_using, default=_fnx.MultiGraph)
    if G.is_directed():
        raise _fnx.NetworkXError("Directed Graph not supported")
    if p > 1:
        raise _fnx.NetworkXError(f"probability {p} > 1")
    from functools import reduce as _reduce

    naseq = len(aseq)
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(naseq))
    vv = [[v] * aseq[v] for v in range(naseq)]
    if isinstance(G, _fnx.MultiGraph):
        ng = naseq
        bdeg = {}
        edges = []
        while vv:
            while vv[0]:
                source = vv[0][0]
                vv[0].remove(source)
                if rng.random() < p or ng == naseq:
                    target = ng
                    ng += 1
                    bdeg[target] = 0
                else:
                    bb = [[b] * bdeg[b] for b in range(naseq, ng)]
                    bbstubs = _reduce(lambda x, y: x + y, bb)
                    target = rng.choice(bbstubs)
                edges.append((source, target))
                bdeg[target] += 1
            vv.remove(vv[0])
        G.add_nodes_from((v, {"bipartite": 1}) for v in range(naseq, ng))
        G.add_edges_from(edges)
    else:
        while vv:
            while vv[0]:
                source = vv[0][0]
                vv[0].remove(source)
                if rng.random() < p or len(G) == naseq:
                    target = len(G)
                    G.add_node(target, bipartite=1)
                    G.add_edge(source, target)
                else:
                    bb = [[b] * G.degree(b) for b in range(naseq, len(G))]
                    bbstubs = _reduce(lambda x, y: x + y, bb)
                    target = rng.choice(bbstubs)
                    G.add_node(target, bipartite=1)
                    G.add_edge(source, target)
            vv.remove(vv[0])
    G.graph["name"] = "bipartite_preferential_attachment_model"
    return G


def reverse_havel_hakimi_graph(aseq, bseq, create_using=None, *, backend=None, **backend_kwargs):
    """Return a bipartite graph from two degree sequences using reverse Havel-Hakimi."""
    _fnx._validate_backend_dispatch_keywords(
        "reverse_havel_hakimi_graph", backend, backend_kwargs
    )
    G = _fnx.empty_graph(0, create_using, default=_fnx.MultiGraph)
    if G.is_directed():
        raise _fnx.NetworkXError("Directed Graph not supported")
    lena, lenb = len(aseq), len(bseq)
    suma, sumb = sum(aseq), sum(bseq)
    if suma != sumb:
        raise _fnx.NetworkXError(
            f"invalid degree sequences, sum(aseq)!=sum(bseq),{suma},{sumb}"
        )
    G.add_nodes_from((v, {"bipartite": 0}) for v in range(lena))
    G.add_nodes_from((v, {"bipartite": 1}) for v in range(lena, lena + lenb))
    if lena == 0 or max(aseq) == 0:
        return G
    edges = []
    astubs = [[aseq[v], v] for v in range(lena)]
    bstubs = [[bseq[v - lena], v] for v in range(lena, lena + lenb)]
    astubs.sort()
    bstubs.sort()
    while astubs:
        (degree, u) = astubs.pop()
        if degree == 0:
            break
        for target in bstubs[0:degree]:
            v = target[1]
            edges.append((u, v))
            target[0] -= 1
            if target[0] == 0:
                bstubs.remove(target)
    G.add_edges_from(edges)
    G.graph["name"] = "bipartite_reverse_havel_hakimi_graph"
    return G


def _generate_bipartite_weighted_edges(A):
    import numpy as _np

    if A.format == "csr":
        nrows = A.shape[0]
        src_indices = _np.repeat(_np.arange(nrows), _np.diff(A.indptr))
        return zip(src_indices.tolist(), A.indices.tolist(), A.data.tolist())
    if A.format == "csc":
        ncols = A.shape[1]
        dst_indices = _np.repeat(_np.arange(ncols), _np.diff(A.indptr))
        return zip(A.indices.tolist(), dst_indices.tolist(), A.data.tolist())
    if A.format == "dok":
        return ((int(r), int(c), v.item()) for (r, c), v in A.items())
    coo = A.tocoo()
    return zip(coo.row.tolist(), coo.col.tolist(), coo.data.tolist())


def from_biadjacency_matrix(A, create_using=None, edge_attribute="weight", *, row_order=None, column_order=None, backend=None, **backend_kwargs):
    """Create a bipartite graph from a biadjacency matrix."""
    _fnx._validate_backend_dispatch_keywords(
        "from_biadjacency_matrix", backend, backend_kwargs
    )
    import itertools

    G = _fnx.empty_graph(0, create_using)
    n, m = A.shape
    if row_order is not None:
        if len(row_order) != n:
            raise ValueError(
                "Length of row_order does not match number of rows in A ({n})"
            )
    else:
        row_order = []
    if column_order is not None:
        if len(column_order) != m:
            raise ValueError(
                "Length of column_order does not match number of columns in A ({m})"
            )
    else:
        column_order = []

    G.add_nodes_from(((i, {"bipartite": 0}) for i in range(n)))
    G.add_nodes_from(((i, {"bipartite": 1}) for i in range(n, n + m)))

    triples = ((u, n + v, d) for (u, v, d) in _generate_bipartite_weighted_edges(A))
    if A.dtype.kind in ("i", "u") and G.is_multigraph():
        chain = itertools.chain.from_iterable
        triples = chain(((u, v, 1) for d in range(w)) for (u, v, w) in triples)
    G.add_weighted_edges_from(triples, weight=edge_attribute)

    mapping = dict(
        itertools.chain(zip(range(n), row_order), zip(range(n, n + m), column_order))
    )
    if len(mapping):
        _fnx.relabel_nodes(G, mapping, copy=False)
    return G


def parse_edgelist(lines, comments="#", delimiter=None, create_using=None, nodetype=None, data=True, *, backend=None, **backend_kwargs):
    """Parse lines of a bipartite graph edge list representation.

    Directly constructs the fnx bipartite graph without intermediate nx conversions.
    """
    _fnx._validate_backend_dispatch_keywords(
        "parse_edgelist", backend, backend_kwargs
    )
    from ast import literal_eval

    G = _fnx.empty_graph(0, create_using)
    for line in lines:
        p = line.find(comments)
        if p >= 0:
            line = line[:p]
        if not len(line):
            continue
        s = line.rstrip("\n").split(delimiter)
        if len(s) < 2:
            continue
        u = s.pop(0)
        v = s.pop(0)
        d = s
        if nodetype is not None:
            try:
                u = nodetype(u)
                v = nodetype(v)
            except BaseException as err:
                raise TypeError(
                    f"Failed to convert nodes {u},{v} to type {nodetype}."
                ) from err

        if len(d) == 0 or data is False:
            edgedata = {}
        elif data is True:
            try:
                edgedata = dict(literal_eval(" ".join(d)))
            except BaseException as err:
                raise TypeError(
                    f"Failed to convert edge data ({d}) to dictionary."
                ) from err
        else:
            if len(d) != len(data):
                raise IndexError(
                    f"Edge data {d} and data_keys {data} are not the same length"
                )
            edgedata = {}
            for (edge_key, edge_type), edge_value in zip(data, d):
                try:
                    edge_value = edge_type(edge_value)
                except BaseException as err:
                    raise TypeError(
                        f"Failed to convert {edge_key} data "
                        f"{edge_value} to type {edge_type}."
                    ) from err
                edgedata.update({edge_key: edge_value})
        G.add_node(u, bipartite=0)
        G.add_node(v, bipartite=1)
        G.add_edge(u, v, **edgedata)
    return G


def read_edgelist(path, comments="#", delimiter=None, create_using=None, nodetype=None, data=True, edgetype=None, encoding="utf-8", *, backend=None, **backend_kwargs):
    """Read a bipartite graph edge list from a file."""
    _fnx._validate_backend_dispatch_keywords(
        "read_edgelist", backend, backend_kwargs
    )
    fobj, should_close = _open_bipartite_file(path, mode="rb")
    try:
        lines = (line.decode(encoding) for line in fobj)
        return parse_edgelist(
            lines,
            comments=comments,
            delimiter=delimiter,
            create_using=create_using,
            nodetype=nodetype,
            data=data,
        )
    finally:
        if should_close:
            fobj.close()
