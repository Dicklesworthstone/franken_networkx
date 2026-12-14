import itertools
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction

import pytest

import franken_networkx as fnx

nx = pytest.importorskip("networkx")


def _edge_records(G):
    def normalize_endpoints(u, v):
        if G.is_directed():
            return u, v
        return tuple(sorted((u, v)))

    if G.is_multigraph():
        return sorted(
            (
                *normalize_endpoints(u, v),
                key,
                data,
            )
            for u, v, key, data in G.edges(keys=True, data=True)
        )
    return sorted(
        (
            *normalize_endpoints(u, v),
            data,
        )
        for u, v, data in G.edges(data=True)
    )


def _normalize_attrs(attrs):
    return tuple(sorted((repr(key), repr(value)) for key, value in dict(attrs).items()))


def _graph_signature(G):
    return (
        tuple(sorted((repr(key), repr(value)) for key, value in dict(G.graph).items())),
        sorted((repr(node), _normalize_attrs(data)) for node, data in G.nodes(data=True)),
        sorted(
            tuple(repr(part) for part in edge[:-1]) + (_normalize_attrs(edge[-1]),)
            for edge in _edge_records(G)
        ),
    )


def _operator_graph_pair(fnx_cls, nx_cls):
    left = fnx_cls()
    right = fnx_cls()
    left_nx = nx_cls()
    right_nx = nx_cls()
    for graph, side in [(left, "left"), (left_nx, "left")]:
        graph.graph["side"] = side
        graph.add_node("a", color="red")
        graph.add_node("b")
        graph.add_node("c")
        if graph.is_multigraph():
            graph.add_edge("a", "b", key=1, weight=1)
            graph.add_edge("a", "b", key=2, weight=2)
            graph.add_edge("b", "c", key=1, weight=3)
        else:
            graph.add_edge("a", "b", weight=1)
            graph.add_edge("b", "c", weight=3)
    for graph, side in [(right, "right"), (right_nx, "right")]:
        graph.graph["side"] = side
        graph.add_node("a", size=1)
        graph.add_node("b")
        graph.add_node("d")
        if graph.is_multigraph():
            graph.add_edge("a", "b", key=1, cost=4)
            graph.add_edge("a", "b", key=3, cost=5)
            graph.add_edge("b", "d", key=1, cost=6)
        else:
            graph.add_edge("a", "b", cost=4)
            graph.add_edge("b", "d", cost=6)
    return left, right, left_nx, right_nx


def _block_networkx_operators(monkeypatch, *names):
    def fail_networkx(*args, **kwargs):
        raise AssertionError("NetworkX graph operator fallback should not be used")

    for name in names:
        monkeypatch.setattr(nx, name, fail_networkx)


def test_line_graph_matches_networkx_for_simple_path_without_fallback(monkeypatch):
    graph = fnx.path_graph(4)
    expected = nx.line_graph(nx.path_graph(4))

    _block_networkx_operators(monkeypatch, "line_graph")
    result = fnx.line_graph(graph)

    assert type(result).__name__ == type(expected).__name__
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert _edge_records(result) == _edge_records(expected)


def test_line_graph_matches_networkx_for_multigraph_and_create_using_without_fallback(monkeypatch):
    graph = fnx.MultiGraph()
    graph.add_edge("a", "b", key=5, capacity=2)
    graph.add_edge("b", "c", key=9, capacity=3)

    expected_input = nx.MultiGraph()
    expected_input.add_edge("a", "b", key=5, capacity=2)
    expected_input.add_edge("b", "c", key=9, capacity=3)
    expected = nx.line_graph(expected_input, create_using=nx.MultiGraph())

    _block_networkx_operators(monkeypatch, "line_graph")
    result = fnx.line_graph(graph, create_using=fnx.MultiGraph())

    assert result.is_multigraph()
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert _edge_records(result) == _edge_records(expected)


def test_power_matches_networkx_without_fallback(monkeypatch):
    graph = fnx.cycle_graph(5)
    expected = nx.power(nx.cycle_graph(5), 2)

    _block_networkx_operators(monkeypatch, "power")
    result = fnx.power(graph, 2)

    assert dict(result.graph) == expected.graph
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert sorted(result.edges(data=True)) == sorted(expected.edges(data=True))


def test_power_validation_matches_networkx_without_fallback(monkeypatch):
    expected_fractional = nx.power(nx.path_graph(4), 1.5)
    expected_errors = []
    for k in (0, -1, "2", None):
        try:
            nx.power(nx.path_graph(4), k)
        except Exception as exc:
            expected_errors.append((k, type(exc).__name__, str(exc)))

    _block_networkx_operators(monkeypatch, "power")

    fractional_result = fnx.power(fnx.path_graph(4), 1.5)
    assert _graph_signature(fractional_result) == _graph_signature(expected_fractional)

    for k, expected_type, expected_message in expected_errors:
        with pytest.raises(Exception) as fnx_exc:
            fnx.power(fnx.path_graph(4), k)
        assert type(fnx_exc.value).__name__ == expected_type
        assert str(fnx_exc.value) == expected_message


def test_power_rejects_unsupported_graph_types_before_k_validation(monkeypatch):
    cases = (
        (fnx.DiGraph, nx.DiGraph, 0),
        (fnx.DiGraph, nx.DiGraph, "2"),
        (fnx.MultiGraph, nx.MultiGraph, 0),
        (fnx.MultiGraph, nx.MultiGraph, 1.5),
        (fnx.MultiDiGraph, nx.MultiDiGraph, -1),
    )

    expected_errors = []
    for fnx_cls, nx_cls, k in cases:
        graph_nx = nx_cls()
        if graph_nx.is_multigraph():
            graph_nx.add_edge("a", "b", key=1)
        else:
            graph_nx.add_edge("a", "b")
        try:
            nx.power(graph_nx, k)
        except Exception as exc:
            expected_errors.append((fnx_cls, k, type(exc).__name__, str(exc)))

    _block_networkx_operators(monkeypatch, "power")

    for fnx_cls, k, expected_type, expected_message in expected_errors:
        graph = fnx_cls()
        if graph.is_multigraph():
            graph.add_edge("a", "b", key=1)
        else:
            graph.add_edge("a", "b")
        with pytest.raises(Exception) as fnx_exc:
            fnx.power(graph, k)
        assert type(fnx_exc.value).__name__ == expected_type
        assert str(fnx_exc.value) == expected_message


def test_stochastic_graph_matches_networkx_copy_and_in_place_without_fallback(monkeypatch):
    graph = fnx.MultiDiGraph()
    graph.graph["name"] = "weighted"
    graph.add_node("z", color="blue")
    graph.add_edge("a", "b", key=1, w=2.0)
    graph.add_edge("a", "c", key=4, w=6.0)
    graph.add_edge("b", "c", key=7)

    expected_input = nx.MultiDiGraph()
    expected_input.graph["name"] = "weighted"
    expected_input.add_node("z", color="blue")
    expected_input.add_edge("a", "b", key=1, w=2.0)
    expected_input.add_edge("a", "c", key=4, w=6.0)
    expected_input.add_edge("b", "c", key=7)
    expected_copy = nx.stochastic_graph(expected_input, copy=True, weight="w")

    inplace_graph = fnx.MultiDiGraph()
    inplace_graph.graph["name"] = "weighted"
    inplace_graph.add_edge("a", "b", key=1, w=2.0)
    inplace_graph.add_edge("a", "c", key=4, w=6.0)
    inplace_graph.add_edge("b", "c", key=7)

    expected_inplace = nx.MultiDiGraph()
    expected_inplace.graph["name"] = "weighted"
    expected_inplace.add_edge("a", "b", key=1, w=2.0)
    expected_inplace.add_edge("a", "c", key=4, w=6.0)
    expected_inplace.add_edge("b", "c", key=7)
    expected_same_object = nx.stochastic_graph(expected_inplace, copy=False, weight="w")

    _block_networkx_operators(monkeypatch, "stochastic_graph")
    copy_result = fnx.stochastic_graph(graph, copy=True, weight="w")
    same_object = fnx.stochastic_graph(inplace_graph, copy=False, weight="w")

    assert copy_result is not graph
    assert dict(copy_result.graph) == expected_copy.graph
    assert sorted(copy_result.nodes(data=True)) == sorted(expected_copy.nodes(data=True))
    assert _edge_records(copy_result) == _edge_records(expected_copy)
    assert same_object is inplace_graph
    assert _edge_records(same_object) == _edge_records(expected_same_object)


