"""BackendInterface.convert_from_nx honours networkx's attribute hints (sfq4w.2).

networkx tells a backend which attributes a dispatched algorithm reads
(``edge_attrs`` / ``node_attrs`` as {name: default}) or that it keeps all of
them (``preserve_*_attrs``). fnx copied every attribute dict regardless, and
walked the adjacency in Python; that was most of the backend-mode conversion
toll. The conversion must still keep node order and every node's neighbor
order exactly, since algorithms break ties by them.
"""

import copy
import gc
import pickle
import random
import weakref
from decimal import Decimal
from fractions import Fraction

import networkx as nx
import pytest

import franken_networkx as fnx
from franken_networkx._fnx import nx_adjacency_edge_batch
from franken_networkx.backend import (
    BackendInterface,
    _nx_to_fnx_for_dispatch,
    _topo_emit_edges_by_adj,
)
from franken_networkx.readwrite import _from_nx_graph

CLASSES = ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"]


def _churned(cls, seed):
    """A graph whose adjacency order is NOT its edge-list order: edges added in
    random orientation, some removed and re-added, self-loops, attributes."""
    rng = random.Random(seed)
    g = getattr(nx, cls)()
    g.graph["name"] = f"g{seed}"
    n = rng.randint(1, 30)
    for i in rng.sample(range(n), n):
        g.add_node(i, color=rng.choice(["r", "g"]), size=i)
    for _ in range(rng.randint(0, 4 * n)):
        u, v = rng.randrange(n), rng.randrange(n)
        data = {}
        if rng.random() < 0.7:
            data["weight"] = rng.randint(1, 9)
        if rng.random() < 0.3:
            data["label"] = "x"
        g.add_edge(u, v, **data)
    for u, v in rng.sample(list(g.edges()), len(g.edges()) // 4):
        if g.has_edge(u, v):
            g.remove_edge(u, v)
    for _ in range(n // 2):
        u, v = rng.randrange(n), rng.randrange(n)
        g.add_edge(v, u, weight=1)
    return g


def _shape(g):
    adj = [(repr(u), [repr(v) for v in g.adj[u]]) for u in g]
    if g.is_multigraph():
        edges = [(repr(u), repr(v), repr(k), sorted(d.items())) for u, v, k, d in g.edges(keys=True, data=True)]
    else:
        edges = [(repr(u), repr(v), sorted(d.items())) for u, v, d in g.edges(data=True)]
    nodes = [(repr(n), sorted(d.items())) for n, d in g.nodes(data=True)]
    pred = [(repr(u), [repr(v) for v in g.pred[u]]) for u in g] if g.is_directed() else None
    return type(g).__name__, dict(g.graph), nodes, adj, edges, pred


def _convert_preserving_attrs(graph, converter):
    if converter == "readwrite":
        return _from_nx_graph(graph)
    return BackendInterface.convert_from_nx(graph, preserve_all_attrs=True)


@pytest.mark.parametrize("cls", ["Graph", "DiGraph"])
def test_native_edge_order_equals_the_python_helper(cls):
    for seed in range(200):
        g = _churned(cls, seed)
        native = [(u, v) for u, v, *_ in nx_adjacency_edge_batch(g._adj, g.is_directed())]
        assert native == list(_topo_emit_edges_by_adj(g)), seed


@pytest.mark.parametrize("cls", CLASSES)
def test_preserving_everything_equals_the_full_converter(cls):
    for seed in range(120):
        g = _churned(cls, seed)
        hinted = _nx_to_fnx_for_dispatch(
            g,
            edge_attrs=None,
            node_attrs=None,
            preserve_edge_attrs=True,
            preserve_node_attrs=True,
            preserve_graph_attrs=True,
        )
        # Compare with the actual source as well: both converters previously
        # lost the same predecessor/multigraph-neighbor ordering.
        assert _shape(hinted) == _shape(g), seed
        assert _shape(_from_nx_graph(g)) == _shape(g), seed


@pytest.mark.parametrize("converter", ["backend", "readwrite"])
@pytest.mark.parametrize("cls", ["DiGraph", "MultiDiGraph"])
def test_conversion_preserves_reverse_traversal_and_shortest_path_ties(cls, converter):
    graph = getattr(nx, cls)()
    graph.add_nodes_from([0, 1, 2, 5])
    graph.add_edges_from([(5, 2), (0, 2), (1, 0), (1, 5)])
    converted = _convert_preserving_attrs(graph, converter)

    assert list(graph.pred[2]) == [5, 0]
    assert list(converted.pred[2]) == [5, 0]
    assert list(fnx.bfs_edges(converted, 2, reverse=True)) == list(
        nx.bfs_edges(graph, 2, reverse=True)
    )
    expected = nx.bidirectional_shortest_path(graph, 1, 2)
    assert expected == [1, 5, 2]
    assert fnx.bidirectional_shortest_path(converted, 1, 2) == expected
    assert fnx.shortest_path(converted, 1, 2) == expected


@pytest.mark.parametrize("cls", ["DiGraph", "MultiDiGraph"])
def test_dispatched_reverse_traversal_and_shortest_path_keep_source_order(cls):
    graph = getattr(nx, cls)()
    graph.add_nodes_from([0, 1, 2, 5])
    graph.add_edges_from([(5, 2), (0, 2), (1, 0), (1, 5)])
    assert nx.bidirectional_shortest_path(
        graph, 1, 2, backend="franken_networkx"
    ) == nx.bidirectional_shortest_path(graph, 1, 2)
    assert list(nx.bfs_edges(graph, 2, reverse=True, backend="franken_networkx")) == list(
        nx.bfs_edges(graph, 2, reverse=True)
    )


@pytest.mark.parametrize("converter", ["backend", "readwrite"])
@pytest.mark.parametrize("cls", CLASSES)
def test_conversion_keeps_shallow_attributes_and_parallel_edge_keys(cls, converter):
    graph = getattr(nx, cls)()
    graph_payload, node_payload, edge_payload = [], [], []
    graph.graph["payload"] = graph_payload
    graph.add_nodes_from(["a", "b", "c", "d", "isolated"])
    graph.nodes["d"]["payload"] = node_payload
    key_one = tuple(["parallel", 1])
    key_two = tuple(["parallel", 2])
    edges = [("c", "d"), ("a", "d"), ("b", "d"), ("d", "d")]
    for u, v in edges:
        attrs = {"weight": 3, "payload": edge_payload}
        if graph.is_multigraph():
            graph.add_edge(u, v, key=key_one, **attrs)
            graph.add_edge(u, v, key=key_two, **attrs)
        else:
            graph.add_edge(u, v, **attrs)

    converted = _convert_preserving_attrs(graph, converter)
    assert _shape(converted) == _shape(graph)
    assert converted.graph is not graph.graph
    assert converted.graph["payload"] is graph_payload
    assert converted.nodes["d"] is not graph.nodes["d"]
    assert converted.nodes["d"]["payload"] is node_payload
    for u, v in edges:
        if graph.is_multigraph():
            keys = list(converted[u][v])
            assert len(keys) == 2
            assert keys[0] is key_one
            assert keys[1] is key_two
            original_attrs, converted_attrs = graph[u][v][key_one], converted[u][v][key_one]
        else:
            original_attrs, converted_attrs = graph[u][v], converted[u][v]
        assert converted_attrs is not original_attrs
        assert converted_attrs["payload"] is edge_payload
        converted_attrs["changed"] = True
        assert "changed" not in original_attrs
    if not graph.is_directed():
        assert list(fnx.bfs_edges(converted, "d")) == list(nx.bfs_edges(graph, "d"))


@pytest.mark.parametrize("converter", ["backend", "readwrite"])
@pytest.mark.parametrize("cls", CLASSES)
def test_conversion_preserves_empty_and_isolated_graphs(cls, converter):
    graph = getattr(nx, cls)()
    assert _shape(_convert_preserving_attrs(graph, converter)) == _shape(graph)
    graph.add_nodes_from(["second", "first"])
    assert _shape(_convert_preserving_attrs(graph, converter)) == _shape(graph)


@pytest.mark.parametrize("cls", CLASSES)
def test_hints_carry_only_what_networkx_asks_for(cls):
    g = _churned(cls, 7)
    assert any(d for *_, d in g.edges(data=True)) and any(d for _, d in g.nodes(data=True))
    full = _shape(_from_nx_graph(g))

    bare = BackendInterface.convert_from_nx(g)
    shape = _shape(bare)
    assert shape[3] == full[3]  # every node's neighbor order is kept
    assert all(not d for *_, d in shape[4]) and all(not d for _, d in shape[2])
    assert shape[1] == {}
    # the old converter carried everything: the hint is what drops it
    assert any(d for *_, d in full[4])

    weighted = BackendInterface.convert_from_nx(g, edge_attrs={"weight": 1})
    for *_, d in weighted.edges(data=True):
        assert set(d) == {"weight"}  # missing weights filled with the default
    present = BackendInterface.convert_from_nx(g, edge_attrs={"weight": None})
    for u, v, *rest in present.edges(data=True, keys=True) if g.is_multigraph() else present.edges(data=True):
        assert set(rest[-1]) <= {"weight"}
    assert sum("weight" in d for *_, d in present.edges(data=True)) == sum(
        "weight" in d for *_, d in g.edges(data=True)
    )

    colored = BackendInterface.convert_from_nx(g, node_attrs={"color": None}, preserve_graph_attrs=True)
    assert [d for _, d in colored.nodes(data=True)] == [{"color": d["color"]} for _, d in g.nodes(data=True)]
    assert dict(colored.graph) == dict(g.graph)


def test_views_and_subclasses_keep_the_full_conversion():
    g = _churned("Graph", 3)

    class Sub(nx.Graph):
        pass

    sub = Sub(g)
    view = g.subgraph(list(g)[: len(g) // 2])
    for graph in (sub, view):
        converted = _nx_to_fnx_for_dispatch(
            graph,
            edge_attrs=None,
            node_attrs=None,
            preserve_edge_attrs=True,
            preserve_node_attrs=True,
            preserve_graph_attrs=True,
        )
        assert _shape(converted)[2:] == _shape(_from_nx_graph(graph))[2:]


@pytest.mark.parametrize("cls", ["Graph", "DiGraph"])
def test_dispatched_results_still_equal_networkx(cls):
    for seed in range(20):
        g = _churned(cls, seed)
        source = next(iter(g))
        assert nx.single_source_shortest_path_length(
            g, source, backend="franken_networkx"
        ) == nx.single_source_shortest_path_length(g, source)
        assert nx.single_source_dijkstra_path_length(
            g, source, backend="franken_networkx"
        ) == nx.single_source_dijkstra_path_length(g, source)
        assert list(nx.bfs_edges(g, source, backend="franken_networkx")) == list(nx.bfs_edges(g, source))


# should_run's ski rental (sfq4w.2 part 2): a cheap kernel's first calls on a
# graph run in networkx (a cold conversion costs more than networkx's own
# run); the call that brings the graph's accumulated share of a conversion to
# one converts, and the cached conversion serves every later call.

from franken_networkx.backend import _CONVERT_AFTER_USES, _RENT_KEY


def _fresh():
    return nx.barabasi_albert_graph(200, 3, seed=5)


def test_a_cheap_kernel_declines_until_its_calls_pay_for_a_conversion():
    g = _fresh()
    k = _CONVERT_AFTER_USES["bfs_tree"]
    verdicts = [BackendInterface.should_run("bfs_tree", (g, 0), {}) for _ in range(k)]
    assert all(isinstance(v, str) for v in verdicts[:-1]), verdicts
    assert verdicts[-1] is True
    g.add_edge(0, 199)  # networkx clears the cache, and the running total with it
    assert _RENT_KEY not in g.__networkx_cache__
    assert isinstance(BackendInterface.should_run("bfs_tree", (g, 0), {}), str)


def test_calls_of_different_kernels_share_the_graph_s_total():
    g = _fresh()
    pagerank, core = 1 / _CONVERT_AFTER_USES["pagerank"], 1 / _CONVERT_AFTER_USES["core_number"]
    assert 2 * pagerank < 1.0 <= 2 * pagerank + core  # two pageranks, then core_number pays
    assert isinstance(BackendInterface.should_run("pagerank", (g,), {}), str)
    assert isinstance(BackendInterface.should_run("pagerank", (g,), {}), str)
    assert BackendInterface.should_run("core_number", (g,), {}) is True


def test_kernels_that_never_pay_and_heavy_kernels():
    g = _fresh()
    assert all(isinstance(BackendInterface.should_run("has_path", (g, 0, 1), {}), str) for _ in range(50))
    assert "betweenness_centrality" not in _CONVERT_AFTER_USES
    assert BackendInterface.should_run("betweenness_centrality", (g,), {}) is True


def test_a_cached_conversion_means_run_and_no_caching_means_decline():
    g = _fresh()
    nx.bfs_tree(g, 0, backend="franken_networkx")  # an explicit backend converts and caches
    assert g.__networkx_cache__["backends"]["franken_networkx"]
    assert BackendInterface.should_run("connected_components", (g,), {}) is True
    h = _fresh()
    h.__networkx_cache__ = None
    assert isinstance(BackendInterface.should_run("bfs_tree", (h, 0), {}), str)


def test_backend_priority_runs_networkx_until_the_conversion_pays():
    g = _fresh()
    saved = list(nx.config.backend_priority.algos)
    nx.config.backend_priority.algos = ["franken_networkx"]
    try:
        # core_number returns a dict, so networkx takes it from the algos list
        # (graph-returning functions use backend_priority.generators).
        k = _CONVERT_AFTER_USES["core_number"]
        for i in range(k - 1):
            assert nx.core_number(g) == nx.core_number(g, backend="networkx")
            assert not g.__networkx_cache__.get("backends", {}).get("franken_networkx"), i
        assert nx.core_number(g) == nx.core_number(g, backend="networkx")
        assert g.__networkx_cache__["backends"]["franken_networkx"]
    finally:
        nx.config.backend_priority.algos = saved


def test_every_threshold_names_a_function_fnx_dispatches():
    from franken_networkx.backend import _SUPPORTED_ALGORITHMS

    assert set(_CONVERT_AFTER_USES) <= set(_SUPPORTED_ALGORITHMS)
    assert all(k is None or (isinstance(k, int) and k >= 2) for k in _CONVERT_AFTER_USES.values())


def test_a_declined_pagerank_does_not_convert_through_its_nested_dispatch():
    # networkx's pagerank dispatches to_scipy_sparse_array itself; before that
    # entry existed, the nested call converted the graph on the first pagerank.
    g = _fresh()
    saved = list(nx.config.backend_priority.algos)
    nx.config.backend_priority.algos = ["franken_networkx"]
    try:
        assert nx.pagerank(g) == nx.pagerank(g, backend="networkx")
        assert not g.__networkx_cache__.get("backends", {}).get("franken_networkx")
    finally:
        nx.config.backend_priority.algos = saved


def _warm_live_input_cache(graph, monkeypatch):
    """Prime a reusable attribute-preserving conversion through public dispatch."""
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    assert set(nx.relabel_nodes(graph, {}, backend="franken_networkx")) == set(graph)
    assert graph.__networkx_cache__["backends"]["franken_networkx"]
    convert_from_nx = BackendInterface.convert_from_nx

    def unexpected_conversion(*args, **kwargs):
        pytest.fail("the already cached compatible graph must be reused")

    monkeypatch.setattr(BackendInterface, "convert_from_nx", unexpected_conversion)
    return convert_from_nx



@pytest.mark.parametrize("algorithm", ["clustering", "average_clustering"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("nodes", [None, [0, 2]])
@pytest.mark.parametrize("call_style", ["keyword", "positional", "automatic"])
def test_backend_clustering_keeps_directional_view_weights(
    algorithm, cached, nodes, call_style, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    source = nx.DiGraph()
    source.add_weighted_edges_from(
        [(0, 1, 1), (1, 0, 9), (1, 2, 2), (2, 1, 8), (2, 0, 3), (0, 2, 7)]
    )
    graph = source.to_undirected(as_view=True)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]

    received = []
    function = backend_module._SUPPORTED_ALGORITHMS[algorithm]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, algorithm, record_input)
    if call_style == "automatic":
        monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])

    operation = getattr(nx, algorithm)
    for reverse_weight in (9, 4):
        # A directed source and its undirected view share live dictionaries.
        # Editing one reciprocal weight must not overwrite the other endpoint.
        source[1][0]["weight"] = reverse_weight
        with monkeypatch.context() as oracle_patch:
            # average_clustering calls clustering internally. Keep that
            # oracle call in NetworkX even when testing automatic dispatch.
            oracle_patch.setattr(nx.config.backend_priority, "algos", [])
            expected = operation(
                graph, nodes=nodes, weight="weight", backend="networkx"
            )
        if call_style == "positional":
            actual = operation(graph, nodes, "weight", backend="franken_networkx")
        elif call_style == "automatic":
            actual = operation(graph, nodes=nodes, weight="weight")
        else:
            actual = operation(
                graph, nodes=nodes, weight="weight", backend="franken_networkx"
            )
        assert actual == expected
        assert received[-1] is graph
        assert not graph.__networkx_cache__.get("backends")
    assert len(received) == 2


@pytest.mark.parametrize("algorithm", ["clustering", "average_clustering"])
@pytest.mark.parametrize("class_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("weight", [None, "weight"])
def test_backend_clustering_retains_plain_native_conversion(
    algorithm, class_name, cached, weight, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = getattr(nx, class_name)()
    graph.add_weighted_edges_from(
        [(0, 1, 2), (1, 2, 3), (2, 0, 4), (2, 3, 1), (3, 1, 2)]
    )
    operation = getattr(nx, algorithm)
    expected = operation(graph, weight=weight, backend="networkx")
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]

    received = []
    function = backend_module._SUPPORTED_ALGORITHMS[algorithm]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, algorithm, record_input)
    actual = operation(graph, weight=weight, backend="franken_networkx")
    assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12)
    assert len(received) == 1
    assert type(received[0]) is getattr(fnx, class_name)
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("algorithm", ["clustering", "average_clustering"])
@pytest.mark.parametrize("class_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("cached", [False, True])
def test_backend_clustering_preserves_size_provider_mutations(
    algorithm, class_name, cached, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])

    def run(backend):
        graph = getattr(nx, class_name)()
        graph.add_weighted_edges_from(
            [(0, 1, 1), (1, 2, 2), (2, 0, 3)], weight="cost"
        )
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"]["franken_networkx"]
        events = []
        count_edges = graph.number_of_edges

        def number_of_edges():
            events.append("count")
            graph[1][2]["cost"] = 9
            return count_edges()

        graph.number_of_edges = number_of_edges
        result = getattr(nx, algorithm)(
            graph, weight="cost", backend=backend
        )
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return result, events, graph[1][2]["cost"]

    expected = run("networkx")
    assert expected[1] == ["count"] and expected[2] == 9
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("algorithm", ["clustering", "average_clustering"])
@pytest.mark.parametrize("class_name", ["MultiGraph", "MultiDiGraph"])
def test_backend_clustering_preserves_multigraph_rejection(
    algorithm, class_name
):
    graph = getattr(nx, class_name)([(0, 1), (1, 2), (2, 0)])
    operation = getattr(nx, algorithm)
    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        operation(graph, backend="networkx")
    with pytest.raises(nx.NetworkXNotImplemented) as actual:
        operation(graph, backend="franken_networkx")
    assert str(actual.value) == str(expected.value)


def _degree_connectivity_backend_graph(cls_name="Graph"):
    graph = getattr(nx, cls_name)()
    graph.add_nodes_from(range(4))
    graph.add_edge(0, 1, cost=1)
    graph.add_edge(1, 2, cost=10)
    graph.add_edge(2, 3, cost=1)
    return graph


def _group_centrality_backend_graph(cls_name):
    graph = getattr(nx, cls_name)()
    for u, v, cost in [(0, 1, 2), (1, 2, 3), (2, 3, 1), (3, 4, 4), (4, 0, 5), (0, 2, 8)]:
        if graph.is_multigraph():
            key = graph.add_edge(u, v, cost=cost)
            graph[u][v][key][None] = cost
        else:
            graph.add_edge(u, v, cost=cost)
            graph[u][v][None] = cost
    if graph.is_multigraph():
        graph.add_edge(0, 1, key="parallel", cost=7)
        graph[0][1]["parallel"][None] = 7
    return graph


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("weight", [None, "cost"])
@pytest.mark.parametrize("algorithm", ["group_betweenness_centrality", "group_closeness_centrality"])
def test_backend_group_centrality_reads_original_weights(
    cached, cls_name, weight, algorithm, monkeypatch
):
    graph = _group_centrality_backend_graph(cls_name)
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    attrs = graph[1][2][0] if graph.is_multigraph() else graph[1][2]
    attrs["cost"] = attrs[None] = 13
    function = getattr(nx, algorithm)
    expected = function(graph, [1, 3], weight=weight, backend="networkx")
    actual = function(graph, [1, 3], weight=weight, backend="franken_networkx")
    assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12)
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("filtered", [False, True])
@pytest.mark.parametrize("algorithm", ["group_betweenness_centrality", "group_closeness_centrality"])
def test_backend_group_centrality_keeps_callback_dictionaries(
    cached, cls_name, filtered, algorithm, monkeypatch
):
    def run(backend):
        graph = _group_centrality_backend_graph(cls_name)
        work = graph.subgraph(list(graph)) if filtered else graph
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(work, monkeypatch)
        events = []

        def weight(u, v, data):
            later = graph[1][2][0] if graph.is_multigraph() else graph[1][2]
            later["cost"] = 1
            attributes = list(data.values()) if graph.is_multigraph() else [data]
            for attrs in attributes:
                attrs["reads"] = attrs.get("reads", 0) + 1
            values = tuple(attrs["cost"] for attrs in attributes)
            events.append((u, v, values))
            return min(values)

        value = getattr(nx, algorithm)(work, [1, 3], weight=weight, backend=backend)
        if backend == "franken_networkx":
            assert not work.__networkx_cache__.get("backends")
        if graph.is_multigraph():
            attrs = [(u, v, k, dict(data)) for u, v, k, data in graph.edges(keys=True, data=True)]
        else:
            attrs = [(u, v, dict(data)) for u, v, data in graph.edges(data=True)]
        return value, events, attrs

    expected = run("networkx")
    actual = run("franken_networkx")
    assert actual[0] == pytest.approx(expected[0], rel=1e-12, abs=1e-12)
    assert actual[1:] == expected[1:]


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("algorithm", ["group_betweenness_centrality", "group_closeness_centrality"])
def test_backend_group_centrality_clears_cache_after_callback_error(
    cached, algorithm, monkeypatch
):
    graph = _group_centrality_backend_graph("Graph")
    if cached:
        _warm_live_input_cache(graph, monkeypatch)

    def failing_weight(u, v, data):
        graph[1][2]["cost"] = 19
        raise RuntimeError("group weight failed")

    with pytest.raises(RuntimeError, match="group weight failed"):
        getattr(nx, algorithm)(
            graph, [1, 3], weight=failing_weight, backend="franken_networkx"
        )
    assert graph[1][2]["cost"] == 19
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("algorithm", ["group_betweenness_centrality", "group_closeness_centrality"])
def test_backend_group_centrality_preserves_group_iteration(cached, algorithm, monkeypatch):
    def run(backend):
        graph = _group_centrality_backend_graph("Graph")
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        events = []

        class Group:
            def __iter__(self):
                events.append("select")
                graph.add_edge(1, 4, cost=1)
                yield 1
                yield 3

        result = getattr(nx, algorithm)(graph, Group(), backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return result, events, list(graph.edges())

    expected = run("networkx")
    actual = run("franken_networkx")
    assert actual[0] == pytest.approx(expected[0], rel=1e-12, abs=1e-12)
    assert actual[1:] == expected[1:]


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("view_kind", ["undirected", "filtered", "reverse"])
@pytest.mark.parametrize("algorithm", ["average_degree_connectivity", "average_neighbor_degree"])
def test_backend_degree_connectivity_keeps_live_view_rows(cached, view_kind, algorithm, monkeypatch):
    root = nx.DiGraph()
    for u, v, cost in [(0, 1, 2), (1, 0, 10), (0, 2, 1), (2, 0, 1), (1, 3, 1), (1, 4, 1)]:
        root.add_edge(u, v, cost=cost)
    if view_kind == "reverse":
        graph = root.reverse(copy=False)
    else:
        graph = root.to_undirected(as_view=True)
        if view_kind == "filtered":
            graph = graph.subgraph([0, 1, 2, 3])
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    root[1][0]["cost"] = 13
    function = getattr(nx, algorithm)
    expected = function(graph, weight="cost", backend="networkx")
    actual = function(graph, weight="cost", backend="franken_networkx")
    assert list(actual.items()) == list(expected.items())


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("value", [Decimal("1.5"), Fraction(3, 2), 10**400])
@pytest.mark.parametrize("nodes", [None, 1])
def test_backend_degree_connectivity_keeps_exact_numeric_domains(cached, cls_name, value, nodes, monkeypatch):
    graph = _degree_connectivity_backend_graph(cls_name)
    graph[0][1]["cost"] = value
    graph[1][2]["cost"] = value * 2
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    expected = nx.average_degree_connectivity(graph, nodes=nodes, weight="cost", backend="networkx")
    actual = nx.average_degree_connectivity(graph, nodes=nodes, weight="cost", backend="franken_networkx")
    assert list(actual.items()) == list(expected.items())
    assert [type(value) for value in actual.values()] == [type(value) for value in expected.values()]


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
def test_backend_degree_connectivity_observes_numeric_mutations(cached, cls_name, monkeypatch):
    def run(backend):
        graph = _degree_connectivity_backend_graph(cls_name)
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        events = []

        class MutatingWeight:
            def __mul__(self, degree):
                events.append(degree)
                graph[1][2]["cost"] = 2
                return degree

            def __radd__(self, value):
                return value + 1

        graph[0][1]["cost"] = MutatingWeight()
        result = nx.average_degree_connectivity(
            graph, "in+out", "in+out", None, "cost", backend=backend
        )
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return list(result.items()), events, graph[1][2]["cost"]

    expected = run("networkx")
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("weighted", [False, True])
@pytest.mark.parametrize("algorithm", ["average_degree_connectivity", "average_neighbor_degree"])
def test_backend_degree_connectivity_observes_selector_mutations(cached, weighted, algorithm, monkeypatch):
    def run(backend):
        graph = _degree_connectivity_backend_graph()
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        events = []

        class Nodes:
            def __iter__(self):
                events.append("select")
                if weighted:
                    graph[1][2]["cost"] = 2
                else:
                    graph.add_edge(0, 2)
                yield 0
                yield 1
                yield 2

        result = getattr(nx, algorithm)(
            graph, nodes=Nodes(), weight="cost" if weighted else None, backend=backend
        )
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return list(result.items()), events

    expected = run("networkx")
    assert expected[1] == ["select"]
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("provider", ["degree", "neighbors", "attributes"])
def test_backend_degree_connectivity_keeps_graph_providers(cached, provider, monkeypatch):
    def run(backend):
        graph = _degree_connectivity_backend_graph()
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        events = []
        if provider == "degree":
            original = graph.degree

            def degree(nbunch=None, weight=None):
                events.append((type(nbunch).__name__, weight))
                graph[1][2]["cost"] = 2
                return original(nbunch, weight=weight)

            graph.degree = degree
        elif provider == "neighbors":
            original = graph.neighbors

            def neighbors(node):
                events.append(node)
                graph[1][2]["cost"] = 2
                return original(node)

            graph.neighbors = neighbors
        else:
            class Attributes(dict):
                def get(self, key, default=None):
                    events.append(key)
                    graph[1][2]["cost"] = 2
                    return super().get(key, default)

            graph._adj[0][1] = graph._adj[1][0] = Attributes(cost=1)
        result = nx.average_degree_connectivity(graph, weight="cost", backend=backend)
        return list(result.items()), events

    expected = run("networkx")
    assert expected[1]
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("weight", [None, "cost"])
@pytest.mark.parametrize("nodes", [None, [0, 1, 2]])
@pytest.mark.parametrize("algorithm", ["average_degree_connectivity", "average_neighbor_degree"])
def test_backend_degree_connectivity_reuses_plain_native_input(cached, cls_name, weight, nodes, algorithm, monkeypatch):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = _degree_connectivity_backend_graph(cls_name)
    kwargs = dict(nodes=nodes, weight=weight)
    expected = getattr(nx, algorithm)(graph, **kwargs, backend="networkx")
    # Ordinary cached public views must still qualify for native conversion.
    list(graph.degree)
    list(graph.nodes)
    list(graph.adj)
    if graph.is_directed():
        list(graph.in_degree)
        list(graph.out_degree)
        list(graph.pred)
        list(graph.succ)
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    function = backend_module._SUPPORTED_ALGORITHMS[algorithm]
    received = []

    @wraps(function)
    def record_input(*args, **options):
        received.append(args[0] if args else options["G"])
        return function(*args, **options)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, algorithm, record_input)
    for _ in range(2):
        assert list(getattr(nx, algorithm)(graph, **kwargs, backend="franken_networkx").items()) == list(expected.items())
    assert type(received[0]) is getattr(fnx, cls_name)
    assert received[0] is received[1]
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
def test_backend_neighbor_degree_keeps_mutating_attribute_readers(cached, cls_name, monkeypatch):
    def run(backend):
        graph = _degree_connectivity_backend_graph(cls_name)
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        events = []

        class Attributes(dict):
            def get(self, key, default=None):
                events.append(key)
                graph[1][2]["cost"] = 2
                return super().get(key, default)

        attrs = Attributes(cost=1)
        graph._adj[0][1] = attrs
        if graph.is_directed():
            graph._pred[1][0] = attrs
        else:
            graph._adj[1][0] = attrs
        result = nx.average_neighbor_degree(graph, weight="cost", backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return list(result.items()), events, graph[1][2]["cost"]

    expected = run("networkx")
    assert expected[1] and expected[2] == 2
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
def test_backend_neighbor_degree_discards_mutated_conversions_on_error(cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=2)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")

    class Nodes:
        def __iter__(self):
            assert nx.dijkstra_path_length(graph, 0, 1, backend="franken_networkx") == 2
            assert graph.__networkx_cache__["backends"]["franken_networkx"]
            graph[0][1]["weight"] = 9
            raise RuntimeError("node selector stopped after a live write")

    with pytest.raises(RuntimeError, match="node selector stopped after a live write"):
        nx.average_neighbor_degree(
            graph, nodes=Nodes(), weight="weight", backend="franken_networkx"
        )
    assert not graph.__networkx_cache__.get("backends")
    assert nx.dijkstra_path_length(graph, 0, 1, backend="franken_networkx") == 9


@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("call_style", ["keyword", "positional", "automatic"])
def test_backend_greedy_color_preserves_strategy_graph_and_feedback(
    cls_name, cached, call_style, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_nodes_from([2, 0, 1])
        graph.add_edge(1, 0, label="original")
        graph.graph["label"] = "caller"
        graph.nodes[0]["priority"] = 7
        edge = graph[1][0][0] if graph.is_multigraph() else graph[1][0]
        trace = []
        feedback = []
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)

        def strategy(current, colors):
            assert current is graph
            assert current.graph is graph.graph
            assert current.nodes[0] is graph.nodes[0]
            assert (current[1][0][0] if current.is_multigraph() else current[1][0]) is edge
            feedback.append(colors)
            trace.append(("start", current.graph["label"], current.nodes[0]["priority"]))
            yield 0
            trace.append(("first", list(colors.items())))
            current.add_edges_from([(2, 0), (2, 1)])
            yield 1
            trace.append(("second", list(colors.items())))
            yield 2
            trace.append(("finished", list(colors.items())))

        if call_style == "automatic" and backend == "franken_networkx":
            monkeypatch.setattr(nx.config.backend_priority, "algos", [backend])
            result = nx.greedy_color(graph, strategy=strategy)
        elif call_style == "positional":
            result = nx.greedy_color(graph, strategy, backend=backend)
        else:
            result = nx.greedy_color(graph, strategy=strategy, backend=backend)
        assert result is feedback[0]
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return list(result.items()), trace, list(graph.edges())

    expected = run("networkx")
    assert expected[0] == [(0, 0), (1, 1), (2, 2)]
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("cached", [False, True])
def test_backend_greedy_color_keeps_custom_degree_reads(cls_name, cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)([(0, 1), (1, 2), (2, 3), (3, 0)])
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        reads = []
        priority = {0: 1, 1: 3, 2: 2, 3: 4}

        def degree(node):
            reads.append(node)
            return priority[node]

        graph.degree = degree
        result = nx.greedy_color(graph, backend=backend)
        return list(result.items()), reads

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("cls_name", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("automatic", [False, True])
def test_backend_common_neighbors_reads_only_requested_view_rows(
    cls_name, cached, automatic, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if automatic:
        monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
    implementation = backend_module._SUPPORTED_ALGORITHMS["common_neighbors"]
    inputs = []

    @wraps(implementation)
    def observed(*args, **kwargs):
        inputs.append(args[0] if args else kwargs["G"])
        return implementation(*args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "common_neighbors", observed)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_edges_from([(0, 1), (2, 1), (0, 3), (2, 3), (4, 5)])
        armed = False
        visits = []

        def visible(u, v, *keys):
            if armed:
                visits.append((u, v, keys))
                if u >= 4 or v >= 4:
                    raise AssertionError("local query read an unrelated edge")
            return True

        view = nx.subgraph_view(graph, filter_edge=visible)
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(view, {}, backend=backend)
            assert view.__networkx_cache__["backends"][backend]
        armed = True
        if automatic and backend == "franken_networkx":
            result = nx.common_neighbors(view, 0, 2)
        else:
            result = nx.common_neighbors(view, 0, 2, backend=backend)
        assert type(result) is set
        if backend == "franken_networkx":
            assert len(inputs) == 1 and inputs[0] is view
            assert not view.__networkx_cache__.get("backends")
        return list(result), visits

    expected = run("networkx")
    assert expected[0] == [1, 3]
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cls_name", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "failure", [None, ValueError, nx.NetworkXNotImplemented],
    ids=["mutation", "value-error", "graph-contract-error"],
)
def test_backend_common_neighbors_keeps_row_callbacks_and_invalidates_cache(
    cls_name, cached, failure, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_edges_from([(0, 1), (2, 1), (2, 3)])
        armed = changed = False
        visits = []

        class Rows(dict):
            def __getitem__(self, node):
                nonlocal changed
                if armed:
                    visits.append(node)
                    if node == 2 and not changed:
                        changed = True
                        if failure is not None:
                            raise failure("common-neighbor row callback")
                        # Direct dictionary writes do not clear a previously
                        # cached native conversion. The left keys view must
                        # see the new edge before the right-side intersection.
                        data = {0: {}} if cls_name == "MultiGraph" else {}
                        dict.__getitem__(self, 0)[3] = data
                        dict.__getitem__(self, 3)[0] = data
                return dict.__getitem__(self, node)

        graph._adj = Rows(graph._adj)
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        armed = True
        try:
            result = nx.common_neighbors(graph, 0, 2, backend=backend)
        except Exception as error:
            outcome = ("error", type(error), error.args)
        else:
            outcome = ("result", list(result))
        finally:
            armed = False
        assert changed
        assert visits == [0, 2]
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return outcome, visits

    expected = run("networkx")
    if failure is None:
        assert expected[0] == ("result", [1, 3])
    else:
        assert expected[0] == ("error", failure, ("common-neighbor row callback",))
    assert run("franken_networkx") == expected



@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("cached", [False, True])
def test_backend_greedy_color_keeps_live_view_filters(cls_name, cached, monkeypatch):
    graph = getattr(nx, cls_name)([(0, 1), (1, 2), (2, 3), (3, 0)])
    visible = {0, 1, 2, 3}
    view = nx.subgraph_view(graph, filter_node=visible.__contains__)
    if cached:
        _warm_live_input_cache(view, monkeypatch)
    visible.remove(3)
    expected = nx.greedy_color(view, backend="networkx")
    assert list(nx.greedy_color(view, backend="franken_networkx").items()) == list(expected.items())
    assert set(expected) == {0, 1, 2}


@pytest.mark.parametrize("cached", [False, True])
def test_backend_greedy_color_preserves_named_strategy_override(cached, monkeypatch):
    graph = nx.Graph([(0, 1), (1, 2)])
    graph.graph["order"] = [2, 1, 0]
    seen = []
    if cached:
        _warm_live_input_cache(graph, monkeypatch)

    def strategy(current, colors):
        assert current is graph
        seen.append(colors)
        return current.graph["order"]

    expected = nx.greedy_color(graph, strategy=strategy, backend="networkx")
    monkeypatch.setitem(fnx.coloring.STRATEGIES, "largest_first", strategy)
    actual = nx.greedy_color(graph, backend="franken_networkx")
    assert list(actual.items()) == list(expected.items())
    assert actual is seen[-1]


@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("cached", [False, True])
def test_backend_greedy_color_reuses_plain_native_default(cls_name, cached, monkeypatch):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = getattr(nx, cls_name)([(3, 1), (1, 4), (4, 2), (2, 3), (3, 4)])
    expected = nx.greedy_color(graph, backend="networkx")
    # Cached ordinary report views must not be mistaken for custom providers.
    list(graph.degree)
    list(graph.adj)
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    function = backend_module._SUPPORTED_ALGORITHMS["greedy_color"]
    received = []

    @wraps(function)
    def record_input(*args, **kwargs):
        received.append(args[0] if args else kwargs["G"])
        return function(*args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "greedy_color", record_input)
    for _ in range(2):
        assert nx.greedy_color(graph, backend="franken_networkx") == expected
    assert len(received) == 2
    assert received[0] is received[1]
    assert type(received[0]) is getattr(fnx, cls_name)
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("cls_name", CLASSES)
def test_backend_greedy_color_keeps_independent_native_graph(cls_name, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = getattr(nx, cls_name)([(1, 0)])
    nx.degree_centrality(graph, backend="franken_networkx")
    converted = next(iter(graph.__networkx_cache__["backends"]["franken_networkx"].values()))
    converted.add_edge(2, 1)

    def strategy(current, colors):
        assert current is converted
        return [0, 1, 2]

    result = nx.greedy_color(converted, strategy=strategy, backend="franken_networkx")
    assert result == {0: 0, 1: 1, 2: 0}
    assert list(graph) == [1, 0]


@pytest.mark.parametrize("cached", [False, True])
def test_backend_greedy_color_discards_callback_conversions_on_error(cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=2)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")

    def strategy(current, colors):
        assert current is graph
        assert nx.dijkstra_path_length(current, 0, 1, backend="franken_networkx") == 2
        assert current.__networkx_cache__["backends"]["franken_networkx"]
        current[0][1]["weight"] = 9
        raise RuntimeError("strategy stopped after a live write")

    with pytest.raises(RuntimeError, match="strategy stopped after a live write"):
        nx.greedy_color(graph, strategy=strategy, backend="franken_networkx")
    assert not graph.__networkx_cache__.get("backends")
    assert nx.dijkstra_path_length(graph, 0, 1, backend="franken_networkx") == 9


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "algorithm", ["closeness_centrality", "harmonic_centrality", "wiener_index", "closeness_vitality"]
)
def test_backend_weighted_analytics_keep_asymmetric_view_rows(algorithm, cached, monkeypatch):
    graph = nx.DiGraph()
    graph.add_weighted_edges_from(
        [(0, 1, 1), (1, 0, 7), (1, 2, 2), (2, 1, 9), (2, 0, 4), (0, 2, 11)]
    )
    view = graph.to_undirected(as_view=True).subgraph([0, 1, 2])
    parameter = "distance" if algorithm.endswith("centrality") else "weight"
    kwargs = {parameter: "weight"}
    expected = getattr(nx, algorithm)(view, **kwargs, backend="networkx")
    if cached:
        _warm_live_input_cache(view, monkeypatch)
    actual = getattr(nx, algorithm)(view, **kwargs, backend="franken_networkx")
    assert actual == pytest.approx(expected)


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize(
    "algorithm", ["closeness_centrality", "harmonic_centrality", "wiener_index", "closeness_vitality"]
)
def test_backend_weighted_analytics_preserve_callback_trace(algorithm, cls_name, cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_weighted_edges_from(
            [(0, 1, 1), (1, 2, 10), (2, 0, 7), (1, 0, 2), (2, 1, 3), (0, 2, 8)]
        )
        trace = []

        def weight(u, v, data):
            selected = data[0] if graph.is_multigraph() else data
            original = graph._adj[u][v]
            original = original[0] if graph.is_multigraph() else original
            trace.append((u, v, selected is original))
            if (u, v) == (0, 1):
                changed = graph[1][2][0] if graph.is_multigraph() else graph[1][2]
                changed["weight"] = 1
            return min(attrs["weight"] for attrs in data.values()) if graph.is_multigraph() else selected["weight"]

        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        parameter = "distance" if algorithm.endswith("centrality") else "weight"
        answer = getattr(nx, algorithm)(graph, **{parameter: weight}, backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return answer, trace, list(graph.edges(data=True))

    expected, expected_trace, expected_edges = run("networkx")
    actual, actual_trace, actual_edges = run("franken_networkx")
    assert actual == pytest.approx(expected)
    assert actual_trace == expected_trace
    assert actual_edges == expected_edges


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("algorithm", ["eigenvector_centrality", "katz_centrality"])
def test_backend_spectral_vectors_mutate_the_original_graph(algorithm, cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = nx.DiGraph([(0, 1), (1, 2), (2, 0)])

        class Start(dict):
            def values(self):
                graph.add_edge(0, 2)
                return super().values()

        class Beta(dict):
            def __iter__(self):
                graph.add_edge(0, 2)
                return super().__iter__()

        kwargs = {"max_iter": 1000, "tol": 1e-10}
        if algorithm == "eigenvector_centrality":
            kwargs["nstart"] = Start({0: 1.0, 1: 1.0, 2: 1.0})
        else:
            kwargs["beta"] = Beta({0: 1.0, 1: 2.0, 2: 3.0})
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        answer = getattr(nx, algorithm)(graph, **kwargs, backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return answer, list(graph.edges())

    expected, expected_edges = run("networkx")
    actual, actual_edges = run("franken_networkx")
    assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12)
    assert actual_edges == expected_edges


@pytest.mark.parametrize("cached", [False, True])
def test_backend_katz_retains_literal_none_weights(cached, monkeypatch):
    graph = nx.Graph([(0, 1), (1, 2), (2, 0)])
    for (u, v), weight in zip(graph.edges(), [1, 4, 2]):
        graph[u][v][None] = weight
    expected = nx.katz_centrality(graph, normalized=False, backend="networkx")
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    assert nx.katz_centrality(
        graph, normalized=False, backend="franken_networkx"
    ) == pytest.approx(expected)


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("algorithm", ["eigenvector_centrality", "katz_centrality"])
@pytest.mark.parametrize("provider", ["number", "attribute_key"])
def test_backend_spectral_admission_preserves_numeric_and_key_protocols(
    algorithm, provider, cached, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = nx.DiGraph([(0, 1), (1, 2), (2, 0)])
        trace = []
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)

        class Weight:
            def __float__(self):
                trace.append("float")
                return 1.0

            def __rmul__(self, other):
                trace.append("multiply")
                return other

        class Key:
            def __hash__(self):
                return hash("weight")

            def __eq__(self, other):
                trace.append("equal")
                return False

        for _, _, attrs in graph.edges(data=True):
            if provider == "number":
                attrs["weight"] = Weight()
            else:
                attrs[Key()] = 1
        trace.clear()
        answer = getattr(nx, algorithm)(
            graph, weight="weight", max_iter=1000, backend=backend
        )
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return answer, trace

    expected, expected_trace = run("networkx")
    actual, actual_trace = run("franken_networkx")
    assert actual == pytest.approx(expected)
    assert actual_trace == expected_trace
    assert "float" not in actual_trace


@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("algorithm", ["eigenvector_centrality", "katz_centrality"])
@pytest.mark.parametrize("raises", [False, True])
def test_backend_spectral_size_reader_keeps_mutations_and_errors(
    algorithm, cls_name, cached, raises, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 1), (2, 0, 1)])
        if cached and backend == "franken_networkx":
            nx.dijkstra_path_length(graph, 0, 1, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        reads = []

        def number_of_nodes():
            reads.append("size")
            # A dict write leaves any previous backend conversion cached.
            # This reader belongs to the iterative algorithm and must run on
            # the caller's graph before that algorithm consumes the weights.
            graph[0][1]["weight"] = 4
            if raises:
                raise RuntimeError("size reader changed the graph")
            return len(graph)

        graph.number_of_nodes = number_of_nodes
        call = getattr(nx, algorithm)
        if raises:
            with pytest.raises(RuntimeError, match="^size reader changed the graph$"):
                call(graph, weight="weight", max_iter=1000, backend=backend)
            answer = None
        else:
            answer = list(call(
                graph, weight="weight", max_iter=1000, tol=1e-10, backend=backend
            ).items())
        assert reads == ["size"]
        assert graph[0][1]["weight"] == 4
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
            assert nx.dijkstra_path_length(graph, 0, 1, backend=backend) == (
                4 if graph.is_directed() else 2
            )
        return answer, reads, graph[0][1]["weight"]

    expected = run("networkx")
    assert expected[1:] == (["size"], 4)
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("algorithm", ["eigenvector_centrality", "katz_centrality"])
@pytest.mark.parametrize("reader", ["number_of_nodes", "__getitem__"])
@pytest.mark.parametrize("raises", [False, True])
def test_backend_spectral_class_readers_keep_original_inputs(
    algorithm, cls_name, cached, reader, raises, monkeypatch
):
    from franken_networkx.backend import _spectral_dispatch_uses_live_providers

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 1), (2, 0, 1)])
        if cached and backend == "franken_networkx":
            nx.dijkstra_path_length(graph, 0, 1, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        events = []
        # DiGraph inherits both readers. Replacing the base descriptor must
        # be detected even though DiGraph's own namespace stays unchanged.
        original = getattr(nx.Graph, reader)

        def provider(current, *args):
            if current is graph:
                events.append((reader, args))
                if len(events) == 1:
                    # Direct attribute writes do not clear NetworkX's cache.
                    graph._adj[0][1]["weight"] = 4
                    if raises:
                        raise LookupError("class reader changed the source")
            return original(current, *args)

        with monkeypatch.context() as patch:
            patch.setattr(nx.Graph, reader, provider)
            if backend == "franken_networkx":
                _spectral_dispatch_uses_live_providers(
                    algorithm, graph, {"weight": "weight"}
                )
                assert events == []
                assert graph._adj[0][1]["weight"] == 1
            call = getattr(nx, algorithm)
            if raises:
                with pytest.raises(LookupError) as error:
                    call(graph, weight="weight", max_iter=1000, backend=backend)
                answer = error.value.args
            else:
                answer = list(call(
                    graph, weight="weight", max_iter=1000, tol=1e-10, backend=backend
                ).items())
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
            assert nx.dijkstra_path_length(graph, 0, 1, backend=backend) == (
                4 if graph.is_directed() else 2
            )
        return answer, events, graph._adj[0][1]["weight"]

    expected = run("networkx")
    assert expected[1]
    assert expected[2] == 4
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("algorithm", ["eigenvector_centrality", "katz_centrality"])
@pytest.mark.parametrize("cached", [False, True])
def test_backend_spectral_admission_does_not_hash_custom_nodes(
    algorithm, cached, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        reads = []

        class Node:
            def __init__(self, index):
                self.index = index

            def __hash__(self):
                reads.append(self.index)
                return self.index

        nodes = [Node(i) for i in range(3)]
        graph = nx.DiGraph(zip(nodes, nodes[1:] + nodes[:1]))
        if cached and backend == "franken_networkx":
            _warm_live_input_cache(graph, monkeypatch)
        reads.clear()
        answer = getattr(nx, algorithm)(graph, max_iter=1000, backend=backend)
        return [(node.index, value) for node, value in answer.items()], reads

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("cls_name", ["Graph", "DiGraph"])
@pytest.mark.parametrize("algorithm", ["eigenvector_centrality", "katz_centrality"])
def test_backend_spectral_plain_cached_readers_remain_convertible(algorithm, cls_name):
    from franken_networkx.backend import _spectral_dispatch_uses_live_providers

    graph = getattr(nx, cls_name)([(0, 1), (1, 2), (2, 0)])
    list(graph.nodes)
    list(graph.edges)
    list(graph.adj)
    if graph.is_directed():
        list(graph.succ)
        list(graph.pred)
    assert not _spectral_dispatch_uses_live_providers(
        algorithm, graph, {"weight": "weight", "nstart": {0: 1, 1: 1, 2: 1}}
    )


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("heap_kind", ["default", "observed", "pairing"])
def test_backend_capacity_scaling_preserves_heap_and_flow(cls_name, heap_kind, cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_node(("source", 0), demand=-3)
        graph.add_node("sink", demand=3)
        graph.add_edge(("source", 0), "middle", capacity=3, weight=1)
        graph.add_edge("middle", "sink", capacity=3, weight=2)
        events = []

        class ObservedHeap(nx.utils.BinaryHeap):
            def __init__(self):
                events.append(("new",))
                data = graph[("source", 0)]["middle"]
                (data[0] if graph.is_multigraph() else data)["weight"] = 7
                super().__init__()

            def insert(self, key, value, allow_increase=False):
                events.append(("insert", key, value))
                return super().insert(key, value, allow_increase)

            def pop(self):
                result = super().pop()
                events.append(("pop", *result))
                return result

        kwargs = {}
        if heap_kind != "default":
            kwargs["heap"] = ObservedHeap if heap_kind == "observed" else nx.utils.PairingHeap
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        answer = nx.capacity_scaling(graph, **kwargs, backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return answer, events, list(graph.edges(data=True))

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiDiGraph"])
def test_backend_capacity_scaling_reads_live_cost_after_capacity(cls_name, cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_node("s", demand=-2)
        graph.add_node("t", demand=2)
        graph.add_edge("s", "t", capacity=2, weight=1)
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
        trace = []

        class Edge(dict):
            def get(self, key, default=None):
                trace.append(key)
                if key == "capacity" and trace.count("capacity") == 2:
                    self["weight"] = 7
                return super().get(key, default)

        attrs = Edge(capacity=2, weight=1)
        if graph.is_multigraph():
            graph._adj["s"]["t"][0] = attrs
            graph._pred["t"]["s"][0] = attrs
        else:
            graph._adj["s"]["t"] = attrs
            graph._pred["t"]["s"] = attrs
        answer = nx.capacity_scaling(graph, backend=backend)
        return answer, trace, dict(attrs)

    expected = run("networkx")
    assert expected[0][0] == 14
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("shape", ["parallel", "cancellation", "reverse", "custom_size"])
def test_backend_flow_hierarchy_preserves_graph_protocols(cls_name, shape, cached, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        trace = []
        weight = None
        if shape in ("cancellation", "reverse"):
            graph.add_weighted_edges_from([(0, 1, 1e16), (1, 0, 1), (1, 2, 1), (2, 1, -1e16)])
            weight = "weight"
            if shape == "reverse":
                graph = graph.reverse(copy=False).subgraph([0, 1, 2])
        else:
            graph.add_edges_from([(0, 1), (1, 0)] + [(1, 2)] * 10)
        if shape == "custom_size":
            original_size = graph.size

            def size(weight=None):
                trace.append(weight)
                return original_size(weight=weight) / 2

            graph.size = size
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            trace.clear()
        answer = nx.flow_hierarchy(graph, weight=weight, backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return answer, trace

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("algorithm", ["min_cost_flow", "min_cost_flow_cost", "network_simplex"])
@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("domain", ["integer", "wide_integer", "fraction", "decimal"])
def test_backend_minimum_cost_flow_preserves_numeric_domains(
    algorithm, cls_name, cached, domain, monkeypatch
):
    from decimal import Decimal
    from fractions import Fraction

    amount, cost = {
        "integer": (3, 2),
        "wide_integer": (10**40, 2**80 + 1),
        "fraction": (Fraction(3, 2), Fraction(2, 3)),
        "decimal": (Decimal("1.5"), Decimal("0.75")),
    }[domain]
    graph = getattr(nx, cls_name)()
    graph.add_node(("source", 0), balance=-amount)
    graph.add_node("sink", balance=amount)
    graph.add_edge(("source", 0), "middle", units=amount, cost=cost)
    graph.add_edge("middle", "sink", units=amount, cost=cost)
    graph.add_edge(("source", 0), "sink", units=amount, cost=4 * cost)
    if graph.is_multigraph():
        graph.add_edge(("source", 0), "middle", key=("other", 1), units=amount, cost=5 * cost)
    kwargs = {"demand": "balance", "capacity": "units", "weight": "cost"}
    expected = getattr(nx, algorithm)(graph, **kwargs, backend="networkx")
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    actual = getattr(nx, algorithm)(graph, **kwargs, backend="franken_networkx")
    assert actual == expected
    if algorithm == "min_cost_flow_cost":
        assert type(actual) is type(expected)
    elif algorithm == "network_simplex":
        assert type(actual[0]) is type(expected[0])


@pytest.mark.parametrize("algorithm", ["min_cost_flow", "min_cost_flow_cost", "network_simplex"])
@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("provider", ["demand", "capacity"])
def test_backend_minimum_cost_flow_preserves_live_providers(
    algorithm, cls_name, cached, provider, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_node("s", demand=-2)
        graph.add_node("t", demand=2)
        graph.add_edge("s", "t", capacity=2, weight=1)
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
        trace = []
        edge = graph["s"]["t"][0] if graph.is_multigraph() else graph["s"]["t"]

        class Provider(dict):
            def get(self, key, default=None):
                trace.append(key)
                if key == provider:
                    edge["weight"] = 7
                return super().get(key, default)

        if provider == "demand":
            graph._node["s"] = Provider(demand=-2)
        else:
            edge = Provider(capacity=2, weight=1)
            if graph.is_multigraph():
                graph._adj["s"]["t"][0] = edge
                graph._pred["t"]["s"][0] = edge
            else:
                graph._adj["s"]["t"] = edge
                graph._pred["t"]["s"] = edge
        answer = getattr(nx, algorithm)(graph, backend=backend)
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
        return answer, trace, dict(edge)

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("algorithm", ["min_cost_flow", "min_cost_flow_cost", "network_simplex"])
@pytest.mark.parametrize("case", ["unbalanced", "infeasible", "unbounded"])
def test_backend_minimum_cost_flow_preserves_solver_errors(algorithm, case):
    graph = nx.DiGraph()
    if case == "unbounded":
        graph.add_edge(0, 0, weight=-1)
    else:
        graph.add_node(0, demand=-2)
        graph.add_node(1, demand=1 if case == "unbalanced" else 2)
        graph.add_edge(0, 1, capacity=1)
    outcomes = []
    for backend in ("networkx", "franken_networkx"):
        try:
            getattr(nx, algorithm)(graph, backend=backend)
        except nx.NetworkXException as exc:
            outcomes.append((type(exc), exc.args))
    assert len(outcomes) == 2
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("algorithm", ["min_cost_flow", "min_cost_flow_cost", "network_simplex"])
@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiDiGraph"])
def test_backend_minimum_cost_flow_automatic_selection(algorithm, cls_name, monkeypatch):
    graph = getattr(nx, cls_name)()
    graph.add_node("s", demand=-2)
    graph.add_node("t", demand=2)
    graph.add_edge("s", "t", capacity=2, weight=3)
    expected = getattr(nx, algorithm)(graph, backend="networkx")
    monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
    assert getattr(nx, algorithm)(graph) == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize(
    "algorithm",
    [
        "bfs_edges", "bfs_predecessors", "bfs_successors", "bfs_layers",
        "dfs_edges", "dfs_preorder_nodes", "dfs_postorder_nodes",
        "edge_bfs", "edge_dfs",
    ],
)
def test_backend_traversal_keeps_input_live_before_first_yield(
    algorithm, cls, cached, monkeypatch
):
    graph = getattr(nx, cls)()
    graph.add_nodes_from(range(4))
    graph.add_edges_from([(0, 1), (1, 2)])
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    iterator = getattr(nx, algorithm)(graph, 0, backend="franken_networkx")
    graph.add_edge(2, 3)
    assert list(iterator) == list(getattr(nx, algorithm)(graph, 0, backend="networkx"))


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "algorithm, directed, args, kwargs, added_edge",
    [
        ("find_cliques", False, (), {}, (2, 0)),
        ("enumerate_all_cliques", False, (), {}, (2, 0)),
        ("all_triangles", False, (), {}, (2, 0)),
        ("bridges", False, (), {}, (2, 0)),
        ("local_bridges", False, (), {"with_span": False}, (2, 0)),
        ("local_bridges", False, (), {"with_span": True}, (2, 0)),
        ("simple_cycles", True, (), {}, (2, 0)),
        ("antichains", True, (), {}, (0, 2)),
        ("all_simple_edge_paths", True, (0, 2), {}, (0, 2)),
    ],
)
def test_backend_structural_iterators_read_input_at_first_advance(
    algorithm, directed, args, kwargs, added_edge, cached, monkeypatch
):
    graph = nx.DiGraph() if directed else nx.Graph()
    graph.add_nodes_from(range(3))
    graph.add_edge(0, 1)
    if algorithm != "antichains":
        graph.add_edge(1, 2)
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    iterator = getattr(nx, algorithm)(graph, *args, backend="franken_networkx", **kwargs)
    graph.add_edge(*added_edge)
    assert list(iterator) == list(
        getattr(nx, algorithm)(graph, *args, backend="networkx", **kwargs)
    )


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "algorithm, kwargs, error_type",
    [
        ("find_cliques", {"nodes": [9]}, ValueError),
        ("bridges", {"root": 9}, nx.NodeNotFound),
        ("simple_cycles", {"length_bound": -1}, ValueError),
        ("all_simple_edge_paths", {"source": 9, "target": 1}, nx.NodeNotFound),
    ],
)
def test_backend_structural_iterator_errors_remain_deferred(
    algorithm, kwargs, error_type, cached, monkeypatch
):
    graph = nx.Graph([(0, 1), (1, 2)])
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    actual = getattr(nx, algorithm)(graph, backend="franken_networkx", **kwargs)
    expected = getattr(nx, algorithm)(graph, backend="networkx", **kwargs)
    with pytest.raises(error_type) as wanted:
        next(expected)
    with pytest.raises(error_type) as observed:
        next(actual)
    assert str(observed.value) == str(wanted.value)


@pytest.mark.parametrize("cached", [False, True])
def test_backend_local_bridge_callback_clears_conversions_between_advances(cached, monkeypatch):
    graph = nx.cycle_graph(4)
    nx.set_edge_attributes(graph, 1, "weight")
    convert_from_nx = BackendInterface.convert_from_nx
    if cached:
        convert_from_nx = _warm_live_input_cache(graph, monkeypatch)

    def weight(u, v, data):
        assert data is graph._adj[u][v]
        if (u, v) == (0, 3):
            graph[3][2]["weight"] = 7
        return data["weight"]

    iterator = nx.local_bridges(graph, weight=weight, backend="franken_networkx")
    monkeypatch.setattr(BackendInterface, "convert_from_nx", staticmethod(convert_from_nx))
    assert next(iterator) == (0, 1, 9)
    assert nx.dijkstra_path_length(graph, 2, 3, backend="franken_networkx") == (
        nx.dijkstra_path_length(graph, 2, 3, backend="networkx")
    )
    iterator.close()


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "algorithm",
    [
        "all_pairs_shortest_path", "all_pairs_shortest_path_length",
        "all_pairs_dijkstra_path", "all_pairs_dijkstra_path_length",
        "all_pairs_bellman_ford_path", "all_pairs_bellman_ford_path_length",
    ],
)
def test_backend_all_pairs_reads_mutations_between_sources(algorithm, cached, monkeypatch):
    graph = nx.DiGraph()
    graph.add_nodes_from(range(4))
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 7), (2, 3, 5)])
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    iterator = getattr(nx, algorithm)(graph, backend="franken_networkx")
    assert next(iterator)[0] == 0
    # In-place attribute writes do not clear NetworkX's cache. The next source
    # must nevertheless read the graph at that yield, as the oracle does.
    graph[1][2]["weight"] = 2
    graph.add_edge(1, 3, weight=1)
    expected = dict(getattr(nx, algorithm)(graph, backend="networkx"))[1]
    assert next(iterator) == (1, expected)


@pytest.mark.parametrize("entrypoint", ["direct", "cold", "warm"])
@pytest.mark.parametrize("algorithm", ["shortest_path", "shortest_path_length"])
@pytest.mark.parametrize("weight", [None, "weight"])
@pytest.mark.parametrize("method", ["dijkstra", "bellman-ford"])
def test_backend_generic_all_pairs_keeps_live_input(
    algorithm, weight, method, entrypoint, monkeypatch
):
    graph = nx.DiGraph()
    graph.add_nodes_from(range(4))
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 7), (2, 3, 5)])
    if entrypoint == "warm":
        _warm_live_input_cache(graph, monkeypatch)
    kwargs = {"weight": weight, "method": method}
    if entrypoint == "direct":
        iterator = getattr(fnx, algorithm)(graph, **kwargs)
    else:
        iterator = getattr(nx, algorithm)(graph, backend="franken_networkx", **kwargs)
    assert next(iterator)[0] == 0
    graph[1][2]["weight"] = 2
    graph.add_edge(1, 3, weight=1)
    expected = dict(getattr(nx, algorithm)(graph, backend="networkx", **kwargs))[1]
    assert next(iterator) == (1, expected)


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "algorithm",
    ["topological_sort", "topological_generations", "lexicographical_topological_sort"],
)
def test_backend_topology_detects_mutation_after_cached_conversion(
    algorithm, cached, monkeypatch
):
    graph = nx.DiGraph([(0, 1), (1, 2)])
    if cached:
        _warm_live_input_cache(graph, monkeypatch)
    iterator = getattr(nx, algorithm)(graph, backend="franken_networkx")
    assert next(iterator) == ([0] if algorithm == "topological_generations" else 0)
    graph.remove_node(1)
    with pytest.raises(RuntimeError):
        next(iterator)


@pytest.mark.parametrize("cls", CLASSES)
@pytest.mark.parametrize("algorithm", [
    "dijkstra_path", "dijkstra_path_length", "bidirectional_dijkstra",
    "single_source_dijkstra", "single_source_bellman_ford",
    "bellman_ford_path", "bellman_ford_path_length", "shortest_path",
    "shortest_path_length", "all_shortest_paths", "astar_path", "astar_path_length",
])
@pytest.mark.parametrize("preserve_all", [False, True])
def test_weighted_paths_observe_in_place_edits(monkeypatch, cls, algorithm, preserve_all):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = getattr(nx, cls)()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 1), (0, 2, 5)], weight="cost")
    data = graph[0][2]
    if graph.is_multigraph():
        graph.add_edge(0, 2, cost=4)
        data = data[0]

    def query(backend):
        answer = getattr(nx, algorithm)(graph, 0, 2, weight="cost", backend=backend)
        return list(answer) if algorithm == "all_shortest_paths" else answer

    before = query("networkx")
    if preserve_all:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
    else:
        assert query("franken_networkx") == before
    assert graph.__networkx_cache__["backends"]["franken_networkx"]
    # Neither a write nor a deletion through a retained dictionary triggers
    # NetworkX's normal cache invalidation. Missing weights default to one.
    data["cost"] = 1
    after = query("networkx")
    assert after != before
    assert query("franken_networkx") == after
    data["cost"] = 6
    assert query("franken_networkx") == before
    del data["cost"]
    assert query("franken_networkx") == after


