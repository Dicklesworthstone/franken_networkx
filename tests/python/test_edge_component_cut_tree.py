"""Exact edge-connectivity cut trees for sparse and deep decompositions."""

import itertools

import networkx as nx
import pytest

import franken_networkx as fnx


def _no_flow(*args, **kwargs):
    pytest.fail("these cut values are fixed by the input topology")


@pytest.mark.parametrize("directed", [False, True])
def test_structural_cut_tree_round_trips_every_threshold(monkeypatch, directed):
    graph = (fnx.DiGraph if directed else fnx.Graph)()
    graph.add_nodes_from([("n", i) for i in range(8)])
    edges = [(0, 1), (1, 2), (1, 3), (4, 5)]
    if directed:
        edges += [(0, 2), (2, 3), (2, 4), (4, 6)]
    graph.add_edges_from((("n", u), ("n", v), {"capacity": 99}) for u, v in edges)
    oracle = (nx.DiGraph if directed else nx.Graph)(graph)
    monkeypatch.setattr(fnx, "minimum_cut", _no_flow)
    aux = fnx.connectivity.EdgeComponentAuxGraph.construct(graph)
    tree = nx.Graph(aux.A)
    assert nx.is_tree(tree) and set(tree) == set(graph)
    if directed:
        assert set(tree.neighbors(("n", 0))) == set(graph) - {("n", 0)}
    else:
        assert tree[("n", 0)][("n", 4)]["weight"] == 0
        assert tree[("n", 0)][("n", 6)]["weight"] == 0
        assert tree[("n", 0)][("n", 7)]["weight"] == 0
    for u, v in itertools.combinations(graph, 2):
        path = nx.shortest_path(tree, u, v)
        pair_value = min(tree[a][b]["weight"] for a, b in itertools.pairwise(path))
        expected = nx.edge_connectivity(oracle, u, v)
        if directed:
            expected = min(expected, nx.edge_connectivity(oracle, v, u))
        assert pair_value == expected
    for threshold in (1, 2, 3):
        groups = {frozenset(c) for c in aux.k_edge_components(threshold)}
        expected = {frozenset(c) for c in nx.k_edge_components(oracle, threshold)}
        assert groups == expected
        assert {frozenset(c) for c in fnx.k_edge_components(graph, threshold)} == expected
        subgraphs = {frozenset(c) for c in nx.k_edge_subgraphs(oracle, threshold)}
        assert {frozenset(c) for c in aux.k_edge_subgraphs(threshold)} == subgraphs
        assert {frozenset(c) for c in fnx.k_edge_subgraphs(graph, threshold)} == subgraphs


@pytest.mark.parametrize("order", [0, 1])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
def test_degenerate_auxiliary_tree_matches_networkx(order, graph_type):
    graph = getattr(fnx, graph_type)()
    graph.add_nodes_from(range(order))
    aux = fnx.connectivity.EdgeComponentAuxGraph.construct(graph)
    assert set(aux.H) == set(graph)
    assert len(aux.A) == 0
    assert list(aux.k_edge_components(3)) == []


@pytest.mark.parametrize("directed", [False, True])
def test_large_sparse_public_decomposition_skips_all_pairwise_flows(directed, monkeypatch):
    graph = fnx.path_graph(1500, create_using=fnx.DiGraph if directed else fnx.Graph)
    monkeypatch.setattr(fnx, "minimum_cut", _no_flow)
    assert {frozenset(c) for c in fnx.k_edge_components(graph, 3)} == {
        frozenset([node]) for node in graph
    }


def test_general_cut_tree_handles_deep_singleton_splits(monkeypatch):
    # On a cycle the smallest sink-side cut isolates that sink and has value 2.
    # Supply its exact partition to exercise 1200 unbalanced frames affordably.
    graph = fnx.cycle_graph(1200)
    nodes = set(graph)

    def cycle_partition(H, source, sink):
        return 2, (nodes - {sink}, {sink})

    monkeypatch.setattr(fnx, "minimum_cut", cycle_partition)
    aux = fnx.connectivity.EdgeComponentAuxGraph.construct(graph)
    assert list(aux.k_edge_components(2)) == [nodes]
    assert len(list(aux.k_edge_components(3))) == len(graph)