def test_stochastic_graph_digraph_native_normalization_without_fallback(monkeypatch):
    graph = fnx.DiGraph()
    graph.add_edge("a", "b", w=2.0)
    graph.add_edge("a", "c", w=6.0)
    graph.add_edge("b", "c")
    graph.add_edge("c", "a", w=True)
    graph.add_node("isolated")

    expected_input = nx.DiGraph()
    expected_input.add_edge("a", "b", w=2.0)
    expected_input.add_edge("a", "c", w=6.0)
    expected_input.add_edge("b", "c")
    expected_input.add_edge("c", "a", w=True)
    expected_input.add_node("isolated")
    expected = nx.stochastic_graph(expected_input, copy=True, weight="w")

    _block_networkx_operators(monkeypatch, "stochastic_graph")
    result = fnx.stochastic_graph(graph, copy=True, weight="w")

    assert result is not graph
    assert _edge_records(result) == _edge_records(expected)
    assert sorted(graph.edges(data=True)) == [
        ("a", "b", {"w": 2.0}),
        ("a", "c", {"w": 6.0}),
        ("b", "c", {}),
        ("c", "a", {"w": True}),
    ]


def test_stochastic_graph_multidigraph_native_normalization_direct():
    graph = fnx.MultiDiGraph()
    graph.add_edge("a", "b", key=1, w=2.0)
    graph.add_edge("a", "b", key=2, w=True)
    graph.add_edge("a", "c", key=4, w=5)
    graph.add_edge("b", "c", key=7)
    graph.add_node("isolated")

    expected = nx.MultiDiGraph()
    expected.add_edge("a", "b", key=1, w=2.0)
    expected.add_edge("a", "b", key=2, w=True)
    expected.add_edge("a", "c", key=4, w=5)
    expected.add_edge("b", "c", key=7)
    expected.add_node("isolated")
    nx.stochastic_graph(expected, copy=False, weight="w")

    assert fnx._fnx.stochastic_graph_normalize_multidigraph_inplace(graph, "w") is True
    assert _edge_records(graph) == _edge_records(expected)


def test_stochastic_graph_multidigraph_native_copy_direct():
    graph = fnx.MultiDiGraph()
    graph.graph["name"] = "weighted"
    graph.add_node("isolated", marker=1)
    graph.add_edge("a", "b", key=1, w=2.0)
    graph.add_edge("a", "b", key=2, w=True)
    graph.add_edge("a", "c", key=4, w=5)
    graph.add_edge("b", "c", key=7)

    expected = nx.MultiDiGraph()
    expected.graph["name"] = "weighted"
    expected.add_node("isolated", marker=1)
    expected.add_edge("a", "b", key=1, w=2.0)
    expected.add_edge("a", "b", key=2, w=True)
    expected.add_edge("a", "c", key=4, w=5)
    expected.add_edge("b", "c", key=7)
    expected = nx.stochastic_graph(expected, copy=True, weight="w")

    result = fnx._fnx.stochastic_graph_copy_multidigraph(graph, "w")

    assert result is not None
    assert result is not graph
    assert dict(result.graph) == expected.graph
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert _edge_records(result) == _edge_records(expected)
    assert _edge_records(graph) == [
        ("a", "b", 1, {"w": 2.0}),
        ("a", "b", 2, {"w": True}),
        ("a", "c", 4, {"w": 5}),
        ("b", "c", 7, {}),
    ]


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize(
    "weights",
    [
        [10**308, 10**308],
        [2**53, 1],
        [1e16, 1.0, 1.0],
        [Fraction(1, 3), Fraction(2, 3)],
        [Decimal("0.1"), Decimal("0.2")],
        [0, 0],
    ],
    ids=["large-integer-total", "integer-low-bit", "compensated-floats", "fractions", "decimals", "zero-total"],
)
def test_stochastic_graph_preserves_weight_arithmetic(graph_type, copy, weights):
    def run(module):
        graph = getattr(module, graph_type)()
        graph.add_nodes_from(range(len(weights) + 2))
        graph.add_weighted_edges_from(
            [(0, target, value) for target, value in enumerate(weights, start=1)],
            weight="cost",
        )
        result = module.stochastic_graph(graph, copy=copy, weight="cost")
        assert (result is graph) is (not copy)
        if copy:
            assert [attrs["cost"] for _, _, attrs in graph.edges(data=True)] == weights
        return (
            list(result),
            [(u, v, type(attrs["cost"]), attrs["cost"]) for u, v, attrs in result.edges(data=True)],
        )

    expected = run(nx)
    assert run(fnx) == expected


@pytest.mark.parametrize("copy", [False, True])
def test_stochastic_graph_preserves_parallel_decimal_degree_sums(copy):
    def run(module):
        graph = module.MultiDiGraph()
        graph.add_edge(0, 1, key="large", cost=Decimal("1"))
        graph.add_edge(0, 2, key="small-a", cost=Decimal("0.0004"))
        graph.add_edge(0, 2, key="small-b", cost=Decimal("0.0004"))
        result = module.stochastic_graph(graph, copy=copy, weight="cost")
        return [
            (u, v, key, type(attrs["cost"]), attrs["cost"])
            for u, v, key, attrs in result.edges(keys=True, data=True)
        ]

    with localcontext() as context:
        context.prec = 4
        expected = run(nx)
        assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
def test_stochastic_graph_preserves_node_link_metadata(graph_type, copy):
    def run(module):
        payload = ["shared"]
        document = {
            "directed": True,
            "multigraph": graph_type == "MultiDiGraph",
            "graph": {"name": "transport", "payload": payload},
            "nodes": [{"id": 0}, {"id": 1}, {"id": 2}, {"id": "isolated"}],
            "edges": [
                {"source": 0, "target": 1, "weight": 2},
                {"source": 0, "target": 2, "weight": 6},
            ],
        }
        graph = module.node_link_graph(document)
        result = module.stochastic_graph(graph, copy=copy)
        assert (result is graph) is (not copy)
        assert result.graph == document["graph"]
        assert result.graph["payload"] is payload
        assert (result.graph is graph.graph) is (not copy)
        return _graph_signature(result)

    expected = run(nx)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
def test_stochastic_graph_preserves_arbitrary_attribute_keys_and_shallow_values(graph_type, copy):
    def run(module):
        graph = getattr(module, graph_type)()
        graph_payload, node_payload, edge_payload = [], [], []
        graph.graph[("graph", "payload")] = graph_payload
        graph.add_nodes_from([(0, {1: node_payload}), (1, {}), (2, {})])
        graph.add_edges_from([
            (0, 1, {("edge", "payload"): edge_payload, "cost": Fraction(1, 3)}),
            (0, 2, {"cost": Fraction(2, 3)}),
        ])
        original_edge = next(iter(graph.edges(data=True)))[-1]
        result = module.stochastic_graph(graph, copy=copy, weight="cost")
        result_edge = next(iter(result.edges(data=True)))[-1]

        assert result.graph[("graph", "payload")] is graph_payload
        assert result.nodes[0][1] is node_payload
        assert result_edge[("edge", "payload")] is edge_payload
        assert (result.graph is graph.graph) is (not copy)
        assert (result.nodes[0] is graph.nodes[0]) is (not copy)
        assert (result_edge is original_edge) is (not copy)
        return _graph_signature(result)

    expected = run(nx)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