@pytest.mark.parametrize("cls", CLASSES)
def test_path_conversion_reuse_and_equal_numeric_replacement(monkeypatch, cls):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = getattr(nx, cls)()
    graph.add_edge(0, 1, cost=3)

    def distance():
        return nx.dijkstra_path_length(graph, 0, 1, weight="cost", backend="franken_networkx")

    assert type(distance()) is int
    cached = graph.__networkx_cache__["backends"]["franken_networkx"]
    original = next(iter(cached.values()))
    assert distance() == 3
    assert next(iter(graph.__networkx_cache__["backends"]["franken_networkx"].values())) is original
    edge = graph[0][1]
    (edge[0] if graph.is_multigraph() else edge)["cost"] = 3.0
    assert type(distance()) is float


_SCALAR_ATTRIBUTE_CACHE_CASES = [
    (cls, algorithm)
    for cls in CLASSES
    for algorithm in (
        "pagerank", "eigenvector_centrality", "katz_centrality",
        "betweenness_centrality", "edge_betweenness_centrality",
        "closeness_centrality", "harmonic_centrality",
        "clustering", "average_clustering",
    )
    if not (
        cls in ("MultiGraph", "MultiDiGraph")
        and algorithm in (
            "eigenvector_centrality", "katz_centrality",
            "clustering", "average_clustering",
        )
    )
]


