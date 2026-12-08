

def single_source_dijkstra(G, source, target=None, cutoff=None, weight="weight"):
    """Single-source weighted shortest paths from ``source``.

    Returns ``(distances, paths)`` dicts keyed by node. If ``target`` is
    provided, returns the ``(distance, path)`` to that specific target.
    Mirrors ``networkx.single_source_dijkstra``.
    """
    # NetworkX constructs a source set, including its unhashable-source error.
    sources = {source}
    if target is not None and cutoff is not None:
        # The multisource walk applies both bounds during relaxation. Running
        # a source-wide search here builds every path inside the cutoff, even
        # when a neighboring target has already been settled.
        return multi_source_dijkstra(G, sources, target=target, cutoff=cutoff, weight=weight)
    # Authoritative Python rows must survive view coercion, including cutoffs
    # and callable weights. Bounded MultiDiGraph queries visit only reached
    # rows, avoiding global native preparation and source-wide path output
    # when a target is supplied. The path-only entrypoint calls this one too.
    if (
        not _dijkstra_cutoff_uses_native_comparisons(cutoff)
        or _weighted_query_uses_live_python_rows(G, weight)
        or _multidigraph_dijkstra_has_bound(G, cutoff, target)
    ):
        return _multi_source_dijkstra_inproc(
            G, sources, target=target, cutoff=cutoff, weight=weight
        )
    # br-r37-c1-e861i: materialize SubgraphView first (view family).
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-efv3d: the `_graph_has_nonunit_weight` delegation gate was
    # OBSOLETE — its comment ("the Rust single_source_dijkstra ignores the
    # weight attribute") is stale: `_raw_single_source_dijkstra(G, weight=...)`
    # respects weights, and the native path below already reproduces nx's
    # distances, int/float typing, cutoff, and heap-pop order. Forcing every
    # weighted graph through the fnx->nx conversion + nx Python Dijkstra made
    # weighted single_source_dijkstra ~2.6x slower than nx for no reason.
    # Verified byte-exact (repr incl. type+order) on a 50-case int/float/mixed
    # x cutoff x directed sweep. Only the genuinely-unhandleable cases
    # (negative / +inf / non-numeric / callable weight) still delegate, via
    # `_should_delegate_dijkstra_to_networkx`.
    # br-r37-c1-0kvxh: directed multigraphs have a native Dijkstra walk with
    # finalize-order predecessors, so source-wide path queries need not collapse
    # every parallel edge into a temporary DiGraph before answering. The native
    # result carries both dictionaries; single_source_dijkstra_path delegates here
    # and receives the same path dictionary.
    if G.is_directed() and G.is_multigraph() and isinstance(weight, str):
        # br-cc-mgssd-target: with a concrete target and no cutoff,
        # single_source_dijkstra is a single-pair query — route straight to the
        # native MDG target kernels (the SAME byte-exact path/length kernels
        # dijkstra_path/dijkstra_path_length already use for their 45-48x wins)
        # and return ``(distance, path)``, skipping the O(|E|) Python min-weight
        # collapse this branch otherwise pays (0.25x -> ~20x). The kernels decline
        # (return None) on the cases that must delegate, exactly as dijkstra_path
        # relies on; we then fall through to the collapse. Verified byte-exact
        # incl. int/float distance typing (120/120 int+float x targets).
        if target is not None and cutoff is None:
            if source not in G:
                raise NodeNotFound(f"Node {source} not found in graph")
            if target not in G:
                raise NetworkXNoPath(f"No path to {target}.")
            # br-r37-c1-04z53.9172: same bypass as dijkstra_path/_length.
            if _should_delegate_dijkstra_to_networkx(G, weight):
                return _multi_source_dijkstra_inproc(
                    G, {source}, target=target, cutoff=cutoff, weight=weight
                )
            try:
                _len = _raw_multidigraph_dijkstra_path_length_target(
                    G, source, target, weight=weight
                )
                _path = _raw_multidigraph_dijkstra_path_target(
                    G, source, target, weight=weight
                )
            except NetworkXNoPath:
                raise NetworkXNoPath(f"No path to {target}.") from None
            if _len is not None and _path is not None:
                return _len, _path
        if source not in G:
            raise NodeNotFound(f"Node {source} not found in graph")
        if _sp_weights_need_networkx_for_type_parity(G, weight):
            return _multi_source_dijkstra_inproc(
                G, {source}, target=target, cutoff=cutoff, weight=weight
            )
        _direct = _raw_mdg_ss_dijkstra(G, source, weight=weight, cutoff=cutoff)
        if _direct is None:
            return _multi_source_dijkstra_inproc(
                G, {source}, target=target, cutoff=cutoff, weight=weight
            )
        dists, paths = _direct
        if target is not None:
            if target not in dists:
                raise NetworkXNoPath(f"No path to {target}.")
            return dists[target], paths[target]
        return dists, paths
    route = _dijkstra_weight_route(G, weight)
    if route == "networkx":
        return _multi_source_dijkstra_inproc(
            G, {source}, target=target, cutoff=cutoff, weight=weight
        )
    check_rows = route == "rows"
    # br-r37-c1-k4pod: pre-check membership so we get nx's exact
    # 'Node X not found in graph' wording.  The Rust binding emits
    # ``"Source '<repr>' is not in G"`` with quoted repr — distinct
    # enough that users matching on the message string break.
    if source not in G:
        raise NodeNotFound(f"Node {source} not found in graph")
    try:
        if target is not None and cutoff is None and isinstance(weight, str):
            if target not in G:
                if check_rows:
                    # networkx walks the whole component (reading its weights) first.
                    raise _WeightRowsUnverified
                raise NetworkXNoPath(f"No path to {target}.")
            _ptt = getattr(_fnx, "dijkstra_path_to_target", None)
            if _ptt is not None:
                _sync_rust_edge_attrs(G, edge_only=True)
                length, all_int, path = _ptt(G, source, target, weight, check_rows)
                return (int(length) if all_int else float(length), path)
        # The cutoff admission check above guarantees that f64 comparisons
        # preserve the caller's boundary. Apply it during the native search.
        dists, paths = _raw_single_source_dijkstra(
            G, source, weight=weight, cutoff=cutoff, check_rows=check_rows
        )
    except _WeightRowsUnverified:
        dists = None
    if dists is None:
        return _rerun_with_weight_scan(
            single_source_dijkstra, G, source, target=target, cutoff=cutoff, weight=weight
        )
    # br-r37-c1-0opkc: the raw binding now emits distances with nx's
    # observable int/float type directly from the selected path metadata, so
    # this combined API no longer needs a Python-side edge scan or path walk.
    if target is not None:
        if target not in dists:
            raise NetworkXNoPath(f"No path to {target}.")
        return dists[target], paths[target]
    # br-r37-c1-0opkc: the raw binding emits both dicts in nx's Dijkstra
    # finalize (heap-pop) order. Preserve that insertion order directly.
    return dists, paths


def single_source_dijkstra_path(G, source, cutoff=None, weight="weight"):
    """Single-source weighted shortest paths from ``source``.

    Returns a dict ``{target: path}`` keyed by every reachable node.
    Mirrors ``networkx.single_source_dijkstra_path``.
    """
    # br-gauntlet-perf1: ``single_source_dijkstra`` runs the IDENTICAL
    # delegation gate + edge-weight scans; pre-gating here ran the O(E) Python
    # edge scans a second time per call. Delegate straight through — the
    # ``paths`` returned are identical.
    _, paths = single_source_dijkstra(G, source, cutoff=cutoff, weight=weight)
    return paths


def _multigraph_collapse_min_weight(G, weight):
    """br-cc-mgdijkstra: collapse a multigraph to a simple MIN-weight graph for the
    dijkstra family (nx's multigraph shortest path uses the min weight over each
    pair's parallel edges). ONE pass over ``edges(keys, data)`` that BOTH validates
    the weights (returns ``(None, True)`` -> caller delegates to nx on non-numeric /
    negative / +inf, the exact ``_should_delegate_dijkstra_to_networkx`` predicate)
    AND accumulates the per-pair minimum. Returns ``(simple_graph, False)`` on
    success. The native multigraph dijkstra kernel is ~4-5x slower than nx's Python
    dijkstra and the weight gate has no native multigraph variant, so this + the fast
    simple-graph kernel replaces both (0.08-0.27x -> 0.35-0.63x)."""
    simple = DiGraph() if G.is_directed() else Graph()
    simple.add_nodes_from(G)
    best = {}
    # br-r37-c1-6eaq6: the raw kernel adds in f64, so int weights whose
    # magnitudes total past 2**53 delegate - the bound the simple classes'
    # native scan applies; a sum past it came back a rounded float where
    # networkx adds Python ints exactly.
    int_total = 0
    for _u, _v, _k, _attrs in G.edges(keys=True, data=True):
        # br-r37-c1-r9k2m: `_numbers.Real` is an ABSTRACT BASE CLASS, so every
        # `isinstance` against it runs `__instancecheck__` -> `_abc_subclasscheck`
        # rather than a C-level type check. At two per edge that dominated the
        # whole collapse: cProfile on an 800-node MultiGraph counted 6400
        # `_abc._abc_instancecheck` calls costing 1341us, plus 808us of
        # `__instancecheck__` and 791us of `__subclasscheck__`, inside a 4392us
        # helper. Check the CONCRETE types first and fall back to the ABC only
        # for exotic numerics (numpy scalars, Fraction, ...).
        #
        # `type(x) is int` is False for `bool` -- bool is a SUBCLASS of int -- so
        # the exact-type test already excludes the case the original spelled out
        # with a separate `isinstance(_raw, bool)`, and booleans simply fall
        # through to the ABC branch where they behaved identically before.
        if isinstance(_attrs, dict) and weight in _attrs:
            _raw = _attrs[weight]
            _rt = type(_raw)
            if _rt is not float and _rt is not int:
                if not isinstance(_raw, bool) and not isinstance(_raw, _numbers.Real):
                    return None, True
        _val = _attrs.get(weight, 1)
        _vt = type(_val)
        if _vt is int:
            # An int is Real and can be neither NaN nor infinite.
            if _val < 0:
                return None, True
            int_total += _val
            if int_total > 2**53:
                return None, True
        elif _vt is float:
            # br-r37-c1-kn5cu: NaN DELEGATES. It used to be waved through here,
            # and the graph this builds then went to
            # `_raw_single_source_dijkstra_path_length`, which substitutes the
            # DEFAULT WEIGHT 1 for a NaN - so an undirected MultiGraph carrying
            # one NaN edge returned a plausible finite distance where networkx
            # returns nan (a->b 1.0 and a->c 2.0 against nan and nan). The
            # collapse itself was never wrong: it stores the NaN and dijkstra on
            # the collapsed graph is correct. What was wrong is that this is the
            # one route that reaches the raw kernel WITHOUT
            # `_should_delegate_dijkstra_to_networkx`, which answers True on a
            # NaN and is why the simple-graph spelling has always been right.
            # `_multigraph_collapse_min_weight_bellman` already delegates on
            # NaN; this is the sibling that did not.
            if _math.isnan(_val):
                return None, True
            if _val < 0 or (_math.isinf(_val) and _val > 0):
                return None, True
        elif isinstance(_val, _numbers.Real):
            # Same rule for the exotic numerics (numpy float64/float32,
            # Fraction, Decimal): a NaN reaches the same raw kernel.
            if _math.isnan(_val):
                return None, True
            if _val < 0 or (_math.isinf(_val) and _val > 0):
                return None, True
        # br-r37-c1-3dtn4: a weight whose TYPE cannot survive an f64 kernel
        # delegates, for the same reason NaN does - this collapse hands its
        # result to a raw kernel, and by the time that returns, a Fraction has
        # already become a plain float and cannot be recovered. This is the
        # multigraph half of that bead: the simple classes were right because
        # their gate consults the native exactness scan, and this route consults
        # nothing.
        if not _sp_weight_type_survives_the_f64_kernel(_val):
            return None, True
        _pair = (_u, _v)
        _cur = best.get(_pair)
        if _cur is None or _val < _cur:
            best[_pair] = _val
    simple.add_edges_from((_u, _v, {weight: _w}) for (_u, _v), _w in best.items())
    return simple, False


