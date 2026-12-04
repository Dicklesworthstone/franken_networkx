"""Exact forest betweenness and a deterministic bound on traversal work."""

from __future__ import annotations

import random
import sys

import networkx as nx
import pytest

import franken_networkx as fnx


def _forest(kind):
    if kind == "empty":
        return nx.Graph()
    if kind == "singleton":
        return nx.empty_graph(1)
    if kind == "edge":
        return nx.path_graph(2)
    if kind == "path":
        return nx.path_graph(19)
    if kind == "star":
        return nx.star_graph(13)
    if kind == "interleaved":
        graph = nx.Graph()
        graph.add_nodes_from([0, 100, 1, 101, 2, 102, 3, 103, 900])
        graph.add_edges_from(
            [(2, 3), (1, 2), (0, 1), (100, 101), (101, 102), (100, 103)]
        )
        return graph
    rng = random.Random(73)
    nodes = list(range(31))
    rng.shuffle(nodes)
    graph = nx.Graph()
    graph.add_nodes_from(nodes)
    edges = [
        (nodes[index], nodes[rng.randrange(index)])
        for index in range(1, len(nodes))
        if rng.random() > 0.2
    ]
    rng.shuffle(edges)
    graph.add_edges_from(edges)
    return graph


def _graph_for(lib, graph):
    if lib is nx:
        return graph
    result = lib.Graph()
    result.add_nodes_from(graph.nodes(data=True))
    result.add_edges_from(graph.edges(data=True))
    return result


@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("kind", ["empty", "singleton", "edge", "path", "star", "interleaved", "random"])
@pytest.mark.parametrize("normalized", [False, True])
@pytest.mark.parametrize("endpoints", [False, True])
def test_forest_node_betweenness_matches_oracle_exactly(lib, kind, normalized, endpoints):
    expected_graph = _forest(kind)
    graph = _graph_for(lib, expected_graph)
    options = dict(normalized=normalized, endpoints=endpoints)
    actual = fnx.betweenness_centrality(graph, **options)
    expected = nx.betweenness_centrality(expected_graph, **options)
    assert list(actual.items()) == list(expected.items())
    assert all(type(value) is float for value in actual.values())


@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("kind", ["empty", "singleton", "edge", "path", "star", "interleaved", "random"])
@pytest.mark.parametrize("normalized", [False, True])
def test_forest_edge_betweenness_matches_oracle_exactly(lib, kind, normalized):
    expected_graph = _forest(kind)
    graph = _graph_for(lib, expected_graph)
    actual = fnx.edge_betweenness_centrality(graph, normalized=normalized)
    expected = nx.edge_betweenness_centrality(expected_graph, normalized=normalized)
    assert list(actual.items()) == list(expected.items())
    assert all(type(value) is float for value in actual.values())


@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("edges", [False, True], ids=["nodes", "edges"])
def test_long_path_betweenness_uses_linear_work(lib, edges):
    # The path formula is independent of Brandes or the implementation's
    # subtree traversal. Profiling rejects an all-source engine deterministically
    # rather than relying on machine-specific timing or a long-running test.
    size = 3000
    graph = lib.path_graph(size)
    algorithm = fnx.edge_betweenness_centrality if edges else fnx.betweenness_centrality
    native_engines = (fnx._raw_betweenness_centrality, fnx._raw_edge_betweenness_centrality)
    python_engines = {
        fnx._betweenness_centrality_inproc.__code__,
        fnx._edge_betweenness_centrality_inproc.__code__,
    }
    implementation = fnx._forest_betweenness_centrality.__code__
    executed_lines = 0

    def profile(frame, event, arg):
        if event == "c_call" and any(arg is engine for engine in native_engines):
            raise AssertionError("a forest must not run all-source Brandes")
        if event == "call" and frame.f_code in python_engines:
            raise AssertionError("a forest must not run all-source Brandes")

    def trace(frame, event, arg):
        nonlocal executed_lines
        if frame.f_code is implementation:
            if event == "line":
                executed_lines += 1
                assert executed_lines < 100 * size, "forest traversal exceeded linear budget"
            return trace
        return None

    prior_profile = sys.getprofile()
    prior_trace = sys.gettrace()
    try:
        sys.setprofile(profile)
        sys.settrace(trace)
        actual = algorithm(graph, normalized=False)
    finally:
        sys.settrace(prior_trace)
        sys.setprofile(prior_profile)
    assert executed_lines > size
    if edges:
        expected = {
            (node, node + 1): float((node + 1) * (size - node - 1))
            for node in range(size - 1)
        }
    else:
        expected = {node: float(node * (size - node - 1)) for node in range(size)}
    assert list(actual.items()) == list(expected.items())


