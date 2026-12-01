"""Degeneracy bounds for exact Moody-White vertex-connectivity levels."""

import networkx as nx
import pytest

import franken_networkx as fnx


def _normal(levels):
    return {k: {frozenset(block) for block in groups} for k, groups in levels.items()}


def test_nonregular_block_skips_separators_when_the_next_core_is_empty(monkeypatch):
    # Sliding five-cliques overlap on four vertices. Many minimum separators
    # exist, but no subgraph has minimum degree five.
    graph = nx.Graph()
    for start in range(7):
        graph.add_edges_from(nx.complete_graph(range(start, start + 5)).edges)
    expected = _normal(nx.k_components(graph))
    candidate = fnx.Graph(graph)

    def unexpected_enumeration(*args, **kwargs):
        pytest.fail("an empty 5-core rules out every deeper component")

    monkeypatch.setattr(fnx, "all_node_cuts", unexpected_enumeration)
    assert _normal(fnx.k_components(candidate)) == expected


@pytest.mark.parametrize("k", [3, 5, 8, 10])
def test_regular_block_has_all_certified_levels(k, monkeypatch):
    # Two equal independent parts produce degree and vertex connectivity k.
    # Run the general decomposition to bypass the multipartite shortcut.
    candidate = fnx.Graph(nx.complete_bipartite_graph(k, k))

    def unexpected_enumeration(*args, **kwargs):
        pytest.fail("a k-regular k-connected block has no deeper component")

    monkeypatch.setattr(fnx, "all_node_cuts", unexpected_enumeration)
    actual = fnx._k_components_moody_white_fnx(candidate)
    assert list(actual) == list(range(k, 0, -1))
    assert all(level == [set(candidate)] for level in actual.values())


def test_dense_subblocks_across_a_two_vertex_separator_still_decompose():
    graph = nx.Graph()
    for block in (range(5), range(3, 8)):
        graph.add_edges_from(nx.complete_graph(block).edges)
    assert _normal(fnx.k_components(fnx.Graph(graph))) == {
        1: {frozenset(graph)}, 2: {frozenset(graph)},
        3: {frozenset(range(5)), frozenset(range(3, 8))},
        4: {frozenset(range(5)), frozenset(range(3, 8))},
    }
