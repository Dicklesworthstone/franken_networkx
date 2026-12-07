"""Bipartite analysis through NetworkX's real backend dispatcher."""

import networkx as nx
import pytest

import franken_networkx as fnx
from franken_networkx import backend as fnx_backend


_ALL_CLASSES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
_UNDIRECTED = ("Graph", "MultiGraph")
_ROUTES = {
    "color": "color",
    "sets": "sets",
    "degrees": "degrees",
    "is_bipartite_node_set": "is_bipartite_node_set",
    "degree_centrality": "bipartite_degree_centrality",
    "betweenness_centrality": "bipartite_betweenness_centrality",
    "closeness_centrality": "bipartite_closeness_centrality",
    "latapy_clustering": "latapy_clustering",
    "average_clustering": "bipartite_average_clustering",
    "robins_alexander_clustering": "robins_alexander_clustering",
    "node_redundancy": "node_redundancy",
    "min_edge_cover": "bipartite_min_edge_cover",
}
_CASES = tuple(
    (name, options, cls_name)
    for name, options, classes in (
        ("color", {}, _ALL_CLASSES),
        ("sets", {}, _ALL_CLASSES),
        ("sets", {"top_nodes": (0, 1)}, _ALL_CLASSES),
        ("is_bipartite_node_set", {"nodes": (0, 1)}, _UNDIRECTED),
        ("degrees", {"nodes": (0, 1)}, _ALL_CLASSES),
        ("degrees", {"nodes": (0, 1), "weight": "weight"}, _ALL_CLASSES),
        ("degree_centrality", {"nodes": (0, 1)}, _ALL_CLASSES),
        ("betweenness_centrality", {"nodes": (0, 1)}, _ALL_CLASSES),
        ("closeness_centrality", {"nodes": (0, 1)}, _ALL_CLASSES),
        ("closeness_centrality", {"nodes": (0, 1), "normalized": False}, _ALL_CLASSES),
        ("clustering", {"mode": "dot"}, _ALL_CLASSES),
        ("latapy_clustering", {"nodes": (0, 1), "mode": "min"}, _ALL_CLASSES),
        ("average_clustering", {"nodes": (0, 1), "mode": "max"}, _ALL_CLASSES),
        ("robins_alexander_clustering", {}, _ALL_CLASSES),
        ("node_redundancy", {}, _ALL_CLASSES),
        ("min_edge_cover", {}, ("Graph",)),
    )
    for cls_name in classes
)


def _graph(library, cls_name="Graph"):
    graph = getattr(library, cls_name)()
    graph.graph["payload"] = ["original graph"]
    graph.add_nodes_from((node, {"payload": [node]}) for node in (0, 1, "a", "b", "c"))
    for index, (u, v) in enumerate((u, v) for u in (0, 1) for v in ("a", "b", "c")):
        attrs = {"weight": index + 2, "payload": [index]}
        if graph.is_multigraph():
            graph.add_edges_from([(u, v, ("original", index), attrs)])
        else:
            graph.add_edges_from([(u, v, attrs)])
        if graph.is_directed():
            if graph.is_multigraph():
                graph.add_edges_from([(v, u, ("reverse", index), attrs)])
            else:
                graph.add_edges_from([(v, u, attrs)])
    if graph.is_multigraph():
        graph.add_edge(0, "a", key="parallel", weight=11)
    return graph


def _snapshot(graph):
    edges = list(graph.edges(keys=True, data=True)) if graph.is_multigraph() else list(graph.edges(data=True))
    return (
        dict(graph.graph),
        [(node, dict(attrs)) for node, attrs in graph.nodes(data=True)],
        [(*edge[:-1], dict(edge[-1])) for edge in edges],
    )


def _warm(graph):
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _inputs(cls_name, route):
    expected = _graph(nx, cls_name)
    actual = _graph(fnx if route == "native" else nx, cls_name)
    if route == "warm":
        _warm(actual)
        for graph in (expected, actual):
            graph.graph["after conversion"] = ["metadata"]
            for _, _, attrs in graph.edges(data=True):
                attrs["weight"] += 19
    return expected, actual


def _call(name, graph, route, **kwargs):
    if route == "native":
        return getattr(nx.bipartite, name)(graph, **kwargs)
    graph_parameter = "B" if name == "degrees" else "G"
    return getattr(nx.bipartite, name)(
        **{graph_parameter: graph}, backend="franken_networkx", **kwargs
    )


