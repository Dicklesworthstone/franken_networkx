"""Conformance guard for gutman_index / schultz_index native-kernel routing.

br-r37-c1-distidx routes the weight=None path of gutman_index and schultz_index to
the byte-exact native kernels (_fnx.gutman_index_rust / schultz_index_rust),
replacing an all-pairs shortest_path_length dict materialization + an O(V^2)
Python double-loop. This locks the full contract vs networkx so the routing stays
byte-exact:

  * connected simple graphs: value matches nx (weight=None);
  * weighted path still matches nx;
  * disconnected -> inf; multigraph/directed -> NetworkXNotImplemented.

Numerical parity uses real fnx and NetworkX implementations. Native-route
checks wrap the real kernels to record their input graph.
"""

from __future__ import annotations

import random

import pytest
import networkx as nx
import franken_networkx as fnx


@pytest.mark.parametrize("fn", ["gutman_index", "schultz_index"])
@pytest.mark.parametrize("seed", range(25))
def test_unweighted_matches_networkx(fn, seed):
    r = random.Random(seed)
    n = r.randint(5, 12)
    edges = [(u, v) for u in range(n) for v in range(u + 1, n) if r.random() < 0.5]
    fg = fnx.Graph(list(edges))
    ng = nx.Graph(list(edges))
    ffn, nfn = getattr(fnx, fn), getattr(nx, fn)
    if not nx.is_connected(ng):
        assert ffn(fg) == float("inf")
    else:
        assert ffn(fg) == pytest.approx(nfn(ng))


@pytest.mark.parametrize("fn", ["gutman_index", "schultz_index"])
@pytest.mark.parametrize("seed", range(10))
def test_weighted_matches_networkx(fn, seed):
    r = random.Random(seed)
    n = r.randint(5, 9)
    fg, ng = fnx.Graph(), nx.Graph()
    fg.add_nodes_from(range(n)); ng.add_nodes_from(range(n))
    for u in range(n):
        for v in range(u + 1, n):
            if r.random() < 0.6:
                w = r.randint(1, 9)
                fg.add_edge(u, v, weight=w); ng.add_edge(u, v, weight=w)
    if not nx.is_connected(ng):
        pytest.skip("disconnected")
    ffn, nfn = getattr(fnx, fn), getattr(nx, fn)
    assert ffn(fg, weight="weight") == pytest.approx(nfn(ng, weight="weight"))


@pytest.mark.parametrize("fn", ["gutman_index", "schultz_index"])
def test_multigraph_directed_rejected(fn):
    ffn = getattr(fnx, fn)
    with pytest.raises(fnx.NetworkXNotImplemented):
        ffn(fnx.MultiGraph([(0, 1), (1, 2)]))
    with pytest.raises(fnx.NetworkXNotImplemented):
        ffn(fnx.DiGraph([(0, 1), (1, 2)]))


@pytest.mark.parametrize("seed", range(20))
def test_generalized_degree_native_routing(seed):
    import collections
    r = random.Random(seed)
    n = r.randint(5, 11)
    edges = [(u, v) for u in range(n) for v in range(u + 1, n) if r.random() < 0.45]
    fg = fnx.Graph(list(edges)); fg.add_nodes_from(range(n))
    ng = nx.Graph(list(edges)); ng.add_nodes_from(range(n))

    fr = fnx.generalized_degree(fg)   # nodes=None -> native kernel path
    nr = nx.generalized_degree(ng)
    assert fr == nr                                   # value
    # nx returns Counter values; routing must preserve the type.
    for node in fg:
        assert isinstance(fr[node], collections.Counter)
    # nbunch filter (Python path) still matches.
    sub = list(range(min(3, n)))
    assert fnx.generalized_degree(fg, sub) == nx.generalized_degree(ng, sub)


def test_generalized_degree_directed_multigraph_rejected():
    with pytest.raises(fnx.NetworkXNotImplemented):
        fnx.generalized_degree(fnx.DiGraph([(0, 1), (1, 2)]))
    with pytest.raises(fnx.NetworkXNotImplemented):
        fnx.generalized_degree(fnx.MultiGraph([(0, 1), (1, 2)]))


# Edge-case graphs where native-kernel bugs tend to hide (cf the google_matrix
# dangling-node bug found this campaign). All verified clean vs nx.
_EDGE_CASES = {
    "single_node": ([], [0]),
    "two_node": ([(0, 1)], [0, 1]),
    "star": ([(0, 1), (0, 2), (0, 3), (0, 4)], list(range(5))),
    "complete": ([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)], list(range(4))),
    "path": ([(0, 1), (1, 2), (2, 3), (3, 4)], list(range(5))),
}


@pytest.mark.parametrize("name", list(_EDGE_CASES))
@pytest.mark.parametrize("fn", ["gutman_index", "schultz_index"])
def test_distance_index_edge_case_graphs(fn, name):
    edges, nodes = _EDGE_CASES[name]
    fg = fnx.Graph(edges); fg.add_nodes_from(nodes)
    ng = nx.Graph(edges); ng.add_nodes_from(nodes)
    assert getattr(fnx, fn)(fg) == pytest.approx(getattr(nx, fn)(ng))


