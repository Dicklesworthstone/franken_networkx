"""Matrix construction through direct calls and explicit backend dispatch."""

import numpy as np
import pytest

import networkx as nx
import franken_networkx as fnx


MATRICES = (
    "adjacency_matrix", "laplacian_matrix",
    "normalized_laplacian_matrix", "incidence_matrix",
)
GRAPH_CLASSES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
ROUTES = ("native", "foreign", "backend-cold", "backend-warm")


def _weighted_graph(module, graph_class):
    graph = getattr(module, graph_class)()
    graph.add_nodes_from(["gamma", "alpha", "isolate", "beta"])
    graph.add_edges_from([
        ("gamma", "alpha", {"weight": 5, "cost": 2}),
        ("alpha", "beta", {"cost": 3}),
        ("beta", "gamma", {"weight": 7, "cost": 4}),
        ("alpha", "alpha", {"weight": 11, "cost": 6}),
    ])
    if graph.is_multigraph():
        graph.add_edge("gamma", "alpha", key="parallel", weight=13, cost=9)
    if graph.is_directed():
        graph.add_edge("alpha", "gamma", weight=17, cost=8)
    return graph


def _warm_cache(monkeypatch, graph, route):
    if route == "backend-warm":
        monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _call(name, graph, route, **kwargs):
    if route == "oracle":
        return getattr(nx, name)(graph, backend="networkx", **kwargs)
    if route.startswith("backend-"):
        return getattr(nx, name)(graph, backend="franken_networkx", **kwargs)
    return getattr(fnx, name)(graph, **kwargs)


def _assert_matrix(actual, expected):
    assert actual.shape == expected.shape
    assert actual.dtype == expected.dtype
    assert actual.format == expected.format
    np.testing.assert_array_equal(actual.toarray(), expected.toarray())


def _edge_data(graph, u, v):
    return graph[u][v][0] if graph.is_multigraph() else graph[u][v]


@pytest.mark.parametrize("name", MATRICES)
@pytest.mark.parametrize("graph_class", GRAPH_CLASSES)
@pytest.mark.parametrize("weight", [None, "weight", "cost"])
@pytest.mark.parametrize("reordered", [False, True])
@pytest.mark.parametrize("route", ROUTES)
def test_matrix_values_order_and_weight(monkeypatch, name, graph_class, weight, reordered, route):
    oracle = _weighted_graph(nx, graph_class)
    graph = _weighted_graph(fnx if route == "native" else nx, graph_class)
    _warm_cache(monkeypatch, graph, route)
    options = {"weight": weight}
    if reordered:
        options["nodelist"] = ["beta", "isolate", "alpha", "gamma"]
    _assert_matrix(
        _call(name, graph, route, **options),
        _call(name, oracle, "oracle", **options),
    )


@pytest.mark.parametrize("graph_class", GRAPH_CLASSES)
@pytest.mark.parametrize("dtype", [np.int32, np.float32, np.complex128])
@pytest.mark.parametrize("oriented", [False, True])
@pytest.mark.parametrize("route", ROUTES)
def test_incidence_columns_dtype_and_zero_storage(
    monkeypatch, graph_class, dtype, oriented, route
):
    oracle = _weighted_graph(nx, graph_class)
    graph = _weighted_graph(fnx if route == "native" else nx, graph_class)
    for item in (oracle, graph):
        _edge_data(item, "gamma", "alpha")["weight"] = 0
    _warm_cache(monkeypatch, graph, route)
    edges = list(oracle.edges(keys=True)) if oracle.is_multigraph() else list(oracle.edges())
    options = {
        "nodelist": ["beta", "isolate", "alpha", "gamma"],
        "edgelist": edges[::-1], "oriented": oriented,
        "weight": "weight", "dtype": dtype,
    }
    expected = _call("incidence_matrix", oracle, "oracle", **options)
    actual = _call("incidence_matrix", graph, route, **options)
    _assert_matrix(actual, expected)
    assert actual.nnz == expected.nnz
    np.testing.assert_array_equal(actual.indptr, expected.indptr)
    np.testing.assert_array_equal(actual.indices, expected.indices)
    np.testing.assert_array_equal(actual.data, expected.data)