def _report(name, result):
    if name == "degrees":
        return tuple(list(view) for view in result)
    if isinstance(result, dict):
        return list(result.items())
    return result


@pytest.mark.parametrize("name,options,cls_name", _CASES)
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_bipartite_analysis_matches_networkx_through_backend(name, options, cls_name, route):
    reference, graph = _inputs(cls_name, route)
    expected = getattr(nx.bipartite, name)(reference, backend="networkx", **options)
    before = _snapshot(graph)
    actual = _call(name, graph, route, **options)
    assert _report(name, actual) == _report(name, expected)
    assert _snapshot(graph) == before


@pytest.mark.parametrize("cls_name", _ALL_CLASSES)
@pytest.mark.parametrize("weight", (None, "weight"))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_bipartite_degree_views_stay_live_after_mutations(cls_name, weight, route):
    reference, graph = _inputs(cls_name, route)
    expected = nx.bipartite.degrees(reference, (0, 1), weight=weight, backend="networkx")
    actual = _call("degrees", graph, route, nodes=(0, 1), weight=weight)
    assert isinstance(actual, tuple)
    assert _report("degrees", actual) == _report("degrees", expected)
    for owner in (reference, graph):
        if owner.is_multigraph():
            owner.remove_edge(0, "a", key=("original", 0))
            owner.add_edge(0, "b", key="new-parallel", weight=23)
            for attrs in owner[1]["b"].values():
                attrs["weight"] = 29
        else:
            owner.remove_edge(0, "a")
            owner[1]["b"]["weight"] = 29
        owner.add_edge(0, "added-after-report", weight=31)
    assert _report("degrees", actual) == _report("degrees", expected)
    # The two partitions were selected when the reports were requested. The
    # new node affects existing degrees without joining either selected view.
    assert all(node != "added-after-report" for view in actual for node, _ in view)


@pytest.mark.parametrize("name,options", (
    ("color", {}),
    ("sets", {}),
    ("degrees", {"nodes": (0, 1), "weight": "weight"}),
    ("is_bipartite_node_set", {"nodes": (0, 1)}),
    ("degree_centrality", {"nodes": (0, 1)}),
    ("betweenness_centrality", {"nodes": (0, 1)}),
    ("closeness_centrality", {"nodes": (0, 1)}),
    ("latapy_clustering", {}),
    ("average_clustering", {}),
    ("robins_alexander_clustering", {}),
    ("node_redundancy", {}),
    ("min_edge_cover", {}),
))
def test_bipartite_analysis_observes_changed_view_filters_after_conversion(name, options):
    source = _graph(nx)
    selected = set(source)
    graph = nx.subgraph_view(source, filter_node=selected.__contains__)
    _warm(graph)
    selected.remove("c")
    expected = getattr(nx.bipartite, name)(graph, backend="networkx", **options)
    actual = _call(name, graph, "warm", **options)
    assert _report(name, actual) == _report(name, expected)


@pytest.mark.parametrize("route", ("cold", "warm", "native"))
@pytest.mark.parametrize("positional", (False, True))
@pytest.mark.parametrize("error_type", (None, LookupError, nx.NetworkXNotImplemented))
def test_bipartite_edge_cover_calls_matching_on_original_graph(route, positional, error_type):
    graph = _graph(fnx if route == "native" else nx)
    if route == "warm":
        _warm(graph)
    observed = []

    def matching(owner):
        assert owner is graph
        observed.append(owner.graph["payload"])
        owner.nodes[0]["callback"] = ["node mutation"]
        owner[0]["a"]["weight"] = 43
        if route != "native":
            # A nested call can populate the shared conversion cache. Both
            # successful and failing callbacks must discard that snapshot.
            _warm(owner)
        if error_type is not None:
            raise error_type("matching callback failed")
        return {0: "a", "a": 0, 1: "b", "b": 1}

    def invoke():
        kwargs = {} if route == "native" else {"backend": "franken_networkx"}
        if positional:
            return nx.bipartite.min_edge_cover(graph, matching, **kwargs)
        return nx.bipartite.min_edge_cover(graph, matching_algorithm=matching, **kwargs)

    if error_type is None:
        result = invoke()
        assert result == {(0, "a"), ("a", 0), (1, "b"), ("b", 1), (0, "c"), ("c", 0)}
    else:
        with pytest.raises(error_type, match="matching callback failed"):
            invoke()
    assert observed == [graph.graph["payload"]]
    assert graph.nodes[0]["callback"] == ["node mutation"]
    assert graph[0]["a"]["weight"] == 43
    if route != "native":
        assert not graph.__networkx_cache__.get("backends")