def _scalar_attribute_cache_graph(cls):
    graph = getattr(nx, cls)()
    graph.add_weighted_edges_from(
        [(0, 1, 2), (1, 2, 2), (0, 2, 9), (2, 3, 2), (3, 0, 2)],
        weight="cost",
    )
    if graph.is_multigraph():
        graph.add_edge(0, 2, cost=8)
    return graph


def _scalar_attribute_cache_query(graph, algorithm, backend):
    parameter = (
        "distance" if algorithm in ("closeness_centrality", "harmonic_centrality")
        else "weight"
    )
    options = {parameter: "cost"}
    if algorithm in ("pagerank", "eigenvector_centrality", "katz_centrality"):
        options.update(max_iter=1000, tol=1e-10)
    if algorithm == "katz_centrality":
        options["alpha"] = 0.01
    return getattr(nx, algorithm)(graph, backend=backend, **options)


@pytest.mark.parametrize("cls,algorithm", _SCALAR_ATTRIBUTE_CACHE_CASES)
@pytest.mark.parametrize("preserve_all", [False, True])
def test_scalar_analysis_cache_observes_retained_weight_edits(
    cls, algorithm, preserve_all, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = _scalar_attribute_cache_graph(cls)
    edge = graph[0][2]
    data = edge[0] if graph.is_multigraph() else edge

    def query(backend):
        return _scalar_attribute_cache_query(graph, algorithm, backend)

    before = query("networkx")
    if preserve_all:
        # This conversion has a different attribute hint and was produced by
        # an unrelated API, but NetworkX can reuse it for the scalar query.
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    else:
        assert query("franken_networkx") == pytest.approx(before, abs=1e-10)

    data["cost"] = 1
    after = query("networkx")
    assert after != pytest.approx(before, abs=1e-10)
    assert query("franken_networkx") == pytest.approx(after, abs=1e-10)
    data["cost"] = 9
    assert query("franken_networkx") == pytest.approx(before, abs=1e-10)
    del data["cost"]
    assert query("franken_networkx") == pytest.approx(after, abs=1e-10)


@pytest.mark.parametrize("cls,algorithm", [
    (cls, algorithm) for cls, algorithm in _SCALAR_ATTRIBUTE_CACHE_CASES
    # Directed closeness must preserve the source's reverse-copy boundary.
    if algorithm != "closeness_centrality" or cls in ("Graph", "MultiGraph")
])
def test_scalar_analysis_reuses_unchanged_weight_conversion(cls, algorithm, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = _scalar_attribute_cache_graph(cls)
    expected = _scalar_attribute_cache_query(graph, algorithm, "networkx")
    assert _scalar_attribute_cache_query(
        graph, algorithm, "franken_networkx"
    ) == pytest.approx(expected, abs=1e-10)
    cached = graph.__networkx_cache__["backends"]["franken_networkx"]
    assert cached
    originals = tuple(cached.values())
    assert _scalar_attribute_cache_query(
        graph, algorithm, "franken_networkx"
    ) == pytest.approx(expected, abs=1e-10)
    current = graph.__networkx_cache__["backends"]["franken_networkx"]
    assert len(current) == len(originals)
    assert all(actual is original for actual, original in zip(current.values(), originals))


@pytest.mark.parametrize("cls", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("algorithm", ["minimum_spanning_tree", "maximum_spanning_tree"])
@pytest.mark.parametrize("preserve_all", [False, True])
def test_spanning_tree_cache_observes_retained_weight_edits(
    cls, algorithm, preserve_all, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = getattr(nx, cls)()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 2), (0, 2, 9)], weight="cost")
    edge = graph[0][2]
    data = edge[0] if graph.is_multigraph() else edge

    def query(backend):
        return _shape(getattr(nx, algorithm)(graph, weight="cost", backend=backend))

    before = query("networkx")
    if preserve_all:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
    else:
        assert query("franken_networkx") == before
    data["cost"] = 0.5
    after = query("networkx")
    assert after != before
    assert query("franken_networkx") == after
    del data["cost"]
    assert query("franken_networkx") == query("networkx")


@pytest.mark.parametrize("cls", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("algorithm", ["minimum_spanning_tree", "maximum_spanning_tree"])
@pytest.mark.parametrize("weight", ["cost", None])
@pytest.mark.parametrize("location", ["graph", "node", "edge"])
@pytest.mark.parametrize("preserve_all", [False, True])
def test_spanning_tree_cache_copies_current_nonweight_metadata(
    cls, algorithm, weight, location, preserve_all, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = getattr(nx, cls)()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 2), (0, 2, 9)], weight="cost")
    graph.graph["label"] = "old graph"
    graph.nodes[0]["label"] = "old node"
    for _, _, data in graph.edges(data=True):
        data["label"] = "old edge"
    api = getattr(nx, algorithm)
    before = api(graph, weight=weight, backend="networkx")
    if preserve_all:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
    else:
        assert _shape(api(graph, weight=weight, backend="franken_networkx")) == _shape(before)

    if location == "graph":
        retained = graph.graph
    elif location == "node":
        retained = graph.nodes[0]
    elif graph.is_multigraph():
        left, right, key = next(iter(before.edges(keys=True)))
        retained = graph[left][right][key]
    else:
        left, right = next(iter(before.edges))
        retained = graph[left][right]
    # The changed field does not select the tree. It must still be copied
    # from current source metadata, including when weight=None selects hops.
    retained["label"] = "new metadata"
    expected = api(graph, weight=weight, backend="networkx")
    assert _shape(expected) != _shape(before)
    assert _shape(api(graph, weight=weight, backend="franken_networkx")) == _shape(expected)
    del retained["label"]
    assert _shape(api(graph, weight=weight, backend="franken_networkx")) == _shape(
        api(graph, weight=weight, backend="networkx")
    )