def test_stochastic_graph_preserves_partial_progress_on_numeric_error(graph_type, copy):
    def run(module):
        graph = getattr(module, graph_type)()
        graph.add_weighted_edges_from([
            (0, 1, Decimal("1")), (0, 2, Decimal("1")),
            (3, 4, Decimal("1")), (3, 5, Decimal("2")),
        ])
        with pytest.raises(Inexact) as error:
            module.stochastic_graph(graph, copy=copy)
        return (
            type(error.value), error.value.args,
            [(u, v, type(data["weight"]), data["weight"]) for u, v, data in graph.edges(data=True)],
        )

    with localcontext() as context:
        context.prec = 8
        context.traps[Inexact] = True
        expected = run(nx)
        assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize("weight", [7, ("cost", "units"), None])
def test_stochastic_graph_preserves_non_string_weight_selectors(graph_type, copy, weight):
    def run(module):
        graph = getattr(module, graph_type)()
        graph.add_edges_from([(0, 1, {weight: 2}), (0, 2, {weight: 6})])
        result = module.stochastic_graph(graph, copy=copy, weight=weight)
        return [(u, v, type(data[weight]), data[weight]) for u, v, data in result.edges(data=True)]

    expected = run(nx)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [7, ("cost", "units"), None])
def test_directed_out_degree_preserves_non_string_weight_selectors(graph_type, weight):
    def run(module):
        graph = getattr(module, graph_type)()
        graph.add_edges_from([(0, 1, {weight: 2}), (0, 2, {weight: 6})])
        graph.add_node("isolated")
        return list(graph.out_degree(weight=weight))

    expected = run(nx)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize("weights", [(2, 6), (0.5, 1.5)], ids=["integers", "binary-floats"])
def test_stochastic_graph_retains_native_normalization_for_exact_weights(
    monkeypatch, graph_type, copy, weights,
):
    def build(module):
        graph = getattr(module, graph_type)()
        graph.add_edge(0, 1, cost=weights[0])
        graph.add_edge(0, 2, cost=weights[1])
        if graph.is_multigraph():
            graph.add_edge(0, 1, cost=weights[0])
        graph.add_edge(1, 2)
        graph.add_edge(2, 0, cost=True)
        graph.add_node("isolated")
        return graph

    graph = build(fnx)
    expected = nx.stochastic_graph(build(nx), copy=copy, weight="cost")
    calls = []

    def record(name, native):
        def wrapped(*args, **kwargs):
            calls.append(name)
            return native(*args, **kwargs)
        return wrapped

    for name in (
        "stochastic_graph_copy_multidigraph",
        "stochastic_graph_normalize_multidigraph_inplace",
        "stochastic_graph_normalize_digraph_inplace",
    ):
        monkeypatch.setattr(fnx._fnx, name, record(name, getattr(fnx._fnx, name)))
    _block_networkx_operators(monkeypatch, "stochastic_graph")
    result = fnx.stochastic_graph(graph, copy=copy, weight="cost")

    if graph_type == "MultiDiGraph" and copy:
        assert calls == ["stochastic_graph_copy_multidigraph"]
    else:
        assert calls == [f"stochastic_graph_normalize_{graph_type.lower()}_inplace"]
    assert (result is graph) is (not copy)
    assert _graph_signature(result) == _graph_signature(expected)


def _directed_backend_graph(module, graph_type):
    graph = getattr(module, graph_type)()
    graph.graph.update(name="directed workflow", payload=["graph"])
    graph.add_nodes_from([("s", {"payload": ["node"]}), "isolate", "u", "t"])
    graph.add_edge("s", "u", cost=2, payload=["edge"])
    graph.add_edge("s", "t", cost=6)
    graph.add_edge("u", "t", cost=4)
    graph.add_edge("t", "t", cost=1)
    graph.add_edge("u", "s")
    if graph.is_multigraph():
        graph.add_edge("s", "u", key=7, cost=4)
    return graph


def _directed_backend_edge(graph, u="s", v="u"):
    return graph[u][v][0] if graph.is_multigraph() else graph[u][v]


def _directed_backend_state(graph):
    edges = graph.edges(keys=True, data=True) if graph.is_multigraph() else graph.edges(data=True)
    return graph.graph, list(graph.nodes(data=True)), list(edges)


def _warm_directed_backend_cache(graph):
    nx.relabel_nodes(graph, {}, backend="franken_networkx")
    assert graph.__networkx_cache__.get("backends", {}).get("franken_networkx")


def _call_directed_backend_operator(name, graph, route, **kwargs):
    if route == "owned":
        return getattr(fnx, name)(graph, **kwargs)
    if route.startswith("backend"):
        kwargs["backend"] = "franken_networkx"
    return getattr(nx, name)(graph, **kwargs)


@pytest.mark.parametrize("name", ["reverse", "stochastic_graph"])
@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize("route", ["owned", "automatic", "backend", "backend-warm"])
def test_directed_backend_operators_preserve_live_data_and_copy_boundaries(name, graph_type, copy, route):
    module = fnx if route in ("owned", "automatic") else nx
    graph = _directed_backend_graph(module, graph_type)
    oracle = _directed_backend_graph(nx, graph_type)
    if route == "backend-warm":
        _warm_directed_backend_cache(graph)
    for item in (graph, oracle):
        item.graph["late"] = ["graph mutation"]
        item.nodes["s"]["late"] = "node mutation"
        _directed_backend_edge(item).update(cost=10, late="edge mutation")
    options = {"weight": "cost"} if name == "stochastic_graph" else {}
    expected = getattr(nx, name)(oracle, copy=copy, **options)
    actual = _call_directed_backend_operator(name, graph, route, copy=copy, **options)
    assert _directed_backend_state(actual) == _directed_backend_state(expected)

    if copy:
        assert type(actual) is getattr(fnx, graph_type)
        assert actual is not graph
        assert actual.graph is not graph.graph
        assert actual.nodes["s"] is not graph.nodes["s"]
        endpoints = ("u", "s") if name == "reverse" else ("s", "u")
        result_edge = _directed_backend_edge(actual, *endpoints)
        original_edge = _directed_backend_edge(graph)
        assert result_edge is not original_edge
        assert original_edge["cost"] == 10
        for output_value, original_value in (
            (actual.graph["payload"], graph.graph["payload"]),
            (actual.nodes["s"]["payload"], graph.nodes["s"]["payload"]),
            (result_edge["payload"], original_edge["payload"]),
        ):
            assert (output_value is original_value) is (name == "stochastic_graph")
        result_edge["cost"] = 99
        assert original_edge["cost"] == 10
    elif name == "stochastic_graph":
        assert actual is graph
    else:
        assert actual is not graph
        assert actual.graph is graph.graph
        assert actual.nodes["s"] is graph.nodes["s"]
        assert _directed_backend_edge(actual, "u", "s") is _directed_backend_edge(graph)
        graph.add_edge("new", "s", cost=9)
        assert actual.has_edge("s", "new")
        _directed_backend_edge(actual, "u", "s")["visible"] = 17
        assert _directed_backend_edge(graph)["visible"] == 17
        with pytest.raises(nx.NetworkXError):
            actual.add_edge("forbidden", "mutation")


