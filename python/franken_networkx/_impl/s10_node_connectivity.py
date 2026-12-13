def _connectivity_readers_changed(graph_type):
    """Check shared flow and connectivity readers without calling descriptors."""
    if type(graph_type) is not type:
        return True
    readers = _CONNECTIVITY_GRAPH_READERS.get(graph_type)
    return readers is None or any(
        vars(owner).get(name) is not reader
        for owner, attributes in readers.items()
        for name, reader in attributes.items()
    )


def _connectivity_uses_live_python_rows(G, s=None, t=None):
    """Keep graph readers and label callbacks ahead of any native snapshot."""
    if any(
        node is not None and not _view_filter_node_key_is_stable(node)
        for node in (s, t)
    ):
        return True
    graph_type = type(G)
    if _connectivity_readers_changed(graph_type):
        return True
    storage = vars(G)
    if any(name in storage for name in (
        "__getattribute__", "__dict__", "__iter__", "__len__", "__contains__",
        "__getitem__", "is_directed", "is_multigraph", "number_of_nodes",
        "number_of_edges", "nbunch_iter", "neighbors", "predecessors",
        "successors", "has_edge", "adjacency", "nodes_seq",
    )):
        return True
    if graph_type in _CONCRETE_FNX_GRAPH_TYPES:
        if not _adc_has_native_graph_access(G):
            return True
        if "edges" in storage and storage["edges"] is not storage.get("_fnx_view_edges"):
            return True
        return _graph_has_row_key_aliases(G) or not _view_root_node_keys_are_stable(
            G, G.nodes_seq
        )

    # The common row admission inspects exact builtin storage without calling
    # label or attribute providers. Connectivity ignores edge weights, but a
    # conversion must still preserve its logical node and adjacency mappings.
    if _weighted_query_uses_live_python_rows(G, None):
        return True
    if "degree" in storage:
        degree = storage["degree"]
        view_type = {
            _nx.Graph: _nx.classes.reportviews.DegreeView,
            _nx.DiGraph: _nx.classes.reportviews.DiDegreeView,
            _nx.MultiGraph: _nx.classes.reportviews.MultiDegreeView,
            _nx.MultiDiGraph: _nx.classes.reportviews.DiMultiDegreeView,
        }[graph_type]
        if type(degree) is not view_type or degree._graph is not G:
            return True
        if (
            degree._succ is not storage["_adj"]
            or degree._pred is not storage.get("_pred", storage["_adj"])
            or degree._nodes is not storage["_adj"]
        ):
            return True
    return False


def _connectivity_has_plain_undirected_rows(G):
    """Only skip auxiliary graph reads when the graph and labels are passive."""
    return (
        type(G) is Graph
        and _native_graph_class_readers_unchanged(G, Graph, _CONNECTIVITY_BOUND_READERS)
        and _greedy_color_native_graph(G)
        and _component_query_native_graph(G)
    )


def _connectivity_from_degree(G, degree, *, node_cut):
    """Resolve structural bounds on a connected, passive undirected Graph."""
    if degree <= 1:
        return degree
    order = len(G)
    if degree == order - 1 and _fnx.number_of_selfloops_rust(G) == 0:
        # Every vertex must be adjacent to all other vertices.
        return degree
    if degree == 2 and order > 2:
        # The cut is either one or two. A cut vertex need not be a bridge.
        if node_cut:
            return 1 if _fnx.articulation_points(G) else 2
        return 1 if _fnx.bridges(G) else 2
    return None


def node_connectivity(G, s=None, t=None, flow_func=None, *, backend=None, **backend_kwargs):
    """Return the node connectivity of the graph.

    Parameters
    ----------
    G : graph
        An undirected or directed graph.
    s : node, optional
        Source node.
    t : node, optional
        Target node.
    flow_func : function, optional
        A function for computing the maximum flow between a pair of nodes.

    Returns
    -------
    int
        The node connectivity of G.
    """
    _validate_backend_dispatch_keywords("node_connectivity", backend, backend_kwargs)
    live_input = flow_func is not None or _connectivity_uses_live_python_rows(G, s, t)
    if not live_input:
        G = _coerce_arg_to_fnx_graph(G)
    if (s is None) ^ (t is None):
        raise NetworkXError("Both source and target must be specified.")
    if s is not None and s not in G:
        raise NetworkXError(f"node {s} not in graph")
    if t is not None and t not in G:
        raise NetworkXError(f"node {t} not in graph")
    # br-r37-c1-ct24s: after s / t, as in nx (its is_connected raises this).
    if len(G) == 0:
        raise NetworkXPointlessConcept(
            "Connectivity is undefined for the null graph."
        )
    if live_input:
        # Custom solvers compose with the caller's public graph protocol.
        # Conversion here would replace subclass degree/neighbor providers
        # and freeze mutations before the auxiliary graph is constructed.
        return _node_connectivity_inproc(
            G,
            s=s,
            t=t,
            flow_func=flow_func,
            exact_directed=flow_func is None,
        )

    # Local node connectivity
    if s is not None and t is not None:
        if s is not t and s != t:
            return _raw_node_connectivity(G, s, t)
        # Equal endpoints still name two different vertices in the auxiliary
        # graph (source-out and source-in). The native flow API requires
        # distinct original endpoints.
        H = _build_auxiliary_node_connectivity_fast(G)
        mapping = H.graph["mapping"]
        val = _minimum_cut_value_raw(H, f"{mapping[s]}B", f"{mapping[t]}A", capacity="capacity")
        return int(val)

    # Global node connectivity
    if G.is_directed():
        if not is_weakly_connected(G):
            return 0
        # br-r37-c1-npdzs (restored, br-r37-c1-rc0923-epic-evidence-authority-hhj5p.2):
        # networkx 3.6.1 OVER-reports global connectivity on some strongly
        # connected digraphs because it only tests flows leaving the
        # min-degree node. The project deliberately locked the correct value
        # (test_directed_node_connectivity_divergence.py); b2ae44f7f replaced
        # the native global kernel with an nx replica and silently reverted
        # that decision. Simple digraphs without self-loops use the native
        # kernel again; multigraphs / self-loops keep nx's degree convention.
        if not G.is_multigraph() and number_of_selfloops(G) == 0:
            return _raw_node_connectivity(G)
        iter_func = _itertools.permutations

        def neighbors(v):
            return _itertools.chain(G.predecessors(v), G.successors(v))
    else:
        if not is_connected(G):
            return 0
        iter_func = _itertools.combinations
        neighbors = G.neighbors

    ordinary = _connectivity_has_plain_undirected_rows(G)
    H = None if ordinary else _build_auxiliary_node_connectivity_fast(G)
    v, K = min(G.degree(), key=_operator.itemgetter(1))
    if ordinary:
        proved = _connectivity_from_degree(G, K, node_cut=True)
        if proved is not None:
            return proved
        H = _build_auxiliary_node_connectivity_fast(G)
    mapping = H.graph["mapping"]
    for w in set(G) - set(neighbors(v)) - {v}:
        val = _minimum_cut_value_raw(H, f"{mapping[v]}B", f"{mapping[w]}A", capacity="capacity")
        K = min(K, int(val))
        if ordinary and K == 1:
            return K
    for x, y in iter_func(neighbors(v), 2):
        if y in G[x]:
            continue
        val = _minimum_cut_value_raw(H, f"{mapping[x]}B", f"{mapping[y]}A", capacity="capacity")
        K = min(K, int(val))
        if ordinary and K == 1:
            return K
    return K


def _edge_connectivity_inproc(G, s=None, t=None, flow_func=None, cutoff=None):
    """Compute connectivity with the caller's solver and exact cutoff values."""
    from franken_networkx.connectivity import (
        build_auxiliary_edge_connectivity,
        local_edge_connectivity,
    )
    from franken_networkx.flow import build_residual_network, edmonds_karp

    if s is not None and t is not None:
        return local_edge_connectivity(
            G, s, t,
            flow_func=edmonds_karp if flow_func is None else flow_func,
            cutoff=cutoff,
        )

    # Global queries share their auxiliary and residual for every local flow.
    # Reading the caller's edges to build the auxiliary may itself connect
    # components. Inspect the original graph after both builders finish.
    auxiliary = build_auxiliary_edge_connectivity(G)
    residual = build_residual_network(auxiliary, "capacity")
    directed = G.is_directed()
    if len(G) == 0:
        raise NetworkXPointlessConcept("Connectivity is undefined for the null graph.")
    if len(next(_connected_component_sets(G, weak=directed))) != len(G):
        return 0
    connectivity = min(degree for _, degree in G.degree())
    if cutoff is not None:
        connectivity = min(cutoff, connectivity)

    if directed:
        nodes = list(G)
        pairs = zip(nodes, nodes[1:] + nodes[:1])
    else:
        for node in G:
            dominating = dominating_set(G, start_with=node)
            source = dominating.pop()
            if dominating:
                break
        else:
            return connectivity
        pairs = ((source, target) for target in dominating)

    for source, target in pairs:
        value = local_edge_connectivity(
            G,
            source,
            target,
            flow_func=flow_func,
            auxiliary=auxiliary,
            residual=residual,
            cutoff=connectivity,
        )
        connectivity = min(connectivity, value)
    return connectivity


def edge_connectivity(G, s=None, t=None, flow_func=None, cutoff=None, *, backend=None, **backend_kwargs):
    """Return the edge connectivity of the graph.

    Parameters
    ----------
    G : graph
        An undirected or directed graph.
    s : node, optional
        Source node.
    t : node, optional
        Target node.
    flow_func : function, optional
        A function for computing the maximum flow between a pair of nodes.
    cutoff : int, optional
        If specified, stop computing when connectivity is found to be at least cutoff.

    Returns
    -------
    int
        The edge connectivity of G.
    """
    _validate_backend_dispatch_keywords("edge_connectivity", backend, backend_kwargs)
    # A local builtin integer cutoff can be bounded without user arithmetic.
    # Global cutoffs retain their exact value/type through min(), and custom
    # numbers or solver callbacks own the live Python graph protocol.
    native_cutoff = cutoff is None or (
        s is not None and t is not None and type(cutoff) is int
    )
    live_input = (
        flow_func is not None
        or not native_cutoff
        or _connectivity_uses_live_python_rows(G, s, t)
    )
    if not live_input:
        G = _coerce_arg_to_fnx_graph(G)
    if (s is None) ^ (t is None):
        raise NetworkXError("Both source and target must be specified.")
    if s is not None and s not in G:
        raise NetworkXError(f"node {s} not in graph")
    if t is not None and t not in G:
        raise NetworkXError(f"node {t} not in graph")
    if live_input:
        return _edge_connectivity_inproc(
            G,
            s=s,
            t=t,
            flow_func=flow_func,
            cutoff=cutoff,
        )

    if len(G) == 0:
        raise NetworkXPointlessConcept("Connectivity is undefined for the null graph.")
    if s is not None and t is not None:
        if s == t:
            raise NetworkXError("source and sink are the same node")
        # Distinct-neighbor unit capacities bound every local value by order.
        # Bounding in Python also retains arbitrary-size integer cutoffs.
        bounded = None if cutoff is None else max(0, min(cutoff, len(G)))
        return _raw_edge_connectivity(G, s, t, cutoff=bounded)

    if G.is_directed():
        if len(G) == 1:
            raise NetworkXError("source and sink are the same node")
        return _raw_edge_connectivity(G)

    if not G.is_multigraph() and _fnx.number_of_selfloops_rust(G) == 0:
        return _raw_edge_connectivity(G)

    # NetworkX's undirected global dominating-set shortcut can return the
    # original degree (including loops and parallel edges), even though its
    # local auxiliary collapses multiplicity. Preserve that public convention.
    ordinary = _connectivity_has_plain_undirected_rows(G)
    H = None if ordinary else _build_auxiliary_edge_connectivity_fast(G)
    if not is_connected(G):
        return 0
    L = min(d for n, d in G.degree())

    if ordinary:
        proved = _connectivity_from_degree(G, L, node_cut=False)
        if proved is not None:
            return proved

    for node in G:
        D = set(dominating_set(G, start_with=node))
        v = D.pop()
        if D:
            break
    else:
        return L

    if ordinary:
        H = _build_auxiliary_edge_connectivity_fast(G)
    for w in D:
        val = _minimum_cut_value_raw(H, v, w, capacity="capacity")
        L = min(L, int(val))
        if ordinary and L == 1:
            return L
    return L








