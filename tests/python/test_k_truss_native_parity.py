"""Parity for the native k_truss kernel + rebuild (br-r37-c1-jboes).

k_truss delegated to networkx via the heavy _fnx_to_nx conversion (~2.9x slower).
It now calls the native k_truss_rust kernel (k-truss node/edge sets computed
directly on the fnx adjacency, no conversion) and rebuilds the result subgraph in
G's own node/edge order -- byte-identical to networkx (nodes, edges, adjacency
order, node/edge/graph attributes) and at parity with networkx instead of ~3x
slower.
"""

import random
from decimal import Decimal
from fractions import Fraction

import networkx as nx
import pytest

import franken_networkx as fnx


def _cp(G, attrs=False):
    F = fnx.Graph()
    if attrs:
        F.add_nodes_from(G.nodes(data=True))
        F.add_edges_from(G.edges(data=True))
        F.graph.update(G.graph)
    else:
        F.add_nodes_from(G.nodes())
        F.add_edges_from(G.edges())
    return F


def _full(H):
    return (
        list(H.nodes(data=True)),
        list(H.edges(data=True)),
        {n: list(H[n]) for n in H},
        dict(H.graph),
    )


def test_exact_parity_including_order_and_attrs():
    for seed in range(300):
        rnd = random.Random(seed)
        m = rnd.randint(3, 55)
        g = nx.gnp_random_graph(m, rnd.uniform(0.08, 0.6), seed=seed)
        if seed % 4 == 0:
            g = nx.relabel_nodes(g, {i: f"x{i}" for i in g})
        attrs = seed % 3 == 0
        if attrs:
            g.graph["name"] = f"G{seed}"
            for n in g:
                g.nodes[n]["w"] = str(n)
            for u, v in g.edges():
                g[u][v]["weight"] = 1.25
        f = _cp(g, attrs)
        for k in [2, 3, 4, 5, 6, 7]:
            assert _full(nx.k_truss(g, k)) == _full(fnx.k_truss(f, k)), (seed, k)


def test_result_is_mutable_fnx_graph():
    G = nx.gnp_random_graph(30, 0.4, seed=1)
    F = _cp(G)
    H = fnx.k_truss(F, 3)
    assert isinstance(H, fnx.Graph)
    H.add_edge("new_a", "new_b")  # must be mutable


@pytest.mark.parametrize("k", [
    -(10**100), -1, 0, True, Fraction(5, 2), Decimal("3.1"),
    float("nan"), float("inf"), 10**100,
])
def test_python_thresholds_preserve_peeling_and_attributes(k):
    graph = nx.Graph(name="triangle with a tail")
    graph.add_edges_from([(3, 2), (2, 1), (1, 3), (1, 4)], weight=2)
    graph.add_node(5, isolated=True)
    expected = nx.k_truss(graph, k)
    assert _full(fnx.k_truss(_cp(graph, attrs=True), k)) == _full(expected)
    assert _full(nx.k_truss(graph, k, backend="franken_networkx")) == _full(expected)


def test_threshold_arithmetic_occurs_only_when_comparing_an_edge():
    class Threshold:
        def __init__(self):
            self.reads = []

        def __sub__(self, offset):
            self.reads.append(offset)
            return 1

    for edges in ([], [(0, 1), (1, 2), (2, 0), (1, 3)]):
        graph = nx.Graph(edges)
        graph.add_node(9)
        expected_k, actual_k = Threshold(), Threshold()
        expected = nx.k_truss(graph, expected_k)
        assert _full(fnx.k_truss(_cp(graph), actual_k)) == _full(expected)
        assert actual_k.reads == expected_k.reads


def test_multigraph_directed_rejected():
    for ctor in (fnx.MultiGraph, fnx.DiGraph):
        g = ctor()
        g.add_edges_from([(0, 1), (1, 2), (2, 0)])
        with pytest.raises(nx.NetworkXNotImplemented):
            fnx.k_truss(g, 3)


def test_n400_is_not_slow():
    import time

    G = nx.connected_watts_strogatz_graph(400, 8, 0.3, seed=1)
    F = _cp(G)
    fnx.k_truss(F, 4)  # warm
    t0 = time.perf_counter()
    fnx.k_truss(F, 4)
    assert time.perf_counter() - t0 < 0.05  # was ~16-22ms via double conversion



def _truss_graph_state(graph):
    """Inspect logical storage even when a copy supplies its own report views."""
    return (
        list(graph),
        [(node, dict(attrs)) for node, attrs in graph._node.items()],
        [
            (node, [(neighbor, dict(attrs)) for neighbor, attrs in row.items()])
            for node, row in graph._adj.items()
        ],
        dict(graph.graph),
    )


