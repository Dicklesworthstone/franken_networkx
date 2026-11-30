"""Spanning-tree enumeration: count parity, Cayley golden, MST optimality.

Covers ``number_of_spanning_trees`` (Kirchhoff's theorem), the MST
optimality invariant, and ``random_spanning_tree`` validity. None had a
dedicated test file.

br-r37-c1-uvvqy
"""

from __future__ import annotations

import math
import random
import warnings

import pytest
import networkx as nx
import franken_networkx as fnx


def _connected(seed, weighted=False, p=0.5):
    rng = random.Random(seed)
    n = rng.randint(3, 7)
    fg = fnx.Graph()
    fg.add_nodes_from(range(n))
    for u in range(n):
        for v in range(u + 1, n):
            if rng.random() < p:
                if weighted:
                    fg.add_edge(u, v, weight=rng.randint(1, 5))
                else:
                    fg.add_edge(u, v)
    ng = nx.Graph()
    ng.add_nodes_from(range(n))
    ng.add_edges_from((u, v, d) for u, v, d in fg.edges(data=True))
    return fg, ng, n


@pytest.mark.parametrize("weighted", [False, True])
@pytest.mark.parametrize("seed", range(40))
def test_number_of_spanning_trees_matches_networkx(weighted, seed):
    fg, ng, _ = _connected(seed, weighted=weighted)
    if not nx.is_connected(ng):
        pytest.skip("disconnected")
    kwargs = {"weight": "weight"} if weighted else {}
    assert fnx.number_of_spanning_trees(fg, **kwargs) == pytest.approx(
        nx.number_of_spanning_trees(ng, **kwargs), rel=1e-6
    )


# br-r37-c1-33ctq: with no spanning tree (disconnected; weakly disconnected once
# root is valid) networkx returns the literal int 0 - the test above skips that
# case, and fnx's kernel answered its determinant, 0.0. Errors keep their order:
# the null graph and a missing/unknown root still raise first.
def _count_case(lib, cls, shape):
    g = getattr(lib, cls)()
    if shape == "null":
        return g
    g.add_edges_from([(0, 1, {"weight": 2}), (1, 2, {"weight": 3}), (2, 0, {"weight": 1})])
    if shape == "disconnected":
        g.add_edges_from([(5, 6, {"weight": 1.5})])
    elif shape == "isolated":
        g.add_node(9)
    return g


def _count_outcome(fn, g, kwargs):
    try:
        value = fn(g, **kwargs)
    except Exception as exc:  # noqa: BLE001 - the raise is the answer
        return ("raise", type(exc).__name__, str(exc))
    return ("ok", value if isinstance(value, int) else round(value, 6), type(value).__name__)


