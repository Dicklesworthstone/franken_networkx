"""Parity for ``kosaraju_strongly_connected_components`` emission order.

Bead br-r37-c1-53cwv. The Rust helper emitted SCCs in reverse order
from nx's Kosaraju-completion contract. For example on a DAG, fnx
yielded ``[{a},{b},{c},{d},{e}]`` while nx yields
``[{e},{d},{c},{b},{a}]``. Drop-in code that iterated SCCs in nx's
order broke.

Mirrors the sister fix br-r37-c1-2vdtt for
``strongly_connected_components``.
"""

from __future__ import annotations

import random
import types

import pytest

import franken_networkx as fnx

try:
    import networkx as nx
    HAS_NX = True
except ImportError:
    nx = None
    HAS_NX = False

needs_nx = pytest.mark.skipif(not HAS_NX, reason="networkx not installed")


def _make_dg(lib, edges):
    g = lib.DiGraph()
    for u, v in edges:
        g.add_edge(u, v)
    return g


@needs_nx
def test_dag_scc_order_matches_nx():
    edges = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"), ("d", "e")]
    dg = _make_dg(fnx, edges)
    dgx = _make_dg(nx, edges)
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    )


@needs_nx
def test_two_scc_with_bridge_matches_nx():
    edges = [("a", "b"), ("b", "a"), ("c", "d"), ("d", "c"), ("a", "c")]
    dg = _make_dg(fnx, edges)
    dgx = _make_dg(nx, edges)
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    )


@needs_nx
def test_single_cycle_one_scc_matches_nx():
    edges = [("a", "b"), ("b", "c"), ("c", "a")]
    dg = _make_dg(fnx, edges)
    dgx = _make_dg(nx, edges)
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    )


@needs_nx
def test_disjoint_two_cycles_matches_nx():
    edges = [("a", "b"), ("b", "a"), ("c", "d"), ("d", "c")]
    dg = _make_dg(fnx, edges)
    dgx = _make_dg(nx, edges)
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    )


@needs_nx
def test_int_node_dag_matches_nx():
    edges = [(0, 1), (1, 2), (2, 3), (3, 4)]
    dg = _make_dg(fnx, edges)
    dgx = _make_dg(nx, edges)
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    )


@needs_nx
def test_with_source_kwarg_matches_nx():
    edges = [("a", "b"), ("b", "a"), ("c", "d"), ("d", "c"), ("a", "c")]
    dg = _make_dg(fnx, edges)
    dgx = _make_dg(nx, edges)
    assert list(fnx.kosaraju_strongly_connected_components(dg, source="a")) == list(
        nx.kosaraju_strongly_connected_components(dgx, source="a")
    )


@needs_nx
def test_undirected_input_raises_not_implemented():
    g = fnx.Graph([(0, 1)])
    with pytest.raises(fnx.NetworkXNotImplemented, match="undirected"):
        list(fnx.kosaraju_strongly_connected_components(g))


@needs_nx
def test_empty_digraph_matches_nx():
    dg = fnx.DiGraph()
    dgx = nx.DiGraph()
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    ) == []


@needs_nx
def test_isolated_nodes_each_own_scc_matches_nx():
    dg = fnx.DiGraph()
    dgx = nx.DiGraph()
    for n in ["a", "b", "c"]:
        dg.add_node(n)
        dgx.add_node(n)
    assert list(fnx.kosaraju_strongly_connected_components(dg)) == list(
        nx.kosaraju_strongly_connected_components(dgx)
    )


def _live_graph(lib, multi=False):
    graph = lib.MultiDiGraph() if multi else lib.DiGraph()
    graph.add_nodes_from(range(4))
    graph.add_edges_from([(0, 1), (1, 0)])
    if multi:
        graph.add_edge(0, 1, key="parallel")
    return graph


def _live_view(lib, graph, kind, enabled):
    if kind == "subgraph":
        return graph.subgraph(range(4))
    if kind == "filter":
        return lib.subgraph_view(
            graph,
            filter_edge=lambda u, v, *key: enabled[0] or max(u, v) < 2,
        )
    if kind == "reverse":
        return graph.reverse(copy=False)
    return graph