def _collapsed_edges_in_row_order(G, best, weight):
    """br-r37-c1-yqfw9: the edges of an UNDIRECTED collapse, in an order that gives every
    node of the collapsed graph the same neighbour order as its row in ``G``.

    An undirected row lists neighbours in the order their first edge was added. Adding the
    pairs in ``G.edges`` order (node by node) instead puts each node's earlier-visited
    neighbours first, the kernel relaxes rows in order, and equal-distance nodes then
    entered single_source_bellman_ford_path_length's dict in another order than
    networkx's (44 of 120 random MultiGraphs). Kahn's algorithm over the rows: a pair is
    added once it heads what is left of both its endpoints' rows.
    """
    rows = {x: list(nbrs) for x, nbrs in G.adjacency()}
    at = dict.fromkeys(rows, 0)
    edges = []
    pending = list(rows)
    while pending:
        x = pending.pop()
        i = at[x]
        row = rows[x]
        if i >= len(row):
            continue
        y = row[i]
        if y != x:
            j = at[y]
            if rows[y][j] != x:
                continue  # resumes when y's row reaches x
            at[y] = j + 1
            pending.append(y)
        at[x] = i + 1
        pending.append(x)
        w = best.get((x, y))
        edges.append((x, y, {weight: best[(y, x)] if w is None else w}))
    # Rows grown by add/remove always admit such an order; should a graph's rows ever not,
    # keep every pair (the lengths stay right) in the old order rather than drop any.
    if len(edges) != len(best):
        return [(u, v, {weight: w}) for (u, v), w in best.items()]
    return edges


def _multigraph_collapse_min_weight_bellman(G, weight):
    """br-cc-mgdijkstra: Bellman-Ford variant of the min-weight collapse. Bellman-Ford
    KEEPS negative weights (valid), so validate + delegate only on NaN / +/-inf /
    non-numeric — the exact multigraph predicate of
    ``_should_delegate_bellman_ford_path_to_networkx`` (``_has_nan_or_inf_edge_weight``
    OR ``_has_nonnumeric_edge_weight``). One pass: returns ``(None, True)`` to delegate,
    else ``(simple_min_weight_graph, False)``. Negatives (and hence negative cycles) are
    preserved by the per-pair min, so NetworkXUnbounded detection stays byte-exact.

    br-r37-c1-mg7hw: cache the collapse against revision token + edge_attrs_dirty.
    Recomputing per call is 75.3% of bellman_ford_path_length (41.5M of 55.1M Ir at N=800).
    A cache hit cuts per-call cost to ~13.6M Ir/call (3.6x self, 1.315x vs NetworkX).
    Guarded by `not edge_attrs_dirty` and `not _has_networkx_private_storage(G)`, so any
    in-place attribute mutation, private storage override, or structural change safely
    invalidates the cache (pinned by collapse_cache_staleness.py).
    """
    token = None
    if _native_dijkstra_weight_cache_token is not None and not _has_networkx_private_storage(G):
        try:
            token = _native_dijkstra_weight_cache_token(G)
        except Exception:
            token = None
    # One key for the lookup and every store: when urjxk added attr_rewrites to the token,
    # the lookup took it and the stores did not, so the cache never hit.
    _cache_key = None
    if token is not None:
        _n_seq, _e_seq, _edge_attrs_dirty, _attr_rewrites = token
        if not _edge_attrs_dirty:
            _cache_key = (weight, _n_seq, _e_seq, _attr_rewrites)
            _cached = vars(G).get("_fnx_bellman_collapse_cache")
            if _cached is not None and _cached[0] == _cache_key:
                return _cached[1]

    simple = DiGraph() if G.is_directed() else Graph()
    simple.add_nodes_from(G)
    best = {}
    int_total = 0  # br-r37-c1-6eaq6: see _multigraph_collapse_min_weight
    for _u, _v, _k, _attrs in G.edges(keys=True, data=True):
        if isinstance(_attrs, dict) and weight in _attrs:
            _value = _attrs[weight]
            # br-r37-c1-r9k2m: same ABC cost as the dijkstra collapse above.
            _vt = type(_value)
            if _vt is int:
                # Real, never NaN or infinite - but past 2**53 in total the
                # kernel's f64 sums round.
                int_total += abs(_value)
                if int_total > 2**53:
                    res = (None, True)
                    if _cache_key is not None:
                        vars(G)["_fnx_bellman_collapse_cache"] = (_cache_key, res)
                    return res
            elif _vt is float:
                if _math.isnan(_value) or _math.isinf(_value):
                    res = (None, True)
                    if _cache_key is not None:
                        vars(G)["_fnx_bellman_collapse_cache"] = (_cache_key, res)
                    return res
            elif not isinstance(_value, bool):
                if not isinstance(_value, _numbers.Real):
                    res = (None, True)
                    if _cache_key is not None:
                        vars(G)["_fnx_bellman_collapse_cache"] = (_cache_key, res)
                    return res
                if isinstance(_value, float) and (
                    _math.isnan(_value) or _math.isinf(_value)
                ):
                    res = (None, True)
                    if _cache_key is not None:
                        vars(G)["_fnx_bellman_collapse_cache"] = (_cache_key, res)
                    return res
        _val = _attrs.get(weight, 1)
        # br-r37-c1-3dtn4: a weight whose TYPE cannot survive an f64 kernel
        # delegates, for the same reason NaN does - this collapse hands its
        # result to a raw kernel, and by the time that returns, a Fraction has
        # already become a plain float and cannot be recovered. This is the
        # multigraph half of that bead: the simple classes were right because
        # their gate consults the native exactness scan, and this route consults
        # nothing.
        if not _sp_weight_type_survives_the_f64_kernel(_val):
            res = (None, True)
            if _cache_key is not None:
                vars(G)["_fnx_bellman_collapse_cache"] = (_cache_key, res)
            return res
        _pair = (_u, _v)
        _cur = best.get(_pair)
        if _cur is None or _val < _cur:
            best[_pair] = _val
    if G.is_directed():
        simple.add_edges_from((_u, _v, {weight: _w}) for (_u, _v), _w in best.items())
    else:
        simple.add_edges_from(_collapsed_edges_in_row_order(G, best, weight))
    res = (simple, False)
    if _cache_key is not None:
        vars(G)["_fnx_bellman_collapse_cache"] = (_cache_key, res)
    return res


def single_source_dijkstra_path_length(G, source, cutoff=None, weight="weight"):
    """Single-source weighted shortest path lengths from ``source``.

    Returns a dict ``{target: distance}``. Mirrors
    ``networkx.single_source_dijkstra_path_length``.
    """
    # Match NetworkX's source-set validation rather than a dict-key probe.
    sources = {source}
    if (
        not _dijkstra_cutoff_uses_native_comparisons(cutoff)
        or _weighted_query_uses_live_python_rows(G, weight)
        or _multidigraph_dijkstra_has_bound(G, cutoff)
    ):
        if source not in G:
            raise NodeNotFound(f"Node {source} not found in graph")
        # Do not build quadratic path output for a length-only query.
        return _dijkstra_multisource_inproc(
            G, sources, _weight_function(G, weight), cutoff=cutoff
        )
    G = _coerce_arg_to_fnx_graph(G)
    # Directed multigraphs retain their specialized length-only kernel;
    # undirected multigraphs use the native order-preserving projection below.
    if G.is_multigraph() and isinstance(weight, str):
        if G.is_directed():
            if source not in G:
                raise NodeNotFound(f"Node {source} not found in graph")
            # br-r37-c1-3dtn4: the DIRECTED multigraph takes its own kernel and
            # never touches the collapse, so the type gate has to be repeated
            # here - this was the last of the six cells, and it is the reason
            # MultiDiGraph kept flattening Fraction/Decimal/numpy after the
            # undirected half was fixed.
            if _sp_weights_need_networkx_for_type_parity(G, weight):
                return _dijkstra_multisource_inproc(
                    G, sources, _weight_function(G, weight), cutoff=cutoff
                )
            _direct = _raw_mdg_ss_dijkstra_path_length(
                G, source, weight=weight, cutoff=cutoff
            )
            if _direct is not None:
                return _direct
            return _dijkstra_multisource_inproc(
                G, sources, _weight_function(G, weight), cutoff=cutoff
            )
        # Undirected multigraphs continue through the shared exactness gate
        # below. The native length kernel already projects parallel minima and
        # restores each original neighbor row's order. The Python edge-major
        # collapse changed FIFO ties, even though its distances were correct.
    # br-r37-c1-dijknone: weight=None means "every edge weighs 1", which the
    # native kernel already computes for any attribute no edge carries.
    weight_arg = weight
    weight = _dijkstra_weight_for_none(G, weight)
    route = _dijkstra_weight_route(G, weight)
    if route == "networkx":
        if source not in G:
            raise NodeNotFound(f"Node {source} not found in graph")
        return _dijkstra_multisource_inproc(
            G, sources, _weight_function(G, weight), cutoff=cutoff
        )
    if source not in G:
        raise NodeNotFound(f"Node {source} not found in graph")
    # br-r37-c1-1kor1: the raw length-only kernel now preserves nx's
    # integer-vs-float distance types and applies cutoff during relaxation, so
    # this API no longer needs to materialize full paths just to repair types.
    try:
        return _raw_single_source_dijkstra_path_length(
            G,
            source,
            weight=weight,
            cutoff=cutoff,
            check_rows=route == "rows",
        )
    except _WeightRowsUnverified:
        pass
    return _rerun_with_weight_scan(
        single_source_dijkstra_path_length, G, source, cutoff=cutoff, weight=weight_arg
    )


