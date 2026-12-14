

def tree_data(G, root, ident="id", children="children"):
    """Serialize a rooted directed tree to nested data."""
    if G.number_of_nodes() != G.number_of_edges() + 1:
        raise TypeError("G is not a tree.")
    if not G.is_directed():
        raise TypeError("G is not directed.")

    # br-r37-c1-treedatabulk: snapshot the successor adjacency (and node attrs)
    # in ONE native crossing each, then run BOTH the weakly-connected validation
    # and the nested-payload build off those snapshots — instead of a per-node
    # ``list(G[node])`` AdjacencyView crossing + ``{**G.nodes[child]}`` AtlasView
    # crossing for every node (the build) AND a per-node ``G[node]`` /
    # ``G.predecessors`` crossing for every node (the weakly-connected DFS), which
    # together dominated vs nx's plain dict access. The predecessor adjacency is
    # the cheap O(E) transpose of the successor snapshot (no extra crossing).
    # Pinned 0.40x -> ~2.4x, byte-exact incl id/children attr-key collisions,
    # custom ident/children kwargs, and the not-a-tree/undirected/disconnected
    # error contracts (700/700). Exact ``DiGraph`` only; subclasses / MultiDiGraph
    # keep the per-node view path.
    if type(G) is DiGraph:
        _adj = {node: list(neighbors) for node, neighbors in G.adjacency()}
        _pred = {node: [] for node in _adj}
        for _u, _vs in _adj.items():
            for _v in _vs:
                _pred[_v].append(_u)
        _nodes = list(_adj)
        if _nodes:
            _seen = {_nodes[0]}
            _stack = [_nodes[0]]
            while _stack:
                _n = _stack.pop()
                for _nb in _itertools.chain(_adj[_n], _pred[_n]):
                    if _nb not in _seen:
                        _seen.add(_nb)
                        _stack.append(_nb)
            _connected = len(_seen) == len(_nodes)
        else:
            _connected = False
        if not _connected:
            raise TypeError("G is not weakly connected.")
        if ident == children:
            raise NetworkXError(
                "The values for `id` and `children` must be different."
            )
        _node_attrs = dict(G.nodes(data=True))

        def add_children(node):
            child_nodes = _adj[node]
            if not child_nodes:
                return []
            payload = []
            for child in child_nodes:
                child_payload = {**_node_attrs[child], ident: child}
                nested = add_children(child)
                if nested:
                    child_payload[children] = nested
                payload.append(child_payload)
            return payload

        return {**_node_attrs[root], ident: root, children: add_children(root)}

    if not _tree_data_is_weakly_connected(G):
        raise TypeError("G is not weakly connected.")
    if ident == children:
        raise NetworkXError("The values for `id` and `children` must be different.")

    def add_children(node):
        child_nodes = list(G[node])
        if not child_nodes:
            return []
        payload = []
        for child in child_nodes:
            child_payload = {**G.nodes[child], ident: child}
            nested = add_children(child)
            if nested:
                child_payload[children] = nested
            payload.append(child_payload)
        return payload

    return {**G.nodes[root], ident: root, children: add_children(root)}


def _tree_data_is_weakly_connected(G):
    nodes = list(G.nodes)
    if not nodes:
        return False

    seen = {nodes[0]}
    stack = [nodes[0]]
    while stack:
        node = stack.pop()
        neighbors = _itertools.chain(G[node], G.predecessors(node))
        for neighbor in neighbors:
            if neighbor not in seen:
                seen.add(neighbor)
                stack.append(neighbor)
    return len(seen) == len(nodes)


_TREE_GRAPH_CLASS = DiGraph
_TREE_GRAPH_BATCH_METHODS = {
    name: getattr(DiGraph, name)
    for name in (
        "__init__", "__getattribute__", "add_node", "add_edge",
        "add_nodes_from", "add_edges_from",
        "node_dict_factory", "node_attr_dict_factory", "edge_attr_dict_factory",
        "adjlist_outer_dict_factory", "adjlist_inner_dict_factory",
    )
}


def _tree_graph_batches(graph, data, ident, children):
    """Collect only ordinary unique-ID trees without invoking input providers."""
    if (
        type(graph) is not _TREE_GRAPH_CLASS
        or type(ident) is not str
        or type(children) is not str
        or ident == children
        or any(
            getattr(type(graph), name) is not original
            for name, original in _TREE_GRAPH_BATCH_METHODS.items()
        )
    ):
        return None
    if (
        any(name in vars(graph) for name in _TREE_GRAPH_BATCH_METHODS)
        or _has_networkx_private_storage(graph)
    ):
        return None

    nodes_batch, edges_batch, seen = [], [], set()

    def collect(record, parent=None):
        if type(record) is not dict:
            return False
        node, descendants, attrs = None, (), {}
        for key, value in record.items():
            if type(key) is not str:
                return False
            if key == ident:
                node = value
            elif key == children:
                if type(value) is not list:
                    return False
                descendants = value
            else:
                kind = type(value)
                if not (
                    kind is int or kind is str or kind is float
                    or kind is bool or kind is type(None)
                ):
                    return False
                attrs[key] = value
        kind = type(node)
        if not (kind is int or kind is str or kind is float or kind is bool) or node in seen:
            # Repeated identifiers can update an ancestor after descendants.
            # They also terminate admission of cyclic Python containers.
            return False
        seen.add(node)
        nodes_batch.append((node, attrs))
        if parent is not None:
            edges_batch.append((parent, node))
        for child in descendants:
            if not collect(child, node):
                return False
        return True

    if collect(data):
        return nodes_batch, edges_batch
    return None


def tree_graph(data, ident="id", children="children"):
    """Reconstruct a directed graph from nested tree records."""
    graph = DiGraph()
    batch = _tree_graph_batches(graph, data, ident, children)
    if batch is not None:
        # Unique scalar IDs and ordinary stored records have no observable
        # intermediate state. Preserve their bulk DFS node/edge construction.
        nodes_batch, edges_batch = batch
        if any(attrs for _, attrs in nodes_batch):
            graph.add_nodes_from(nodes_batch)
            graph.add_edges_from(edges_batch)
        else:
            graph.add_node(nodes_batch[0][0])
            graph.add_edges_from(edges_batch)
        return graph

    # An edge creates its endpoint before the child provider is read.
    # Child attributes are applied after its descendants, so repeated
    # identifiers retain the same update order as incremental ingestion.
    def add_children(parent, records):
        for record in records:
            child = record[ident]
            graph.add_edge(parent, child)
            descendants = record.get(children, [])
            if descendants:
                add_children(child, descendants)
            attrs = {
                str(key): value
                for key, value in record.items()
                if key != ident and key != children
            }
            graph.add_node(child, **attrs)

    root = data[ident]
    descendants = data.get(children, [])
    attrs = {
        str(key): value
        for key, value in data.items()
        if key != ident and key != children
    }
    graph.add_node(root, **attrs)
    add_children(root, descendants)
    return graph


def complete_to_chordal_graph(G):
    """Return a chordal completion and elimination ordering map.

    Uses MCS-M (maximum cardinality search with minimal fill-in) per Berry,
    Blair, Heggernes, Peyton (2004) to produce a chordal supergraph H and an
    elimination ordering alpha. For inputs that are already chordal, returns
    H equal to G and alpha mapping every node to 0.

    br-r37-c1-i8qr5: nx's _is_complete_graph helper raises
    NetworkXError on self-loop input when is_chordal (called below)
    reaches that branch; mirror that selective raise pattern by
    delegating any self-loop input to nx.
    """
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if G.is_multigraph():
        raise NetworkXNotImplemented("not implemented for multigraph type")
    H = G.copy()
    # Use the original graph's node order — on franken_networkx, Graph.copy()
    # does not preserve insertion order, which shifts tie-breaking in MCS-M
    # away from NetworkX's expected alpha mapping.
    node_order = list(G.nodes())
    alpha = {node: 0 for node in node_order}
    if is_chordal(H):
        return H, alpha
    chords = set()
    weight = {node: 0 for node in node_order}
    unnumbered_nodes = list(node_order)
    # br-ctcg-localadj: the MCS-M inner test (is there a y->z path through
    # strictly-lower-weight nodes?) was implemented as
    # ``has_path(H.subgraph(lower_nodes + [z, y]).copy(), y, z)``. The
    # ``.copy()`` — added because fnx's native ``has_path`` rejects filtered
    # views — pays the full graph-construction tax O(|V|^2) times, which made
    # this ~77x slower than networkx (49.8s vs 0.64s on
    # watts_strogatz(200, 6)). ``H`` is unchanged during the loop (chords are
    # only applied afterward), so snapshot G's adjacency once into plain
    # Python sets and run the reachability test locally: identical result, no
    # per-iteration graph construction.
    adjacency = {node: set(G[node]) for node in node_order}

    def _reachable_through(src, dst, allowed):
        # BFS from ``src`` to ``dst`` using only edges among ``allowed`` nodes
        # — i.e. ``has_path(G.subgraph(allowed), src, dst)``.
        if src == dst:
            return True
        seen = {src}
        stack = [src]
        while stack:
            node = stack.pop()
            for nbr in adjacency[node]:
                if nbr in allowed and nbr not in seen:
                    if nbr == dst:
                        return True
                    seen.add(nbr)
                    stack.append(nbr)
        return False

    for i in range(len(node_order), 0, -1):
        z = max(unnumbered_nodes, key=lambda node: weight[node])
        unnumbered_nodes.remove(z)
        alpha[z] = i
        update_nodes = []
        for y in unnumbered_nodes:
            if z in adjacency[y]:
                update_nodes.append(y)
            else:
                y_weight = weight[y]
                allowed = {
                    node for node in unnumbered_nodes if weight[node] < y_weight
                }
                allowed.add(z)
                allowed.add(y)
                if _reachable_through(y, z, allowed):
                    update_nodes.append(y)
                    chords.add((z, y))
        for node in update_nodes:
            weight[node] += 1
    H.add_edges_from(chords)
    return H, alpha


