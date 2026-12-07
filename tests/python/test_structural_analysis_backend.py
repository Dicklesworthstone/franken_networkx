"""Eulerization, chordal analysis and WL hashes through real backend dispatch."""

import warnings

import networkx as nx
import pytest

import franken_networkx as fnx
from franken_networkx import backend as fnx_backend


_HASH_FUNCTIONS = (
    "weisfeiler_lehman_graph_hash", "weisfeiler_lehman_subgraph_hashes",
)
_NEW_FUNCTIONS = ("eulerize", "is_chordal", "complete_to_chordal_graph") + _HASH_FUNCTIONS


def _graph(library, cls_name="Graph", shape="cycle"):
    graph = getattr(library, cls_name)()
    edges = {
        "empty": [],
        "singleton": [],
        "path": [(0, 1), (1, 2), (2, 3)],
        "cycle": [(0, 1), (1, 2), (2, 3), (3, 0)],
        "complete": [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)],
        "disconnected": [(0, 1), (2, 3)],
    }[shape]
    nodes = [] if shape == "empty" else [0] if shape == "singleton" else range(4)
    graph.graph.update(name="input", payload=["graph"])
    for node in nodes:
        graph.add_nodes_from([(node, {"color": str(node % 2), "payload": [node], 0: str(node)})])
    for index, (u, v) in enumerate(edges):
        attrs = {"label": str(index % 2), "payload": [index], 1: str(index)}
        record = (u, v, ("edge", index), attrs) if graph.is_multigraph() else (u, v, attrs)
        graph.add_edges_from([record])
    if graph.is_multigraph() and edges:
        graph.add_edge(*edges[0], key="parallel", label="extra", payload=["parallel"])
    return graph


def _snapshot(graph):
    edges = (
        [(u, v, key, dict(data)) for u, v, key, data in graph.edges(keys=True, data=True)]
        if graph.is_multigraph()
        else [(u, v, dict(data)) for u, v, data in graph.edges(data=True)]
    )
    return (
        graph.is_directed(), graph.is_multigraph(), dict(graph.graph),
        [(node, dict(data)) for node, data in graph.nodes(data=True)], edges,
        [(node, list(neighbors)) for node, neighbors in graph.adjacency()],
    )


def _warm(graph):
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _update_attributes(graph):
    graph.graph["new metadata"] = ["after conversion"]
    for node in graph:
        graph.nodes[node]["color"] = "updated-" + str(node)
        graph.nodes[node][0] = "updated-zero-" + str(node)
        graph.nodes[node]["new data"] = [node]
    for index, (_, _, attrs) in enumerate(graph.edges(data=True)):
        attrs["label"] = "updated-" + str(index)
        attrs[1] = "updated-one-" + str(index)
        attrs["new data"] = [index]


def _inputs(cls_name, shape, route):
    expected = _graph(nx, cls_name, shape)
    actual = _graph(fnx if route == "native" else nx, cls_name, shape)
    if route == "warm":
        _warm(actual)
        _update_attributes(expected)
        _update_attributes(actual)
    return expected, actual


def _call(name, graph, route, **kwargs):
    if route == "native":
        return getattr(nx, name)(graph, **kwargs)
    return getattr(nx, name)(G=graph, backend="franken_networkx", **kwargs)


@pytest.mark.parametrize("cls_name", ("Graph", "MultiGraph"))
@pytest.mark.parametrize("shape", ("path", "cycle", "singleton"))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_eulerize_backend_preserves_metadata_keys_and_input(cls_name, shape, route):
    reference, graph = _inputs(cls_name, shape, route)
    expected = nx.eulerize(reference, backend="networkx")
    before = _snapshot(graph)
    actual = _call("eulerize", graph, route)
    assert isinstance(actual, fnx.MultiGraph)
    assert _snapshot(actual) == _snapshot(expected)
    assert _snapshot(graph) == before
    assert actual.graph["payload"] is graph.graph["payload"]
    assert actual.nodes[0]["payload"] is graph.nodes[0]["payload"]
    assert nx.is_eulerian(actual)


@pytest.mark.parametrize("shape", ("path", "cycle", "complete", "empty"))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_chordal_completion_backend_preserves_tuple_and_supports_followup_queries(shape, route):
    reference, graph = _inputs("Graph", shape, route)
    expected_graph, expected_order = nx.complete_to_chordal_graph(reference, backend="networkx")
    before = _snapshot(graph)
    result = _call("complete_to_chordal_graph", graph, route)
    assert isinstance(result, tuple)
    actual_graph, actual_order = result
    assert isinstance(actual_graph, fnx.Graph)
    assert _snapshot(actual_graph) == _snapshot(expected_graph)
    assert actual_order == expected_order
    assert _snapshot(graph) == before
    assert actual_graph.graph["payload"] is graph.graph["payload"]
    assert nx.is_chordal(actual_graph)
    assert nx.chordal_graph_treewidth(actual_graph) == nx.chordal_graph_treewidth(expected_graph)
    assert set(nx.chordal_graph_cliques(actual_graph)) == set(nx.chordal_graph_cliques(expected_graph))
    converted_graph, converted_order = fnx_backend.backend_interface.convert_to_nx(
        result, name="complete_to_chordal_graph"
    )
    assert isinstance(converted_graph, nx.Graph)
    assert _snapshot(converted_graph) == _snapshot(expected_graph)
    assert converted_order == expected_order


