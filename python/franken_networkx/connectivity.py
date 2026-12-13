"""FrankenNetworkX connectivity submodule.

Re-exports the upstream ``networkx.algorithms.connectivity`` surface so
existing ``franken_networkx.connectivity.*`` call sites keep working, but
overrides specific functions with fnx-native implementations that return
fnx graph types instead of NetworkX graphs.

Current native overrides:
- ``build_auxiliary_node_connectivity`` — returns fnx.DiGraph
- ``build_auxiliary_edge_connectivity`` — returns fnx.DiGraph
"""

from __future__ import annotations

import inspect as _inspect

from networkx.algorithms.connectivity import *  # noqa: F401,F403
import networkx.algorithms.connectivity as _nx_connectivity

import franken_networkx as _fnx
from franken_networkx.readwrite import _from_nx_graph

__all__ = list(
    getattr(_nx_connectivity, "__all__", ())
    or [name for name in dir(_nx_connectivity) if not name.startswith("_")]
)

# br-r37-c1-2qsqf: ``from networkx.algorithms.connectivity import *`` above left
# the connectivity/cut/disjoint-path functions bound to networkx's
# implementations, so ``fnx.connectivity.node_connectivity`` etc. silently
# resolved to nx's instead of fnx's native versions (node_connectivity even
# carries the br-r37-c1-cqlms/ebd8d local-connectivity fixes). Route each to the
# fnx top-level function via call-time closure wrappers (robust against the
# package-init order in which fnx defines them).
_FNX_NATIVE_CONNECTIVITY_NAMES = (
    "all_node_cuts",
    "all_pairs_node_connectivity",
    "average_node_connectivity",
    "edge_connectivity",
    "edge_disjoint_paths",
    "is_k_edge_connected",
    "k_components",
    "k_edge_augmentation",
    "k_edge_components",
    "k_edge_subgraphs",
    "minimum_edge_cut",
    "minimum_node_cut",
    "node_connectivity",
    "node_disjoint_paths",
    "stoer_wagner",
)


def _make_fnx_connectivity_router(_fn_name):
    def _routed(*args, **kwargs):
        return getattr(_fnx, _fn_name)(*args, **kwargs)

    _routed.__name__ = _fn_name
    _routed.__qualname__ = _fn_name
    _routed.__doc__ = (
        f"Route to ``franken_networkx.{_fn_name}`` (fnx-native). See "
        f"``networkx.algorithms.connectivity.{_fn_name}`` for semantics."
    )
    _target = getattr(_nx_connectivity, _fn_name, None) or getattr(_fnx, _fn_name, None)
    if _target is not None:
        try:
            _routed.__signature__ = _inspect.signature(_target)
        except (ValueError, TypeError):
            pass
    return _routed


for _name in _FNX_NATIVE_CONNECTIVITY_NAMES:
    globals()[_name] = _make_fnx_connectivity_router(_name)


def edge_connectivity(
    G, s=None, t=None, flow_func=None, cutoff=None, *, backend=None, **backend_kwargs
):
    return _fnx.edge_connectivity(
        G,
        s=s,
        t=t,
        flow_func=flow_func,
        cutoff=cutoff,
        backend=backend,
        **backend_kwargs,
    )


def node_connectivity(G, s=None, t=None, flow_func=None, *, backend=None, **backend_kwargs):
    return _fnx.node_connectivity(
        G, s=s, t=t, flow_func=flow_func, backend=backend, **backend_kwargs
    )


def minimum_edge_cut(G, s=None, t=None, flow_func=None, *, backend=None, **backend_kwargs):
    return _fnx.minimum_edge_cut(
        G, s=s, t=t, flow_func=flow_func, backend=backend, **backend_kwargs
    )


def minimum_node_cut(G, s=None, t=None, flow_func=None, *, backend=None, **backend_kwargs):
    return _fnx.minimum_node_cut(
        G, s=s, t=t, flow_func=flow_func, backend=backend, **backend_kwargs
    )