# Structural Generators (br-rfd)
def _harary_graph_from_edges(n, edges, create_using=None):
    graph = _empty_graph_from_create_using(create_using, default=Graph)
    graph.add_nodes_from(range(n))

    # br-r37-c1-genbatch (cc): batch through one add_edges_from (LIST) instead of the
    # per-edge add_edge loop — preserve the exact interleaved order (each edge's
    # forward, then its reverse for directed / its duplicate for multigraph) so the
    # result is byte-identical across all create_using types.
    directed = graph.is_directed()
    multigraph = graph.is_multigraph()
    batch = []
    for u, v in edges:
        batch.append((u, v))
        if directed:
            batch.append((v, u))
        elif multigraph:
            batch.append((u, v))
    graph.add_edges_from(batch)
    return graph


def hkn_harary_graph(k, n, create_using=None):
    """Return the Harary graph H_{k,n}."""
    if k < 1:
        raise NetworkXError("The node connectivity must be >= 1!")
    if n < k + 1:
        raise NetworkXError("The number of nodes must be >= k+1 !")
    if k == 1:
        return path_graph(n, create_using=create_using)

    offset = k // 2
    base_graph = circulant_graph(n, range(1, offset + 1))
    edges = list(base_graph.edges())

    half = n // 2
    if (k % 2 == 0) or (n % 2 == 0):
        if k % 2 == 1:
            edges.extend((i, i + half) for i in range(half))
    else:
        edges.extend((i, (i + half) % n) for i in range(half + 1))

    return _harary_graph_from_edges(n, edges, create_using=create_using)


