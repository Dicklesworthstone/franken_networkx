"""DAG queries and Bayesian graph transformations through real dispatch."""

import networkx as nx
import pytest

import franken_networkx as fnx


_BUILDERS = ("moral_graph", "junction_tree", "dag_to_branching")
_ITERATORS = ("colliders", "v_structures", "root_to_leaf_paths")
_FUNCTIONS = _BUILDERS + _ITERATORS + ("has_cycle",)
_ROUTES = ("direct", "cold", "warm", "native", "auto")


def _api(library, name):
    return getattr(library if name in _BUILDERS else library.dag, name)


def _graph(library, cls_name="DiGraph"):
    graph = getattr(library, cls_name)()
    graph.graph.update(name="causal network", history={"steps": [1, 2]})
    graph.add_nodes_from(
        (node, {"label": f"variable-{node}", "samples": [node]})
        for node in [5, 0, 4, 1, 3, 2, 6]
    )
    for index, (u, v) in enumerate(
        [(0, 2), (1, 2), (2, 3), (4, 3), (3, 5), (2, 5)]
    ):
        graph.add_edge(u, v, weight=index + 0.5, tags=[index])
    return graph


def _warm(graph):
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _call(name, graph, route):
    if route == "direct":
        return _api(fnx, name)(graph)
    if route == "native":
        return _api(nx, name)(graph)
    if route == "auto":
        with nx.config.backend_priority(
            algos=["franken_networkx"], generators=["franken_networkx"]
        ):
            return _api(nx, name)(graph)
    return _api(nx, name)(G=graph, backend="franken_networkx")


def _snapshot(graph):
    edge_options = {"keys": True} if graph.is_multigraph() else {}
    return (
        graph.is_directed(),
        graph.is_multigraph(),
        dict(graph.graph),
        [(node, dict(attrs)) for node, attrs in graph.nodes(data=True)],
        [(*edge[:-1], dict(edge[-1])) for edge in graph.edges(data=True, **edge_options)],
        [(node, list(graph[node])) for node in graph],
    )


def _assert_result(name, actual, expected):
    if name in _BUILDERS:
        cls = (
            fnx.DiGraph if expected.is_directed()
            else fnx.MultiGraph if expected.is_multigraph()
            else fnx.Graph
        )
        assert type(actual) is cls
        assert _snapshot(actual) == _snapshot(expected)
    elif name in _ITERATORS:
        assert list(actual) == list(expected)
    else:
        assert actual is expected


@pytest.mark.parametrize("name", _FUNCTIONS)
@pytest.mark.parametrize("route", _ROUTES)
def test_dag_backend_matches_ordered_outputs_and_native_graph_types(name, route):
    graph = _graph(fnx if route in ("direct", "native") else nx)
    if route == "warm":
        _warm(graph)
    expected = _api(nx, name)(_graph(nx), backend="networkx")
    _assert_result(name, _call(name, graph, route), expected)


@pytest.mark.parametrize("name", _FUNCTIONS)
def test_cached_dag_backend_reads_current_rows_and_attributes(name):
    graph, reference = _graph(nx), _graph(nx)
    _warm(graph)
    for candidate in (graph, reference):
        # Retained dictionaries do not invalidate NetworkX's backend cache.
        # Keep the two directed adjacency indexes aliased as a real edge is.
        attrs = {"weight": 17, "tags": ["new"]}
        candidate._succ[1][5] = attrs
        candidate._pred[5][1] = attrs
        candidate.graph["name"] = "updated network"
        candidate.nodes[2]["samples"].append(99)
    expected = _api(nx, name)(reference, backend="networkx")
    _assert_result(name, _call(name, graph, "warm"), expected)


@pytest.mark.parametrize("name", _FUNCTIONS)
def test_cached_dag_backend_reads_changed_filtered_view(name):
    source = _graph(nx)
    selected = set(source)
    graph = nx.subgraph_view(source, filter_node=selected.__contains__)
    _warm(graph)
    selected.remove(4)
    source.add_edge(0, 5)
    expected = _api(nx, name)(graph, backend="networkx")
    _assert_result(name, _call(name, graph, "warm"), expected)


@pytest.mark.parametrize("route", _ROUTES)
def test_moral_backend_preserves_parallel_edges_and_coparents(route):
    graphs = []
    for library in (nx, fnx if route in ("direct", "native") else nx):
        graph = _graph(library, "MultiDiGraph")
        graph.add_edge(0, 2, key="repeat", weight=23)
        graph.add_edge(0, 1, key="existing-parent-edge", weight=31)
        graphs.append(graph)
    reference, graph = graphs
    if route == "warm":
        _warm(graph)
    _assert_result(
        "moral_graph", _call("moral_graph", graph, route),
        nx.moral_graph(reference, backend="networkx"),
    )