def _local_connectivity_flow_kwargs(flow_func, residual, cutoff):
    from franken_networkx import flow
    from networkx.algorithms import flow as nx_flow

    if flow_func is None:
        flow_func = flow.edmonds_karp
    kwargs = {"flow_func": flow_func, "residual": residual}
    # Algorithm-specific options belong to the actual built-in solvers.
    # A user callback may have any name, including these two names.
    if flow_func is not flow.preflow_push and flow_func is not nx_flow.preflow_push:
        kwargs["cutoff"] = cutoff
    if (
        flow_func is flow.shortest_augmenting_path
        or flow_func is nx_flow.shortest_augmenting_path
    ):
        kwargs["two_phase"] = True
    return kwargs


def local_node_connectivity(
    G,
    s,
    t,
    flow_func=None,
    auxiliary=None,
    residual=None,
    cutoff=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Local node connectivity kappa(source, target)."""
    _fnx._validate_backend_dispatch_keywords(
        "local_node_connectivity", backend, backend_kwargs
    )
    if (
        flow_func is None
        and auxiliary is None
        and residual is None
        and cutoff is None
        # Local connectivity resolves endpoints through the auxiliary graph.
        # Admission must precede any observable equality/membership callbacks.
        and not _fnx._connectivity_uses_live_python_rows(G, s, t)
        and s != t
        and s in G
        and t in G
    ):
        return _fnx.node_connectivity(G, s, t)
    H = build_auxiliary_node_connectivity(G) if auxiliary is None else auxiliary
    mapping = H.graph.get("mapping", None)
    if mapping is None:
        raise _fnx.NetworkXError("Invalid auxiliary digraph.")
    kwargs = _local_connectivity_flow_kwargs(flow_func, residual, cutoff)
    return _fnx.maximum_flow_value(H, f"{mapping[s]}B", f"{mapping[t]}A", **kwargs)


def local_edge_connectivity(
    G,
    s,
    t,
    flow_func=None,
    auxiliary=None,
    residual=None,
    cutoff=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Local edge connectivity lambda(s, t)."""
    _fnx._validate_backend_dispatch_keywords(
        "local_edge_connectivity", backend, backend_kwargs
    )
    if (
        flow_func is None
        and auxiliary is None
        and residual is None
        and (cutoff is None or type(cutoff) is int)
        # Keep custom graph, endpoint and cutoff protocols on the auxiliary
        # route. Passive integer cutoffs retain the bounded native flow.
        and not _fnx._connectivity_uses_live_python_rows(G, s, t)
        and s != t
        and s in G
        and t in G
    ):
        return _fnx.edge_connectivity(G, s, t, cutoff=cutoff)
    H = build_auxiliary_edge_connectivity(G) if auxiliary is None else auxiliary
    kwargs = _local_connectivity_flow_kwargs(flow_func, residual, cutoff)
    return _fnx.maximum_flow_value(H, s, t, **kwargs)


def is_locally_k_edge_connected(G, s, t, k, *, backend=None, **backend_kwargs):
    """Return whether ``s`` and ``t`` are locally k-edge-connected."""
    _fnx._validate_backend_dispatch_keywords(
        "is_locally_k_edge_connected", backend, backend_kwargs
    )
    if G.is_directed():
        raise _fnx.NetworkXNotImplemented("not implemented for directed type")
    if G.is_multigraph():
        raise _fnx.NetworkXNotImplemented("not implemented for multigraph type")
    if k < 1:
        raise ValueError(f"k must be positive, not {k}")
    if G.degree(s) < k or G.degree(t) < k:
        return False
    if k == 1:
        return _fnx.has_path(G, s, t)
    return local_edge_connectivity(G, s, t, cutoff=k) >= k


def _node_cut_partitions(condensed, incident, source, target):
    """Yield predecessor-closed SCC sets that can separate the flow terminals.

    The maximal SCCs of each set form an antichain of flow-incident SCCs.
    Paths between them can cross nonincident SCCs. Keep those paths in the
    reachability calculation, without enumerating the irrelevant antichains.
    """
    order = list(_fnx.topological_sort(condensed))
    predecessors = {c: tuple(condensed.predecessors(c)) for c in order}
    # Mark which terminals would be included by selecting each SCC.
    terminal_flags = {}
    candidates = []
    source_choices = 0
    for c in order:
        flags = (1 if c == source else 0) | (2 if c == target else 0)
        for parent in predecessors[c]:
            flags |= terminal_flags[parent]
        terminal_flags[c] = flags
        if c in incident and not flags & 2:
            if flags & 1:
                source_choices |= 1 << len(candidates)
            candidates.append(c)
    if not source_choices:
        return

    # Each bit indexes an eligible maximal SCC, even when a path to it
    # passes through an ineligible one. No original-node closure is needed.
    bits = {c: 1 << i for i, c in enumerate(candidates)}
    descendants = dict.fromkeys(order, 0)
    for c in reversed(order):
        reachable = descendants[c] | bits.get(c, 0)
        if reachable:
            for parent in predecessors[c]:
                descendants[parent] |= reachable

    # Match antichains(condensed)'s depth-first order after filtering. Only
    # branch into a partial antichain if it can still include the source.
    stack = [(0, (1 << len(candidates)) - 1)]
    while stack:
        selected, choices = stack.pop()
        if selected & source_choices:
            maxima = selected
            pending = []
            while maxima:
                bit = maxima & -maxima
                pending.append(candidates[bit.bit_length() - 1])
                maxima ^= bit
            partition = set(pending)
            while pending:
                for parent in predecessors[pending.pop()]:
                    if parent not in partition:
                        partition.add(parent)
                        pending.append(parent)
            yield partition

        while choices:
            bit = choices & -choices
            choices ^= bit
            component = candidates[bit.bit_length() - 1]
            remaining = choices & ~descendants[component]
            extended = selected | bit
            if (extended | remaining) & source_choices:
                stack.append((extended, remaining))


def build_auxiliary_node_connectivity(G, *, backend=None, **backend_kwargs):
    """Return auxiliary digraph for computing node connectivity.

    Directly constructs an fnx.DiGraph with byte-exact parity to NetworkX's
    build_auxiliary_node_connectivity without intermediate nx graph round-trips.
    """
    _fnx._validate_backend_dispatch_keywords(
        "build_auxiliary_node_connectivity", backend, backend_kwargs
    )
    directed = G.is_directed()
    mapping = {}
    H = _fnx.DiGraph()

    for i, node in enumerate(G):
        mapping[node] = i
        H.add_node(f"{i}A", id=node)
        H.add_node(f"{i}B", id=node)
        H.add_edge(f"{i}A", f"{i}B", capacity=1)

    edges = []
    for source, target in G.edges():
        edges.append((f"{mapping[source]}B", f"{mapping[target]}A"))
        if not directed:
            edges.append((f"{mapping[target]}B", f"{mapping[source]}A"))
    H.add_edges_from(edges, capacity=1)
    H.graph["mapping"] = mapping
    return H


def build_auxiliary_edge_connectivity(G, *, backend=None, **backend_kwargs):
    """Return auxiliary digraph for computing edge connectivity.

    Directly constructs an fnx.DiGraph with byte-exact parity to NetworkX's
    build_auxiliary_edge_connectivity without intermediate nx graph round-trips.
    """
    _fnx._validate_backend_dispatch_keywords(
        "build_auxiliary_edge_connectivity", backend, backend_kwargs
    )
    H = _fnx.DiGraph()
    H.add_nodes_from(G.nodes())
    if G.is_directed():
        H.add_edges_from(G.edges(), capacity=1)
    else:
        edges = []
        for source, target in G.edges():
            edges.extend([(source, target), (target, source)])
        H.add_edges_from(edges, capacity=1)
    return H


def bridge_components(G, *, backend=None, **backend_kwargs):
    """Find the bridge-connected components for the graph G."""
    _fnx._validate_backend_dispatch_keywords(
        "bridge_components", backend, backend_kwargs
    )
    return _fnx._bridge_components(G)


def minimum_st_edge_cut(
    G, s, t, flow_func=None, auxiliary=None, residual=None, *, backend=None, **backend_kwargs
):
    """Return the edges of the cut-set of a minimum (s, t)-cut."""
    _fnx._validate_backend_dispatch_keywords(
        "minimum_st_edge_cut", backend, backend_kwargs
    )
    H = build_auxiliary_edge_connectivity(G) if auxiliary is None else auxiliary
    # Supplied auxiliaries can expose live capacity and adjacency providers.
    # Admit the native shortcut only after preserving those reader boundaries.
    if (
        flow_func is None
        and residual is None
        and _fnx._flow_has_exact_edmonds_karp_capacities(H, "capacity", s, t)
    ):
        H_fnx = _fnx._coerce_arg_to_fnx_graph(H)
        _fnx._sync_rust_edge_attrs(H_fnx, edge_only=True)
        _, (reachable, non_reachable) = _fnx._minimum_cut_raw(
            H_fnx, s, t, capacity="capacity", edmonds_karp=True
        )
    else:
        if flow_func is None:
            from franken_networkx.flow import edmonds_karp

            flow_func = edmonds_karp
        cut_residual = _fnx._flow_residual_inproc(
            H, s, t, "capacity", flow_func, {"residual": residual}, True, True
        )
        # Connectivity reuses a residual across local queries. NetworkX's cut
        # extraction removes saturated arcs and restores them at each row's
        # end; the next solver call can observe that order and its new edge
        # dictionaries. Replay that state transition here, while standalone
        # minimum_cut retains its non-mutating residual contract.
        saturated = [
            (u, v, attrs)
            for u, v, attrs in cut_residual.edges(data=True)
            if attrs["flow"] == attrs["capacity"]
        ]
        cut_residual.remove_edges_from(saturated)
        if t not in cut_residual:
            # The minimum-cut protocol searches from t in the reversed
            # residual, so its missing-endpoint error names a source.
            raise _fnx.NodeNotFound(f"Source {t} is not in G")
        non_reachable = set(_fnx.single_target_shortest_path_length(cut_residual, t))
        reachable = set(H) - non_reachable
        cut_residual.add_edges_from(saturated)
        # A completed solver result must carry its flow value even though this
        # API returns only the cut set. Check it after restoring the residual.
        _ = cut_residual.graph["flow_value"]
    reachable = set(reachable)
    non_reachable = set(non_reachable)
    cutset = set()
    for u, nbrs in ((n, G[n]) for n in reachable):
        cutset.update((u, v) for v in nbrs if v in non_reachable)
    return cutset


def minimum_st_node_cut(
    G, s, t, flow_func=None, auxiliary=None, residual=None, *, backend=None, **backend_kwargs
):
    """Return a set of nodes of minimum cardinality that disconnect source from target in G."""
    _fnx._validate_backend_dispatch_keywords(
        "minimum_st_node_cut", backend, backend_kwargs
    )
    H = build_auxiliary_node_connectivity(G) if auxiliary is None else auxiliary
    mapping = H.graph.get("mapping", None)
    if mapping is None:
        raise _fnx.NetworkXError("Invalid auxiliary digraph.")
    if G.has_edge(s, t) or G.has_edge(t, s):
        return set()
    edge_cut = minimum_st_edge_cut(
        H,
        f"{mapping[s]}B",
        f"{mapping[t]}A",
        flow_func=flow_func,
        auxiliary=H,
        residual=residual,
    )
    node_cut = {H.nodes[node]["id"] for edge in edge_cut for node in edge}
    return node_cut - {s, t}


EdgeComponentAuxGraph = _fnx._EdgeComponentAuxGraph
general_k_edge_subgraphs = _fnx._general_k_edge_subgraphs