@pytest.mark.parametrize("name", list(_EDGE_CASES))
def test_generalized_degree_edge_case_graphs(name):
    edges, nodes = _EDGE_CASES[name]
    fg = fnx.Graph(edges); fg.add_nodes_from(nodes)
    ng = nx.Graph(edges); ng.add_nodes_from(nodes)
    assert dict(fnx.generalized_degree(fg)) == dict(nx.generalized_degree(ng))


def _restore_distance_index_graph(module, restoration):
    import copy
    import pickle

    graph = module.Graph()
    graph.graph["payload"] = []
    graph.add_weighted_edges_from(
        [(0, 1, 2), (1, 2, 3), (2, 3, 4)], weight="distance"
    )
    if restoration.startswith("subgraph_"):
        graph.add_edge(3, "hidden", distance=100)
        graph = graph.subgraph(range(4))
    if restoration.endswith("pickle"):
        return pickle.loads(pickle.dumps(graph, protocol=pickle.HIGHEST_PROTOCOL))
    return copy.deepcopy(graph)


@pytest.mark.parametrize("name", ["gutman_index", "schultz_index", "hyper_wiener_index"])
@pytest.mark.parametrize("weight", [None, "distance"])
@pytest.mark.parametrize(
    "restoration", ["pickle", "deepcopy", "subgraph_pickle", "subgraph_deepcopy"]
)
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_distance_indices_use_restored_logical_graph(name, weight, restoration, dispatch):
    actual_graph = _restore_distance_index_graph(fnx, restoration)
    reference = _restore_distance_index_graph(nx, restoration)
    assert list(actual_graph) == list(reference) == [0, 1, 2, 3]

    changes = ("initial", "weight") if nx.is_frozen(reference) else (
        "initial", "weight", "topology"
    )
    for change in changes:
        if change == "weight":
            actual_graph[0][1]["distance"] = reference[0][1]["distance"] = 7
        elif change == "topology":
            actual_graph.add_edge(0, 3, distance=1)
            reference.add_edge(0, 3, distance=1)

        expected = getattr(nx, name)(reference, weight=weight, backend="networkx")
        before = [(u, v, dict(data)) for u, v, data in actual_graph.edges(data=True)]
        actual = (
            getattr(fnx, name)(actual_graph, weight=weight)
            if dispatch == "direct"
            else getattr(nx, name)(
                actual_graph, weight=weight, backend="franken_networkx"
            )
        )
        assert actual == expected
        assert actual > 0
        assert list(actual_graph.edges(data=True)) == before
        assert list(actual_graph.edges(data=True)) == list(reference.edges(data=True))


@pytest.mark.parametrize("name", ["gutman_index", "schultz_index", "hyper_wiener_index"])
def test_distance_indices_accept_networkx_graph_rows(name):
    graph = nx.path_graph(4)
    assert getattr(fnx, name)(graph) == getattr(nx, name)(graph, backend="networkx")


@pytest.mark.parametrize("name", ["gutman_index", "schultz_index", "hyper_wiener_index"])
@pytest.mark.parametrize("cached", [False, True])
def test_distance_index_backend_reads_current_networkx_weights(monkeypatch, name, cached):
    graph = nx.Graph()
    graph.add_weighted_edges_from(
        [(0, 1, 2), (1, 2, 3), (2, 3, 4)], weight="distance"
    )
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    for amount in (2, 7):
        graph[0][1]["distance"] = amount
        assert getattr(nx, name)(
            graph, weight="distance", backend="franken_networkx"
        ) == getattr(nx, name)(graph, weight="distance", backend="networkx")


@pytest.mark.parametrize(
    "name,raw_name,options",
    [
        ("gutman_index", "gutman_index_rust", {}),
        ("schultz_index", "schultz_index_rust", {}),
        ("hyper_wiener_index", "hyper_wiener_index_rust", {}),
        (
            "hyper_wiener_index",
            "hyper_wiener_index_weighted_rust",
            {"weight": "distance"},
        ),
    ],
)
def test_distance_indices_keep_ordinary_native_graph(monkeypatch, name, raw_name, options):
    graph, reference = fnx.Graph(), nx.Graph()
    for current in (graph, reference):
        current.add_weighted_edges_from(
            [(0, 1, 2), (1, 2, 3), (2, 3, 4)], weight="distance"
        )
    original = getattr(fnx._fnx, raw_name)
    seen = []

    def observed(current, *args, **kwargs):
        seen.append(current)
        return original(current, *args, **kwargs)

    monkeypatch.setattr(fnx._fnx, raw_name, observed)
    assert getattr(fnx, name)(graph, **options) == getattr(nx, name)(
        reference, backend="networkx", **options
    )
    assert len(seen) == 1 and seen[0] is graph


@pytest.mark.parametrize("name", ["gutman_index", "schultz_index", "hyper_wiener_index"])
@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("restoration", ["pickle", "deepcopy"])
def test_distance_indices_keep_restored_graph_family_errors(name, graph_type, restoration):
    import copy
    import pickle

    graph = getattr(fnx, graph_type)([(0, 1), (1, 2)])
    graph.graph["payload"] = []
    graph = (
        pickle.loads(pickle.dumps(graph))
        if restoration == "pickle"
        else copy.deepcopy(graph)
    )
    with pytest.raises(fnx.NetworkXNotImplemented):
        getattr(fnx, name)(graph)