def _modularity_attribute_cache_graph(cls):
    graph = getattr(nx, cls)()
    graph.add_weighted_edges_from(
        [(0, 1, 1), (1, 2, 1), (2, 0, 1),
         (3, 4, 1), (4, 5, 1), (5, 3, 1), (2, 3, 9)],
        weight="cost",
    )
    if graph.is_multigraph():
        graph.add_edge(2, 3, cost=8)
    return graph


@pytest.mark.parametrize("cls", CLASSES)
@pytest.mark.parametrize("preserve_all", [False, True])
def test_modularity_cache_observes_retained_weight_edits(cls, preserve_all, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = _modularity_attribute_cache_graph(cls)
    communities = [{0, 1, 2}, {3, 4, 5}]

    def query(backend):
        return nx.community.modularity(
            graph, communities, weight="cost", backend=backend
        )

    before = query("networkx")
    if preserve_all:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
    else:
        assert query("franken_networkx") == pytest.approx(before)
    edge = graph[2][3]
    data = edge[0] if graph.is_multigraph() else edge
    data["cost"] = 1
    after = query("networkx")
    assert after != pytest.approx(before)
    assert query("franken_networkx") == pytest.approx(after)
    data["cost"] = 9
    assert query("franken_networkx") == pytest.approx(before)
    del data["cost"]
    assert query("franken_networkx") == pytest.approx(after)


@pytest.mark.parametrize("cls", CLASSES)
@pytest.mark.parametrize("preserve_all", [False, True])
def test_modularity_community_iterable_mutates_current_weight(
    cls, preserve_all, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = _modularity_attribute_cache_graph(cls)
        if backend == "franken_networkx":
            if preserve_all:
                nx.relabel_nodes(graph, {}, backend=backend)
            else:
                nx.community.modularity(
                    graph, [{0, 1, 2}, {3, 4, 5}], weight="cost", backend=backend
                )
        events = []
        edge = graph[2][3]
        data = edge[0] if graph.is_multigraph() else edge

        def communities():
            events.append(data["cost"])
            data["cost"] = 1
            yield {0, 1, 2}
            yield {3, 4, 5}

        result = nx.community.modularity(
            graph, communities(), weight="cost", backend=backend
        )
        return result, events, data["cost"]

    expected = run("networkx")
    actual = run("franken_networkx")
    assert actual[0] == pytest.approx(expected[0])
    assert actual[1:] == expected[1:]


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("algorithm", ["dijkstra_path_length", "bellman_ford_path_length"])
def test_backend_weight_callback_uses_original_dicts_and_observes_writes(
    algorithm, cls, cached, monkeypatch
):
    graph = getattr(nx, cls)()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 10)])
    convert_from_nx = BackendInterface.convert_from_nx
    if cached:
        convert_from_nx = _warm_live_input_cache(graph, monkeypatch)

    def weight(u, v, data):
        assert data is graph._adj[u][v]
        if (u, v) == (0, 1):
            changed = graph._adj[1][2]
            (changed[0] if graph.is_multigraph() else changed)["weight"] = 2
        return (data[0] if graph.is_multigraph() else data)["weight"]

    assert getattr(nx, algorithm)(graph, 0, 2, weight, backend="franken_networkx") == 3
    # Callback writes bypass NetworkX's graph mutators, so a later eager call
    # must not reuse a pre-callback snapshot with the old weight of ten.
    monkeypatch.setattr(BackendInterface, "convert_from_nx", staticmethod(convert_from_nx))
    assert nx.dijkstra_path_length(graph, 0, 2, "weight", backend="franken_networkx") == 3


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("method", ["dijkstra", "bellman-ford"])
def test_backend_all_shortest_paths_callback_preserves_call_time_predecessors(
    method, cached, monkeypatch
):
    graph = nx.DiGraph()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 10), (0, 2, 5)])
    if cached:
        _warm_live_input_cache(graph, monkeypatch)

    def weight(u, v, data):
        assert data is graph._adj[u][v]
        if (u, v) == (0, 1):
            graph[1][2]["weight"] = 2
        return data["weight"]

    paths = nx.all_shortest_paths(
        graph, 0, 2, weight=weight, method=method, backend="franken_networkx"
    )
    graph[0][2]["weight"] = 0
    assert list(paths) == [[0, 1, 2]]


