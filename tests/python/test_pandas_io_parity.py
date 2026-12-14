"""Differential parity for pandas import/export.

Covers ``from_pandas_edgelist``, ``from_pandas_adjacency`` and
``to_pandas_adjacency`` (``to_pandas_edgelist`` already has coverage).

br-r37-c1-6xrz7
"""

from __future__ import annotations

import random

import numpy as np
import pandas as pd
import pytest
import networkx as nx
import franken_networkx as fnx


def _graph_signature(G):
    nodes = sorted(map(str, G.nodes()))
    if G.is_directed():
        edges = sorted(
            (str(u), str(v), tuple(sorted(d.items()))) for u, v, d in G.edges(data=True)
        )
    else:
        edges = sorted(
            (tuple(sorted((str(u), str(v)))), tuple(sorted(d.items())))
            for u, v, d in G.edges(data=True)
        )
    return nodes, edges


def _edge_df(seed):
    rng = random.Random(seed)
    n = rng.randint(4, 7)
    rows = [
        (u, v, rng.randint(1, 9), rng.choice(["x", "y"]))
        for u in range(n)
        for v in range(u + 1, n)
        if rng.random() < 0.4
    ]
    return pd.DataFrame(rows, columns=["src", "dst", "weight", "kind"])


@pytest.mark.parametrize("edge_attr", [True, ["weight", "kind"], "weight"])
@pytest.mark.parametrize("seed", range(30))
def test_from_pandas_edgelist_matches_networkx(edge_attr, seed):
    df = _edge_df(seed)
    fg = fnx.from_pandas_edgelist(df, "src", "dst", edge_attr=edge_attr)
    ng = nx.from_pandas_edgelist(df, "src", "dst", edge_attr=edge_attr)
    assert _graph_signature(fg) == _graph_signature(ng)


@pytest.mark.parametrize("seed", range(20))
def test_from_pandas_edgelist_create_using_matches_networkx(seed):
    df = _edge_df(seed)
    fg = fnx.from_pandas_edgelist(df, "src", "dst", edge_attr="weight",
                                  create_using=fnx.DiGraph)
    ng = nx.from_pandas_edgelist(df, "src", "dst", edge_attr="weight",
                                 create_using=nx.DiGraph)
    assert _graph_signature(fg) == _graph_signature(ng)


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("seed", range(20))
def test_pandas_adjacency_roundtrip_matches_networkx(directed, seed):
    rng = random.Random(seed)
    n = rng.randint(4, 7)
    fnx_cls, nx_cls = (fnx.DiGraph, nx.DiGraph) if directed else (fnx.Graph, nx.Graph)
    fg = fnx_cls()
    ng = nx_cls()
    fg.add_nodes_from(range(n))
    ng.add_nodes_from(range(n))
    for u in range(n):
        for v in range(n):
            if u != v and (directed or u < v) and rng.random() < 0.4:
                w = rng.randint(1, 9)
                fg.add_edge(u, v, weight=w)
                ng.add_edge(u, v, weight=w)
    fadj = fnx.to_pandas_adjacency(fg)
    nadj = nx.to_pandas_adjacency(ng)
    assert fadj.sort_index().sort_index(axis=1).equals(
        nadj.sort_index().sort_index(axis=1)
    )
    fr = fnx.from_pandas_adjacency(fadj, create_using=fnx_cls)
    nr = nx.from_pandas_adjacency(nadj, create_using=nx_cls)
    assert _graph_signature(fr) == _graph_signature(nr)


def test_edgelist_roundtrip_preserves_edges():
    g = fnx.Graph()
    g.add_edge(0, 1, weight=2)
    g.add_edge(1, 2, weight=3)
    df = fnx.to_pandas_edgelist(g)
    back = fnx.from_pandas_edgelist(df, edge_attr=True)
    assert sorted(map(lambda e: tuple(sorted(e)), back.edges())) == sorted(
        map(lambda e: tuple(sorted(e)), g.edges())
    )