@needs_nx
@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("multi", [False, True], ids=["simple", "parallel"])
@pytest.mark.parametrize("view_kind", ["graph", "subgraph", "filter", "reverse"])
@pytest.mark.parametrize("source", [None, 0])
def test_kosaraju_observes_edits_before_first_advance(lib, multi, view_kind, source):
    graph = _live_graph(lib, multi)
    oracle = _live_graph(nx, multi)
    enabled = [False]
    actual = fnx.kosaraju_strongly_connected_components(
        _live_view(lib, graph, view_kind, enabled), source=source
    )
    expected = nx.kosaraju_strongly_connected_components(
        _live_view(nx, oracle, view_kind, enabled), source=source
    )
    assert isinstance(actual, types.GeneratorType)
    graph.add_edges_from([(1, 2), (2, 1)])
    oracle.add_edges_from([(1, 2), (2, 1)])
    enabled[0] = True
    assert list(actual) == list(expected)


@needs_nx
@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("multi", [False, True], ids=["simple", "parallel"])
@pytest.mark.parametrize("view_kind", ["graph", "subgraph", "filter", "reverse"])
def test_kosaraju_observes_edits_between_components(lib, multi, view_kind):
    graph = _live_graph(lib, multi)
    oracle = _live_graph(nx, multi)
    enabled = [False]
    actual = fnx.kosaraju_strongly_connected_components(
        _live_view(lib, graph, view_kind, enabled)
    )
    expected = nx.kosaraju_strongly_connected_components(
        _live_view(nx, oracle, view_kind, enabled)
    )
    assert next(actual) == next(expected) == {3}
    graph.add_edges_from([(1, 2), (2, 1)])
    oracle.add_edges_from([(1, 2), (2, 1)])
    enabled[0] = True
    assert list(actual) == list(expected) == [{0, 1, 2}]


@needs_nx
def test_kosaraju_does_not_walk_forward_rows_for_later_components():
    graph = _live_graph(nx)
    forward_reads = []
    reverse_calls = []
    original_reverse = graph.reverse

    class ForwardRows(dict):
        def __getitem__(self, node):
            forward_reads.append(node)
            assert node == 3, "forward traversal reached an unrequested component"
            return super().__getitem__(node)

    def reverse(copy=True):
        reverse_calls.append(copy)
        return original_reverse(copy=copy)

    def neighbors(node):
        raise AssertionError("Kosaraju must read the authoritative adjacency rows")

    graph._adj = ForwardRows(graph._adj)
    graph.reverse = reverse
    graph.neighbors = neighbors
    iterator = fnx.kosaraju_strongly_connected_components(graph)
    assert reverse_calls == []
    assert forward_reads == []
    assert next(iterator) == {3}
    assert reverse_calls == [False]
    assert forward_reads == [3]
    iterator.close()
    assert forward_reads == [3]


@needs_nx
@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("source", [None, 0, 3])
def test_kosaraju_ordered_random_graphs_with_source_match_networkx(multi, source):
    for seed in range(40):
        rng = random.Random(seed)
        nodes = list(range(8))
        rng.shuffle(nodes)
        edges = [(u, v) for u in nodes for v in nodes if rng.random() < 0.2]
        if multi:
            edges += edges[::3]
        graph = fnx.MultiDiGraph() if multi else fnx.DiGraph()
        oracle = nx.MultiDiGraph() if multi else nx.DiGraph()
        for item in (graph, oracle):
            item.add_nodes_from(nodes)
            item.add_edges_from(edges)
        assert list(fnx.kosaraju_strongly_connected_components(graph, source)) == list(
            nx.kosaraju_strongly_connected_components(oracle, source)
        ), seed


class _CollidingNode:
    def __init__(self, value):
        self.value = value

    def __hash__(self):
        return 0


@needs_nx
@pytest.mark.parametrize("labels", ["colliding", "large-integers"])
@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("with_source", [False, True])
def test_kosaraju_member_iteration_order_matches_networkx(labels, multi, with_source):
    nodes = [
        _CollidingNode(i) if labels == "colliding" else i * ((1 << 61) - 1)
        for i in range(16)
    ]
    for seed in range(12):
        rng = random.Random(seed)
        rng.shuffle(nodes)
        edges = [(u, v) for u in nodes for v in nodes if rng.random() < 0.18]
        graph = fnx.MultiDiGraph() if multi else fnx.DiGraph()
        oracle = nx.MultiDiGraph() if multi else nx.DiGraph()
        for item in (graph, oracle):
            item.add_nodes_from(nodes)
            item.add_edges_from(edges)
        source = nodes[0] if with_source else None
        assert [list(component) for component in fnx.kosaraju_strongly_connected_components(graph, source)] == [
            list(component) for component in nx.kosaraju_strongly_connected_components(oracle, source)
        ], seed


