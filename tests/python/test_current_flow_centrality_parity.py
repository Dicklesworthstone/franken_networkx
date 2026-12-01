"""Differential parity for current-flow (electrical) centralities.

Covers ``current_flow_closeness_centrality`` (== ``information_centrality``),
``current_flow_betweenness_centrality`` and
``edge_current_flow_betweenness_centrality``. None had a dedicated test
file. All require a connected undirected graph.

br-r37-c1-ckk8d
"""

from __future__ import annotations

import random

import pytest
import networkx as nx
import franken_networkx as fnx


def _connected(seed, p=0.5):
    rng = random.Random(seed)
    n = rng.randint(5, 9)
    p_cur = p
    for _ in range(60):
        fg = fnx.Graph()
        ng = nx.Graph()
        fg.add_nodes_from(range(n))
        ng.add_nodes_from(range(n))
        for u in range(n):
            for v in range(u + 1, n):
                if rng.random() < p_cur:
                    fg.add_edge(u, v)
                    ng.add_edge(u, v)
        if nx.is_connected(ng):
            return fg, ng, n
        p_cur = min(0.9, p_cur + 0.05)
    return None


def _close_dict(a, b, tol=1e-6):
    assert set(a) == set(b)
    for k in b:
        assert a[k] == pytest.approx(b[k], abs=tol, rel=1e-6)