@pytest.mark.parametrize("name", MATRICES)
@pytest.mark.parametrize("graph_class", ["Graph", "MultiDiGraph"])
@pytest.mark.parametrize("action", ["mutate", "raise"])
@pytest.mark.parametrize("route", ROUTES)
def test_matrix_selection_keeps_live_weights(monkeypatch, name, graph_class, action, route):
    def run(module, call_route):
        graph = _weighted_graph(module, graph_class)
        _warm_cache(monkeypatch, graph, call_route)
        events = []

        class Nodes:
            def __len__(self):
                return 4

            def __iter__(self):
                events.append("select")
                _edge_data(graph, "gamma", "alpha")["cost"] = 23
                if action == "raise":
                    raise LookupError("selection stopped")
                return iter(["beta", "isolate", "alpha", "gamma"])

        matrix = failure = None
        try:
            result = _call(name, graph, call_route, nodelist=Nodes(), weight="cost")
            matrix = (result.dtype.str, result.toarray().tolist())
        except Exception as error:
            failure = (type(error).__name__, error.args)
        return matrix, failure, events, _edge_data(graph, "gamma", "alpha")["cost"]

    expected = run(nx, "oracle")
    actual = run(fnx if route == "native" else nx, route)
    assert actual == expected
    assert expected[2]
    assert expected[3] == 23
    if action == "raise":
        assert expected[1] == ("LookupError", ("selection stopped",))
    else:
        assert expected[1] is None


@pytest.mark.parametrize("name", ["laplacian_matrix", "normalized_laplacian_matrix"])
@pytest.mark.parametrize("graph_class", GRAPH_CLASSES)
@pytest.mark.parametrize("weight", [None, "weight"])
@pytest.mark.parametrize("provider", ["instance", "class"])
@pytest.mark.parametrize("route", ROUTES)
def test_laplacian_default_selection_validates_nbunch(
    monkeypatch, name, graph_class, weight, provider, route
):
    def run(module, call_route):
        graph = getattr(module, graph_class)([(0, 1)])
        _warm_cache(monkeypatch, graph, call_route)
        events = []

        def nbunch(self, nodes):
            events.append(list(nodes))
            raise LookupError("explicit selection consulted")

        with monkeypatch.context() as patch:
            if provider == "instance":
                graph.nbunch_iter = lambda nodes: nbunch(graph, nodes)
            else:
                patch.setattr(type(graph), "nbunch_iter", nbunch)
            with pytest.raises(LookupError, match="explicit selection consulted"):
                _call(name, graph, call_route, weight=weight)
        return events

    assert run(fnx if route == "native" else nx, route) == run(nx, "oracle") == [[0, 1]]


@pytest.mark.parametrize("name", ["laplacian_matrix", "normalized_laplacian_matrix"])
@pytest.mark.parametrize("route", ROUTES)
def test_laplacian_missing_node_precedes_duplicate_error(monkeypatch, name, route):
    graph = (fnx if route == "native" else nx).Graph([(0, 1)])
    _warm_cache(monkeypatch, graph, route)
    outcomes = []
    for item, call_route in ((nx.Graph([(0, 1)]), "oracle"), (graph, route)):
        with pytest.raises(Exception) as caught:
            _call(name, item, call_route, nodelist=["missing", "missing"])
        outcomes.append((type(caught.value).__name__, caught.value.args))
    assert outcomes[0] == outcomes[1] == (
        "NetworkXError", ("Node missing in nodelist is not in G",)
    )


