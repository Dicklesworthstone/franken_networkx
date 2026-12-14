"""Similarity scores and weighted random walks through real backend dispatch."""

import warnings

import franken_networkx as fnx
import networkx as nx
import numpy as np
import pytest

from franken_networkx.backend import get_backend_info

ALGORITHMS = ("simrank_similarity", "panther_similarity", "panther_vector_similarity", "generate_random_paths")
ROUTES = ("direct", "native", "cold", "warm")
GRAPH_TYPES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")


def _graph(kind="Graph"):
    graph = getattr(nx, kind)()
    graph.add_nodes_from("abcde")
    edges = [("a", "b", 1.0), ("b", "c", 2.0), ("c", "d", 3.0),
             ("d", "e", 1.5), ("e", "a", 0.5), ("a", "c", 4.0)]
    graph.add_weighted_edges_from(edges)
    if graph.is_directed():
        graph.add_weighted_edges_from((v, u, w) for u, v, w in edges)
    if graph.is_multigraph():
        graph.add_edge("a", "b", weight=0.75)
    return graph


def _arguments(name):
    if name == "simrank_similarity":
        return {"tolerance": 1e-8}
    if name == "generate_random_paths":
        return {"sample_size": 7, "path_length": 4, "seed": 23, "source": "a"}
    arguments = {"source": "a", "k": 2, "path_length": 4, "eps": 0.2, "seed": 23}
    if name == "panther_vector_similarity":
        arguments["D"] = 3
    return arguments


def _warm(graph):
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _call(name, graph, route, arguments):
    if route == "direct":
        return getattr(fnx, name)(graph, **arguments)
    if route == "native":
        kind = ("Multi" if graph.is_multigraph() else "")
        kind += "DiGraph" if graph.is_directed() else "Graph"
        graph = getattr(fnx, kind)(graph)
    if route == "warm":
        _warm(graph)
    return getattr(nx, name)(graph, backend="franken_networkx", **arguments)


def _evaluate(name, result):
    return list(result) if name == "generate_random_paths" else result


def _assert_same(actual, expected):
    if isinstance(expected, dict):
        assert list(actual) == list(expected)
        for node in expected:
            _assert_same(actual[node], expected[node])
    elif isinstance(expected, list):
        assert actual == expected
    else:
        np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("name", ALGORITHMS)
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", GRAPH_TYPES)
def test_similarity_backend_scores_and_weighted_paths(name, route, kind):
    graph = _graph(kind)
    arguments = _arguments(name)
    expected = _evaluate(name, getattr(nx, name)(graph, backend="networkx", **arguments))
    actual = _evaluate(name, _call(name, graph, route, arguments))
    _assert_same(actual, expected)


@pytest.mark.parametrize("name", ALGORITHMS)
def test_similarity_backend_automatic_dispatch(name):
    assert name in get_backend_info()["functions"]
    graph = _graph()
    arguments = _arguments(name)
    expected = _evaluate(name, getattr(nx, name)(graph, backend="networkx", **arguments))
    with nx.config(backend_priority=["franken_networkx"], fallback_to_nx=False):
        actual = _evaluate(name, getattr(nx, name)(graph, **arguments))
    _assert_same(actual, expected)


@pytest.mark.parametrize("name", ALGORITHMS)
@pytest.mark.parametrize("kind", GRAPH_TYPES)
def test_similarity_backend_reads_weights_after_cached_conversion(name, kind):
    graph = _graph(kind)
    _warm(graph)
    for _, _, data in graph.edges(data=True):
        data["weight"] = 0.125 if data["weight"] > 2 else 17.0
    arguments = _arguments(name)
    expected = _evaluate(name, getattr(nx, name)(graph, backend="networkx", **arguments))
    actual = _evaluate(name, _call(name, graph, "cold", arguments))
    _assert_same(actual, expected)


@pytest.mark.parametrize("name", ALGORITHMS)
@pytest.mark.parametrize("kind", ("Graph", "DiGraph"))
def test_similarity_backend_reads_current_filtered_edges(name, kind):
    graph = _graph(kind)
    hidden = set()
    view = nx.subgraph_view(graph, filter_edge=lambda u, v: (u, v) not in hidden)
    _warm(view)
    hidden.update({("a", "c"), ("c", "a")})
    arguments = _arguments(name)
    expected = _evaluate(name, getattr(nx, name)(view, backend="networkx", **arguments))
    actual = _evaluate(name, _call(name, view, "cold", arguments))
    _assert_same(actual, expected)


