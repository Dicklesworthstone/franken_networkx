"""Directed walk and community matrices through real backend dispatch."""

import networkx as nx
import numpy as np
import pytest

import franken_networkx as fnx


_DIRECTED_LAPLACIANS = (
    "directed_laplacian_matrix",
    "directed_combinatorial_laplacian_matrix",
)
_MODULARITY_MATRICES = ("modularity_matrix", "directed_modularity_matrix")
_MATRICES = _DIRECTED_LAPLACIANS + _MODULARITY_MATRICES + ("bethe_hessian_matrix",)
_DIRECTED = frozenset(_DIRECTED_LAPLACIANS + ("directed_modularity_matrix",))


def _graph(library, name, cls_name=None):
    cls_name = cls_name or ("DiGraph" if name in _DIRECTED else "Graph")
    graph = getattr(library, cls_name)()
    graph.add_nodes_from([3, 0, 4, 1, 2])
    for index, (u, v) in enumerate(
        [(3, 0), (0, 4), (4, 1), (1, 2), (2, 3), (0, 1), (1, 1)]
    ):
        graph.add_edges_from([
            (u, v, {"weight": 1.0 + index / 4, "cost": 2.0 + index, None: 3 + index})
        ])
    return graph


def _options(name):
    if name in _DIRECTED_LAPLACIANS:
        return {"walk_type": "pagerank", "weight": "weight", "alpha": 0.8}
    if name == "bethe_hessian_matrix":
        return {"r": 1.25}
    return {"weight": "weight"}


def _warm(graph):
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _call(name, graph, route, **kwargs):
    if route == "direct":
        return getattr(fnx, name)(graph, **kwargs)
    if route == "native":
        return getattr(nx, name)(graph, **kwargs)
    if route == "auto":
        with nx.config.backend_priority(algos=["franken_networkx"]):
            return getattr(nx, name)(graph, **kwargs)
    return getattr(nx, name)(G=graph, backend="franken_networkx", **kwargs)


def _assert_matrix(actual, expected):
    assert type(actual) is type(expected)
    assert actual.dtype == expected.dtype
    if hasattr(expected, "format"):
        assert actual.format == expected.format == "csr"
        actual, expected = actual.toarray(), expected.toarray()
    np.testing.assert_allclose(actual, expected, rtol=1e-11, atol=1e-12)


@pytest.mark.parametrize("name", _MATRICES)
@pytest.mark.parametrize("route", ("cold", "warm", "native", "auto"))
@pytest.mark.parametrize("reordered", (False, True))
def test_matrix_backend_reads_current_weights_and_node_order(name, route, reordered):
    graph = _graph(fnx if route == "native" else nx, name)
    reference = _graph(nx, name)
    if route == "warm":
        _warm(graph)
    # A retained attribute dictionary bypasses NetworkX's conversion-cache
    # invalidation. The matrix must read the caller's current value.
    graph[0][4]["weight"] = reference[0][4]["weight"] = 17.25
    kwargs = _options(name)
    if reordered:
        kwargs["nodelist"] = [2, 1, 4, 0, 3]
    expected = getattr(nx, name)(reference, backend="networkx", **kwargs)
    actual = _call(name, graph, route, **kwargs)
    _assert_matrix(actual, expected)


@pytest.mark.parametrize("name", _DIRECTED_LAPLACIANS)
@pytest.mark.parametrize("walk_type", (None, "random", "lazy", "pagerank"))
def test_directed_matrix_backend_selects_each_supported_walk(name, walk_type):
    graph = _graph(nx, name)
    _warm(graph)
    kwargs = {"walk_type": walk_type, "weight": "cost"}
    expected = getattr(nx, name)(graph, backend="networkx", **kwargs)
    _assert_matrix(_call(name, graph, "warm", **kwargs), expected)


@pytest.mark.parametrize("name", _MODULARITY_MATRICES + ("bethe_hessian_matrix",))
@pytest.mark.parametrize("kind", ("complex", "longdouble", "integer"))
@pytest.mark.parametrize("route", ("direct", "cold", "native"))
def test_matrix_numeric_domains_are_preserved(name, kind, route):
    graph = _graph(fnx if route in ("direct", "native") else nx, name)
    reference = _graph(nx, name)
    values = {
        "complex": (1 + 2j, 3 - 0.25j, 2 + 1j),
        "longdouble": (
            np.longdouble("1.0000000000000000001"),
            np.longdouble("2.0000000000000000002"),
            np.longdouble("3.0000000000000000003"),
        ),
        "integer": (2, 3, 4),
    }[kind]
    for candidate in (graph, reference):
        for index, (_, _, attrs) in enumerate(candidate.edges(data=True)):
            attrs["weight"] = values[index % len(values)]
    kwargs = _options(name)
    expected = getattr(nx, name)(reference, backend="networkx", **kwargs)
    _assert_matrix(_call(name, graph, route, **kwargs), expected)


@pytest.mark.parametrize("name", _MODULARITY_MATRICES)
@pytest.mark.parametrize("kind", ("edgeless", "zero", "cancelling"))
@pytest.mark.parametrize("route", ("direct", "cold", "native"))
def test_modularity_zero_total_mass_retains_undefined_entries(name, kind, route):
    cls_name = "DiGraph" if name in _DIRECTED else "Graph"
    graphs = []
    for library in (nx, fnx if route in ("direct", "native") else nx):
        graph = getattr(library, cls_name)()
        graph.add_nodes_from([0, 1, 2])
        if kind != "edgeless":
            weights = (1, -1) if kind == "cancelling" else (0, 0)
            graph.add_weighted_edges_from([(0, 1, weights[0]), (1, 2, weights[1])])
        graphs.append(graph)
    reference, graph = graphs
    with np.errstate(divide="ignore", invalid="ignore"):
        expected = getattr(nx, name)(reference, weight="weight", backend="networkx")
        actual = _call(name, graph, route, weight="weight")
    _assert_matrix(actual, expected)
    assert not np.isfinite(actual).all()