_ADJACENCY_GRAPH_NAMES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")


def _pandas_weighted_graph(cls):
    graph = cls()
    graph.add_nodes_from(["gamma", "alpha", "isolate", "beta"])
    graph.add_edge("gamma", "alpha", weight=2, cost=7)
    graph.add_edge("gamma", "beta", weight=0, cost=0)
    graph.add_edge("alpha", "alpha", weight=5, cost=11)
    graph.add_edge("alpha", "beta")
    if graph.is_directed():
        graph.add_edge("beta", "gamma", weight=3, cost=-2)
    if graph.is_multigraph():
        graph.add_edge("gamma", "alpha", weight=4, cost=13)
        graph.add_edge("alpha", "alpha", weight=6, cost=17)
    return graph


def _warm_pandas_conversion_cache(graph):
    nx.relabel_nodes(graph, {}, backend="franken_networkx")
    assert graph.__networkx_cache__.get("backends", {}).get("franken_networkx")


def _pandas_graph_state(graph):
    edges = graph.edges(data=True, keys=True) if graph.is_multigraph() else graph.edges(data=True)
    return list(graph.nodes(data=True)), list(edges), graph.graph


@pytest.mark.parametrize("graph_name", _ADJACENCY_GRAPH_NAMES)
@pytest.mark.parametrize("route", ["owned", "automatic", "backend", "backend-warm"])
@pytest.mark.parametrize(
    "options",
    [
        {},
        {"nodelist": ["beta", "gamma", "alpha"], "weight": "cost",
         "dtype": np.int64, "nonedge": -9, "order": "F"},
        {"weight": None, "dtype": np.uint8, "nonedge": 0},
        {"dtype": object, "nonedge": None, "multigraph_weight": max},
    ],
    ids=["default", "ordered-subset", "unweighted", "object-nonedges"],
)
def test_pandas_adjacency_export_dispatch_preserves_matrix_contract(graph_name, route, options):
    expected_graph = _pandas_weighted_graph(getattr(nx, graph_name))
    graph_module = fnx if route in ("owned", "automatic") else nx
    graph = _pandas_weighted_graph(getattr(graph_module, graph_name))
    if route == "backend-warm":
        _warm_pandas_conversion_cache(graph)
    expected = nx.to_pandas_adjacency(expected_graph, **options)
    if route == "owned":
        actual = fnx.to_pandas_adjacency(graph, **options)
    elif route == "automatic":
        actual = nx.to_pandas_adjacency(graph, **options)
    else:
        actual = nx.to_pandas_adjacency(graph, backend="franken_networkx", **options)
    pd.testing.assert_frame_equal(actual, expected)
    assert actual.to_numpy().flags.f_contiguous == expected.to_numpy().flags.f_contiguous