@pytest.mark.parametrize("result_library", (nx, fnx), ids=("foreign-result", "native-result"))
def test_chordal_completion_backend_retains_ordering_and_native_result_identity(result_library, monkeypatch):
    graph = nx.Graph([(0, 1)])
    completed = result_library.Graph([(0, 1)])
    completed.graph["payload"] = ["retained"]
    ordering = {0: 2, 1: 1}

    def complete(source):
        assert source is graph
        return completed, ordering

    monkeypatch.setattr(fnx, "complete_to_chordal_graph", complete)
    actual_graph, actual_order = nx.complete_to_chordal_graph(graph, backend="franken_networkx")
    assert actual_order is ordering
    assert isinstance(actual_graph, fnx.Graph)
    assert actual_graph.graph["payload"] is completed.graph["payload"]
    if result_library is fnx:
        assert actual_graph is completed


@pytest.mark.parametrize("shape", ("path", "cycle", "complete", "empty"))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_is_chordal_backend_matches_networkx(shape, route):
    reference, graph = _inputs("Graph", shape, route)
    assert _call("is_chordal", graph, route) == nx.is_chordal(reference, backend="networkx")


def _hash_with_warnings(name, graph, **kwargs):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        warnings.filterwarnings("ignore", message="Note: conversions to backend graphs")
        result = getattr(nx, name)(graph, **kwargs)
    return result, [(type(item.message), str(item.message)) for item in caught]


@pytest.mark.parametrize("name", _HASH_FUNCTIONS)
@pytest.mark.parametrize("cls_name", ("Graph", "DiGraph"))
@pytest.mark.parametrize("options", (
    {"iterations": 1},
    {"iterations": 3, "digest_size": 8},
    {"iterations": 2, "node_attr": "color"},
    {"iterations": 2, "edge_attr": "label"},
    {"iterations": 3, "node_attr": "color", "edge_attr": "label"},
    {"iterations": 2, "node_attr": 0, "edge_attr": 1},
))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_wl_hash_backend_preserves_attributes_parameters_and_warnings(name, cls_name, options, route):
    reference, graph = _inputs(cls_name, "cycle", route)
    kwargs = dict(options)
    if name == "weisfeiler_lehman_subgraph_hashes":
        kwargs["include_initial_labels"] = True
    expected = _hash_with_warnings(name, reference, backend="networkx", **kwargs)
    before = _snapshot(graph)
    dispatch = {} if route == "native" else {"backend": "franken_networkx"}
    actual = _hash_with_warnings(name, graph, **dispatch, **kwargs)
    assert actual == expected
    assert _snapshot(graph) == before


@pytest.mark.parametrize("name", _NEW_FUNCTIONS)
def test_structural_queries_observe_changed_view_filters_after_cached_conversion(name):
    source = _graph(nx)
    selected = set(source)
    graph = nx.subgraph_view(source, filter_node=selected.__contains__)
    _warm(graph)
    selected.remove(3)
    expected = getattr(nx, name)(graph, backend="networkx")
    actual = getattr(nx, name)(graph, backend="franken_networkx")
    if name == "eulerize":
        assert _snapshot(actual) == _snapshot(expected)
    elif name == "complete_to_chordal_graph":
        assert _snapshot(actual[0]) == _snapshot(expected[0])
        assert actual[1] == expected[1]
    else:
        assert actual == expected


_ERROR_CASES = (
    ("eulerize", "DiGraph", "cycle", {}),
    ("eulerize", "Graph", "empty", {}),
    ("eulerize", "Graph", "disconnected", {}),
    ("is_chordal", "DiGraph", "cycle", {}),
    ("is_chordal", "MultiGraph", "cycle", {}),
    ("complete_to_chordal_graph", "DiGraph", "cycle", {}),
    ("complete_to_chordal_graph", "MultiGraph", "cycle", {}),
    *[(name, "MultiGraph", "cycle", {}) for name in _HASH_FUNCTIONS],
    *[(name, "Graph", "cycle", {"iterations": 0}) for name in _HASH_FUNCTIONS],
    *[(name, "Graph", "cycle", {"digest_size": 0}) for name in _HASH_FUNCTIONS],
    *[(name, "Graph", "cycle", {"node_attr": "absent"}) for name in _HASH_FUNCTIONS],
    *[(name, "Graph", "cycle", {"edge_attr": "absent"}) for name in _HASH_FUNCTIONS],
)


@pytest.mark.parametrize("name,cls_name,shape,kwargs", _ERROR_CASES)
@pytest.mark.parametrize("library", (nx, fnx), ids=("networkx-input", "native-input"))
def test_structural_backend_domain_errors_match_networkx(name, cls_name, shape, kwargs, library):
    reference = _graph(nx, cls_name, shape)
    with pytest.raises(Exception) as expected:
        getattr(nx, name)(reference, backend="networkx", **kwargs)
    graph = _graph(library, cls_name, shape)
    with pytest.raises(type(expected.value)) as actual:
        getattr(nx, name)(graph, backend="franken_networkx", **kwargs)
    assert str(actual.value) == str(expected.value)


def test_structural_backend_metadata_advertises_all_five_routes():
    from fnx_backend_info import get_backend_info

    metadata = get_backend_info()["functions"]
    for name in _NEW_FUNCTIONS:
        assert name in metadata
        assert name in fnx_backend.get_backend_info()["functions"]