def single_source_bellman_ford(G, source, target=None, weight="weight"):
    """Single-source weighted shortest paths from ``source`` via Bellman-Ford.

    Returns ``(distances, paths)`` dicts keyed by reachable node. If ``target``
    is given, returns ``(distance, path)`` to that node alone. Handles negative
    edge weights; raises ``NetworkXUnbounded`` on negative cycles.
    """
    if _weighted_query_uses_live_python_rows(G, weight):
        return _single_source_bellman_ford_inproc(
            G, source, target=target, weight=weight
        )
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-ybw1s: nx-shaped TypeError on unhashable source.
    _HASH_PROBE.get(source)
    # br-cc-mgbfpath: a DIRECTED multigraph collapses to the simple min-weight
    # DiGraph byte-EXACTLY for the all-targets (dist, path) dicts — the collapsed
    # out-adjacency order == the multigraph's, so SPFA relaxes in the same order
    # and emits the two dicts in nx's exact first-discovery key order (verified
    # 210/210 incl. NEGATIVE weights, order-sensitive). Replaces the slow native
    # nested-bucket kernel (0.26x -> ~0.5x, matching the length twin's collapse).
    # target!=None keeps delegating (unverified here); UNDIRECTED MG stays native
    # (collapse reorders per-node adjacency -> dict-order + path divergence).
    if (
        target is None
        and G.is_directed()
        and G.is_multigraph()
        and isinstance(weight, str)
    ):
        _simple, _delegate = _multigraph_collapse_min_weight_bellman(G, weight)
        if _delegate:
            return _single_source_bellman_ford_inproc(
                G, source, target=target, weight=weight
            )
        return single_source_bellman_ford(_simple, source, weight=weight)
    # br-bfignoreweight: same weight-ignoring bug as dijkstra — the
    # Rust Bellman-Ford returns hop-_count distances on weighted input.
    # Run in-process on weighted / delegated input.
    if (
        target is not None
        or _should_delegate_bellman_ford_to_networkx(weight)
        or _binding_self_syncs_gate(G, weight)
        or _sp_weights_need_networkx_for_type_parity(G, weight)
    ):
        return _single_source_bellman_ford_inproc(
            G,
            source,
            target=target,
            weight=weight,
        )
    # br-r37-c1-k4pod: pre-check for nx's exact 'Source X not in G'
    # wording (no quoted repr).
    if source not in G:
        raise NodeNotFound(f"Source {source} not in G")
    # br-r37-c1-e9rea: the kernel emits dist/path dicts in nx's SPFA
    # first-discovery order (NOT distance-sorted — e.g. a node at distance 3
    # can precede one at distance 2). Trust that order directly; do not sort.
    try:
        dists, paths = _raw_single_source_bellman_ford(G, source, weight=weight)
    except _BellmanFordPathUnrepresentable:
        return _single_source_bellman_ford_inproc(G, source, weight=weight)
    # The first discovered distance belongs to the source. Read it without
    # an extra hash/equality call on a user-supplied source object.
    if next(iter(dists.values())) != 0:
        # Rounding can improve the source without proving a negative cycle.
        # Its descendants may retain earlier int distances or acquire floats,
        # depending on which relaxations improved. Final paths alone cannot
        # recover those historical types from the binding's f64 distances.
        return _single_source_bellman_ford_inproc(G, source, weight=weight)
    # weighted sp batch 2: nx preserves int distances for all-int weights.
    if _sp_edge_weights_all_int(G, weight):
        dists = _sp_coerce_dist_to_int(dists)
    else:
        # br-r37-c1-srczero: per-path int-type propagation (see helper).
        dists = _sp_propagate_int_types(G, weight, dists, paths)
    return dists, paths


def single_source_bellman_ford_path(G, source, weight="weight"):
    """Single-source weighted shortest paths from ``source`` via Bellman-Ford.

    Returns a dict ``{target: path}`` keyed by reachable node. Handles negative
    edge weights; raises ``NetworkXUnbounded`` on negative cycles reachable
    from ``source``.
    """
    if _weighted_query_uses_live_python_rows(G, weight):
        return _single_source_bellman_ford_inproc(G, source, weight=weight)[1]
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-ybw1s: nx-shaped TypeError on unhashable source.
    _HASH_PROBE.get(source)
    # br-cc-mgbfpath: DIRECTED multigraph -> collapse to the simple min-weight
    # DiGraph + fast simple kernel (byte-exact all-targets path dict incl. nx's
    # SPFA first-discovery key order, verified 210/210 incl. negatives). Replaces
    # the slow native nested-bucket kernel (0.43x -> ~0.5x). UNDIRECTED MG stays
    # native (collapse reorders per-node adjacency -> dict-order/path divergence).
    if G.is_directed() and G.is_multigraph() and isinstance(weight, str):
        _simple, _delegate = _multigraph_collapse_min_weight_bellman(G, weight)
        if _delegate:
            return _single_source_bellman_ford_inproc(
                G, source, weight=weight
            )[1]
        return single_source_bellman_ford_path(_simple, source, weight=weight)
    # The native path kernel also chooses predecessors using f64 arithmetic.
    # Inexact weights can change the chosen route, even though this API does
    # not return distances. Use the shared exact-domain admission guard.
    if (
        _should_delegate_bellman_ford_to_networkx(weight)
        or _binding_self_syncs_gate(G, weight)
        or _sp_weights_need_networkx_for_type_parity(G, weight)
    ):
        return _single_source_bellman_ford_inproc(
            G, source, weight=weight
        )[1]
    # br-r37-c1-jxvsu: pre-check for nx's exact 'Source X not in G'
    # wording — Rust binding emits a quoted-repr 'Source \'X\' is
    # not in G' variant.
    if source not in G:
        raise NodeNotFound(f"Source {source} not in G")
    # br-r37-c1-e9rea: the kernel emits the path dict in nx's SPFA
    # first-discovery order (not distance-sorted). Trust it directly.
    try:
        return _raw_single_source_bellman_ford_path(G, source, weight=weight)
    except _BellmanFordPathUnrepresentable:
        return _single_source_bellman_ford_inproc(G, source, weight=weight)[1]


def single_source_bellman_ford_path_length(G, source, weight="weight"):
    """Single-source weighted shortest path lengths from ``source`` via Bellman-Ford.

    Returns a dict ``{target: distance}`` keyed by reachable node. Handles
    negative edge weights; raises ``NetworkXUnbounded`` on negative cycles
    reachable from ``source``.
    """
    if _weighted_query_uses_live_python_rows(G, weight):
        return _bellman_ford_inproc(G, [source], _weight_function(G, weight))
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-ybw1s: nx-shaped TypeError on unhashable source.
    _HASH_PROBE.get(source)
    # br-bfignoreweight: delegate weighted inputs.
    if _should_delegate_bellman_ford_to_networkx(weight):
        return _bellman_ford_inproc(G, [source], _weight_function(G, weight))
    # br-cc-mgdijkstra: multigraph Bellman-Ford LENGTH -> collapse parallels to the
    # simple min-weight graph (keep negatives; delegate NaN/inf/nonnumeric) + fast
    # simple kernel. Length is order-independent -> byte-exact. This also fixes the
    # pre-existing bad-weight divergence (the native multigraph kernel was reached
    # for NaN/inf/nonnumeric weights the collapse now delegates to nx).
    if G.is_multigraph() and isinstance(weight, str):
        _simple, _delegate = _multigraph_collapse_min_weight_bellman(G, weight)
        if _delegate:
            return _bellman_ford_inproc(G, [source], _weight_function(G, weight))
        return single_source_bellman_ford_path_length(_simple, source, weight=weight)
    if _binding_self_syncs_gate(G, weight):
        return _bellman_ford_inproc(G, [source], _weight_function(G, weight))
    # br-r37-c1-jxvsu: same exact wording fix as
    # single_source_bellman_ford_path — Rust binding emits a
    # quoted-repr variant.
    if source not in G:
        raise NodeNotFound(f"Source {source} not in G")
    # br-r37-c1-3dtn4: a weight type the f64 kernel cannot round-trip goes to
    # networkx - Fraction, Decimal and numpy scalars (np.int64 included, whose
    # networkx sum stays np.int64) are what the weight route's scan flags as
    # inexact, exactly as the type-parity gate did; negatives stay native.
    # br-r37-c1-0g2tj: the kernel types each distance as networkx's sum does
    # (int while every relaxation that set it added ints) and emits the dict in
    # SPFA first-discovery order, so there is no Python re-typing pass and no
    # second, paths-carrying traversal for mixed weights (br-r37-c1-z8mfa ran
    # one, br-r37-c1-srczero re-derived types from its paths). After a write
    # the call checks the rows it read instead of every weight (svsam).
    route = _bellman_ford_weight_route(G, weight)
    if route == "networkx":
        return _bellman_ford_inproc(G, [source], _weight_function(G, weight))
    try:
        return _raw_single_source_bellman_ford_path_length(
            G, source, weight=weight, check_rows=route == "rows"
        )
    except _WeightRowsUnverified:
        pass
    return _rerun_with_weight_scan(
        single_source_bellman_ford_path_length, G, source, weight=weight
    )