@pytest.mark.parametrize("name", _MODULARITY_MATRICES)
@pytest.mark.parametrize("weight", (None, "", "cost"))
def test_modularity_backend_preserves_literal_attribute_selectors(name, weight):
    graph = _graph(nx, name)
    _warm(graph)
    graph[0][4][weight] = 23
    expected = getattr(nx, name)(graph, weight=weight, backend="networkx")
    _assert_matrix(_call(name, graph, "warm", weight=weight), expected)


@pytest.mark.parametrize("name", _MATRICES)
def test_matrix_backend_observes_changed_filtered_view(name):
    source = _graph(nx, name)
    selected = set(source)
    graph = nx.subgraph_view(source, filter_node=selected.__contains__)
    _warm(graph)
    selected.remove(2)
    source[0][4]["weight"] = 19.25
    kwargs = _options(name)
    expected = getattr(nx, name)(graph, backend="networkx", **kwargs)
    actual = _call(name, graph, "warm", **kwargs)
    _assert_matrix(actual, expected)
    assert actual.shape == (4, 4)


@pytest.mark.parametrize("name", _MATRICES)
@pytest.mark.parametrize("cached", (False, True))
def test_matrix_selection_provider_mutates_the_original_graph(name, cached):
    def run(backend):
        graph = _graph(nx, name)
        if cached and backend == "franken_networkx":
            _warm(graph)
        events = []

        class NodeOrder(list):
            def __iter__(self):
                events.append("iterate")
                graph[0][4]["weight"] = 31.5
                return super().__iter__()

        result = getattr(nx, name)(
            graph, nodelist=NodeOrder([2, 1, 4, 0, 3]),
            backend=backend, **_options(name),
        )
        return result, events, graph[0][4]["weight"]

    expected, expected_events, expected_weight = run("networkx")
    actual, actual_events, actual_weight = run("franken_networkx")
    _assert_matrix(actual, expected)
    assert actual_events == expected_events
    assert actual_weight == expected_weight == 31.5


@pytest.mark.parametrize("name", _MATRICES)
@pytest.mark.parametrize("cached", (False, True))
@pytest.mark.parametrize("error_type", (LookupError, nx.NetworkXNotImplemented))
def test_matrix_backend_preserves_edge_provider_errors(name, cached, error_type):
    def run(backend):
        graph = _graph(nx, name)
        if cached and backend == "franken_networkx":
            _warm(graph)
        error = error_type("matrix edge provider")
        events = []

        def edges(*args, **kwargs):
            events.append((args, kwargs))
            raise error

        graph.edges = edges
        with pytest.raises(error_type) as caught:
            getattr(nx, name)(graph, backend=backend, **_options(name))
        assert caught.value is error
        return events

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("name", _MATRICES)
@pytest.mark.parametrize("kind", ("empty", "missing", "duplicate", "iterator"))
@pytest.mark.parametrize("route", ("direct", "cold", "native"))
def test_matrix_selection_errors_match_networkx(name, kind, route):
    def run(library, backend_route):
        graph = _graph(library, name)
        selections = {"empty": [], "missing": [99], "duplicate": [0, 0]}
        nodelist = iter([0, 1, 2]) if kind == "iterator" else selections[kind]
        kwargs = dict(_options(name), nodelist=nodelist)
        with pytest.raises(Exception) as caught:
            if backend_route == "oracle":
                getattr(nx, name)(graph, backend="networkx", **kwargs)
            else:
                _call(name, graph, backend_route, **kwargs)
        if kind == "iterator":
            assert list(nodelist) == [0, 1, 2]
        return type(caught.value), str(caught.value)

    expected = run(nx, "oracle")
    actual = run(fnx if route in ("direct", "native") else nx, route)
    assert actual == expected


_INVALID_FAMILIES = [
    (name, cls_name)
    for name in _MATRICES
    for cls_name in ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
    if cls_name != ("DiGraph" if name in _DIRECTED else "Graph")
]


@pytest.mark.parametrize("name,cls_name", _INVALID_FAMILIES)
def test_matrix_backend_keeps_graph_contract_errors(name, cls_name):
    reference = _graph(nx, name, cls_name)
    graph = _graph(fnx, name, cls_name)
    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        getattr(nx, name)(reference, backend="networkx", **_options(name))
    with pytest.raises(nx.NetworkXNotImplemented) as actual:
        _call(name, graph, "native", **_options(name))
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("name", _DIRECTED_LAPLACIANS)
@pytest.mark.parametrize("kwargs", (
    {"walk_type": "unknown"},
    {"walk_type": "pagerank", "alpha": 0},
    {"walk_type": "pagerank", "alpha": 1},
))
def test_directed_matrix_backend_walk_errors_match_networkx(name, kwargs):
    graph = _graph(nx, name)
    with pytest.raises(nx.NetworkXError) as expected:
        getattr(nx, name)(graph, backend="networkx", **kwargs)
    with pytest.raises(nx.NetworkXError) as actual:
        _call(name, graph, "cold", **kwargs)
    assert str(actual.value) == str(expected.value)