@pytest.mark.parametrize(
    "algorithm", ["eccentricity", "diameter", "radius", "center", "periphery", "barycenter"]
)
def test_backend_distance_measure_callbacks_receive_original_dicts(algorithm, monkeypatch):
    graph = nx.Graph([(0, 1), (1, 2)])
    _warm_live_input_cache(graph, monkeypatch)
    seen = []

    def weight(u, v, data):
        assert data is graph._adj[u][v]
        seen.append((u, v))
        return 1

    assert getattr(nx, algorithm)(graph, weight=weight, backend="franken_networkx") == getattr(
        nx, algorithm
    )(graph, weight=None, backend="networkx")
    assert seen


@pytest.mark.parametrize("algorithm", ["bfs_tree", "dfs_tree"])
def test_backend_eager_traversal_observes_sort_callback_mutations(algorithm, monkeypatch):
    graph = nx.DiGraph()
    graph.add_nodes_from(range(4))
    graph.add_edges_from([(0, 1), (1, 2)])
    _warm_live_input_cache(graph, monkeypatch)

    def sort_neighbors(neighbors):
        graph.add_edge(2, 3)
        return sorted(neighbors)

    tree = getattr(nx, algorithm)(
        graph, 0, sort_neighbors=sort_neighbors, backend="franken_networkx"
    )
    assert list(tree.edges()) == [(0, 1), (1, 2), (2, 3)]