@needs_nx
@pytest.mark.parametrize("source", [None, 0])
def test_kosaraju_forward_row_order_matches_networkx(source):
    def run(algorithm):
        graph = nx.DiGraph()
        graph.add_nodes_from(range(6))
        graph.add_edges_from([(0, 1), (0, 2), (1, 3), (2, 4), (3, 0), (4, 0)])
        reads = []

        class ForwardRows(dict):
            def __getitem__(self, node):
                reads.append(node)
                return super().__getitem__(node)

        graph._adj = ForwardRows(graph._adj)
        result = [list(component) for component in algorithm(graph, source)]
        return result, reads

    assert run(fnx.kosaraju_strongly_connected_components) == run(
        nx.kosaraju_strongly_connected_components
    )


@needs_nx
@pytest.mark.parametrize("multi", [False, True])
def test_kosaraju_long_chain_is_iterative(multi):
    graph = fnx.MultiDiGraph() if multi else fnx.DiGraph()
    graph.add_nodes_from(range(2400))
    graph.add_edges_from((node, node + 1) for node in range(2399))
    assert list(fnx.kosaraju_strongly_connected_components(graph)) == [
        {node} for node in reversed(range(2400))
    ]


@needs_nx
@pytest.mark.parametrize("lib", [fnx, nx])
@pytest.mark.parametrize("multi", [False, True])
def test_kosaraju_missing_source_error_is_deferred(lib, multi):
    graph = _live_graph(lib, multi)
    iterator = fnx.kosaraju_strongly_connected_components(graph, source="missing")
    oracle = nx.kosaraju_strongly_connected_components(
        _live_graph(nx, multi), source="missing"
    )
    with pytest.raises(nx.NetworkXError) as expected:
        next(oracle)
    with pytest.raises(type(expected.value), match="missing") as actual:
        next(iterator)
    assert str(actual.value) == str(expected.value)


@needs_nx
@pytest.mark.parametrize("lib", [fnx, nx])
@pytest.mark.parametrize("multi", [False, True])
def test_kosaraju_wrong_graph_kind_fails_when_called(lib, multi):
    graph = lib.MultiGraph() if multi else lib.Graph()
    with pytest.raises(nx.NetworkXNotImplemented, match="undirected"):
        fnx.kosaraju_strongly_connected_components(graph)


@needs_nx
def test_kosaraju_yielded_set_is_not_traversal_state():
    graph = _live_graph(fnx)
    iterator = fnx.kosaraju_strongly_connected_components(graph)
    first = next(iterator)
    assert first == {3}
    first.update(range(4))
    assert list(iterator) == [{2}, {0, 1}]


@needs_nx
@pytest.mark.parametrize("cached", [False, True], ids=["cold", "warm"])
@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("dispatch", ["explicit", "automatic", "keyword"])
def test_kosaraju_backend_keeps_the_original_live_graph(cached, multi, dispatch, monkeypatch):
    import franken_networkx.backend as backend

    graph = _live_graph(nx, multi)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
    conversions = graph.__networkx_cache__.get("backends", {}).get("franken_networkx", {})
    previous = dict(conversions)
    calls = []
    original = backend._SUPPORTED_ALGORITHMS["kosaraju_strongly_connected_components"]

    def record(G, source=None):
        calls.append(G)
        return original(G, source=source)

    def forbid_conversion(*args, **kwargs):
        raise AssertionError("Kosaraju dispatch snapshotted the input graph")

    monkeypatch.setitem(backend._SUPPORTED_ALGORITHMS, "kosaraju_strongly_connected_components", record)
    monkeypatch.setattr(backend, "_nx_to_fnx_for_dispatch", forbid_conversion)
    if dispatch == "automatic":
        monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
        iterator = nx.kosaraju_strongly_connected_components(graph)
    elif dispatch == "keyword":
        iterator = nx.kosaraju_strongly_connected_components(G=graph, backend="franken_networkx")
    else:
        iterator = nx.kosaraju_strongly_connected_components(graph, backend="franken_networkx")
    assert calls == [graph]
    assert graph.__networkx_backend__ == "networkx"
    current = graph.__networkx_cache__.get("backends", {}).get("franken_networkx", {})
    assert all(current[key] is value for key, value in previous.items())
    assert all(value is not graph for value in current.values())
    graph.add_edges_from([(1, 2), (2, 1)])
    assert list(iterator) == list(nx.kosaraju_strongly_connected_components(graph, backend="networkx"))