def hnm_harary_graph(n, m, create_using=None):
    """Return the Harary graph on n nodes and m edges."""
    if n < 1:
        raise NetworkXError("The number of nodes must be >= 1!")
    if m < n - 1:
        raise NetworkXError("The number of edges must be >= n - 1 !")
    if m > n * (n - 1) // 2:
        raise NetworkXError("The number of edges must be <= n(n-1)/2")

    d = 2 * m // n
    offset = d // 2
    base_graph = circulant_graph(n, range(1, offset + 1))
    edges = list(base_graph.edges())

    half = n // 2
    if (n % 2 == 0) or (d % 2 == 0):
        if d % 2 == 1:
            edges.extend((i, i + half) for i in range(half))

        r = 2 * m % n
        edges.extend((i, i + offset + 1) for i in range(r // 2))
    else:
        edges.extend((i, (i + half) % n) for i in range(m - n * offset))

    return _harary_graph_from_edges(n, edges, create_using=create_using)


def _gomory_hu_prepare_fallback(G, capacity, flow_func):
    from franken_networkx.flow import build_residual_network, edmonds_karp

    if flow_func is None:
        flow_func = edmonds_karp
    # Keep the caller's graph and one exact-capacity residual for all cuts.
    # In particular, custom solvers must see the original graph object and
    # capacities must never pass through an f64 projection or an nx copy.
    residual = build_residual_network(G, capacity)
    return G, flow_func, residual


def _gomory_hu_cut_fallback(
    python_graph, source, target, capacity, flow_func, residual
):
    cut_residual = _flow_residual_inproc(
        python_graph, source, target, capacity, flow_func,
        {"residual": residual}, True, True,
    )
    # Each cut reuses the residual exposed to the next solver invocation.
    # Removing saturated arcs for the sink-side walk and restoring them also
    # defines the next call's edge order and attribute-dictionary identities.
    saturated = [
        (u, v, attrs)
        for u, v, attrs in cut_residual.edges(data=True)
        if attrs["flow"] == attrs["capacity"]
    ]
    cut_residual.remove_edges_from(saturated)
    sink_side = set(single_target_shortest_path_length(cut_residual, target))
    source_side = set(python_graph) - sink_side
    cut_residual.add_edges_from(saturated)
    return cut_residual.graph["flow_value"], (source_side, sink_side)


def _gomory_hu_forest_anchors(adjacency, parent, weight, depth, component, roots):
    """Find where Gusfield's zero-weight links attach to each positive tree."""
    # Each jump records the cheapest edge on an upward path of 2**k edges.
    # At equal minima we need the first edge in either direction: a maximum
    # source-side cut breaks the cheapest edge nearest the target.
    jumps = [parent]
    upward = [list(range(len(parent)))]
    downward = [upward[0]]
    for _ in range(1, max(depth).bit_length()):
        prev, up, down = jumps[-1], upward[-1], downward[-1]
        jumps.append([prev[mid] for mid in prev])
        upward.append([
            u if weight[u] <= weight[up[mid]] else up[mid]
            for u, mid in zip(up, prev)
        ])
        downward.append([
            down[mid] if weight[down[mid]] <= weight[u] else u
            for u, mid in zip(down, prev)
        ])

    def first_cheapest_edge(target, source):
        # Walk the path via the lowest common ancestor. Blocks on the
        # source leg are encountered in reverse order from the target.
        left, right = target, source
        left_edges, right_edges = [], []
        for k in reversed(range(len(jumps))):
            if depth[left] - depth[right] >= 1 << k:
                left_edges.append(upward[k][left])
                left = jumps[k][left]
            elif depth[right] - depth[left] >= 1 << k:
                right_edges.append(downward[k][right])
                right = jumps[k][right]
        if left != right:
            for k in reversed(range(len(jumps))):
                if jumps[k][left] != jumps[k][right]:
                    left_edges.append(upward[k][left])
                    right_edges.append(downward[k][right])
                    left, right = jumps[k][left], jumps[k][right]
            left_edges.append(left)
            right_edges.append(right)
        return min((*left_edges, *reversed(right_edges)), key=weight.__getitem__)

    anchors = roots.copy()
    active = bytearray([1]) * len(parent)
    for source, group in enumerate(component):
        target = anchors[group]
        if source == target or not active[source]:
            continue
        cut = first_cheapest_edge(target, source)
        other = parent[cut]
        # All other components lie on the maximal source side. Their
        # links follow this source. Future splits of the discarded target
        # side cannot move them. Each discarded vertex is visited once.
        pending = [target]
        active[target] = 0
        while pending:
            u = pending.pop()
            for v, _ in adjacency[u]:
                if active[v] and not (
                    (u == cut and v == other) or (u == other and v == cut)
                ):
                    active[v] = 0
                    pending.append(v)
        anchors[group] = source
    return anchors


def _gomory_hu_forest_edges(order, edges):
    """Build Gusfield's ordered cut tree directly when positive edges form a forest."""
    adjacency = [[] for _ in range(order)]
    for source, target, value in edges:
        adjacency[source].append((target, value))
        adjacency[target].append((source, value))

    parent = [-1] * order
    weight = [0] * order
    depth = [0] * order
    component = [0] * order
    roots = []
    for root in range(order):
        if parent[root] != -1:
            continue
        group = len(roots)
        roots.append(root)
        parent[root] = root
        component[root] = group
        pending = [root]
        while pending:
            source = pending.pop()
            for target, value in adjacency[source]:
                if parent[target] == -1:
                    parent[target] = source
                    weight[target] = value
                    depth[target] = depth[source] + 1
                    component[target] = group
                    pending.append(target)
    if len(edges) != order - len(roots):
        return None

    # Positive cut-tree edges must give the input trees' edge splits.
    # For disconnected terminals, the maximal source side contains every
    # component except the target's. Each newly encountered component
    # therefore becomes the hub of the zero-weight star.
    if len(roots) > 1:
        anchors = _gomory_hu_forest_anchors(
            adjacency, parent, weight, depth, component, roots
        )
        hub = anchors[-1]
        for anchor in anchors[1:]:
            # Reroot each non-root component at its link to the zero star.
            # The hub itself is a child of the original root component.
            predecessor = anchors[0] if anchor == hub else hub
            node, value = anchor, 0
            while parent[node] != node:
                previous_parent, previous_value = parent[node], weight[node]
                parent[node], weight[node] = predecessor, value
                predecessor, node, value = node, previous_parent, previous_value
            parent[node], weight[node] = predecessor, value

    return [(node, parent[node], weight[node]) for node in range(1, order)]


def _gomory_hu_integer_cut_edges(G, capacity, nodes):
    """Construct an integer cut tree from one passive capacity snapshot."""
    if (
        type(G) not in (Graph, _nx.Graph)
        or type(capacity) is not str
        or _connectivity_uses_live_python_rows(G)
        or _flow_uses_live_python_rows(G, capacity)
    ):
        return None
    indices = {node: index for index, node in enumerate(nodes)}
    edges = []
    total = 0
    for source, target, attrs in G.edges(data=True):
        if source == target:
            continue
        if not _attr_dict_has_plain_reads(attrs) or any(
            type(key) is not str for key in attrs
        ):
            return None
        value = attrs.get(capacity)
        if type(value) is not int or value < 0:
            return None
        if value:
            total += value
            edges.append((indices[source], indices[target], value))
            if total > (1 << 63) - 1 and len(edges) >= len(nodes):
                return None

    # Self-loops and zero-capacity edges cannot change any cut value.
    # A forest of positive edges needs no flow solver.
    if len(edges) < len(nodes):
        tree = _gomory_hu_forest_edges(len(nodes), edges)
        if tree is not None:
            return tree

    # The native residual permits reverse capacities up to twice the total.
    if total > (1 << 63) - 1:
        return None
    return _fnx.gomory_hu_tree_integer_rust(len(nodes), edges)


def gomory_hu_tree(
    G, capacity="capacity", flow_func=None, *, backend=None, **backend_kwargs
):
    """Return the Gomory-Hu tree of an undirected graph.

    Tree construction preserves Python node identities and exact cut
    values. Integer networks whose positive edges form a forest use direct
    tree construction. Other admitted integer networks share a native residual workspace.
    Other numeric domains and custom flow functions reuse a Python residual.
    """
    _validate_backend_dispatch_keywords("gomory_hu_tree", backend, backend_kwargs)
    _validate_flow_func_selector(flow_func)

    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    # br-r37-c1-yj4b3: nx rejects MultiGraph/MultiDiGraph explicitly
    # before any capacity check with NetworkXError. Previously fnx's
    # MultiGraph path fell through to the infinite-capacity check and
    # raised NetworkXUnbounded — wrong error class. Match nx contract.
    if G.is_multigraph():
        raise NetworkXError("MultiGraph and MultiDiGraph not supported (yet).")
    if len(G) == 0:
        raise NetworkXError("Empty Graph does not have a Gomory-Hu tree representation")

    # Capture the cut schedule before residual construction reads capacity
    # providers. Those providers may add nodes, which remain in the returned
    # graph but do not retroactively create cuts missing from this residual.
    tree = {}
    labels = {}
    iter_nodes = iter(G)
    root = next(iter_nodes)
    for node in iter_nodes:
        tree[node] = root

    if flow_func is None:
        nodes = [root, *tree]
        cut_edges = _gomory_hu_integer_cut_edges(G, capacity, nodes)
        if cut_edges is not None:
            result = Graph()
            result.add_nodes_from(nodes)
            result.add_weighted_edges_from(
                (nodes[u], nodes[v], value) for u, v, value in cut_edges
            )
            return result

    # Public readers and attribute factories belong to residual construction.
    # Probing them here would consume providers early, then either read them
    # again in the fallback or cut the unrelated native storage.
    native = (
        flow_func is None
        and type(G) is Graph
        and not _has_networkx_private_storage(G)
        and type(capacity) is str
        and _flow_has_exact_edmonds_karp_capacities(G, capacity)
    )
    if native:
        _sync_rust_edge_attrs(G, edge_only=True)
    else:
        # Residual construction and the selected solver own capacity reads
        # and validation. An eager infinity scan adds observable provider
        # calls and rejects inputs a custom solver deliberately handles.
        # Missing/infinite capacities still raise in the default solver;
        # singleton graphs simply perform no pairwise cuts.
        python_graph, flow_func, residual = _gomory_hu_prepare_fallback(
            G, capacity, flow_func
        )

    for source in tree:
        target = tree[source]
        if native:
            cut_value, partition = _minimum_cut_raw(
                G, source, target, capacity=capacity, edmonds_karp=True
            )
            cut_value = _coerce_flow_value(cut_value, True)
        else:
            cut_value, partition = _gomory_hu_cut_fallback(
                python_graph, source, target, capacity, flow_func, residual
            )
        labels[(source, target)] = cut_value

        for node in partition[0]:
            if node != source and node in tree and tree[node] == target:
                tree[node] = source
                labels[(node, source)] = labels.get((node, target), cut_value)

        if target != root and tree[target] in partition[0]:
            labels[(source, tree[target])] = labels[(target, tree[target])]
            labels[(target, source)] = cut_value
            tree[source] = tree[target]
            tree[target] = source

    result = Graph()
    result.add_nodes_from(G)
    result.add_weighted_edges_from((u, v, labels[(u, v)]) for u, v in tree.items())
    return result


def visibility_graph(series):
    """Visibility graph of a time *series*.

    Parameter renamed from ``sequence`` to ``series`` to match networkx's
    public signature ``visibility_graph(series)``.
    """
    G = Graph()
    n = len(series)
    values = list(series)
    for i, value in enumerate(values):
        G.add_node(i, value=value)
    for i in range(n):
        for j in range(i + 1, n):
            visible = True
            for k in range(i + 1, j):
                if values[k] >= values[i] + (values[j] - values[i]) * (
                    k - i
                ) / (j - i):
                    visible = False
                    break
            if visible:
                G.add_edge(i, j)
    return G


def random_k_out_graph(n, k, alpha, self_loops=True, seed=None):
    """Random graph where each node picks k out-edges."""
    return _random_k_out_graph_impl(
        n,
        k,
        alpha,
        self_loops=self_loops,
        seed=seed,
    )


def _random_k_out_graph_impl(n, k, alpha, self_loops=True, seed=None):
    """In-process random_k_out_graph matching NetworkX's numpy and pure-Python paths."""
    if alpha < 0:
        raise ValueError("alpha must be positive")
    try:
        import numpy as _np
    except ImportError:
        rng = _create_py_random_state(seed)
        G = MultiDiGraph()
        G.add_nodes_from(range(n))
        weights = _Counter({v: alpha for v in G})
        out_strengths = _Counter({v: 0 for v in G})
        for _ in range(k * n):
            u = rng.choice(list(out_strengths.keys()))
            if not self_loops:
                uweight = weights.pop(u)
            rnd = rng.random() * sum(weights.values())
            v = None
            for k_node, w_val in weights.items():
                rnd -= w_val
                if rnd < 0:
                    v = k_node
                    break
            if not self_loops:
                weights[u] = uweight
            G.add_edge(u, v)
            weights[v] += 1
            out_strengths[u] += 1
            if out_strengths[u] == k:
                out_strengths.pop(u)
        return G

    rng = _numpy_random_state(seed)
    G = MultiDiGraph()
    G.add_nodes_from(range(n))
    nodes = _np.arange(n)
    remaining_mask = _np.full(n, True)
    weights = _np.full(n, float(alpha))
    total_weight = n * alpha
    out_strengths = _np.zeros(n)
    edges = []
    for _ in range(k * n):
        u = rng.choice(nodes[remaining_mask])
        if self_loops:
            v = rng.choice(nodes, p=weights / total_weight)
        else:
            u_weight = weights[u]
            weights[u] = 0
            v = rng.choice(nodes, p=weights / (total_weight - u_weight))
            weights[u] = u_weight
        edges.append((u.item(), v.item()))
        weights[v] += 1
        total_weight += 1
        out_strengths[u] += 1
        if out_strengths[u] == k:
            remaining_mask[u] = False
    G.add_edges_from(edges)
    return G


# Similarity (br-poy)
def simrank_similarity(
    G,
    source=None,
    target=None,
    importance_factor=0.9,
    max_iterations=1000,
    tolerance=1e-4,
):
    """SimRank similarity between nodes.

    br-simrankvals: the Rust simrank_similarity_rust gave numerically
    different scores than nx even at tight tolerance (1e-9) — diffs of
    ~0.5-8% across karate pairs, persistent across max_iterations and
    tolerance settings, so it's an algorithmic mismatch (likely a
    different iteration structure than nx's matrix formulation) rather
    than a convergence issue. Delegate to nx for exact parity.
    """
    if source is not None and source not in G:
        raise NodeNotFound(f"Source node {source} not in G")
    if target is not None and target not in G:
        raise NodeNotFound(f"Target node {target} not in G")
    return _simrank_impl(
        G,
        source=source,
        target=target,
        importance_factor=importance_factor,
        max_iterations=max_iterations,
        tolerance=tolerance,
    )


def _simrank_impl(G, *, source, target, importance_factor, max_iterations, tolerance):
    """Compute SimRank in-process via nx's exact numpy matrix iteration.

    br-simrank-inproc: previously delegated to nx through a full fnx->nx
    conversion on every call (the native ``simrank_similarity_rust`` kernel
    used a different iteration structure than nx's matrix formulation, so it
    diverged numerically — delegation was the safe default). But nx's
    ``_simrank_similarity_numpy`` is just ``S = max(C * (A.T @ S @ A), I)`` on
    the column-normalized adjacency matrix — pure numpy that we can run on the
    fnx graph directly via the native ``to_numpy_array`` (which is faster than
    nx's and already byte-identical), dropping the per-call graph rebuild.

    Byte-for-byte transcription of nx's algorithm (same matrix, same
    ``np.allclose(atol=tolerance)`` convergence, same ``ExceededMaxIterations``
    contract, same float/dict/dict-of-dicts return shapes), so outputs match the
    delegated path exactly while skipping the conversion. ~1.35x vs the delegated
    path and ~1.8x faster than genuine nx at n=300 (fnx's COO ``to_numpy_array``
    plus no rebuild).
    """
    import numpy as np

    nodelist = list(G)
    s_indx = nodelist.index(source) if source is not None else None
    t_indx = nodelist.index(target) if target is not None else None

    # ``S = max(C * (A.T * S * A), I)`` with A the column-normalized adjacency.
    adjacency_matrix = to_numpy_array(G)
    s = np.array(adjacency_matrix.sum(axis=0))
    s[s == 0] = 1
    adjacency_matrix /= s
    AT = np.ascontiguousarray(adjacency_matrix.T)

    n = len(nodelist)
    newsim = np.eye(n, dtype=np.float64)
    prevsim = np.empty_like(newsim)
    tmp = np.empty_like(newsim)
    its = 0
    for its in range(max_iterations):
        prevsim, newsim = newsim, prevsim
        np.matmul(AT, prevsim, out=tmp)
        np.matmul(tmp, adjacency_matrix, out=newsim)
        newsim *= importance_factor
        np.fill_diagonal(newsim, 1.0)
        if not (np.abs(prevsim - newsim) > (tolerance + 1e-05 * np.abs(newsim))).any():
            break

    if its + 1 == max_iterations:
        from networkx.exception import ExceededMaxIterations

        raise ExceededMaxIterations(
            f"simrank did not converge after {max_iterations} iterations."
        )

    if s_indx is not None and t_indx is not None:
        return float(newsim[s_indx, t_indx])
    if s_indx is not None:
        return dict(zip(nodelist, newsim[s_indx].tolist()))
    return {u: dict(zip(nodelist, row)) for u, row in zip(nodelist, newsim.tolist())}


def _numpy_random_state(seed):
    import numpy as np

    if seed is None or seed is np.random:
        return np.random.mtrand._rand
    if isinstance(seed, np.random.RandomState | np.random.Generator):
        return seed
    if isinstance(seed, _numbers.Integral):
        return np.random.RandomState(seed)
    # br-r37-c1-cdf1v: networkx's create_random_state wording.
    raise ValueError(
        f"{seed} cannot be used to create a numpy.random.RandomState or\n"
        "numpy.random.Generator instance"
    )


def _panther_isolates(G):
    return {node for node in G if G.degree[node] == 0}


def _panther_induced_ordered_copy(G, nodes):
    node_set = set(nodes)
    # br-r37-c1-s8w2p: SubgraphView class can't be empty-constructed.
    graph = _concrete_class_for(G)()
    graph.graph.update(dict(G.graph))
    graph.add_nodes_from((node, dict(G.nodes[node])) for node in G if node in node_set)
    if G.is_multigraph():
        for u, v, key, attrs in G.edges(keys=True, data=True):
            if u in node_set and v in node_set:
                graph.add_edges_from([(u, v, key, dict(attrs))])
    else:
        for u, v, attrs in G.edges(data=True):
            if u in node_set and v in node_set:
                graph.add_edge(u, v, **dict(attrs))
    return graph


def _panther_generate_random_paths(
    G,
    sample_size,
    path_length=5,
    index_map=None,
    weight="weight",
    seed=None,
    *,
    source=None,
):
    import numpy as np

    rng = _numpy_random_state(seed)
    randint_fn = rng.integers if isinstance(rng, np.random.Generator) else rng.randint

    node_map = list(G)
    node_index = {node: index for index, node in enumerate(node_map)}
    num_nodes = G.number_of_nodes()
    adjacency = to_numpy_array(G, nodelist=node_map, weight=weight)

    row_sums = adjacency.sum(axis=1).reshape(-1, 1)
    transition_probabilities = adjacency * np.reciprocal(row_sums)

    for path_index in range(sample_size):
        if source is None:
            current_index = int(randint_fn(num_nodes))
            node = node_map[current_index]
        else:
            if source not in node_index:
                raise NodeNotFound(f"Initial node {source} not in G")
            node = source
            current_index = node_index[node]

        path = [node]
        if index_map is not None:
            index_map.setdefault(node, set()).add(path_index)

        for _ in range(path_length):
            neighbor_index = int(
                rng.choice(num_nodes, p=transition_probabilities[current_index]),
            )
            current_index = neighbor_index
            neighbor = node_map[neighbor_index]
            path.append(neighbor)
            if index_map is not None:
                index_map.setdefault(neighbor, set()).add(path_index)

        yield path


def _prepare_panther_paths(
    G,
    source,
    path_length=5,
    c=0.5,
    delta=0.1,
    eps=None,
    weight="weight",
    remove_isolates=True,
    k=None,
    seed=None,
):
    import numpy as np

    if source not in G:
        raise NodeNotFound(f"Source node {source} not in G")

    isolates = _panther_isolates(G)
    if source in isolates:
        raise NetworkXUnfeasible(
            f"Panther similarity is not defined for the isolated source node {source}.",
        )

    if remove_isolates:
        G = _panther_induced_ordered_copy(
            G,
            (node for node in G if node not in isolates),
        )

    if eps is None:
        eps = np.sqrt(1.0 / G.number_of_edges())

    num_nodes = G.number_of_nodes()
    if k is not None and not remove_isolates and num_nodes < k:
        raise NetworkXUnfeasible(
            f"The number of requested nodes {k} is greater than the number of nodes {num_nodes}.",
        )

    inv_node_map = {name: index for index, name in enumerate(G)}
    t_choose_2 = _math.comb(path_length, 2)
    sample_size = int((c / eps**2) * (np.log2(t_choose_2) + 1 + np.log(1 / delta)))
    index_map = {}

    remaining_isolates = _panther_isolates(G)
    if remaining_isolates:
        raise NetworkXUnfeasible(
            f"Cannot generate random paths with isolated nodes present: {remaining_isolates}",
        )

    for _ in _panther_generate_random_paths(
        G,
        sample_size,
        path_length=path_length,
        index_map=index_map,
        weight=weight,
        seed=seed,
    ):
        pass

    return G, inv_node_map, index_map, 1 / sample_size, eps


def panther_similarity(
    G,
    source,
    k=5,
    path_length=5,
    c=0.5,
    delta=0.1,
    eps=None,
    weight="weight",
    seed=None,
):
    """Return Panther similarity scores."""
    import numpy as np

    G, inv_node_map, index_map, inv_sample_size, _eps = _prepare_panther_paths(
        G,
        source,
        path_length=path_length,
        c=c,
        delta=delta,
        eps=eps,
        weight=weight,
        k=k,
        seed=seed,
    )

    num_nodes = G.number_of_nodes()
    if num_nodes < k:
        raise NetworkXUnfeasible(
            f"The number of requested nodes {k} is greater than the number of nodes {num_nodes}.",
        )

    node_list = list(G.nodes)
    scores = np.zeros(num_nodes)
    source_paths = set(index_map[source])
    for node, paths in index_map.items():
        scores[inv_node_map[node]] = len(source_paths.intersection(paths)) * inv_sample_size

    partition_k = min(k + 1, num_nodes)
    top_k_unsorted = np.argpartition(scores, -partition_k)[-partition_k:]
    top_k_sorted = top_k_unsorted[np.argsort(scores[top_k_unsorted])][::-1]
    result = dict(zip((node_list[index] for index in top_k_sorted), scores[top_k_sorted].tolist()))
    result.pop(source, None)
    return result


def _graph_edit_node_subst_cost(
    G1,
    G2,
    left,
    right,
    node_match,
    node_subst_cost,
):
    left_attrs = G1.nodes[left]
    right_attrs = G2.nodes[right]
    if node_subst_cost is not None:
        return node_subst_cost(left_attrs, right_attrs)
    if node_match is not None:
        return 0 if node_match(left_attrs, right_attrs) else 1
    return 0


def _graph_edit_node_del_cost(G, node, node_del_cost):
    return 1 if node_del_cost is None else node_del_cost(G.nodes[node])


def _graph_edit_node_ins_cost(G, node, node_ins_cost):
    return 1 if node_ins_cost is None else node_ins_cost(G.nodes[node])


def _graph_edit_edge_attrs(G, edge):
    return G.edges[edge]


def _graph_edit_edge_subst_cost(
    G1,
    G2,
    left_edge,
    right_edge,
    edge_match,
    edge_subst_cost,
):
    left_attrs = _graph_edit_edge_attrs(G1, left_edge)
    right_attrs = _graph_edit_edge_attrs(G2, right_edge)
    if edge_subst_cost is not None:
        return edge_subst_cost(left_attrs, right_attrs)
    if edge_match is not None:
        return 0 if edge_match(left_attrs, right_attrs) else 1
    return 0


def _graph_edit_edge_del_cost(G, edge, edge_del_cost):
    return 1 if edge_del_cost is None else edge_del_cost(_graph_edit_edge_attrs(G, edge))


def _graph_edit_edge_ins_cost(G, edge, edge_ins_cost):
    return 1 if edge_ins_cost is None else edge_ins_cost(_graph_edit_edge_attrs(G, edge))


def _graph_edit_assignment(left, right, substitutions, deletions, insertions, expired):
    """Return the cheapest partial matching, or None on search timeout.

    A shortest augmenting path assignment includes explicit deletion columns
    and insertion rows. Keeping those edits explicit avoids subtracting large
    insertion baselines from small substitution costs, and also admits
    infinite costs without constructing an infinity-minus-infinity entry.
    """
    n, m = len(left), len(right)
    if not n or not m:
        return sum((deletions[e] for e in left), 0.0) + sum(
            (insertions[f] for f in right), 0.0
        ), ()
    if substitutions is None and all(deletions[e] == 1 for e in left) and all(
        insertions[f] == 1 for f in right
    ):
        return float(abs(n - m)), tuple(zip(left, right))

    size = n + m

    def entry(row, column):
        if row < n:
            if column < m:
                return 0.0 if substitutions is None else substitutions[left[row]][right[column]]
            return deletions[left[row]] if column - m == row else _math.inf
        if column >= m:
            return 0.0
        return insertions[right[column]] if row - n == column else _math.inf

    row_price, column_price = [0.0] * (size + 1), [0.0] * (size + 1)
    owner, predecessor = [0] * (size + 1), [0] * (size + 1)
    feasible = True
    for row in range(1, size + 1):
        owner[0] = row
        column = 0
        distance, visited = [_math.inf] * (size + 1), [False] * (size + 1)
        while True:
            if expired():
                return None
            visited[column] = True
            current = owner[column]
            delta, following = _math.inf, 0
            for candidate in range(1, size + 1):
                if visited[candidate]:
                    continue
                reduced = entry(current - 1, candidate - 1) - row_price[current] - column_price[candidate]
                if reduced < distance[candidate]:
                    distance[candidate] = reduced
                    predecessor[candidate] = column
                if distance[candidate] < delta:
                    delta, following = distance[candidate], candidate
            if delta == _math.inf:
                feasible = False
                break
            for candidate in range(size + 1):
                if visited[candidate]:
                    row_price[owner[candidate]] += delta
                    column_price[candidate] -= delta
                else:
                    distance[candidate] -= delta
            column = following
            if owner[column] == 0:
                break
        if not feasible:
            break
        while column:
            previous = predecessor[column]
            owner[column] = owner[previous]
            column = previous

    matches = []
    if feasible:
        for column in range(1, size + 1):
            row = owner[column] - 1
            if 0 <= row < n and column <= m:
                matches.append((left[row], right[column - 1]))
    # Sum the actual edits, not the reduced objective: cancellation of a large
    # baseline must not erase a small, observable substitution cost.
    matched_left, matched_right = {e for e, _ in matches}, {f for _, f in matches}
    cost = sum((deletions[e] for e in left if e not in matched_left), 0.0)
    cost += sum((insertions[f] for f in right if f not in matched_right), 0.0)
    if substitutions is not None:
        cost += sum(substitutions[e][f] for e, f in matches)
    return cost, tuple(matches)


def _graph_edit_isomorphic_topology(
    size, left_lookup, right_lookup, directed, root_pair,
    *, nodes_match=None, edges_match=None, candidate_limit=None,
):
    """Test zero-cost feasibility on the exact edge bundles captured by GED."""
    # Equal multiplicities at every indexed endpoint pair certify the identity
    # bijection. Bundle values contain edit indices, whose order can differ.
    left_root, right_root = (None, None) if root_pair is None else root_pair
    if (
        left_root == right_root and len(left_lookup) == len(right_lookup)
        and all(
            len(edges) == len(right_lookup.get(pair, ()))
            for pair, edges in left_lookup.items()
        )
        and (nodes_match is None or all(nodes_match(i, i) for i in range(size)))
        and (edges_match is None or all(edges_match(pair, pair) for pair in left_lookup))
    ):
        return True

    def index(bundles, root):
        rows = [{} for _ in range(size)]
        for (u, v), edges in bundles.items():
            rows[u][v] = len(edges)
            if not directed:
                rows[v][u] = len(edges)
        outgoing, incoming, degrees = _vf2pp_structural_rows(rows, directed)
        keys = [(degree, rows[i].get(i, 0)) for i, degree in enumerate(degrees)]
        if root is not None:
            # Only the two forced roots can share this signature.
            keys[root] += (True,)
        return outgoing, incoming, keys

    out1, in1, keys1 = index(left_lookup, left_root)
    out2, in2, keys2 = index(right_lookup, right_root)

    def edges_agree(source, target, mapping):
        # A bundle closes when its second endpoint is assigned. Self-loops
        # close immediately; incoming arcs have their own directed costs.
        for neighbor in out1[source]:
            image = target if neighbor == source else mapping[neighbor]
            if image == -1:
                continue
            left = (source, neighbor)
            right = (target, image)
            if not directed:
                left = (min(left), max(left))
                right = (min(right), max(right))
            if not edges_match(left, right):
                return False
        if directed:
            for neighbor in in1[source]:
                image = mapping[neighbor]
                if neighbor != source and image != -1 and not edges_match(
                    (neighbor, source), (image, target)
                ):
                    return False
        return True

    indices = range(size)
    return next(_vf2pp_search_rows(
        indices, indices, out1, in1, out2, in2, keys1, keys2,
        nodes_match, edges_agree if edges_match is not None else None,
        candidate_limit=candidate_limit,
    ), None) is not None


def _graph_edit_search_python(
    G1,
    G2,
    *,
    node_match=None,
    edge_match=None,
    node_subst_cost=None,
    node_del_cost=None,
    node_ins_cost=None,
    edge_subst_cost=None,
    edge_del_cost=None,
    edge_ins_cost=None,
    upper_bound=None,
    roots=None,
    strictly_decreasing=True,
    timeout=None,
    cost_only=False,
):
    """Yield improving graph edit scripts from an iterative exact search.

    A state assigns each visited left node to a distinct right node or to a
    deletion. Edges become final when both endpoints have been assigned.
    Remaining node-edit minima and edge-count imbalance are admissible lower
    bounds; they never assume that independently cheapest matches are distinct.
    """
    from time import perf_counter

    if G1.is_directed() != G2.is_directed():
        raise NetworkXError("G1 and G2 must be both directed or both undirected")

    left_nodes, right_nodes = list(G1.nodes), list(G2.nodes)
    n, m = len(left_nodes), len(right_nodes)
    left_index = {node: i for i, node in enumerate(left_nodes)}
    right_index = {node: j for j, node in enumerate(right_nodes)}
    root_pair = None
    if roots is not None:
        root_left, root_right = roots
        if root_left not in left_nodes or root_right not in right_nodes:
            raise NodeNotFound("Root node not in graph.")
        root_pair = left_index[root_left], right_index[root_right]

    left_candidates = [i for i in range(n) if root_pair is None or i != root_pair[0]]
    right_candidates = [j for j in range(m) if root_pair is None or j != root_pair[1]]
    # Node costs run before the edge snapshot: a callback may add or remove
    # edges between the captured nodes. Forced roots are not deletion,
    # insertion or crossed-substitution candidates. Keep full-index arrays
    # for the search, leaving the unreachable root entries at zero.
    node_sub = None
    if node_match is not None or node_subst_cost is not None:
        node_sub = [[0.0] * m for _ in range(n)]
        for i in left_candidates:
            for j in right_candidates:
                node_sub[i][j] = float(_graph_edit_node_subst_cost(
                    G1, G2, left_nodes[i], right_nodes[j], node_match, node_subst_cost
                ))
        if root_pair is not None:
            i, j = root_pair
            node_sub[i][j] = float(_graph_edit_node_subst_cost(
                G1, G2, root_left, root_right, node_match, node_subst_cost
            ))
    node_del = [0.0] * n
    for i in left_candidates:
        node_del[i] = float(_graph_edit_node_del_cost(G1, left_nodes[i], node_del_cost))
    node_ins = [0.0] * m
    for j in right_candidates:
        node_ins[j] = float(_graph_edit_node_ins_cost(G2, right_nodes[j], node_ins_cost))

    # Edge-view iteration already includes keys for multigraphs and preserves
    # assigned readers. Resolve each callback's attributes through that view.
    left_edges, right_edges = list(G1.edges), list(G2.edges)
    directed = G1.is_directed()

    def pair(u, v):
        return (u, v) if directed or u <= v else (v, u)

    left_pairs = [(left_index[edge[0]], left_index[edge[1]]) for edge in left_edges]
    right_pairs = [(right_index[edge[0]], right_index[edge[1]]) for edge in right_edges]
    left_lookup, right_lookup = {}, {}
    left_incident, right_incident = [[] for _ in left_nodes], [[] for _ in right_nodes]
    for edges, lookup, incident in (
        (left_pairs, left_lookup, left_incident),
        (right_pairs, right_lookup, right_incident),
    ):
        for e, (u, v) in enumerate(edges):
            key = pair(u, v)
            if key not in lookup:
                lookup[key] = []
                incident[u].append(key)
                if u != v:
                    incident[v].append(key)
            lookup[key].append(e)

    # Default zero substitution costs need no quadratic matrix. All callback
    # setup still precedes timeout validation and the search clock.
    edge_sub = None if edge_match is None and edge_subst_cost is None else [
        [float(_graph_edit_edge_subst_cost(G1, G2, e, f, edge_match, edge_subst_cost))
         for f in right_edges] for e in left_edges
    ]
    edge_del = [float(_graph_edit_edge_del_cost(G1, e, edge_del_cost)) for e in left_edges]
    edge_ins = [float(_graph_edit_edge_ins_cost(G2, e, edge_ins_cost)) for e in right_edges]
    nonnegative = all(c >= 0 for c in _itertools.chain(
        node_del, node_ins, edge_del, edge_ins,
        _itertools.chain.from_iterable(node_sub or ()),
        _itertools.chain.from_iterable(edge_sub or ()),
    ))
    if timeout is not None and timeout <= 0:
        raise NetworkXError("Timeout value must be greater than 0")
    started = perf_counter()

    def expired():
        return timeout is not None and perf_counter() - started > timeout

    mapping, reverse = [-2] * n, [-2] * m
    order = list(range(n))
    unit_scalar = (
        cost_only and node_sub is None and edge_sub is None
        and node_del_cost is None and node_ins_cost is None
        and edge_del_cost is None and edge_ins_cost is None
    )
    scalar_assignment = cost_only and nonnegative
    if scalar_assignment:
        # A scalar query has no observable correspondence order. Callback
        # costs are already captured, so this does not reorder their reads.
        # Decide the constrained topology before independent isolates;
        # their insertion order must not turn a small edit into V! searches.
        order.sort(key=lambda i: -len(left_incident[i]))
    if unit_scalar:
        active_right = sorted(
            (j for j in range(m) if right_incident[j]),
            key=lambda j: -len(right_incident[j]),
        )
        isolated_right = [j for j in range(m) if not right_incident[j]]
    if root_pair is not None:
        order.remove(root_pair[0])
        order.insert(0, root_pair[0])
    best = _math.inf
    min_edge_del, min_edge_ins = min(edge_del, default=0), min(edge_ins, default=0)
    assignments = {}

    def bundle_assignment(left_key, right_key):
        if right_key not in right_lookup:
            right_key = None
        key = left_key, right_key
        if key not in assignments:
            result = _graph_edit_assignment(
                left_lookup[left_key], right_lookup.get(right_key, ()),
                edge_sub, edge_del, edge_ins, expired,
            )
            if result is None:
                return None
            assignments[key] = result
        return assignments[key]

    def allowed(cost):
        return (upper_bound is None or cost <= upper_bound) and (
            cost < best or (not strictly_decreasing and cost == best)
        )

    # Node and edge counts give independent lower bounds for unit insertions
    # and deletions. Once a complete script reaches that cost, no unexplored
    # node permutation can improve it.
    cost_floor = 0
    if nonnegative:
        if node_del_cost is None and node_ins_cost is None:
            cost_floor += abs(n - m)
        if edge_del_cost is None and edge_ins_cost is None:
            cost_floor += abs(len(left_edges) - len(right_edges))
        if upper_bound is not None and cost_floor > upper_bound:
            return

    if (
        cost_only and nonnegative and timeout is None and n == m
        and left_edges and len(left_edges) == len(right_edges)
    ):
        # Captured callback costs are passive numbers. A zero-cost bijection
        # proves the minimum without repeating any user callback or exploring
        # permutations of interchangeable isolates in the edit search.
        def nodes_match(source, target):
            return node_sub[source][target] == 0

        def edges_match(left_key, right_key):
            return bundle_assignment(left_key, right_key)[0] == 0

        if _graph_edit_isomorphic_topology(
            n, left_lookup, right_lookup, directed, root_pair,
            nodes_match=nodes_match if node_sub is not None else None,
            edges_match=edges_match if edge_sub is not None else None,
            # An optional proof must not postpone the exact edit search with
            # factorial permutations of incompatible attributes. Only the
            # unit-cost proof is exhaustive, since its failure raises a bound.
            candidate_limit=None if unit_scalar else n * n,
        ):
            if allowed(0.0):
                yield (), (), 0.0
            return
        if unit_scalar:
            # With unit insertions and deletions, equal orders and sizes make
            # every nonzero edit require at least one balanced pair of edits.
            cost_floor = 2
            if upper_bound is not None and cost_floor > upper_bound:
                return

    if (
        strictly_decreasing and (not left_edges or not right_edges)
        and node_sub is None and node_del_cost is None and node_ins_cost is None
        and edge_del_cost is None and edge_ins_cost is None
    ):
        # With no opposing edges every edge edit is forced, and any maximum
        # pairing of the nodes is optimal. Respect a required root pair first.
        cost = float(abs(n - m) + len(left_edges) + len(right_edges))
        if allowed(cost) and not expired():
            right_order = list(range(m))
            if root_pair is not None:
                right_order.remove(root_pair[1])
                right_order.insert(0, root_pair[1])
            nodes = [
                (root_left, root_right) if root_pair == (i, j)
                else (left_nodes[i], right_nodes[j])
                for i, j in zip(order, right_order)
            ]
            nodes.extend((left_nodes[i], None) for i in order[m:])
            nodes.extend((None, right_nodes[j]) for j in right_order[n:])
            edges = [(edge, None) for edge in left_edges]
            edges.extend((None, edge) for edge in right_edges)
            if not expired():
                yield nodes, edges, cost
        return

    # On an edgeless side there are no possible edge substitutions. In a
    # cost-only query the remaining optimization is a single linear assignment
    # over nodes, with the same insertion/deletion choices as edge bundles.
    if cost_only and (not left_edges or not right_edges) and nonnegative:
        left_free = range(n)
        right_free = range(m)
        root_cost = 0.0
        if root_pair is not None:
            i, j = root_pair
            left_free = [u for u in left_free if u != i]
            right_free = [v for v in right_free if v != j]
            if node_sub is not None:
                root_cost = node_sub[i][j]
        result = _graph_edit_assignment(
            left_free, right_free, node_sub, node_del, node_ins, expired,
        )
        if result is not None:
            cost = root_cost + result[0] + sum(edge_del) + sum(edge_ins)
            if allowed(cost):
                yield (), (), cost
        return

    if (
        scalar_assignment and any(not left_incident[i] for i in left_candidates)
        and (node_sub is not None or node_del_cost is not None or node_ins_cost is not None)
    ):
        # Ignoring topology gives an exact lower bound on all node edits.
        # Independent row minima miss competition for the same target label,
        # which otherwise forces permutations of attributed isolates.
        result = _graph_edit_assignment(
            left_candidates, right_candidates, node_sub, node_del, node_ins, expired,
        )
        if result is None:
            return
        node_floor = result[0]
        if root_pair is not None and node_sub is not None:
            node_floor += node_sub[root_pair[0]][root_pair[1]]
        edge_floor = (
            abs(len(left_edges) - len(right_edges))
            if edge_del_cost is None and edge_ins_cost is None else 0
        )
        cost_floor = max(cost_floor, node_floor + edge_floor)
        if upper_bound is not None and cost_floor > upper_bound:
            return

    def unit_candidates():
        yield from active_right
        # Unused target isolates are equivalent for every unit edit cost.
        # Keep one representative, including when a forced root has already
        # occupied an isolate; deleting the source remains a separate choice.
        for j in isolated_right:
            if reverse[j] == -2:
                yield j
                break
        yield m

    def candidates(i):
        if root_pair is not None and i == root_pair[0]:
            return iter((root_pair[1],))
        if unit_scalar:
            return unit_candidates()
        if (
            node_sub is None and node_del_cost is None and node_ins_cost is None
            and not scalar_assignment
        ):
            return iter(range(m + 1))  # m denotes deletion; no copied candidate list.
        return iter(sorted(range(m + 1), key=lambda j: (
            node_del[i] if j == m else (0 if node_sub is None else node_sub[i][j]) - node_ins[j],
            abs(len(left_incident[i]) - (len(right_incident[j]) if j < m else 0))
            if scalar_assignment else 0,
        )))

    def close_edges(i, j):
        cost, closed_left, closed_right = 0.0, 0, 0
        for left_key in left_incident[i]:
            u, v = left_key
            a, b = mapping[u], mapping[v]
            if a == -2 or b == -2:
                continue
            closed_left += len(left_lookup[left_key])
            assignment = bundle_assignment(left_key, pair(a, b) if a >= 0 and b >= 0 else None)
            if assignment is None:
                return None
            cost += assignment[0]
        if j >= 0:
            for right_key in right_incident[j]:
                u, v = right_key
                a, b = reverse[u], reverse[v]
                if a == -2 or b == -2:
                    continue
                closed_right += len(right_lookup[right_key])
                if pair(a, b) not in left_lookup:
                    cost += sum(edge_ins[f] for f in right_lookup[right_key])
        return cost, closed_left, closed_right

    def remaining_bound(depth, unused, closed_left, closed_right):
        remaining = order[depth:]
        if node_sub is None:
            bound = sum(min(node_del[i], 0.0) if unused else node_del[i] for i in remaining)
        else:
            bound = sum(min(node_del[i], min((node_sub[i][j] for j in unused), default=_math.inf))
                        for i in remaining)
        excess_nodes = len(unused) - len(remaining)
        if excess_nodes > 0:
            bound += sum(sorted(node_ins[j] for j in unused)[:excess_nodes])
        excess_edges = len(left_pairs) - closed_left - len(right_pairs) + closed_right
        if excess_edges == 0:
            return bound
        return bound + (excess_edges * min_edge_del if excess_edges > 0 else -excess_edges * min_edge_ins)

    def edit_script():
        node_path = [
            (root_left, root_right) if root_pair is not None and i == root_pair[0]
            else (left_nodes[i], right_nodes[mapping[i]])
            for i in order if mapping[i] >= 0
        ]
        node_path.extend((left_nodes[i], None) for i in range(n) if mapping[i] == -1)
        node_path.extend((None, right_nodes[j]) for j in range(m) if reverse[j] == -2)
        substitutions = {}
        for left_key in left_lookup:
            u, v = left_key
            a, b = mapping[u], mapping[v]
            right_key = pair(a, b) if a >= 0 and b >= 0 else None
            if right_key not in right_lookup:
                right_key = None
            substitutions.update(assignments[left_key, right_key][1])
        substituted = set(substitutions.values())
        edge_path = [(edge, right_edges[substitutions[e]] if e in substitutions else None)
                     for e, edge in enumerate(left_edges)]
        edge_path.extend((None, edge) for f, edge in enumerate(right_edges) if f not in substituted)
        return node_path, edge_path

    if not order:
        cost = sum(node_ins, 0.0) + sum(edge_ins, 0.0)
        if not expired() and allowed(cost):
            node_path, edge_path = edit_script()
            yield node_path, edge_path, cost
        return

    # Each frame owns only its next-choice iterator and the already finalized
    # cost/counts. Graphs are never mutated, and no recursive search is needed.
    stack = [(candidates(order[0]), 0.0, 0, 0)]
    while stack:
        if expired():
            return
        choices, prefix, count_left, count_right = stack[-1]
        i = order[len(stack) - 1]
        choice = next(choices, None)
        if choice is None:
            stack.pop()
            if stack:
                parent = order[len(stack) - 1]
                if mapping[parent] >= 0:
                    reverse[mapping[parent]] = -2
                mapping[parent] = -2
            continue
        j = -1 if choice == m else choice
        if j >= 0 and reverse[j] != -2:
            continue
        mapping[i] = j
        if j >= 0:
            reverse[j] = i
        closed = close_edges(i, j)
        if closed is None:
            return
        extra, closed_left, closed_right = closed
        cost = prefix + (node_del[i] if j < 0 else 0 if node_sub is None else node_sub[i][j]) + extra
        count_left += closed_left
        count_right += closed_right
        unused = [k for k in range(m) if reverse[k] == -2]
        depth = len(stack)
        isolated_tail = scalar_assignment and depth < n and not left_incident[order[depth]]
        if depth == n or isolated_tail:
            if isolated_tail:
                # Isolates have no remaining edge constraints. Solve their
                # node substitutions/deletions/insertions in one assignment.
                # Target edges touching unused nodes are forced insertions
                # regardless of which targets receive those isolates.
                if unit_scalar:
                    cost += abs(n - depth - len(unused))
                else:
                    result = _graph_edit_assignment(
                        order[depth:], unused, node_sub, node_del, node_ins, expired,
                    )
                    if result is None:
                        return
                    cost += result[0]
            else:
                cost += sum(node_ins[k] for k in unused)
            cost += sum(edge_ins[f] for f, (u, v) in enumerate(right_pairs)
                        if reverse[u] == -2 or reverse[v] == -2)
            if not expired() and allowed(cost):
                best = cost
                node_path, edge_path = ((), ()) if isolated_tail else edit_script()
                yield node_path, edge_path, cost
                if strictly_decreasing and nonnegative and cost == cost_floor:
                    return
        elif not nonnegative or allowed(cost + remaining_bound(depth, unused, count_left, count_right)):
            stack.append((candidates(order[depth]), cost, count_left, count_right))
            continue
        if j >= 0:
            reverse[j] = -2
        mapping[i] = -2


def _graph_edit_exact_paths_python(G1, G2, **kwargs):
    paths, best = [], None
    for node_path, edge_path, cost in _graph_edit_search_python(
        G1, G2, strictly_decreasing=False, **kwargs
    ):
        if best is None or cost < best:
            paths = []
            best = cost
        paths.append((node_path, edge_path))
    return paths, best


def optimal_edit_paths(
    G1,
    G2,
    node_match=None,
    edge_match=None,
    node_subst_cost=None,
    node_del_cost=None,
    node_ins_cost=None,
    edge_subst_cost=None,
    edge_del_cost=None,
    edge_ins_cost=None,
    upper_bound=None,
):
    """Find optimal edit paths."""
    handled, native_result = _native_graph_edit_distance_common_case(
        G1,
        G2,
        node_match=node_match,
        edge_match=edge_match,
        node_subst_cost=node_subst_cost,
        node_del_cost=node_del_cost,
        node_ins_cost=node_ins_cost,
        edge_subst_cost=edge_subst_cost,
        edge_del_cost=edge_del_cost,
        edge_ins_cost=edge_ins_cost,
        upper_bound=upper_bound,
    )
    if handled:
        if native_result is None:
            return [], None
        mappings, cost = native_result
        return [
            _graph_edit_distance_paths_from_mapping(G1, G2, mapping)
            for mapping in mappings
        ], cost

    return _graph_edit_exact_paths_python(
        G1,
        G2,
        node_match=node_match,
        edge_match=edge_match,
        node_subst_cost=node_subst_cost,
        node_del_cost=node_del_cost,
        node_ins_cost=node_ins_cost,
        edge_subst_cost=edge_subst_cost,
        edge_del_cost=edge_del_cost,
        edge_ins_cost=edge_ins_cost,
        upper_bound=upper_bound,
    )


def optimize_edit_paths(
    G1,
    G2,
    node_match=None,
    edge_match=None,
    node_subst_cost=None,
    node_del_cost=None,
    node_ins_cost=None,
    edge_subst_cost=None,
    edge_del_cost=None,
    edge_ins_cost=None,
    upper_bound=None,
    strictly_decreasing=True,
    roots=None,
    timeout=None,
):
    """Yield improving complete edit scripts, optionally bounded by search time."""
    yield from _graph_edit_search_python(
        G1, G2, node_match=node_match, edge_match=edge_match,
        node_subst_cost=node_subst_cost, node_del_cost=node_del_cost,
        node_ins_cost=node_ins_cost, edge_subst_cost=edge_subst_cost,
        edge_del_cost=edge_del_cost, edge_ins_cost=edge_ins_cost,
        upper_bound=upper_bound, roots=roots,
        strictly_decreasing=strictly_decreasing, timeout=timeout,
    )


# ---------------------------------------------------------------------------
# Final parity batch — remaining 60 functions
# ---------------------------------------------------------------------------


# Simple aliases and trivial implementations
def _subgraph_filter_from_nbunch(G, nbunch):
    if nbunch is None:
        return None
    if nbunch in G:
        allowed_nodes = {nbunch}
    else:
        try:
            nb_list = list(nbunch)
        except TypeError as exc:
            message = exc.args[0] if exc.args else ""
            if "object is not iterable" in message:
                raise NetworkXError(f"Node {nbunch} is not in the graph.") from exc
            raise NetworkXError("nbunch is not a node or a sequence of nodes.") from exc
        # br-r37-c1-50w8n: the per-node membership test dominated subgraph
        # construction — fnx's ``node in G`` is a Python ``__contains__`` (via
        # _private_override + vars(), ~0.8us each), vs nx's C-dict lookup, so a
        # V/2-node nbunch was 5-6x slower than nx. Build ``set(G)`` ONCE and test
        # membership at C speed, but only when nbunch is large enough to amortize
        # the O(V) build (>= ~V/4 nodes); a tiny nbunch on a large graph keeps
        # the per-node path (no whole-graph over-build). ~2.4-2.7x faster.
        # br-r37-c1-w4754: nx's ``nbunch_iter`` filters a SEQUENCE nbunch against
        # ``self._adj``, while the single-node form above tests ``nbunch in self``
        # (``_node``) — an asymmetry mirrored here deliberately. The two mappings can
        # only disagree when NetworkX private storage is assigned to one of them, so
        # an ordinary graph keeps the ``set(G)`` fast path above untouched; a
        # private-storage graph switches to the adjacency mapping, which excludes an
        # assigned ``_node`` key that has no adjacency row exactly as nx excludes it.
        private = _has_networkx_private_storage(G)
        container = G.adj if private else G
        if type(G) in _CONCRETE_FNX_GRAPH_TYPES and not private and (
            len(nb_list) * 4 >= len(G)
            or vars(G).get("_fnx_native_node_key_set_state") == G.nodes_seq
        ):
            # br-r37-c1-5c2qc: the node set this filters against was rebuilt,
            # set(G), on every subgraph() - 11.5 us of a 36 us
            # DiGraph.subgraph(333 of 1000), which networkx makes in 18 us. The
            # graph's cached node-key set (the one non_neighbors reads) is the
            # same set, rebuilt only when nodes_seq moves; a small nbunch on a
            # large graph still takes the per-node path unless the set is
            # already built.
            gnodes = _cached_native_node_key_set(G, G._native_node_keys)
        else:
            gnodes = set(container) if len(nb_list) * 4 >= len(G) else None
        if gnodes is not None:
            # br-r37-c1-yioox: the per-node loop hashed every node THREE times
            # — an explicit hash() for the error contract, again for the
            # membership test, and again for the add. The comprehension does
            # two, dropping the Python-level hash() CALL, which was the
            # expensive one.
            #
            # NOT an intersection, though it looks like one: `set(nb_list) &
            # gnodes` builds the set in an order determined by the operands, so
            # the induced subgraph's NODE ITERATION ORDER stopped matching
            # networkx's — seed-dependently, since string hashing is randomised
            # per process. It passed on 2 of 5 PYTHONHASHSEED values and failed
            # on 3. The comprehension adds in nbunch order exactly as the old
            # loop did, so insertion order is preserved.
            #
            # The unhashable check rides on the set membership here, which DOES
            # raise TypeError — unlike `n in G`, whose __contains__ answers
            # False for an unhashable argument exactly as networkx's does. The
            # offender is located only on the error path, where cost is
            # irrelevant.
            try:
                allowed_nodes = {node for node in nb_list if node in gnodes}
            except TypeError as exc:
                for node in nb_list:
                    try:
                        _HASH_PROBE.get(node)
                    except TypeError:
                        raise NetworkXError(
                            f"Node {node} in sequence nbunch is not a valid node."
                        ) from exc
                raise
            else:
                # br-r37-c1-c99d9: `gnodes` is a SET, and a set is the ONE
                # unhashable shape a set cannot see. CPython converts a `set`
                # (and a set SUBCLASS) to a `frozenset` for `x in aset`, so
                # `set() in gnodes` answers False instead of raising — the
                # `except TypeError` above never fires, the node is silently
                # DROPPED, and `G.subgraph([set()])` returned an empty subgraph
                # where networkx raises. Every other unhashable shape — list,
                # dict, bytearray — does raise there and is already handled.
                #
                # NOT FIXED BY MAKING `gnodes` A DICT, which is the obvious
                # move and was measured: `dict.fromkeys(G)` costs 1.72x
                # `set(G)` to build and 1.09x to filter through, 35 percent on
                # the whole branch — and this branch exists precisely because
                # it is the fast one (br-r37-c1-50w8n, ~2.4-2.7x).
                #
                # A set can NEVER be a node, so it is always among the dropped;
                # the walk therefore runs only when something was dropped, and
                # each step is a C type check rather than the `_HASH_PROBE.get`
                # CALL the sibling branch below makes. Duplicates shorten the
                # set too and pay one cheap pass that finds nothing, exactly as
                # they do there.
                if len(allowed_nodes) != len(nb_list):
                    for node in nb_list:
                        if isinstance(node, set):
                            raise NetworkXError(
                                f"Node {node} in sequence nbunch is not a valid node."
                            )
        else:
            # Small nbunch on a large graph: no whole-graph set was built, so
            # membership stays per-node and the explicit hash stays with it.
            # br-r37-c1-subhash: the explicit hash runs only on a MISS. A node
            # the membership test FOUND was located by its hash, so hashing it
            # again to prove it is hashable is work whose answer the lookup
            # already gave -- and this branch is the common one for a subgraph,
            # since it is taken whenever the nbunch is small relative to the
            # graph. Measured: the per-node walk is 66ns a node at k=64, of
            # which the hash CALL is about 19ns, so roughly 29% of this loop.
            #
            # Equivalent on all three inputs, which is the whole argument:
            #   hashable + present -> found, added; the old hash could not have
            #     raised for a node the lookup just located by hash.
            #   hashable + absent  -> not found, hash succeeds, not added.
            #   UNHASHABLE         -> `node in container` answers False WITHOUT
            #     raising (fnx's __contains__ matches networkx's here), so the
            #     miss path is reached and the hash raises exactly as before.
            # The third case is why the hash cannot simply be deleted, and it is
            # covered by a probe on both container kinds -- the node view and,
            # under assigned private storage, `G.adj`.
            # br-r37-c1-subcomp: the membership walk is a set COMPREHENSION,
            # so the accumulate happens in C instead of through a bound
            # `set.add` per node. Measured on a 64-node nbunch: 3.733us for the
            # loop against 3.020us for the comprehension.
            #
            # The unhashable contract still holds, and the verification pass is
            # only reached when something was actually dropped. `node in
            # container` answers False for an unhashable node WITHOUT raising,
            # so a drop is the only signal that one may have been present -
            # and a drop is equally what an absent-but-hashable node produces,
            # which is why the pass re-hashes rather than assuming.
            #
            # DUPLICATES also shorten the set, so `[1, 1, 2]` takes the pass
            # too. That costs one extra O(k) walk on a duplicated nbunch and
            # keeps the answer right; it never changes one.
            allowed_nodes = {node for node in nb_list if node in container}
            if len(allowed_nodes) != len(nb_list):
                for node in nb_list:
                    try:
                        _HASH_PROBE.get(node)
                    except TypeError as exc:
                        raise NetworkXError(
                            f"Node {node} in sequence nbunch is not a valid node."
                        ) from exc

    return _NodeSetFilter(allowed_nodes, copy_nodes=False)


def subgraph(G, nbunch):
    """Return subgraph induced by nbunch."""
    return subgraph_view(
        G,
        filter_node=_subgraph_filter_from_nbunch(G, nbunch),
    )


def induced_subgraph(G, nbunch):
    """Return induced subgraph (alias for subgraph)."""
    return subgraph(
        G,
        nbunch,
    )


def edge_subgraph(G, edges):
    """Return subgraph induced by edges."""
    edges = set(edges)
    nodes = set()
    for edge in edges:
        nodes.update(edge[:2])

    if G.is_multigraph():
        if G.is_directed():
            visible_edges = {(u, v, k) for u, v, k in edges}

            def filter_edge(u, v, key):
                return (u, v, key) in visible_edges

        else:
            visible_edges = edges | {(v, u, k) for u, v, k in edges}

            def filter_edge(u, v, key):
                return (u, v, key) in visible_edges

    else:
        if G.is_directed():
            visible_edges = {(u, v) for u, v in edges}

            def filter_edge(u, v):
                return (u, v) in visible_edges

        else:
            visible_edges = edges | {(v, u) for u, v in edges}

            def filter_edge(u, v):
                return (u, v) in visible_edges

    filter_edge._fnx_edge_subgraph_selected_edges = edges

    return subgraph_view(
        G,
        # NetworkX passes this set through ``show_nodes``, which constructs a
        # second set.  Its CPython table layout is observable when the filtered
        # view uses the sparse-node iteration shortcut, and in turn determines
        # directed edge emission order.
        filter_node=_NodeSetFilter(nodes),
        filter_edge=filter_edge,
    )


def subgraph_view(G, *, filter_node=_subgraph_view_no_filter_default, filter_edge=_subgraph_view_no_filter_default):
    """Filtered live view of graph.

    br-r37-c1-svfilter: nx's signature uses ``no_filter`` (a callable
    that always returns True) as the default for both ``filter_node``
    and ``filter_edge``.  fnx had used ``None`` as the default, so
    ``inspect.signature(fnx.subgraph_view)`` reported
    ``filter_node=None`` instead of ``filter_node=<no_filter>`` —
    breaking signature-parity-introspecting code.  Match nx's default
    callable.  Behavior unchanged: ``_generic_filtered_graph_view``
    treats ``no_filter`` (which always returns True) and ``None``
    (interpreted as no filter) identically.
    """
    return _generic_filtered_graph_view(
        G,
        filter_node=filter_node,
        filter_edge=filter_edge,
    )


def restricted_view(G, nodes, edges):
    """View with specified nodes and edges removed.

    Parameter names match networkx's public signature
    ``restricted_view(G, nodes, edges)`` — earlier fnx used
    ``nodes_to_remove``/``edges_to_remove`` which broke keyword calls.
    """
    nodes_to_remove = nodes
    edges_to_remove = edges
    hidden_nodes = set(nodes_to_remove)

    def filter_node(node):
        return node not in hidden_nodes

    if G.is_multigraph():
        if G.is_directed():
            hidden_edges = set(edges_to_remove)

            def filter_edge(u, v, key):
                return (u, v, key) not in hidden_edges

        else:
            hidden_edges = {
                (frozenset((u, v)), key) for u, v, key in edges_to_remove
            }

            def filter_edge(u, v, key):
                return (frozenset((u, v)), key) not in hidden_edges

    else:
        if G.is_directed():
            hidden_edges = set(edges_to_remove)

            def filter_edge(u, v):
                return (u, v) not in hidden_edges

        else:
            hidden_edges = {frozenset((u, v)) for u, v in edges_to_remove}

            def filter_edge(u, v):
                return frozenset((u, v)) not in hidden_edges

    return subgraph_view(
        G,
        filter_node=filter_node,
        filter_edge=filter_edge,
    )


def reverse_view(G):
    """View with reversed edges.

    br-r37-c1-n7rgh: nx is @not_implemented_for('undirected'); the
    underlying reverse() raises NetworkXError for undirected
    inputs, but nx raises NetworkXNotImplemented before reaching
    that code.
    """
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    return _reverse_directed_view_for(G)


_NON_NEIGHBORS_ADJ = {cls: vars(cls).get("_adj") for cls in _CONCRETE_FNX_GRAPH_TYPES}


def non_neighbors(graph, node):
    """Returns the non-neighbors of the node in the graph."""
    cls = type(graph)
    if _is_networkx_graph(graph) or (
        cls in _NON_NEIGHBORS_ADJ and (
            vars(cls).get("_adj") is not _NON_NEIGHBORS_ADJ[cls]
            or _PRIVATE_ADJ_OVERRIDE in vars(graph)
            or _PRIVATE_SUCC_OVERRIDE in vars(graph)
        )
    ):
        # Assigned adjacency may contain a different key set from the node
        # store. Evaluate both keys views in order so a row provider can also
        # change which nodes are visible to the difference.
        return graph._adj.keys() - graph._adj[node].keys() - {node}

    _HASH_PROBE.get(node)
    # br-r37-c1-n4j4k: networkx returns G._adj.keys() - G._adj[node].keys() -
    # {node}. On dict rows that is a set of the node dict (its table sized once
    # for every node), the row discarded from it, then a set difference that
    # copies what is left into a table of its own size - a result that iterates
    # in networkx's order only when those operations run, as here, on a set laid
    # out as set(node dict) is.
    if type(graph) is DiGraph and not _has_networkx_private_storage(graph):
        nodes = _cached_native_node_key_set(graph, graph._native_node_keys).copy()
        nodes.difference_update(graph._native_successor_row_dict(node))
        return nodes - {node}
    if type(graph) is Graph and not _has_networkx_private_storage(graph):
        nodes = _cached_native_node_key_set(graph, graph._native_node_keys).copy()
        nodes.difference_update(graph._native_adjacency_row_dict(node))
        return nodes - {node}
    if node not in graph:
        raise KeyError(node)
    # br-r37-c1-qkq2h: bypass AdjacencyView/AtlasView via raw Rust
    # neighbors binding when the graph has no nx-private storage and
    # isn't a multigraph. Profiling on BA200 showed the AdjacencyView
    # path was 6-10x slower than nx's direct dict access; same
    # wrapper-bypass family as find_cliques (lgyq8), square_clustering
    # (7t95c), dominating_set (02djy).
    _raw_nbrs = _raw_neighbors_dispatch(graph)
    if _raw_nbrs is not None:
        row = _raw_nbrs(graph, node)
    elif type(graph) in _CONCRETE_FNX_GRAPH_TYPES:
        # multigraph: G[node] is the native O(deg) adjacency row;
        # G.adj[node] would re-materialise the whole AdjacencyView
        # (~900x slower on a 2k-node MultiGraph).
        row = graph[node]
    else:
        row = graph.adj[node]
    row_source = graph
    while isinstance(row_source, _ReverseDirectedViewBase):
        row_source = row_source._graph
    if not _nx_rows_are_dicts(row_source):
        # A filtered or undirected view's rows are coreview Mappings, whose
        # KeysView difference grows its set one add at a time.
        row = set(row)
        return {w for w in graph if w not in row} - {node}
    # br-r37-c1-nodekeys: enumerate ALL node display objects in ONE native call
    # instead of crossing PyO3 per node.
    native_keys = getattr(graph, "_native_node_keys", None)
    if native_keys is not None and type(graph) in _CONCRETE_FNX_GRAPH_TYPES:
        nodes = dict.fromkeys(native_keys())
    else:
        nodes = dict.fromkeys(graph)
    return nodes.keys() - row - {node}


_NON_EDGES_ROW_CACHE_MIN_NODES = 128
_NON_EDGES_ROW_CACHE_MAX_PAIRS = 1_000_000


_NON_EDGES_CACHE_READERS = {
    name: vars(Graph).get(name)
    for name in (
        "__getattribute__", "__dict__", "__iter__", "__getitem__", "adj",
        "_adj", "_node", "nodes_seq", "edges_seq", "_native_has_adj_py_keys",
    )
}


def _non_edges_cache_allowed(graph):
    if not _native_graph_class_readers_unchanged(graph, Graph, _NON_EDGES_CACHE_READERS):
        return False
    storage = vars(graph)
    return (
        not _has_networkx_private_storage(graph)
        and ("adj" not in storage or storage["adj"] is storage.get("_fnx_view_adj"))
        and not graph._native_has_adj_py_keys()
    )


def _non_edges_undirected_rows(graph, nodes):
    while nodes:
        u = nodes.pop()
        for v in nodes - set(graph[u]):
            yield (u, v)


def _non_edges_undirected_row_cached(graph, nodes):
    # Keep the original set (including its pop cursor and collision layout)
    # even on a cache hit. Rebuilding it from the remaining labels changes
    # the order of later differences after an edge mutation.
    token = (graph.nodes_seq, graph.edges_seq)
    storage = vars(graph)
    cached = storage.get("_fnx_non_edges_row_cache")
    cached_rows = None
    if cached is not None and len(cached) == 2 and cached[0] == token:
        cached_rows = iter(cached[1])
    new_rows = []
    pair_count = 0
    while nodes:
        # Accessors and private mappings can change without advancing either
        # topology counter. Finish the current row, then honor the new reader.
        if not _non_edges_cache_allowed(graph) or (graph.nodes_seq, graph.edges_seq) != token:
            yield from _non_edges_undirected_rows(graph, nodes)
            return
        u = nodes.pop()
        if cached_rows is None:
            row = nodes - set(graph[u])
            pair_count += len(row)
            if pair_count <= _NON_EDGES_ROW_CACHE_MAX_PAIRS:
                row = tuple(row)
                new_rows.append(row)
            else:
                new_rows.clear()
                for v in row:
                    yield (u, v)
                yield from _non_edges_undirected_rows(graph, nodes)
                return
        else:
            row = next(cached_rows)
        for v in row:
            yield (u, v)

    if (
        cached_rows is None
        and _non_edges_cache_allowed(graph)
        and (graph.nodes_seq, graph.edges_seq) == token
    ):
        storage["_fnx_non_edges_row_cache"] = (token, tuple(new_rows))


def non_edges(graph):
    """Returns the nonexistent edges in the graph."""
    if graph.is_directed():
        for u in graph:
            for v in non_neighbors(graph, u):
                yield (u, v)
        return

    nodes = set(graph)
    if (
        len(nodes) >= _NON_EDGES_ROW_CACHE_MIN_NODES
        and _non_edges_cache_allowed(graph)
        and all(type(node) in (str, int, bool, float, bytes) for node in nodes)
    ):
        yield from _non_edges_undirected_row_cached(graph, nodes)
    else:
        yield from _non_edges_undirected_rows(graph, nodes)
