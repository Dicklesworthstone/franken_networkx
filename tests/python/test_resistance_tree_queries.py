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