def all_pairs_dijkstra_path(G, cutoff=None, weight="weight"):
    """_Iterator of ``(source, paths)`` pairs via Dijkstra.

    ``paths`` is a dict ``{target: path-list}``. Mirrors
    ``networkx.all_pairs_dijkstra_path``.
    """
    for node in G:
        yield node, single_source_dijkstra_path(G, node, cutoff=cutoff, weight=weight)


def all_pairs_dijkstra_path_length(G, cutoff=None, weight="weight"):
    """_Iterator of ``(source, lengths)`` pairs via Dijkstra.

    ``lengths`` is a dict ``{target: distance}``. Mirrors
    ``networkx.all_pairs_dijkstra_path_length``.
    """
    # Keep length-only queries on their typed single-source kernels, never a
    # paths-carrying traversal. Re-projecting a multigraph per row is deliberate:
    # a cached projection would hide changes to parallel keys or weights.
    for node in G:
        yield node, single_source_dijkstra_path_length(G, node, cutoff=cutoff, weight=weight)


def all_pairs_bellman_ford_path(G, weight="weight"):
    """_Iterator of ``(source, paths)`` pairs via Bellman-Ford.

    ``paths`` is a dict ``{target: path-list}``. Handles negative weights.
    Mirrors ``networkx.all_pairs_bellman_ford_path``.
    """
    # A consumed row must not compute another source's paths or detect its
    # negative cycle. Keep the original graph live between yields and reuse
    # the source kernel's exact-weight, multigraph, and private-row handling.
    for node in G:
        yield node, single_source_bellman_ford_path(G, node, weight=weight)


def all_pairs_bellman_ford_path_length(G, weight="weight"):
    """_Iterator of ``(source, lengths)`` pairs via Bellman-Ford.

    ``lengths`` is a dict ``{target: distance}``. Handles negative weights.
    Mirrors ``networkx.all_pairs_bellman_ford_path_length``.
    """
    # The typed length-only kernel preserves discovery order and Python
    # arithmetic without constructing paths or retaining all source rows.
    for node in G:
        yield node, single_source_bellman_ford_path_length(G, node, weight=weight)


def floyd_warshall(G, weight="weight"):
    """All-pairs shortest path lengths via the Floyd-Warshall algorithm.

    Returns a dict-of-dicts ``{u: {v: distance}}`` for every pair of nodes.
    Handles negative edge weights (no negative cycles); time complexity is
    O(|V|^3). Mirrors ``networkx.floyd_warshall``.
    """
    # br-r37-c1-fwnumpy: nx.floyd_warshall is a PURE-PYTHON O(|V|^3) triple
    # loop; fnx used to delegate to it (+ a full fnx->nx conversion) -> ~0.7x.
    # Compute the all-pairs distance matrix with a numpy-vectorised
    # Floyd-Warshall instead (min-plus over the adjacency matrix), then format
    # the dict-of-dicts in nx's EXACT defaultdict insertion order. ~34x FASTER
    # than nx, byte-exact (values, int/float type, and inner+outer key order).
    # Mixed numeric domains and caller-owned graph/attribute protocols use the
    # dictionary solver. Both implementations already consume public graph
    # interfaces, so copying to native storage would only erase those protocols.
    if _fw_weight_kind(G, weight) == "mixed":
        return _floyd_warshall_predecessor_and_distance_inproc(G, weight=weight)[1]
    return _floyd_warshall_numpy(G, weight)


def _fw_weight_kind(G, weight):
    """Classify edge-weight homogeneity for floyd_warshall: ``"int"`` (every
    edge carries an integer weight), ``"float"`` (every edge is float OR uses
    the default 1.0 because the attr is absent), or ``"mixed"`` (a blend of int
    and float — or a bool / non-numeric / nonfinite weight). nx's Floyd-Warshall preserves
    Python int arithmetic, so an all-int graph yields int distances and a
    unit/float graph yields float distances; ``"mixed"`` is delegated because
    the per-pair value type would be shortest-path-dependent.

    br-r37-c1-6eaq6: ints whose magnitudes total more than 2**53 are
    ``"mixed"`` too. The vectorised path adds them as float64, so a path sum
    past 2**53 came back rounded - 2**62 weights summed one off - where
    networkx adds Python ints exactly. The total bounds every path sum.
    """
    import math as _math

    if type(weight) is not str:
        return "mixed"
    if type(G) in _CONCRETE_FNX_GRAPH_TYPES:
        if _has_networkx_private_storage(G):
            return "mixed"
        # Weight classification must not hash node labels before the solver
        # initializes its distance rows. A hash callback can mutate the very
        # adjacency the classifier would otherwise start iterating. Read the
        # captured native display tuple without consulting public iterators.
        if _graph_has_row_key_aliases(G) or not all(
            _view_filter_node_key_is_stable(node)
            for node in _CONVERSION_NATIVE_NODE_KEYS[type(G)](G)
        ):
            return "mixed"
        storage = G.__dict__
        cached = storage.get(_DESCRIPTOR_CACHED_VIEWS, ())
        edge_type, node_type = {
            Graph: (_fnx.EdgeView, _fnx.NodeView),
            DiGraph: (_DiGraphEdgeView, _fnx.DiNodeView),
            MultiGraph: (_MultiGraphEdgeView, _fnx.MultiGraphNodeView),
            MultiDiGraph: (_MultiDiGraphEdgeView, _fnx.MultiDiGraphNodeView),
        }[type(G)]
        for name, view_type in (("edges", edge_type), ("nodes", node_type)):
            if name in storage and (
                name not in cached or type(storage[name]) is not view_type
            ):
                return "mixed"
    else:
        import networkx as _nx_fw
        from networkx.classes.reportviews import (
            EdgeView as _NxEdgeView,
            MultiEdgeView as _NxMultiEdgeView,
            OutMultiEdgeView as _NxOutMultiEdgeView,
            NodeView as _NxNodeView,
            OutEdgeView as _NxOutEdgeView,
        )

        # Graph subclasses and views can expose live traversal providers. The
        # classifier must not consume them before the dictionary solver does.
        edge_types = {
            _nx_fw.Graph: _NxEdgeView, _nx_fw.DiGraph: _NxOutEdgeView,
            _nx_fw.MultiGraph: _NxMultiEdgeView, _nx_fw.MultiDiGraph: _NxOutMultiEdgeView,
        }
        if type(G) not in edge_types:
            return "mixed"
        storage = G.__dict__
        if "edges" in storage:
            edge_view = storage["edges"]
            edge_view_type = edge_types[type(G)]
            if (
                type(edge_view) is not edge_view_type
                or edge_view._graph is not G
                or edge_view._adjdict is not G._adj
            ):
                return "mixed"
        if "nodes" in storage and (
            type(storage["nodes"]) is not _NxNodeView
            or storage["nodes"]._nodes is not G._node
        ):
            return "mixed"
        if (
            "_graph" in storage
            or type(G._node) is not dict
            or type(G._adj) is not dict
            or any(type(row) is not dict for row in G._adj.values())
        ):
            return "mixed"
        if type(G) in (_nx_fw.MultiGraph, _nx_fw.MultiDiGraph):
            # The matrix stores node positions. A predecessor from an equal
            # but distinct adjacency key must keep the original Python object.
            node_ids = {id(node) for node in G._node}
            if any(id(node) not in node_ids for node in G._adj) or any(
                id(neighbor) not in node_ids or type(bundle) is not dict
                or any(not _view_filter_node_key_is_stable(key) for key in bundle)
                for row in G._adj.values() for neighbor, bundle in row.items()
            ):
                return "mixed"
        # Dict-key iteration does not hash labels. Include adjacency keys:
        # callers can put equal-but-distinct objects into mutable NX storage.
        if (
            not all(_view_filter_node_key_is_stable(node) for node in G._node)
            or not all(_view_filter_node_key_is_stable(node) for node in G._adj)
            or any(
                not _view_filter_node_key_is_stable(neighbor)
                for row in G._adj.values() for neighbor in row
            )
        ):
            return "mixed"
    if any(
        name in storage
        for name in (
            "is_directed", "is_multigraph", "number_of_edges",
            "number_of_nodes", "size", "nbunch_iter",
        )
    ):
        return "mixed"

    if type(G) in (MultiGraph, MultiDiGraph):
        # The unweighted keyed report emits already-stored display objects.
        # Do not resolve custom edge keys twice to classify their values.
        if "_native_edge_view_list" in storage or any(
            not _view_filter_node_key_is_stable(key) for _, _, key in G.edges
        ):
            return "mixed"

    saw_int = False
    saw_float = False
    int_total = 0
    plain_attr_types = {dict}
    for _u, _v, edge_data in G.edges(data=True):
        attr_type = type(edge_data)
        if type(attr_type) is not type:
            return "mixed"
        if attr_type not in plain_attr_types:
            if not _attr_dict_has_plain_reads(edge_data):
                return "mixed"
            # Eligible dictionaries have no instance read overrides. Inspect
            # each owned mirror class once per query, never once per edge.
            plain_attr_types.add(attr_type)
        if any(type(key) not in (str, int, float, bool, type(None)) for key in edge_data):
            return "mixed"
        if weight in edge_data:
            value = edge_data[weight]
            # Subclasses can change addition, ordering, or float conversion.
            # Floyd-Warshall must preserve those protocols (and their errors)
            # rather than silently replacing them with matrix arithmetic.
            if type(value) is int:
                saw_int = True
                int_total += abs(value)
                if int_total > 2**53:
                    return "mixed"
            elif type(value) is float:
                # Matrix minimum propagates NaNs where dictionary comparisons
                # leave unrelated distances unchanged. Preserve that contract.
                if not _math.isfinite(value) or (
                    value == 0 and _math.copysign(1.0, value) < 0
                ):
                    # Python's strict relaxation retains the old distance on
                    # ties. NumPy minimum can replace -0.0 with +0.0.
                    return "mixed"
                saw_float = True
            else:
                return "mixed"
        else:
            saw_float = True  # nx defaults the missing weight to 1.0 (float)
    if saw_int and saw_float:
        return "mixed"
    return "int" if saw_int else "float"


