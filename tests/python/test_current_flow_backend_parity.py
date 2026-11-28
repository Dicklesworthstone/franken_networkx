"""Current-flow centralities must be usable through NetworkX backend dispatch."""

from __future__ import annotations

import functools
import pickle

import networkx as nx
import pytest

import franken_networkx as fnx


pytest.importorskip("scipy")

CURRENT_FLOW_ALGORITHMS = [
    "current_flow_betweenness_centrality",
    "edge_current_flow_betweenness_centrality",
    "current_flow_closeness_centrality",
    "approximate_current_flow_betweenness_centrality",
    "current_flow_betweenness_centrality_subset",
    "edge_current_flow_betweenness_centrality_subset",
]


def _graph(owner, graph_type):
    graph = getattr(owner, graph_type)()
    graph.add_nodes_from([4, 0, 3, 1, 2])
    for u, v, value in [
        (0, 1, 2), (1, 2, 3), (2, 3, 5), (3, 4, 7),
        (4, 0, 11), (0, 2, 13),
    ]:
        graph.add_edge(u, v, conductance=value)
    if graph.is_multigraph():
        graph.add_edge(0, 1, conductance=17)
    return graph


def _options(name, weight, solver="lu"):
    options = {"weight": weight, "solver": solver}
    if name.endswith("_subset"):
        options.update(sources=[0, 2], targets=[1, 3])
    if name == "approximate_current_flow_betweenness_centrality":
        options.update(seed=7, epsilon=0.75)
    return options


def _assert_scores(actual, expected):
    assert list(actual) == list(expected)
    assert actual == pytest.approx(expected, rel=1e-6, abs=1e-8)


def _warm_conversion(graph, weight):
    nx.to_numpy_array(graph, weight=weight, backend="franken_networkx")
    cache = graph.__networkx_cache__["backends"]["franken_networkx"]
    assert cache
    assert any(isinstance(value, (fnx.Graph, fnx.MultiGraph)) for value in cache.values())
    return cache


@pytest.mark.parametrize("name", CURRENT_FLOW_ALGORITHMS)
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("weight", [None, "conductance"])
@pytest.mark.parametrize("provenance", ["networkx", "native", "restored", "cached"])
def test_current_flow_backend_scores_match_networkx(
    name, graph_type, weight, provenance
):
    expected_graph = _graph(nx, graph_type)
    graph = _graph(nx if provenance in ("networkx", "cached") else fnx, graph_type)
    if provenance == "restored":
        graph = pickle.loads(pickle.dumps(graph))
    if provenance == "cached":
        _warm_conversion(graph, weight)
    options = _options(name, weight)
    expected = getattr(nx, name)(expected_graph, backend="networkx", **options)
    actual = getattr(nx, name)(graph, backend="franken_networkx", **options)
    _assert_scores(actual, expected)


@pytest.mark.parametrize("name", CURRENT_FLOW_ALGORITHMS)
@pytest.mark.parametrize("solver", ["full", "lu", "cg"])
def test_current_flow_backend_preserves_solver_selection(name, solver):
    graph = _graph(nx, "Graph")
    options = _options(name, "conductance", solver=solver)
    expected = getattr(nx, name)(graph, backend="networkx", **options)
    actual = getattr(nx, name)(graph, backend="franken_networkx", **options)
    _assert_scores(actual, expected)


@pytest.mark.parametrize("name", CURRENT_FLOW_ALGORITHMS)
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
def test_current_flow_backend_observes_held_weights_after_cached_conversion(
    name, graph_type
):
    graph = _graph(nx, graph_type)
    cache = _warm_conversion(graph, "conductance")
    attrs = graph[0][1]
    if graph.is_multigraph():
        attrs = attrs[0]
    attrs["conductance"] = 101
    # A direct dictionary write leaves NetworkX's cached conversion stale.
    assert graph.__networkx_cache__["backends"]["franken_networkx"] is cache
    options = _options(name, "conductance")
    expected = getattr(nx, name)(graph, backend="networkx", **options)
    actual = getattr(nx, name)(graph, backend="franken_networkx", **options)
    _assert_scores(actual, expected)


@pytest.mark.parametrize("name", CURRENT_FLOW_ALGORITHMS)
def test_current_flow_backend_observes_live_filter_after_cached_conversion(name):
    root = _graph(nx, "Graph")
    visible = {"chord": True}
    graph = nx.subgraph_view(
        root,
        filter_edge=lambda u, v: visible["chord"] or {u, v} != {0, 2},
    )
    cache = _warm_conversion(graph, "conductance")
    visible["chord"] = False
    assert graph.__networkx_cache__["backends"]["franken_networkx"] is cache
    options = _options(name, "conductance")
    expected = getattr(nx, name)(graph, backend="networkx", **options)
    actual = getattr(nx, name)(graph, backend="franken_networkx", **options)
    _assert_scores(actual, expected)


@pytest.mark.parametrize("name", CURRENT_FLOW_ALGORITHMS)
@pytest.mark.parametrize("failure", ["directed", "disconnected"])
def test_current_flow_backend_preserves_graph_errors(name, failure):
    graph = nx.DiGraph() if failure == "directed" else nx.Graph()
    graph.add_edges_from([(0, 1), (2, 3)])
    options = _options(name, None)
    with pytest.raises(nx.NetworkXException) as expected:
        getattr(nx, name)(graph, backend="networkx", **options)
    with pytest.raises(type(expected.value)) as actual:
        getattr(nx, name)(graph, backend="franken_networkx", **options)
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("name", CURRENT_FLOW_ALGORITHMS)
def test_current_flow_automatic_backend_priority_calls_owned_entrypoint(name, monkeypatch):
    graph = _graph(nx, "Graph")
    options = _options(name, "conductance")
    expected = getattr(nx, name)(graph, backend="networkx", **options)
    implementation = fnx.backend._SUPPORTED_ALGORITHMS[name]
    calls = []

    @functools.wraps(implementation)
    def record_original_graph(*args, **kwargs):
        calls.append(args[0] if args else kwargs["G"])
        return implementation(*args, **kwargs)

    monkeypatch.setitem(fnx.backend._SUPPORTED_ALGORITHMS, name, record_original_graph)
    with nx.config.backend_priority(algos=["franken_networkx"]):
        actual = getattr(nx, name)(graph, **options)
    _assert_scores(actual, expected)
    assert calls == [graph]