def test_backend_astar_observes_heuristic_callback_mutations(monkeypatch):
    graph = nx.DiGraph()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 10)])
    _warm_live_input_cache(graph, monkeypatch)

    def heuristic(node, target):
        graph[1][2]["weight"] = 2
        return 0

    assert nx.astar_path_length(
        graph, 0, 2, heuristic, backend="franken_networkx"
    ) == 3


def test_backend_layers_observe_changes_after_a_yield(monkeypatch):
    graph = nx.DiGraph([(0, 1), (1, 2)])
    graph.add_node(3)
    _warm_live_input_cache(graph, monkeypatch)
    layers = nx.bfs_layers(graph, 0, backend="franken_networkx")
    assert next(layers) == [0]
    graph.add_edge(0, 3)
    assert list(layers) == [[1, 3], [2]]


@pytest.mark.parametrize("algorithm", ["all_simple_paths", "shortest_simple_paths"])
def test_backend_simple_paths_keep_the_source_graph(monkeypatch, algorithm):
    graph = nx.DiGraph([(0, 1), (1, 2)])
    _warm_live_input_cache(graph, monkeypatch)
    paths = getattr(nx, algorithm)(graph, 0, 2, backend="franken_networkx")
    graph.add_edge(0, 2)
    assert list(paths) == list(getattr(nx, algorithm)(graph, 0, 2, backend="networkx"))