@pytest.mark.parametrize("graph_class", GRAPH_CLASSES)
@pytest.mark.parametrize("route", ROUTES)
def test_incidence_default_order_uses_graph_iteration(monkeypatch, graph_class, route):
    module = fnx if route == "native" else nx
    graph = getattr(module, graph_class)([(0, 1)])
    _warm_cache(monkeypatch, graph, route)
    calls = []

    def nodes():
        calls.append("nodes")
        return [1, 0]

    graph.nodes = nodes
    edges = [(0, 1, 0)] if graph.is_multigraph() else [(0, 1)]
    actual = _call("incidence_matrix", graph, route, edgelist=edges, oriented=True)
    np.testing.assert_array_equal(actual.toarray(), [[-1.0], [1.0]])
    assert calls == []


@pytest.mark.parametrize("graph_class", GRAPH_CLASSES)
@pytest.mark.parametrize("action", ["mutate", "raise"])
@pytest.mark.parametrize("route", ROUTES)
def test_incidence_casts_before_reading_later_edges(monkeypatch, graph_class, action, route):
    def run(module, call_route):
        graph = getattr(module, graph_class)([(0, 1), (1, 2)])
        _warm_cache(monkeypatch, graph, call_route)
        events = []

        class Weight:
            def __float__(self):
                events.append("cast")
                _edge_data(graph, 1, 2)["weight"] = 7
                if action == "raise":
                    raise LookupError("weight conversion stopped")
                return 2.0

        _edge_data(graph, 0, 1)["weight"] = Weight()
        _edge_data(graph, 1, 2)["weight"] = 3
        matrix = failure = None
        try:
            matrix = _call("incidence_matrix", graph, call_route, weight="weight").toarray().tolist()
        except Exception as error:
            failure = (type(error).__name__, error.args)
        return matrix, failure, events, _edge_data(graph, 1, 2)["weight"]

    expected = run(nx, "oracle")
    assert run(fnx if route == "native" else nx, route) == expected
    if action == "mutate":
        assert expected == ([[2.0, 0.0], [2.0, 7.0], [0.0, 7.0]], None, ["cast", "cast"], 7)
    else:
        assert expected[0] is None
        assert expected[1] == ("LookupError", ("weight conversion stopped",))
        # SciPy may retry a failing scalar conversion. The complete outcome
        # above compares its trace exactly without fixing that retry count.
        assert expected[2]
        assert expected[3] == 7


@pytest.mark.parametrize("route", ROUTES)
def test_incidence_invalid_dtype_precedes_selection_iteration(monkeypatch, route):
    def run(module, call_route):
        graph = module.Graph([(0, 1)])
        _warm_cache(monkeypatch, graph, call_route)
        events = []

        class Nodes:
            def __len__(self):
                events.append("len")
                return 2

            def __iter__(self):
                events.append("iterate")
                raise AssertionError("selection must follow allocation")

        with pytest.raises(Exception) as caught:
            _call("incidence_matrix", graph, call_route,
                  nodelist=Nodes(), edgelist=[(0, 1)], dtype="invalid-matrix-dtype")
        return type(caught.value).__name__, caught.value.args, events

    expected = run(nx, "oracle")
    assert run(fnx if route == "native" else nx, route) == expected
    assert expected[0] == "TypeError"
    assert expected[2] == ["len"]


@pytest.mark.parametrize("name", (*MATRICES, "to_numpy_array", "to_scipy_sparse_array", "ego_graph"))
@pytest.mark.parametrize("route", ["backend-cold", "backend-warm"])
def test_backend_preserves_reader_not_implemented(monkeypatch, name, route):
    graph = nx.path_graph(3)
    _warm_cache(monkeypatch, graph, route)
    failure = fnx.NetworkXNotImplemented("reader stopped")

    def subgraph(nodes):
        raise failure

    class Nodes:
        def __len__(self):
            return 3

        def __iter__(self):
            raise failure

    if name == "ego_graph":
        graph.subgraph = subgraph
        options = {"n": 0}
    else:
        options = {"nodelist": Nodes()}
    with pytest.raises(fnx.NetworkXNotImplemented) as caught:
        _call(name, graph, route, **options)
    assert caught.value is failure