class _DirectedOperatorCache(dict):
    def __init__(self, values):
        super().__init__(values)
        self.clear_calls = 0

    def clear(self):
        self.clear_calls += 1
        super().clear()


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["owned", "automatic", "backend", "backend-warm"])
@pytest.mark.parametrize("empty", [False, True])
def test_directed_operator_cache_clears_once_after_stochastic_success(graph_type, route, empty):
    module = fnx if route in ("owned", "automatic") else nx
    graph = getattr(module, graph_type)() if empty else _directed_backend_graph(module, graph_type)
    if route == "backend-warm":
        _warm_directed_backend_cache(graph)
    cache = _DirectedOperatorCache({**getattr(graph, "__networkx_cache__", {}), "sentinel": True})
    graph.__networkx_cache__ = cache
    result = _call_directed_backend_operator("stochastic_graph", graph, route, copy=False, weight="cost")
    assert result is graph
    assert graph.__networkx_cache__ is cache
    assert cache == {}
    assert cache.clear_calls == 1


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["owned", "automatic", "backend", "backend-warm"])
def test_directed_operator_cache_survives_partial_stochastic_failure(graph_type, route):
    module = fnx if route in ("owned", "automatic") else nx
    graph = getattr(module, graph_type)()
    oracle = getattr(nx, graph_type)()
    edges = [(0, 1, Decimal("1")), (0, 2, Decimal("1")),
             (3, 4, Decimal("1")), (3, 5, Decimal("2"))]
    for item in (graph, oracle):
        item.add_weighted_edges_from(edges)
    if route == "backend-warm":
        _warm_directed_backend_cache(graph)
    cache = _DirectedOperatorCache({**getattr(graph, "__networkx_cache__", {}), "sentinel": True})
    graph.__networkx_cache__ = cache
    with localcontext() as context:
        context.prec = 8
        context.traps[Inexact] = True
        with pytest.raises(Inexact) as expected:
            nx.stochastic_graph(oracle, copy=False)
        with pytest.raises(Inexact) as actual:
            _call_directed_backend_operator("stochastic_graph", graph, route, copy=False)
    assert actual.value.args == expected.value.args
    assert _directed_backend_state(graph) == _directed_backend_state(oracle)
    assert cache["sentinel"] is True
    assert cache.clear_calls == 0


@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize("warm", [False, True])
def test_directed_backend_stochastic_preserves_numeric_provider_exception(copy, warm):
    error = nx.NetworkXNotImplemented("numeric provider failed")

    class Weight(float):
        def __truediv__(self, other):
            raise error

    graph = nx.DiGraph()
    graph.add_edge(0, 1, cost=Weight(2))
    graph.add_edge(0, 2, cost=Weight(6))
    if warm:
        _warm_directed_backend_cache(graph)
    with pytest.raises(nx.NetworkXNotImplemented) as actual:
        nx.stochastic_graph(graph, copy=copy, weight="cost", backend="franken_networkx")
    assert actual.value is error


@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize("route", ["owned", "backend", "backend-warm"])
@pytest.mark.parametrize("raises", [False, True])
def test_directed_backend_reverse_invokes_original_provider(copy, route, raises):
    graph = nx.DiGraph([(0, 1)])
    if route == "backend-warm":
        _warm_directed_backend_cache(graph)
    events = []
    marker = object()
    error = nx.NetworkXNotImplemented("reverse provider failed")

    def provider(*args, **kwargs):
        events.append((args, kwargs))
        if raises:
            raise error
        return marker

    graph.reverse = provider
    if raises:
        with pytest.raises(nx.NetworkXNotImplemented) as actual:
            _call_directed_backend_operator("reverse", graph, route, copy=copy)
        assert actual.value is error
    else:
        assert _call_directed_backend_operator("reverse", graph, route, copy=copy) is marker
    assert events == [((), {"copy": copy})]


@pytest.mark.parametrize("name", ["reverse", "stochastic_graph"])
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", ["owned", "automatic", "backend"])
def test_directed_backend_operators_preserve_undirected_errors(name, graph_type, route):
    module = fnx if route in ("owned", "automatic") else nx
    graph = getattr(module, graph_type)()
    with pytest.raises(Exception) as expected:
        getattr(nx, name)(getattr(nx, graph_type)())
    with pytest.raises(type(expected.value)) as actual:
        _call_directed_backend_operator(name, graph, route)
    assert actual.value.args == expected.value.args


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("entrypoint", ["function", "method", "view"])
def test_directed_backend_reverse_entrypoints_keep_nested_views_frozen(graph_type, entrypoint):
    def reverse(module, graph):
        if entrypoint == "method":
            return graph.reverse(copy=False)
        if entrypoint == "view":
            return module.reverse_view(graph)
        return module.reverse(graph, copy=False)

    graph = _directed_backend_graph(fnx, graph_type)
    oracle = _directed_backend_graph(nx, graph_type)
    first = reverse(fnx, graph)
    expected_first = reverse(nx, oracle)
    second = reverse(fnx, first)
    expected_second = reverse(nx, expected_first)
    assert second is not graph
    assert _directed_backend_state(first) == _directed_backend_state(expected_first)
    assert _directed_backend_state(second) == _directed_backend_state(expected_second)
    assert second.graph is graph.graph
    assert second.nodes["s"] is graph.nodes["s"]
    assert _directed_backend_edge(second) is _directed_backend_edge(graph)
    for view in (first, second):
        assert nx.is_frozen(view)
        with pytest.raises(nx.NetworkXError):
            view.add_edge("forbidden", "mutation")
    graph.add_edge("new", "s", cost=9)
    assert first.has_edge("s", "new")
    assert second.has_edge("new", "s")


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("entrypoint", ["function", "method", "backend"])
def test_directed_backend_reverse_of_view_deep_copies_nested_attributes(graph_type, entrypoint):
    graph = _directed_backend_graph(fnx, graph_type)
    oracle = _directed_backend_graph(nx, graph_type)
    view = graph.reverse(copy=False)
    expected = nx.reverse(oracle.reverse(copy=False), copy=True)
    if entrypoint == "method":
        actual = view.reverse(copy=True)
    elif entrypoint == "backend":
        actual = nx.reverse(view, copy=True, backend="franken_networkx")
    else:
        actual = fnx.reverse(view, copy=True)
    assert type(actual) is getattr(fnx, graph_type)
    assert _directed_backend_state(actual) == _directed_backend_state(expected)
    for output_value, original_value in (
        (actual.graph["payload"], graph.graph["payload"]),
        (actual.nodes["s"]["payload"], graph.nodes["s"]["payload"]),
        (_directed_backend_edge(actual)["payload"], _directed_backend_edge(graph)["payload"]),
    ):
        assert output_value is not original_value
        output_value.append("copy only")
        assert "copy only" not in original_value


def test_directed_backend_reverse_view_does_not_call_reverse_provider():
    graph = fnx.DiGraph([(0, 1)])

    def forbidden(*args, **kwargs):
        raise AssertionError("reverse_view must construct its own view")

    graph.reverse = forbidden
    view = fnx.reverse_view(graph)
    assert list(view.edges()) == [(1, 0)]
    assert nx.is_frozen(view)


def test_disjoint_union_matches_networkx_for_multigraphs():
    left = fnx.MultiGraph()
    left.graph["side"] = "left"
    left.add_node("a", color="red")
    left.add_edge("a", "b", key=7, weight=2)

    right = fnx.MultiGraph()
    right.graph["side"] = "right"
    right.add_node("x", size=3)
    right.add_edge("x", "y", key=11, weight=5)

    result = fnx.disjoint_union(left, right)

    expected_left = nx.MultiGraph()
    expected_left.graph["side"] = "left"
    expected_left.add_node("a", color="red")
    expected_left.add_edge("a", "b", key=7, weight=2)
    expected_right = nx.MultiGraph()
    expected_right.graph["side"] = "right"
    expected_right.add_node("x", size=3)
    expected_right.add_edge("x", "y", key=11, weight=5)
    expected = nx.disjoint_union(expected_left, expected_right)

    assert dict(result.graph) == expected.graph
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert _edge_records(result) == _edge_records(expected)