def test_backend_live_dispatch_does_not_cache_the_networkx_source(monkeypatch):
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = nx.DiGraph([(0, 1), (1, 2)])
    assert list(nx.topological_sort(graph, backend="franken_networkx")) == [0, 1, 2]
    conversions = graph.__networkx_cache__["backends"]["franken_networkx"]
    assert conversions and all(isinstance(value, fnx.DiGraph) for value in conversions.values())
    kernel = backend_module._SUPPORTED_ALGORITHMS["degree_centrality"]
    seen = []

    def record_input(G):
        seen.append(G)
        return kernel(G)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "degree_centrality", record_input)
    assert nx.degree_centrality(graph, backend="franken_networkx") == nx.degree_centrality(
        graph, backend="networkx"
    )
    assert len(seen) == 1 and isinstance(seen[0], fnx.DiGraph)


def test_backend_source_lifetime_follows_the_live_iterator(monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = nx.Graph([(0, 1), (1, 2)])
    source_ref = weakref.ref(graph)
    iterator = nx.bfs_layers(graph, 0, backend="franken_networkx")
    converted = next(iter(graph.__networkx_cache__["backends"]["franken_networkx"].values()))
    del graph
    gc.collect()
    assert source_ref() is not None
    assert list(iterator) == [[0], [1], [2]]
    del iterator
    gc.collect()
    assert source_ref() is None
    # A surviving native conversion remains a usable independent snapshot.
    assert list(BackendInterface().bfs_layers(converted, 0)) == [[0], [1], [2]]


@pytest.mark.parametrize("cached", [False, True])
def test_backend_explicit_native_conversion_keeps_its_own_mutations(cached, monkeypatch):
    graph = nx.Graph([(0, 1)])
    if cached:
        monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
        nx.degree_centrality(graph, backend="franken_networkx")
        converted = next(iter(graph.__networkx_cache__["backends"]["franken_networkx"].values()))
    else:
        converted = BackendInterface.convert_from_nx(graph)
    converted.add_edge(1, 2)
    assert list(nx.bfs_layers(converted, 0, backend="franken_networkx")) == [[0], [1], [2]]
    assert list(graph) == [0, 1]


@pytest.mark.parametrize("roundtrip", [copy.deepcopy, lambda graph: pickle.loads(pickle.dumps(graph))])
def test_backend_copied_conversion_cache_recovers_its_new_source(roundtrip, monkeypatch):
    graph = nx.Graph([(0, 1)])
    graph.add_node(2)
    _warm_live_input_cache(graph, monkeypatch)
    restored = roundtrip(graph)
    layers = nx.bfs_layers(restored, 0, backend="franken_networkx")
    restored.add_edge(1, 2)
    assert list(layers) == [[0], [1], [2]]
    assert list(graph.edges()) == [(0, 1)]


def test_backend_lazy_callback_invalidates_caches_between_yields(monkeypatch):
    graph = nx.DiGraph()
    graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 10)])
    convert_from_nx = _warm_live_input_cache(graph, monkeypatch)
    calls = []

    def weight(u, v, data):
        calls.append((u, v))
        graph[1][2]["weight"] = 2 if len(calls) < 3 else 4
        return data["weight"]

    iterator = nx.all_pairs_dijkstra_path_length(graph, weight=weight, backend="franken_networkx")
    assert next(iterator) == (0, {0: 0, 1: 1, 2: 3})
    monkeypatch.setattr(BackendInterface, "convert_from_nx", staticmethod(convert_from_nx))
    assert nx.dijkstra_path_length(graph, 0, 2, backend="franken_networkx") == 3
    assert next(iterator) == (1, {1: 0, 2: 4})
    assert nx.dijkstra_path_length(graph, 0, 2, backend="franken_networkx") == 5


def test_backend_convert_from_nx_e2e_jsonl_emission():
    import hashlib
    import json
    import time
    from datetime import datetime, timezone
    from pathlib import Path
    import franken_networkx._fnx as _fnx_ext

    repo_root = Path(__file__).resolve().parents[2]
    out_path = repo_root / "artifacts" / "conformance" / "latest" / "backend_convert_from_nx_e2e.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    so_sha256 = hashlib.sha256(Path(_fnx_ext.__file__).read_bytes()).hexdigest()

    records = []
    for cls in CLASSES:
        g = _churned(cls, 19)
        full_ref = _from_nx_graph(g)
        input_sha256 = hashlib.sha256(repr(_shape(g)).encode("utf-8")).hexdigest()
        t0 = time.perf_counter()
        conv = BackendInterface.convert_from_nx(g, edge_attrs={"weight": 1})
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
        exp_adj = _shape(full_ref)[3]
        act_adj = _shape(conv)[3]
        weights_ok = all(set(d) == {"weight"} for *_, d in conv.edges(data=True))
        passed = (exp_adj == act_adj) and weights_ok
        assert passed, f"Conversion mismatch on {cls}"
        records.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "case_id": f"convert_from_nx_hinted_{cls}",
                "input_sha256": input_sha256,
                "fnx_version": getattr(fnx, "__version__", "0.2.3"),
                "nx_version": nx.__version__,
                "so_sha256": so_sha256,
                "graph_class": cls,
                "construction_path": "BackendInterface.convert_from_nx(edge_attrs={'weight': 1})",
                "expected": len(exp_adj),
                "actual": len(act_adj),
                "pass": passed,
                "duration_ms": elapsed_ms,
            }
        )

    out_path.write_text(
        "\n".join(json.dumps(r, sort_keys=True) for r in records) + "\n",
        encoding="utf-8",
    )
    assert len(records) == 4


_EXTENDED_TRAVERSAL_CASES = [
    ("generic_bfs_edges", {"source": 0, "depth_limit": 2}),
    ("bfs_labeled_edges", {"sources": [0, 6]}),
    ("dfs_labeled_edges", {"source": 0, "depth_limit": 2, "sort_neighbors": sorted}),
    ("bfs_beam_edges", {"source": 0, "value": lambda node: node, "width": 2}),
]