@pytest.mark.parametrize("name", ALGORITHMS)
@pytest.mark.parametrize("route", ("direct", "cold", "warm"))
@pytest.mark.parametrize("error_type", (RuntimeError, nx.NetworkXNotImplemented))
def test_similarity_backend_preserves_graph_provider_exception(name, route, error_type):
    graph = _graph()
    if route == "warm":
        _warm(graph)
    error = error_type("original similarity graph reader")

    def edges(*args, **kwargs):
        raise error

    if name == "panther_similarity":
        graph.subgraph = edges
    else:
        graph.edges = edges
    arguments = _arguments(name)
    with pytest.raises(error_type) as oracle:
        _evaluate(name, getattr(nx, name)(graph, backend="networkx", **arguments))
    assert oracle.value is error
    with pytest.raises(error_type) as actual:
        _evaluate(name, _call(name, graph, "direct" if route == "direct" else "cold", arguments))
    assert actual.value is error


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("source,target", [(None, None), ("a", None), ("a", "c"), (None, "c")])
def test_simrank_backend_result_shapes(route, source, target):
    graph = _graph("DiGraph")
    arguments = {"source": source, "target": target}
    expected = nx.simrank_similarity(graph, backend="networkx", **arguments)
    _assert_same(_call("simrank_similarity", graph, route, arguments), expected)


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", ("Graph", "DiGraph"))
@pytest.mark.parametrize("weight", (float("nan"), float("inf"), float("-inf")))
def test_simrank_backend_nonfinite_iterates_do_not_report_convergence(route, kind, weight):
    graph = _graph(kind)
    graph["a"]["b"]["weight"] = weight
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with pytest.raises(nx.ExceededMaxIterations) as oracle:
            nx.simrank_similarity(graph, max_iterations=6, backend="networkx")
        with pytest.raises(nx.ExceededMaxIterations) as actual:
            _call("simrank_similarity", graph, route, {"max_iterations": 6})
    assert str(actual.value) == str(oracle.value)


@pytest.mark.parametrize("name", ALGORITHMS[1:])
@pytest.mark.parametrize("route", ROUTES)
def test_similarity_backend_validates_random_seed_at_call_time(name, route):
    graph = _graph()
    arguments = _arguments(name)
    arguments.update(seed="invalid seed", source="absent")
    with pytest.raises(ValueError) as oracle:
        getattr(nx, name)(graph, backend="networkx", **arguments)
    with pytest.raises(ValueError) as actual:
        _call(name, graph, route, arguments)
    assert str(actual.value) == str(oracle.value)


@pytest.mark.parametrize("route", ("direct", "cold", "warm"))
@pytest.mark.parametrize("seed_type", ("integer", "RandomState", "Generator"))
def test_random_path_backend_lazy_snapshot_and_shared_index_map(route, seed_type):
    def seed():
        if seed_type == "RandomState":
            return np.random.RandomState(23)
        if seed_type == "Generator":
            return np.random.default_rng(23)
        return 23

    expected_graph, actual_graph = _graph(), _graph()
    expected_index, actual_index = {}, {}
    expected = nx.generate_random_paths(
        expected_graph, 4, path_length=3, index_map=expected_index,
        seed=seed(), source="a", backend="networkx",
    )
    actual = _call("generate_random_paths", actual_graph, route, {
        "sample_size": 4, "path_length": 3, "index_map": actual_index,
        "seed": seed(), "source": "a",
    })
    assert expected_index == actual_index == {}
    for graph in (expected_graph, actual_graph):
        graph["a"]["b"]["weight"] = 100.0
        graph.add_edge("e", "b", weight=20.0)
    for _ in range(4):
        assert next(actual) == next(expected)
        assert actual_index == expected_index
    with pytest.raises(StopIteration):
        next(actual)
    with pytest.raises(StopIteration):
        next(expected)


@pytest.mark.parametrize("name", ALGORITHMS)
@pytest.mark.parametrize("route", ("cold", "warm"))
def test_similarity_backend_missing_source_error(name, route):
    graph = _graph()
    arguments = _arguments(name)
    arguments["source"] = "absent"
    with pytest.raises(nx.NodeNotFound) as oracle:
        _evaluate(name, getattr(nx, name)(graph, backend="networkx", **arguments))
    with pytest.raises(nx.NodeNotFound) as actual:
        _evaluate(name, _call(name, graph, route, arguments))
    assert str(actual.value) == str(oracle.value)


@pytest.mark.parametrize("route", ("direct", "cold", "warm"))
def test_panther_backend_uses_subgraph_copy_before_edge_snapshot(route):
    graph = _graph()
    if route == "warm":
        _warm(graph)

    def original_edges(*args, **kwargs):
        raise AssertionError("original edge reader must not replace the subgraph's reader")

    graph.edges = original_edges
    arguments = _arguments("panther_similarity")
    expected = nx.panther_similarity(graph, backend="networkx", **arguments)
    actual = _call("panther_similarity", graph, "direct" if route == "direct" else "cold", arguments)
    _assert_same(actual, expected)
