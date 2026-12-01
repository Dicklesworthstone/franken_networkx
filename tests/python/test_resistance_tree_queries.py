"""Series reduction, parallel conductances, and random-walk mass on trees."""

import networkx as nx
import numpy as np
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("invert", [False, True])
def test_weighted_tree_queries_match_dense_reference(multi, invert):
    cls = nx.MultiGraph if multi else nx.Graph
    g = cls()
    nodes = [(i, "bus") for i in reversed(range(47))]
    g.add_nodes_from(nodes)
    for i in range(1, len(nodes)):
        u, v = nodes[i], nodes[(i - 1) // 2]
        g.add_edge(u, v, w=i % 5 + 1)
        if multi and i % 4 == 0:
            g.add_edge(u, v, w=2)
    g.add_edge(nodes[1], nodes[1], w=20)
    candidate = (fnx.MultiGraph if multi else fnx.Graph)(g)
    opts = dict(weight="w", invert_weight=invert)
    expected = nx.resistance_distance(g, **opts)
    actual = fnx.resistance_distance(candidate, **opts)
    assert list(actual) == nodes
    for node in nodes:
        assert list(actual[node]) == nodes
        assert actual[node] == pytest.approx(expected[node], abs=1e-9)
    for key in ["nodeA", "nodeB"]:
        assert fnx.resistance_distance(candidate, **{key: nodes[9]}, **opts) == pytest.approx(expected[nodes[9]], abs=1e-9)
    assert fnx.effective_graph_resistance(candidate, **opts) == pytest.approx(nx.effective_graph_resistance(g, **opts))
    assert fnx.kemeny_constant(candidate, weight="w") == pytest.approx(nx.kemeny_constant(g, weight="w"))


def test_long_path_uses_series_distances_for_both_network_indices(monkeypatch):
    import scipy.linalg
    import scipy.sparse as sp

    def unexpected(*args, **kwargs):
        pytest.fail("a series network does not require a dense matrix")

    n = 4096
    graph = fnx.path_graph(n)
    monkeypatch.setattr(np.linalg, "pinv", unexpected)
    monkeypatch.setattr(scipy.linalg, "eigvalsh", unexpected)
    monkeypatch.setattr(sp.csr_array, "todense", unexpected)
    monkeypatch.setattr(sp.csr_array, "toarray", unexpected)
    assert fnx.resistance_distance(graph, nodeB=0) == {i: float(i) for i in range(n)}
    assert fnx.effective_graph_resistance(graph) == n * (n**2 - 1) / 6
    assert fnx.kemeny_constant(graph) == pytest.approx((2 * (n - 1) ** 2 + 1) / 6)


def test_zero_conductance_does_not_join_a_separate_component():
    g = nx.cycle_graph(33)
    g.add_edge(32, 33, w=0)
    h = fnx.Graph(g)
    opts = dict(weight="w", invert_weight=False)
    assert fnx.resistance_distance(h, 33, **opts) == pytest.approx(nx.resistance_distance(g, 33, **opts), abs=1e-9)


@pytest.mark.parametrize("multi", [False, True])
def test_cyclic_sparse_network_matches_dense_reference_without_dense_work(monkeypatch, multi):
    import scipy.linalg
    import scipy.sparse as sp

    base = nx.grid_2d_graph(12, 12)
    g = (nx.MultiGraph if multi else nx.Graph)()
    g.add_nodes_from(reversed(list(base)))
    for i, (u, v) in enumerate(base.edges):
        g.add_edge(u, v, w=(i % 7 + 1) / 4)
        if multi and i % 3 == 0:
            g.add_edge(u, v, w=1.5)
    g.add_edge((3, 4), (3, 4), w=9)
    fn = (fnx.MultiGraph if multi else fnx.Graph)(g)
    opts = dict(weight="w", invert_weight=False)
    expected = nx.resistance_distance(g, **opts)
    wanted_index = nx.effective_graph_resistance(g, **opts)
    wanted_kemeny = nx.kemeny_constant(g, weight="w")

    def no_dense(*args, **kwargs):
        pytest.fail("a sparse network should use bounded blocks of grounded solves")

    monkeypatch.setattr(np.linalg, "pinv", no_dense)
    monkeypatch.setattr(scipy.linalg, "eigvalsh", no_dense)
    for cls in (sp.csr_array, sp.csc_array):
        monkeypatch.setattr(cls, "todense", no_dense)
        monkeypatch.setattr(cls, "toarray", no_dense)
    result = fnx.resistance_distance(fn, **opts)
    assert list(result) == list(g)
    for u in g:
        assert list(result[u]) == list(g)
        assert result[u] == pytest.approx(expected[u], rel=1e-8, abs=1e-10)
    for key in ("nodeA", "nodeB"):
        row = fnx.resistance_distance(fn, **{key: (3, 4)}, **opts)
        assert row == pytest.approx(expected[(3, 4)], rel=1e-8, abs=1e-10)
    assert fnx.effective_graph_resistance(fn, **opts) == pytest.approx(wanted_index)
    assert fnx.kemeny_constant(fn, weight="w") == pytest.approx(wanted_kemeny)


@pytest.mark.parametrize("exponent", [-120, 120])
def test_sparse_networks_rescale_before_grounded_factorization(exponent):
    n = 129
    c = 10.0 ** exponent
    g = fnx.cycle_graph(n)
    for _, _, data in g.edges(data=True):
        data["c"] = c
    row = fnx.resistance_distance(g, nodeA=0, weight="c", invert_weight=False)
    assert row[n // 2] * c == pytest.approx((n // 2) * (n - n // 2) / n)
    assert fnx.effective_graph_resistance(g, weight="c", invert_weight=False) * c == pytest.approx(n * (n*n-1) / 12)
    assert fnx.kemeny_constant(g, weight="c") == pytest.approx((n*n-1) / 6)


def test_kemeny_zero_conductance_bridge_uses_reference_spectrum(monkeypatch):
    import scipy.linalg

    g = nx.path_graph(260)
    g[1][2]["w"] = 0
    reference = nx.kemeny_constant(g, weight="w")

    def no_deflation(*args, **kwargs):
        pytest.fail("two closed classes have two stationary modes")

    monkeypatch.setattr(scipy.linalg, "cho_factor", no_deflation)
    assert fnx.kemeny_constant(fnx.Graph(g), weight="w") == pytest.approx(reference)


@pytest.mark.parametrize("endpoints", [(1, 2), (2, 1), (0, 2)])
@pytest.mark.parametrize("scale", [1.0, 1e-100, 1e100])
def test_terminal_query_obeys_the_same_numerical_rank_as_a_full_row(endpoints, scale):
    graph = fnx.Graph()
    graph.add_edge(0, 1, c=scale)
    graph.add_edge(1, 2, c=scale * 1e-18)
    opts = dict(weight="c", invert_weight=False)
    source, target = endpoints
    reference = nx.resistance_distance(nx.Graph(graph), source, target, **opts)
    single = fnx.resistance_distance(graph, source, target, **opts)
    row = fnx.resistance_distance(graph, nodeA=source, **opts)
    assert single * scale == pytest.approx(0.25, abs=1e-12)
    assert single * scale == pytest.approx(reference * scale, abs=1e-12)
    assert single * scale == pytest.approx(row[target] * scale, abs=1e-12)


def test_weak_parallel_route_keeps_a_well_connected_network_sparse(monkeypatch):
    import scipy.linalg

    n = 129
    graph = fnx.cycle_graph(n)
    graph.add_edge(0, n // 2, c=1e-25)

    def unexpected(*args, **kwargs):
        pytest.fail("the unit-conductance cycle already connects every vertex")

    monkeypatch.setattr(np.linalg, "pinv", unexpected)
    monkeypatch.setattr(scipy.linalg, "eigvalsh", unexpected)
    opts = dict(weight="c", invert_weight=False)
    target = n // 2
    expected = target * (n - target) / n
    assert fnx.resistance_distance(graph, 0, target, **opts) == pytest.approx(expected)
    assert fnx.resistance_distance(graph, nodeB=target, **opts)[0] == pytest.approx(expected)
    assert fnx.effective_graph_resistance(graph, **opts) == pytest.approx(n * (n*n-1) / 12)
    assert fnx.kemeny_constant(graph, weight="c") == pytest.approx((n*n-1) / 6)