@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("input_module", [nx, fnx], ids=["networkx", "native"])
@pytest.mark.parametrize("automatic", [False, True])
@pytest.mark.parametrize("algorithm, kwargs", _EXTENDED_TRAVERSAL_CASES)
def test_backend_extended_traversals_are_available_and_match_reference(
    algorithm, kwargs, cls_name, input_module, automatic, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    expected_graph = getattr(nx, cls_name)()
    expected_graph.add_nodes_from(range(7))
    expected_graph.add_edges_from(
        [(0, 2), (0, 1), (2, 3), (1, 3), (3, 4), (4, 2), (2, 2)]
    )
    graph = getattr(input_module, cls_name)(expected_graph)
    expected = list(getattr(nx, algorithm)(expected_graph, backend="networkx", **kwargs))
    implementation = backend_module._SUPPORTED_ALGORITHMS[algorithm]
    inputs = []

    @wraps(implementation)
    def observed(*args, **options):
        inputs.append(args[0] if args else options["G"])
        return implementation(*args, **options)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, algorithm, observed)
    if automatic:
        monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
        result = getattr(nx, algorithm)(G=graph, **kwargs)
    else:
        result = getattr(nx, algorithm)(G=graph, backend="franken_networkx", **kwargs)
    assert list(result) == expected
    assert len(inputs) == 1 and inputs[0] is graph


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("algorithm", [case[0] for case in _EXTENDED_TRAVERSAL_CASES])
def test_backend_extended_traversals_observe_live_rows_across_yields(
    algorithm, cls_name, cached, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = getattr(nx, cls_name)()
        graph.add_nodes_from(range(8))
        graph.add_edges_from([(0, 1), (0, 2), (1, 3), (2, 4)])
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"][backend]
        kwargs = {"value": lambda node: node} if algorithm == "bfs_beam_edges" else {}
        walk = getattr(nx, algorithm)(graph, 0, backend=backend, **kwargs)
        # Changes after the function call must reach the first graph read.
        graph.add_edge(4, 7)
        first = next(walk)
        # Neither BFS's pending frontier nor DFS has opened node 3 yet.
        graph.add_edge(3, 5)
        result = first, list(walk)
        assert any(edge[:2] == (3, 5) for edge in result[1])
        assert any(edge[:2] == (4, 7) for edge in result[1])
        return result

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("algorithm", [case[0] for case in _EXTENDED_TRAVERSAL_CASES])
def test_backend_extended_traversal_close_releases_source_and_clears_conversions(
    algorithm, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = nx.DiGraph([(0, 1), (1, 2)])
    graph_ref = weakref.ref(graph)
    kwargs = {"value": lambda node: node} if algorithm == "bfs_beam_edges" else {}
    walk = getattr(nx, algorithm)(graph, 0, backend="franken_networkx", **kwargs)
    next(walk)
    nx.dijkstra_path_length(graph, 0, 2, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]
    walk.close()
    assert not graph.__networkx_cache__.get("backends")
    del graph
    gc.collect()
    assert graph_ref() is None


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("failure", [None, RuntimeError, StopIteration], ids=["success", "error", "stop"])
@pytest.mark.parametrize("algorithm", [case[0] for case in _EXTENDED_TRAVERSAL_CASES])
def test_backend_extended_traversal_providers_preserve_timing_and_clear_caches(
    algorithm, failure, cached, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(backend):
        graph = nx.DiGraph()
        graph.add_weighted_edges_from([(0, 1, 1), (1, 2, 5), (0, 3, 1)])
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
        events = []
        changed = False

        def mutate():
            nonlocal changed
            if not changed:
                changed = True
                # Build a conversion inside the provider, then change an
                # attribute directly, bypassing graph-method invalidation.
                assert nx.dijkstra_path_length(
                    graph, 0, 2, backend="franken_networkx"
                ) == 6
                assert graph.__networkx_cache__["backends"]["franken_networkx"]
                graph[1][2]["weight"] = 1
                if failure is not None:
                    raise failure("traversal provider stopped")

        def neighbors(node):
            events.append(("neighbors", node))
            mutate()
            return graph.neighbors(node)

        def value(node):
            events.append(("value", node))
            mutate()
            return node

        def sort_neighbors(nodes):
            events.append(("sort",))
            mutate()
            return sorted(nodes)

        class Sources:
            def __iter__(self):
                events.append(("sources",))
                mutate()
                return iter([0])

        if algorithm == "generic_bfs_edges":
            walk = nx.generic_bfs_edges(graph, 0, neighbors, backend=backend)
        elif algorithm == "bfs_beam_edges":
            walk = nx.bfs_beam_edges(graph, 0, value, backend=backend)
        elif algorithm == "dfs_labeled_edges":
            walk = nx.dfs_labeled_edges(graph, 0, sort_neighbors=sort_neighbors, backend=backend)
        else:
            walk = nx.bfs_labeled_edges(graph, Sources(), backend=backend)
        assert events == []
        observations = []
        try:
            while True:
                item = next(walk)
                observations.append(("yield", item, events.copy()))
                if changed and backend == "franken_networkx":
                    assert not graph.__networkx_cache__.get("backends")
                    assert nx.dijkstra_path_length(graph, 0, 2, backend=backend) == 2
        except StopIteration:
            observations.append(("stop", events.copy()))
        except Exception as error:
            cause = error.__cause__
            observations.append((
                "error", type(error), error.args,
                None if cause is None else (type(cause), cause.args), events.copy(),
            ))
        assert changed
        if backend == "franken_networkx":
            assert not graph.__networkx_cache__.get("backends")
            assert nx.dijkstra_path_length(graph, 0, 2, backend=backend) == 2
        return observations

    assert run("franken_networkx") == run("networkx")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("provider", ["selection", "adjacency"])
@pytest.mark.parametrize("call_style", ["keyword", "positional"])
def test_backend_triangles_preserves_original_live_graph(
    cached, provider, call_style, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    received = []
    function = backend_module._SUPPORTED_ALGORITHMS["triangles"]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "triangles", record_input)

    def run(backend):
        graph = nx.Graph([(0, 1), (1, 2), (2, 0)])
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"]["franken_networkx"]
        events = []
        nodes = None
        if provider == "selection":
            def selected_nodes():
                events.append(0)
                yield 0
                graph.remove_edge(1, 2)
                events.append(1)
                yield 1
                events.append(2)
                yield 2

            nodes = selected_nodes()
        else:
            def adjacency():
                events.append("adjacency")
                yield 0, {1: {}, 2: {}}
                yield 1, {0: {}}
                yield 2, {0: {}}

            graph.adjacency = adjacency

        if call_style == "positional":
            result = nx.triangles(graph, nodes, backend=backend)
        else:
            result = nx.triangles(graph, nodes=nodes, backend=backend)
        if backend == "franken_networkx":
            assert received[-1] is graph
            assert not graph.__networkx_cache__.get("backends")
        return result, events

    expected = run("networkx")
    assert expected[0] == ({0: 1, 1: 0, 2: 0} if provider == "selection" else {0: 0, 1: 0, 2: 0})
    assert run("franken_networkx") == expected
    assert len(received) == 1


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("nodes", [None, 0, [0, 2]])
def test_backend_triangles_retains_plain_native_conversion(cached, nodes, monkeypatch):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = nx.Graph([(0, 1), (1, 2), (2, 0), (2, 3)])
    expected = nx.triangles(graph, nodes=nodes, backend="networkx")
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]

    received = []
    function = backend_module._SUPPORTED_ALGORITHMS["triangles"]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "triangles", record_input)
    assert nx.triangles(graph, nodes=nodes, backend="franken_networkx") == expected
    assert len(received) == 1
    assert type(received[0]) is fnx.Graph
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("name", ["transitivity", "generalized_degree"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("provider", ["asymmetric_view", "public_adjacency"])
def test_backend_neighborhood_metrics_keep_original_rows(name, cached, provider, monkeypatch):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = nx.Graph([(0, 1), (1, 2), (2, 0)])
    hidden = False
    if provider == "asymmetric_view":
        graph = nx.subgraph_view(
            graph, filter_edge=lambda left, right: not hidden or (left, right) != (1, 2)
        )
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if provider == "asymmetric_view":
        hidden = True
    else:
        graph.adj = {0: {}, 1: {}, 2: {}}
    expected = getattr(nx, name)(graph, backend="networkx")

    received = []
    function = backend_module._SUPPORTED_ALGORITHMS[name]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, name, record_input)
    assert getattr(nx, name)(graph, backend="franken_networkx") == expected
    assert received == [graph]
    assert received[0] is graph
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("call_style", ["keyword", "positional"])
def test_backend_generalized_degree_keeps_lazy_selection(cached, call_style, monkeypatch):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    received = []
    function = backend_module._SUPPORTED_ALGORITHMS["generalized_degree"]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "generalized_degree", record_input)

    def run(backend):
        graph = nx.Graph([(0, 1), (1, 2), (2, 0)])
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"]["franken_networkx"]

        def selected_nodes():
            yield 0
            graph.remove_edge(1, 2)
            yield 1
            yield 2

        if call_style == "positional":
            result = nx.generalized_degree(graph, selected_nodes(), backend=backend)
        else:
            result = nx.generalized_degree(graph, nodes=selected_nodes(), backend=backend)
        if backend == "franken_networkx":
            assert received[-1] is graph
            assert not graph.__networkx_cache__.get("backends")
        return {node: list(distribution.items()) for node, distribution in result.items()}

    expected = run("networkx")
    assert expected == {0: [(1, 2)], 1: [(0, 1)], 2: [(0, 1)]}
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("name,graph_class,nodes", [
    ("transitivity", "Graph", None),
    ("transitivity", "DiGraph", None),
    ("generalized_degree", "Graph", None),
    ("generalized_degree", "Graph", 0),
    ("generalized_degree", "Graph", [0, 2]),
])
def test_backend_neighborhood_metrics_keep_ordinary_conversion(
    cached, name, graph_class, nodes, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = getattr(nx, graph_class)([(0, 1), (1, 2), (2, 0), (2, 3)])
    kwargs = {"nodes": nodes} if name == "generalized_degree" else {}
    expected = getattr(nx, name)(graph, backend="networkx", **kwargs)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    received = []
    function = backend_module._SUPPORTED_ALGORITHMS[name]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, name, record_input)
    assert getattr(nx, name)(graph, backend="franken_networkx", **kwargs) == expected
    assert len(received) == 1
    assert type(received[0]) is getattr(fnx, graph_class)
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("name,graph_class", [
    ("transitivity", "MultiGraph"),
    ("transitivity", "MultiDiGraph"),
    ("generalized_degree", "DiGraph"),
    ("generalized_degree", "MultiGraph"),
    ("generalized_degree", "MultiDiGraph"),
])
def test_backend_neighborhood_metrics_preserve_graph_errors(name, graph_class):
    graph = getattr(nx, graph_class)([(0, 1), (1, 2), (2, 0)])
    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        getattr(nx, name)(graph, backend="networkx")
    with pytest.raises(nx.NetworkXNotImplemented) as actual:
        getattr(nx, name)(graph, backend="franken_networkx")
    assert actual.value.args == expected.value.args


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("nodes", [None, 0, [0, 2]])
@pytest.mark.parametrize(
    "provider", ["filtered", "private", "public_adjacency", "neighbors", "getitem"]
)
def test_backend_square_clustering_keeps_private_row_semantics(
    cached, nodes, provider, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    active = False
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    if provider == "getitem":
        class Graph(nx.Graph):
            def __getitem__(self, node):
                if active:
                    raise AssertionError("square counts must not read public getitem")
                return super().__getitem__(node)

        graph = Graph(edges)
    else:
        graph = nx.Graph(edges)
    if provider == "filtered":
        graph = nx.subgraph_view(
            graph, filter_edge=lambda left, right: not active or (left, right) != (1, 2)
        )
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if provider == "private":
        graph._adj = {
            0: {1: {}, 3: {}}, 1: {0: {}},
            2: {1: {}, 3: {}}, 3: {2: {}, 0: {}},
        }
    elif provider == "public_adjacency":
        graph.adj = {node: {} for node in range(4)}
    elif provider == "neighbors":
        def unrelated_reader(node):
            raise AssertionError("square counts must not read public neighbors")

        graph.neighbors = unrelated_reader
    active = True
    expected = nx.square_clustering(graph, nodes=nodes, backend="networkx")
    received = []
    function = backend_module._SUPPORTED_ALGORITHMS["square_clustering"]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "square_clustering", record_input)
    assert nx.square_clustering(graph, nodes=nodes, backend="franken_networkx") == expected
    assert len(received) == 1
    assert received[0] is graph
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("call_style", ["keyword", "positional"])
def test_backend_square_clustering_keeps_lazy_selection_and_row_cache(
    cached, call_style, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    received = []
    function = backend_module._SUPPORTED_ALGORITHMS["square_clustering"]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "square_clustering", record_input)

    def run(backend):
        graph = nx.Graph([(0, 1), (1, 2), (2, 3), (3, 0)])
        if cached and backend == "franken_networkx":
            nx.relabel_nodes(graph, {}, backend=backend)
            assert graph.__networkx_cache__["backends"]["franken_networkx"]
        events = []

        def selected_nodes():
            events.append(("first", graph.has_edge(0, 1)))
            yield 0
            graph.remove_edge(0, 1)
            events.append(("second", graph.has_edge(0, 1)))
            yield 2

        if call_style == "positional":
            result = nx.square_clustering(graph, selected_nodes(), backend=backend)
        else:
            result = nx.square_clustering(graph, nodes=selected_nodes(), backend=backend)
        if backend == "franken_networkx":
            assert received[-1] is graph
            assert not graph.__networkx_cache__.get("backends")
        return result, events

    expected = run("networkx")
    # Both rows were first read while counting node 0. The later selector
    # mutation must not invalidate this algorithm's per-call neighbor cache.
    assert expected == ({0: 1.0, 2: 1.0}, [("first", True), ("second", False)])
    assert run("franken_networkx") == expected


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("nodes", [None, 0, [0, 2]])
@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_backend_square_clustering_keeps_ordinary_conversion(
    cached, nodes, graph_class, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = getattr(nx, graph_class)([(0, 1), (1, 2), (2, 3), (3, 0)])
    expected = nx.square_clustering(graph, nodes=nodes, backend="networkx")
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    received = []
    function = backend_module._SUPPORTED_ALGORITHMS["square_clustering"]

    @wraps(function)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return function(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, "square_clustering", record_input)
    assert nx.square_clustering(graph, nodes=nodes, backend="franken_networkx") == expected
    assert len(received) == 1
    assert type(received[0]) is getattr(fnx, graph_class)
    assert graph.__networkx_cache__["backends"]["franken_networkx"]