def _truss_visible_source(module, shape, *, warm=False):
    graph = module.Graph(name="visible triangle", payload=["shared"])
    graph.add_nodes_from((node, {"rank": node}) for node in (0, 1, 2, 3, 9))
    graph.add_edges_from([(0, 1), (0, 2), (1, 2), (2, 3)], label="original")
    if shape == "filtered":
        # Every edge is visible only from its later endpoint. The ordinary
        # edge report is empty, but copy() includes every visible row.
        graph = module.subgraph_view(graph, filter_edge=lambda u, v: u > v)
    if warm:
        nx.is_regular(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if shape == "private-rows":
        graph._adj = {
            0: {},
            1: {0: {"label": "10"}},
            2: {0: {"label": "20"}, 1: {"label": "21"}},
            3: {2: {"label": "32"}},
            9: {},
        }
    elif shape == "private-nodes":
        # Copy restores endpoints that exist only in the adjacency store.
        graph._node = {9: {"rank": 9}}
    elif shape == "reciprocal-attrs":
        graph._adj = {
            node: {neighbor: dict(attrs) for neighbor, attrs in row.items()}
            for node, row in graph._adj.items()
        }
        graph._adj[0][1] = {"early": 1, "shared": "early"}
        graph._adj[1][0] = {"late": 2, "shared": "late"}
    return graph


@pytest.mark.parametrize("input_kind", ["native", "networkx", "backend", "warm-backend"])
@pytest.mark.parametrize("shape", ["filtered", "private-rows", "private-nodes", "reciprocal-attrs"])
@pytest.mark.parametrize("k", [2, 3, 4])
def test_truss_peels_original_copy_topology_and_attributes(input_kind, shape, k, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    module = fnx if input_kind == "native" else nx
    source = _truss_visible_source(module, shape, warm=input_kind == "warm-backend")
    reference = _truss_visible_source(nx, shape)
    before = _truss_graph_state(source)
    expected = nx.k_truss(reference, k, backend="networkx")
    if input_kind in ("backend", "warm-backend"):
        actual = nx.k_truss(source, k, backend="franken_networkx")
        assert actual.__networkx_backend__ == "franken_networkx"
    else:
        actual = fnx.k_truss(source, k)
    assert _full(actual) == _full(expected)
    assert _truss_graph_state(source) == before
    assert actual.graph is not source.graph
    assert actual.graph["payload"] is source.graph["payload"]
    actual.add_edge("result-only", "other")
    assert "result-only" not in source


@pytest.mark.parametrize("input_kind", ["native", "networkx", "backend", "warm-backend"])
@pytest.mark.parametrize("failure", [None, ValueError, nx.NetworkXNotImplemented])
def test_truss_uses_the_original_copy_provider(input_kind, failure, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    observed = []
    for reference in (True, False):
        module = fnx if input_kind == "native" and not reference else nx
        source = module.Graph([(0, 1)])
        copied = module.Graph([(4, 5), (5, 6), (6, 4), (6, 7)])
        copied.graph["copy-provider"] = True
        calls = []
        if not reference and input_kind == "warm-backend":
            nx.is_regular(source, backend="franken_networkx")
            assert source.__networkx_cache__["backends"]["franken_networkx"]

        def provide_copy():
            calls.append("copy")
            if failure is not None:
                raise failure("copy provider failed")
            return copied

        source.copy = provide_copy
        if reference:
            invoke = lambda: nx.k_truss(source, 3, backend="networkx")
        elif input_kind in ("backend", "warm-backend"):
            invoke = lambda: nx.k_truss(source, 3, backend="franken_networkx")
        else:
            invoke = lambda: fnx.k_truss(source, 3)

        if failure is not None:
            with pytest.raises(failure) as error:
                invoke()
            outcome = (type(error.value), error.value.args)
        else:
            result = invoke()
            if reference or input_kind in ("native", "networkx"):
                assert result is copied
            else:
                assert result.__networkx_backend__ == "franken_networkx"
            outcome = _full(result)
        assert list(source.edges()) == [(0, 1)]
        observed.append((outcome, calls))
    assert observed[0] == observed[1]
    assert observed[1][1] == ["copy"]


@pytest.mark.parametrize("module", [nx, fnx])
@pytest.mark.parametrize("copy_shape", ["edge-report", "degree", "self-loop"])
def test_truss_reads_the_copied_adjacency_and_degree(module, copy_shape):
    observed = []
    for reference in (True, False):
        graph_module = nx if reference else module
        source = graph_module.Graph([(0, 1)])
        copied = graph_module.Graph([(4, 5), (5, 6), (6, 4), (6, 7)])
        copied.add_node(9)
        calls = []
        if copy_shape == "edge-report":
            # Peeling uses node/adjacency rows, never the copy's edge report.
            copied.edges = object()
        elif copy_shape == "degree":
            degree_view = copied.degree

            def degrees():
                calls.append("degree")
                return [
                    (node, 1 if node == 9 else degree)
                    for node, degree in degree_view()
                ]

            copied.degree = degrees
        else:
            # Validation precedes copying; a provider may return a looped
            # graph even though the original source has no self-loop.
            copied.add_edge(6, 6)

        remove_edges = copied.remove_edges_from
        remove_nodes = copied.remove_nodes_from

        def record_edges(edges):
            edges = list(edges)
            calls.append(("edges", edges))
            return remove_edges(edges)

        def record_nodes(nodes):
            nodes = list(nodes)
            calls.append(("nodes", nodes))
            return remove_nodes(nodes)

        copied.remove_edges_from = record_edges
        copied.remove_nodes_from = record_nodes
        source.copy = lambda: copied
        result = nx.k_truss(source, 3, backend="networkx") if reference else fnx.k_truss(source, 3)
        assert result is copied
        observed.append((_truss_graph_state(result), calls))
    assert observed[0] == observed[1]


@pytest.mark.parametrize("kind", ["DiGraph", "MultiGraph", "MultiDiGraph"])
def test_truss_rejects_graph_kind_before_copying(kind):
    observed = []
    for module in (nx, fnx):
        graph = getattr(module, kind)([(0, 1)])
        graph.copy = lambda: pytest.fail("invalid graph must not be copied")
        with pytest.raises(nx.NetworkXNotImplemented) as error:
            module.k_truss(graph, 3)
        observed.append(error.value.args)
    assert observed[0] == observed[1]


@pytest.mark.parametrize("attributed", [False, True])
@pytest.mark.parametrize("k", [2, 4])
def test_plain_truss_keeps_native_kernel_and_adaptive_rebuild(attributed, k, monkeypatch):
    graph = fnx.Graph()
    graph.add_edges_from([(0, 1), (0, 2), (1, 2), (2, 3)])
    if attributed:
        graph.add_node(0, label="zero")
        graph[0][1]["weight"] = 2
    native = fnx._fnx.k_truss_rust
    calls = []

    def record_native(source, threshold):
        calls.append((source, threshold))
        return native(source, threshold)

    monkeypatch.setattr(fnx._fnx, "k_truss_rust", record_native)
    actual = fnx.k_truss(graph, k)
    assert calls == [(graph, k)]
    expected = nx.k_truss(nx.Graph(graph.edges(data=True)), k)
    assert set(actual.edges()) == set(expected.edges())


@pytest.mark.parametrize("k", [3, 4])
def test_truss_retains_class_level_removal_protocol(k, monkeypatch):
    observed = []
    for module in (nx, fnx):
        graph = module.Graph([(0, 1), (0, 2), (1, 2), (2, 3)])
        original = module.Graph.remove_edges_from
        calls = []

        def record_removal(self, edges):
            edges = list(edges)
            calls.append(edges)
            return original(self, edges)

        with monkeypatch.context() as context:
            context.setattr(module.Graph, "remove_edges_from", record_removal)
            result = module.k_truss(graph, k)
        observed.append((_full(result), calls))
    assert observed[0] == observed[1]


def test_truss_native_source_copy_may_return_networkx_graph():
    for use_backend in (False, True):
        payload = []
        source = fnx.Graph([(0, 1)])
        copied = nx.Graph([(4, 5), (5, 6), (6, 4), (6, 7)], payload=payload)
        copied.nodes[4]["payload"] = payload
        copied[4][5]["payload"] = payload
        calls = []

        def provide_copy():
            calls.append("copy")
            return copied

        source.copy = provide_copy
        if use_backend:
            result = nx.k_truss(source, 3, backend="franken_networkx")
            assert result.__networkx_backend__ == "franken_networkx"
            assert result is not copied
            assert result.graph is not copied.graph
            assert result.nodes[4] is not copied.nodes[4]
            assert result[4][5] is not copied[4][5]
        else:
            result = fnx.k_truss(source, 3)
            assert result is copied
        assert list(result) == [4, 5, 6]
        assert _full(result) == _full(copied)
        assert result.graph["payload"] is payload
        assert result.nodes[4]["payload"] is payload
        assert result[4][5]["payload"] is payload
        assert list(source.edges()) == [(0, 1)]
        assert calls == ["copy"]