# Algorithm functions — centrality
from franken_networkx._fnx import (
    average_neighbor_degree as _raw_average_neighbor_degree,
    betweenness_centrality as _raw_betweenness_centrality,
    betweenness_centrality_sampled_rust as _betweenness_centrality_sampled_rust,
    betweenness_centrality_subset_rust as _betweenness_centrality_subset_rust,
    betweenness_centrality_subset_weighted_rust as _betweenness_centrality_subset_weighted_rust,
    closeness_centrality as _raw_closeness_centrality,
    closeness_vitality as _rust_closeness_vitality,
    degree_assortativity_coefficient as _raw_degree_assortativity_coefficient,
    degree_assortativity_coefficient_directed as _raw_degree_assortativity_coefficient_directed,
    degree_centrality as _raw_degree_centrality,
    edge_betweenness_centrality as _raw_edge_betweenness_centrality,
    edge_betweenness_centrality_subset_rust as _edge_betweenness_centrality_subset_rust,
    edge_betweenness_centrality_subset_weighted_rust as _edge_betweenness_centrality_subset_weighted_rust,
    eigenvector_centrality as _raw_eigenvector_centrality,
    harmonic_centrality as _raw_harmonic_centrality,
    hits,
    katz_centrality as _raw_katz_centrality,
    load_centrality as _raw_load_centrality,
    load_centrality_weighted as _raw_load_centrality_weighted,
    percolation_centrality_weighted as _raw_percolation_centrality_weighted,
    pagerank as _raw_pagerank,
    voterank as _raw_voterank,
)


def _multigraph_degree_assortativity_coefficient(G, weight):
    """Byte-exact in-process degree assortativity for multigraphs.

    br-r37-c1-6pdq6: the multigraph case used to convert fnx->nx (the
    AtlasView per-edge / ``_align_rows`` conversion path is pathologically slow
    for multigraphs — ~540ms / 239x vs nx for a 200-node MultiGraph, with the nx
    algorithm itself only ~2ms). degree_assortativity is an order-invariant
    scalar, so reproduce nx's exact pipeline directly on the fnx graph: build the
    degree-pair iterator with nx's ``node_degree_xy`` semantics from fast BULK
    reads (``dict(G.degree())`` + ``list(G.edges())`` — both native, vs the
    per-node ``G.edges(u)`` round-trips that made even the in-process version
    slow), then feed nx's own ``mixing_dict`` / ``dict_to_numpy_array`` /
    ``_numeric_ac`` (graph-agnostic numpy) so the float result is byte-identical.
    Only the default (x="out", y="in", nodes=None) contract is routed here.
    """
    import numpy as _np

    if G.is_directed():
        outdeg = dict(G.out_degree(weight=weight))
        indeg = dict(G.in_degree(weight=weight))
        degrees = set.union(set(indeg.values()), set(outdeg.values()))

        def _xy():
            # nx node_degree_xy (x="out", y="in"): one (out_src, in_tgt) pair
            # per directed edge.
            for u, v in G.edges():
                yield outdeg[u], indeg[v]
    else:
        deg = dict(G.degree(weight=weight))
        degrees = set(deg.values())

        def _xy():
            # nx node_degree_xy (undirected): each edge contributes BOTH
            # (deg_u, deg_v) and (deg_v, deg_u); self-loops only once.
            for u, v in G.edges():
                du = deg[u]
                dv = deg[v]
                yield du, dv
                if u != v:
                    yield dv, du

    mapping = {d: i for i, d in enumerate(degrees)}
    k = len(mapping)
    if k == 0:
        return float("nan")
    matrix = _np.zeros((k, k), dtype=float)
    for u_deg, v_deg in _xy():
        matrix[mapping[u_deg], mapping[v_deg]] += 1.0
    total = matrix.sum()
    if total == 0.0:
        return float("nan")
    matrix = matrix / total
    if matrix.sum() != 1.0:
        matrix = matrix / matrix.sum()
    x_arr = _np.array(list(mapping.keys()))
    y_arr = x_arr
    idx = list(mapping.values())
    a = matrix.sum(axis=0)
    b = matrix.sum(axis=1)
    vara = (a[idx] * x_arr**2).sum() - ((a[idx] * x_arr).sum()) ** 2
    varb = (b[idx] * y_arr**2).sum() - ((b[idx] * y_arr).sum()) ** 2
    xy = _np.outer(x_arr, y_arr)
    ab = _np.outer(a[idx], b[idx])
    with _np.errstate(divide="ignore", invalid="ignore"):
        return float((xy * (matrix - ab)).sum() / _np.sqrt(vara * varb))


def _degree_assortativity_inproc(G, x="out", y="in", weight=None, nodes=None):
    import numpy as _np

    if nodes is None:
        nodes = G.nodes
    if G.is_directed():
        indeg = (
            {d for _, d in _assortativity_degree_items(G, G.in_degree, nodes, weight)}
            if "in" in (x, y)
            else set()
        )
        outdeg = (
            {d for _, d in _assortativity_degree_items(G, G.out_degree, nodes, weight)}
            if "out" in (x, y)
            else set()
        )
        degrees = set.union(indeg, outdeg)
    else:
        degrees = {
            d for _, d in _assortativity_degree_items(G, G.degree, nodes, weight)
        }
    mapping = {d: i for i, d in enumerate(degrees)}
    matrix = degree_mixing_matrix(
        G, x=x, y=y, nodes=nodes, weight=weight, mapping=mapping
    )
    if matrix.size == 0:
        return float("nan")
    if matrix.sum() != 1.0:
        total = matrix.sum()
        if total == 0.0:
            return float("nan")
        matrix = matrix / total
    x_arr = _np.array(list(mapping.keys()))
    y_arr = x_arr
    idx = list(mapping.values())
    a = matrix.sum(axis=0)
    b = matrix.sum(axis=1)
    vara = (a[idx] * x_arr**2).sum() - ((a[idx] * x_arr).sum()) ** 2
    varb = (b[idx] * y_arr**2).sum() - ((b[idx] * y_arr).sum()) ** 2
    xy = _np.outer(x_arr, y_arr)
    ab = _np.outer(a[idx], b[idx])
    with _np.errstate(divide="ignore", invalid="ignore"):
        return float((xy * (matrix - ab)).sum() / _np.sqrt(vara * varb))


def degree_assortativity_coefficient(
    G, x="out", y="in", weight=None, nodes=None, *, backend=None, **backend_kwargs
):
    """Compute degree assortativity of graph.

    br-assortkw: accepts nx's full parameter surface (``x``, ``y``,
    ``weight``, ``nodes``).
    br-r37-c1-vbjbk: route the default ``(x="out", y="in", nodes=None)``
    contract through ``_multigraph_degree_assortativity_coefficient`` so the
    mixing-matrix evaluation is bit-for-bit identical (``==``) to NetworkX's
    ``numeric_assortativity_coefficient`` pipeline with zero NetworkX frames.
    """
    _validate_backend_dispatch_keywords(
        "degree_assortativity_coefficient", backend, backend_kwargs
    )
    # Converting an undirected view can merge distinct reciprocal weights,
    # and eager degree maps can hide changes made by a selector or provider.
    # Keep the original graph unless its ordinary native readers and scalar
    # weights make the existing bulk degree-pair construction unobservable.
    if (
        x == "out"
        and y == "in"
        and nodes is None
        and _assortativity_has_native_graph_access(G, allow_multigraph=True)
        and (weight is None or _adc_native_weight_rows(G, weight) is not None)
    ):
        if G.number_of_edges() == 0:
            return float("nan")
        return _multigraph_degree_assortativity_coefficient(G, weight)
    return _degree_assortativity_inproc(
        G,
        x=x,
        y=y,
        weight=weight,
        nodes=nodes,
    )


def _average_neighbor_degree_can_use_native(G):
    """Keep replaced degree and adjacency readers on the live Python path."""
    graph_type = type(G)
    if graph_type is not Graph and graph_type is not DiGraph:
        return False
    # Inspect the class before reading instance storage: even __dict__ or
    # __getattribute__ can be a provider. The registry is captured after the
    # final cached degree and adjacency descriptors have been installed.
    namespace = vars(graph_type)
    if any(
        namespace.get(name) is not reader
        for name, reader in _AVERAGE_NEIGHBOR_DEGREE_NATIVE_READERS[graph_type].items()
    ):
        return False
    return _adc_has_native_graph_access(G) and not any(
        name in vars(G) for name in ("is_directed", "is_multigraph")
    )


def _average_neighbor_degree_live_degrees(G, direction, nodes=None, weight=None):
    """Read owned degrees after each node's live adjacency lookup."""
    def degree(node):
        return _adc_weighted_degree(
            G,
            node,
            incoming=direction != "out",
            outgoing=direction != "in",
            weight=weight,
        )

    if nodes is None:
        # Keep the node cursor live: adding or removing a node from a label's
        # hash callback must retain dict iteration's size-change error.
        selected = _spectral_centrality_nodes(G)
    elif _nbunch_names_one_node(G, nodes):
        # DegreeView's scalar result is observable here: the caller's loop
        # raises TypeError when an existing node was supplied as `nodes`.
        return degree(nodes)
    else:
        selected = list(G.nbunch_iter(nodes))
    return ((node, degree(node)) for node in selected)