@pytest.mark.parametrize("route", ("direct", "cold", "warm"))
def test_moral_conversion_keeps_deep_attribute_copy_semantics(route):
    graph = _graph(nx)
    if route == "warm":
        _warm(graph)
    result = _call("moral_graph", graph, route)
    assert type(result) is fnx.Graph
    result.graph["history"]["steps"].append(3)
    result.nodes[2]["samples"].append(100)
    result[0][2]["tags"].append("changed")
    assert graph.graph["history"] == {"steps": [1, 2]}
    assert graph.nodes[2]["samples"] == [2]
    assert graph[0][2]["tags"] == [0]


@pytest.mark.parametrize("route", _ROUTES)
def test_junction_backend_triangulates_undirected_cycles(route):
    graphs = []
    for library in (nx, fnx if route in ("direct", "native") else nx):
        graph = library.Graph()
        graph.add_nodes_from(range(5))
        graph.add_edges_from([(0, 1), (1, 2), (2, 3), (3, 0)])
        graphs.append(graph)
    reference, graph = graphs
    before = _snapshot(graph)
    if route == "warm":
        _warm(graph)
    result = _call("junction_tree", graph, route)
    _assert_result("junction_tree", result, nx.junction_tree(reference, backend="networkx"))
    assert {attrs["type"] for _, attrs in result.nodes(data=True)} == {"clique", "sepset"}
    assert _snapshot(graph) == before


@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_branching_preserves_source_path_bijection_without_copying_attributes(route):
    graph = _graph(fnx if route == "native" else nx)
    if route == "warm":
        _warm(graph)
    branching = _call("dag_to_branching", graph, route)
    expected_paths = list(nx.dag.root_to_leaf_paths(_graph(nx), backend="networkx"))
    actual_paths = [
        [branching.nodes[node]["source"] for node in path]
        for path in fnx.dag.root_to_leaf_paths(branching)
    ]
    assert actual_paths == expected_paths
    assert dict(branching.graph) == {}
    assert all(set(attrs) == {"source"} for _, attrs in branching.nodes(data=True))
    assert all(not attrs for _, _, attrs in branching.edges(data=True))


@pytest.mark.parametrize("name", _FUNCTIONS)
@pytest.mark.parametrize("route", ("cold", "native"))
def test_dag_backend_empty_graphs(name, route):
    graph = fnx.DiGraph() if route == "native" else nx.DiGraph()
    _assert_result(
        name, _call(name, graph, route),
        _api(nx, name)(nx.DiGraph(), backend="networkx"),
    )


_REJECTED_FAMILIES = (
    *((name, kind) for name in ("has_cycle", "colliders", "v_structures", "moral_graph", "dag_to_branching")
      for kind in ("Graph", "MultiGraph")),
    ("dag_to_branching", "MultiDiGraph"),
    ("junction_tree", "MultiGraph"),
    ("junction_tree", "MultiDiGraph"),
    ("root_to_leaf_paths", "Graph"),
    ("root_to_leaf_paths", "MultiGraph"),
)


@pytest.mark.parametrize(("name", "kind"), _REJECTED_FAMILIES)
@pytest.mark.parametrize("route", ("direct", "cold"))
def test_dag_backend_graph_family_errors_are_raised_at_call_time(name, kind, route):
    graph = _graph(fnx if route == "direct" else nx, kind)
    reference = _graph(nx, kind)
    with pytest.raises(Exception) as expected:
        _api(nx, name)(reference, backend="networkx")
    with pytest.raises(type(expected.value)) as actual:
        _call(name, graph, route)
    if name == "root_to_leaf_paths":
        # Undirected input is documented as undefined. Preserve the missing
        # degree-provider protocol and original object, rather than requiring
        # Python's native and Python-defined classes to print the same name.
        assert actual.value.name == expected.value.name == "in_degree"
        assert actual.value.obj is graph
        assert expected.value.obj is reference
    else:
        assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("kind", ("cycle", "selfloop"))
@pytest.mark.parametrize("route", ("direct", "cold", "warm", "native"))
def test_cycle_queries_and_branching_reject_real_cycles(kind, route):
    graph = _graph(fnx if route in ("direct", "native") else nx)
    edge = (5, 0) if kind == "cycle" else (2, 2)
    graph.add_edge(*edge)
    if route == "warm":
        _warm(graph)
    assert _call("has_cycle", graph, route) is True
    with pytest.raises(nx.HasACycle, match="dag_to_branching is only defined for acyclic graphs"):
        _call("dag_to_branching", graph, route)


@pytest.mark.parametrize("name", ("colliders", "v_structures", "moral_graph"))
@pytest.mark.parametrize("kind", ("cycle", "selfloop"))
def test_bayesian_structure_queries_allow_cycles_and_selfloops(name, kind):
    graph, reference = _graph(nx), _graph(nx)
    edge = (5, 0) if kind == "cycle" else (2, 2)
    graph.add_edge(*edge)
    reference.add_edge(*edge)
    _warm(graph)
    _assert_result(
        name, _call(name, graph, "warm"),
        _api(nx, name)(reference, backend="networkx"),
    )