def test_disjoint_union_all_matches_networkx_and_rejects_mixed_types():
    graphs = [fnx.path_graph(3), fnx.path_graph(2), fnx.empty_graph(1)]
    expected_graphs = [nx.path_graph(3), nx.path_graph(2), nx.empty_graph(1)]

    result = fnx.disjoint_union_all(graphs)
    expected = nx.disjoint_union_all(expected_graphs)

    assert dict(result.graph) == expected.graph
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert sorted(result.edges(data=True)) == sorted(expected.edges(data=True))

    with pytest.raises(fnx.NetworkXError, match="All graphs must be directed or undirected."):
        fnx.disjoint_union_all([fnx.Graph(), fnx.DiGraph()])


@pytest.mark.parametrize(
    ("fnx_cls", "nx_cls"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_graph_operator_batches_match_networkx_without_fallback(monkeypatch, fnx_cls, nx_cls):
    left, right, left_nx, right_nx = _operator_graph_pair(fnx_cls, nx_cls)
    expected = {
        "compose_all": nx.compose_all([left_nx, right_nx]),
        "union_all": nx.union_all([left_nx, right_nx], rename=("L-", "R-")),
        "intersection_all": nx.intersection_all([left_nx, right_nx]),
        "disjoint_union": nx.disjoint_union(left_nx, right_nx),
        "disjoint_union_all": nx.disjoint_union_all([left_nx, right_nx]),
    }
    expected_signatures = {name: _graph_signature(graph) for name, graph in expected.items()}

    _block_networkx_operators(
        monkeypatch,
        "compose_all",
        "union_all",
        "intersection_all",
        "disjoint_union",
        "disjoint_union_all",
    )

    actual = {
        "compose_all": fnx.compose_all([left, right]),
        "union_all": fnx.union_all([left, right], rename=("L-", "R-")),
        "intersection_all": fnx.intersection_all([left, right]),
        "disjoint_union": fnx.disjoint_union(left, right),
        "disjoint_union_all": fnx.disjoint_union_all([left, right]),
    }

    assert {name: _graph_signature(graph) for name, graph in actual.items()} == expected_signatures


def test_union_all_rename_iterables_match_networkx_without_fallback(monkeypatch):
    def build_graphs(lib):
        left = lib.Graph()
        left.graph["label"] = "left"
        left.add_node("a", color="red")
        left.add_node("b")
        left.add_edge("a", "b", weight=1)

        right = lib.Graph()
        right.graph["label"] = "right"
        right.add_node("a", color="blue")
        right.add_node("b")
        right.add_edge("a", "b", weight=2)
        return [left, right]

    rename_factories = (
        lambda: ("L-",),
        lambda: iter(["L-"]),
        lambda: (f"{index}-" for index in itertools.count()),
    )

    expected = []
    for make_rename in rename_factories:
        expected.append(
            _graph_signature(nx.union_all(build_graphs(nx), rename=make_rename()))
        )

    _block_networkx_operators(monkeypatch, "union_all")

    actual = []
    for make_rename in rename_factories:
        actual.append(
            _graph_signature(fnx.union_all(build_graphs(fnx), rename=make_rename()))
        )

    assert actual == expected


def _ordered_union_signature(graph):
    edges = (
        [(u, v, key, dict(data)) for u, v, key, data in graph.edges(keys=True, data=True)]
        if graph.is_multigraph()
        else [(u, v, dict(data)) for u, v, data in graph.edges(data=True)]
    )
    return (
        dict(graph.graph),
        [(node, dict(data)) for node, data in graph.nodes(data=True)],
        edges,
        [(node, list(graph[node])) for node in graph],
    )


def _renamed_union(lib, operator_name, graphs, rename):
    if operator_name == "union":
        return lib.union(*graphs, rename=rename)
    return lib.union_all(graphs, rename=rename)


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("operator_name", ["union", "union_all"])
def test_renamed_union_preserves_attribute_keys_and_shallow_copies(
    monkeypatch, graph_name, operator_name
):
    def build(lib):
        graphs = []
        for side in ("left", "right"):
            graph = getattr(lib, graph_name)()
            graph.graph.update(side=side, shared=[side])
            graph.add_nodes_from(
                [("a", {None: side, ("feature", 0): [side], 7: "integer-key"}), "b"]
            )
            attrs = {None: [side], ("edge", 0): side, "key": "attribute-value"}
            edge = ("a", "b", "route", attrs) if graph.is_multigraph() else ("a", "b", attrs)
            graph.add_edges_from([edge])
            graphs.append(graph)
        return graphs

    expected = _renamed_union(nx, operator_name, build(nx), ("L-", "R-"))
    graphs = build(fnx)
    original = [_ordered_union_signature(graph) for graph in graphs]
    _block_networkx_operators(monkeypatch, "union", "union_all", "relabel_nodes")

    result = _renamed_union(fnx, operator_name, graphs, ("L-", "R-"))

    assert _ordered_union_signature(result) == _ordered_union_signature(expected)
    assert [_ordered_union_signature(graph) for graph in graphs] == original
    assert result.graph is not graphs[1].graph
    assert result.graph["shared"] is graphs[1].graph["shared"]
    for graph, prefix in zip(graphs, ("L-", "R-")):
        node_data = result.nodes[f"{prefix}a"]
        assert node_data is not graph.nodes["a"]
        assert node_data[("feature", 0)] is graph.nodes["a"][("feature", 0)]
        edge_data = result.get_edge_data(f"{prefix}a", f"{prefix}b")
        original_edge_data = graph.get_edge_data("a", "b")
        if graph.is_multigraph():
            edge_data = edge_data["route"]
            original_edge_data = original_edge_data["route"]
        assert edge_data is not original_edge_data
        assert edge_data[None] is original_edge_data[None]
        node_data["result-only"] = True
        edge_data["result-only"] = True
        assert "result-only" not in graph.nodes["a"]
        assert "result-only" not in original_edge_data
    result.graph["result-only"] = True
    assert "result-only" not in graphs[1].graph


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("operator_name", ["union", "union_all"])
@pytest.mark.parametrize("last_node_empty", [False, True])
def test_renamed_union_merges_labels_within_each_input(
    monkeypatch, graph_name, operator_name, last_node_empty
):
    def build(lib):
        left = getattr(lib, graph_name)()
        left.graph["side"] = "left"
        last_attrs = {} if last_node_empty else {"value": "last"}
        left.add_nodes_from(
            [(1, {"value": "first", "first-only": True}), (2, {}), ("1", last_attrs)]
        )
        records = [
            (1, 2, "route", {"origin": "integer", "first-edge": True}),
            ("1", 2, "route", {"origin": "string", "last-edge": True}),
            (1, "1", "loop", {"origin": "between"}),
            ("1", "1", "loop", {"origin": "existing-loop"}),
            (2, "1", 1, {"origin": "reverse"}),
        ]
        left.add_edges_from(
            records if left.is_multigraph() else [(u, v, data) for u, v, _, data in records]
        )
        right = getattr(lib, graph_name)()
        right.graph["side"] = "right"
        right.add_node("1", marker="separate-input")
        return [left, right]

    expected = _renamed_union(nx, operator_name, build(nx), ("L-", "R-"))
    graphs = build(fnx)
    original = [_ordered_union_signature(graph) for graph in graphs]
    _block_networkx_operators(monkeypatch, "union", "union_all", "relabel_nodes")

    result = _renamed_union(fnx, operator_name, graphs, ("L-", "R-"))

    assert _ordered_union_signature(result) == _ordered_union_signature(expected)
    assert list(result) == ["L-1", "L-2", "R-1"]
    assert dict(result.nodes["L-1"]) == ({} if last_node_empty else {"value": "last"})
    assert [_ordered_union_signature(graph) for graph in graphs] == original
    if result.is_multigraph():
        assert result.number_of_edges() == 5
        assert {data["origin"] for _, _, data in result.edges(data=True)} == {
            "integer", "string", "between", "existing-loop", "reverse"
        }


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("rename_kind", ["short", "infinite", "bounded"])
def test_renamed_union_consumes_graph_and_prefix_iterators(
    monkeypatch, graph_name, rename_kind
):
    def run(lib):
        left = getattr(lib, graph_name)()
        left.add_edge(1, "1", weight=2)
        right = getattr(lib, graph_name)()
        right.add_edge(2, "2", weight=3)
        graphs = (graph for graph in (left, right))
        prefixes = {
            "short": lambda: iter(["L-"]),
            "infinite": lambda: (f"{index}-" for index in itertools.count()),
            "bounded": lambda: iter(["L-", "R-", "unused"]),
        }[rename_kind]()
        result = lib.union_all(graphs, rename=prefixes)
        return _ordered_union_signature(result), list(graphs), next(prefixes, "exhausted")

    expected = run(nx)
    _block_networkx_operators(monkeypatch, "union_all", "relabel_nodes")
    assert run(fnx) == expected


@pytest.mark.parametrize("operator_name", ["union", "union_all"])
@pytest.mark.parametrize(
    ("left_name", "right_name"),
    [
        ("Graph", "Graph"),
        ("DiGraph", "DiGraph"),
        ("MultiGraph", "MultiGraph"),
        ("MultiDiGraph", "MultiDiGraph"),
        ("Graph", "DiGraph"),
        ("Graph", "MultiGraph"),
        ("MultiGraph", "DiGraph"),
        ("DiGraph", "MultiDiGraph"),
    ],
)
def test_renamed_union_rejects_cross_input_collisions_and_mixed_types(
    monkeypatch, operator_name, left_name, right_name
):
    def build(lib):
        left = getattr(lib, left_name)()
        left.add_edge(1, "1", weight=2)
        right = getattr(lib, right_name)()
        right.add_node(1)
        return [left, right]

    with pytest.raises(Exception) as expected:
        _renamed_union(nx, operator_name, build(nx), ("same-", "same-"))
    graphs = build(fnx)
    original = [_ordered_union_signature(graph) for graph in graphs]
    _block_networkx_operators(monkeypatch, "union", "union_all", "relabel_nodes")

    with pytest.raises(Exception) as actual:
        _renamed_union(fnx, operator_name, graphs, ("same-", "same-"))

    assert type(actual.value).__name__ == type(expected.value).__name__
    assert str(actual.value) == str(expected.value)
    assert [_ordered_union_signature(graph) for graph in graphs] == original


def test_graph_operator_empty_errors_without_fallback(monkeypatch):
    _block_networkx_operators(
        monkeypatch,
        "compose_all",
        "union_all",
        "intersection_all",
        "disjoint_union_all",
    )

    for operator in (fnx.compose_all, fnx.union_all, fnx.intersection_all, fnx.disjoint_union_all):
        with pytest.raises(ValueError):
            operator([])


@pytest.mark.parametrize("operator_name", ["compose_all", "union_all"])
def test_graph_operator_batch_validation_matches_networkx_without_fallback(
    monkeypatch, operator_name
):
    cases = (
        ((fnx.Graph, fnx.DiGraph), (nx.Graph, nx.DiGraph)),
        ((fnx.Graph, fnx.MultiGraph), (nx.Graph, nx.MultiGraph)),
        ((fnx.MultiGraph, fnx.DiGraph), (nx.MultiGraph, nx.DiGraph)),
        ((fnx.DiGraph, fnx.MultiDiGraph), (nx.DiGraph, nx.MultiDiGraph)),
    )

    expected_errors = []
    operator_nx = getattr(nx, operator_name)
    for (fnx_left_cls, fnx_right_cls), (nx_left_cls, nx_right_cls) in cases:
        left_nx = nx_left_cls()
        right_nx = nx_right_cls()
        if left_nx.is_multigraph():
            left_nx.add_edge("a", "b", key=1)
        else:
            left_nx.add_edge("a", "b")
        if right_nx.is_multigraph():
            right_nx.add_edge("c", "d", key=1)
        else:
            right_nx.add_edge("c", "d")
        try:
            if operator_name == "union_all":
                operator_nx([left_nx, right_nx], rename=("L-", "R-"))
            else:
                operator_nx([left_nx, right_nx])
        except Exception as exc:
            expected_errors.append(((fnx_left_cls, fnx_right_cls), type(exc).__name__, str(exc)))

    _block_networkx_operators(monkeypatch, operator_name)

    operator_fnx = getattr(fnx, operator_name)
    for (fnx_left_cls, fnx_right_cls), expected_type, expected_message in expected_errors:
        left = fnx_left_cls()
        right = fnx_right_cls()
        if left.is_multigraph():
            left.add_edge("a", "b", key=1)
        else:
            left.add_edge("a", "b")
        if right.is_multigraph():
            right.add_edge("c", "d", key=1)
        else:
            right.add_edge("c", "d")

        with pytest.raises(Exception) as fnx_exc:
            if operator_name == "union_all":
                operator_fnx([left, right], rename=("L-", "R-"))
            else:
                operator_fnx([left, right])

        assert type(fnx_exc.value).__name__ == expected_type
        assert str(fnx_exc.value) == expected_message


def test_make_max_clique_graph_create_using_matches_networkx_without_fallback(monkeypatch):
    graph = fnx.Graph()
    graph.add_edges_from([(0, 1), (1, 2), (2, 0), (2, 3)])

    expected_input = nx.Graph()
    expected_input.add_edges_from([(0, 1), (1, 2), (2, 0), (2, 3)])
    expected = nx.make_max_clique_graph(expected_input, create_using=nx.MultiGraph())

    _block_networkx_operators(monkeypatch, "make_max_clique_graph")
    result = fnx.make_max_clique_graph(graph, create_using=fnx.MultiGraph())

    assert result.is_multigraph()
    assert sorted(result.nodes(data=True)) == sorted(expected.nodes(data=True))
    assert _edge_records(result) == _edge_records(expected)


@pytest.mark.parametrize("cls", ["Graph", "DiGraph"])
@pytest.mark.parametrize("label", ["int", "str"])
def test_line_graph_node_and_edge_order_match_networkx(cls, label):
    # br-r37-c1-bmeog: list(L) and list(L.edges()) are part of line_graph's
    # output. nx's undirected L takes each degree-1 edge-node as it walks G, then
    # add_edges_from over a set built in a fixed order; fnx's native kernel gave
    # the same set in another order (the old parity tests sorted their edges).
    import random

    import networkx as nx

    for seed in range(30):
        rng = random.Random(seed)
        n = rng.randint(3, 12)
        mk = (lambda i: f"v{i}") if label == "str" else (lambda i: i)
        edges = [(mk(rng.randrange(n)), mk(rng.randrange(n))) for _ in range(rng.randint(n, 3 * n))]
        g, h = getattr(fnx, cls)(edges), getattr(nx, cls)(edges)
        g.add_nodes_from([mk(n)])
        h.add_nodes_from([mk(n)])
        got, expected = fnx.line_graph(g), nx.line_graph(h)
        assert list(got) == list(expected), seed
        assert list(got.edges()) == list(expected.edges()), seed


def _native_line_graph_twins(cls, label, shape):
    nodes = [i if label == "int" else f"node-{i}" if label == "str" else ("node", i)
             for i in range(7)]
    edges = {
        "empty": [],
        "fork": [(0, 1), (0, 2), (1, 3), (2, 4)],
        "row_order": [(4, 2), (1, 2), (2, 3), (0, 2), (3, 4), (0, 1)],
        "loops": [(3, 3), (0, 1), (1, 1), (1, 3), (3, 4)],
        "isolated_edges": [(5, 6), (1, 2), (2, 3), (0, 4)],
        "churn": [(0, 1), (1, 3), (0, 2), (2, 4), (4, 3)],
    }[shape]
    graphs = [getattr(module, cls)() for module in (fnx, nx)]
    for graph in graphs:
        graph.add_nodes_from(nodes)
        graph.add_edges_from((nodes[u], nodes[v], {"weight": 3}) for u, v in edges)
        graph.graph["not_propagated"] = 1
        graph.nodes[nodes[0]]["not_propagated"] = 2
        if shape == "churn":
            graph.remove_node(nodes[1])
            graph.add_edge(nodes[1], nodes[4])
            graph.remove_edge(nodes[0], nodes[2])
            graph.add_edge(nodes[0], nodes[2])
    return graphs


def _ordered_line_graph_contract(graph):
    return (
        type(graph).__name__, dict(graph.graph),
        [(node, tuple(type(value) for value in node), dict(data))
         for node, data in graph.nodes(data=True)],
        [(left, right, dict(data)) for left, right, data in graph.edges(data=True)],
        [(node, list(graph[node])) for node in graph],
        [(node, list(graph.pred[node])) for node in graph] if graph.is_directed() else [],
    )


@pytest.mark.parametrize("cls", ["Graph", "DiGraph"])
@pytest.mark.parametrize("label", ["int", "str", "tuple"])
@pytest.mark.parametrize("shape", ["empty", "fork", "row_order", "loops", "isolated_edges", "churn"])
def test_native_line_graph_kernel_exact_order(cls, label, shape):
    graph, oracle = _native_line_graph_twins(cls, label, shape)
    before = (list(graph), list(graph.edges(data=True)), dict(graph.graph))
    result = fnx._fnx.line_graph_fast(graph)
    assert result is not None
    assert _ordered_line_graph_contract(result) == _ordered_line_graph_contract(nx.line_graph(oracle))
    assert (list(graph), list(graph.edges(data=True)), dict(graph.graph)) == before


@pytest.mark.parametrize("cls", ["Graph", "DiGraph"])
@pytest.mark.parametrize("label", ["int", "str", "tuple"])
@pytest.mark.parametrize("shape", ["empty", "fork", "row_order", "loops", "isolated_edges", "churn"])
def test_native_line_graph_public_consumes_real_kernel(cls, label, shape, monkeypatch):
    graph, oracle = _native_line_graph_twins(cls, label, shape)
    calls = []
    raw = fnx._fnx.line_graph_fast

    def observed_raw(value):
        result = raw(value)
        calls.append((value, result))
        return result

    monkeypatch.setattr(fnx._fnx, "line_graph_fast", observed_raw)
    result = fnx.line_graph(graph)
    assert _ordered_line_graph_contract(result) == _ordered_line_graph_contract(nx.line_graph(oracle))
    assert len(calls) == 1
    assert calls[0][0] is graph
    assert result is calls[0][1], "Eligible public line_graph must return the real native result"


@pytest.mark.parametrize("cls", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("case", ["private", "view", "create_using", "alias"])
def test_native_line_graph_unsupported_inputs_keep_python_route(cls, case, monkeypatch):
    graphs = [getattr(module, cls)() for module in (fnx, nx)]
    for graph in graphs:
        graph.add_nodes_from(range(4))
        if case == "alias":
            graph.add_edges_from([(0.0, 2.0), (2.0, 3.0)])
        else:
            graph.add_edges_from([(0, 1), (1, 3)])
        if case == "private":
            attrs = {0: {}} if graph.is_multigraph() else {}
            rows = {0: {2: attrs}, 1: {}, 2: {3: attrs}, 3: {}}
            if graph.is_directed():
                graph._succ = rows
                graph._pred = {0: {}, 1: {}, 2: {0: attrs}, 3: {2: attrs}}
            else:
                rows[2][0] = attrs
                rows[3][2] = attrs
            graph._adj = rows
    if case == "view":
        graphs = [graph.subgraph([0, 1, 3]) for graph in graphs]
    kwargs = [{}, {}]
    if case == "create_using":
        kwargs = [{"create_using": module.Graph([(7, 8)])} for module in (fnx, nx)]
    calls = []
    raw = fnx._fnx.line_graph_fast

    def observed_raw(value):
        result = raw(value)
        calls.append((value, result))
        return result

    monkeypatch.setattr(fnx._fnx, "line_graph_fast", observed_raw)
    result = fnx.line_graph(graphs[0], **kwargs[0])
    expected = nx.line_graph(graphs[1], **kwargs[1])
    assert _ordered_line_graph_contract(result) == _ordered_line_graph_contract(expected)
    if case == "alias" and cls in ("Graph", "DiGraph"):
        assert calls == [(graphs[0], None)], "Display-key overrides must decline native construction"
    else:
        assert calls == []


@pytest.mark.parametrize("cls", ["Graph", "DiGraph"])
@pytest.mark.parametrize("source_mode", ["strict", "hardened"])
@pytest.mark.parametrize("active_mode", ["strict", "hardened"])
def test_native_line_graph_uses_fresh_active_mode(cls, source_mode, active_mode):
    previous = fnx.get_compatibility_mode()
    try:
        fnx.set_compatibility_mode(source_mode)
        graph = getattr(fnx, cls)([(0, 1), (1, 2)])
        assert graph.compatibility_mode == source_mode
        fnx.set_compatibility_mode(active_mode)
        result = fnx.line_graph(graph)
        assert result.compatibility_mode == getattr(fnx, cls)().compatibility_mode
        assert result.compatibility_mode == active_mode
        assert _ordered_line_graph_contract(result) == _ordered_line_graph_contract(
            nx.line_graph(getattr(nx, cls)([(0, 1), (1, 2)]))
        )
    finally:
        fnx.set_compatibility_mode(previous)


@pytest.mark.parametrize("cls", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("first,alias", [
    (("v", 0), ("v", 0.0)),
    (((True, 2), "v"), ((1.0, 2.0), "v")),
    (((-(2**63),), "v"), ((-float(2**63),), "v")),
    (((0, (2, 3)),), ((0.0, (2.0, 3.0)),)),
    (("v", 2**53), ("v", float(2**53))),
    (("v", 2**64), ("v", float(2**64))),
    (("v", 1.5), ("v", 1.5)),
])
def test_native_line_graph_tuple_alias_prerequisite(cls, first, alias):
    assert first == alias and hash(first) == hash(alias)
    graphs = [getattr(module, cls)() for module in (fnx, nx)]
    target, later = ("target", 4), ("later", 5)
    for graph in graphs:
        graph.add_edge(first, target, weight=7)
    # Query the equal alternate spelling COLD, before any row has been cached.
    assert list(graphs[0][alias]) == list(graphs[1][alias])
    assert graphs[0].get_edge_data(alias, target) == graphs[1].get_edge_data(alias, target)
    for graph in graphs:
        graph.add_node(alias)
        graph.add_edge(alias, later, weight=9)
    assert list(graphs[0]) == list(graphs[1])
    assert len(graphs[0]) == len(graphs[1]) == 3
    assert list(graphs[0][first]) == list(graphs[1][first])
    assert list(graphs[0][alias]) == list(graphs[1][alias])


@pytest.mark.parametrize("cls", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_native_line_graph_tuple_boundary_does_not_round_large_int(cls):
    first, rounded = ("v", 2**63 - 1), ("v", float(2**63 - 1))
    assert first != rounded
    graphs = [getattr(module, cls)() for module in (fnx, nx)]
    for graph in graphs:
        graph.add_nodes_from([first, rounded])
        graph.add_edge(first, ("target", 4))
    assert list(graphs[0]) == list(graphs[1])
    assert len(graphs[0]) == len(graphs[1]) == 3
    assert list(graphs[0][rounded]) == list(graphs[1][rounded]) == []


@pytest.mark.parametrize("cls", ["MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("first,alias", [
    (("key", 0), ("key", 0.0)),
    (((True, 2),), ((1.0, 2.0),)),
    (("key", 2**64), ("key", float(2**64))),
])
def test_native_line_graph_tuple_alias_edge_keys(cls, first, alias):
    graphs = [getattr(module, cls)() for module in (fnx, nx)]
    for graph in graphs:
        graph.add_edge("a", "b", key=first, weight=7)
        graph.add_edge("a", "b", key=alias, weight=9)
    assert graphs[0].number_of_edges() == graphs[1].number_of_edges() == 1
    assert graphs[0].get_edge_data("a", "b", alias) == graphs[1].get_edge_data("a", "b", alias)
    assert list(graphs[0].edges(keys=True, data=True)) == list(graphs[1].edges(keys=True, data=True))


@pytest.mark.parametrize("nested", [False, True])
def test_native_line_graph_tuple_mirror_preserves_unchanged_repr_on_power(nested):
    class DisplayTuple(tuple):
        def __repr__(self):
            return "<display-tuple>"

    key = DisplayTuple((1.5,))
    if nested:
        key = (key,)
    graphs = [module.Graph([(key, "target")]) for module in (fnx, nx)]
    expected = nx.power(graphs[1], 1)
    raw = fnx._fnx.power_rust(graphs[0], 1)
    assert list(raw) == list(expected)
    assert list(raw.edges()) == list(expected.edges())
    assert list(raw)[0] is key
    result = fnx.power(graphs[0], 1)
    assert list(result) == list(expected)
    assert list(result.edges()) == list(expected.edges())
    assert list(result)[0] is key


def test_native_line_graph_shared_power_keeps_canonical_looking_labels_distinct():
    nodes = [0, "0", "str:1:0", "target"]
    graphs = [module.Graph() for module in (fnx, nx)]
    for graph in graphs:
        graph.add_nodes_from(nodes)
        graph.add_edges_from(zip(nodes, nodes[1:]))
    expected = nx.power(graphs[1], 1)
    raw = fnx._fnx.power_rust(graphs[0], 1)
    assert [(node, type(node)) for node in raw] == [(node, type(node)) for node in expected]
    assert list(raw.edges()) == list(expected.edges())
    result = fnx.power(graphs[0], 1)
    assert [(node, type(node)) for node in result] == [(node, type(node)) for node in expected]
    assert list(result.edges()) == list(expected.edges())


class _ObservedOperatorNodes:
    """A live node provider that changes another graph when it is read."""

    def __init__(self, nodes, on_read):
        self._nodes = nodes
        self._on_read = on_read

    def __iter__(self):
        return iter(self._nodes)

    def __len__(self):
        return len(self._nodes)

    def __getitem__(self, node):
        return self._nodes[node]

    def __getattr__(self, name):
        return getattr(self._nodes, name)

    def __call__(self, *args, **kwargs):
        self._on_read()
        return self._nodes(*args, **kwargs)


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("operator_name", ["compose_all", "union_all"])
def test_all_operators_copy_attributes_before_reading_the_next_graph(
    graph_name, operator_name
):
    def inputs():
        left = getattr(nx, graph_name)()
        left.add_node(0, value="original")
        left.add_edge(0, 1, weight=2)
        right = getattr(nx, graph_name)()
        right.add_node(2)

        def change_left():
            left.nodes[0]["value"] = "later"
            if left.is_multigraph():
                left[0][1][0]["weight"] = 99
            else:
                left[0][1]["weight"] = 99

        right.nodes = _ObservedOperatorNodes(right.nodes, change_left)
        return [left, right]

    expected = getattr(nx, operator_name)(inputs())
    result = getattr(fnx, operator_name)(inputs())
    assert _ordered_union_signature(result) == _ordered_union_signature(expected)
    assert result.nodes[0]["value"] == "original"
    edge = result[0][1][0] if result.is_multigraph() else result[0][1]
    assert edge["weight"] == 2


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("prefix", [None, "left-"])
def test_union_all_reads_prefixes_between_graph_copies(graph_name, prefix):
    def run(module):
        left = getattr(nx, graph_name)()
        left.add_node(0, value="original")
        right = getattr(nx, graph_name)()
        right.add_node(1)

        def prefixes():
            yield prefix
            left.nodes[0]["value"] = "later"
            yield None
            raise AssertionError("unused prefixes must not be consumed")

        return module.union_all([left, right], rename=prefixes())

    expected = run(nx)
    result = run(fnx)
    assert _ordered_union_signature(result) == _ordered_union_signature(expected)
    first = 0 if prefix is None else f"{prefix}0"
    assert result.nodes[first]["value"] == "original"


@pytest.mark.parametrize(
    "operator_name", ["compose_all", "union_all", "intersection_all", "disjoint_union_all"]
)
def test_all_operators_normalize_the_public_graph_iterable_first(operator_name):
    # NetworkX 3.6.1's public dispatcher materializes [graphs] before invoking
    # any operator. Keep that observable boundary, even for the set-only one.
    def inputs():
        left = nx.Graph([(0, 1)])
        left.nodes[0]["value"] = "original"
        yield left
        left.remove_edge(0, 1)
        left.add_edge(0, 2)
        left.nodes[0]["value"] = "later"
        yield nx.Graph([(0, 2)] if operator_name != "union_all" else [(3, 4)])

    expected = getattr(nx, operator_name)(inputs())
    result = getattr(fnx, operator_name)(inputs())
    assert _ordered_union_signature(result) == _ordered_union_signature(expected)


@pytest.mark.parametrize("operator_name", ["compose_all", "union_all", "disjoint_union_all"])
def test_all_operator_type_errors_follow_earlier_graph_reads(operator_name):
    def run(module):
        calls = []
        left = nx.Graph([(0, 1)])
        right = nx.DiGraph([(2, 3)])

        def observe_first_read():
            if not calls:
                calls.append("left-nodes")

        left.nodes = _ObservedOperatorNodes(left.nodes, observe_first_read)
        with pytest.raises(nx.NetworkXError) as error:
            getattr(module, operator_name)([left, right])
        return type(error.value).__name__, str(error.value), calls

    expected = run(nx)
    assert expected[2]
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize(
    "operator_name", ["compose_all", "union_all", "intersection_all", "disjoint_union_all"]
)
def test_all_operators_preserve_live_view_inputs_and_shallow_attributes(
    graph_name, operator_name
):
    def inputs(module):
        graph = getattr(module, graph_name)()
        graph.graph["shared"] = ["graph"]
        graph.add_nodes_from([(0, {None: ["node"]}), 1, 2])
        graph.add_edges_from([(0, 1, {7: ["edge"]}), (1, 2)])
        return graph, graph.subgraph([0, 1])

    parent, view = inputs(fnx)
    _, reference = inputs(nx)
    expected = getattr(nx, operator_name)([reference])
    result = getattr(fnx, operator_name)([view])
    assert type(result) is getattr(fnx, graph_name)
    assert _ordered_union_signature(result) == _ordered_union_signature(expected)
    assert list(parent) == [0, 1, 2]
    if operator_name == "intersection_all":
        assert dict(result.graph) == {}
        assert all(not attrs for _, attrs in result.nodes(data=True))
        return
    assert result.graph is not parent.graph
    assert result.graph["shared"] is parent.graph["shared"]
    assert result.nodes[0] is not parent.nodes[0]
    assert result.nodes[0][None] is parent.nodes[0][None]
    result_attrs = result[0][1][0] if result.is_multigraph() else result[0][1]
    parent_attrs = parent[0][1][0] if parent.is_multigraph() else parent[0][1]
    assert result_attrs is not parent_attrs
    assert result_attrs[7] is parent_attrs[7]


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_disjoint_union_honors_assigned_node_providers(graph_name):
    def inputs(module):
        left = getattr(module, graph_name)([("left-a", "left-b")])
        right = getattr(module, graph_name)([("right-a", "right-b")])
        right.nodes["right-a"]["value"] = "unread"

        def on_read():
            right.nodes["right-a"]["value"] = "read"

        left.nodes = _ObservedOperatorNodes(left.nodes, on_read)
        return left, right

    expected = nx.disjoint_union(*inputs(nx))
    result = fnx.disjoint_union(*inputs(fnx))
    assert _ordered_union_signature(result) == _ordered_union_signature(expected)
    assert result.nodes[2]["value"] == "read"