def _relax_floyd_warshall_matrix(matrix, *, preserve_ufunc_errors=False):
    """Apply simultaneous min-plus pivots in place using a bounded row block."""
    import numpy as np

    n = matrix.shape[0]
    if n == 0:
        return
    # One MiB amortizes ufunc overhead while bounding scratch on dense graphs.
    # A single row remains the minimum when the row itself exceeds that budget.
    rows = min(n, max(1, (1 << 20) // (n * matrix.itemsize)))
    workspace = np.empty((rows, n), dtype=matrix.dtype)
    pivot_row = np.empty(n, dtype=matrix.dtype)
    pivot_column = np.empty(n, dtype=matrix.dtype)
    finite_limit = np.finfo(matrix.dtype).max / 2 if preserve_ufunc_errors and rows < n else None
    for k in range(n):
        # Earlier blocks may change the pivot when a negative cycle exists.
        # Every block must read both operands from the start of this pivot.
        np.copyto(pivot_row, matrix[k, :])
        np.copyto(pivot_column, matrix[:, k])
        if finite_limit is not None:
            # NumPy reports floating-point errors once per ufunc invocation.
            # Splitting a pivot that can overflow or add opposite infinities
            # could repeat a warning/callback or change which error raises.
            # Finite operands up to half the float maximum and +inf are safe.
            with np.errstate(invalid="ignore"):
                safe = all(
                    np.all(np.isposinf(axis) | (np.abs(axis) <= finite_limit))
                    for axis in (pivot_row, pivot_column)
                )
            if not safe:
                np.minimum(matrix, pivot_column[:, None] + pivot_row, out=matrix)
                continue
        for start in range(0, n, rows):
            block = matrix[start:start + rows]
            candidates = workspace[:len(block)]
            np.add(pivot_column[start:start + rows, None], pivot_row, out=candidates)
            np.minimum(block, candidates, out=block)


def _relax_floyd_warshall_predecessors(matrix, parent, nodes, pred):
    """Relax distances and predecessors in bounded blocks, retaining first ties."""
    import numpy as np

    n = matrix.shape[0]
    if n == 0:
        return
    # Bound candidate/mask/index scratch. The distance and predecessor matrices
    # correspond to the two quadratic result mappings required by this API.
    bytes_per_pair = matrix.itemsize + 2 + 2 * np.dtype(np.intp).itemsize
    rows = min(n, max(1, (1 << 20) // (n * bytes_per_pair)))
    workspace = np.empty((rows, n), dtype=matrix.dtype)
    improved = np.empty((rows, n), dtype=bool)
    first_time = np.empty((rows, n), dtype=bool)
    pivot_row = np.empty(n, dtype=matrix.dtype)
    pivot_column = np.empty(n, dtype=matrix.dtype)
    pivot_parent = np.empty(n, dtype=parent.dtype)
    for k in range(n):
        if matrix[k, k] < 0:
            # Ordered dictionary relaxation defines negative-cycle behavior.
            # The caller will replay that solver on the original graph.
            return
        np.copyto(pivot_row, matrix[k, :])
        np.copyto(pivot_column, matrix[:, k])
        np.copyto(pivot_parent, parent[k, :])
        for start in range(0, n, rows):
            block = matrix[start:start + rows]
            parent_block = parent[start:start + rows]
            candidates = workspace[:len(block)]
            better = improved[:len(block)]
            discovered = first_time[:len(block)]
            np.add(pivot_column[start:start + rows, None], pivot_row, out=candidates)
            np.less(candidates, block, out=better)
            np.less(parent_block, 0, out=discovered)
            np.logical_and(discovered, better, out=discovered)
            # C-order nonzero traversal matches the dictionary solver's u/v
            # order within this pivot. Each result key is inserted only once.
            sources, targets = np.nonzero(discovered)
            for source, target in zip(sources, targets):
                pred[nodes[start + source]][nodes[target]] = nodes[pivot_parent[target]]
            np.copyto(parent_block, pivot_parent, where=better)
            np.copyto(block, candidates, where=better)


def _floyd_warshall_numpy(G, weight, *, with_predecessors=False):
    """Vectorised Floyd-Warshall returning nx's exact dict-of-dicts.

    The distance matrix is built with the same min-plus recurrence networkx
    uses (so float arithmetic is bit-identical), then the nested
    ``defaultdict`` is materialised in networkx's exact key-insertion order:
    each ``dist[u]`` starts with ``u`` (the int-0 diagonal), then its
    edge-neighbours in ``G.edges()`` yield order, then the remaining nodes in
    ``G.nodes()`` order — matching nx's ``defaultdict`` access pattern.

    Negative cycles and nonfinite intermediate arithmetic require the owned
    dictionary solver's ordered relaxations. Predecessors retain strict tie
    choices and first-discovery key order while the numeric pivots are blocked.
    The public floyd_warshall_numpy
    API has its own matrix contract and does not call this helper.
    """
    import math as _math
    import numpy as _np
    from collections import defaultdict as _defaultdict

    nodes = list(G)
    n = len(nodes)
    if n == 0:
        return ({}, {}) if with_predecessors else {}
    index_of = {node: i for i, node in enumerate(nodes)}
    if G.is_multigraph():
        # Start from the same edge report as the dictionary solver. Reduce
        # parallel weights directly, without allocating a list per bundle.
        matrix = _np.full((n, n), _np.inf)
        undirected = not G.is_directed()
        for u, v, data in G.edges(data=True):
            i, j = index_of[u], index_of[v]
            value = min(data.get(weight, 1.0), matrix[i, j])
            matrix[i, j] = value
            if undirected:
                matrix[j, i] = value
    else:
        matrix = to_numpy_array(G, nodelist=nodes, weight=weight, nonedge=_np.inf)
    # The dictionary API retains negative self-loops when seeding distances.
    # Python float arithmetic is quiet on overflow; inspect the result below.
    _np.fill_diagonal(matrix, _np.minimum(matrix.diagonal(), 0.0))
    if with_predecessors:
        parent = _np.full((n, n), -1, dtype=_np.intp)
        pred = _defaultdict(dict)
        undirected = not G.is_directed()
        for u, v in G.edges():
            parent[index_of[u], index_of[v]] = index_of[u]
            pred[u][v] = u
            if undirected:
                parent[index_of[v], index_of[u]] = index_of[v]
                pred[v][u] = v
    with _np.errstate(over="ignore", invalid="ignore"):
        if with_predecessors:
            _relax_floyd_warshall_predecessors(matrix, parent, nodes, pred)
        else:
            _relax_floyd_warshall_matrix(matrix)
    if (
        _np.any(matrix.diagonal() < 0)
        or _np.isnan(matrix).any()
        or _np.isneginf(matrix).any()
    ):
        result = _floyd_warshall_predecessor_and_distance_inproc(G, weight=weight)
        return result if with_predecessors else result[1]
    as_int = _fw_weight_kind(G, weight) == "int"

    dist = _defaultdict(lambda: _defaultdict(lambda: float("inf")))
    for u in nodes:
        dist[u][u] = 0
    undirected = not G.is_directed()
    for ue, ve, edge_data in G.edges(data=True):
        w = edge_data.get(weight, 1.0)
        dist[ue][ve] = min(w, dist[ue][ve])
        if undirected:
            dist[ve][ue] = min(w, dist[ve][ue])
    for u in nodes:
        row = dist[u]
        iu = index_of[u]
        for v in nodes:
            if v == u:
                continue
            value = matrix[iu, index_of[v]]
            if _math.isinf(value):
                row[v] = float("inf")
            elif as_int:
                row[v] = int(value)
            else:
                row[v] = float(value)
        diagonal = matrix[iu, iu]
        if diagonal != 0:  # only a negative cycle moves the diagonal off int 0
            row[u] = int(diagonal) if as_int else float(diagonal)
    if with_predecessors:
        for u, targets in pred.items():
            for v in targets:
                targets[v] = nodes[parent[index_of[u], index_of[v]]]
        return dict(pred), dict(dist)
    return dict(dist)


def floyd_warshall_predecessor_and_distance(G, weight="weight"):
    """All-pairs predecessors and distances via the Floyd-Warshall algorithm.

    Returns ``(predecessors, distances)``: predecessors is a nested dict
    suitable for ``reconstruct_path``, distances mirrors ``floyd_warshall``.
    Mirrors ``networkx.floyd_warshall_predecessor_and_distance``.
    """
    if _fw_weight_kind(G, weight) != "mixed":
        try:
            import numpy  # Optional for this dictionary-returning API.
        except ImportError:
            pass
        else:
            return _floyd_warshall_numpy(G, weight, with_predecessors=True)
    return _floyd_warshall_predecessor_and_distance_inproc(G, weight=weight)


# Additional centrality algorithms
from franken_networkx._fnx import (
    in_degree_centrality as _raw_in_degree_centrality,
    out_degree_centrality as _raw_out_degree_centrality,
    group_degree_centrality as _raw_group_degree_centrality,
    group_in_degree_centrality as _raw_group_in_degree_centrality,
    group_out_degree_centrality as _raw_group_out_degree_centrality,
)


def _raise_not_impl_for_undirected_if_needed(exc):
    """br-r37-c1-4elbw helper: translate Rust binding's custom
    'X is not defined for undirected graphs.' message to nx's
    standard 'not implemented for undirected type'."""
    if "not defined for undirected" in str(exc):
        return NetworkXNotImplemented("not implemented for undirected type")
    return None


def in_degree_centrality(G, *, backend=None, **backend_kwargs):
    """Compute in-degree centrality for nodes in a directed graph.

    br-midegcent: the Rust _raw_in_degree_centrality treated parallel
    multi-edges as a single edge on MultiDiGraph inputs, so every node
    got in-degree=1 after normalization instead of the correct
    parallel-counted in-degree. Recompute from G.in_degree() (which
    already counts multi-edges correctly) for multigraphs to match nx.
    """
    _validate_backend_dispatch_keywords("in_degree_centrality", backend, backend_kwargs)
    # br-r37-c1-n7rgh: nx is @not_implemented_for('undirected'). The
    # MultiGraph (undirected + multi) branch fell through to
    # G.in_degree() which doesn't exist on undirected and raised
    # AttributeError. Add the type guard so MG and Graph alike raise
    # NetworkXNotImplemented matching nx.
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    # br-r37-c1-2fx0w: multigraphs take this path too - G.in_degree() counts
    # parallel edges, and a one-node graph is {n: 1} as in nx (the old
    # multigraph branch answered 0).
    # br-r37-c1-idcnative (cc): _raw_in_degree_centrality builds the result dict
    # through PyO3 per node (0.51-0.62x vs nx) AND ULP-drifts from nx's f64
    # d*(1.0/(n-1.0)) (native!=nx on n>=1500; also returns float 1.0 vs nx's int 1
    # for n==1). nx's own {n: d*s} dict-comp over the in_degree view is byte-exact
    # AND 1.23x (beats nx). Run nx's algorithm verbatim.
    if len(G) <= 1:
        return {node: 1 for node in G}
    # Preserve the caller's size and degree protocols, including the second
    # size read before the provider is consumed. No graph copy is needed.
    s = 1.0 / (len(G) - 1.0)
    return {node: d * s for node, d in G.in_degree()}


def out_degree_centrality(G, *, backend=None, **backend_kwargs):
    """Compute out-degree centrality for nodes in a directed graph.

    br-midegcent: same multigraph fix as in_degree_centrality — the
    Rust path undercounted parallel edges on MultiDiGraph.
    """
    _validate_backend_dispatch_keywords("out_degree_centrality", backend, backend_kwargs)
    # br-r37-c1-n7rgh: same undirected guard as in_degree_centrality.
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    # br-r37-c1-2fx0w: multigraphs share this path, as in in_degree_centrality.
    # br-r37-c1-idcnative (cc): same as in_degree_centrality — _raw_out_degree_
    # centrality is slower (PyO3 dict-build) AND ULP-drifts from nx; nx's verbatim
    # {n: d*s} dict-comp over the out_degree view is byte-exact + 1.23x.
    if len(G) <= 1:
        return {node: 1 for node in G}
    s = 1.0 / (len(G) - 1.0)
    return {node: d * s for node, d in G.out_degree()}


def _average_path_weight(G, path, weight=None):
    path_length = len(path) - 1
    if path_length <= 0:
        return 0
    if weight is None:
        return 1 / path_length
    total_weight = sum(G.edges[u, v][weight] for u, v in _itertools.pairwise(path))
    return total_weight / path_length


def local_reaching_centrality(
    G,
    v,
    paths=None,
    weight=None,
    normalized=True,
    *,
    backend=None,
    **backend_kwargs,
):
    """Returns the local reaching centrality of a node."""
    _validate_backend_dispatch_keywords(
        "local_reaching_centrality", backend, backend_kwargs
    )

    total_weight = G.size(weight=weight)
    if total_weight > 0 and len(G) == 1:
        raise NetworkXError(
            "local_reaching_centrality of a single node with self-loop not well-defined"
        )

    if paths is None:
        # br-r37-c1-lrcdist: for weight=None the negative-weight guard is
        # vacuous -- nx computes ``any(None in data and data[None] < 0 ...)``,
        # which is False for every graph that does not key an edge attribute by
        # the literal ``None`` object. Skipping it avoids materializing the whole
        # ``edges(data=True)`` view (~12ms at n=1500), the real bottleneck.
        if weight is not None and is_negatively_weighted(G, weight=weight):
            raise NetworkXError("edge weights must be positive")
        if total_weight <= 0:
            raise NetworkXError("Size of G must be positive")
        if weight is None:
            # the weight=None result only consumes BFS
            # distances -- directed needs the reachable-set size, undirected
            # needs sum(1/dist). The old path built full shortest_path node
            # lists (O(N * path_len) materialization) just to take len()/recompute
            # 1/(len(path)-1). single_source_shortest_path_length yields the
            # same reachable set + distances in identical BFS-discovery order,
            # so this is byte-identical to nx (same fast path proven for
            # global_reaching_centrality, br-r37-c1-04z53). ~8x faster.
            denom = len(G) - 1
            # br-r37-c1-ai5i9: nx computes paths via ``shortest_path(G, v)``
            # whose missing-source error is ``Source {v} not in G`` (no "is").
            # The lrcdist perf path uses single_source_shortest_path_length,
            # whose error says "is not in G" — reproduce nx's exact wording at
            # nx's precedence (after the Size-of-G check above).
            if v not in G:
                raise NodeNotFound(f"Source {v} not in G")
            dist = single_source_shortest_path_length(G, v)
            if G.is_directed():
                return (len(dist) - 1) / denom
            return sum(1.0 / d for d in dist.values() if d > 0) / denom

        def as_distance(u, v_, d):
            return total_weight / d.get(weight, 1)

        paths = shortest_path(G, source=v, weight=as_distance)

    if weight is None and G.is_directed():
        return (len(paths) - 1) / (len(G) - 1)

    if normalized and weight is not None:
        norm = G.size(weight=weight) / G.size()
    else:
        norm = 1

    sum_avg_weight = sum(
        _average_path_weight(G, path, weight=weight) for path in paths.values()
    ) / norm
    return sum_avg_weight / (len(G) - 1)


def global_reaching_centrality(
    G,
    weight=None,
    normalized=True,
    *,
    backend=None,
    **backend_kwargs,
):
    """Returns the global reaching centrality of a graph."""
    _validate_backend_dispatch_keywords(
        "global_reaching_centrality", backend, backend_kwargs
    )

    # br-r37-c1-lrcdist: skip the vacuous negative-weight guard for weight=None
    # (same reasoning as local_reaching_centrality) -- it otherwise materializes
    # the entire edges(data=True) view to evaluate ``None in data``.
    if weight is not None and is_negatively_weighted(G, weight=weight):
        raise NetworkXError("edge weights must be positive")

    total_weight = G.size(weight=weight)
    if total_weight <= 0:
        raise NetworkXError("Size of G must be positive")

    if weight is None:
        # br-r37-c1-04z53: unweighted fast path. The weighted formula needs full
        # shortest-path node lists, but for ``weight=None`` ``_average_path_weight``
        # only consumes ``len(path) - 1`` = the BFS distance. So we compute
        # all-pairs distances (BFS-discovery order, no path materialization) instead
        # of the O(N**2 * path_len) path reconstruction that dominated the old path.
        #
        # Bit-exactness: ``single_source_shortest_path_length`` yields distances in
        # the identical BFS-discovery order as ``shortest_path``, and we reuse the
        # builtin ``sum`` (Neumaier-compensated for floats in CPython) exactly as the
        # reference does, so every float bit matches nx (verified on a 330-graph
        # undirected+directed sweep). ~7.4x faster (182ms -> 25ms @ N=400, m=3).
        n = len(G)
        if total_weight > 0 and n == 1:
            raise NetworkXError(
                "local_reaching_centrality of a single node with self-loop not well-defined"
            )
        denom = n - 1
        if G.is_directed():
            lrc = [
                (len(single_source_shortest_path_length(G, node)) - 1) / denom
                for node in G
            ]
        else:
            lrc = [
                sum(
                    1.0 / d
                    for d in single_source_shortest_path_length(G, node).values()
                    if d > 0
                )
                / denom
                for node in G
            ]
        max_lrc = max(lrc)
        return sum(max_lrc - centrality for centrality in lrc) / denom

    def as_distance(u, v, d):
        return total_weight / d.get(weight, 1)

    shortest_paths = dict(shortest_path(G, weight=as_distance))

    lrc = [
        local_reaching_centrality(
            G,
            node,
            paths=paths,
            weight=weight,
            normalized=normalized,
        )
        for node, paths in shortest_paths.items()
    ]
    max_lrc = max(lrc)
    return sum(max_lrc - centrality for centrality in lrc) / (len(G) - 1)


def group_degree_centrality(G, S, *, backend=None, **backend_kwargs):
    """Compute group degree centrality for a node set.

    br-r37-c1-gdcdir: the Rust kernel ``_raw_group_degree_centrality``
    has ``require_undirected`` and rejects directed input. nx supports
    DiGraph for group_degree_centrality, where ``G.neighbors`` means
    successors. Rebuild that scalar formula locally to avoid converting
    the whole graph to NetworkX for directed inputs.
    """
    G = _coerce_arg_to_fnx_graph(G)
    _validate_backend_dispatch_keywords("group_degree_centrality", backend, backend_kwargs)
    for node in S:
        if node not in G:
            graph_type = "digraph" if G.is_directed() else "graph"
            raise NetworkXError(f"The node {node} is not in the {graph_type}.")
    denom = len(G.nodes()) - len(S)
    if denom == 0:
        raise ZeroDivisionError("division by zero")
    if not G.is_directed() and denom > 0:
        return _raw_group_degree_centrality(G, S)
    neighbors = set().union(*(set(G.neighbors(node)) for node in S)) - set(S)
    return len(neighbors) / denom


def group_in_degree_centrality(G, S, *, backend=None, **backend_kwargs):
    """Compute group in-degree centrality for a node set."""
    G = _coerce_arg_to_fnx_graph(G)
    _validate_backend_dispatch_keywords(
        "group_in_degree_centrality", backend, backend_kwargs
    )
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    return group_degree_centrality(G.reverse(), S)


def group_out_degree_centrality(G, S, *, backend=None, **backend_kwargs):
    """Compute group out-degree centrality for a node set."""
    G = _coerce_arg_to_fnx_graph(G)
    _validate_backend_dispatch_keywords(
        "group_out_degree_centrality", backend, backend_kwargs
    )
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    return group_degree_centrality(G, S)

# Component algorithms
from franken_networkx._fnx import (
    node_connected_component as _raw_node_connected_component,
    is_biconnected as _raw_is_biconnected,
    biconnected_components as _raw_biconnected_components,
    biconnected_component_edges as _raw_biconnected_component_edges,
    is_semiconnected as _raw_is_semiconnected,
    kosaraju_strongly_connected_components as _raw_kosaraju_strongly_connected_components,
    attracting_components as _raw_attracting_components,
    number_attracting_components as _raw_number_attracting_components,
    is_attracting_component as _raw_is_attracting_component,
)


def _biconnected_dfs_iter(G, emit_edges=True):
    """Suspend an undirected low-link DFS at each completed output.

    Each frame records the offset of its incoming edge. A separating subtree
    cuts a suffix from the unfinished edge stack, so completed components need
    not be retained. Cut-vertex mode needs no edge stack at all.
    """
    discovery = {}
    low = {}
    emitted = set()
    for root in G:
        if root in discovery:
            continue
        discovery[root] = low[root] = len(discovery)
        root_children = 0
        unfinished = []
        frames = [(root, root, iter(G[root]), 0)]
        while frames:
            node, parent, neighbors, edge_start = frames[-1]
            try:
                neighbor = next(neighbors)
            except StopIteration:
                frames.pop()
                if not frames:
                    if not emit_edges and root_children > 1:
                        emitted.add(root)
                        yield root
                    continue
                separates = low[node] >= discovery[parent]
                if len(frames) == 1 or separates:
                    if emit_edges:
                        component = unfinished[edge_start:]
                        del unfinished[edge_start:]
                        yield component
                    elif len(frames) > 1 and parent not in emitted:
                        emitted.add(parent)
                        yield parent
                low[parent] = min(low[parent], low[node])
                continue
            # Neighbor pairs, rather than keyed edges, define this API. The
            # same check omits the DFS root's self-loop, as in NetworkX.
            if neighbor == parent:
                continue
            if neighbor not in discovery:
                discovery[neighbor] = low[neighbor] = len(discovery)
                if len(frames) == 1:
                    root_children += 1
                offset = len(unfinished)
                if emit_edges:
                    unfinished.append((node, neighbor))
                frames.append((neighbor, node, iter(G[neighbor]), offset))
            elif discovery[neighbor] <= discovery[node]:
                low[node] = min(low[node], discovery[neighbor])
                if emit_edges:
                    unfinished.append((node, neighbor))


def biconnected_component_edges(G):
    """Yield each completed biconnected component's ordered DFS edge pairs."""
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    return _biconnected_dfs_iter(G)


def kosaraju_strongly_connected_components(G, source=None):
    """Kosaraju-style strongly connected components.

    Each component is returned as a ``set`` to match networkx.

    br-r37-c1-53cwv / br-r37-c1-bgvr0: the native kernel formerly emitted SCCs
    in a sequence that didn't match nx's documented Kosaraju order, so this
    wrapper delegated to nx (a full fnx->nx conversion, ~7.2x slower than nx on
    a 200-node digraph). The native ``kosaraju_strongly_connected_components``
    kernel now mirrors nx's exact two-phase emission order (postorder on the
    reversed graph, then forward preorder in reverse postorder), verified
    byte-identical (sets AND sequence) vs nx across 100 random digraphs, so the
    no-``source`` path runs natively. A non-default ``source`` restricts nx's
    Phase-1 postorder to that source's reachable set (the native kernel is
    whole-graph only), so it keeps delegating.
    """
    # br-r37-c1-scceager: eager directed-only check (nx contract), then return
    # the generator. See strongly_connected_components.
    if not G.is_directed():
        # Preserve the standard '@not_implemented_for' error format
        # so callers see a stable message (br-r37-c1-4elbw).
        raise NetworkXNotImplemented("not implemented for undirected type")

    if source is not None:
        def _gen_source():
            post = list(dfs_postorder_nodes(G.reverse(copy=False), source=source))
            n = len(post)
            seen = set()
            while post and len(seen) < n:
                r = post.pop()
                if r in seen:
                    continue
                new = {r}
                seen.add(r)
                stack = [r]
                while stack and len(seen) < n:
                    v = stack.pop()
                    for w in G.neighbors(v):
                        if w not in seen:
                            new.add(w)
                            seen.add(w)
                            stack.append(w)
                yield new

        return _gen_source()

    # br-r37-c1-0555d: accept nx-typed inputs before the native kernel.
    fg = _coerce_arg_to_fnx_graph(G)

    def _gen():
        for component in _raw_kosaraju_strongly_connected_components(fg):
            yield set(component)

    return _gen()


def _component_query_native_graph(G):
    """Admit native eager queries without consuming graph or key providers."""
    graph_type = type(G)
    if graph_type is not Graph and graph_type is not MultiGraph:
        return False
    namespace = vars(graph_type)
    if any(
        namespace.get(name) is not reader
        for name, reader in _COMPONENT_QUERY_NATIVE_READERS[graph_type].items()
    ):
        return False
    if _has_networkx_private_storage(G):
        return False
    storage = vars(G)
    if any(
        name in storage
        for name in ("is_directed", "is_multigraph", "nodes_seq", "_native_has_adj_py_keys")
    ):
        return False
    # An equal adjacency key can carry callbacks even when its stored node
    # representative is plain. Inspect both kinds of keys without hashing.
    return (
        not G._native_has_adj_py_keys()
        and _view_root_node_keys_are_stable(G, G.nodes_seq)
    )


def _node_connected_component_live(G, source):
    """Walk only the source's component, retaining the caller's live rows."""
    from collections import deque

    node_count = len(G)
    adjacency = G._adj
    seen = {source}
    pending = deque([source])
    while pending:
        node = pending.popleft()
        for neighbor in adjacency[node]:
            if neighbor not in seen:
                seen.add(neighbor)
                pending.append(neighbor)
        # Equality is intentional: assigned node storage can omit reachable
        # adjacency keys, and an isolated source still requires its row read.
        if len(seen) == node_count:
            break
    return seen


def node_connected_component(G, n):
    """Return the nodes reachable from ``n`` through the graph's live rows."""
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if _is_plain_immutable_label(n) and _component_query_native_graph(G):
        # The native binding returns BFS discovery order, beginning with the
        # source. Preserve the caller's equal source object in the result,
        # just as the initial seen set does (for example, 1.0 versus 1).
        if n not in G:
            raise KeyError(n)
        result = _raw_node_connected_component(G, n)
        result[0] = n
        return set(result)
    return _node_connected_component_live(G, n)


def is_biconnected(G):
    """Return whether one biconnected component covers the caller's graph."""
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    if _component_query_native_graph(G):
        return _raw_is_biconnected(G)
    components = biconnected_components(G)
    first = next(components, None)
    if first is None:
        return False
    if next(components, None) is not None:
        return False
    return len(first) == len(G)


def _biconnected_node_sets(G):
    """Project each completed DFS edge block into its independent node set."""
    for edges in _biconnected_dfs_iter(G):
        yield {node for edge in edges for node in edge}


def biconnected_components(G):
    """Yield the nodes of each biconnected component as its DFS finishes."""
    if G.is_directed():
        raise NetworkXNotImplemented("not implemented for directed type")
    return _biconnected_node_sets(G)


# Graph generators — classic
from franken_networkx._fnx import (
    complete_graph as _rust_complete_graph,
    cycle_graph as _rust_cycle_graph,
    empty_graph as _rust_empty_graph,
    path_graph as _rust_path_graph,
    star_graph as _rust_star_graph,
)

# Graph generators — random
from franken_networkx._fnx import gnp_random_graph as _rust_gnp_random_graph
from franken_networkx._fnx import gnp_random_digraph as _rust_gnp_random_digraph
try:
    from franken_networkx._fnx import gnm_random_graph as _rust_gnm_random_graph
    from franken_networkx._fnx import gnm_random_digraph as _rust_gnm_random_digraph
except ImportError:  # pragma: no cover — defensive for partial builds
    _rust_gnm_random_graph = None
    _rust_gnm_random_digraph = None
from franken_networkx._fnx import watts_strogatz_graph as _rust_watts_strogatz_graph
from franken_networkx._fnx import barabasi_albert_graph as _rust_barabasi_albert_graph
from franken_networkx._fnx import erdos_renyi_graph as _rust_erdos_renyi_graph
from franken_networkx._fnx import (
    newman_watts_strogatz_graph as _rust_newman_watts_strogatz_graph,
)
from franken_networkx._fnx import (
    connected_watts_strogatz_graph as _rust_connected_watts_strogatz_graph,
)
from franken_networkx._fnx import random_regular_graph as _rust_random_regular_graph
from franken_networkx._fnx import (
    random_regular_edges_pyset as _rust_random_regular_edges_pyset,
)
from franken_networkx._fnx import (
    random_regular_graph_pyset_order as _rust_random_regular_graph_pyset_order,
)
from franken_networkx._fnx import (
    random_lobster_graph_lazy_int as _rust_random_lobster_graph_lazy_int,
)
from franken_networkx._fnx import powerlaw_cluster_graph as _rust_powerlaw_cluster_graph
from franken_networkx._fnx import stochastic_block_model as _rust_stochastic_block_model

# Read/write — graph I/O & Runtime mode / Audit ledger
from franken_networkx._fnx import (
    decision_records as _rust_decision_records,
    drain_decision_records as _rust_drain_decision_records,
    get_compatibility_mode as _rust_get_compatibility_mode,
    get_thread_compatibility_mode as _rust_get_thread_compatibility_mode,
    node_link_data as _rust_node_link_data,
    node_link_graph as _rust_node_link_graph,
    read_adjlist as _rust_read_adjlist,
    read_edgelist as _rust_read_edgelist,
    read_gexf as _rust_read_gexf,
    read_graphml as _rust_read_graphml,
    read_json_graph as _rust_read_json_graph,
    set_compatibility_mode as _rust_set_compatibility_mode,
    set_thread_compatibility_mode as _rust_set_thread_compatibility_mode,
    write_adjlist as _rust_write_adjlist,
    write_edgelist as _rust_write_edgelist,
    write_graphml as _rust_write_graphml,
    read_gml as _rust_read_gml,
    write_gml as _rust_write_gml,
)
from franken_networkx.readwrite import (
    from_graph6_bytes,
    from_sparse6_bytes,
    generate_adjlist,
    generate_edgelist,
    generate_gexf,
    generate_gml,
    generate_multiline_adjlist,
    generate_pajek,
    # br-r37-c1-dytcs: parse_gexf, parse_graph6, parse_sparse6 are
    # nx-readwrite-only (nx top level does not re-export them);
    # callers reach them via fnx.readwrite.X.
    parse_adjlist,
    parse_edgelist,
    parse_gml,
    parse_leda,
    parse_multiline_adjlist,
    parse_pajek,
    read_gexf,
    read_graph6,
    read_leda,
    read_multiline_adjlist,
    read_pajek,
    read_sparse6,
    read_weighted_edgelist,
    relabel_gexf_graph,
    to_graph6_bytes,
    to_sparse6_bytes,
    write_gexf,
    write_graph6,
    write_graphml_lxml,
    write_graphml_xml,
    write_multiline_adjlist,
    write_pajek,
    write_sparse6,
    write_weighted_edgelist,
)
from franken_networkx.readwrite import (
    _write_edgelist_via_nx as _write_edgelist_via_nx,
    _read_edgelist_via_nx as _read_edgelist_via_nx,
    _read_adjlist_via_nx as _read_adjlist_via_nx,
    _write_adjlist_via_nx as _write_adjlist_via_nx,
    _write_graphml_via_nx as _write_graphml_via_nx,
    _read_graphml_owned as _read_graphml_owned,
    _write_gml_via_nx as _write_gml_via_nx,
    _read_gml_owned as _read_gml_owned,
)



def _edgelist_native_writer_preserves_node_labels(G):
    if getattr(G, "lazy_int_node_stop", 0) > 0:
        return True
    return not any(isinstance(node, str) for node in G.nodes())


def _open_path_and_call(path, mode, fn):
    """Open path (str/Path, supporting .gz/.gzip/.bz2) or use file-like object."""
    import bz2 as _bz2
    import gzip as _gzip
    import os as _os
    import pathlib as _pathlib

    if isinstance(path, str):
        ext = _os.path.splitext(path)[1]
    elif isinstance(path, _pathlib.Path):
        ext = path.suffix
        path = str(path)
    else:
        return fn(path)

    if ext in (".gz", ".gzip"):
        fobj = _gzip.open(path, mode=mode)
    elif ext == ".bz2":
        fobj = _bz2.BZ2File(path, mode=mode)
    else:
        fobj = open(path, mode=mode)
    try:
        return fn(fobj)
    finally:
        fobj.close()


def _write_edgelist_generate_fast(G, path, delimiter, data, encoding):
    # br-cc-wredge-genfast: string/tuple-labelled graphs bail the native
    # `_rust_write_edgelist` and previously fell to `_write_edgelist_via_nx`,
    # which pays a full `_to_nx(G)` conversion (0.27x vs nx). fnx's own
    # `generate_edgelist` is a WIN and byte-identical to networkx's, and
    # `nx.write_edgelist` is exactly this loop over it — so drive that loop
    # directly, skipping the conversion.
    def _emit(fobj):
        for line in generate_edgelist(G, delimiter, data):
            fobj.write((line + "\n").encode(encoding))

    _open_path_and_call(path, "wb", _emit)


def _write_adjlist_generate_fast(G, path, comments, delimiter, encoding):
    # br-cc-wadj-genfast: replicate nx.write_adjlist EXACTLY (comment header with
    # argv + GMT timestamp + graph name, then the generate_adjlist write loop)
    # over fnx's fast, byte-identical generate_adjlist — skipping the _to_nx(G)
    # conversion that _write_adjlist_via_nx pays for string/tuple-node graphs.
    import sys
    import time

    def _emit(fobj):
        pargs = comments + " ".join(sys.argv) + "\n"
        header = (
            pargs
            + comments
            + f" GMT {time.asctime(time.gmtime())}\n"
            + comments
            + f" {G.name}\n"
        )
        fobj.write(header.encode(encoding))
        for line in generate_adjlist(G, delimiter):
            fobj.write((line + "\n").encode(encoding))

    _open_path_and_call(path, "wb", _emit)


def write_edgelist(G, path, comments="#", delimiter=" ", data=True, encoding="utf-8"):
    """Write a graph as a list of edges."""
    if (
        comments == "#"
        and delimiter == " "
        and encoding == "utf-8"
        and data is True
        and not G.is_multigraph()
        and _edgelist_native_writer_preserves_node_labels(G)
    ):
        return _rust_write_edgelist(G, path)
    return _write_edgelist_generate_fast(G, path, delimiter, data, encoding)


_EDGELIST_LINE_SKIP = object()
_EDGELIST_LINE_SHORT = object()


def _parse_edgelist_line_nx(line, comments, delimiter, nodetype, data):
    """One line of ``networkx.parse_edgelist`` (3.6.1), returned instead of added.

    Returns ``_EDGELIST_LINE_SKIP`` for a comment/blank line,
    ``_EDGELIST_LINE_SHORT`` for a line nx would silently skip (< 2 fields),
    or ``(u, v, edgedata)``; raises nx's own TypeError/IndexError otherwise.
    """
    from ast import literal_eval

    if comments is not None:
        p = line.find(comments)
        if p >= 0:
            line = line[:p]
    if not line.strip():
        return _EDGELIST_LINE_SKIP
    s = line.rstrip("\n").split(delimiter)
    if len(s) < 2:
        return _EDGELIST_LINE_SHORT
    u = s.pop(0)
    v = s.pop(0)
    d = s
    if nodetype is not None:
        try:
            u = nodetype(u)
            v = nodetype(v)
        except Exception as err:
            raise TypeError(f"Failed to convert nodes {u},{v} to type {nodetype}.") from err
    if len(d) == 0 or data is False:
        return u, v, {}
    if data is True:
        try:
            edgedata_str = ",".join(d) if delimiter == "," else " ".join(d)
            return u, v, dict(literal_eval(edgedata_str.strip()))
        except Exception as err:
            raise TypeError(f"Failed to convert edge data ({d}) to dictionary.") from err
    if len(d) != len(data):
        raise IndexError(f"Edge data {d} and data_keys {data} are not the same length")
    edgedata = {}
    for (edge_key, edge_type), edge_value in zip(data, d):
        try:
            edge_value = edge_type(edge_value)
        except Exception as err:
            raise TypeError(
                f"Failed to convert {edge_key} data {edge_value} to type {edge_type}."
            ) from err
        edgedata.update({edge_key: edge_value})
    return u, v, edgedata


def _parse_edgelist_line_fnx_token(line, comments, delimiter, nodetype, data):
    """fnx's native ``left right k=v;k2=v2`` attribute-token form, accepted by
    the mode-aware reader as a fallback where the nx dict literal fails.
    Decoded by the Rust engine itself so its grammar stays the single source."""
    if data is not True or delimiter is not None:
        return None
    if comments is not None:
        p = line.find(comments)
        if p >= 0:
            line = line[:p]
    fields = line.split()
    if len(fields) != 3 or not ("=" in fields[2] or fields[2] == "-"):
        return None
    try:
        one = _rust_read_edgelist(_io.StringIO(" ".join(fields) + "\n"), mode="strict")
    except Exception:
        return None
    edges = list(one.edges(data=True))
    if len(edges) != 1:
        return None
    u, v = fields[0], fields[1]
    if nodetype is not None:
        try:
            u, v = nodetype(u), nodetype(v)
        except Exception:
            return None
    return u, v, dict(edges[0][2])


def _read_edgelist_in_mode(path, mode, *, comments, delimiter, create_using, nodetype, data, encoding):
    """Strict/hardened ``read_edgelist`` over NetworkX's edge-list format.

    br-r37-c1-rc0923-epic-silent-wrong-answers-nro4w.3: the mode-aware path used
    to hand the file to the Rust engine's own ``left right k=v`` parser, which
    treats NetworkX's dict-literal lines (exactly what ``write_edgelist``
    writes) as malformed. Hardened mode therefore "recovered" every line away
    and returned an EMPTY graph for fnx's own output, and explicit strict mode
    rejected it. Now every line is parsed the way ``networkx.parse_edgelist``
    parses it (honouring comments/delimiter/create_using/nodetype/data), with
    the native ``k=v`` token accepted as a fallback. Lines nx would silently
    skip (fewer than two fields) or reject: strict fails closed, hardened skips
    the line and records a FullValidate decision on the returned graph.
    """
    effective = mode if mode is not None else _rust_get_compatibility_mode()
    with compatibility_mode(effective):
        G = empty_graph(0, create_using)
    hardened = effective == "hardened"
    record = getattr(G, "_fnx_record_recovery", None)

    def _reject(lineno, detail, exc=None):
        reason = f"line {lineno} malformed: {detail}"
        if not hardened:
            if exc is not None:
                raise exc
            raise OSError(f"readwrite `read_edgelist` failed closed: {reason}")
        if record is not None:
            record("read_edgelist", reason)
        # nro4w.10: the ledger reaches only callers who query it; a hardened
        # recovery also arrives at the call site, as the native readers' do.
        import warnings as _warnings

        _warnings.warn(reason, RuntimeWarning, stacklevel=2)

    def _consume(lines):
        for lineno, line in enumerate(lines, 1):
            if not isinstance(line, str):
                line = line.decode(encoding)
            try:
                parsed = _parse_edgelist_line_nx(line, comments, delimiter, nodetype, data)
            except (TypeError, IndexError) as exc:
                parsed = _parse_edgelist_line_fnx_token(
                    line, comments, delimiter, nodetype, data
                )
                if parsed is None:
                    _reject(lineno, str(exc), exc)
                    continue
            if parsed is _EDGELIST_LINE_SKIP:
                continue
            if parsed is _EDGELIST_LINE_SHORT:
                _reject(lineno, "expected `left right [attrs]`")
                continue
            u, v, edgedata = parsed
            G.add_edge(u, v, **edgedata)
        return G

    if hasattr(path, "read") and not isinstance(path, (str, bytes)):
        return _consume(path)
    return _read_decoded_lines_via_open_file(path, encoding, _consume)
