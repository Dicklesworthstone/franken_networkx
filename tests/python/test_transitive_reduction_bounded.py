"""Reachability searches only need to distinguish successors in the same row."""
import itertools

import networkx as nx
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("reverse_order", [False, True])
def test_layered_reduction_preserves_exact_neighbor_order(multi, reverse_order):
    graph = nx.MultiDiGraph() if multi else nx.DiGraph()
    nodes = list(itertools.product(range(9), range(4)))
    graph.add_nodes_from(reversed(nodes) if reverse_order else nodes)
    for level, i in nodes:
        for delta in (3, 1, 2):
            if level + delta < 9:
                for j in (i, (i + 1) % 4):
                    graph.add_edge((level, i), (level + delta, j))
                    if multi:
                        graph.add_edge((level, i), (level + delta, j))
    candidate = (fnx.MultiDiGraph if multi else fnx.DiGraph)(graph)
    got = fnx.transitive_reduction(candidate)
    expected = nx.transitive_reduction(graph)
    assert list(got) == list(expected)
    assert list(got.edges()) == list(expected.edges())


def test_long_dependency_chain_with_skip_edges():
    n = 6000
    graph = fnx.DiGraph()
    graph.add_nodes_from(range(n))
    graph.add_edges_from((i, i + 1) for i in range(n - 1))
    graph.add_edges_from((i, i + 2) for i in range(n - 2))
    assert list(fnx.transitive_reduction(graph).edges()) == [(i, i + 1) for i in range(n - 1)]