@pytest.mark.parametrize("graph_name", ["MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("reducer", [sum, min, max])
def test_pandas_adjacency_parallel_weights_after_cached_mutation(graph_name, reducer):
    graph = _pandas_weighted_graph(getattr(nx, graph_name))
    _warm_pandas_conversion_cache(graph)
    graph["gamma"]["alpha"][0]["cost"] = 29
    graph["gamma"]["alpha"][1]["cost"] = -7
    expected = nx.to_pandas_adjacency(graph, weight="cost", multigraph_weight=reducer)
    actual = nx.to_pandas_adjacency(
        graph, weight="cost", multigraph_weight=reducer, backend="franken_networkx"
    )
    pd.testing.assert_frame_equal(actual, expected)


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph"])
def test_pandas_adjacency_zero_edges_and_live_weights_after_cached_mutation(graph_name):
    graph = _pandas_weighted_graph(getattr(nx, graph_name))
    _warm_pandas_conversion_cache(graph)
    graph["gamma"]["alpha"]["weight"] = 23
    expected = nx.to_pandas_adjacency(graph, nonedge=np.nan)
    actual = nx.to_pandas_adjacency(graph, nonedge=np.nan, backend="franken_networkx")
    pd.testing.assert_frame_equal(actual, expected)
    assert actual.loc["gamma", "alpha"] == 23
    assert actual.loc["gamma", "beta"] == 0
    assert np.isnan(actual.loc["gamma", "isolate"])


def _labeled_adjacency_frame():
    labels = [("node", 1), 17, "omega", "isolate"]
    values = np.array([[5, 2, 0, 0], [9, 0, 3, 0], [4, 8, 0, 0], [0, 0, 0, 0]])
    frame = pd.DataFrame(
        values,
        index=pd.Index(labels, name="rows", tupleize_cols=False),
        columns=pd.Index(labels, name="columns", tupleize_cols=False),
    )
    frame = frame[["omega", 17, ("node", 1), "isolate"]]
    frame["discarded"] = 99
    return frame


@pytest.mark.parametrize("graph_name", _ADJACENCY_GRAPH_NAMES)
@pytest.mark.parametrize("route", ["owned", "backend"])
@pytest.mark.parametrize("foreign_constructor", [False, True])
@pytest.mark.parametrize("instance", [False, True])
def test_pandas_adjacency_import_preserves_labels_and_constructor(
    graph_name, route, foreign_constructor, instance
):
    frame = _labeled_adjacency_frame()
    original = frame.copy(deep=True)
    graph_class = getattr(nx if foreign_constructor else fnx, graph_name)
    create_using = graph_class() if instance else graph_class
    if instance:
        create_using.add_edge("old", "content", stale=True)
        create_using.graph["old"] = "metadata"
    expected = nx.from_pandas_adjacency(frame, create_using=getattr(nx, graph_name))
    if route == "owned":
        actual = fnx.from_pandas_adjacency(frame, create_using=create_using)
    else:
        actual = nx.from_pandas_adjacency(
            frame, create_using=create_using, backend="franken_networkx"
        )
    if instance:
        assert actual is create_using
    assert type(actual) is graph_class
    assert _pandas_graph_state(actual) == _pandas_graph_state(expected)
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("dtype", [np.int64, np.uint64, np.float64, np.complex128, np.bool_])
def test_pandas_adjacency_backend_roundtrip_preserves_numeric_types(dtype):
    frame = pd.DataFrame(np.array([[1, 2], [2, 0]], dtype=dtype), index=["b", "a"], columns=["b", "a"])
    expected = nx.from_pandas_adjacency(frame)
    actual = nx.from_pandas_adjacency(frame, backend="franken_networkx")
    assert type(actual) is fnx.Graph
    assert _pandas_graph_state(actual) == _pandas_graph_state(expected)
    actual_weights = [data["weight"] for *_, data in actual.edges(data=True)]
    expected_weights = [data["weight"] for *_, data in expected.edges(data=True)]
    assert [type(value) for value in actual_weights] == [type(value) for value in expected_weights]
    pd.testing.assert_frame_equal(
        nx.to_pandas_adjacency(actual, dtype=dtype),
        nx.to_pandas_adjacency(expected, dtype=dtype),
    )


@pytest.mark.parametrize("route", ["owned", "backend"])
@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame([[0, 1], [1, 0]], index=["a", "b"], columns=["a", "missing"]),
        pd.DataFrame([[0, 1, 2], [3, 0, 4]], index=["a", "b"], columns=["a", "a", "b"]),
        pd.DataFrame([[0, object()], [0, 0]], index=["a", "b"], columns=["a", "b"]),
    ],
    ids=["missing-column", "duplicate-column", "object-dtype"],
)
def test_pandas_adjacency_import_errors_and_partial_clear_match_networkx(route, frame):
    expected_graph = nx.Graph([(0, 1)])
    actual_graph = fnx.Graph([(0, 1)])
    with pytest.raises(Exception) as expected:
        nx.from_pandas_adjacency(frame, create_using=expected_graph)
    with pytest.raises(type(expected.value)) as actual:
        if route == "owned":
            fnx.from_pandas_adjacency(frame, create_using=actual_graph)
        else:
            nx.from_pandas_adjacency(
                frame, create_using=actual_graph, backend="franken_networkx"
            )
    assert actual.value.args == expected.value.args
    assert _pandas_graph_state(actual_graph) == _pandas_graph_state(expected_graph)