@pytest.mark.parametrize("route", _ROUTES)
def test_root_to_leaf_selects_endpoints_at_call_and_traverses_paths_lazily(route):
    def run(library, backend_route):
        graph = library.DiGraph()
        graph.add_nodes_from(range(4))
        graph.add_edges_from([(0, 1), (1, 2)])
        if backend_route == "warm":
            _warm(graph)
        paths = (
            nx.dag.root_to_leaf_paths(graph, backend="networkx")
            if backend_route == "networkx"
            else _call("root_to_leaf_paths", graph, backend_route)
        )
        graph.add_edge(0, 2)
        graph.add_edge(2, 4)
        return list(paths)

    expected = run(nx, "networkx")
    actual = run(fnx if route in ("direct", "native") else nx, route)
    assert actual == expected == [[0, 1, 2], [0, 2], [3]]


@pytest.mark.parametrize("name", ("colliders", "v_structures"))
@pytest.mark.parametrize("route", ("cold", "warm", "auto"))
def test_collider_iterators_read_original_graph_after_dispatch(name, route):
    graph, reference = _graph(nx), _graph(nx)
    if route == "warm":
        _warm(graph)
    actual = _call(name, graph, route)
    expected = _api(nx, name)(reference, backend="networkx")
    graph.add_edge(1, 5)
    reference.add_edge(1, 5)
    assert next(actual) == next(expected)
    graph.remove_edge(4, 3)
    reference.remove_edge(4, 3)
    assert list(actual) == list(expected)


_ERROR_PROVIDERS = {
    "moral_graph": ("DiGraph", "to_undirected"),
    "junction_tree": ("Graph", "copy"),
    "dag_to_branching": ("DiGraph", "in_degree"),
    "has_cycle": ("DiGraph", "in_degree"),
    "root_to_leaf_paths": ("DiGraph", "in_degree"),
    "colliders": ("DiGraph", "predecessors"),
    "v_structures": ("DiGraph", "predecessors"),
}


@pytest.mark.parametrize("name", _FUNCTIONS)
@pytest.mark.parametrize("cached", (False, True))
@pytest.mark.parametrize("error_type", (LookupError, nx.NetworkXNotImplemented))
def test_dag_backend_preserves_provider_exception_identity_and_timing(name, cached, error_type):
    def run(backend):
        kind, provider_name = _ERROR_PROVIDERS[name]
        graph = _graph(nx, kind)
        if cached and backend == "franken_networkx":
            _warm(graph)
        calls = []
        error = error_type("causal graph provider")

        def provider(*args, **kwargs):
            calls.append((args, kwargs))
            raise error

        setattr(graph, provider_name, provider)
        if name in ("colliders", "v_structures"):
            result = _api(nx, name)(graph, backend=backend)
            assert calls == []
            with pytest.raises(error_type) as caught:
                next(result)
        else:
            with pytest.raises(error_type) as caught:
                _api(nx, name)(graph, backend=backend)
        assert caught.value is error
        return calls

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("route", ("direct", "cold", "warm"))
def test_moral_graph_additions_can_mutate_later_predecessor_rows(route):
    def run(backend_route):
        graph = nx.DiGraph()
        graph.add_nodes_from(range(5))
        graph.add_edges_from([(0, 3), (1, 3), (0, 4)])
        if backend_route == "warm":
            _warm(graph)
        to_undirected = graph.to_undirected
        calls = []

        def convert():
            result = to_undirected()
            add_edges = result.add_edges_from

            def add_row(edges):
                edges = list(edges)
                calls.append(edges)
                if len(calls) == 1:
                    graph.add_edge(2, 4)
                add_edges(edges)

            result.add_edges_from = add_row
            return result

        graph.to_undirected = convert
        result = (
            nx.moral_graph(graph, backend="networkx")
            if backend_route == "networkx"
            else _call("moral_graph", graph, backend_route)
        )
        return result, calls, graph.has_edge(2, 4)

    expected, expected_calls, expected_mutation = run("networkx")
    actual, actual_calls, actual_mutation = run(route)
    _assert_result("moral_graph", actual, expected)
    assert actual_calls == expected_calls
    assert actual_mutation is expected_mutation is True
    assert actual.has_edge(0, 2)


@pytest.mark.parametrize("route", ("direct", "cold", "warm"))
def test_junction_tree_uses_the_callers_copy_provider(route):
    def run(backend_route):
        graph = nx.cycle_graph(4)
        if backend_route == "warm":
            _warm(graph)
        copy_graph = graph.copy
        calls = []

        def copy(*args, **kwargs):
            calls.append((args, kwargs))
            graph.add_edge(0, 2)
            return copy_graph(*args, **kwargs)

        graph.copy = copy
        result = (
            nx.junction_tree(graph, backend="networkx")
            if backend_route == "networkx"
            else _call("junction_tree", graph, backend_route)
        )
        return result, calls, graph.has_edge(0, 2)

    expected, expected_calls, expected_mutation = run("networkx")
    actual, actual_calls, actual_mutation = run(route)
    _assert_result("junction_tree", actual, expected)
    assert actual_calls == expected_calls
    assert actual_mutation is expected_mutation is True