@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("kind", ["cycle", "loop", "directed", "parallel"])
def test_nonforests_keep_general_betweenness(lib, kind):
    graph_type = nx.DiGraph if kind == "directed" else nx.MultiGraph if kind == "parallel" else nx.Graph
    reference = graph_type()
    reference.add_nodes_from(range(9))
    reference.add_edges_from([(2, 1), (1, 0), (0, 3)])
    if kind == "cycle":
        reference.add_edge(3, 2)
    elif kind == "loop":
        reference.add_edge(2, 2)
    elif kind == "parallel":
        reference.add_edge(2, 1)
    graph = reference if lib is nx else getattr(lib, graph_type.__name__)(reference)
    for name in ("betweenness_centrality", "edge_betweenness_centrality"):
        actual = getattr(fnx, name)(graph)
        expected = getattr(nx, name)(reference)
        assert list(actual.items()) == list(expected.items())


@pytest.mark.parametrize("lib", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("edges", [False, True], ids=["nodes", "edges"])
def test_weighted_and_sampled_forests_keep_general_semantics(lib, edges):
    reference = _forest("interleaved")
    nx.set_edge_attributes(reference, 2, "distance")
    reference[1][2]["distance"] = 0
    graph = _graph_for(lib, reference)
    name = "edge_betweenness_centrality" if edges else "betweenness_centrality"
    for options in ({"weight": "distance"}, {"k": 3, "seed": 17}):
        actual = getattr(fnx, name)(graph, **options)
        expected = getattr(nx, name)(reference, **options)
        assert list(actual.items()) == list(expected.items())


@pytest.mark.parametrize("edges", [False, True], ids=["nodes", "edges"])
def test_forests_validate_seed_and_backend_keywords(edges):
    graph = nx.path_graph(4)
    algorithm = fnx.edge_betweenness_centrality if edges else fnx.betweenness_centrality
    with pytest.raises(ValueError):
        algorithm(graph, seed=object())
    with pytest.raises(TypeError):
        algorithm(graph, unsupported_keyword=True)


@pytest.mark.parametrize("edges", [False, True], ids=["nodes", "edges"])
def test_foreign_forest_does_not_consume_unused_attribute_providers(edges):
    class Unreadable:
        def __float__(self):
            raise AssertionError("unweighted betweenness must not read weights")

    graph = nx.path_graph(7)
    nx.set_edge_attributes(graph, Unreadable(), "weight")
    name = "edge_betweenness_centrality" if edges else "betweenness_centrality"
    rng = random.Random(23)
    state = rng.getstate()
    actual = getattr(fnx, name)(graph, seed=rng)
    assert list(actual.items()) == list(getattr(nx, name)(graph).items())
    assert rng.getstate() == state


@pytest.mark.parametrize("edges", [False, True], ids=["nodes", "edges"])
def test_foreign_forest_preserves_assigned_neighbor_protocol(edges):
    graph = nx.path_graph(7)

    def unread_neighbors(node):
        raise AssertionError("Brandes reads adjacency, not an assigned neighbors provider")

    graph.neighbors = unread_neighbors
    name = "edge_betweenness_centrality" if edges else "betweenness_centrality"
    actual = getattr(fnx, name)(graph)
    expected = getattr(nx, name)(graph)
    assert list(actual.items()) == list(expected.items())