@pytest.mark.parametrize("route", ["owned", "backend"])
@pytest.mark.parametrize("kind", ["integer", "mapping", "clear-only"])
def test_pandas_adjacency_rejects_invalid_constructor_before_mutation(route, kind):
    events = []

    class ClearOnly:
        def clear(self):
            events.append("clear")

    create_using = {"integer": 42, "mapping": {"keep": 7}, "clear-only": ClearOnly()}[kind]
    frame = pd.DataFrame([[0, 2], [2, 0]])
    with pytest.raises(TypeError) as expected:
        nx.from_pandas_adjacency(frame, create_using=create_using)
    with pytest.raises(TypeError) as actual:
        if route == "owned":
            fnx.from_pandas_adjacency(frame, create_using=create_using)
        else:
            nx.from_pandas_adjacency(frame, create_using=create_using, backend="franken_networkx")
    assert actual.value.args == expected.value.args
    assert events == []
    if kind == "mapping":
        assert create_using == {"keep": 7}


@pytest.mark.parametrize("operation", ["constructor", "reducer"])
def test_pandas_adjacency_backend_preserves_provider_exception_identity(operation):
    error = nx.NetworkXNotImplemented("caller owns this exception")
    if operation == "constructor":
        class Constructor:
            def __new__(cls):
                raise error

        call = lambda: nx.from_pandas_adjacency(
            pd.DataFrame([[0]]), create_using=Constructor, backend="franken_networkx"
        )
    else:
        graph = _pandas_weighted_graph(nx.MultiDiGraph)
        _warm_pandas_conversion_cache(graph)

        def reducer(values):
            raise error

        call = lambda: nx.to_pandas_adjacency(
            graph, multigraph_weight=reducer, backend="franken_networkx"
        )
    with pytest.raises(nx.NetworkXNotImplemented) as actual:
        call()
    assert actual.value is error


def test_pandas_adjacency_backend_reads_mutating_nodelist_in_public_order():
    def run(backend):
        graph = _pandas_weighted_graph(nx.DiGraph)
        if backend:
            _warm_pandas_conversion_cache(graph)
        events = []

        class Nodes:
            def __len__(self):
                events.append("len")
                return 4

            def __iter__(self):
                events.append("iter")
                graph["gamma"]["alpha"]["cost"] += 1
                return iter(["beta", "gamma", "isolate", "alpha"])

        kwargs = {"backend": "franken_networkx"} if backend else {}
        result = nx.to_pandas_adjacency(graph, nodelist=Nodes(), weight="cost", **kwargs)
        return result, events, graph["gamma"]["alpha"]["cost"]

    expected, expected_events, expected_weight = run(False)
    actual, actual_events, actual_weight = run(True)
    pd.testing.assert_frame_equal(actual, expected)
    assert actual_events == expected_events
    assert actual_weight == expected_weight


@pytest.mark.parametrize("nodelist", [["gamma", "gamma"], ["missing"], iter(["gamma"])])
def test_pandas_adjacency_backend_nodelist_errors_match_networkx(nodelist):
    graph = _pandas_weighted_graph(nx.Graph)
    _warm_pandas_conversion_cache(graph)
    with pytest.raises(Exception) as expected:
        nx.to_pandas_adjacency(graph, nodelist=nodelist)
    with pytest.raises(type(expected.value)) as actual:
        nx.to_pandas_adjacency(graph, nodelist=nodelist, backend="franken_networkx")
    assert actual.value.args == expected.value.args