_ERROR_CASES = (
    ("color", "Graph", "odd-cycle", {}),
    ("sets", "Graph", "disconnected", {}),
    ("sets", "Graph", "empty", {}),
    ("is_bipartite_node_set", "Graph", "ordinary", {"nodes": (0, 0)}),
    ("is_bipartite_node_set", "DiGraph", "ordinary", {"nodes": (0, 1)}),
    ("degree_centrality", "Graph", "ordinary", {"nodes": ()}),
    ("betweenness_centrality", "Graph", "ordinary", {"nodes": ()}),
    ("closeness_centrality", "Graph", "ordinary", {"nodes": ("absent",)}),
    ("latapy_clustering", "Graph", "odd-cycle", {}),
    ("average_clustering", "Graph", "odd-cycle", {}),
    ("latapy_clustering", "Graph", "ordinary", {"mode": "invalid"}),
    ("latapy_clustering", "Graph", "odd-cycle", {"mode": "invalid"}),
    ("node_redundancy", "Graph", "path", {}),
    ("node_redundancy", "Graph", "ordinary", {"nodes": ("absent",)}),
    ("min_edge_cover", "DiGraph", "ordinary", {}),
    ("min_edge_cover", "MultiGraph", "ordinary", {}),
    ("min_edge_cover", "Graph", "isolated", {}),
)


def _error_graph(library, cls_name, shape):
    if shape == "ordinary":
        return _graph(library, cls_name)
    graph = getattr(library, cls_name)()
    if shape == "odd-cycle":
        graph.add_edges_from([(0, 1), (1, 2), (2, 0)])
    elif shape == "disconnected":
        graph.add_edges_from([(0, 1), (2, 3)])
    elif shape == "path":
        graph.add_edges_from([(0, 1), (1, 2)])
    elif shape == "isolated":
        graph.add_node(0)
    return graph


@pytest.mark.parametrize("name,cls_name,shape,options", _ERROR_CASES)
@pytest.mark.parametrize("library", (nx, fnx), ids=("networkx-input", "native-input"))
def test_bipartite_backend_domain_errors_match_networkx(name, cls_name, shape, options, library):
    reference = _error_graph(nx, cls_name, shape)
    with pytest.raises(Exception) as expected:
        getattr(nx.bipartite, name)(reference, backend="networkx", **options)
    graph = _error_graph(library, cls_name, shape)
    with pytest.raises(type(expected.value)) as actual:
        getattr(nx.bipartite, name)(graph, backend="franken_networkx", **options)
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("name,options", (
    ("color", {}),
    ("sets", {"top_nodes": ()}),
    ("degrees", {"nodes": ()}),
    ("latapy_clustering", {}),
    ("robins_alexander_clustering", {}),
    ("node_redundancy", {}),
    ("min_edge_cover", {}),
))
@pytest.mark.parametrize("library", (nx, fnx), ids=("networkx-input", "native-input"))
def test_bipartite_backend_empty_graph_results_match_networkx(name, options, library):
    expected = getattr(nx.bipartite, name)(nx.Graph(), backend="networkx", **options)
    actual = getattr(nx.bipartite, name)(library.Graph(), backend="franken_networkx", **options)
    assert _report(name, actual) == _report(name, expected)


def test_bipartite_backend_metadata_uses_canonical_names_and_owned_functions():
    from fnx_backend_info import get_backend_info

    metadata = get_backend_info()["functions"]
    for api_name, dispatch_name in _ROUTES.items():
        assert dispatch_name in metadata
        assert dispatch_name in fnx_backend.get_backend_info()["functions"]
        assert fnx_backend._SUPPORTED_ALGORITHMS[dispatch_name] is getattr(fnx.bipartite, api_name)
    graph = fnx.Graph([(0, "a")])
    assert fnx_backend.backend_interface.bipartite_sets(graph) == nx.bipartite.sets(graph)