@pytest.mark.parametrize("fn", [
    "current_flow_closeness_centrality",
    "current_flow_betweenness_centrality",
])
@pytest.mark.parametrize("seed", range(25))
def test_node_current_flow_matches_networkx(fn, seed):
    pair = _connected(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, _ = pair
    _close_dict(getattr(fnx, fn)(fg), getattr(nx, fn)(ng))


@pytest.mark.parametrize("seed", range(25))
def test_edge_current_flow_betweenness_matches_networkx(seed):
    pair = _connected(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, _ = pair
    fe = {tuple(sorted(k)): v for k, v in
          fnx.edge_current_flow_betweenness_centrality(fg).items()}
    ne = {tuple(sorted(k)): v for k, v in
          nx.edge_current_flow_betweenness_centrality(ng).items()}
    _close_dict(fe, ne)


@pytest.mark.parametrize("seed", range(15))
def test_information_centrality_is_current_flow_closeness(seed):
    pair = _connected(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, _ = pair
    # information_centrality is an alias of current_flow_closeness_centrality.
    _close_dict(fnx.information_centrality(fg), fnx.current_flow_closeness_centrality(fg))
    _close_dict(fnx.information_centrality(fg), nx.information_centrality(ng))


def test_disconnected_raises_like_networkx():
    fg = fnx.Graph([(0, 1), (2, 3)])
    ng = nx.Graph([(0, 1), (2, 3)])
    with pytest.raises(nx.NetworkXError):
        fnx.current_flow_closeness_centrality(fg)
    with pytest.raises(nx.NetworkXError):
        nx.current_flow_closeness_centrality(ng)



_NATIVE_CURRENT_FLOW = {
    "current_flow_betweenness_centrality": (
        "current_flow_betweenness_centrality_nx_ordered_rust"
    ),
    "edge_current_flow_betweenness_centrality": (
        "edge_current_flow_betweenness_centrality_nx_ordered_rust"
    ),
}


@pytest.mark.parametrize("name,native_name", _NATIVE_CURRENT_FLOW.items())
@pytest.mark.parametrize("normalized", [True, False])
@pytest.mark.parametrize("loop_nodes", [(0,), (1,), (2,), (0, 1, 2)])
def test_current_flow_self_loops_match_networkx_with_owned_rows(
    name, native_name, normalized, loop_nodes, monkeypatch
):
    graphs = [module.path_graph(3) for module in (fnx, nx)]
    for graph in graphs:
        graph.add_edges_from((node, node) for node in loop_nodes)
    expected = getattr(nx, name)(graphs[1], normalized=normalized)

    def reject_native(*args, **kwargs):
        raise AssertionError("The native kernel omits self-loop flow rows")

    monkeypatch.setattr(fnx._fnx, native_name, reject_native)
    actual = getattr(fnx, name)(graphs[0], normalized=normalized)
    assert list(actual) == list(expected)
    _close_dict(actual, expected)


@pytest.mark.parametrize("name,native_name", _NATIVE_CURRENT_FLOW.items())
@pytest.mark.parametrize("normalized", [True, False])
def test_current_flow_loop_free_graphs_keep_native_route(
    name, native_name, normalized, monkeypatch
):
    graphs = [module.path_graph(5) for module in (fnx, nx)]
    expected = getattr(nx, name)(graphs[1], normalized=normalized)
    native = getattr(fnx._fnx, native_name)
    calls = []

    def record_native(*args):
        calls.append(args[0])
        return native(*args)

    monkeypatch.setattr(fnx._fnx, native_name, record_native)
    actual = getattr(fnx, name)(graphs[0], normalized=normalized)
    assert calls == [graphs[0]]
    assert list(actual) == list(expected)
    _close_dict(actual, expected)


@pytest.mark.parametrize("name", _NATIVE_CURRENT_FLOW)
@pytest.mark.parametrize("normalized", [True, False])
@pytest.mark.parametrize("seed", range(12))
def test_current_flow_looped_connected_graphs_match_networkx(name, normalized, seed):
    rng = random.Random(seed)
    # A path keeps every fixture connected; chords and loops change degree
    # ties, RCM grounding, and the flow rows independently of connectivity.
    edges = [(node, node + 1) for node in range(6)]
    edges.extend(
        (left, right)
        for left in range(7)
        for right in range(left + 2, 7)
        if rng.random() < 0.3
    )
    edges.extend((node, node) for node in range(7) if rng.random() < 0.6)
    actual_graph = fnx.Graph(edges)
    reference_graph = nx.Graph(edges)
    expected = getattr(nx, name)(reference_graph, normalized=normalized)
    actual = getattr(fnx, name)(actual_graph, normalized=normalized)
    assert list(actual) == list(expected)
    _close_dict(actual, expected)


def test_current_flow_rcm_counts_self_loops_in_degree_ties(monkeypatch):
    from networkx.utils.rcm import pseudo_peripheral_node

    edges = [
        (0, 1), (0, 5), (0, 0), (1, 2), (1, 3), (1, 4), (1, 5),
        (2, 4), (2, 5), (3, 3), (4, 5), (4, 4), (5, 5),
    ]
    graphs = [module.Graph() for module in (fnx, nx)]
    for graph in graphs:
        graph.add_nodes_from(range(6))
        graph.add_edges_from(edges)
    assert pseudo_peripheral_node(graphs[1]) == 2

    def reject_native_start(*args, **kwargs):
        raise AssertionError("The native heuristic counts each self-loop once")

    monkeypatch.setattr(
        fnx._fnx, "current_flow_pseudo_peripheral_node_rust", reject_native_start
    )
    assert fnx._current_flow_rcm_ordering(graphs[0]) == list(
        nx.utils.reverse_cuthill_mckee_ordering(graphs[1])
    )
    for name in _NATIVE_CURRENT_FLOW:
        expected = getattr(nx, name)(graphs[1])
        actual = getattr(fnx, name)(graphs[0])
        assert list(actual) == list(expected)
        _close_dict(actual, expected)


@pytest.mark.parametrize(
    "name", ["current_flow_closeness_centrality", "information_centrality"]
)
def test_current_flow_self_loops_do_not_change_laplacian_closeness(name):
    graphs = [module.path_graph(5) for module in (fnx, nx)]
    for graph in graphs:
        graph.add_edges_from((node, node) for node in range(5))
    expected = getattr(nx, name)(graphs[1])
    actual = getattr(fnx, name)(graphs[0])
    assert list(actual) == list(expected)
    _close_dict(actual, expected)



@pytest.mark.parametrize(
    "algorithm",
    [
        "current_flow_closeness_centrality", "information_centrality",
        "current_flow_betweenness_centrality", "edge_current_flow_betweenness_centrality",
        "approximate_current_flow_betweenness_centrality",
    ],
)
@pytest.mark.parametrize("filtered", [False, True])
def test_none_key_current_flow_after_weight_mutation(algorithm, filtered):
    graphs = []
    attrs = []
    for module in (fnx, nx):
        graph = module.cycle_graph(4)
        attrs.append(graph[1][2])
        if filtered:
            graph.add_edge(0, 2)
            graph = module.subgraph_view(graph, filter_edge=lambda u, v: {u, v} != {0, 2})
        graphs.append(graph)
    kwargs = {"seed": 17, "epsilon": 0.75} if algorithm.startswith("approximate") else {}
    for value in (3.0, 0.25):
        for data in attrs:
            data[None] = value
        expected = getattr(nx, algorithm)(graphs[1], weight=None, **kwargs)
        actual = getattr(fnx, algorithm)(graphs[0], weight=None, **kwargs)
        assert list(actual) == list(expected)
        assert actual == pytest.approx(expected, abs=1e-10)


@pytest.mark.parametrize(
    "algorithm",
    [
        "current_flow_closeness_centrality", "current_flow_betweenness_centrality",
        "current_flow_betweenness_centrality_subset",
        "edge_current_flow_betweenness_centrality_subset",
    ],
)
@pytest.mark.parametrize("filtered", [False, True])
def test_none_key_current_flow_preserves_key_protocol(algorithm, filtered):
    def outcome(module):
        graph = module.cycle_graph(4)
        original_graph = graph
        events = []

        class WeightKey:
            def __hash__(self):
                events.append("hash")
                return hash(None)

            def __eq__(self, other):
                events.append("compare")
                if other is None:
                    original_graph.add_node(9)
                    return True
                return self is other

            def __str__(self):
                raise AssertionError("a current-flow calculation coerced an attribute key")

        graph[1][2][WeightKey()] = 3
        if filtered:
            graph.add_edge(0, 2)
            graph = module.subgraph_view(graph, filter_edge=lambda u, v: {u, v} != {0, 2})
        events.clear()
        kwargs = {"sources": [0, 1], "targets": [2, 3]} if algorithm.endswith("_subset") else {}
        return getattr(module, algorithm)(graph, weight=None, **kwargs), events

    expected, expected_events = outcome(nx)
    actual, actual_events = outcome(fnx)
    assert actual_events == expected_events
    assert actual == pytest.approx(expected, abs=1e-10)



@pytest.mark.parametrize(
    "name", ["current_flow_closeness_centrality", "information_centrality"]
)
@pytest.mark.parametrize("topology", ["path", "star", "balanced", "random"])
@pytest.mark.parametrize("multigraph", [False, True])
@pytest.mark.parametrize("weight_mode", ["unit", "conductance", "none-key"])
def test_current_flow_tree_uses_series_resistances(
    name, topology, multigraph, weight_mode, monkeypatch
):
    n = 37
    rng = random.Random(761)
    labels = [f"tree-{node}" for node in range(n)]
    edges = []
    for node in range(1, n):
        parent = {
            "path": node - 1,
            "star": 0,
            "balanced": (node - 1) // 2,
            "random": rng.randrange(node),
        }[topology]
        conductance = (0.5, 1.0, 2.0, 4.0)[node % 4]
        edges.append((labels[parent], labels[node], conductance))
    weight = "conductance" if weight_mode == "conductance" else None
    graphs = []
    for module in (fnx, nx):
        graph = module.MultiGraph() if multigraph else module.Graph()
        # Output order is insertion order, independent of the RCM permutation.
        graph.add_nodes_from(reversed(labels))
        for u, v, conductance in edges:
            copies = 2 if multigraph else 1
            for _ in range(copies):
                attrs = {} if weight_mode == "unit" else {weight: conductance / copies}
                graph.add_edges_from([(u, v, attrs)])
        graph.add_edges_from([
            (labels[0], labels[0], {} if weight_mode == "unit" else {weight: 3.0}),
            (labels[n // 2], labels[n // 2], {} if weight_mode == "unit" else {weight: 2.0}),
        ])
        graphs.append(graph)
    expected = getattr(nx, name)(graphs[1], weight=weight)

    def reject_factorization(*args, **kwargs):
        raise AssertionError("a conductance tree must not build a Laplacian inverse")

    monkeypatch.setattr(
        fnx._fnx, "current_flow_closeness_centrality_rust", reject_factorization
    )
    monkeypatch.setattr(fnx, "_SuperLUInverseLaplacian", reject_factorization)
    actual = getattr(fnx, name)(graphs[0], weight=weight)
    assert list(actual) == list(expected)
    assert all(type(score) is float for score in actual.values())
    assert actual == pytest.approx(expected, abs=1e-11, rel=1e-10)


@pytest.mark.parametrize(
    "name", ["current_flow_closeness_centrality", "information_centrality"]
)
@pytest.mark.parametrize("multigraph", [False, True])
def test_current_flow_large_path_avoids_inverse(name, multigraph, monkeypatch):
    n = 8192
    graph = fnx.MultiGraph() if multigraph else fnx.Graph()
    graph.add_nodes_from(reversed(range(n)))
    graph.add_edges_from((node - 1, node) for node in range(1, n))
    if multigraph:
        graph.add_edges_from((node - 1, node) for node in range(1, n))

    def reject_factorization(*args, **kwargs):
        raise AssertionError("a long tree must use linear space and no inverse")

    monkeypatch.setattr(
        fnx._fnx, "current_flow_closeness_centrality_rust", reject_factorization
    )
    monkeypatch.setattr(fnx, "_SuperLUInverseLaplacian", reject_factorization)
    if not multigraph:
        # The existing unit native route requires NumPy but not SciPy.
        monkeypatch.setattr(fnx, "laplacian_matrix", reject_factorization)
    actual = getattr(fnx, name)(graph)
    conductance = 2 if multigraph else 1
    assert list(actual) == list(reversed(range(n)))
    for node, score in actual.items():
        distance_sum = (
            node * (node + 1) + (n - node - 1) * (n - node)
        ) // 2
        assert score == pytest.approx(conductance / distance_sum, rel=1e-13)


def test_tree_distance_sums_keep_small_branches_beside_a_large_resistance():
    from math import fsum
    from franken_networkx._resistance import _ResistanceTree

    # Root the series network on the far side of a high-resistance branch.
    # Rerooting by subtracting almost equal totals loses the short branches.
    graph = nx.Graph()
    graph.add_nodes_from(range(64))
    graph.add_edge(0, 1, conductance=1e-10)
    graph.add_edges_from(
        (1, node, {"conductance": 1.0 + node / 8.0}) for node in range(2, 64)
    )
    tree = _ResistanceTree.from_matrix(
        nx.laplacian_matrix(graph, weight="conductance"), laplacian=True
    )
    assert tree is not None
    sums = tree.distance_sums()
    assert sums is not None
    for node, total in enumerate(sums):
        assert total == pytest.approx(fsum(tree.distances(node)), rel=5e-15)


@pytest.mark.parametrize("solver", ["full", "cg"])
def test_current_flow_explicit_tree_solvers_keep_requested_path(solver, monkeypatch):
    graphs = [module.path_graph(9) for module in (fnx, nx)]
    expected = nx.current_flow_closeness_centrality(graphs[1], solver=solver)

    def reject_tree(*args, **kwargs):
        raise AssertionError("an explicitly selected solver must still run")

    monkeypatch.setattr(fnx, "_current_flow_tree_closeness", reject_tree)
    actual = fnx.current_flow_closeness_centrality(graphs[0], solver=solver)
    assert actual == pytest.approx(expected, abs=1e-10)


def test_current_flow_tree_preserves_float32_solver(monkeypatch):
    import numpy as np

    graphs = [module.path_graph(9) for module in (fnx, nx)]
    expected = nx.current_flow_closeness_centrality(graphs[1], dtype=np.float32)

    def reject_tree(*args, **kwargs):
        raise AssertionError("the requested solver dtype must still run")

    monkeypatch.setattr(fnx, "_current_flow_tree_closeness", reject_tree)
    actual = fnx.current_flow_closeness_centrality(graphs[0], dtype=np.float32)
    assert actual == pytest.approx(expected, abs=1e-7)


@pytest.mark.parametrize("topology", ["cycle", "signed-tree"])
def test_current_flow_non_series_network_keeps_lu(topology, monkeypatch):
    from franken_networkx._resistance import _ResistanceTree

    graphs = []
    for module in (fnx, nx):
        graph = module.cycle_graph(9) if topology == "cycle" else module.path_graph(9)
        if topology == "signed-tree":
            graph[3][4]["conductance"] = -2.0
        graphs.append(graph)
    expected = nx.current_flow_closeness_centrality(graphs[1], weight="conductance")

    def reject_tree(*args, **kwargs):
        raise AssertionError("this network does not admit positive series distances")

    monkeypatch.setattr(_ResistanceTree, "distance_sums", reject_tree)
    actual = fnx.current_flow_closeness_centrality(graphs[0], weight="conductance")
    assert actual == pytest.approx(expected, abs=1e-10)


def test_current_flow_zero_conductance_tree_keeps_singular_error():
    for module in (fnx, nx):
        graph = module.path_graph(9)
        graph[3][4]["conductance"] = 0.0
        with pytest.raises(RuntimeError, match="singular"):
            module.current_flow_closeness_centrality(graph, weight="conductance")



def test_unit_resistance_tree_handles_identity_labels_and_self_loops():
    from franken_networkx._resistance import _ResistanceTree

    node = float("nan")
    tree = _ResistanceTree.from_unweighted_edges(
        [node, "center", 4],
        [(node, node), (node, "center"), ("center", 4)],
    )
    assert tree is not None
    assert tree.distance_sums() == [3.0, 2.0, 3.0]
    # An edge count alone does not certify connectivity.
    assert _ResistanceTree.from_unweighted_edges(
        [0, 1, 2, 3], [(0, 1), (1, 2), (2, 0)]
    ) is None
