import inspect
import math

import numpy as np
import pytest

import franken_networkx as fnx

nx = pytest.importorskip("networkx")


def _assert_mapping_close(actual, expected, tol=1e-12):
    assert set(actual) == set(expected)
    for node in expected:
        assert math.isclose(actual[node], expected[node], rel_tol=tol, abs_tol=tol)


def _assert_nested_result_close(actual, expected, tol=1e-12):
    if isinstance(expected, dict):
        assert set(actual) == set(expected)
        for key in expected:
            _assert_nested_result_close(actual[key], expected[key], tol=tol)
        return
    if isinstance(expected, float) and math.isnan(expected):
        assert math.isnan(actual)
        return
    assert math.isclose(actual, expected, rel_tol=tol, abs_tol=tol)


def test_load_centrality_native_unweighted_matches_networkx():
    graph = fnx.cycle_graph(4)

    actual = fnx.load_centrality(graph)
    expected = nx.load_centrality(nx.cycle_graph(4))

    _assert_mapping_close(actual, expected)
    assert math.isclose(fnx.load_centrality(graph, v=1), expected[1], rel_tol=1e-12, abs_tol=1e-12)


def test_load_centrality_weighted_fallback_matches_networkx():
    graph = fnx.Graph()
    graph.add_edge("a", "b", weight=2.0)
    graph.add_edge("b", "c", weight=1.0)
    graph.add_edge("a", "c", weight=5.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge("a", "b", weight=2.0)
    expected_graph.add_edge("b", "c", weight=1.0)
    expected_graph.add_edge("a", "c", weight=5.0)

    actual = fnx.load_centrality(graph, weight="weight")
    expected = nx.load_centrality(expected_graph, weight="weight")

    _assert_mapping_close(actual, expected)


def test_load_centrality_weighted_fallback_avoids_delegation(monkeypatch):
    graph = fnx.Graph()
    graph.add_edge("a", "b", weight=2.0)
    graph.add_edge("b", "c", weight=1.0)
    graph.add_edge("a", "c", weight=5.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge("a", "b", weight=2.0)
    expected_graph.add_edge("b", "c", weight=1.0)
    expected_graph.add_edge("a", "c", weight=5.0)
    expected = nx.load_centrality(expected_graph, weight="weight", cutoff=3.0)

    monkeypatch.setattr(
        nx,
        "load_centrality",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.load_centrality(graph, weight="weight", cutoff=3.0)
    _assert_mapping_close(actual, expected)


def test_second_order_centrality_native_unweighted_matches_networkx():
    graph = fnx.path_graph(4)

    actual = fnx.second_order_centrality(graph)
    expected = nx.second_order_centrality(nx.path_graph(4))

    _assert_mapping_close(actual, expected)


def test_second_order_centrality_weighted_fallback_matches_networkx():
    graph = fnx.path_graph(4)
    graph[0][1]["weight"] = 2.0

    expected_graph = nx.path_graph(4)
    expected_graph[0][1]["weight"] = 2.0

    actual = fnx.second_order_centrality(graph)
    expected = nx.second_order_centrality(expected_graph)

    _assert_mapping_close(actual, expected)


def test_second_order_centrality_weighted_fallback_avoids_delegation(monkeypatch):
    graph = fnx.path_graph(4)
    graph[0][1]["weight"] = 2.0

    expected_graph = nx.path_graph(4)
    expected_graph[0][1]["weight"] = 2.0
    expected = nx.second_order_centrality(expected_graph)

    monkeypatch.setattr(
        nx,
        "second_order_centrality",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.second_order_centrality(graph)
    _assert_mapping_close(actual, expected)


def test_second_order_centrality_signature_matches_networkx():
    assert str(inspect.signature(fnx.second_order_centrality)) == str(
        inspect.signature(nx.second_order_centrality)
    )


def test_second_order_centrality_weight_knobs_match_networkx():
    actual_graph = fnx.path_graph(4)
    actual_graph[0][1]["weight"] = 2.0
    actual_graph[0][1]["alt"] = 3.0

    expected_graph = nx.path_graph(4)
    expected_graph[0][1]["weight"] = 2.0
    expected_graph[0][1]["alt"] = 3.0

    _assert_mapping_close(
        fnx.second_order_centrality(actual_graph, weight=None),
        nx.second_order_centrality(expected_graph, weight=None),
    )
    _assert_mapping_close(
        fnx.second_order_centrality(actual_graph, weight="alt"),
        nx.second_order_centrality(expected_graph, weight="alt"),
    )


def test_second_order_centrality_backend_keyword_surface_matches_networkx():
    actual_graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    for backend in (None, "networkx"):
        _assert_mapping_close(
            fnx.second_order_centrality(actual_graph, backend=backend),
            nx.second_order_centrality(expected_graph, backend=backend),
        )

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.second_order_centrality(actual_graph, backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.second_order_centrality(expected_graph, backend="parallel")

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.second_order_centrality(actual_graph, backend_kwargs={"x": 1})
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.second_order_centrality(expected_graph, backend_kwargs={"x": 1})


@pytest.mark.parametrize(
    "name",
    ["constraint", "effective_size", "local_constraint", "dispersion"],
)
def test_structural_holes_wrappers_expose_backend_signature_matches_networkx(name):
    assert str(inspect.signature(getattr(fnx, name))) == str(inspect.signature(getattr(nx, name)))


@pytest.mark.parametrize(
    ("name", "args"),
    [
        pytest.param("constraint", (), id="constraint"),
        pytest.param("effective_size", (), id="effective_size"),
        pytest.param("local_constraint", (0, 1), id="local_constraint"),
        pytest.param("dispersion", (), id="dispersion"),
    ],
)
def test_structural_holes_wrappers_backend_keyword_surface_matches_networkx(name, args):
    actual_graph = fnx.Graph([(0, 1), (0, 2), (1, 2), (2, 3)])
    expected_graph = nx.Graph([(0, 1), (0, 2), (1, 2), (2, 3)])
    fnx_fn = getattr(fnx, name)
    nx_fn = getattr(nx, name)

    for backend in (None, "networkx"):
        _assert_nested_result_close(
            fnx_fn(actual_graph, *args, backend=backend),
            nx_fn(expected_graph, *args, backend=backend),
        )

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx_fn(actual_graph, *args, backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx_fn(expected_graph, *args, backend="parallel")

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx_fn(actual_graph, *args, backend_kwargs={"x": 1})
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx_fn(expected_graph, *args, backend_kwargs={"x": 1})


def test_subgraph_centrality_normalized_and_error_contract_match_networkx(monkeypatch):
    graph = fnx.Graph()
    graph.add_edge(0, 1, weight=5.0)
    graph.add_edge(1, 2, weight=7.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge(0, 1, weight=5.0)
    expected_graph.add_edge(1, 2, weight=7.0)

    original_subgraph_centrality = nx.subgraph_centrality
    expected = original_subgraph_centrality(expected_graph)
    expected_normalized = original_subgraph_centrality(expected_graph, normalized=True)

    monkeypatch.setattr(
        nx,
        "subgraph_centrality",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.subgraph_centrality(graph)
    actual_normalized = fnx.subgraph_centrality(graph, normalized=True)
    _assert_mapping_close(actual, expected)
    _assert_mapping_close(actual_normalized, expected_normalized)

    actual_directed = fnx.DiGraph([(0, 1)])
    expected_directed = nx.DiGraph([(0, 1)])
    with pytest.raises(nx.NetworkXNotImplemented) as expected_directed_error:
        original_subgraph_centrality(expected_directed)
    with pytest.raises(fnx.NetworkXNotImplemented) as actual_directed_error:
        fnx.subgraph_centrality(actual_directed)
    assert str(actual_directed_error.value) == str(expected_directed_error.value)

    actual_multigraph = fnx.MultiGraph([(0, 1)])
    expected_multigraph = nx.MultiGraph([(0, 1)])
    with pytest.raises(nx.NetworkXNotImplemented) as expected_multigraph_error:
        original_subgraph_centrality(expected_multigraph)
    with pytest.raises(fnx.NetworkXNotImplemented) as actual_multigraph_error:
        fnx.subgraph_centrality(actual_multigraph)
    assert str(actual_multigraph_error.value) == str(expected_multigraph_error.value)


def test_subgraph_centrality_backend_keyword_surface_matches_networkx():
    actual_graph = fnx.path_graph(3)
    expected_graph = nx.path_graph(3)

    for backend in (None, "networkx"):
        actual = fnx.subgraph_centrality(actual_graph, backend=backend)
        expected = nx.subgraph_centrality(expected_graph, backend=backend)
        _assert_mapping_close(actual, expected)

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.subgraph_centrality(actual_graph, backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.subgraph_centrality(expected_graph, backend="parallel")

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.subgraph_centrality(actual_graph, backend_kwargs={"x": 1})
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.subgraph_centrality(expected_graph, backend_kwargs={"x": 1})


def test_subgraph_centrality_exp_parity_matches_networkx():
    actual_graph = fnx.path_graph(3)
    expected_graph = nx.path_graph(3)

    _assert_mapping_close(
        fnx.subgraph_centrality_exp(actual_graph),
        nx.subgraph_centrality_exp(expected_graph),
    )

    for backend in (None, "networkx"):
        actual = fnx.subgraph_centrality_exp(actual_graph, backend=backend)
        expected = nx.subgraph_centrality_exp(expected_graph, backend=backend)
        _assert_mapping_close(actual, expected)

    with pytest.raises(AttributeError) as expected_normalized_error:
        nx.subgraph_centrality_exp(expected_graph, normalized=True)
    with pytest.raises(AttributeError) as actual_normalized_error:
        fnx.subgraph_centrality_exp(actual_graph, normalized=True)
    assert str(actual_normalized_error.value) == str(expected_normalized_error.value)

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.subgraph_centrality_exp(actual_graph, backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.subgraph_centrality_exp(expected_graph, backend="parallel")

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.subgraph_centrality_exp(actual_graph, backend_kwargs={"x": 1})
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.subgraph_centrality_exp(expected_graph, backend_kwargs={"x": 1})

def test_katz_centrality_numpy_matches_networkx_without_fallback(monkeypatch):
    graph = fnx.DiGraph()
    graph.add_edge("a", "b", weight=2.0)
    graph.add_edge("c", "b", weight=1.5)
    graph.add_edge("b", "c", weight=0.5)

    expected_graph = nx.DiGraph()
    expected_graph.add_edge("a", "b", weight=2.0)
    expected_graph.add_edge("c", "b", weight=1.5)
    expected_graph.add_edge("b", "c", weight=0.5)

    expected = nx.katz_centrality_numpy(
        expected_graph,
        alpha=0.1,
        beta={"c": 3.0, "a": 1.0, "b": 2.0},
        normalized=False,
        weight="weight",
    )

    monkeypatch.setattr(
        nx,
        "katz_centrality_numpy",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.katz_centrality_numpy(
        graph,
        alpha=0.1,
        beta={"c": 3.0, "a": 1.0, "b": 2.0},
        normalized=False,
        weight="weight",
    )
    _assert_mapping_close(actual, expected)


def test_katz_centrality_numpy_error_contract_matches_networkx():
    actual_graph = fnx.path_graph(3)
    expected_graph = nx.path_graph(3)

    with pytest.raises(nx.NetworkXError) as expected_beta_error:
        nx.katz_centrality_numpy(expected_graph, beta={0: 1.0})
    with pytest.raises(fnx.NetworkXError) as actual_beta_error:
        fnx.katz_centrality_numpy(actual_graph, beta={0: 1.0})
    assert str(actual_beta_error.value) == str(expected_beta_error.value)

    with pytest.raises(nx.NetworkXError) as expected_scalar_error:
        nx.katz_centrality_numpy(expected_graph, beta="x")
    with pytest.raises(fnx.NetworkXError) as actual_scalar_error:
        fnx.katz_centrality_numpy(actual_graph, beta="x")
    assert str(actual_scalar_error.value) == str(expected_scalar_error.value)

    actual_multigraph = fnx.MultiGraph([(0, 1)])
    expected_multigraph = nx.MultiGraph([(0, 1)])
    with pytest.raises(nx.NetworkXNotImplemented) as expected_multigraph_error:
        nx.katz_centrality_numpy(expected_multigraph)
    with pytest.raises(fnx.NetworkXNotImplemented) as actual_multigraph_error:
        fnx.katz_centrality_numpy(actual_multigraph)
    assert str(actual_multigraph_error.value) == str(expected_multigraph_error.value)


def test_katz_centrality_numpy_backend_keyword_surface_matches_networkx():
    actual_graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    for backend in (None, "networkx"):
        actual = fnx.katz_centrality_numpy(actual_graph, backend=backend)
        expected = nx.katz_centrality_numpy(expected_graph, backend=backend)
        _assert_mapping_close(actual, expected)

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.katz_centrality_numpy(actual_graph, backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.katz_centrality_numpy(expected_graph, backend="parallel")

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.katz_centrality_numpy(actual_graph, backend_kwargs={"x": 1})
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.katz_centrality_numpy(expected_graph, backend_kwargs={"x": 1})


def test_eigenvector_centrality_numpy_weight_contract_matches_networkx():
    actual_graph = fnx.Graph()
    actual_graph.add_edge(0, 1, weight=10.0)
    actual_graph.add_edge(1, 2, weight=1.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge(0, 1, weight=10.0)
    expected_graph.add_edge(1, 2, weight=1.0)

    _assert_mapping_close(
        fnx.eigenvector_centrality_numpy(actual_graph),
        nx.eigenvector_centrality_numpy(expected_graph),
    )
    _assert_mapping_close(
        fnx.eigenvector_centrality_numpy(actual_graph, weight="weight"),
        nx.eigenvector_centrality_numpy(expected_graph, weight="weight"),
    )


def test_eigenvector_centrality_numpy_backend_keyword_surface_matches_networkx():
    actual_graph = fnx.path_graph(3)
    expected_graph = nx.path_graph(3)

    for backend in (None, "networkx"):
        _assert_mapping_close(
            fnx.eigenvector_centrality_numpy(actual_graph, backend=backend),
            nx.eigenvector_centrality_numpy(expected_graph, backend=backend),
        )

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.eigenvector_centrality_numpy(actual_graph, backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.eigenvector_centrality_numpy(expected_graph, backend="parallel")

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.eigenvector_centrality_numpy(actual_graph, backend_kwargs={"x": 1})
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.eigenvector_centrality_numpy(expected_graph, backend_kwargs={"x": 1})


def test_hits_matches_networkx_without_fallback(monkeypatch):
    graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    expected_hubs, expected_authorities = nx.hits(
        expected_graph,
        max_iter=25,
        tol=1.0e-12,
        nstart={node: float(index + 1) for index, node in enumerate(expected_graph)},
        normalized=False,
    )

    monkeypatch.setattr(
        nx,
        "hits",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual_hubs, actual_authorities = fnx.hits(
        graph,
        max_iter=25,
        tol=1.0e-12,
        nstart={node: float(index + 1) for index, node in enumerate(graph)},
        normalized=False,
    )
    _assert_mapping_close(actual_hubs, expected_hubs)
    _assert_mapping_close(actual_authorities, expected_authorities)


def test_hits_error_contract_matches_networkx():
    actual_graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    with pytest.raises(nx.PowerIterationFailedConvergence) as expected_iter_error:
        nx.hits(expected_graph, max_iter=0)
    with pytest.raises(fnx.PowerIterationFailedConvergence) as actual_iter_error:
        fnx.hits(actual_graph, max_iter=0)
    assert str(actual_iter_error.value) == str(expected_iter_error.value)

    with pytest.raises(ValueError) as expected_nstart_error:
        nx.hits(expected_graph, nstart={node: index + 1 for index, node in enumerate(expected_graph)})
    with pytest.raises(ValueError) as actual_nstart_error:
        fnx.hits(actual_graph, nstart={node: index + 1 for index, node in enumerate(actual_graph)})
    assert str(actual_nstart_error.value) == str(expected_nstart_error.value)


def test_group_closeness_centrality_native_and_directed_fallback_match_networkx():
    undirected = fnx.path_graph(4)
    expected_undirected = nx.path_graph(4)
    assert math.isclose(
        fnx.group_closeness_centrality(undirected, {1}),
        nx.group_closeness_centrality(expected_undirected, {1}),
        rel_tol=1e-12,
        abs_tol=1e-12,
    )

    directed = fnx.DiGraph()
    directed.add_edges_from([(0, 1), (1, 2), (2, 3)])
    expected_directed = nx.DiGraph([(0, 1), (1, 2), (2, 3)])
    assert math.isclose(
        fnx.group_closeness_centrality(directed, {1}),
        nx.group_closeness_centrality(expected_directed, {1}),
        rel_tol=1e-12,
        abs_tol=1e-12,
    )


def test_group_closeness_centrality_directed_fallback_avoids_delegation(monkeypatch):
    directed = fnx.DiGraph()
    directed.add_edges_from([(0, 1), (1, 2), (2, 3)])

    expected_directed = nx.DiGraph([(0, 1), (1, 2), (2, 3)])
    expected = nx.group_closeness_centrality(expected_directed, {1})

    monkeypatch.setattr(
        nx,
        "group_closeness_centrality",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.group_closeness_centrality(directed, {1})
    assert math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)


def _group_closeness_live_outcome(module, owner, graph_type, variant):
    graph = getattr(owner, graph_type)()
    graph.add_weighted_edges_from([
        (0, 1, 1), (1, 2, 9), (2, 3, 1), (0, 3, 20), (3, 0, 7),
    ])
    if graph.is_multigraph():
        graph.add_edge(1, 2, key="parallel", weight=15)
    work = graph.subgraph(list(graph)) if variant == "filtered" else graph
    trace = []

    def distance(u, v, data):
        later = graph[1][2][0] if graph.is_multigraph() else graph[1][2]
        later["weight"] = 1
        attributes = list(data.values()) if graph.is_multigraph() else [data]
        for attrs in attributes:
            attrs["reads"] = attrs.get("reads", 0) + 1
        values = tuple(attrs["weight"] for attrs in attributes)
        trace.append((u, v, values))
        return min(values)

    value = module.group_closeness_centrality(work, [0], weight=distance)
    if graph.is_multigraph():
        edges = [(u, v, k, dict(d)) for u, v, k, d in graph.edges(keys=True, data=True)]
    else:
        edges = [(u, v, dict(d)) for u, v, d in graph.edges(data=True)]
    return value, trace, edges


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("variant", ["owned", "filtered"])
def test_group_closeness_keeps_live_weight_callbacks(owner, graph_type, variant):
    expected = _group_closeness_live_outcome(nx, nx, graph_type, variant)
    actual = _group_closeness_live_outcome(fnx, owner, graph_type, variant)
    assert actual == expected


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [None, ("cost", 0)])
def test_group_closeness_honors_literal_weight_keys(owner, graph_type, weight):
    graphs = [getattr(module, graph_type)() for module in (nx, owner)]
    for graph in graphs:
        for u, v, value in [(0, 1, 1), (1, 2, 9), (2, 3, 1), (3, 0, 20)]:
            if graph.is_multigraph():
                key = graph.add_edge(u, v)
                graph[u][v][key][weight] = value
            else:
                graph.add_edge(u, v)
                graph[u][v][weight] = value
    assert fnx.group_closeness_centrality(graphs[1], [0], weight=weight) == (
        nx.group_closeness_centrality(graphs[0], [0], weight=weight)
    )


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_group_closeness_empty_group_preserves_error(owner, graph_type):
    reference = getattr(nx, graph_type)([(0, 1), (1, 2)])
    actual = getattr(owner, graph_type)([(0, 1), (1, 2)])
    with pytest.raises(ValueError) as expected:
        nx.group_closeness_centrality(reference, [])
    with pytest.raises(ValueError) as result:
        fnx.group_closeness_centrality(actual, [])
    assert result.value.args == expected.value.args
    assert fnx.group_closeness_centrality(actual, list(actual)) == 0
    with pytest.raises(ValueError) as expected_empty:
        nx.group_closeness_centrality(getattr(nx, graph_type)(), [])
    with pytest.raises(ValueError) as actual_empty:
        fnx.group_closeness_centrality(getattr(owner, graph_type)(), [])
    assert actual_empty.value.args == expected_empty.value.args


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("family", ["fraction", "decimal", "wide-int"])
@pytest.mark.parametrize("weight", [None, "cost"])
def test_group_closeness_preserves_exact_numeric_result(owner, graph_type, family, weight):
    from decimal import Decimal
    from fractions import Fraction

    unit = {"fraction": Fraction(3, 2), "decimal": Decimal("1.5"), "wide-int": 2**60 + 3}[family]
    graphs = [getattr(module, graph_type)() for module in (nx, owner)]
    for graph in graphs:
        for u, v, value in [(0, 1, unit), (1, 2, 2 * unit), (2, 3, unit)]:
            if graph.is_multigraph():
                key = graph.add_edge(u, v)
                graph[u][v][key][weight] = value
                graph.add_edge(u, v, key="longer")
                graph[u][v]["longer"][weight] = 4 * value
            else:
                graph.add_edge(u, v)
                graph[u][v][weight] = value
    expected = nx.group_closeness_centrality(graphs[0], [3], weight=weight)
    actual = fnx.group_closeness_centrality(graphs[1], [3], weight=weight)
    assert actual == expected
    assert type(actual) is type(expected)


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_group_closeness_full_group_still_reads_weights(owner, graph_type):
    events = []

    def weight(u, v, data):
        events.append((u, v))
        raise RuntimeError("full-group weight failure")

    expected_graph = getattr(nx, graph_type)([(0, 1), (1, 2)])
    actual_graph = getattr(owner, graph_type)([(0, 1), (1, 2)])
    with pytest.raises(RuntimeError) as expected:
        nx.group_closeness_centrality(expected_graph, list(expected_graph), weight=weight)
    expected_events = list(events)
    events.clear()
    with pytest.raises(RuntimeError) as actual:
        fnx.group_closeness_centrality(actual_graph, list(actual_graph), weight=weight)
    assert actual.value.args == expected.value.args
    assert events == expected_events


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_group_closeness_consumes_selector_after_node_and_reverse_snapshots(owner, graph_type):
    def run(module, graph_owner):
        graph = getattr(graph_owner, graph_type)([(0, 1), (1, 2), (2, 3)])
        events = []

        class Group:
            def __iter__(self):
                events.append("select")
                graph.add_edge(99, 0)
                yield 99

        try:
            value = module.group_closeness_centrality(graph, Group())
            outcome = ("return", value)
        except Exception as error:
            outcome = ("error", type(error).__name__, error.args)
        return outcome, events, list(graph.edges())

    assert run(fnx, owner) == run(nx, nx)


def test_group_betweenness_centrality_native_and_fallback_match_networkx():
    graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    assert math.isclose(
        fnx.group_betweenness_centrality(graph, {1}, normalized=True),
        nx.group_betweenness_centrality(expected_graph, {1}, normalized=True),
        rel_tol=1e-12,
        abs_tol=1e-12,
    )
    assert math.isclose(
        fnx.group_betweenness_centrality(graph, {1}, normalized=False),
        nx.group_betweenness_centrality(expected_graph, {1}, normalized=False),
        rel_tol=1e-12,
        abs_tol=1e-12,
    )
    assert math.isclose(
        fnx.group_betweenness_centrality(graph, {1}, endpoints=True),
        nx.group_betweenness_centrality(expected_graph, {1}, endpoints=True),
        rel_tol=1e-12,
        abs_tol=1e-12,
    )


def test_group_betweenness_centrality_endpoints_fallback_avoids_delegation(monkeypatch):
    graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)
    expected = nx.group_betweenness_centrality(expected_graph, {1}, endpoints=True)

    monkeypatch.setattr(
        nx,
        "group_betweenness_centrality",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.group_betweenness_centrality(graph, {1}, endpoints=True)
    assert math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)


def test_betweenness_centrality_subset_native_matches_networkx_and_avoids_delegation(
    monkeypatch,
):
    graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)
    expected = nx.betweenness_centrality_subset(
        expected_graph,
        [0, 1],
        [2, 3],
        normalized=True,
    )

    def fail(*args, **kwargs):
        raise AssertionError("delegated to networkx.betweenness_centrality_subset")

    monkeypatch.setattr(nx, "betweenness_centrality_subset", fail)
    actual = fnx.betweenness_centrality_subset(
        graph,
        [0, 1],
        [2, 3],
        normalized=True,
    )
    _assert_mapping_close(actual, expected)


def test_betweenness_centrality_subset_backend_keyword_surface_matches_networkx():
    graph = fnx.path_graph(5)
    expected_graph = nx.path_graph(5)

    for backend in (None, "networkx"):
        actual = fnx.betweenness_centrality_subset(
            graph,
            [0],
            [4],
            backend=backend,
        )
        expected = nx.betweenness_centrality_subset(
            expected_graph,
            [0],
            [4],
            backend=backend,
        )
        _assert_mapping_close(actual, expected)

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.betweenness_centrality_subset(graph, [0], [4], backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.betweenness_centrality_subset(
            expected_graph,
            [0],
            [4],
            backend="parallel",
        )

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.betweenness_centrality_subset(
            graph,
            [0],
            [4],
            backend_kwargs={"x": 1},
        )
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.betweenness_centrality_subset(
            expected_graph,
            [0],
            [4],
            backend_kwargs={"x": 1},
        )


def test_edge_betweenness_centrality_subset_native_matches_networkx_and_avoids_delegation(
    monkeypatch,
):
    graph = fnx.cycle_graph(4)
    expected_graph = nx.cycle_graph(4)
    expected = nx.edge_betweenness_centrality_subset(
        expected_graph,
        [0, 1],
        [2, 3],
        normalized=True,
    )

    def fail(*args, **kwargs):
        raise AssertionError(
            "delegated to networkx.edge_betweenness_centrality_subset"
        )

    monkeypatch.setattr(nx, "edge_betweenness_centrality_subset", fail)
    actual = fnx.edge_betweenness_centrality_subset(
        graph,
        [0, 1],
        [2, 3],
        normalized=True,
    )
    _assert_mapping_close(actual, expected)


def test_edge_betweenness_centrality_subset_backend_keyword_surface_matches_networkx():
    graph = fnx.path_graph(5)
    expected_graph = nx.path_graph(5)

    for backend in (None, "networkx"):
        actual = fnx.edge_betweenness_centrality_subset(
            graph,
            [0],
            [4],
            backend=backend,
        )
        expected = nx.edge_betweenness_centrality_subset(
            expected_graph,
            [0],
            [4],
            backend=backend,
        )
        _assert_mapping_close(actual, expected)

    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        fnx.edge_betweenness_centrality_subset(graph, [0], [4], backend="parallel")
    with pytest.raises(ImportError, match="'parallel' backend is not installed"):
        nx.edge_betweenness_centrality_subset(
            expected_graph,
            [0],
            [4],
            backend="parallel",
        )

    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        fnx.edge_betweenness_centrality_subset(
            graph,
            [0],
            [4],
            backend_kwargs={"x": 1},
        )
    with pytest.raises(TypeError, match="unexpected keyword argument 'backend_kwargs'"):
        nx.edge_betweenness_centrality_subset(
            expected_graph,
            [0],
            [4],
            backend_kwargs={"x": 1},
        )


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [None, "weight", lambda u, v, data: 1])
def test_subset_betweenness_consumes_one_shot_targets_once(algorithm, graph_class, weight):
    reference = getattr(nx, graph_class)([(0, 1), (1, 2), (2, 3)])
    graph = getattr(fnx, graph_class)([(0, 1), (1, 2), (2, 3)])

    expected = getattr(nx, algorithm)(reference, [0, 1], iter([3]), weight=weight)
    actual = getattr(fnx, algorithm)(graph, [0, 1], iter([3]), weight=weight)
    assert actual == expected


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_subset_betweenness_preserves_shared_selection_iterator(algorithm, graph_class):
    def run(library):
        graph = getattr(library, graph_class)([(0, 1), (1, 2), (2, 3)])
        selection = iter([0, 1, 2, 3])
        return getattr(library, algorithm)(graph, selection, selection)

    assert run(fnx) == run(nx)


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_subset_betweenness_interleaves_lazy_sources_and_weight_changes(
    algorithm, graph_class
):
    def run(library):
        graph = getattr(library, graph_class)()
        graph.add_weighted_edges_from([(0, 1, 1), (1, 3, 1), (0, 2, 1), (2, 3, 5)])

        def sources():
            yield 0
            attrs = graph[2][3][0] if graph.is_multigraph() else graph[2][3]
            attrs["weight"] = 1
            yield 1

        return getattr(library, algorithm)(graph, sources(), [3], weight="weight")

    assert run(fnx) == run(nx)


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
def test_subset_betweenness_weight_callbacks_keep_selection_lists_live(algorithm):
    def run(library):
        graph = library.DiGraph([(0, 1), (1, 2), (2, 3)])
        sources, targets, calls = [0], [3], []

        def weight(u, v, data):
            calls.append((u, v))
            if len(calls) == 1:
                sources.append(1)
                targets[:] = [2]
            return 1

        result = getattr(library, algorithm)(graph, sources, targets, weight=weight)
        return result, calls

    assert run(fnx) == run(nx)


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
def test_subset_betweenness_empty_sources_do_not_consume_targets(algorithm):
    def targets():
        raise AssertionError("empty sources must not consume targets")
        yield 3

    reference = nx.DiGraph([(0, 1), (1, 2), (2, 3)])
    graph = fnx.DiGraph([(0, 1), (1, 2), (2, 3)])
    expected = getattr(nx, algorithm)(reference, [], targets())
    assert getattr(fnx, algorithm)(graph, [], targets()) == expected
    assert getattr(fnx, algorithm)(graph, [], [[3]]) == expected


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("sources", [[99], [0, 99], [[0]]])
def test_subset_betweenness_validates_each_search_before_its_targets(algorithm, sources):
    reference = nx.DiGraph([(0, 1), (1, 2)])
    graph = fnx.DiGraph([(0, 1), (1, 2)])
    with pytest.raises((KeyError, TypeError)) as expected:
        getattr(nx, algorithm)(reference, sources, [[2]])
    with pytest.raises(type(expected.value)) as actual:
        getattr(fnx, algorithm)(graph, sources, [[2]])
    assert actual.value.args == expected.value.args


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("sequence", [list, tuple])
@pytest.mark.parametrize("weight", [None, "weight"])
def test_subset_betweenness_reusable_sequences_retain_native_route(
    monkeypatch, algorithm, sequence, weight
):
    reference = nx.DiGraph([(0, 1), (1, 2), (2, 3)])
    graph = fnx.DiGraph([(0, 1), (1, 2), (2, 3)])
    expected = getattr(nx, algorithm)(reference, [0, 1], [3], weight=weight)
    raw_name = f"_{algorithm}{'_weighted' if weight is not None else ''}_rust"
    raw = getattr(fnx, raw_name)
    calls = []

    def record(*args, **kwargs):
        calls.append(True)
        return raw(*args, **kwargs)

    monkeypatch.setattr(fnx, raw_name, record)
    result = getattr(fnx, algorithm)(graph, sequence([0, 1]), sequence([3]), weight=weight)
    assert result == expected
    assert calls == [True]


def test_communicability_betweenness_centrality_matches_networkx():
    graph = fnx.path_graph(4)

    actual = fnx.communicability_betweenness_centrality(graph)
    expected = nx.communicability_betweenness_centrality(nx.path_graph(4))

    _assert_mapping_close(actual, expected)


def test_edge_load_centrality_matches_networkx():
    graph = fnx.cycle_graph(4)
    expected = nx.edge_load_centrality(nx.cycle_graph(4))
    actual = fnx.edge_load_centrality(graph)
    _assert_mapping_close(actual, expected)


def test_edge_current_flow_betweenness_centrality_matches_networkx_without_fallback(
    monkeypatch,
):
    import franken_networkx.backend as fnx_backend

    graph = fnx.Graph()
    graph.add_edge(0, 1, weight=2.0)
    graph.add_edge(1, 2, weight=3.0)
    graph.add_edge(0, 2, weight=5.0)
    graph.add_edge(2, 3, weight=1.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge(0, 1, weight=2.0)
    expected_graph.add_edge(1, 2, weight=3.0)
    expected_graph.add_edge(0, 2, weight=5.0)
    expected_graph.add_edge(2, 3, weight=1.0)

    expected = nx.edge_current_flow_betweenness_centrality(
        expected_graph,
        normalized=True,
        weight="weight",
        dtype=np.float32,
        solver="cg",
    )

    for attr in ("edge_current_flow_betweenness_centrality", "is_connected", "laplacian_matrix", "relabel_nodes"):
        monkeypatch.setattr(
            nx,
            attr,
            lambda *args, _attr=attr, **kwargs: (_ for _ in ()).throw(
                AssertionError(f"delegated to networkx.{_attr}")
            ),
        )
    monkeypatch.setattr(
        fnx_backend,
        "_fnx_to_nx",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated to backend._fnx_to_nx")),
    )

    actual = fnx.edge_current_flow_betweenness_centrality(
        graph,
        normalized=True,
        weight="weight",
        dtype=np.float32,
        solver="cg",
    )
    _assert_mapping_close(actual, expected, tol=1e-6)


def test_edge_current_flow_betweenness_centrality_weight_none_matches_networkx():
    graph = fnx.Graph()
    graph.add_edge(0, 1, weight=10.0)
    graph.add_edge(1, 2, weight=10.0)
    graph.add_edge(0, 2, weight=1.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge(0, 1, weight=10.0)
    expected_graph.add_edge(1, 2, weight=10.0)
    expected_graph.add_edge(0, 2, weight=1.0)

    actual = fnx.edge_current_flow_betweenness_centrality(graph, weight=None)
    expected = nx.edge_current_flow_betweenness_centrality(expected_graph, weight=None)
    _assert_mapping_close(actual, expected)


def test_edge_current_flow_betweenness_centrality_multigraph_matches_networkx():
    graph = fnx.MultiGraph()
    graph.add_edge(0, 1, weight=1.0)
    graph.add_edge(0, 1, weight=3.0)
    graph.add_edge(1, 2, weight=2.0)

    expected_graph = nx.MultiGraph()
    expected_graph.add_edge(0, 1, weight=1.0)
    expected_graph.add_edge(0, 1, weight=3.0)
    expected_graph.add_edge(1, 2, weight=2.0)

    actual = fnx.edge_current_flow_betweenness_centrality(graph, weight="weight")
    expected = nx.edge_current_flow_betweenness_centrality(expected_graph, weight="weight")
    _assert_mapping_close(actual, expected)


def test_edge_current_flow_betweenness_centrality_directed_error_contract_matches_networkx():
    actual_graph = fnx.DiGraph([(0, 1)])
    expected_graph = nx.DiGraph([(0, 1)])

    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        nx.edge_current_flow_betweenness_centrality(expected_graph)
    with pytest.raises(fnx.NetworkXNotImplemented) as actual:
        fnx.edge_current_flow_betweenness_centrality(actual_graph)

    assert str(actual.value) == str(expected.value)


def test_edge_current_flow_betweenness_centrality_invalid_solver_matches_networkx():
    graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    with pytest.raises(KeyError) as expected:
        nx.edge_current_flow_betweenness_centrality(expected_graph, solver="bogus")
    with pytest.raises(KeyError) as actual:
        fnx.edge_current_flow_betweenness_centrality(graph, solver="bogus")

    assert actual.value.args == expected.value.args


def test_current_flow_betweenness_default_uses_native_ordered_kernel(monkeypatch):
    graph = fnx.watts_strogatz_graph(12, 4, 0.2, seed=7)
    expected_graph = nx.watts_strogatz_graph(12, 4, 0.2, seed=7)
    expected = nx.current_flow_betweenness_centrality(expected_graph)

    monkeypatch.setattr(
        fnx,
        "_flow_matrix_row",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("default path should use native ordered kernel")
        ),
    )

    actual = fnx.current_flow_betweenness_centrality(graph)
    _assert_mapping_close(actual, expected, tol=1e-6)


def test_edge_current_flow_betweenness_default_uses_native_ordered_kernel(monkeypatch):
    graph = fnx.watts_strogatz_graph(12, 4, 0.2, seed=7)
    expected_graph = nx.watts_strogatz_graph(12, 4, 0.2, seed=7)
    expected = nx.edge_current_flow_betweenness_centrality(expected_graph)

    monkeypatch.setattr(
        fnx,
        "_flow_matrix_row",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("default path should use native ordered kernel")
        ),
    )

    actual = fnx.edge_current_flow_betweenness_centrality(graph)
    _assert_mapping_close(
        {frozenset(k): v for k, v in actual.items()},
        {frozenset(k): v for k, v in expected.items()},
        tol=1e-6,
    )


def test_current_flow_rcm_ordering_uses_native_start_without_changing_order(monkeypatch):
    if not hasattr(fnx._fnx, "current_flow_pseudo_peripheral_node_rust"):
        pytest.skip("native pseudo-peripheral route not built")

    graph = fnx.watts_strogatz_graph(18, 4, 0.2, seed=13)
    expected_ordering = list(fnx._reverse_cuthill_mckee_ordering(graph))

    monkeypatch.setattr(
        fnx,
        "_current_flow_pseudo_peripheral_node",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("current-flow RCM should use native start")
        ),
    )

    actual_ordering = fnx._current_flow_rcm_ordering(graph)
    if actual_ordering != expected_ordering:
        raise AssertionError("native-start RCM ordering changed Python RCM order")

    expected_graph = nx.watts_strogatz_graph(18, 4, 0.2, seed=13)
    expected = nx.current_flow_betweenness_centrality(expected_graph)
    actual = fnx.current_flow_betweenness_centrality(graph)
    _assert_mapping_close(actual, expected, tol=1e-6)


@pytest.mark.parametrize(
    "algorithm",
    [
        "current_flow_betweenness_centrality",
        "edge_current_flow_betweenness_centrality",
        "current_flow_closeness_centrality",
        "information_centrality",
        "approximate_current_flow_betweenness_centrality",
    ],
)
@pytest.mark.parametrize("owner", ["fnx", "networkx"])
@pytest.mark.parametrize("variant", ["adjacency", "nodes-and-adjacency", "filtered"])
@pytest.mark.parametrize("warm", [False, True])
def test_current_flow_centrality_reads_public_topology(
    monkeypatch, algorithm, owner, variant, warm
):
    def make_graph(module):
        graph = module.complete_graph(4)
        if warm:
            list(graph.nodes)
            list(graph.edges)
            list(graph.degree)
        if variant == "filtered":
            return module.subgraph_view(graph, filter_edge=lambda u, v: abs(u - v) == 1)
        nodes = [10, 20, 30, 40] if variant == "nodes-and-adjacency" else list(range(4))
        path = module.Graph()
        path.add_edges_from(zip(nodes, nodes[1:]))
        if variant == "nodes-and-adjacency":
            graph._node = {node: {} for node in nodes}
        graph._adj = {node: {neighbor: {} for neighbor in path[node]} for node in path}
        return graph

    reference = make_graph(nx)
    graph = make_graph(fnx if owner == "fnx" else nx)
    kwargs = {"seed": 17, "epsilon": 0.75} if algorithm.startswith("approximate") else {}
    expected = getattr(nx, algorithm)(reference, **kwargs)

    def stale_native_topology(*args, **kwargs):
        raise AssertionError("current-flow must read the caller's visible graph")

    for name in (
        "current_flow_pseudo_peripheral_node_rust",
        "current_flow_betweenness_centrality_nx_ordered_rust",
        "edge_current_flow_betweenness_centrality_nx_ordered_rust",
        "current_flow_closeness_centrality_rust",
    ):
        monkeypatch.setattr(fnx._fnx, name, stale_native_topology)

    actual = getattr(fnx, algorithm)(graph, **kwargs)
    _assert_mapping_close(actual, expected, tol=1e-10)
    assert list(actual) == list(expected)
    assert list(graph) == list(reference)
    assert list(graph.edges) == list(reference.edges)


@pytest.mark.parametrize(
    "algorithm",
    [
        "current_flow_betweenness_centrality",
        "edge_current_flow_betweenness_centrality",
        "current_flow_closeness_centrality",
        "information_centrality",
        "approximate_current_flow_betweenness_centrality",
    ],
)
@pytest.mark.parametrize("provider", ["instance", "class"])
def test_current_flow_centrality_preserves_edge_provider_errors(
    monkeypatch, algorithm, provider
):
    kwargs = {"seed": 17} if algorithm.startswith("approximate") else {}
    outcomes = []
    for module in (nx, fnx):
        graph = module.complete_graph(4)
        events = []

        def edges(*args, **kwargs):
            events.append("edges")
            raise LookupError("current-flow edge provider")

        with monkeypatch.context() as context:
            if provider == "instance":
                graph.edges = edges
            else:
                context.setattr(module.Graph, "edges", property(lambda self: edges))
            with pytest.raises(LookupError) as error:
                getattr(module, algorithm)(graph, **kwargs)
            outcomes.append((error.value.args, events[:]))
    assert outcomes == [(("current-flow edge provider",), ["edges"])] * 2


def test_information_centrality_matches_networkx_without_fallback(monkeypatch):
    graph = fnx.Graph()
    graph.add_edge(0, 1, weight=2.0)
    graph.add_edge(1, 2, weight=3.0)
    graph.add_edge(2, 3, weight=4.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge(0, 1, weight=2.0)
    expected_graph.add_edge(1, 2, weight=3.0)
    expected_graph.add_edge(2, 3, weight=4.0)

    expected = nx.information_centrality(
        expected_graph,
        weight="weight",
        dtype=np.float32,
        solver="cg",
    )

    monkeypatch.setattr(
        nx,
        "information_centrality",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delegated")),
    )

    actual = fnx.information_centrality(
        graph,
        weight="weight",
        dtype=np.float32,
        solver="cg",
    )
    _assert_mapping_close(actual, expected, tol=1e-6)


def test_current_flow_closeness_centrality_matches_networkx_without_fallback(monkeypatch):
    graph = fnx.Graph()
    graph.add_edge(0, 1, weight=2.0)
    graph.add_edge(1, 2, weight=3.0)
    graph.add_edge(2, 3, weight=4.0)

    expected_graph = nx.Graph()
    expected_graph.add_edge(0, 1, weight=2.0)
    expected_graph.add_edge(1, 2, weight=3.0)
    expected_graph.add_edge(2, 3, weight=4.0)

    expected = nx.current_flow_closeness_centrality(
        expected_graph,
        weight="weight",
        dtype=np.float32,
        solver="cg",
    )

    for attr in ("is_connected", "laplacian_matrix", "relabel_nodes"):
        monkeypatch.setattr(
            nx,
            attr,
            lambda *args, _attr=attr, **kwargs: (_ for _ in ()).throw(
                AssertionError(f"delegated to networkx.{_attr}")
            ),
        )

    actual = fnx.current_flow_closeness_centrality(
        graph,
        weight="weight",
        dtype=np.float32,
        solver="cg",
    )
    _assert_mapping_close(actual, expected, tol=1e-6)


def test_current_flow_closeness_centrality_error_contract_matches_networkx():
    actual_graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    with pytest.raises(KeyError) as expected:
        nx.current_flow_closeness_centrality(expected_graph, solver="bogus")
    with pytest.raises(KeyError) as actual:
        fnx.current_flow_closeness_centrality(actual_graph, solver="bogus")
    assert actual.value.args == expected.value.args

    actual_directed = fnx.DiGraph([(0, 1)])
    expected_directed = nx.DiGraph([(0, 1)])

    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        nx.current_flow_closeness_centrality(expected_directed)
    with pytest.raises(fnx.NetworkXNotImplemented) as actual:
        fnx.current_flow_closeness_centrality(actual_directed)
    assert str(actual.value) == str(expected.value)

    actual_disconnected = fnx.Graph([(0, 1), (2, 3)])
    expected_disconnected = nx.Graph([(0, 1), (2, 3)])

    with pytest.raises(nx.NetworkXError) as expected:
        nx.current_flow_closeness_centrality(expected_disconnected)
    with pytest.raises(fnx.NetworkXError) as actual:
        fnx.current_flow_closeness_centrality(actual_disconnected)
    assert str(actual.value) == str(expected.value)


def test_information_centrality_error_contract_matches_networkx():
    actual_graph = fnx.path_graph(4)
    expected_graph = nx.path_graph(4)

    with pytest.raises(KeyError) as expected:
        nx.information_centrality(expected_graph, solver="bogus")
    with pytest.raises(KeyError) as actual:
        fnx.information_centrality(actual_graph, solver="bogus")
    assert actual.value.args == expected.value.args

    actual_directed = fnx.DiGraph([(0, 1)])
    expected_directed = nx.DiGraph([(0, 1)])

    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        nx.information_centrality(expected_directed)
    with pytest.raises(fnx.NetworkXNotImplemented) as actual:
        fnx.information_centrality(actual_directed)
    assert str(actual.value) == str(expected.value)


def test_percolation_centrality_honors_attribute_and_states(monkeypatch):
    graph = fnx.path_graph(4)
    for node, value in [(0, 0.1), (1, 0.3), (2, 0.7), (3, 1.0)]:
        graph.nodes[node]["custom_state"] = value

    expected_graph = nx.path_graph(4)
    for node, value in [(0, 0.1), (1, 0.3), (2, 0.7), (3, 1.0)]:
        expected_graph.nodes[node]["custom_state"] = value

    expected_attr = nx.percolation_centrality(expected_graph, attribute="custom_state")
    states = {0: 0.1, 1: 0.3, 2: 0.7, 3: 1.0}
    expected_states = nx.percolation_centrality(expected_graph, states=states)

    def fail(*args, **kwargs):
        raise AssertionError("delegated to networkx.percolation_centrality")

    monkeypatch.setattr(nx, "percolation_centrality", fail)
    actual_attr = fnx.percolation_centrality(graph, attribute="custom_state")
    _assert_mapping_close(actual_attr, expected_attr)

    actual_states = fnx.percolation_centrality(graph, states=states)
    _assert_mapping_close(actual_states, expected_states)


def _subset_betweenness_query(algorithm, graph, sources, targets, route, **kwargs):
    if route == "backend":
        return getattr(nx, algorithm)(
            graph, sources, targets, backend="franken_networkx", **kwargs
        )
    return getattr(fnx, algorithm)(graph, sources, targets, **kwargs)


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["native-input", "networkx-input", "backend"])
@pytest.mark.parametrize("weight", [None, "cost"])
@pytest.mark.parametrize("view", [False, True])
def test_subset_betweenness_current_inputs_match_networkx(
    algorithm, graph_class, route, weight, view
):
    module = fnx if route == "native-input" else nx
    actual, expected = getattr(module, graph_class)(), getattr(nx, graph_class)()
    for graph in (actual, expected):
        graph.add_nodes_from([0, 3, 1, 2, 4, 99])
        graph.add_weighted_edges_from(
            [(0, 1, 1), (0, 2, 1), (1, 3, 1), (2, 3, 3), (0, 99, 1), (99, 3, 1)],
            weight="cost",
        )
        if graph.is_multigraph():
            graph.add_edge(0, 1, key="parallel", cost=6)
            graph.add_edge(2, 3, key="parallel", cost=1)
    if view:
        actual = actual.subgraph([0, 1, 2, 3, 4])
        expected = expected.subgraph([0, 1, 2, 3, 4])
    options = {"weight": weight, "normalized": True}
    want = getattr(nx, algorithm)(expected, [0, 1], [3, 4], **options)
    result = _subset_betweenness_query(
        algorithm, actual, [0, 1], [3, 4], route, **options
    )
    assert list(result) == list(want)
    _assert_mapping_close(result, want)


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("warm_cache", [False, True])
@pytest.mark.parametrize("provider", ["sources", "targets", "weight"])
def test_subset_betweenness_backend_live_providers(
    algorithm, graph_class, warm_cache, provider
):
    def run(backend):
        graph = getattr(nx, graph_class)()
        graph.add_weighted_edges_from(
            [(0, 1, 1), (0, 2, 1), (1, 2, 1), (1, 3, 2), (2, 3, 5), (3, 4, 1)],
            weight="cost",
        )
        if graph.is_multigraph():
            graph.add_edge(2, 3, key="parallel", cost=9)
        if backend and warm_cache:
            nx.dijkstra_path_length(graph, 0, 4, weight="cost", backend="franken_networkx")
            assert graph.__networkx_cache__["backends"]["franken_networkx"]
        calls = []
        sources, targets, weight = [0, 1], [4], "cost"

        def change_weight():
            attrs = graph[2][3][0] if graph.is_multigraph() else graph[2][3]
            attrs["cost"] = 1

        def source_iterator():
            calls.append("source 0")
            yield 0
            change_weight()
            calls.append("source 1")
            yield 1

        class TargetSelection:
            def __iter__(self):
                change_weight()
                calls.append("target 4")
                yield 4

        def live_weight(u, v, data):
            # Multigraph edge centrality also calls this provider with a
            # temporary singleton keydict while splitting each edge score.
            calls.append((u, v, data is graph._adj[u][v]))
            if (u, v) == (0, 2):
                change_weight()
            if graph.is_multigraph():
                return min(attrs.get("cost", 1) for attrs in data.values())
            return data.get("cost", 1)

        if provider == "sources":
            sources = source_iterator()
        elif provider == "targets":
            targets = TargetSelection()
        else:
            weight = live_weight
        options = {"backend": "franken_networkx"} if backend else {}
        result = getattr(nx, algorithm)(graph, sources, targets, weight=weight, **options)
        return result, calls, list(graph.edges(data="cost"))

    expected = run(False)
    actual = run(True)
    assert actual == expected


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["native-input", "networkx-input", "backend"])
def test_subset_betweenness_target_hash_follows_the_search(algorithm, graph_class, route):
    def run(module, query):
        graph = getattr(module, graph_class)([(0, 1), (1, 2), (2, 3)])
        calls = []

        class Target:
            def __hash__(self):
                calls.append("hash")
                if not graph.has_edge(0, 3):
                    graph.add_edge(0, 3)
                return hash(3)

            def __eq__(self, other):
                return other == 3

        result = query(graph, [0], [Target()])
        return result, calls, graph.has_edge(0, 3)

    expected = run(nx, getattr(nx, algorithm))
    module = fnx if route == "native-input" else nx
    actual = run(
        module,
        lambda graph, sources, targets: _subset_betweenness_query(
            algorithm, graph, sources, targets, route
        ),
    )
    assert actual == expected
    assert actual[2]
    if algorithm == "betweenness_centrality_subset":
        assert actual[0][1] > 0 and actual[0][2] > 0


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("sources", [[99], [0, 99], [[0]], []])
@pytest.mark.parametrize("weight", [None, "cost"])
def test_subset_betweenness_backend_invalid_selections(algorithm, sources, weight):
    def run(backend):
        graph = nx.DiGraph([(0, 1), (1, 2), (2, 3)])
        options = {"backend": "franken_networkx"} if backend else {}
        try:
            return getattr(nx, algorithm)(graph, sources, [[3]], weight=weight, **options)
        except Exception as error:
            return type(error), error.args

    assert run(True) == run(False)


@pytest.mark.parametrize(
    "algorithm", ["betweenness_centrality_subset", "edge_betweenness_centrality_subset"]
)
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph"])
@pytest.mark.parametrize("weight", [None, "weight"])
@pytest.mark.parametrize("warm_nodes", [False, True])
@pytest.mark.parametrize("mutation", ["edge", "raise", "resize"])
def test_subset_betweenness_graph_label_hash_keeps_current_query(
    algorithm, graph_class, weight, warm_nodes, mutation
):
    def run(module):
        armed = changed = False
        graph = getattr(module, graph_class)()

        class Node(int):
            def __hash__(self):
                nonlocal changed
                if armed and not changed:
                    changed = True
                    if mutation == "resize":
                        graph.add_node(99)
                    else:
                        graph.add_edge(0, 2, weight=1)
                        if mutation == "raise":
                            raise LookupError("node hash changed the graph")
                return int.__hash__(self)

        nodes = [Node(i) for i in range(4)]
        graph.add_edges_from(
            (nodes[i], nodes[(i + 1) % 4], {"weight": 1}) for i in range(4)
        )
        if warm_nodes:
            assert list(graph) == nodes
        armed = True
        try:
            # Ordinary selections must not hide callbacks on stored labels.
            result = getattr(module, algorithm)(graph, [0], [2], weight=weight)
            outcome = ("scores", list(result.items()))
        except Exception as error:
            outcome = ("error", type(error).__name__, str(error))
        finally:
            armed = False
        # A callback failure must leave the graph usable and retain its writes.
        graph.add_edge(2, 0, weight=1)
        return outcome, changed, list(graph), list(graph.edges())

    expected = run(nx)
    actual = run(fnx)
    assert actual == expected
    assert actual[1]
    if mutation == "edge":
        assert actual[0][0] == "scores"
    elif mutation == "raise":
        assert actual[0] == ("error", "LookupError", "node hash changed the graph")
    else:
        assert actual[0] == (
            "error", "RuntimeError", "dictionary changed size during iteration"
        )


_EXTENDED_ANALYSIS_BACKENDS = (
    "eigenvector_centrality_numpy", "katz_centrality_numpy",
    "laplacian_centrality", "second_order_centrality",
    "subgraph_centrality", "subgraph_centrality_exp",
    "communicability_betweenness_centrality", "estrada_index",
    "trophic_levels", "trophic_differences", "trophic_incoherence_parameter",
    "dispersion", "prominent_group", "communicability", "communicability_exp",
    "google_matrix",
)
_BINARY_SPECTRAL_ANALYSIS = frozenset({
    "subgraph_centrality", "subgraph_centrality_exp", "estrada_index",
    "communicability", "communicability_exp",
    "communicability_betweenness_centrality",
})


def _extended_analysis_graph(module, name):
    trophic = name.startswith("trophic_")
    directed = trophic or name in {
        "eigenvector_centrality_numpy", "katz_centrality_numpy", "google_matrix",
    }
    graph = module.DiGraph() if directed else module.Graph()
    graph.add_nodes_from(["d", "b", "e", "a", "c"])
    edges = (
        [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"), ("d", "e")]
        if trophic else
        [("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "a"), ("a", "c")]
    )
    for index, (u, v) in enumerate(edges):
        graph.add_edge(u, v, weight=index + 1.0, cost=1.0 + index / 3)
    if name in _BINARY_SPECTRAL_ANALYSIS:
        graph["a"]["b"]["weight"] = 0.0
    graph.graph["analysis"] = "preserve the caller's weighted graph"
    return graph


def _extended_analysis_options(name):
    if name == "eigenvector_centrality_numpy":
        return {"weight": "cost", "max_iter": 200, "tol": 1e-11}
    if name == "katz_centrality_numpy":
        return {
            "weight": "cost", "alpha": 0.04, "normalized": False,
            "beta": {"e": 2, "c": 1, "a": 3, "d": 2, "b": 4},
        }
    if name == "laplacian_centrality":
        return {"weight": "cost", "normalized": False, "nodelist": ["c", "a"]}
    if name == "second_order_centrality" or name.startswith("trophic_"):
        return {"weight": "cost"}
    if name == "dispersion":
        return {"u": "a", "alpha": 2.0, "b": 0.5, "c": 1.0}
    if name == "prominent_group":
        return {"k": 2, "C": ["b"], "weight": "cost", "greedy": True}
    if name == "google_matrix":
        return {
            "weight": "cost", "alpha": 0.76,
            "nodelist": ["e", "a", "c", "b", "d"],
            "personalization": {"a": 2, "b": 1, "c": 3, "d": 4, "e": 2},
            "dangling": {"a": 1, "b": 1, "c": 1, "d": 1, "e": 1},
        }
    return {}


def _assert_extended_analysis_result(actual, expected):
    if isinstance(expected, dict):
        assert list(actual) == list(expected)
        for node in expected:
            _assert_extended_analysis_result(actual[node], expected[node])
    elif isinstance(expected, np.ndarray):
        np.testing.assert_allclose(actual, expected, rtol=1e-8, atol=1e-10, equal_nan=True)
    elif isinstance(expected, (tuple, list)):
        assert type(actual) is type(expected)
        assert len(actual) == len(expected)
        for left, right in zip(actual, expected):
            _assert_extended_analysis_result(left, right)
    elif isinstance(expected, str):
        assert actual == expected
    else:
        assert actual == pytest.approx(expected, rel=1e-8, abs=1e-10, nan_ok=True)


@pytest.mark.parametrize("name", _EXTENDED_ANALYSIS_BACKENDS)
@pytest.mark.parametrize("route", ["explicit", "automatic", "native", "keyword"])
def test_extended_analysis_backend_matches_reference(name, route, monkeypatch):
    import functools
    import franken_networkx.backend as backend

    graph = _extended_analysis_graph(fnx if route == "native" else nx, name)
    oracle = _extended_analysis_graph(nx, name)
    options = _extended_analysis_options(name)
    expected = getattr(nx, name)(oracle, backend="networkx", **options)
    original = backend._SUPPORTED_ALGORITHMS[name]
    calls = []

    @functools.wraps(original)
    def record(source, *args, **kwargs):
        calls.append(source)
        return original(source, *args, **kwargs)

    monkeypatch.setitem(backend._SUPPORTED_ALGORITHMS, name, record)
    monkeypatch.setattr(nx.config, "fallback_to_nx", False)
    if route == "automatic":
        monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
        actual = getattr(nx, name)(graph, **options)
    elif route == "native":
        actual = getattr(nx, name)(graph, **options)
    elif route == "keyword":
        actual = getattr(nx, name)(G=graph, backend="franken_networkx", **options)
    else:
        actual = getattr(nx, name)(graph, backend="franken_networkx", **options)
    assert len(calls) == 1
    assert calls[0] is graph
    _assert_extended_analysis_result(actual, expected)


@pytest.mark.parametrize("name", _EXTENDED_ANALYSIS_BACKENDS)
@pytest.mark.parametrize("view", [False, True], ids=["graph", "view"])
def test_extended_analysis_backend_uses_current_weights_after_cached_conversion(
    name, view, monkeypatch
):
    import franken_networkx.backend as backend

    graph = _extended_analysis_graph(nx, name)
    source = nx.subgraph_view(graph) if view else graph
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    nx.relabel_nodes(source, {}, backend="franken_networkx")
    cached = source.__networkx_cache__["backends"]["franken_networkx"]
    assert cached
    previous = dict(cached)
    edge = ("b", "d") if name.startswith("trophic_") else ("b", "c")
    graph[edge[0]][edge[1]]["cost"] = 4.75
    if name in _BINARY_SPECTRAL_ANALYSIS:
        graph[edge[0]][edge[1]]["weight"] = 0.0
    options = _extended_analysis_options(name)
    expected = getattr(nx, name)(source, backend="networkx", **options)

    def reject_conversion(*args, **kwargs):
        raise AssertionError("analysis dispatch must preserve current graph attributes")

    monkeypatch.setattr(backend, "_nx_to_fnx_for_dispatch", reject_conversion)
    actual = getattr(nx, name)(source, backend="franken_networkx", **options)
    _assert_extended_analysis_result(actual, expected)
    assert source.__networkx_backend__ == "networkx"
    assert all(cached[key] is value for key, value in previous.items())


@pytest.mark.parametrize("name", sorted(_BINARY_SPECTRAL_ANALYSIS))
@pytest.mark.parametrize("fallback", [False, True])
def test_extended_analysis_backend_preserves_contract_exceptions(name, fallback, monkeypatch):
    import functools
    import franken_networkx.backend as backend

    graph = _extended_analysis_graph(nx, name)
    failure = nx.NetworkXNotImplemented("analysis input rejected")
    calls = []

    @functools.wraps(backend._SUPPORTED_ALGORITHMS[name])
    def rejected(G, *args, **kwargs):
        calls.append(G)
        raise failure

    monkeypatch.setitem(backend._SUPPORTED_ALGORITHMS, name, rejected)
    monkeypatch.setattr(nx.config, "fallback_to_nx", fallback)
    with pytest.raises(nx.NetworkXNotImplemented) as error:
        getattr(nx, name)(graph, backend="franken_networkx")
    assert error.value is failure
    assert calls == [graph]


@pytest.mark.parametrize(
    "name,graph,options",
    [
        ("eigenvector_centrality_numpy", nx.Graph([(0, 1), (2, 3)]), {}),
        ("katz_centrality_numpy", nx.path_graph(4), {"beta": {0: 1}}),
        ("laplacian_centrality", nx.path_graph(4), {"nodelist": [0, 0]}),
        ("second_order_centrality", nx.Graph(), {}),
        ("second_order_centrality", nx.Graph([(0, 1), (2, 3)]), {}),
        ("trophic_levels", nx.DiGraph(), {}),
        ("trophic_levels", nx.DiGraph([(0, 1), (1, 0)]), {}),
        ("trophic_differences", nx.DiGraph([(0, 1), (1, 0)]), {}),
        ("trophic_incoherence_parameter", nx.DiGraph([(0, 1), (1, 0)]), {}),
        ("dispersion", nx.path_graph(4), {"u": "missing"}),
        ("prominent_group", nx.path_graph(4), {"k": 1, "C": ["missing"]}),
        ("google_matrix", nx.path_graph(4), {"personalization": {0: 0}}),
    ],
)
def test_extended_analysis_backend_error_matches_reference(name, graph, options):
    with pytest.raises(Exception) as expected:
        getattr(nx, name)(graph, backend="networkx", **options)
    with pytest.raises(type(expected.value)) as actual:
        getattr(nx, name)(graph, backend="franken_networkx", **options)
    assert actual.value.args == expected.value.args


def test_extended_analysis_backend_keeps_standalone_empty_trophic_convention():
    assert fnx.trophic_levels(fnx.DiGraph()) == {}
    with pytest.raises(nx.NetworkXError, match="no basal nodes"):
        nx.trophic_levels(nx.DiGraph(), backend="franken_networkx")


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx", "fnx"])
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph"])
@pytest.mark.parametrize("normalized", [True, False])
def test_extended_analysis_backend_preserves_single_node_katz_robustness(
    owner, graph_class, normalized
):
    graph = getattr(owner, graph_class)()
    graph.add_edge("only", "only", cost=2)

    # Keep the existing br-r37-c1-bp6wk robustness decision through dispatch.
    # For this scalar system, beta / (1 - alpha * A) = 4 / (1 - 0.25 * 2) = 8.
    # Normalization gives 1 instead of reproducing NetworkX's singleton crash.
    actual = nx.katz_centrality_numpy(
        graph,
        alpha=0.25,
        beta={"only": 4},
        normalized=normalized,
        weight="cost",
        backend="franken_networkx",
    )

    assert list(actual) == ["only"]
    assert actual["only"] == pytest.approx(1.0 if normalized else 8.0)
