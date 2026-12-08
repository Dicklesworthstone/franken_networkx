

def average_degree_connectivity(
    G,
    source="in+out",
    target="in+out",
    nodes=None,
    weight=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Compute the average degree connectivity of graph."""
    _validate_backend_dispatch_keywords(
        "average_degree_connectivity", backend, backend_kwargs
    )
    # A view may expose different weights at the two ends of an undirected
    # edge. Keep its logical rows instead of materializing a simple graph.
    native_access = _adc_has_native_graph_access(G)
    # br-r37-c1-jmjs7: simple-case fast path. Was 680x slower than nx
    # because the slow per-node _adc_weighted_degree walked AtlasView
    # for every neighbor of every source node — O(|V| · avg_deg²)
    # AtlasView accesses. For undirected, unweighted, nodes=None
    # (the most common call), the algorithm reduces to:
    #
    #   for u: degree_key = deg[u]
    #          dnorm[degree_key] += deg[u]
    #          dsum[degree_key]  += sum(deg[v] for v in neighbors(u))
    #
    # which is O(|E|) using a materialized degree dict.
    if (
        not G.is_directed()
        and weight is None
        and nodes is None
        and source == "in+out"
        and target == "in+out"
        and native_access
        and _raw_neighbors_dispatch(G) is not None
    ):
        _raw_nbrs = _raw_neighbors_dispatch(G)
        deg = dict(G.degree())
        dsum: dict[int, int] = _defaultdict(int)
        dnorm: dict[int, int] = _defaultdict(int)
        for u, du in deg.items():
            dnorm[du] += du
            dsum[du] += sum(deg[v] for v in _raw_nbrs(G, u))
        return {
            k: avg if dnorm[k] == 0 else avg / dnorm[k]
            for k, avg in dsum.items()
        }

    # br-r37-c1-mgisol (cc): undirected unweighted MULTIgraph fast path. The
    # simple branch above is gated to plain Graph (_raw_neighbors_dispatch),
    # so multigraphs fell to the per-node AtlasView fallback (~13.6ms / 0.11x
    # vs nx at n=200). nx sums over DISTINCT neighbors (G.neighbors yields each
    # once) weighted by MULTI degree, so: take multi-degree from the native
    # G.degree() view, take distinct neighbor pairs from the cheap simple
    # projection's edges, and accumulate both directions per edge. The per-node
    # bucket init mirrors nx's ``dsum[k] += s`` for every node (so degree-0 /
    # isolated nodes keep their bucket). Byte-identical (integer arithmetic,
    # 0/400 maxdiff 0.0 incl. self-loops/parallels/isolates). ~10x self-speedup.
    if (
        not G.is_directed()
        and weight is None
        and nodes is None
        and source == "in+out"
        and target == "in+out"
        and G.is_multigraph()
        and native_access
    ):
        _proj = Graph()
        _proj.add_nodes_from(G.nodes())
        _proj.add_edges_from(G.edges())
        deg = dict(G.degree())
        dsum: dict[int, int] = _defaultdict(int)
        dnorm: dict[int, int] = _defaultdict(int)
        for _u, _du in deg.items():
            dnorm[_du] += _du
            dsum[_du] += 0
        for _u, _v in _proj.edges():
            if _u != _v:
                dsum[deg[_u]] += deg[_v]
                dsum[deg[_v]] += deg[_u]
            else:
                dsum[deg[_u]] += deg[_u]
        return {
            k: avg if dnorm[k] == 0 else avg / dnorm[k]
            for k, avg in dsum.items()
        }

    weighted_rows = None
    if (
        weight is not None
        and nodes is None
        and (
            (not G.is_directed() and source == target == "in+out")
            or (
                G.is_directed()
                and source in ("in", "out", "in+out")
                and target in ("in", "out", "in+out")
            )
        )
    ):
        weighted_rows = _adc_native_weight_rows(G, weight)

    # Keep ordinary weighted graphs on the bulk adjacency route. Integer
    # zeros and Python sum preserve exact integers and compensated float
    # reduction; the self-loop is added after the complete row sum.
    if (
        not G.is_directed()
        and weight is not None
        and nodes is None
        and source == "in+out"
        and target == "in+out"
        and type(G) is Graph
        and weighted_rows is not None
    ):
        adj = weighted_rows
        td = dict(G.degree())  # unweighted degree: bucket key AND target degree
        dsum = _defaultdict(int)
        dnorm = _defaultdict(int)
        for n, nbrd in adj.items():
            k = td[n]
            total = sum(attrs.get(weight, 1) * td[nbr] for nbr, attrs in nbrd.items())
            sw = sum(attrs.get(weight, 1) for attrs in nbrd.values())
            if n in nbrd:
                sw += nbrd[n].get(weight, 1)
            dnorm[k] += sw
            dsum[k] += total
        return {k: avg if dnorm[k] == 0 else avg / dnorm[k] for k, avg in dsum.items()}

    # br-r37-c1-wqhqr-adc: directed unweighted fast path (the per-node
    # ``_adc_weighted_degree`` AtlasView walks made directed in+out/in-out
    # 0.013x-0.10x vs nx). Bulk native degree dicts (dict(degree()) ~0.4ms) +
    # one ``_native_adjacency_keys`` successor snapshot, then O(V+E) dict
    # lookups. The result is a per-degree-bucket SUM dictionary — fully
    # order-invariant — so neighbour order (incl. the inverted predecessor
    # adjacency for source="in") is irrelevant. Byte-identical to nx, which
    # uses the very same in/out/total DegreeViews.
    if (
        G.is_directed()
        and weight is None
        and nodes is None
        and type(G) is DiGraph
        and source in ("in", "out", "in+out")
        and target in ("in", "out", "in+out")
        and native_access
        and getattr(G, "_native_adjacency_keys", None) is not None
    ):
        _dir = {"out": G.out_degree, "in": G.in_degree, "in+out": G.degree}
        sk = dict(_dir[source]())  # unweighted source degree == dnorm contribution
        td = dict(_dir[target]())  # unweighted target degree
        succ = dict(G._native_adjacency_keys())  # successors, node order
        if source == "in":
            # neighbours = predecessors: invert the successor snapshot (order
            # irrelevant — only the per-bucket sums matter).
            nbrs = {n: [] for n in sk}
            for _u, _vs in succ.items():
                for _v in _vs:
                    nbrs[_v].append(_u)
        else:
            # source in {"out", "in+out"}: nx uses G.successors / G.neighbors,
            # both == successors for a DiGraph.
            nbrs = succ
        dsum = _defaultdict(int)
        dnorm = _defaultdict(int)
        for n, k in sk.items():
            dsum[k] += sum(td[v] for v in nbrs[n])
            dnorm[k] += k
        return {k: avg if dnorm[k] == 0 else avg / dnorm[k] for k, avg in dsum.items()}

    # Directed predecessor order is independent of successor/node order.
    # Reuse bulk native predecessor keys instead of inverting successor rows:
    # reordering finite floats can change overflow, cancellation and NaNs.
    if (
        G.is_directed()
        and weight is not None
        and nodes is None
        and type(G) is DiGraph
        and source in ("in", "out", "in+out")
        and target in ("in", "out", "in+out")
        and weighted_rows is not None
    ):
        sadj = weighted_rows
        # Predecessor inversion is only needed when the source side touches
        # in-edges (source "in" walks predecessors; "in"/"in+out" need weighted
        # in-degree). source="out" skips it entirely.
        need_pred = source in ("in", "in+out")
        padj = None
        if need_pred:
            padj = {
                n: {pred: sadj[pred][n] for pred in predecessors}
                for n, predecessors in G._native_predecessor_keys_bulk()
            }
        und = {"out": dict(G.out_degree()), "in": dict(G.in_degree()), "in+out": dict(G.degree())}
        sk = und[source]   # unweighted source degree (bucket key)
        td = und[target]   # unweighted target degree
        out_w = {n: sum(a.get(weight, 1) for a in nbrd.values()) for n, nbrd in sadj.items()}
        if source == "out":
            sw = out_w
        elif source == "in":
            sw = {n: sum(a.get(weight, 1) for a in nbrd.values()) for n, nbrd in padj.items()}
        else:
            in_w = {n: sum(a.get(weight, 1) for a in nbrd.values()) for n, nbrd in padj.items()}
            sw = {n: out_w[n] + in_w[n] for n in sadj}
        # source="in" walks predecessors (weight w(nbr->n)); otherwise nx uses
        # G.successors / G.neighbors (== successors for a DiGraph), weight w(n->nbr).
        nbr_adj = padj if source == "in" else sadj
        dsum = _defaultdict(int)
        dnorm = _defaultdict(int)
        for n, k in sk.items():
            total = sum(a.get(weight, 1) * td[nbr] for nbr, a in nbr_adj[n].items())
            dnorm[k] += sw[n]
            dsum[k] += total
        return {k: avg if dnorm[k] == 0 else avg / dnorm[k] for k, avg in dsum.items()}

    if G.is_directed():
        if source not in ("in", "out", "in+out"):
            raise NetworkXError('source must be one of "in", "out", or "in+out"')
        if target not in ("in", "out", "in+out"):
            raise NetworkXError('target must be one of "in", "out", or "in+out"')

        directions = {"in": G.in_degree, "out": G.out_degree, "in+out": G.degree}
        source_degree = directions[source]
        target_degree = directions[target]

        if source == "in":
            neighbors = lambda node: G.predecessors(node)
        elif source == "out":
            neighbors = lambda node: G.successors(node)
        else:
            neighbors = lambda node: G.neighbors(node)
        reverse = source == "in"
    else:
        if source != "in+out" or target != "in+out":
            raise NetworkXError(
                "source and target arguments are only supported for directed graphs"
            )

        source_degree = target_degree = G.degree

        neighbors = lambda node: G.neighbors(node)
        reverse = False

    dsum = _defaultdict(int)
    dnorm = _defaultdict(int)
    own_degree_view = (
        isinstance(G, (Graph, DiGraph, MultiGraph, MultiDiGraph))
        and type(source_degree).__module__ == __name__
        and getattr(source_degree, "_graph", None) is G
    )
    own_target_view = (
        isinstance(G, (Graph, DiGraph, MultiGraph, MultiDiGraph))
        and type(target_degree).__module__ == __name__
        and getattr(target_degree, "_graph", None) is G
    )
    directed = G.is_directed()
    source_in = directed and source in ("in", "in+out")
    source_out = not directed or source in ("out", "in+out")
    target_in = directed and target in ("in", "in+out")
    target_out = not directed or target in ("out", "in+out")
    if own_degree_view:
        selected = iter(G) if nodes is None else _adc_iter_nodes(G, nodes)
        source_items = (
            (node, _adc_weighted_degree(G, node, incoming=source_in, outgoing=source_out))
            for node in selected
        )
    else:
        source_items = source_degree(nodes)
        if nodes in G:
            source_items = [(nodes, source_degree(nodes))]

    # Observable providers run in reference order: source degree, each
    # neighbor's target degree and weight, then the source's weighted degree.
    # Do not memoize target degrees across numeric or mapping callbacks.
    for node, degree_key in source_items:
        if own_target_view:
            neighbor_degrees = (
                (
                    neighbor,
                    _adc_weighted_degree(
                        G, neighbor, incoming=target_in, outgoing=target_out
                    ),
                )
                for neighbor in _adc_iter_nodes(G, neighbors(node))
            )
        else:
            neighbor_degrees = target_degree(neighbors(node))
        if weight is None:
            total = sum(degree for _, degree in neighbor_degrees)
        else:
            if reverse:
                total = sum(
                    G[neighbor][node].get(weight, 1) * degree
                    for neighbor, degree in neighbor_degrees
                )
            else:
                total = sum(
                    G[node][neighbor].get(weight, 1) * degree
                    for neighbor, degree in neighbor_degrees
                )
        if own_degree_view:
            weighted_degree = _adc_weighted_degree(
                G,
                node,
                incoming=source_in,
                outgoing=source_out,
                weight=weight,
            )
        else:
            weighted_degree = source_degree(node, weight=weight)
        dnorm[degree_key] += weighted_degree
        dsum[degree_key] += total

    return {k: avg if dnorm[k] == 0 else avg / dnorm[k] for k, avg in dsum.items()}


def _compute_rich_club_coefficients(G):
    """Return the rich-club coefficient by degree threshold."""
    # br-r37-c1-richclub: the native kernel now does nx's exact O(|V|+|E|) sweep
    # in Rust (no Python G.edges() iteration + sort). Use it for simple undirected
    # fnx graphs; fall back to the Python port below otherwise.
    try:
        Gc = _coerce_arg_to_fnx_graph(G)
        if not Gc.is_directed() and not Gc.is_multigraph():
            return _fnx.rich_club_coefficient(Gc)
    except Exception:
        pass
    deghist = degree_histogram(G)
    total = sum(deghist)
    nks = (total - cs for cs in _itertools.accumulate(deghist) if total - cs > 1)

    # br-r37-c1-smetricdegcache: snapshot degrees once instead of
    # calling G.degree(u) per edge endpoint.
    deg = dict(G.degree())

    edge_degrees = sorted(
        (sorted((deg[u], deg[v])) for u, v in G.edges()),
        reverse=True,
    )
    ek = G.number_of_edges()
    if ek == 0:
        return {}

    k1, k2 = edge_degrees.pop()
    rc = {}
    for d, nk in enumerate(nks):
        while k1 <= d:
            if not edge_degrees:
                ek = 0
                break
            k1, k2 = edge_degrees.pop()
            ek -= 1
        rc[d] = 2 * ek / (nk * (nk - 1))
    return rc


def _rich_club_double_edge_swap(G, nswap=1, max_tries=100, seed=None):
    """NetworkX-style swap loop used for rich-club normalization."""
    import bisect

    if nswap > max_tries:
        raise NetworkXError("Number of swaps > number of tries allowed.")
    if len(G) < 4:
        raise NetworkXError("Graph has fewer than four nodes.")
    if G.number_of_edges() < 2:
        raise NetworkXError("Graph has fewer than 2 edges")

    rng = _generator_random_state(seed)

    def choice(seq):
        if hasattr(rng, "choice"):
            return rng.choice(seq)
        return seq[rng.randint(0, len(seq) - 1)]

    degree_view = G.degree
    if callable(degree_view):
        degree_items = degree_view()
    else:
        degree_items = degree_view
    keys, degrees = zip(*degree_items)
    total_degree = sum(degrees)
    cumulative = 0.0
    cdf = []
    for degree in degrees:
        cumulative += degree
        cdf.append(cumulative / total_degree)

    n = 0
    swapcount = 0
    while swapcount < nswap:
        ui = bisect.bisect_left(cdf, rng.random())
        xi = bisect.bisect_left(cdf, rng.random())
        if ui == xi:
            continue

        u = keys[ui]
        x = keys[xi]
        v = choice(list(G[u]))
        y = choice(list(G[x]))
        if v == y:
            continue

        if (x not in G[u]) and (y not in G[v]):
            G.add_edge(u, x)
            G.add_edge(v, y)
            G.remove_edge(u, v)
            G.remove_edge(x, y)
            swapcount += 1

        if n >= max_tries:
            raise NetworkXAlgorithmError(
                f"Maximum number of swap attempts ({n}) exceeded "
                f"before desired swaps achieved ({nswap})."
            )
        n += 1
    return G


def _rich_club_rc_from_adjacency(adj, nodes, idx):
    """Rich-club coefficient by degree threshold computed directly from an
    ordered-dict adjacency snapshot (no graph object). Identical formula and
    accumulation order to ``_compute_rich_club_coefficients``."""
    deg = {n: len(adj[n]) for n in nodes}
    max_deg = max(deg.values()) if deg else 0
    deghist = [0] * (max_deg + 1)
    for node in nodes:
        deghist[deg[node]] += 1
    total = sum(deghist)
    nks = (total - cs for cs in _itertools.accumulate(deghist) if total - cs > 1)
    edge_degrees = sorted(
        (
            (deg[u], deg[v]) if deg[u] <= deg[v] else (deg[v], deg[u])
            for u in nodes
            for v in adj[u]
            if idx[v] > idx[u]
        ),
        reverse=True,
    )
    ek = len(edge_degrees)
    if ek == 0:
        return {}
    k1, k2 = edge_degrees.pop()
    rc = {}
    for d, nk in enumerate(nks):
        while k1 <= d:
            if not edge_degrees:
                ek = 0
                break
            k1, k2 = edge_degrees.pop()
            ek -= 1
        rc[d] = 2 * ek / (nk * (nk - 1))
    return rc


def _rich_club_randomized_coefficients(G, Q, seed):
    """br-r37-c1-richclubswap: run nx's `double_edge_swap` loop (Q*m swaps) on a
    LOCAL ordered-dict adjacency snapshot instead of mutating the fnx graph.

    The previous normalization path copied G then did per-swap
    ``list(G[u])`` + ``x in G[u]`` + 4 ``add/remove_edge`` calls — many PyO3
    round-trips per attempt over ~Q*m attempts (~10x slower than nx). A
    snapshot in G.copy()'s adjacency order (below) makes ``rng.choice`` select
    the same neighbors, so the swap sequence — hence the randomized graph — is
    byte-identical for a given seed. Rich-club is then computed straight from
    the final adjacency. No per-swap PyO3.
    """
    import bisect

    # br-r37-c1-cdf1v: double_edge_swap's @py_random_state resolves the seed
    # before its checks (a bad seed on a 3-node graph is ValueError).
    rng = _generator_random_state(seed)
    edge_count = G.number_of_edges()
    nswap = Q * edge_count
    max_tries = Q * edge_count * 10
    if nswap > max_tries:
        raise NetworkXError("Number of swaps > number of tries allowed.")
    if len(G) < 4:
        raise NetworkXError("Graph has fewer than four nodes.")
    if edge_count < 2:
        raise NetworkXError("Graph has fewer than 2 edges")

    nodes = list(G)
    idx = {node: i for i, node in enumerate(nodes)}
    # br-r37-c1-cdf1v: networkx swaps on R = G.copy(), and copy() re-adds the
    # edges in adjacency-iteration order, so a node's neighbours are in
    # first-seen-edge order there, not G's (karate's 33 lists 22 after 20, not
    # last). seed.choice indexes that order, so the snapshot is built the way
    # copy() builds it - from G's order every seed drew another graph once a
    # choice landed on a reordered row.
    adj = {node: {} for node in nodes}
    for u in nodes:
        row = adj[u]
        for v in G[u]:
            row[v] = None
            adj[v][u] = None

    def choice(seq):
        if hasattr(rng, "choice"):
            return rng.choice(seq)
        return seq[rng.randint(0, len(seq) - 1)]

    degree_view = G.degree
    degree_items = degree_view() if callable(degree_view) else degree_view
    keys, degrees = zip(*degree_items)
    total_degree = sum(degrees)
    cumulative = 0.0
    cdf = []
    for degree in degrees:
        cumulative += degree
        cdf.append(cumulative / total_degree)

    n = 0
    swapcount = 0
    while swapcount < nswap:
        ui = bisect.bisect_left(cdf, rng.random())
        xi = bisect.bisect_left(cdf, rng.random())
        if ui == xi:
            continue
        u = keys[ui]
        x = keys[xi]
        v = choice(list(adj[u]))
        y = choice(list(adj[x]))
        if v == y:
            continue
        if (x not in adj[u]) and (y not in adj[v]):
            adj[u][x] = None
            adj[x][u] = None
            adj[v][y] = None
            adj[y][v] = None
            del adj[u][v]
            del adj[v][u]
            del adj[x][y]
            del adj[y][x]
            swapcount += 1
        if n >= max_tries:
            raise NetworkXAlgorithmError(
                f"Maximum number of swap attempts ({n}) exceeded "
                f"before desired swaps achieved ({nswap})."
            )
        n += 1
    return _rich_club_rc_from_adjacency(adj, nodes, idx)


def rich_club_coefficient(
    G, normalized=True, Q=100, seed=None, *, backend=None, **backend_kwargs
):
    """Return the rich-club coefficient of the graph."""
    _validate_backend_dispatch_keywords(
        "rich_club_coefficient", backend, backend_kwargs
    )
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if number_of_selfloops(G) > 0:
        raise Exception(
            "rich_club_coefficient is not implemented for graphs with self loops."
        )

    rc = _compute_rich_club_coefficients(G)
    if normalized:
        # br-r37-c1-richclubswap: Q*m edge swaps run on a local adjacency
        # snapshot (byte-identical randomized graph per seed) — no per-swap
        # graph mutation, ~10x faster than the old copy+mutate path.
        randomized_rc = _rich_club_randomized_coefficients(G, Q, seed)
        rc = {k: v / randomized_rc[k] for k, v in rc.items()}
    return rc


def s_metric(G, *, backend=None, **backend_kwargs):
    """Return the s-metric of the graph."""
    _validate_backend_dispatch_keywords("s_metric", backend, backend_kwargs)
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-yxmdc: route to the native integer-CSR Rust kernel
    # ``_fnx.s_metric`` — sums deg(u)*deg(v) over each undirected edge with NO
    # Python edge iteration and NO String-keyed lookups, ~11x FASTER than nx's
    # pure-Python loop. The kernel now uses nx's self-loop-aware degree
    # (degree_by_index) + a v>=u each-edge-once sum, so self-loops are correct;
    # only directed / multigraph (different degree+edge semantics) keep the
    # Python loop below.
    if not G.is_directed() and not G.is_multigraph():
        try:
            return _fnx.s_metric(G)
        except Exception:
            pass
    # br-r37-c1-smetricdegcache: snapshot degrees once into a plain
    # dict; the previous per-edge ``degree_of(u)``/``degree_of(v)``
    # calls were ~2× as many PyO3 round-trips as edges, dominating
    # wall time on ~1k-edge graphs.  dict(G.degree()) is a single
    # native call (~0.05ms for 200 nodes).
    deg = dict(G.degree())
    return float(sum(deg[u] * deg[v] for (u, v) in G.edges()))

# Algorithm functions — graph metrics (expansion, conductance, volume)
from franken_networkx._fnx import (
    volume,
    boundary_expansion,
    conductance,
    edge_expansion as _raw_edge_expansion,
    node_expansion as _raw_node_expansion,
    mixing_expansion,
    non_edges as _raw_non_edges,
    average_node_connectivity as _raw_average_node_connectivity,
    is_k_edge_connected as _raw_is_k_edge_connected,
    all_pairs_dijkstra as _raw_all_pairs_dijkstra,
    # br-r37-c1-ccr8k: number_of_spanning_arborescences removed from
    # fnx top level (not in nx anywhere). _fnx Rust binding still has
    # it; callers can reach it via franken_networkx._fnx if needed.
    global_node_connectivity as _raw_global_node_connectivity,
)




def is_k_edge_connected(G, k, *, backend=None, **backend_kwargs):
    """Return True if *G* is k-edge-connected.

    br-ikeck0: nx.is_k_edge_connected raises
    ``ValueError('k must be positive, not {k}')`` for k<1. fnx's
    Rust binding accepted k=0 and returned True (vacuously). Match
    nx's validation.
    """
    _validate_backend_dispatch_keywords("is_k_edge_connected", backend, backend_kwargs)
    G = _coerce_arg_to_fnx_graph(G)
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if k < 1:
        raise ValueError(f"k must be positive, not {k}")
    # br-r37-c1-6hvhl: the native ``_raw_is_k_edge_connected`` computed a full
    # edge_connectivity max-flow even for k <= 2, ~10-19x slower than nx, which
    # uses smart early-exits: k==1 is plain connectivity, k==2 is connectivity
    # with no bridge, and only k>=3 needs the flow-based edge_connectivity.
    # Reproduce nx's exact algorithm (byte-identical bool) over fnx's fast
    # native is_connected / has_bridges / edge_connectivity (k<=2 becomes
    # 50-100x FASTER than nx; k>=3 stays parity-or-faster). This was already the
    # path for non-int k; route every k through it.
    if G.number_of_nodes() < k + 1:
        return False
    if any(degree < k for _, degree in G.degree()):
        return False
    if k == 1:
        return is_connected(G)
    if k == 2:
        return is_connected(G) and not has_bridges(G)
    return edge_connectivity(G) >= k


def average_node_connectivity(G, flow_func=None, *, backend=None, **backend_kwargs):
    """Return the average node connectivity of the graph.

    Parameters
    ----------
    G : graph
        An undirected or directed graph.
    flow_func : function, optional
        A function for computing the maximum flow between a pair of nodes.

    Returns
    -------
    float or int
        Average local node connectivity over distinct pairs. Graphs with
        fewer than two nodes return the integer zero.
    """
    _validate_backend_dispatch_keywords(
        "average_node_connectivity", backend, backend_kwargs
    )
    _validate_flow_func_selector(flow_func)
    if (
        flow_func is not None
        or type(G) not in _CONCRETE_FNX_GRAPH_TYPES
        or _connectivity_uses_live_python_rows(G)
    ):
        # Reduce the same captured pair stream the solver actually computed.
        # Materializing an all-pairs dictionary and then iterating G again
        # loses this boundary if a callback adds or removes original nodes.
        total = count = 0
        for _, _, value in _node_connectivity_pair_values(G, flow_func=flow_func):
            total += value
            count += 1
        return total / count if count else 0
    # The scalar solver counts ordered pairs for digraphs and unordered
    # pairs for graphs. Only the empty pair stream returns an integer.
    return 0 if len(G) < 2 else _raw_average_node_connectivity(G)


def all_pairs_dijkstra(G, cutoff=None, weight="weight"):
    """_Iterator of ``(source, (distances, paths))`` pairs via Dijkstra.

    For every node ``source`` in ``G``, yields the same ``(distances, paths)``
    dicts as ``single_source_dijkstra(G, source, cutoff=cutoff, weight=weight)``.
    Mirrors ``networkx.all_pairs_dijkstra``.
    """
    # Single-source routing already preserves exact weight domains, cutoff,
    # tie order and private rows. Re-evaluate it for each consumed source so
    # a partial iterator never constructs all paths or freezes later weights.
    for node in G:
        yield node, single_source_dijkstra(G, node, cutoff=cutoff, weight=weight)

# Algorithm functions — strongly connected components
from franken_networkx._fnx import (
    strongly_connected_components as _raw_strongly_connected_components,
    number_strongly_connected_components as _raw_number_strongly_connected_components,
    is_strongly_connected as _raw_is_strongly_connected,
)


def number_strongly_connected_components(G):
    """Number of strongly connected components in directed graph ``G``."""
    # Reversal preserves the SCC partition, but not component emission order.
    # Only this scalar consumer may use the concrete root without a copy.
    root = _reverse_view_root(G)
    if root is not None and not _connectivity_uses_live_python_rows(root):
        G = root
    if _connectivity_uses_live_python_rows(G):
        if not G.is_directed():
            raise NetworkXNotImplemented("not implemented for undirected type")
        return sum(1 for _ in _component_query_iterator(G, strong=True))
    # br-r37-c1-eghxq: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    try:
        return _raw_number_strongly_connected_components(G)
    except NetworkXNotImplemented as exc:
        # br-r37-c1-4elbw: align Rust binding's custom message with
        # nx's standard '@not_implemented_for' format.
        if "not defined for undirected" in str(exc):
            raise NetworkXNotImplemented(
                "not implemented for undirected type"
            ) from exc
        raise


def is_strongly_connected(G):
    """Return True if the directed graph ``G`` is strongly connected.

    br-isokw: parameter name ``G`` matches nx; the Rust binding exposed
    it as lowercase ``g`` so ``is_strongly_connected(G=digraph)``
    kwarg-style drop-in calls broke.
    """
    # Strong connectivity is invariant under reversing every edge.
    root = _reverse_view_root(G)
    if root is not None and not _connectivity_uses_live_python_rows(root):
        G = root
    if _connectivity_uses_live_python_rows(G):
        return _distance_query_is_connected(G, strong=True)
    # br-r37-c1-eghxq: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    try:
        return _raw_is_strongly_connected(G)
    except NetworkXNotImplemented as exc:
        # br-r37-c1-yf4tf: the Rust binding raises a custom message
        # ('is_strongly_connected is not defined for undirected graphs.
        # Use is_connected instead.'). nx's @not_implemented_for
        # decorator uses the standard 'not implemented for <type> type'
        # format. Translate so drop-in code matching the message text
        # works on both libraries.
        if "not defined for undirected" in str(exc):
            raise NetworkXNotImplemented(
                "not implemented for undirected type"
            ) from exc
        raise


def _strong_component_sets(G, *, cache_neighbors=False):
    """Iterative low-link search preserving component and member-set order."""
    if cache_neighbors:
        yield from _strong_component_sets_with_cached_neighbors(G)
        return
    adjacency = G._adj
    discovery = {}
    low = {}
    pending = []
    on_stack = set()
    for root in G:
        if root in discovery:
            continue
        discovery[root] = low[root] = len(discovery)
        on_stack.add(root)
        frames = [(root, iter(adjacency[root]))]
        while frames:
            node, neighbors = frames[-1]
            try:
                neighbor = next(neighbors)
            except StopIteration:
                frames.pop()
                if low[node] == discovery[node]:
                    # Set insertion order is observable when node hashes
                    # collide. The reference inserts the component root
                    # first, then its other members in reverse DFS completion
                    # order. Popping a discovery stack gives a different order
                    # on branched searches and can change simple_cycles' pivot.
                    component = {node}
                    on_stack.remove(node)
                    while pending and discovery[pending[-1]] > discovery[node]:
                        member = pending.pop()
                        on_stack.remove(member)
                        component.add(member)
                    yield component
                else:
                    # Only completed nodes awaiting an ancestor's component
                    # belong here. DFS frames retain the unfinished nodes;
                    # neither stack depends on a set already handed to users.
                    pending.append(node)
                if frames:
                    parent = frames[-1][0]
                    low[parent] = min(low[parent], low[node])
                continue
            if neighbor not in discovery:
                discovery[neighbor] = low[neighbor] = len(discovery)
                on_stack.add(neighbor)
                frames.append((neighbor, iter(adjacency[neighbor])))
            elif neighbor in on_stack:
                low[node] = min(low[node], discovery[neighbor])


def _strong_component_sets_with_cached_neighbors(G):
    """Scalar-query DFS with the reference's two distinct row-read phases.

    Initial iterators determine DFS discovery. Low links read the current row
    again when a node finishes, so providers can change topology or raise at
    that boundary. The streaming traversal deliberately keeps its own lazy
    frontier instead of preparing rows for unrequested components.
    """
    discovery = {}
    low = {}
    completed = set()
    pending = []
    index = 0
    neighbors = {node: iter(G._adj[node]) for node in G}
    for root in G:
        if root in completed:
            continue
        stack = [root]
        while stack:
            node = stack[-1]
            if node not in discovery:
                index += 1
                discovery[node] = index
            for neighbor in neighbors[node]:
                if neighbor not in discovery:
                    stack.append(neighbor)
                    break
            else:
                low[node] = discovery[node]
                for neighbor in G._adj[node]:
                    if neighbor not in completed:
                        if discovery[neighbor] > discovery[node]:
                            low[node] = min(low[node], low[neighbor])
                        else:
                            low[node] = min(low[node], discovery[neighbor])
                stack.pop()
                if low[node] == discovery[node]:
                    component = {node}
                    while pending and discovery[pending[-1]] > discovery[node]:
                        component.add(pending.pop())
                    completed.update(component)
                    yield component
                else:
                    pending.append(node)


from franken_networkx._fnx import (
    cgse as _cgse_mod,
    strongly_connected_components as _eager_strongly_connected_components,
)

_cgse_armed = _cgse_mod.witness_collection_enabled


def _armed_scc(G):
    # Deferred eager instrumented kernel (see _armed_cc in s09).
    yield from _eager_strongly_connected_components(G)


def strongly_connected_components(G):
    """Yield strongly connected node sets as ordered DFS completes them."""
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    if _cgse_armed():
        # Collection mode runs the instrumented kernel; _armed_scc defers it to
        # first advance so laziness and generator type match the unarmed path.
        return _armed_scc(G)
    return _strong_component_sets(G)


# Algorithm functions — weakly connected components
from franken_networkx._fnx import (
    weakly_connected_components as _raw_weakly_connected_components,
    number_weakly_connected_components as _raw_number_weakly_connected_components,
    is_weakly_connected as _raw_is_weakly_connected,
)


def number_weakly_connected_components(G):
    """Number of weakly connected components in directed graph ``G``."""
    # Weak connectivity ignores edge orientation; component order does not.
    root = _reverse_view_root(G)
    if root is not None and not _connectivity_uses_live_python_rows(root):
        G = root
    if _connectivity_uses_live_python_rows(G):
        if not G.is_directed():
            raise NetworkXNotImplemented("not implemented for undirected type")
        return sum(1 for _ in _component_query_iterator(G, weak=True))
    # br-r37-c1-eghxq: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    try:
        return _raw_number_weakly_connected_components(G)
    except NetworkXNotImplemented as exc:
        # br-r37-c1-1ewpw: align Rust binding's custom message with
        # nx's standard '@not_implemented_for' format.
        if "not defined for undirected" in str(exc):
            raise NetworkXNotImplemented(
                "not implemented for undirected type"
            ) from exc
        raise


def is_weakly_connected(G):
    """Return True if the directed graph ``G`` is weakly connected."""
    root = _reverse_view_root(G)
    if root is not None and not _connectivity_uses_live_python_rows(root):
        G = root
    if _connectivity_uses_live_python_rows(G):
        return _distance_query_is_connected(G, strong=False, weak=True)
    # br-r37-c1-eghxq: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    try:
        return _raw_is_weakly_connected(G)
    except NetworkXNotImplemented as exc:
        # br-r37-c1-yf4tf: align Rust binding's custom message with
        # nx's standard '@not_implemented_for' format.
        if "not defined for undirected" in str(exc):
            raise NetworkXNotImplemented(
                "not implemented for undirected type"
            ) from exc
        raise


def weakly_connected_components(G):
    """Yield weak components, traversing live successor and predecessor rows."""
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    return _connected_component_sets(G, weak=True)

# Algorithm functions — link prediction
from franken_networkx._fnx import (
    common_neighbors as _raw_common_neighbors,
    jaccard_coefficient as _raw_jaccard_coefficient,
    adamic_adar_index as _raw_adamic_adar_index,
    preferential_attachment as _raw_preferential_attachment,
    resource_allocation_index as _raw_resource_allocation_index,
    link_pred_common_neighbor_degrees as _raw_link_pred_common_neighbor_degrees,
    link_pred_jaccard_counts as _raw_link_pred_jaccard_counts,
)


def _jaccard_native_scores(G, materialized):
    # br-r37-c1-lpjaccard (cc): native (common_count, union_size) + Python int-division
    # -> exact parity, no eager set(G[u])|set(G[v]) materialization. union==0 -> int 0.
    return _link_prediction_native_scores(G, materialized, "jaccard_coefficient")


def _ra_native_scores(G, materialized):
    # br-r37-c1-lpdegnative (cc): native common-neighbor degrees (index-native, in
    # nx's G[u] order) + Python sum(1/d) -> float parity GUARANTEED (Python does every
    # float op), avoiding the eager list(G.neighbors(u)) materialization. Lazy: the
    # native call fires on first iteration, matching nx's generator semantics.
    return _link_prediction_native_scores(G, materialized, "resource_allocation_index")


def _aa_native_scores(G, materialized):
    return _link_prediction_native_scores(G, materialized, "adamic_adar_index")


def _pa_native_scores(G, materialized):
    """Explicit-ebunch scorer for ``preferential_attachment``.

    br-r37-c1-z00k8: this is the sibling the other three link-prediction
    metrics already had. `jaccard_coefficient`, `adamic_adar_index` and
    `resource_allocation_index` each short-circuit an explicit ebunch into a
    dedicated scorer; `preferential_attachment` alone fell through to the
    generic `_link_prediction_compute`, and measured `0.8635x` against live
    NetworkX while `jaccard_coefficient` — same graph, same 300 pairs, same
    validator — measured `3.2523x`.

    Stage attribution put the residual here rather than in ebunch validation
    (`+7.81us`) or the degree batch (a `1.6191x` win): `73.98us` of the deficit
    sat in the generic path's machinery. That machinery is real work this
    metric never needed — three neighbour caches, a four-way metric dispatch,
    and two closure frames per pair (`predict` -> `deg` -> `dict.get` plus a
    `None` test) — when the score is just the product of two endpoint degrees.

    Parity notes:
      * Generator, not a function returning a list, so the degree batch fires
        on first iteration exactly as the generic path's did. NetworkX's
        `_apply_prediction` also returns a generator, and the eager
        `NodeNotFound` / `NetworkXNotImplemented` raises already happened in
        `_link_prediction_validate_ebunch` (br-r37-c1-scceager).
      * Degrees are Python ints, so `deg(u) * deg(v)` is an int, matching
        NetworkX. No float ever enters.
      * The whole-graph-vs-endpoint-subset choice is carried over verbatim
        from the generic path: an ebunch at least as large as the node set
        touches enough nodes that one `G.degree()` snapshot beats an nbunch
        query (br-r37-c1-pa-degbatch), and a smaller one must not materialise
        degrees it will never read (br-r37-c1-pa-endpointbatch).
    """
    return _link_prediction_native_scores(G, materialized, "preferential_attachment")


def _native_graph_class_readers_unchanged(G, graph_type, readers):
    """Check native reader identities without consulting the graph instance."""
    if type(G) is not graph_type:
        return False
    namespace = vars(graph_type)
    return all(namespace.get(name) is reader for name, reader in readers.items())


def _link_prediction_native_scores(G, pairs, metric):
    """Reuse native batches only while the caller's graph stays unchanged.

    The public result is a live iterator: callers may change the topology,
    replace an accessor, or edit their pair list between scores. Native rows
    are a cache keyed by topology and endpoint values, not a frozen result.
    Only builtin containers and primitive endpoint/neighbor labels can be
    inspected ahead of the current pair without running a caller's iterator
    or hash callback. Admission touches only the queried adjacency rows.
    """
    import math

    # Resolve the shared implementation before returning the iterator; its
    # lazy module load is independent of the graph reads at each next().
    has_native_access = _adc_has_native_graph_access
    raw_neighbors = _GRAPH_NEIGHBORS
    token = None
    rows = {}
    plain_keys = (str, int, bool)

    def predict(position, u, v):
        nonlocal token, rows
        if (
            type(pairs) not in (list, tuple)
            or type(u) not in plain_keys or type(v) not in plain_keys
            or not _native_graph_class_readers_unchanged(
                G, Graph, _LINK_PREDICTION_NATIVE_READERS
            )
            or not has_native_access(G)
            or "is_directed" in G.__dict__
        ):
            return _link_prediction_score(G, u, v, metric)
        current = (G.nodes_seq, G.edges_seq)
        if current != token or (u, v) not in rows:
            token = current
            rows = {}
            # The raw reader returns display objects without hashing them or
            # constructing attribute dictionaries. Inspect only endpoints'
            # rows: a five-pair query must not scan unrelated graph nodes.
            # Keep native work bounded by demand too: a consumer may request
            # one score and close, or change the graph before every score.
            # Rebuilding the entire pair list then makes a live traversal
            # quadratic. The position follows the actual builtin iterator,
            # including list insertions/removals between yielded scores.
            if not G._native_has_adj_py_keys():
                batch = []
                safe_rows = {}
                for pair in pairs[position:position + 256]:
                    if type(pair) not in (list, tuple) or len(pair) != 2:
                        continue
                    a, b = pair
                    if type(a) not in plain_keys or type(b) not in plain_keys:
                        continue
                    if metric == "preferential_attachment":
                        # This metric reads only endpoint degrees. Inspecting
                        # their neighbors would turn a hub query into a walk.
                        if a in G and b in G:
                            batch.append((a, b))
                        continue
                    for endpoint in (a, b):
                        if endpoint not in safe_rows:
                            try:
                                neighbors = raw_neighbors(G, endpoint)
                            except NodeNotFound:
                                safe_rows[endpoint] = False
                            else:
                                safe_rows[endpoint] = all(
                                    type(node) in plain_keys for node in neighbors
                                )
                    if safe_rows[a] and safe_rows[b]:
                        batch.append((a, b))
                    else:
                        # Reuse the admission decision while still computing
                        # every mixed-label score from the live public rows.
                        rows[a, b] = None
                if batch:
                    if metric == "jaccard_coefficient":
                        values = _raw_link_pred_jaccard_counts(G, batch)
                    elif metric == "preferential_attachment":
                        values = _raw_preferential_attachment(G, batch)
                    else:
                        values = _raw_link_pred_common_neighbor_degrees(G, batch)
                    rows.update((pair, value[2:]) for pair, value in zip(batch, values))
        value = rows.get((u, v))
        if value is None:
            # The caller can replace a pair or remove one of its endpoints
            # after eager validation. Let the normal reader raise at this
            # score, without validating unrelated future pairs again.
            return _link_prediction_score(G, u, v, metric)
        if metric == "jaccard_coefficient":
            common, union = value
            return common / union if union else 0
        if metric == "preferential_attachment":
            return int(value[0])
        if metric == "adamic_adar_index":
            return sum(1 / math.log(degree) for degree in value[0])
        return sum(1 / degree for degree in value[0])

    # enumerate captures iter(pairs) now, like the reference's generator
    # expression. It records consumption, not a snapshot of the caller's list.
    return (
        (u, v, predict(position, u, v))
        for position, (u, v) in enumerate(pairs)
    )


def _link_prediction_validate_ebunch(G, ebunch):
    """Validate ebunch for link-prediction per nx contract (br-7f0fn).

    nx raises NodeNotFound if any endpoint in the ebunch is missing from
    G. fnx's native implementations silently return 0.0 scores. Also
    reject MultiGraph inputs with NetworkXNotImplemented to match nx.

    Validation consumes the supplied iterable once, then scoring iterates
    that same object. In particular, a one-shot iterator stays exhausted;
    copying it would change both its result and its observable read order.
    """
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    # br-r37-c1-scceager: nx's link-prediction functions are also
    # @not_implemented_for('directed') and raise EAGERLY on the call. The fnx
    # generator path deferred this to first iteration. Check here (this helper
    # runs eagerly before _link_prediction_lazy_delegate returns its generator).
    # multigraph is checked first so a MultiDiGraph reports 'multigraph', as nx.
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    return _link_prediction_validate_pairs(G, ebunch)


def _link_prediction_validate_pairs(G, ebunch):
    """Keep pair validation eager and preserve the supplied iterable."""
    if ebunch is not None:
        for u, v in ebunch:
            if u not in G:
                raise NodeNotFound(f"Node {u} not in G.")
            if v not in G:
                raise NodeNotFound(f"Node {v} not in G.")
    return ebunch


def _link_prediction_lazy_delegate(name, G, materialized):
    """br-r37-c1-8e60l: defer the fnx_to_nx graph conversion in
    in-process delegation until the user begins iterating the
    returned generator. Profiling on BA200 showed the eager-conversion
    variant was 1000+x slower than nx on the call alone (3.5 ms vs
    3 µs to construct nx's generator); deferring matches nx's
    O(1)-construction contract.
    """
    def _gen():
        from franken_networkx.backend import _fnx_to_nx
        H = _fnx_to_nx(G)
        fn = getattr(_nx.algorithms.link_prediction, name)
        try:
            if materialized is None:
                yield from fn(H, backend="networkx")
            else:
                yield from fn(H, ebunch=materialized, backend="networkx")
        except Exception as exc:
            _raise_translated_networkx_exception(exc)
    return _gen()


def _link_prediction_compute(G, materialized, metric):
    """Read the caller's graph when each score is requested."""
    pairs = non_edges(G) if materialized is None else materialized
    return ((u, v, _link_prediction_score(G, u, v, metric)) for u, v in pairs)


def _link_prediction_score(G, u, v, metric):
    """Evaluate one score without retaining adjacency or degree snapshots."""
    if metric == "preferential_attachment":
        return G.degree(u) * G.degree(v)
    if metric == "jaccard_coefficient":
        union_size = len(set(G[u]) | set(G[v]))
        if union_size == 0:
            return 0
        return len(common_neighbors(G, u, v)) / union_size
    if metric == "adamic_adar_index":
        import math

        return sum(1 / math.log(G.degree(node)) for node in common_neighbors(G, u, v))
    return sum(1 / G.degree(node) for node in common_neighbors(G, u, v))


def jaccard_coefficient(G, ebunch=None):
    """Compute the Jaccard coefficient of all node pairs in ebunch.

    Matches nx: raises NodeNotFound on missing endpoints and
    NetworkXNotImplemented on MultiGraph inputs (br-7f0fn). br-r37-c1-lpconv:
    computed directly on the fnx graph (no fnx->nx conversion) in nx's exact
    non_edges order.
    """
    materialized = _link_prediction_validate_ebunch(G, ebunch)
    # br-r37-c1-lpjaccard (cc): explicit ebunch on a simple Graph -> native counts.
    if materialized is not None and type(G) is Graph:
        return _jaccard_native_scores(G, materialized)
    return _link_prediction_compute(G, materialized, "jaccard_coefficient")


def adamic_adar_index(G, ebunch=None):
    """Compute the Adamic-Adar index of all node pairs in ebunch.

    br-r37-c1-lpconv: computed directly on the fnx graph (no fnx->nx
    conversion); pair order matches nx's non_edges iteration order and
    zero-score values are int 0.
    """
    materialized = _link_prediction_validate_ebunch(G, ebunch)
    # br-r37-c1-lpdegnative (cc): explicit ebunch on a simple Graph -> native
    # common-neighbor degrees + Python sum (float parity guaranteed). Default ebunch
    # keeps the Python non_edges path (delicate pop/set-diff order).
    if materialized is not None and type(G) is Graph:
        return _aa_native_scores(G, materialized)
    return _link_prediction_compute(G, materialized, "adamic_adar_index")


def preferential_attachment(G, ebunch=None):
    """Compute the preferential-attachment score of all node pairs in ebunch.

    br-r37-c1-lpconv: ``deg(u) * deg(v)`` computed directly on the fnx graph
    (no fnx->nx conversion); returns (u, v, int_score) in nx's non_edges order.
    """
    materialized = _link_prediction_validate_ebunch(G, ebunch)
    # br-r37-c1-z00k8: explicit ebunch on a simple Graph -> dedicated endpoint-degree
    # scorer, the sibling jaccard/adamic_adar/resource_allocation already had. The
    # default (None) ebunch keeps the Python non_edges path (delicate pop/set-diff
    # order). Subclasses keep the generic path so any overridden accessor still runs.
    if materialized is not None and type(G) is Graph:
        return _pa_native_scores(G, materialized)
    return _link_prediction_compute(G, materialized, "preferential_attachment")


def resource_allocation_index(G, ebunch=None):
    """Compute the resource-allocation index of all node pairs in ebunch.

    br-r37-c1-lpconv: computed directly on the fnx graph (no fnx->nx
    conversion); pair order matches nx's non_edges iteration order and
    zero-score values are int 0.
    """
    materialized = _link_prediction_validate_ebunch(G, ebunch)
    # br-r37-c1-lpdegnative (cc): explicit ebunch on a simple Graph -> native path.
    if materialized is not None and type(G) is Graph:
        return _ra_native_scores(G, materialized)
    return _link_prediction_compute(G, materialized, "resource_allocation_index")

# Algorithm functions — DAG
from franken_networkx._fnx import (
    ancestors as _raw_ancestors,
    dag_longest_path as _raw_dag_longest_path,
    dag_longest_path_length as _raw_dag_longest_path_length,
    descendants as _raw_descendants,
    is_directed_acyclic_graph as _raw_is_directed_acyclic_graph,
    lexicographic_topological_sort as _raw_lexicographic_topological_sort,
    topological_generations_state as _raw_topological_generations_state,
    networkx_maximum_branching_plan as _raw_networkx_maximum_branching_plan,
    networkx_max_weight_matching_mate as _raw_networkx_max_weight_matching_mate,
)


def is_directed_acyclic_graph(G):
    """Return whether the caller's directed graph has an acyclic ordering."""
    if _topological_generations_can_snapshot(G):
        return _raw_is_directed_acyclic_graph(G)
    root = _dag_reverse_view_native_root(G)
    if root is not None:
        return _raw_is_directed_acyclic_graph(root)
    directed = G.is_directed()
    if not directed:
        return directed
    try:
        for _ in topological_sort(G):
            pass
    except NetworkXUnfeasible:
        return False
    return True
























# flow_matrix_row was an fnx-only public alias for the deeply-nested
# nx.algorithms.centrality.flow_matrix.flow_matrix_row helper. Removed
# in br-r37-c1-qy2r4 because nx top-level doesn't expose it; callers
# can use the nx-qualified path directly.










# pseudo_peripheral_node was an fnx-only public alias for the deeply
# nested nx.utils.rcm.pseudo_peripheral_node helper. Removed in
# br-r37-c1-qy2r4 because nx top-level doesn't expose it.


# edges_equal/graphs_equal/nodes_equal: nx exposes these only under
# nx.utils.X; fnx.utils.X still works via the auto-bound submodule
# fallback. The top-level fnx forms were removed in br-r37-c1-j57zz to
# mirror nx's namespacing.


# make_list_of_ints / powerlaw_sequence / zipf_rv / cumulative_distribution
# live only at nx.utils.X; removed from fnx top-level in br-r37-c1-qy2r4
# to mirror nx namespacing. fnx.utils.X still works via the auto-bound
# submodule fallback.






# br-r37-c1-bw-removed: ``branching_weight`` and ``minimal_branching``
# live only at ``nx.algorithms.tree.branchings.X`` in nx; nx top-level
# raises AttributeError.  fnx had top-level pure-delegate Python
# wrappers that masked the contract.  Available exclusively at
# ``fnx.algorithms.tree.branchings.X`` (which IS nx's submodule).
# Module ``__getattr__`` traps top-level access.














# The 11 subgraph_view filter constructors (hide_X / show_X / no_filter)
# live only at nx.classes.filters.X; nx top-level raises AttributeError.
# Removed from fnx top-level in br-r37-c1-32nso for drop-in parity. They
# remain accessible via fnx.classes.filters.X through the auto-bound
# submodule fallback.
#
# Use a private alias so subgraph_view can reference nx's ``no_filter``
# as its parameter default (preserving inspect.signature parity per
# br-r37-c1-svfilter) without leaking ``no_filter`` at fnx top level.
# Local import — the module-level ``_nx`` alias is bound far later.
from networkx.classes.filters import no_filter as _subgraph_view_no_filter_default  # noqa: E402


# br-r37-c1-4asgt: Heap classes (networkx.utils.heaps) live at
# nx.utils.X / nx.utils.heaps.X but not at nx top level. Imported
# privately so internal code (stoer_wagner default heap=, etc.)
# still works; the public surface remains fnx.utils.X.
from networkx.utils.heaps import (  # noqa: E402
    BinaryHeap as _BinaryHeap,
    MinHeap as _MinHeap,
    PairingHeap as _PairingHeap,
)


# ``frozen`` is the no-op raiser nx uses internally on frozen-graph
# mutators (nx.classes.function.frozen). nx doesn't re-export it at
# top level; removed from fnx top-level in br-r37-c1-qy2r4 to match.


# Greedy coloring strategies live at nx.coloring.X / nx.algorithms.coloring.X;
# nx top-level does not re-export them. The 8 strategy_X top-level wrappers
# were removed in br-r37-c1-xc6c2 for drop-in parity. They remain reachable
# via fnx.coloring.X / fnx.algorithms.coloring.X through the auto-bound
# submodule fallback (greedy_color still accepts the canonical string names
# as the ``strategy=`` kwarg).






def _ancestors_descendants_missing_node_msg(G, source):
    kind = "digraph" if G.is_directed() else "graph"
    return f"The node {source} is not in the {kind}."


def _reachable_nodes(G, source, *, reverse):
    if not _is_plain_immutable_label(source):
        return {child for _, child in _py_bfs_edges(G, source, reverse=reverse)}

    root = _dag_reverse_view_native_root(G)
    if root is not None:
        G, reverse = root, not reverse

    cls = type(G)
    if (
        type(cls) is not type
        or cls not in _CONCRETE_FNX_GRAPH_TYPES
        or not _native_graph_class_readers_unchanged(G, cls, _REACHABILITY_NATIVE_READERS[cls])
        or not _adc_has_native_graph_access(G)
        or "is_directed" in vars(G)
    ):
        # NetworkX asks for each row only when its owner is discovered.
        # Copying a view can touch disconnected components, and a copy
        # cannot represent a caller's replacement neighbors/predecessors.
        return {child for _, child in _py_bfs_edges(G, source, reverse=reverse)}

    if source not in G:
        raise NetworkXError(_ancestors_descendants_missing_node_msg(G, source))
    if cls is MultiGraph:
        # The component kernel visits each neighboring node once regardless
        # of how many parallel edges connect it to the current node.
        return set(_raw_node_connected_component(G, source)[1:])
    return _raw_ancestors(G, source) if reverse else _raw_descendants(G, source)


def ancestors(G, source):
    """Return the set of nodes with a path to source, excluding source."""
    return _reachable_nodes(G, source, reverse=True)


def descendants(G, source):
    """Return the set of nodes reachable from source, excluding source."""
    return _reachable_nodes(G, source, reverse=False)


def topological_sort(G):
    """Yield nodes in topological order.

    networkx's definition: the nodes of ``topological_generations(G)`` in
    order, so its tie-break order, its acyclic prefix before
    ``NetworkXUnfeasible`` on a cyclic graph, and its ``RuntimeError`` when
    the caller mutates ``G`` mid-iteration all carry over (nro4w.11).
    """
    for generation in topological_generations(G):
        yield from generation


def _topological_generations_can_snapshot(G):
    """Keep native generations only while their public readers are passive."""
    graph_type = type(G)
    if graph_type is not DiGraph and graph_type is not MultiDiGraph:
        return False
    readers = _DAG_TOPOLOGY_NATIVE_READERS[graph_type]
    namespace = vars(graph_type)
    if any(namespace.get(name) is not reader for name, reader in readers.items()):
        return False
    if _has_networkx_private_storage(G):
        return False
    storage = vars(G)
    if any(name in storage for name in (
        "__iter__", "__len__", "__contains__", "__getitem__",
        "__getattribute__", "is_directed", "is_multigraph", "neighbors",
        "successors", "predecessors", "get_edge_data", "nbunch_iter",
        "nodes_seq", "_fnx_revision", "_native_node_keys",
        "_native_has_succ_py_keys", "_native_has_pred_py_keys",
    )):
        return False
    for name in ("in_degree", "nodes", "adj", "succ", "pred"):
        if name in storage and (
            f"_fnx_view_{name}_assigned" in storage
            or storage[name] is not storage.get(f"_fnx_view_{name}")
        ):
            return False
    # Node hashes may mutate later degree or successor rows. Admission must
    # inspect the native labels without running those callbacks itself.
    return (
        _view_root_node_keys_are_stable(G, G.nodes_seq)
        and not G._native_has_succ_py_keys()
    )


def _dag_reverse_view_native_root(G):
    """Keep a canonical passive reverse view on its root's cycle kernel."""
    view_type = type(G)
    if view_type is not _ReverseDirectedView and view_type is not _ReverseMultiDirectedView:
        return None
    for cls, readers in _DAG_REVERSE_VIEW_NATIVE_READERS.items():
        namespace = vars(cls)
        if any(namespace.get(name) is not reader for name, reader in readers.items()):
            return None
    storage = vars(G)
    # Cached/assigned public readers and noncanonical view state need the
    # caller's live protocol. A fresh canonical reverse view has these six.
    allowed = {
        "_graph", _GRAPH_ATTR_OVERRIDE, "frozen",
        _PRIVATE_ADJ_OVERRIDE, _PRIVATE_SUCC_OVERRIDE, _PRIVATE_PRED_OVERRIDE,
    }
    if len(storage) != len(allowed) or any(
        type(name) is not str or name not in allowed for name in storage
    ):
        return None
    root = storage["_graph"]
    if not _topological_generations_can_snapshot(root) or root._native_has_pred_py_keys():
        return None
    row_type = (
        _ReverseMultiAdjacencyView
        if view_type is _ReverseMultiDirectedView
        else _ReverseGraphAdjacencyView
    )
    for key, reverse in (
        (_PRIVATE_ADJ_OVERRIDE, False),
        (_PRIVATE_SUCC_OVERRIDE, False),
        (_PRIVATE_PRED_OVERRIDE, True),
    ):
        row = storage[key]
        if type(row) is not row_type:
            return None
        row_state = vars(row)
        if (
            len(row_state) != 2
            or row_state.get("_view") is not G
            or row_state.get("_reverse") is not reverse
        ):
            return None
    return root


def topological_generations(G):
    """Yield the generations of ``G`` in topological order, as networkx does.

    networkx processes generation k on the LIVE graph just before yielding
    it: a node removed by then raises ``RuntimeError``, an edge added to a
    new child raises ``RuntimeError``, and nodes whose in-degree never
    reaches zero (a cycle, or an edge added among unprocessed nodes) raise
    ``NetworkXUnfeasible`` after the last generation. On fnx's own DiGraph
    and MultiDiGraph with passive readers, the generations come from the
    native kernel; if the graph's revision or readers change when networkx
    would process generation k, networkx's loop continues on the live graph
    from the native kernel's in-degree state at that boundary (nro4w.11).
    Other directed graphs run networkx's loop as written.
    """
    if _topological_generations_can_snapshot(G):
        yield from _topological_generations_native(G)
    else:
        yield from _topological_generations_as_networkx(G)


def _topological_generations_native(G):
    # The reference captures graph kind before reading either degree pass.
    # A later replacement of is_multigraph must not change edge accounting.
    multigraph = type(G) is MultiDiGraph
    generations, leftover, state = _raw_topological_generations_state(G)
    revision = G._fnx_revision
    start = revision()
    for k, generation in enumerate(generations):
        if not _topological_generations_can_snapshot(G) or revision() != start:
            yield from _topological_generations_live(
                G, generation, state.indegree_map(k), multigraph
            )
            return
        yield generation
    if leftover:
        raise NetworkXUnfeasible(
            "Graph contains a cycle or graph changed during iteration"
        )


def _topological_generations_as_networkx(G):
    if not G.is_directed():
        raise NetworkXError("Topological sort not defined on undirected graphs.")
    multigraph = G.is_multigraph()
    indegree_map = {v: d for v, d in G.in_degree() if d > 0}
    zero_indegree = [v for v, d in G.in_degree() if d == 0]
    yield from _topological_generations_live(
        G, zero_indegree, indegree_map, multigraph
    )


def _topological_generations_live(G, zero_indegree, indegree_map, multigraph):
    """networkx's generation loop from a given state, on the live graph."""
    while zero_indegree:
        this_generation = zero_indegree
        zero_indegree = []
        for node in this_generation:
            if node not in G:
                raise RuntimeError("Graph changed during iteration")
            for child in G.neighbors(node):
                try:
                    indegree_map[child] -= len(G[node][child]) if multigraph else 1
                except KeyError as err:
                    raise RuntimeError("Graph changed during iteration") from err
                if indegree_map[child] == 0:
                    zero_indegree.append(child)
                    del indegree_map[child]
        yield this_generation
    if indegree_map:
        raise NetworkXUnfeasible(
            "Graph contains a cycle or graph changed during iteration"
        )


def _dag_longest_path_digraph_native(G, weight, default_weight):
    topo_pred_snapshot = getattr(G, "_native_dag_topo_pred_data_key", None)
    try:
        if topo_pred_snapshot is not None:
            topo_order, pred_groups = topo_pred_snapshot(weight, default_weight)
        else:
            topo_order = list(topological_sort(G))
            pred_map = {node: [] for node in topo_order}
            for u, v, edge_weight in G._native_in_edges_data_key(weight, default_weight):
                pred_map[v].append((u, edge_weight))
            pred_groups = [pred_map[node] for node in topo_order]
    except NetworkXUnfeasible:
        # NetworkX relaxes each available generation before discovering a later
        # cycle. An eager snapshot must not outrun a weight callback or error.
        return dag_longest_path(
            G, weight, default_weight, topo_order=topological_sort(G)
        )

    if any(
        type(edge_weight) not in (int, float, bool)
        for preds in pred_groups
        for _, edge_weight in preds
    ):
        # Numeric protocols may change a later edge or the graph's storage.
        # Read those rows at relaxation time, before invoking their callbacks.
        return dag_longest_path(
            G, weight, default_weight, topo_order=topological_sort(G)
        )

    dist = {}
    for v, preds in zip(topo_order, pred_groups):
        if preds:
            pred_iter = iter(preds)
            u, edge_weight = next(pred_iter)
            best_len = dist[u][0] + edge_weight
            maxu = (best_len, u)
            for u, edge_weight in pred_iter:
                candidate_len = dist[u][0] + edge_weight
                if candidate_len > best_len:
                    best_len = candidate_len
                    maxu = (candidate_len, u)
        else:
            maxu = (0, v)
        dist[v] = maxu if maxu[0] >= 0 else (0, v)

    u = None
    v = max(dist, key=lambda x: dist[x][0])
    path = []
    while u != v:
        path.append(v)
        u = v
        v = dist[v][1]
    path.reverse()
    return path


def dag_longest_path(G, weight="weight", default_weight=1, topo_order=None):
    """Return the longest path in a DAG.

    Parameters
    ----------
    G : DiGraph
        A directed acyclic graph (DAG).
    weight : str, optional
        Edge attribute name to use for weights. Default is 'weight'.
    default_weight : int, optional
        Default weight for edges without the weight attribute. Default is 1.
    topo_order : iterable, optional
        Precomputed topological order of the nodes.

    Returns
    -------
    list
        The longest path as a list of nodes.

    br-r37-c1-sn6tm: nx's algorithm is tie-break-sensitive — it picks
    the FIRST predecessor by iteration order when two paths have equal
    length (``max(us, key=lambda x: x[0])`` returns the first max).
    Previously we delegated to nx via ``_call_networkx_for_parity``
    which converts through ``_fnx_to_nx``; that conversion emits edges
    in per-node adj iteration order (``_topo_emit_edges_by_adj``),
    which does NOT preserve the ``pred[v]`` insertion order users
    actually built. nx then saw a different tie-break and returned a
    different (but equally valid) longest path. Implementing the
    algorithm directly on fnx's native ``G.pred[v]`` view sidesteps the
    conversion loss and reproduces nx semantics exactly.
    """
    if not G.is_directed():
        raise NetworkXNotImplemented(
            "not implemented for undirected type"
        )
    if len(G) == 0:
        return []

    if (
        topo_order is None
        and type(G) is DiGraph
        and not _has_networkx_private_storage(G)
        and (weight is None or type(weight) is str)
        and type(default_weight) in (int, float, bool)
    ):
        native_in_edges = getattr(G, "_native_in_edges_data_key", None)
        if native_in_edges is not None:
            return _dag_longest_path_digraph_native(
                G, weight, default_weight
            )

    if topo_order is None:
        topo_order = topological_sort(G)

    is_multi = G.is_multigraph()
    dist = {}  # {v: (length, u)}
    native_pred = None
    if type(G) is MultiDiGraph and not _has_networkx_private_storage(G):
        native_pred = getattr(G, "_native_predecessor_row_dict", None)
    for v in topo_order:
        # A supplied ordering can mutate weights, parallel edges, or assigned
        # storage before yielding each node. Read that node's predecessors only
        # after resuming it; a graph-wide weight snapshot loses those writes.
        # Ordinary multigraphs retain the ordered native row accessor, while
        # views, subclasses, and assigned mappings use their public protocol.
        preds = (
            native_pred(v)
            if native_pred is not None and not _has_networkx_private_storage(G)
            else G.pred[v]
        )
        if is_multi:
            us = [
                (
                    dist[u][0]
                    + max(
                        keydict.values(),
                        key=lambda attrs: attrs.get(weight, default_weight),
                    ).get(weight, default_weight),
                    u,
                )
                for u, keydict in preds.items()
            ]
        else:
            us = [
                (dist[u][0] + data.get(weight, default_weight), u)
                for u, data in preds.items()
            ]
        # nx's tie-break: max with key=x[0] returns the FIRST element
        # with the max first component (Python's max stability).
        maxu = max(us, key=lambda x: x[0]) if us else (0, v)
        dist[v] = maxu if maxu[0] >= 0 else (0, v)

    u = None
    v = max(dist, key=lambda x: dist[x][0])
    path = []
    while u != v:
        path.append(v)
        u = v
        v = dist[v][1]
    path.reverse()
    return path