def average_neighbor_degree(
    G,
    source="out",
    target="out",
    nodes=None,
    weight=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Returns the average degree of the neighborhood of each node."""
    _validate_backend_dispatch_keywords("average_neighbor_degree", backend, backend_kwargs)

    # Only owned simple graphs can be read from the native store here. Views
    # may expose a different weight at each end of an undirected edge, and a
    # node-bunch iterator or custom degree/adjacency provider can mutate the
    # caller's graph while the measure is computed. Keep those rows live in
    # the Python path below instead of snapshotting them before iteration.
    native_graph = (
        _average_neighbor_degree_can_use_native(G)
        and type(source) is str
        and type(target) is str
    )
    live_native_degrees = native_graph and not _view_root_node_keys_are_stable(
        G, G.nodes_seq
    )
    if live_native_degrees:
        # The bulk result builder hashes node labels while holding a native
        # graph borrow, after freezing every degree. The Python degree views
        # also snapshot their first pair before its label is hashed. Read
        # these owned degrees through live rows instead, so a first hash can
        # edit the graph or raise before that node's degree is calculated.
        native_graph = False

    # br-mgavgnbd: the Rust fast path ignored parallel multi-edges, so
    # sum(t_deg[nbr] for nbr in adj[n]) was computed against an
    # adj-view that collapsed parallel edges but the degree was also
    # collapsed, yielding wrong ratios on MultiGraph. nx's Python
    # reference iterates unique neighbors via G.adj[n] but uses the
    # multi-counting degree (G.degree) — fnx's Python fallback below
    # already follows that contract, so just skip the Rust shortcut
    # for multigraphs.
    if (
        native_graph
        and not G.is_directed()
        and not G.is_multigraph()
        and source == "out"
        and target == "out"
        and nodes is None
        and weight is None
    ):
        # br-r37-c1-anbrdeg: the native kernel now emits scores in node-insertion
        # order (integer-CSR rewrite), so the binding's dict already matches nx's
        # contract — return it directly. The previous re-key
        # ``{node: raw[node] for node in G}`` was a redundant rebuild.
        return _raw_average_neighbor_degree(G)

    if G.is_directed():
        if source == "in":
            source_degree = G.in_degree
        elif source == "out":
            source_degree = G.out_degree
        elif source == "in+out":
            source_degree = G.degree
        else:
            raise NetworkXError(
                f"source argument {source} must be 'in', 'out' or 'in+out'"
            )

        if target == "in":
            target_degree = G.in_degree
        elif target == "out":
            target_degree = G.out_degree
        elif target == "in+out":
            target_degree = G.degree
        else:
            raise NetworkXError(
                f"target argument {target} must be 'in', 'out' or 'in+out'"
            )
    else:
        if source != "out" or target != "out":
            raise NetworkXError(
                "source and target arguments are only supported for directed graphs"
            )
        source_degree = target_degree = G.degree

    native_weights = weight is None
    if native_graph and nodes is None and weight is not None:
        weighted_rows = _adc_native_weight_rows(G, weight)
        if weighted_rows is not None:
            # The native compensated sums require finite intermediates. A
            # simple node has at most 2*n degree and 2*n incident terms;
            # leave room for both products and the compensation. NaNs,
            # infinities and finite weights whose products can overflow keep
            # Python's sum/division behavior in the live path below.
            magnitude_limit = _sys.float_info.max / (8 * max(1, len(G)) ** 2)
            native_weights = all(
                abs(attrs.get(weight, 1)) <= magnitude_limit
                for row in weighted_rows.values()
                for attrs in row.values()
            )
    if native_graph and nodes is None and native_weights:
        # Unlike the shortest-path bindings, this binding does not synchronize
        # escaped Python edge dictionaries. Flush retained-dict mutations on
        # every weighted call before it reads the native attribute store.
        if weight is not None:
            _sync_rust_edge_attrs(G, edge_only=True)
        res = _raw_average_neighbor_degree(G, source, target, weight)
        if res is not None:
            return res

    target_degrees = dict(
        _average_neighbor_degree_live_degrees(G, target)
        if live_native_degrees
        else target_degree()
    )

    pred_neighbors = succ_neighbors = {n: {} for n in G}
    if G.is_directed():
        if "in" in source:
            pred_neighbors = G.pred
        if "out" in source:
            succ_neighbors = G.succ
    else:
        succ_neighbors = G.adj

    avg = {}
    source_degrees = (
        _average_neighbor_degree_live_degrees(G, source, nodes, weight)
        if live_native_degrees
        else source_degree(nodes, weight=weight)
    )
    for node, degree in source_degrees:
        if degree == 0:
            avg[node] = 0.0
            continue

        if weight is None:
            avg[node] = (
                sum(target_degrees[neighbor] for neighbor in succ_neighbors[node])
                + sum(target_degrees[neighbor] for neighbor in pred_neighbors[node])
            ) / degree
        else:
            avg[node] = (
                sum(
                    edge_data.get(weight, 1) * target_degrees[neighbor]
                    for neighbor, edge_data in succ_neighbors[node].items()
                )
                + sum(
                    edge_data.get(weight, 1) * target_degrees[neighbor]
                    for neighbor, edge_data in pred_neighbors[node].items()
                )
            ) / degree
    return avg


def _spectral_centrality_plain_value(value):
    """Admit finite, nonnegative scalars without invoking numeric protocols."""
    if not _sp_weight_type_survives_the_f64_kernel(value):
        return False
    if type(value) is int:
        return 0 <= value <= 2**53
    return value >= 0 and _math.isfinite(value)


_SPECTRAL_PUBLIC_NODE_ITERATORS = {
    cls: cls.__iter__ for cls in (Graph, DiGraph)
}


def _spectral_centrality_nodes(G):
    """Iterate native labels live without introducing hash callbacks."""
    import inspect

    graph_type = type(G)
    for graph_class, native_iterator in _SPECTRAL_PUBLIC_NODE_ITERATORS.items():
        if (
            issubclass(graph_type, graph_class)
            and inspect.getattr_static(graph_type, "__iter__") is native_iterator
            and (
                inspect.getattr_static(graph_type, "__getattribute__")
                is inspect.getattr_static(graph_class, "__getattribute__")
            )
            and (
                inspect.getattr_static(graph_type, "__dict__")
                is inspect.getattr_static(graph_class, "__dict__")
            )
            and not _has_networkx_private_storage(G)
        ):
            # Inherited native iteration leaves the first label hashes to the
            # solver's score dictionaries too. Inspect descriptors before
            # reading storage: subclass readers can run arbitrary callbacks.
            # As with iter(G), an instance-only __iter__ binding is ignored.
            # Use the base helper so private subclass methods cannot replace
            # the unchanged public iterator's live, hash-free behavior.
            return graph_class._fnx_unhashed_node_iter(G)
    return iter(G)


def _spectral_centrality_has_native_readers(G):
    # Public readers can change the graph at the iteration's node-count or
    # adjacency boundary. Admit them statically before probing edges or start
    # keys: a sparse snapshot must not skip those callbacks or introduce reads
    # of an assigned edge provider which the power iteration never uses.
    graph_type = type(G)
    if graph_type is not Graph and graph_type is not DiGraph:
        return False
    # Class-level readers are providers too. Inspect their descriptors before
    # touching the instance: a replacement __getattribute__ or __dict__ can
    # otherwise run while admission is deciding whether to retain live reads.
    # The registry is captured after the final public descriptors are installed.
    return _native_graph_class_readers_unchanged(
        G, graph_type, _SPECTRAL_CENTRALITY_NATIVE_READERS[graph_type]
    ) and _greedy_color_native_graph(G)


def _spectral_centrality_can_snapshot(G, nstart, weight):
    """Whether sparse iteration can freeze these rows and initial values.

    Custom mappings and numbers can change the graph during iteration. Read
    those through the owned Python solver, before any graph conversion. Signed
    values also retain that solver's per-edge accumulation order: a sparse
    reduction can erase cancellation and report a spurious convergence.
    """
    if not _spectral_centrality_has_native_readers(G):
        return False
    # Iterating a graph does not hash its labels in NetworkX. Building the
    # initial score dictionary does, and a label callback can change the
    # adjacency that the same iteration must read. Inspect the native key
    # tuple without hashing or public reader calls before choosing a frozen
    # kernel. Tuple/frozenset labels are safe only when all their members are.
    if not _view_root_node_keys_are_stable(G, G.nodes_seq):
        return False
    # A custom start key can change edges or raise when hashed. Inspect its
    # type before a sparse-domain membership probe moves that callback ahead
    # of initial-vector validation. Iterating dict keys invokes no key hooks.
    plain_keys = (str, int, float, bool, bytes, type(None))
    if nstart is not None and (
        type(nstart) is not dict
        or any(type(node) not in plain_keys for node in nstart)
        or len(nstart) != len(G)
        or not all(node in G for node in nstart)
        or not all(_spectral_centrality_plain_value(v) for v in nstart.values())
    ):
        return False
    if weight is None:
        return True
    if type(weight) is not str:
        return False
    for _, _, attrs in G.edges(data=True):
        # Bulk native mirrors have an owned per-graph dictionary subclass.
        # Inspect its reads, not its exact type; write tracking alone does not
        # make an ordinary numeric row an observable Python provider.
        if not _attr_dict_has_plain_reads(attrs):
            return False
        if any(type(key) not in (str, int, float, bool, type(None)) for key in attrs):
            return False
        if not _spectral_centrality_plain_value(attrs.get(weight, 1)):
            return False
    return True


def _spectral_centrality_neighbors(G, node):
    """Open the live row without hashing its existing neighbors."""
    if _spectral_centrality_has_native_readers(G):
        return type(G)._fnx_unhashed_neighbors_iter(G, node)
    return G[node]


def _spectral_centrality_edge_weight(G, node, neighbor, weight):
    # An endpoint hash can detach the selected row or replace its edge data.
    # Finish both indexed lookups before invoking the live attribute provider.
    if (
        _spectral_centrality_has_native_readers(G)
        and vars(type(G)).get("edge_attr_dict_factory") is dict
        and vars(G).get("edge_attr_dict_factory", dict) is dict
    ):
        attrs = _fnx._live_simple_edge_data(G, node, neighbor)
    else:
        attrs = G[node][neighbor]
    return attrs.get(weight, 1)


def _eigenvector_centrality_scipy(G, max_iter, tol, nstart, weight):
    """scipy.sparse matvec mirror of ``networkx.eigenvector_centrality`` for the
    weight / nstart cases (br-r37-c1-eigscipy, cc).

    nx's power iteration is ``x <- (I + A^T) x`` (each node accumulates its own
    value plus its in-neighbours'), L2-normalised, converging when the L1 delta
    drops below ``N * tol``. This rebuilds that matvec on fnx's fast
    ``to_scipy_sparse_array`` instead of delegating (which paid the full fnx->nx
    conversion). Verified byte-close to nx (<1e-6).
    """
    import numpy as _np

    # A supplied start vector owns the iteration and result order. The
    # caller admits only complete plain dictionaries to this sparse path.
    nodelist = list(G if nstart is None else nstart)
    N = len(nodelist)
    A = to_scipy_sparse_array(G, nodelist=nodelist, weight=weight, dtype=float)
    a_t = A.T.tocsr()
    if nstart is None:
        x = _np.full(N, 1.0 / N)
    else:
        if all(value == 0 for value in nstart.values()):
            raise NetworkXError("initial vector cannot have all zero values")
        # Normalize in Python before converting: arbitrarily large integer
        # starts can have finite ratios, and a signed zero sum must keep the
        # division error rather than being mistaken for an all-zero vector.
        nstart_sum = sum(nstart.values())
        x = _np.array([nstart[v] / nstart_sum for v in nodelist], dtype=float)

    for _ in range(max_iter):
        xlast = x
        x = xlast + a_t @ xlast
        norm = _np.hypot.reduce(x) or 1
        x = x / norm
        if _np.absolute(x - xlast).sum() < N * tol:
            return dict(zip(nodelist, map(float, x)))
    raise PowerIterationFailedConvergence(max_iter)


def _eigenvector_centrality_inproc(G, max_iter=100, tol=1e-6, nstart=None, weight=None):
    import math

    if len(G) == 0:
        raise NetworkXPointlessConcept("cannot compute centrality for the null graph")
    if nstart is None:
        nstart = {v: 1 for v in _spectral_centrality_nodes(G)}
    if all(v == 0 for v in nstart.values()):
        raise NetworkXError("initial vector cannot have all zero values")
    nstart_sum = sum(nstart.values())
    x = {k: v / nstart_sum for k, v in nstart.items()}
    nnodes = G.number_of_nodes()
    is_multi = G.is_multigraph()
    for _ in range(max_iter):
        xlast = x
        x = xlast.copy()
        if is_multi:
            for n in x:
                for nbr, keydict in G[n].items():
                    for key, datadict in keydict.items():
                        w = datadict.get(weight, 1) if weight else 1
                        x[nbr] += xlast[n] * w
        else:
            for n in x:
                for nbr in _spectral_centrality_neighbors(G, n):
                    w = _spectral_centrality_edge_weight(G, n, nbr, weight) if weight else 1
                    x[nbr] += xlast[n] * w
        norm = math.hypot(*x.values()) or 1
        x = {k: v / norm for k, v in x.items()}
        if sum(abs(x[n] - xlast[n]) for n in x) < nnodes * tol:
            return x
    raise PowerIterationFailedConvergence(max_iter)


def eigenvector_centrality(
    G,
    max_iter=100,
    tol=1e-06,
    nstart=None,
    weight=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Compute eigenvector centrality for nodes.

    Parameters
    ----------
    G : graph
        A graph.
    max_iter : int, optional
        Maximum iterations. Default is 100.
    tol : float, optional
        Convergence tolerance. Default is 1e-6.
    nstart : dict, optional
        Starting values for iteration.
    weight : str, optional
        Edge attribute to use as weight. Default is None.

    Returns
    -------
    dict
        Dictionary of nodes with eigenvector centrality as value.
    """
    _validate_backend_dispatch_keywords("eigenvector_centrality", backend, backend_kwargs)

    # br-r37-c1-tqimg: nx is decorated with @not_implemented_for('multigraph');
    # fnx silently accepted MultiGraph and raised
    # PowerIterationFailedConvergence on MultiDiGraph. Match nx's contract.
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")

    # br-r37-c1-zvfcu: nx raises NetworkXPointlessConcept on the empty
    # graph; the Rust fast path silently returned {}. Drop-in code that
    # does ``pytest.raises(NetworkXPointlessConcept)`` failed under fnx.
    if len(G) == 0:
        raise NetworkXPointlessConcept(
            "cannot compute centrality for the null graph"
        )

    # Eigenvector iteration treats falsy selectors as unit weights. In
    # particular an empty string must not select an actual empty-string key.
    sparse_weight = None if type(weight) is str and not weight else weight
    if not (
        type(max_iter) in (int, bool)
        and max_iter > 0
        and _spectral_centrality_plain_value(tol)
        and _spectral_centrality_can_snapshot(G, nstart, sparse_weight)
    ):
        return _eigenvector_centrality_inproc(
            G,
            max_iter=max_iter,
            tol=tol,
            nstart=nstart,
            weight=weight,
        )

    G = _coerce_arg_to_fnx_graph(G)
    if nstart is not None or sparse_weight is not None:
        try:
            return _eigenvector_centrality_scipy(
                G, max_iter, tol, nstart, sparse_weight
            )
        except PowerIterationFailedConvergence:
            raise
        except (ImportError, ValueError, ZeroDivisionError, FloatingPointError):
            # NumPy/SciPy accelerate ordinary numeric inputs but remain
            # optional for this power-iteration API.
            return _eigenvector_centrality_inproc(
                G, max_iter=max_iter, tol=tol, nstart=nstart, weight=weight
            )
    return _raw_eigenvector_centrality(
        G,
        max_iter=max_iter,
        tol=tol,
        nstart=nstart,
        weight=sparse_weight,
    )


def _harmonic_uses_live_python_rows(G, distance=None):
    """Preserve graph readers used by source selection and reverse searches."""
    if _weighted_query_uses_live_python_rows(G, distance):
        return True
    storage = vars(G)
    if any(
        name in storage
        for name in ("reverse", "is_directed", "is_multigraph", "nbunch_iter")
    ):
        return True
    if type(G) in _CONCRETE_FNX_GRAPH_TYPES:
        if "nodes" in storage and (
            "nodes" not in storage.get(_DESCRIPTOR_CACHED_VIEWS, ())
            or storage["nodes"] is not storage.get("_fnx_view_nodes")
        ):
            return True
        # Selecting targets and sources hashes their labels before any BFS.
        # Those callbacks can change the graph the searches must observe.
        # Native set/result construction instead holds a graph borrow, so
        # inspect stored labels without hashing before choosing that route.
        if not _view_root_node_keys_are_stable(G, G.nodes_seq):
            return True
    return False


def _harmonic_centrality_inproc(G, nbunch, distance, sources):
    """Accumulate reciprocal distances on the caller's public graph rows.

    Targets are selected before sources. A source iterator can change later
    graph traversal, and the optional transpose is a live reverse view. Neither
    boundary permits an undirected materialization of asymmetric view rows.
    """
    targets = set(G.nodes if nbunch is None else G.nbunch_iter(nbunch))
    origins = set(G.nodes if sources is None else G.nbunch_iter(sources))
    return _harmonic_centrality_from_sets(G, targets, distance, origins)


def _harmonic_centrality_from_sets(G, targets, distance, origins):
    """Search after selector callbacks, without selecting those nodes again."""
    scores = dict.fromkeys(targets, 0)
    score_origin = len(targets) < len(origins)
    if score_origin:
        origins, targets = targets, origins
        if G.is_directed():
            G = G.reverse(copy=False)
    for origin in origins:
        if distance is None:
            distances = single_source_shortest_path_length(G, origin)
        else:
            distances = single_source_dijkstra_path_length(G, origin, weight=distance)
        for destination, length in distances.items():
            if length != 0 and destination in targets:
                score_node = origin if score_origin else destination
                scores[score_node] += 1 / length
    return scores


def harmonic_centrality(
    G,
    nbunch=None,
    distance=None,
    sources=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Compute harmonic centrality for nodes.

    Parameters
    ----------
    G : graph
        A graph.
    nbunch : container, optional
        Nodes for which to compute centrality. Default is all nodes.
    distance : str, optional
        Edge attribute to use as distance. Default is None.
    sources : container, optional
        Source nodes for computing centrality.

    Returns
    -------
    dict
        Dictionary of nodes with harmonic centrality as value.
    """
    _validate_backend_dispatch_keywords("harmonic_centrality", backend, backend_kwargs)
    if _harmonic_uses_live_python_rows(G, distance):
        return _harmonic_centrality_inproc(G, nbunch, distance, sources)
    # Selection iterables can change the caller's graph before the first
    # search. Native owned graphs already observe those changes, but copying
    # a NetworkX graph, view, or shared shallow copy here would freeze its old
    # topology. Capture both selectors before taking that snapshot below.
    select_before_coercion = (nbunch is not None or sources is not None) and (
        type(G) not in _CONCRETE_FNX_GRAPH_TYPES
        or _shared_unsplit_owner(G) is not None
    )
    # Keep assigned adjacency live while consuming nbunch/sources. Weighted
    # callbacks and asymmetric undirected views also retain Dijkstra's original
    # rows; coercion would disconnect writes or discard reciprocal costs.
    if not select_before_coercion and not _point_query_uses_private_rows(G) and (
        distance is None or not _weighted_query_uses_live_python_rows(G, distance)
    ):
        G = _coerce_arg_to_fnx_graph(G)

    # br-r37-c1-19lrl: harmonic_centrality(G, nbunch=[few]) previously delegated
    # to networkx, paying a full fnx->nx O(V+E) conversion just to run one BFS per
    # nbunch node -- ~26x SLOWER than nx (73.9ms vs 2.8ms on n=1500, nbunch=5).
    # For the standard unweighted, undirected case (distance/sources unset) nx's
    # algorithm reduces to: for each v in nbunch,
    #   harmonic(v) = sum over reachable u (d!=0) of 1/d(v, u),
    # accumulated (running ``+=``) in single_source_shortest_path_length BFS order.
    # fnx's native single-source BFS emits distances in nx's exact dict order, so
    # the running float sum is BYTE-IDENTICAL to nx (not merely tolerance). The
    # result dict is keyed by ``set(G.nbunch_iter(nbunch))`` exactly as nx does.
    if (
        not select_before_coercion
        and nbunch is not None
        and distance is None
        and sources is None
        and not G.is_directed()
        and not _has_networkx_private_storage(G)
    ):
        centrality = {u: 0 for u in set(G.nbunch_iter(nbunch))}
        for v in centrality:
            cc = 0
            for u, d_uv in single_source_shortest_path_length(G, v).items():
                if d_uv != 0:
                    cc += 1 / d_uv
            centrality[v] = cc
        return centrality

    # br-r37-c1-harmdir: directed harmonic(G, nbunch=[few]) previously delegated,
    # paying a full fnx->nx O(V+E) conversion just to run a few reverse BFS — ~7x
    # SLOWER than nx (14.3ms vs 2.1ms on n=1500, nbunch=3). For a directed graph
    # harmonic(v) sums 1/d(u, v) over u that REACH v, i.e. distances TO v. nx
    # computes exactly this via its transpose optimisation (when nbunch < |V| it
    # swaps nbunch/sources and reverses the graph), so the float sum accumulates in
    # reverse-BFS-from-v order. fnx's single_target_shortest_path_length emits the
    # distance-to-v in that same order, so the running sum is BYTE-IDENTICAL to nx
    # (verified 492/492). Only when the transpose fires (len(nbunch) < |V|).
    if (
        not select_before_coercion
        and nbunch is not None
        and distance is None
        and sources is None
        and G.is_directed()
        and not _has_networkx_private_storage(G)
    ):
        nb = set(G.nbunch_iter(nbunch))
        if len(nb) < G.number_of_nodes():
            centrality = {u: 0 for u in nb}
            for v in centrality:
                cc = 0
                for u, d_uv in single_target_shortest_path_length(G, v).items():
                    if d_uv != 0:
                        cc += 1 / d_uv
                centrality[v] = cc
            return centrality

    # Source-only queries share this route: capture targets before consuming
    # lazy sources, then decide transpose and native eligibility on live state.
    if (
        nbunch is not None or distance is not None or sources is not None
        or _has_networkx_private_storage(G)
    ):
        nb = set(G.nbunch_iter(nbunch) if nbunch is not None else G.nodes)
        sources_set = set(G.nbunch_iter(sources) if sources is not None else G.nodes)
        centrality = {u: 0 for u in nb}
        if select_before_coercion and _harmonic_uses_live_python_rows(G, distance):
            return _harmonic_centrality_from_sets(G, nb, distance, sources_set)
        if select_before_coercion and not _point_query_uses_private_rows(G) and (
            distance is None or not _weighted_query_uses_live_python_rows(G, distance)
        ):
            # Recheck storage after selection: its callbacks can install
            # private adjacency or detach a shallow copy from its owner.
            G = _coerce_arg_to_fnx_graph(G)
        if (
            distance is None
            and len(nb) >= len(sources_set)
            and type(G) in _CONCRETE_FNX_GRAPH_TYPES
            and not _has_networkx_private_storage(G)
            and (type(G) in (Graph, DiGraph) or nbunch is None)
        ):
            # br-r37-c1-mub4s: the native reducer replays this source set in
            # order, without emitting a Python distance dict per forward BFS.
            # Do not use it for transpose: that accumulates in BFS order instead.
            # Both-bunch multigraph calls retain direct native BFS: the reducer
            # projects the whole graph first, a measured regression for subsets.
            if not sources_set:
                return centrality
            for source in sources_set:
                if source not in G:
                    # Lazy sources can remove an already-admitted root. The
                    # reducer ignores unknown roots; the public BFS must raise.
                    single_source_shortest_path_length(G, source)
            raw = _raw_harmonic_centrality(G, sources=sources_set)
            for u in centrality:
                # Retain caller key objects and removed targets' integer zeros.
                score = raw.get(u, 0.0)
                if score != 0.0:
                    centrality[u] = score
            return centrality
        transposed = False
        g_work = G
        if len(nb) < len(sources_set):
            transposed = True
            nb, sources_set = sources_set, nb
            if g_work.is_directed():
                g_work = g_work.reverse(copy=False)
        for v in sources_set:
            # Reach the helper before the generic router materializes the
            # reverse view. Its guarded predecessor BFS keeps discovery order.
            if distance is None:
                dist = single_source_shortest_path_length(g_work, v)
            else:
                dist = shortest_path_length(g_work, source=v, weight=distance)
            for u, d_uv in dist.items():
                if d_uv != 0 and u in nb:
                    centrality[v if transposed else u] += 1 / d_uv
        return centrality
    raw = _raw_harmonic_centrality(G)
    # br-r37-c1-rsom6: nx initializes ``{u: 0 for u in set(G.nbunch_iter())}``,
    # so output dict iteration order is set(G.nodes) order — for small int
    # nodes this is sorted-like (CPython hash(int) == int), for str/etc it's
    # hash-randomized. The Rust path emits in insertion order. Re-key
    # through ``set(G.nodes)`` so drop-in code that does e.g.
    # ``next(iter(harmonic_centrality(G)))`` matches nx exactly.
    # NetworkX initializes every target with integer ``0`` and only promotes
    # it to float when at least one nonzero-distance source contributes.
    # Preserve that observable value type for isolates and directed sources
    # with no predecessors.
    return {u: (0 if raw[u] == 0.0 else raw[u]) for u in set(G.nodes)}


def _degree_centrality_can_use_native(G):
    """Admit only the graph's unchanged, owned degree and size readers."""
    graph_type = type(G)
    if graph_type is not Graph and graph_type is not DiGraph:
        return False
    # Read the class namespace without invoking an assigned descriptor. The
    # final degree descriptors are installed after this module is loaded.
    namespace = vars(graph_type)
    if any(
        namespace.get(name) is not reader
        for name, reader in _DEGREE_CENTRALITY_NATIVE_READERS[graph_type].items()
    ):
        return False
    return _greedy_color_native_graph(G)


def degree_centrality(G, *, backend=None, **backend_kwargs):
    """Compute degree centrality for nodes.

    For MultiGraph inputs (br-zzcm9), _count parallel edges in the degree
    numerator — nx's contract is ``{v: G.degree(v) / (n - 1)}`` where
    ``G.degree(v)`` counts parallels, but the Rust native projects to a
    simple graph first, which under-reports degree for parallel-edged
    nodes.
    """
    _validate_backend_dispatch_keywords("degree_centrality", backend, backend_kwargs)
    # br-r37-c1-pu5q7: nx special-cases ``len(G) <= 1`` and returns
    # ``{n: 1 for n in G}`` (int 1, not 1.0 or NaN) before any
    # ``1 / (n - 1)`` would divide by zero. Mirror that for both the
    # multigraph branch (was returning NaN on singletons) and the
    # simple-graph branch (Rust path returns float 1.0 — type drift).
    if len(G) <= 1:
        return {v: 1 for v in _spectral_centrality_nodes(G)}
    if _degree_centrality_can_use_native(G):
        if _view_root_node_keys_are_stable(G, G.nodes_seq):
            return _raw_degree_centrality(G)
        # Node hashing belongs to the degree lookup and result insertion.
        # A custom label can change the graph at either boundary. The native
        # result builder holds a graph borrow while hashing its output keys;
        # even dropping that borrow would leave already-computed degrees stale.
        # Keep the node cursor hash-free and fetch each degree only when its
        # result is about to be emitted, outside that native result builder.
        s = 1.0 / (len(G) - 1.0)
        degrees = G.degree
        return {node: degrees[node] * s for node in _spectral_centrality_nodes(G)}
    # A degree provider owns both the result's node domain and the order of
    # reads. Views may expose asymmetric rows, and a provider can change G
    # between yields. Converting first discards these observable semantics.
    s = 1.0 / (len(G) - 1.0)
    return {node: degree * s for node, degree in G.degree()}


def _single_source_betweenness_dijkstra(G, source, weight):
    """Count weighted shortest paths without coercing Python edge arithmetic.

    Full Brandes retains equal-distance predecessors even after settlement.
    This matters for zero-weight edges, including self-loops. Unlike general
    Dijkstra, a weight of ``None`` is an arithmetic error, not a hidden edge.
    """
    weight_fn = _centrality_weight_function(G, weight)
    stack = []
    predecessors = {node: [] for node in G}
    sigma = dict.fromkeys(G, 0.0)
    sigma[source] = 1.0
    distances = {}
    seen = {source: 0}
    counter = _count()
    queue = [(0, next(counter), source, source)]
    while queue:
        distance, _, parent, node = _heappop(queue)
        if node in distances:
            continue
        sigma[node] += sigma[parent]
        stack.append(node)
        distances[node] = distance
        for neighbor, edge_data in G[node].items():
            candidate = distance + weight_fn(node, neighbor, edge_data)
            if neighbor not in distances and (
                neighbor not in seen or candidate < seen[neighbor]
            ):
                seen[neighbor] = candidate
                sigma[neighbor] = 0.0
                predecessors[neighbor] = [node]
                _heappush(queue, (candidate, next(counter), node, neighbor))
            elif candidate == seen[neighbor]:
                sigma[neighbor] += sigma[node]
                predecessors[neighbor].append(node)
    return stack, predecessors, sigma, distances


def _rescale_betweenness_legacy_local(
    betweenness, n, *, normalized, directed, endpoints=False, k=None
):
    """Uniform scaling used before the source-aware node/edge estimators."""
    if normalized:
        # The legacy oracle reads endpoint truth once in this branch, even
        # when no scaling is needed. A second read can change a provider's
        # result or raise after a successful first read.
        if endpoints:
            scale = 1 / (n * (n - 1)) if n >= 2 else None
        else:
            scale = 1 / ((n - 1) * (n - 2)) if n > 2 else None
    else:
        scale = None if directed else 0.5
    if scale is not None:
        if k is not None:
            # Keep this association: scale * (n / k) changes float bits and
            # the exception text for an empty source sample.
            scale = scale * n / k
        for node in betweenness:
            betweenness[node] *= scale
    return betweenness


def _betweenness_centrality_inproc(
    G,
    k=None,
    normalized=True,
    weight=None,
    endpoints=False,
    seed=None,
):
    """Owned Brandes for multigraphs and general Python weight values."""
    rng = _create_py_random_state(seed)
    n = len(G)
    betweenness = dict.fromkeys(G, 0.0)
    source_aware = _networkx_release() >= (3, 5)
    sampled_nodes = None
    if k is not None and not (source_aware and k == n):
        sampled_nodes = _betweenness_sampled_sources(
            G, rng, k, endpoints, normalized, source_aware
        )
    sources = G if sampled_nodes is None else sampled_nodes
    for source in sources:
        if weight is None:
            stack, predecessors, sigma, _ = _single_source_shortest_path_basic_local(
                G, source
            )
        else:
            stack, predecessors, sigma, _ = _single_source_betweenness_dijkstra(
                G, source, weight
            )
        if endpoints:
            _accumulate_endpoints_local(
                betweenness, stack, predecessors, sigma, source
            )
            continue
        delta = dict.fromkeys(stack, 0.0)
        while stack:
            node = stack.pop()
            coefficient = (1.0 + delta[node]) / sigma[node]
            for parent in predecessors[node]:
                delta[parent] += sigma[parent] * coefficient
            if node != source:
                betweenness[node] += delta[node]
    if source_aware:
        return _rescale_betweenness_local(
            betweenness, len(G), normalized=normalized, directed=G.is_directed(),
            endpoints=endpoints, sampled_nodes=sampled_nodes,
        )
    return _rescale_betweenness_legacy_local(
        betweenness, len(G), normalized=normalized, directed=G.is_directed(),
        endpoints=endpoints, k=k,
    )


def _compute_networkx_release():
    import importlib.metadata as _im
    import re

    try:
        ver = _im.version("networkx")
    except Exception:
        ver = str(getattr(_sys.modules.get("networkx"), "__version__", "3.6"))
    match = re.match(r"^(\d+)\.(\d+)", ver)
    if match is None:
        return (3, 6)
    return tuple(map(int, match.groups()))


_CACHED_NX_RELEASE = _compute_networkx_release()


def _networkx_release():
    """Major/minor of the actual oracle, including prerelease/dev versions."""
    return _CACHED_NX_RELEASE


_BETWEENNESS_RANDOM_CLASS = _random.Random
_BETWEENNESS_RANDOM_PROTOCOL = {
    name: getattr(_BETWEENNESS_RANDOM_CLASS, name)
    for name in ("sample", "_randbelow", "getrandbits", "random", "__getattribute__")
}


def _betweenness_uses_live_python_rows(
    G, weight, seed=None, k=None, *, normalized=True, endpoints=False
):
    """Keep Brandes providers on the caller's graph before taking a snapshot.

    Sampling and scalar/mapping hooks can change edges that later sources
    traverse. The standalone wrappers and backend admission share this check
    so a cached conversion cannot silently hide those changes.
    """
    # Endpoint truth is evaluated after each source traversal, while
    # normalization is evaluated only during the final rescale (and can be
    # skipped altogether for small graphs). Native bool extraction would
    # consume either provider once before Brandes even starts.
    if type(normalized) is not bool or type(endpoints) is not bool:
        return True
    if _weighted_query_uses_live_python_rows(G, weight):
        return True
    if weight is not None and type(weight) is not str:
        return True
    if k is not None:
        if type(k) not in (int, bool):
            return True
        if seed is None or seed is _random:
            seed = _random._inst
        if type(seed) is not int and (
            type(seed) is not _BETWEENNESS_RANDOM_CLASS
            or any(name in vars(seed) for name in _BETWEENNESS_RANDOM_PROTOCOL)
        ):
            return True
        if _random.Random is not _BETWEENNESS_RANDOM_CLASS or any(
            getattr(_BETWEENNESS_RANDOM_CLASS, name) is not method
            for name, method in _BETWEENNESS_RANDOM_PROTOCOL.items()
        ):
            return True
    if type(G) in _CONCRETE_FNX_GRAPH_TYPES:
        # Native scalar admission already checks exact arithmetic below. A
        # custom attribute factory still needs its public read protocol.
        # Node and edge Brandes initialize score dictionaries before their
        # searches. Label callbacks at that boundary can mutate the rows;
        # native result insertion would call them after computing stale
        # scores, with the graph still borrowed. The cached classifier reads
        # stored references only and leaves the first hash to the live solver.
        return (
            G.edge_attr_dict_factory is not dict
            or not _view_root_node_keys_are_stable(G, G.nodes_seq)
        )

    import networkx as nx

    if type(G) not in (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph):
        return True
    if "_graph" in vars(G) or type(G._node) is not dict or type(G._adj) is not dict:
        return True
    if type(G.graph) is not dict or any(type(attrs) is not dict for attrs in G._node.values()):
        return True
    multigraph = G.is_multigraph()
    for row in G._adj.values():
        if type(row) is not dict:
            return True
        for edge_data in row.values():
            if type(edge_data) is not dict:
                return True
            attributes = edge_data.values() if multigraph else (edge_data,)
            for attrs in attributes:
                if type(attrs) is not dict:
                    return True
                if weight is not None:
                    # Inspect only builtin dictionaries. Calling a provider's
                    # get method to decide whether to convert would itself
                    # move its read ahead of the Brandes traversal.
                    if any(type(key) not in (str, int, float, bool, type(None)) for key in attrs):
                        return True
                    value = attrs.get(weight, 1)
                    if type(value) not in (int, float, bool):
                        return True
                    if type(value) is float and not _math.isfinite(value):
                        return True
                    if type(value) is int and abs(value) > 2**53:
                        return True
    return False


def _forest_betweenness_centrality(G, normalized, endpoints=False, *, edges=False):
    """Count unique paths in a passive simple forest in O(V + E) work.

    Return ``None`` when the graph needs the general Brandes engine. Counts
    are for ordered endpoint pairs, just as Brandes accumulates them before
    rescaling. In a forest every shortest path is unique, so all intermediate
    Brandes values are integers. The size bound keeps their sums exactly
    representable as floats and preserves the final normalization bits.
    """
    if type(G) not in (Graph, _nx.Graph) or _connectivity_uses_live_python_rows(G):
        return None
    n = len(G)
    if n * n > 2**53 or (n and G.number_of_edges() >= n):
        return None

    nodes = list(G)
    index = {node: position for position, node in enumerate(nodes)}
    parents = [-1] * n
    subtree = [1] * n
    child_squares = [0] * n
    counts = [0.0] * n
    order = []
    neighbors = G.neighbors
    for root in range(n):
        if parents[root] != -1:
            continue
        # A sentinel distinct from every node index also detects root loops.
        parents[root] = -2
        start = len(order)
        order.append(root)
        cursor = start
        while cursor < len(order):
            node = order[cursor]
            cursor += 1
            for neighbor in neighbors(nodes[node]):
                target = index[neighbor]
                if target == parents[node]:
                    continue
                if parents[target] != -1:
                    return None
                parents[target] = node
                order.append(target)

        size = len(order) - start
        for cursor in range(len(order) - 1, start - 1, -1):
            node = order[cursor]
            branch = subtree[node]
            outside = size - branch
            if edges:
                # Removing the parent edge separates branch and outside.
                counts[node] = float(2 * branch * outside)
            else:
                # Removing the node partitions the other size-1 vertices.
                # Subtract pairs inside each branch from all ordered pairs.
                count = (size - 1) ** 2 - outside**2 - child_squares[node]
                if endpoints:
                    count += 2 * (size - 1)
                counts[node] = float(count)
            parent = parents[node]
            if parent >= 0:
                subtree[parent] += branch
                child_squares[parent] += branch * branch

    if edges:
        # Traversal parents need not follow public edge orientation or order,
        # especially when nodes from disconnected components are interleaved.
        scores = {}
        for source, target in G.edges():
            u, v = index[source], index[target]
            child = u if parents[u] == v else v
            scores[(source, target)] = counts[child]
    else:
        scores = dict(zip(nodes, counts))
    # Full-source rescaling is shared by all supported NetworkX releases.
    # Component sizes govern path counts; the entire graph size governs scale.
    return _rescale_betweenness_legacy_local(
        scores, n, normalized=normalized, directed=False,
        endpoints=edges or endpoints,
    )


def betweenness_centrality(
    G,
    k=None,
    normalized=True,
    weight=None,
    endpoints=False,
    seed=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Compute betweenness centrality for nodes."""
    # networkx's @py_random_state wraps its dispatcher, so the seed is
    # resolved - and an invalid one raises - before anything else. It is
    # only DRAWN from to sample k sources: with k=None it changes nothing,
    # and routing on `seed is not None` sent betweenness_centrality(G,
    # seed=1) to the Python port, 0.99x networkx where the same call without
    # the seed is 25.9x (br-r37-c1-quim8).
    rng = _create_py_random_state(seed)
    _validate_backend_dispatch_keywords("betweenness_centrality", backend, backend_kwargs)
    # Weight callbacks can mutate later rows through the caller's graph. A
    # conversion would disconnect those writes from Brandes, and collapsing
    # an undirected view of directed edges loses its per-endpoint weights.
    # The owned engine also preserves explicitly assigned private adjacency.
    if _betweenness_uses_live_python_rows(
        G, weight, rng, k, normalized=normalized, endpoints=endpoints
    ):
        return _betweenness_centrality_inproc(
            G, k=k, normalized=normalized, weight=weight,
            endpoints=endpoints, seed=rng,
        )
    if k is None and weight is None:
        forest = _forest_betweenness_centrality(G, normalized, endpoints)
        if forest is not None:
            return forest
    # br-r37-c1-y77dc: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    # NetworkX 3.4 applies one uniform sampled scale and still samples at
    # k == n. From 3.5, excluding endpoints treats sampled nodes separately.
    source_aware = k is None or _networkx_release() >= (3, 5)

    # br-r37-c1-7iiky: weighted betweenness (a string `weight` key) previously
    # delegated to networkx's single-threaded Python Brandes (~540ms on n=400).
    # Run the native weighted Brandes kernel (Dijkstra SSSP, parallel,
    # byte-exact) instead. Mirror the dijkstra/astar family's weight contract:
    # only the native path for a simple Graph/DiGraph whose `weight` values are
    # all finite, non-negative built-ins inside the exact integer envelope
    # (nx requires weights > 0 for betweenness). The shared live-dict checker
    # also rejects custom arithmetic, NaNs and oversized integer sums: the
    # old three store-only gates lost those distinctions during projection.
    # Other inputs retain their Python arithmetic in the owned Brandes path.
    # br-r37-c1-quim8: a k-sampled call takes it too, over the sources
    # networkx samples.
    if isinstance(weight, str) and not G.is_multigraph():
        if not _should_delegate_dijkstra_to_networkx(G, weight):
            _sync_rust_edge_attrs(G)
            if k is None or (source_aware and k == len(G)):
                return _raw_betweenness_centrality(
                    G,
                    k=None,
                    normalized=normalized,
                    weight=weight,
                    endpoints=endpoints,
                    seed=None,
                )
            sampled_nodes = _betweenness_sampled_sources(
                G, rng, k, endpoints, normalized, source_aware
            )
            return _betweenness_centrality_sampled_rust(
                G,
                sampled_nodes,
                normalized=normalized,
                endpoints=endpoints,
                weight=weight,
                source_aware=source_aware,
            )

    # br-r37-c1-8ox3z: k-sampled unweighted betweenness was the remaining common
    # slow path: fnx converted the whole graph to nx and ran pure-Python Brandes,
    # even though the native full Brandes kernel is already the fast/correct
    # substrate. Keep nx's exact source sampling semantics in Python, then run the
    # sampled source list through native Brandes with nx's sampled rescale.
    if k is not None and weight is None and not G.is_multigraph():
        if source_aware and k == len(G):
            return _raw_betweenness_centrality(
                G,
                k=None,
                normalized=normalized,
                weight=None,
                endpoints=endpoints,
                seed=None,
            )
        sampled_nodes = _betweenness_sampled_sources(
            G, rng, k, endpoints, normalized, source_aware
        )
        return _betweenness_centrality_sampled_rust(
            G,
            sampled_nodes,
            normalized=normalized,
            endpoints=endpoints,
            source_aware=source_aware,
        )

    if k is not None or weight is not None:
        return _betweenness_centrality_inproc(
            G,
            k=k,
            normalized=normalized,
            weight=weight,
            endpoints=endpoints,
            seed=seed,
        )

    return _raw_betweenness_centrality(
        G,
        k=k,
        normalized=normalized,
        weight=weight,
        endpoints=endpoints,
        seed=None,
    )


def _betweenness_sampled_sources(G, rng, k, endpoints, normalized, source_aware):
    """networkx's ``seed.sample(list(G.nodes()), k)`` for sampled betweenness."""
    sampled_nodes = rng.sample(list(G.nodes()), k)
    if not isinstance(sampled_nodes, list):
        # br-r37-c1-cdf1v: networkx's wrapper for a numpy RandomState
        # samples with rng.choice, an ndarray ('if not sampled_nodes'
        # raised); tolist() gives the node values back.
        sampled_nodes = sampled_nodes.tolist()
    if not sampled_nodes:
        if source_aware:
            scales = (len(G) if endpoints else len(G) - 1) >= 2
            message = "division by zero"
        else:
            scales = ((len(G) >= 2 if endpoints else len(G) > 2)
                      if normalized else not G.is_directed())
            message = "float division by zero"
        if scales:
            # Python raises before returning scores; Rust float division
            # would silently produce NaNs. The message also changed upstream.
            raise ZeroDivisionError(message)
    return sampled_nodes


def _voterank_can_snapshot(G, number_of_nodes):
    """Admit only unchanged native readers and callback-free node keys."""
    graph_type = type(G)
    if graph_type not in _CONCRETE_FNX_GRAPH_TYPES or type(number_of_nodes) not in (int, bool):
        return False
    readers = _VOTERANK_NATIVE_READERS[graph_type]
    namespace = vars(graph_type)
    if any(namespace.get(name) is not reader for name, reader in readers.items()):
        return False
    if _has_networkx_private_storage(G):
        return False
    storage = vars(G)
    if any(name in storage for name in (
        "__iter__", "__len__", "__getattribute__", "is_directed", "is_multigraph",
        "nbunch_iter", "number_of_nodes", "number_of_edges", "_native_node_keys",
    )):
        return False
    for name in ("nodes", "edges", "degree", "out_degree"):
        if name in storage and (
            f"_fnx_view_{name}_assigned" in storage
            or storage[name] is not storage.get(f"_fnx_view_{name}")
        ):
            return False
    # The native key tuple only returns stored references. Inspect their exact
    # types without hashing: a custom node hash can change a later round's rows.
    return all(
        type(node) in (str, int, float, bool, type(None))
        for node in readers["_native_node_keys"](G)
    )


def _voterank_live_rounds(G, number_of_nodes, avg_degree):
    """Run elections with public node, edge and graph-kind readers per round."""
    vote_rank = {node: [0, 1] for node in G.nodes()}
    influential_nodes = []
    for _ in range(number_of_nodes):
        for node in G.nodes():
            vote_rank[node][0] = 0
        for source, neighbor in G.edges():
            vote_rank[source][0] += vote_rank[neighbor][1]
            if not G.is_directed():
                vote_rank[neighbor][0] += vote_rank[source][1]
        for node in influential_nodes:
            vote_rank[node][0] = 0
        winner = max(G.nodes, key=lambda node: vote_rank[node][0])
        if vote_rank[winner][0] == 0:
            return influential_nodes
        influential_nodes.append(winner)
        vote_rank[winner] = [0, 0]
        for _, neighbor in G.edges(winner):
            # Keep the decrement visible before clamping. A node's hash can
            # change later rows between these two accesses to its vote state.
            vote_rank[neighbor][1] -= 1 / avg_degree
            vote_rank[neighbor][1] = max(vote_rank[neighbor][1], 0)
    return influential_nodes


def voterank(G, number_of_nodes=None, *, backend=None, **backend_kwargs):
    """Select influential spreaders using VoteRank.

    Matches networkx's tie-breaking rule — ``max(G.nodes, key=score)``
    returns the first-iterated node with the maximum score, which on
    e.g. karate_club_graph means the lowest-labelled node wins a tie.
    The previous fnx path forwarded to the Rust helper whose internal
    tie-break ordered ties by a different criterion, so elections
    after the top few seeds diverged from networkx.

    Ordinary native graphs reuse a node/edge snapshot to avoid repeated
    boundary crossings. Views and user-provided readers stay live: degree
    normalization happens before the first election, and later elections
    observe changes made by node, edge and graph-kind providers.
    """
    _validate_backend_dispatch_keywords("voterank", backend, backend_kwargs)

    influential_nodes = []
    if len(G) == 0:
        return influential_nodes
    if number_of_nodes is None or number_of_nodes > len(G):
        number_of_nodes = len(G)

    snapshot = _voterank_can_snapshot(G, number_of_nodes)
    is_directed = G.is_directed()
    if is_directed:
        avg_degree = sum(deg for _, deg in G.out_degree()) / len(G)
    else:
        avg_degree = sum(deg for _, deg in G.degree()) / len(G)
    if not snapshot:
        return _voterank_live_rounds(G, number_of_nodes, avg_degree)

    nodes_snapshot = list(G.nodes())
    edges_snapshot = list(G.edges())
    if is_directed:
        # For directed voterank, ``G.edges(winner)`` yields out-edges,
        # which is the set we decrement.
        out_neighbours = {n: [] for n in nodes_snapshot}
        for u, v in edges_snapshot:
            out_neighbours[u].append(v)
    else:
        # Undirected: ``G.edges(winner)`` yields all incident edges.
        out_neighbours = {n: [] for n in nodes_snapshot}
        for u, v in edges_snapshot:
            out_neighbours[u].append(v)
            out_neighbours[v].append(u)

    vote_rank = {n: [0, 1] for n in nodes_snapshot}
    for _ in range(number_of_nodes):
        for n in nodes_snapshot:
            vote_rank[n][0] = 0
        for u, v in edges_snapshot:
            vote_rank[u][0] += vote_rank[v][1]
            if not is_directed:
                vote_rank[v][0] += vote_rank[u][1]
        for n in influential_nodes:
            vote_rank[n][0] = 0
        # Tie-break matches nx's max() over G.nodes iteration order
        # by walking the snapshot in the same order.
        winner = nodes_snapshot[0]
        winner_score = vote_rank[winner][0]
        for n in nodes_snapshot:
            score = vote_rank[n][0]
            if score > winner_score:
                winner = n
                winner_score = score
        if winner_score == 0:
            return influential_nodes
        influential_nodes.append(winner)
        vote_rank[winner] = [0, 0]
        decrement = 1 / avg_degree
        for nbr in out_neighbours[winner]:
            new_w = vote_rank[nbr][1] - decrement
            vote_rank[nbr][1] = new_w if new_w >= 0 else 0
    return influential_nodes


# Algorithm functions — clustering
from franken_networkx._fnx import (
    average_clustering as _raw_average_clustering,
    clustering as _raw_clustering,
    find_cliques as _raw_find_cliques,
    square_clustering,
    transitivity as _raw_transitivity,
    triangles as _raw_triangles,
    triangles_and_degrees_for as _native_triangles_and_degrees_for,
    directed_triangles_and_degrees_for as _native_directed_triangles_and_degrees_for,
)

try:
    from franken_networkx._fnx import (
        find_cliques_adjacency_sets as _raw_find_cliques_adjacency_sets,
    )
except ImportError:
    _raw_find_cliques_adjacency_sets = None

# Algorithm functions — matching
from franken_networkx._fnx import (
    max_weight_matching as _raw_max_weight_matching,
    maximal_matching as _raw_maximal_matching,
    min_edge_cover as _raw_min_edge_cover,
    min_weight_matching as _raw_min_weight_matching,
)


def maximal_matching(G):
    """Find a maximal matching in the graph.

    A matching is maximal if there is no edge that can be added that
    won't conflict with existing edges in the matching.

    br-r37-c1-2dwen: nx is decorated with
    ``@not_implemented_for('multigraph')`` outer and
    ``@not_implemented_for('directed')`` inner — the inner runs
    first, so MultiDiGraph yields the 'directed' message. Mirror
    that ordering: directed check fires first.
    """
    # br-r37-c1-nwkg0: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-2dwen: nx's @not_implemented_for decorators apply
    # ``multigraph`` outer, ``directed`` inner — inner fires first,
    # so MultiDiGraph yields the 'directed' message.
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    return _raw_maximal_matching(G)


def min_weight_matching(G, weight="weight", *, backend=None, **backend_kwargs):
    """Compute a minimum-weight matching in the graph.

    Returns a set of edges (2-tuples).

    br-r37-c1-fs3bl: same family pattern as br-r37-c1-kpnc8
    (max_weight_matching). The Rust binding returned matched pairs
    with different tuple directions than nx — the matching choice
    itself was correct (same nodes paired), but per-pair tuples
    flipped (e.g. ``(d, e)`` vs ``(e, d)``). Drop-in code comparing
    the result against a reference set broke. Delegate to nx so the
    chosen matching and per-pair tuple direction match nx exactly.

    br-r37-c1-gt95l: nx's ``min_weight_matching`` carries the same
    ``@not_implemented_for("multigraph")`` / ``directed`` decorators
    as ``max_weight_matching`` and raises NetworkXNotImplemented on
    those input types. Previously fnx silently collapsed parallel
    edges (taking the *minimum* per pair) and returned a matching —
    a fnx-only convenience that masked nx's documented contract.
    Sister of br-r37-c1-mwm-mg (which fixed max_weight_matching);
    mirror the same eager rejection here.
    """
    _validate_backend_dispatch_keywords("min_weight_matching", backend, backend_kwargs)
    # Check directed first to match nx's decorator ordering.
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    # Ordinary storage can invert weights into a native graph while retaining
    # edge insertion order, which controls blossom tie-breaking and pair
    # orientation. Observable readers must keep the reference read boundary.
    if _weighted_matching_uses_live_python_rows(G, weight, True):
        # The reference body owns edge-view iteration and inversion order.
        # A provider can change later weights during either pass, so neither
        # materializing its edges nor converting G first is equivalent.
        from .matching import _upstream_body

        try:
            return _upstream_body("min_weight_matching")(G, weight=weight)
        except Exception as exc:
            _raise_translated_networkx_exception(exc)
    if len(G.edges) == 0:
        native = _max_weight_matching_native(G, True, weight, min_weight=True)
        if native is not None:
            return native
        return max_weight_matching(G, maxcardinality=True, weight=weight)
    g_edges = list(G.edges(data=weight, default=1))
    max_weight = 1 + max(w for _, _, w in g_edges)
    inverted = Graph()
    inverted.add_weighted_edges_from(((u, v, max_weight - w) for u, v, w in g_edges), weight=weight)
    native = _max_weight_matching_native(inverted, True, weight, min_weight=True)
    if native is not None:
        return native
    return _max_weight_matching_structural_nx(
        inverted, maxcardinality=True, weight=weight
    )


_min_weight_matching_impl = min_weight_matching


def _weighted_matching_uses_live_python_rows(G, weight, maxcardinality=False):
    """Reject observable readers before freezing a blossom problem.

    Edge providers, numeric protocols and truth callbacks can change later
    weights. Admission inspects their types without consuming them; ordinary
    native and NetworkX graphs retain the existing indexed blossom kernel.
    """
    if (
        type(weight) is not str
        or type(maxcardinality) not in (bool, int, float, type(None))
    ):
        return True
    if type(G) is Graph:
        if (
            not _greedy_color_native_graph(G)
            or G.edge_attr_dict_factory is not dict
            or not _view_root_node_keys_are_stable(G, G.nodes_seq)
        ):
            return True
    elif type(G) is _nx.Graph:
        if _weighted_query_uses_live_python_rows(G, weight) or any(
            name in vars(G)
            for name in (
                "neighbors", "__iter__", "__getitem__", "__len__",
                "number_of_nodes", "number_of_edges",
            )
        ):
            return True
    else:
        return True

    # Do not call get() on a custom mapping or on a dictionary containing
    # custom keys: a colliding key's equality is itself an observable reader.
    # These checks also admit owned write-watched native dictionaries whose
    # read methods are the builtin dict implementations.
    plain_keys = (str, int, float, bool, type(None))
    for row in G.adj.values():
        for attrs in row.values():
            if not _attr_dict_has_plain_reads(attrs) or any(
                type(key) not in plain_keys for key in attrs
            ):
                return True
            if type(attrs.get(weight, 1)) not in (int, float, bool):
                return True
    return False


def _max_weight_matching_native(G, maxcardinality, weight, min_weight=False):
    """networkx's ``max_weight_matching`` through the native port (1g0lj.1).

    ``networkx_max_weight_matching_mate`` repeats networkx's blossom
    algorithm step for step over ``list(G)`` positions and ``G.neighbors``
    order and returns its ``mate`` dict items in insertion order; this is
    networkx's ``matching_dict_to_set`` over them, so the matching and every
    pair's direction match. Returns None, for networkx's own code to run,
    where f64 arithmetic would not equal networkx's: a weight that is not an
    int or a finite float, or an int beyond 2**48.
    """
    if _weighted_matching_uses_live_python_rows(G, weight, maxcardinality):
        return None
    nodes = list(G)
    index = {n: i for i, n in enumerate(nodes)}
    adjacency = []
    for u in nodes:
        row = []
        for v, d in G.adj[u].items():
            w = d.get(weight, 1)
            kind = type(w)
            if kind is float:
                if not _math.isfinite(w):
                    return None
            elif (kind is int or kind is bool) and -(2**48) <= w <= 2**48:
                w = float(w)
            else:
                return None
            row.append((index[v], w))
        adjacency.append(row)
    edges = set()
    for u, v in _raw_networkx_max_weight_matching_mate(
        adjacency, bool(maxcardinality), bool(min_weight)
    ):
        edge = (nodes[u], nodes[v])
        if (edge[1], edge[0]) in edges or edge in edges:
            continue
        edges.add(edge)
    return edges


def _max_weight_matching_structural_nx(G, maxcardinality, weight):
    """Run the reference blossom body on the caller's original graph."""
    from .matching import _upstream_body

    try:
        return _upstream_body("max_weight_matching")(
            G, maxcardinality=maxcardinality, weight=weight
        )
    except Exception as exc:
        _raise_translated_networkx_exception(exc)


def max_weight_matching(G, maxcardinality=False, weight="weight", *, backend=None, **backend_kwargs):
    """Compute a maximum-weight matching in the graph.

    Returns a set of edges (2-tuples).

    br-r37-c1-kpnc8: the Rust binding's matching returned tuples in a
    different direction than nx (e.g. (u, v) where nx returns (v, u))
    and on graphs with multiple equally-optimal matchings, picked a
    different valid choice from nx's DFS-augmenting-path traversal.
    Drop-in code that compared the matching against a reference set
    of (u, v) pairs broke. Delegate to nx so the chosen matching and
    the per-pair tuple direction match nx's contract exactly.

    br-r37-c1-mwm-mg: nx's ``max_weight_matching`` carries
    ``@not_implemented_for("multigraph")`` and raises
    ``NetworkXNotImplemented`` on MultiGraph input.  Previously
    fnx silently collapsed parallel edges (taking the max
    weight per pair) and returned a matching — a fnx-only
    "convenience" that masked nx's documented contract.
    Drop-in callers expecting nx's NetworkXNotImplemented saw
    a working result on fnx.  Sister of the recent namespace-
    parity family — this is a behavioural-parity sister.
    Mirror nx's eager rejection.
    """
    _validate_backend_dispatch_keywords("max_weight_matching", backend, backend_kwargs)
    # Check directed first (matches nx's @not_implemented_for
    # decorator ordering: ``directed`` decorator was applied last,
    # so it fires first when both directed AND multigraph apply).
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    native = _max_weight_matching_native(G, maxcardinality, weight)
    if native is not None:
        return native
    return _max_weight_matching_structural_nx(
        G, maxcardinality=maxcardinality, weight=weight
    )


_max_weight_matching_impl = max_weight_matching


def min_edge_cover(G, matching_algorithm=None, *, backend=None, **backend_kwargs):
    """Return a minimum edge cover of the graph.

    Parameters
    ----------
    G : graph
        An undirected graph (raises for directed/multigraph).
    matching_algorithm : function, optional
        A function taking ``G`` and returning either a set of 2-tuples
        (matching edges) or a dict mapping each matched node to its
        mate. Defaults to :func:`max_weight_matching` with
        ``maxcardinality=True``.

    Returns
    -------
    set
        _Set of edges forming a minimum edge cover. Bipartite matching
        algorithms (dict-returning) produce both ``(u, v)`` and
        ``(v, u)`` directions per edge, matching nx's contract.
    """
    _validate_backend_dispatch_keywords("min_edge_cover", backend, backend_kwargs)
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    if len(G) == 0:
        # There is nothing to cover; a supplied matcher must not run.
        return set()
    # br-r37-c1-mec-iso: nx raises ``NetworkXException`` (not
    # NetworkXError) the moment any node has degree 0 — covering
    # both "no edges with isolated nodes" and "some edges but at
    # least one isolated node."  fnx's previous guard only caught
    # the former and used the wrong typed error class; the latter
    # leaked an uncaught ``StopIteration`` from ``next(nbrs)``
    # inside the uncovered loop below, which is doubly bad —
    # generic Python exception, no message, callers using
    # ``except NetworkXException:`` (the documented contract)
    # silently fail to catch it.
    if any(d == 0 for _, d in G.degree()):
        raise NetworkXException(
            "Graph has a node with no edge incident on it, "
            "so no edge cover exists."
        )

    if matching_algorithm is None:
        matching = max_weight_matching(G, maxcardinality=True)
    else:
        matching = matching_algorithm(G)

    try:
        # bipartite algos return dict — convert
        min_cover = set(matching.items())
        bipartite_cover = True
    except AttributeError:
        # A set-returning matcher owns this result. Complete that same set,
        # preserving its identity and any custom mutation protocol.
        min_cover = matching
        bipartite_cover = False

    from franken_networkx.utils import arbitrary_element

    covered = {u for e in min_cover for u in e}
    uncovered = set(G) - covered
    for v in uncovered:
        # Public adjacency can be supplied independently of neighbors().
        # The owned helper also preserves rejection of iterator-only rows.
        u = arbitrary_element(G[v])
        min_cover.add((u, v))
        if bipartite_cover:
            min_cover.add((v, u))
    return min_cover


# Algorithm functions — flow
from franken_networkx._fnx import (
    maximum_flow as _raw_maximum_flow,
    maximum_flow_value as _raw_maximum_flow_value,
    minimum_cut as _minimum_cut_raw,
    minimum_cut_value as _minimum_cut_value_raw,
)


def _all_flow_caps_integral(G, capacity):
    """Return True when every edge in G has an integer capacity under
    the given attr name (or the default 1). Used to decide whether the
    flow result can be coerced back to int for nx-type parity
    (br-flowt).
    """
    import numbers as _numbers
    for _, _, data in G.edges(data=True):
        val = data.get(capacity, 1) if isinstance(data, dict) else 1
        # br-r37-c1-31tby: ``isinstance(x, numbers.Integral)`` is an ABC check
        # (~5x a concrete isinstance and a major cost when this scans the whole
        # flow graph on every max_flow call). Python ``int`` is the overwhelming
        # capacity type — short-circuit it before paying the ABC machinery; the
        # ABC fallback preserves parity for numpy ints / other Integral types.
        if type(val) is int:
            continue
        if not isinstance(val, _numbers.Integral):
            return False
    return True


def _coerce_flow_value(value, all_int):
    # NetworkX initializes a zero flow/cut as an integer even when every
    # capacity is a float.  Non-zero values retain the capacity's float type,
    # while integral-capacity inputs retain the existing integer coercion.
    if isinstance(value, float) and value.is_integer() and (all_int or value == 0.0):
        return int(value)
    return value


def _coerce_flow_dict(flow_dict, all_int):
    if not all_int:
        return flow_dict
    out = {}
    for u, inner in flow_dict.items():
        out[u] = {v: _coerce_flow_value(w, True) for v, w in inner.items()}
    return out




def _flow_has_infinite_capacity(flowG, capacity):
    """br-flowinf: the Rust max-flow residual-network builder treated
    missing / +inf edge capacities as effectively 1 (or 0), so any
    graph with an uncapacitated edge had its max-flow value silently
    undervalued (e.g. s->a(cap=5)->t(no cap) returned 1 instead of 5).
    Detect that case up-front and route to nx for correctness. Negative
    capacities also need the nx path because the native high-level flow
    wrappers treat them as augmentable unit edges instead of zero-capacity
    edges.
    """
    import math as _math
    import numbers as _numbers
    for _, _, attrs in flowG.edges(data=True):
        cap = attrs.get(capacity, float("inf"))
        # br-r37-c1-31tby: fast-path the concrete numeric types so the per-edge
        # scan avoids the ``numbers.Real`` ABC isinstance (hit on every max_flow
        # call over the whole flow graph). A finite non-negative int/float passes
        # immediately; everything else falls to the exact (slower) checks.
        tc = type(cap)
        if tc is int:
            if cap < 0:
                return True
            continue
        if tc is float:
            if cap < 0.0 or _math.isinf(cap) or _math.isnan(cap):
                return True
            continue
        if cap is None:
            return True
        if not isinstance(cap, _numbers.Real):
            return True
        cap_f = float(cap)
        if _math.isinf(cap_f) or _math.isnan(cap_f) or cap_f < 0:
            return True
    return False


def _flow_caps_summary(flowG, capacity):
    """Select an exact native flow domain and output type in one edge scan.

    Returns ``(needs_nx, all_int)``:

    * Native capacities are finite, nonnegative builtin int, float, or
      bool values. Fractions, Decimals, numeric subclasses, missing values,
      and other domains stay in Python so conversion cannot change their
      arithmetic, exceptions, or result types.
    * The sum of integer capacities bounds integral excess and, for
      directed graphs, opposing-arc residual capacity. An undirected edge
      has capacity in both directions, so twice that sum is a safe bound.
      Keep the bound within i64 before calling the native preflow kernel:
      its overflow fallback uses floats and would silently round integers.
      This bound is independent of f64's exact-integer range; large i64
      flows remain integers through the native binding.
    * ``all_int`` is consumed only on the native path. A builtin float
      capacity makes it False even if that float has an integral value.
    """
    import math as _math
    if type(capacity) is not str:
        # networkx accepts any hashable attribute key (``capacity=0``); the
        # native kernels read string names only. A str subclass may also
        # expose observable hashing or equality during capacity lookup.
        return True, False
    all_int = True
    integer_capacity_sum = 0
    integer_capacity_limit = (1 << 63) - 1
    if not flowG.is_directed():
        integer_capacity_limit //= 2
    for _u, _v, attrs in flowG.edges(data=True):
        # Admission must not consume a capacity provider before the residual
        # builder does. Even dict.get can invoke a custom key's equality on
        # a hash collision, so inspect key types before reading the value.
        if not _attr_dict_has_plain_reads(attrs) or any(
            type(key) is not str for key in attrs
        ):
            return True, all_int
        cap = attrs.get(capacity, None)
        tc = type(cap)
        if tc is int or tc is bool:
            if cap < 0:
                return True, all_int
            integer_capacity_sum += cap
            if integer_capacity_sum > integer_capacity_limit:
                return True, all_int
            continue
        if tc is float:
            if cap < 0.0 or _math.isinf(cap) or _math.isnan(cap):
                return True, all_int
            all_int = False  # a finite non-negative float is not Integral
            continue
        return True, all_int
    return False, all_int


def _flow_uses_live_python_rows(flowG, capacity, source=None, target=None):
    """Keep caller graph protocols intact before choosing a native route.

    Views can carry stale materialization caches after an escaped edge dict
    is changed through a builtin dict method. Foreign graphs, subclasses and
    assigned private rows may expose capacity providers whose reads mutate
    the input. The owned residual builder must observe those original rows;
    converting them first silently replaces the providers with snapshots.
    Custom node and endpoint hashes must also run in the Python solver's
    read order, where their mutations can affect the residual being built.
    """
    if (
        type(capacity) is not str
        or not _view_filter_node_key_is_stable(source)
        or not _view_filter_node_key_is_stable(target)
        or _connectivity_readers_changed(type(flowG))
    ):
        return True
    if type(flowG) not in (Graph, DiGraph, _nx.Graph, _nx.DiGraph):
        return True

    # Inspect storage and descriptor identity without invoking public readers.
    # A method or view supplied by the caller must reach the residual builder.
    storage = vars(flowG)
    if "_graph" in storage or any(
        name in storage
        for name in (
            "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
            "nbunch_iter", "neighbors", "adjacency", "__iter__", "__getitem__",
            "__len__", "__contains__",
        )
    ):
        return True
    if type(flowG) in (Graph, DiGraph):
        if (
            _has_networkx_private_storage(flowG)
            or flowG.edge_attr_dict_factory is not dict
            or not _view_root_node_keys_are_stable(flowG, flowG.nodes_seq)
            or _graph_has_row_key_aliases(flowG)
        ):
            return True
        directed = type(flowG) is DiGraph
        cached = storage.get(_DESCRIPTOR_CACHED_VIEWS, ())
        view_types = (
            ("edges", _DiGraphEdgeView if directed else _fnx.EdgeView),
            ("nodes", _fnx.DiNodeView if directed else _fnx.NodeView),
            (
                "adj",
                _DIGRAPH_NATIVE_LEN_ADJ_VIEW if directed else _GRAPH_NATIVE_LEN_ADJ_VIEW,
            ),
        )
        if directed:
            view_types += (("succ", AdjacencyView), ("pred", AdjacencyView))
        for name, view_type in view_types:
            if name not in storage:
                continue
            view = storage[name]
            if (
                name not in cached
                or type(view) is not view_type
                or view is not storage.get("_fnx_view_" + name)
            ):
                return True
            if name == "edges" and directed and view._graph is not flowG:
                return True
            if name in ("adj", "succ", "pred") and view._fnx_owner is not flowG:
                return True
        return False

    # Ordinary NetworkX storage can still use the native kernel. Inspect types
    # before values so this decision cannot invoke an attribute provider.
    nodes = storage.get("_node")
    adjacency = storage.get("_adj")
    directed = type(flowG) is _nx.DiGraph
    predecessors = storage.get("_pred") if directed else adjacency
    if (
        type(nodes) is not dict
        or type(adjacency) is not dict
        or type(predecessors) is not dict
        or type(flowG.graph) is not dict
        or (directed and storage.get("_succ") is not adjacency)
        or any(type(node) not in (str, int, float, bool) for node in nodes)
        or any(type(attrs) is not dict for attrs in nodes.values())
    ):
        return True
    for rows in (adjacency, predecessors):
        if any(type(node) not in (str, int, float, bool) for node in rows):
            return True
        for row in rows.values():
            if type(row) is not dict:
                return True
            for neighbor, attrs in row.items():
                if (
                    type(neighbor) not in (str, int, float, bool)
                    or neighbor not in nodes
                    or type(attrs) is not dict
                    or any(type(key) is not str for key in attrs)
                    or type(attrs.get(capacity, None)) not in (int, float, bool, type(None))
                ):
                    return True
    for name, rows in (("adj", adjacency), ("succ", adjacency), ("pred", predecessors)):
        if name in storage:
            view = storage[name]
            if (
                type(view) is not _nx.classes.coreviews.AdjacencyView
                or view._atlas is not rows
            ):
                return True
    if "nodes" in storage:
        view = storage["nodes"]
        if type(view) is not _nx.classes.reportviews.NodeView or view._nodes is not nodes:
            return True
    if "edges" in storage:
        view = storage["edges"]
        edge_type = (
            _nx.classes.reportviews.OutEdgeView
            if directed else _nx.classes.reportviews.EdgeView
        )
        if (
            type(view) is not edge_type
            or view._graph is not flowG
            or view._adjdict is not adjacency
        ):
            return True
    return False


def _flow_has_exact_edmonds_karp_capacities(flowG, capacity, s=None, t=None):
    """Admit capacity snapshots for the f64 Edmonds--Karp cut kernel.

    The native preflow route preserves large i64 integers, but the explicitly
    selected Edmonds--Karp kernel stores capacities as f64. Its cut partition
    can change when distinct capacities round to a tie. Bound twice the sum
    of nonnegative builtin integer capacities so every residual value stays
    exactly representable, including undirected reverse arcs.
    """
    if _flow_uses_live_python_rows(flowG, capacity, s, t):
        return False
    capacity_total = 0
    for source, target, attrs in flowG.edges(data=True):
        if source == target:
            continue
        # A native graph can still hold a caller-owned attribute dictionary.
        # Leave its reads and custom keys to the residual builder.
        if not _attr_dict_has_plain_reads(attrs) or any(
            type(key) is not str for key in attrs
        ):
            return False
        value = attrs.get(capacity)
        if type(value) is not int or value < 0:
            return False
        capacity_total += value
        if capacity_total > (1 << 52):
            return False
    return True


def _reject_multigraph_flow(flowG):
    if flowG.is_multigraph():
        raise NetworkXError("MultiGraph and MultiDiGraph not supported (yet).")


def _check_flow_endpoints(flowG, source, sink):
    """Raise nx-shaped NetworkXError when source/sink isn't in the graph.

    br-r37-c1-uvkmm: the raw flow bindings raise NetworkXError(
    "node str:1:s not in graph") — the Rust binding's typed-node
    representation (type:lineage:value) leaks instead of the bare
    value nx uses ("node s not in graph"). Pre-check at the Python
    boundary so every flow wrapper (maximum_flow / maximum_flow_value
    / minimum_cut / minimum_cut_value) raises the same message nx
    raises, regardless of whether it falls to the raw or nx path.
    """
    if source not in flowG:
        raise NetworkXError(f"node {source} not in graph")
    if sink not in flowG:
        raise NetworkXError(f"node {sink} not in graph")


def _flow_residual_inproc(
    flowG, source, target, capacity, flow_func, kwargs, value_only, cut
):
    """Run the selected residual solver on the original graph.

    The Python solvers retain exact capacities (including arbitrary integers,
    Fraction, and Decimal) and can reuse a caller-owned residual network. Do
    not copy either graph: callbacks and residual attributes are observable.
    """
    from franken_networkx.flow import preflow_push

    if flow_func is None:
        if kwargs:
            raise NetworkXError(
                "You have to explicitly set a flow_func if you need to pass "
                "parameters via kwargs."
            )
        flow_func = preflow_push
    _validate_flow_func_selector(flow_func)
    if (
        cut
        and "cutoff" in kwargs
        and (
            flow_func is preflow_push
            or flow_func is _nx.algorithms.flow.preflow_push
        )
    ):
        raise NetworkXError("cutoff should not be specified.")
    try:
        return flow_func(
            flowG, source, target, capacity=capacity, value_only=value_only, **kwargs
        )
    except Exception as exc:
        _raise_translated_networkx_exception(exc)


def _maximum_flow_inproc(flowG, _s, _t, capacity="capacity", flow_func=None, **kwargs):
    from franken_networkx.flow import build_flow_dict

    residual = _flow_residual_inproc(
        flowG, _s, _t, capacity, flow_func, kwargs, False, False
    )
    return residual.graph["flow_value"], build_flow_dict(flowG, residual)


def _maximum_flow_value_inproc(flowG, _s, _t, capacity="capacity", flow_func=None, **kwargs):
    residual = _flow_residual_inproc(
        flowG, _s, _t, capacity, flow_func, kwargs, True, False
    )
    return residual.graph["flow_value"]


def maximum_flow(flowG, _s, _t, capacity="capacity", flow_func=None, *, backend=None, **kwargs):
    """Compute the maximum flow and flow dict between ``_s`` and ``_t``.

    Native preflow preserves Python int/float arithmetic in both the
    value and flow dictionary. Capacities outside its exact numeric
    domain stay in Python, retaining arbitrary integer precision and
    the arithmetic of Fraction, Decimal, and custom numeric types.
    """
    _validate_backend_dispatch_keywords("maximum_flow", backend, {})
    # A supplied solver owns the graph contract, including validation and
    # live mutations. Coercing first snapshots NetworkX graphs and views,
    # and can substitute a shallow copy's owner for the caller's graph.
    if (
        flow_func is not None
        or kwargs
        or _flow_uses_live_python_rows(flowG, capacity, _s, _t)
    ):
        return _maximum_flow_inproc(
            flowG, _s, _t, capacity=capacity,
            flow_func=flow_func, **kwargs,
        )
    # br-r37-c1-0555d: accept nx-typed inputs.
    flowG = _coerce_arg_to_fnx_graph(flowG)
    _reject_multigraph_flow(flowG)
    _check_flow_endpoints(flowG, _s, _t)
    # br-r37-c1-31tby: one edge scan yields both the route-to-nx decision
    # and the int-coercion flag (was two full-graph scans).
    needs_nx, all_int = _flow_caps_summary(flowG, capacity)
    if needs_nx:
        return _maximum_flow_inproc(
            flowG, _s, _t, capacity=capacity,
            flow_func=flow_func, **kwargs,
        )
    _sync_rust_edge_attrs(flowG, edge_only=True)
    flow_value, flow_dict = _raw_maximum_flow(flowG, _s, _t, capacity)
    return _coerce_flow_value(flow_value, all_int), _coerce_flow_dict(flow_dict, all_int)


def maximum_flow_value(flowG, _s, _t, capacity="capacity", flow_func=None, *, backend=None, **kwargs):
    """Return just the max-flow value. nx-int parity when all caps int."""
    _validate_backend_dispatch_keywords("maximum_flow_value", backend, {})
    if (
        flow_func is not None
        or kwargs
        or _flow_uses_live_python_rows(flowG, capacity, _s, _t)
    ):
        return _maximum_flow_value_inproc(
            flowG, _s, _t, capacity=capacity,
            flow_func=flow_func, **kwargs,
        )
    # br-r37-c1-0555d: accept nx-typed inputs.
    flowG = _coerce_arg_to_fnx_graph(flowG)
    _reject_multigraph_flow(flowG)
    _check_flow_endpoints(flowG, _s, _t)
    # br-r37-c1-31tby: single fused capacity scan.
    needs_nx, all_int = _flow_caps_summary(flowG, capacity)
    if needs_nx:
        return _maximum_flow_value_inproc(
            flowG, _s, _t, capacity=capacity,
            flow_func=flow_func, **kwargs,
        )
    _sync_rust_edge_attrs(flowG, edge_only=True)
    return _coerce_flow_value(
        _raw_maximum_flow_value(flowG, _s, _t, capacity),
        all_int,
    )


def _validate_flow_func_selector(flow_func):
    if flow_func is not None and not callable(flow_func):
        raise NetworkXError("flow_func has to be callable.")
    return flow_func




















def _minimum_cut_inproc(flowG, _s, _t, capacity="capacity", flow_func=None, **kwargs):
    residual = _flow_residual_inproc(
        flowG, _s, _t, capacity, flow_func, kwargs, True, True
    )
    # A value-only preflow can retain excess away from the sink. The sink side
    # is therefore all nodes that can still reach t across unsaturated arcs,
    # rather than the complement of a forward walk from s. This also places
    # disconnected nodes on NetworkX's source side. Inspect the residual in
    # place without removing/re-adding edges, which would invalidate held
    # attribute dictionaries and reorder a caller-supplied residual.
    sink_side = {_t}
    frontier = [_t]
    predecessors = residual.pred
    while frontier:
        node = frontier.pop()
        for predecessor, attrs in predecessors[node].items():
            if (
                predecessor not in sink_side
                and attrs["flow"] != attrs["capacity"]
            ):
                sink_side.add(predecessor)
                frontier.append(predecessor)
    return residual.graph["flow_value"], (set(flowG) - sink_side, sink_side)