@pytest.mark.parametrize("cls", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("shape", ["connected", "disconnected", "isolated", "null"])
@pytest.mark.parametrize("root", [None, 0, 99], ids=["no_root", "root", "missing_root"])
@pytest.mark.parametrize("weight", [None, "weight"])
def test_number_of_spanning_trees_no_tree_is_int_zero_like_networkx(cls, shape, root, weight):
    kwargs = {"root": root, "weight": weight}
    expected = _count_outcome(nx.number_of_spanning_trees, _count_case(nx, cls, shape), kwargs)
    got = _count_outcome(fnx.number_of_spanning_trees, _count_case(fnx, cls, shape), kwargs)
    assert got == expected


@pytest.mark.parametrize("n", range(2, 8))
def test_cayley_formula_golden(n):
    # Kirchhoff/Cayley: the complete graph K_n has exactly n^(n-2) spanning trees.
    assert round(fnx.number_of_spanning_trees(fnx.complete_graph(n))) == n ** (n - 2)


@pytest.mark.parametrize("seed", range(40))
def test_mst_is_optimal_and_is_a_tree(seed):
    fg, ng, n = _connected(seed, weighted=True, p=0.55)
    if not nx.is_connected(ng):
        pytest.skip("disconnected")
    mst = fnx.minimum_spanning_tree(fg, weight="weight")
    mst_weight = sum(d["weight"] for _, _, d in mst.edges(data=True))
    assert mst.number_of_edges() == n - 1
    assert nx.is_tree(nx.Graph(mst.edges()))
    # No spanning tree can weigh less than the MST.
    for k in range(3):
        rt = fnx.random_spanning_tree(fg, weight="weight", seed=seed * 10 + k)
        assert nx.is_tree(nx.Graph(rt.edges()))
        assert rt.number_of_edges() == n - 1
        assert mst_weight <= sum(fg[u][v]["weight"] for u, v in rt.edges()) + 1e-9


@pytest.mark.parametrize("weight", [None, "w"])
@pytest.mark.parametrize("seed", range(40))
def test_multigraph_counts_parallel_edges_like_networkx(seed, weight):
    # nro4w.7: networkx's Laplacian sums parallel edges (their weights, or 1
    # each). The native kernel counted each adjacent pair once: networkx's
    # test_mst gives MultiGraph 8 where fnx said 3.0, and MultiDiGraph
    # (root=0) 4 where fnx said 1.0.
    rng = random.Random(seed)
    n = rng.randint(1, 6)
    edges = [
        (rng.randrange(n), rng.randrange(n), rng.choice([1, 2, 0.5, 3]))
        for _ in range(rng.randint(0, 12))
    ]
    for cls_name, root in (("MultiGraph", None), ("MultiDiGraph", 0)):
        graphs = []
        for module in (nx, fnx):
            G = getattr(module, cls_name)()
            G.add_nodes_from(range(n))
            for u, v, w in edges:
                G.add_edge(u, v, w=w)
            graphs.append(G)
        expected = nx.number_of_spanning_trees(graphs[0], root=root, weight=weight)
        assert fnx.number_of_spanning_trees(graphs[1], root=root, weight=weight) == expected


def test_networkx_multigraph_examples():
    G = fnx.MultiGraph([(0, 1), (0, 1), (1, 2), (1, 2), (2, 0)])
    H = nx.MultiGraph([(0, 1), (0, 1), (1, 2), (1, 2), (2, 0)])
    assert fnx.number_of_spanning_trees(G) == nx.number_of_spanning_trees(H)
    assert round(fnx.number_of_spanning_trees(G)) == 8
    D = fnx.MultiDiGraph([(0, 1), (0, 1), (1, 2), (1, 2)])
    assert round(fnx.number_of_spanning_trees(D, root=0)) == 4


_COUNT_WEIGHT_DOMAINS = [
    pytest.param(1 + 1j, 1 - 1j, id="complex"),
    pytest.param(float("nan"), 2, id="nan"),
    pytest.param(float("inf"), 2, id="positive_infinity"),
    pytest.param(float("-inf"), 2, id="negative_infinity"),
    pytest.param("7", 2, id="numeric_text"),
    pytest.param("invalid", 2, id="invalid_text"),
    pytest.param(None, 2, id="none"),
    pytest.param([3], 2, id="list"),
]


def _weighted_count_graph(lib, graph_type, key, first, second):
    graph = getattr(lib, graph_type)()
    graph.add_edge(0, 1)
    graph.add_edge(1, 2)
    if graph.is_multigraph():
        graph[0][1][0][key] = first
        graph[1][2][0][key] = second
        graph.add_edge(0, 1)
        graph[0][1][1][key] = 3
    else:
        graph[0][1][key] = first
        graph[1][2][key] = second
    return graph


def _matrix_count_outcome(function, graph, **kwargs):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            value = function(graph, **kwargs)
        except Exception as exc:
            result = ("raise", type(exc), exc.args)
        else:
            result = ("return", type(value), value)
    return result, [(warning.category, str(warning.message)) for warning in caught]


def _assert_matrix_count_outcome(actual, expected):
    actual_result, actual_warnings = actual
    expected_result, expected_warnings = expected
    assert actual_result[:2] == expected_result[:2]
    if expected_result[0] == "raise":
        assert actual_result[2] == expected_result[2]
    elif math.isnan(expected_result[2]):
        assert math.isnan(actual_result[2])
    else:
        assert actual_result[2] == pytest.approx(expected_result[2], rel=1e-12, abs=0)
    assert actual_warnings == expected_warnings


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("first,second", _COUNT_WEIGHT_DOMAINS)
@pytest.mark.parametrize("route", ["direct", "backend"])
def test_spanning_count_preserves_weight_domain(graph_type, first, second, route):
    reference = _weighted_count_graph(nx, graph_type, "cost", first, second)
    expected = _matrix_count_outcome(
        nx.number_of_spanning_trees, reference, root=0, weight="cost", backend="networkx"
    )
    if route == "backend":
        actual = _matrix_count_outcome(
            nx.number_of_spanning_trees, reference,
            root=0, weight="cost", backend="franken_networkx",
        )
    else:
        graph = _weighted_count_graph(fnx, graph_type, "cost", first, second)
        actual = _matrix_count_outcome(
            fnx.number_of_spanning_trees, graph, root=0, weight="cost"
        )
    _assert_matrix_count_outcome(actual, expected)


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("key", [None, 0, ("cost",)], ids=["none_key", "integer_key", "tuple_key"])
@pytest.mark.parametrize("route", ["direct", "backend"])
def test_spanning_count_preserves_literal_weight_keys(graph_type, key, route):
    reference = _weighted_count_graph(nx, graph_type, key, 2, 3)
    expected = _matrix_count_outcome(
        nx.number_of_spanning_trees, reference, root=0, weight=key, backend="networkx"
    )
    if route == "backend":
        actual = _matrix_count_outcome(
            nx.number_of_spanning_trees, reference,
            root=0, weight=key, backend="franken_networkx",
        )
    else:
        graph = _weighted_count_graph(fnx, graph_type, key, 2, 3)
        actual = _matrix_count_outcome(
            fnx.number_of_spanning_trees, graph, root=0, weight=key
        )
    _assert_matrix_count_outcome(actual, expected)


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("root", [None, 99], ids=["missing_root", "absent_root"])
@pytest.mark.parametrize("key", ["cost", 0], ids=["string_key", "integer_key"])
def test_spanning_count_validates_root_before_weight_domain(graph_type, root, key):
    reference = _weighted_count_graph(nx, graph_type, key, "invalid", 2)
    graph = _weighted_count_graph(fnx, graph_type, key, "invalid", 2)
    _assert_matrix_count_outcome(
        _matrix_count_outcome(fnx.number_of_spanning_trees, graph, root=root, weight=key),
        _matrix_count_outcome(nx.number_of_spanning_trees, reference, root=root, weight=key),
    )


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("shape", ["null", "disconnected", "singleton"])
@pytest.mark.parametrize("key", ["cost", 0], ids=["string_key", "integer_key"])
def test_spanning_count_empty_and_disconnected_weight_domains(graph_type, shape, key):
    graphs = []
    for lib in (nx, fnx):
        graph = getattr(lib, graph_type)()
        if shape == "disconnected":
            graph.add_edge(0, 1, **{"cost": "invalid"})
            graph.add_node(2)
        elif shape == "singleton":
            graph.add_node(0)
        graphs.append(graph)
    _assert_matrix_count_outcome(
        _matrix_count_outcome(fnx.number_of_spanning_trees, graphs[1], root=0, weight=key),
        _matrix_count_outcome(nx.number_of_spanning_trees, graphs[0], root=0, weight=key),
    )


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize(
    "weight,first,second",
    [
        pytest.param(None, "ignored", None, id="unweighted"),
        pytest.param("cost", 1, 1, id="unit"),
        pytest.param("cost", 2, 3, id="integer"),
        pytest.param("cost", -2, 3, id="signed_integer"),
        pytest.param("cost", 0, 3, id="zero"),
        pytest.param("cost", 0.5, 1.5, id="float"),
    ],
)
def test_spanning_count_ordinary_weights_keep_native(graph_type, weight, first, second, monkeypatch):
    reference = _weighted_count_graph(nx, graph_type, "cost", first, second)
    graph = _weighted_count_graph(fnx, graph_type, "cost", first, second)
    native = fnx._raw_number_of_spanning_trees
    calls = []

    def counted_native(*args, **kwargs):
        calls.append(args[0])
        return native(*args, **kwargs)

    monkeypatch.setattr(fnx, "_raw_number_of_spanning_trees", counted_native)
    expected = nx.number_of_spanning_trees(reference, root=0, weight=weight)
    assert fnx.number_of_spanning_trees(graph, root=0, weight=weight) == pytest.approx(
        expected, rel=1e-12, abs=0
    )
    assert calls == [graph]


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize("value", [float("nan"), 1 + 1j], ids=["nan", "complex"])
def test_spanning_count_refreshes_domain_after_weight_update(graph_type, value):
    reference = _weighted_count_graph(nx, graph_type, "cost", 2, 3)
    graph = _weighted_count_graph(fnx, graph_type, "cost", 2, 3)
    held_attrs = graph[0][1]
    fnx.number_of_spanning_trees(graph, root=0, weight="cost")
    held_attrs["cost"] = value
    reference[0][1]["cost"] = value
    _assert_matrix_count_outcome(
        _matrix_count_outcome(fnx.number_of_spanning_trees, graph, root=0, weight="cost"),
        _matrix_count_outcome(nx.number_of_spanning_trees, reference, root=0, weight="cost"),
    )


def _count_with_edge_provider(module, graph_type, weight, mutate=False, backend=None):
    graph = getattr(module, graph_type)()
    graph.add_edges_from([(0, 1), (1, 2)])
    records = [(0, 1, {weight: 2}), (1, 2, {weight: 3})]
    trace = []

    def edges(nbunch=None, data=False, keys=False, default=None):
        trace.append((nbunch, data, keys, default))
        for index, (u, v, attrs) in enumerate(records):
            if mutate and index == 1:
                attrs[weight] = 7
                graph.graph["read_second_edge"] = True
            row = (u, v, 0) if keys and graph.is_multigraph() else (u, v)
            if data is True:
                yield (*row, attrs)
            elif data is False:
                yield row
            else:
                yield (*row, attrs.get(data, default))

    if backend == "warm":
        nx.is_regular(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    graph.edges = edges
    if backend is not None:
        result = nx.number_of_spanning_trees(
            graph, root=0, weight=weight, backend="franken_networkx"
        )
    else:
        result = module.number_of_spanning_trees(graph, root=0, weight=weight)
    return result, trace, dict(graph.graph)


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [None, "cost"])
@pytest.mark.parametrize("mutate", [False, True])
@pytest.mark.parametrize("route", ["direct", "backend-cold", "backend-warm"])
def test_spanning_count_preserves_edge_readers_and_their_mutations(
    graph_type, weight, mutate, route, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    expected, expected_trace, expected_attrs = _count_with_edge_provider(
        nx, graph_type, weight, mutate
    )
    module = fnx if route == "direct" else nx
    backend = None if route == "direct" else route.removeprefix("backend-")
    actual, actual_trace, actual_attrs = _count_with_edge_provider(
        module, graph_type, weight, mutate, backend=backend
    )
    assert actual == pytest.approx(expected, rel=1e-12, abs=0)
    assert actual_trace == expected_trace == [(None, weight, False, 1)]
    assert actual_attrs == expected_attrs
    assert expected == pytest.approx(14 if mutate else 6)


def _count_asymmetric_rows(module, graph_type, kind, *, warm=False):
    graph = getattr(module, graph_type)()
    graph.add_nodes_from([0, 1, 2])
    graph.add_edges_from([(0, 2), (1, 2)])
    if kind == "view":
        asymmetric = [False]
        if graph.is_multigraph():
            graph = module.subgraph_view(
                graph, filter_edge=lambda u, v, key: not asymmetric[0] or u < v
            )
        else:
            graph = module.subgraph_view(
                graph, filter_edge=lambda u, v: not asymmetric[0] or u < v
            )
    if warm:
        nx.is_regular(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if kind == "view":
        asymmetric[0] = True
    else:
        data = {0: {}} if graph.is_multigraph() else {}
        graph._adj = {0: {2: data.copy()}, 1: {2: data.copy()}, 2: {}}
    return graph


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("kind", ["view", "private"])
@pytest.mark.parametrize("route", ["direct", "networkx-input", "backend-cold", "backend-warm"])
def test_spanning_count_checks_visible_connectivity_before_materialization(
    graph_type, kind, route, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    reference = _count_asymmetric_rows(nx, graph_type, kind)
    expected = nx.number_of_spanning_trees(reference)
    assert type(expected) is int and expected == 0
    module = fnx if route == "direct" else nx
    graph = _count_asymmetric_rows(
        module, graph_type, kind, warm=route == "backend-warm"
    )
    if route == "backend-warm":
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if route.startswith("backend-"):
        actual = nx.number_of_spanning_trees(graph, backend="franken_networkx")
    else:
        actual = fnx.number_of_spanning_trees(graph)
    assert type(actual) is int and actual == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("shape,root", [("null", None), ("connected", None), ("connected", 99)])
def test_spanning_count_rejects_null_graph_and_root_before_edge_provider(graph_type, shape, root):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        if shape != "null":
            graph.add_edge(0, 1)

        def reject_edges(*args, **kwargs):
            raise AssertionError("edge provider read before count validation")

        graph.edges = reject_edges
        outcomes.append(_count_outcome(module.number_of_spanning_trees, graph, {"root": root}))
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == "raise"


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize("route", ["direct", "backend-cold", "backend-warm"])
def test_spanning_count_keeps_provider_not_implemented_exception(graph_type, route, monkeypatch):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    for module in (nx, fnx) if route == "direct" else (nx,):
        graph = getattr(module, graph_type)()
        graph.add_edges_from([(0, 1), (1, 2)])
        if route == "backend-warm":
            nx.is_regular(graph, backend="franken_networkx")
            assert graph.__networkx_cache__["backends"]["franken_networkx"]

        def reject_edges(*args, **kwargs):
            raise nx.NetworkXNotImplemented("count edge provider refused")

        graph.edges = reject_edges
        with pytest.raises(nx.NetworkXNotImplemented, match="^count edge provider refused$"):
            if route == "direct":
                module.number_of_spanning_trees(graph, root=0)
            else:
                nx.number_of_spanning_trees(graph, root=0, backend="franken_networkx")
