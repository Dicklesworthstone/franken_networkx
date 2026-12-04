"""Parity coverage for Multi* keyed edge view set algebra.

Bead franken_networkx-y14y: G.edges(keys=True) on MultiGraph /
MultiDiGraph must support set operators (&, |, -, ^) matching upstream
NetworkX, not raise TypeError about list-vs-set operand types.
"""

import operator
from collections.abc import Mapping, Set

import networkx as nx
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_keyed_edges_support_set_algebra(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edge("a", "b", key="k1")
    fg.add_edge("b", "c", key="k2")
    ng = nx_ctor()
    ng.add_edge("a", "b", key="k1")
    ng.add_edge("b", "c", key="k2")

    other = {("a", "b", "k1"), ("z", "z", "z")}

    assert fg.edges(keys=True) & other == ng.edges(keys=True) & other
    assert fg.edges(keys=True) | other == ng.edges(keys=True) | other
    assert fg.edges(keys=True) - other == ng.edges(keys=True) - other
    assert fg.edges(keys=True) ^ other == ng.edges(keys=True) ^ other

    # Reflected
    assert other & fg.edges(keys=True) == other & ng.edges(keys=True)
    assert other | fg.edges(keys=True) == other | ng.edges(keys=True)


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_node_view_reflected_set_algebra_matches_networkx(fnx_ctor, nx_ctor):
    """networkx's NodeView is a collections.abc.Set, so a plain set on the LEFT
    works too; the native NodeView had only the forward operators until
    2026-09-03. Every result is compared against networkx on the same graph.
    """
    fg, ng = fnx_ctor(), nx_ctor()
    for g in (fg, ng):
        g.add_edges_from([("a", "b"), ("b", "c")])
    other = {"a", "z"}
    assert other & fg.nodes == other & ng.nodes == {"a"}
    assert other | fg.nodes == other | ng.nodes == {"a", "b", "c", "z"}
    assert other - fg.nodes == other - ng.nodes == {"z"}
    assert other ^ fg.nodes == other ^ ng.nodes == {"b", "c", "z"}
    # The forward direction must keep giving the same answers.
    assert fg.nodes - other == ng.nodes - other == {"b", "c"}


@pytest.mark.parametrize(
    "fnx_ctor",
    [fnx.MultiGraph, fnx.MultiDiGraph],
)
def test_keyed_edges_still_behave_as_list(fnx_ctor):
    """The returned object supports both list operations AND set algebra —
    existing callers iterating as a list must keep working.
    """
    fg = fnx_ctor()
    fg.add_edge("a", "b", key="k1")
    fg.add_edge("b", "c", key="k2")
    # Iterable and sized like a list. Integer indexing is NOT part of the
    # contract: networkx's keyed edge view unpacks the subscript as (u, v, k) and
    # raises TypeError on `edges[0]`, and fnx mirrors that.
    edges = fg.edges(keys=True)
    assert len(edges) == 2
    assert next(iter(edges)) in [("a", "b", "k1"), ("b", "c", "k2")]
    with pytest.raises(TypeError):
        edges[0]
    # list(...) roundtrip works.
    assert list(edges) == list(edges)


def _directional_keyed_graph(module, subclass=False):
    graph_type = module.MultiDiGraph
    if subclass:
        class GraphSubclass(graph_type):
            pass

        graph_type = GraphSubclass
    graph = graph_type()
    graph.add_edge(0, 1, key=0, color="blue")
    graph.add_edge(0, 1, key="parallel", color="green")
    graph.add_edge(1, 2, key="only", color="red")
    graph.add_edge(2, 2, key=0, color="yellow")
    return graph


@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize("subclass", [False, True])
@pytest.mark.parametrize(
    "call",
    [
        lambda view: view(keys=True),
        lambda view: view(None, False, keys=True),
        lambda view: view(None, False, keys=True, default=object()),
        lambda view: view(nbunch=None, data=False, keys=True, default=object()),
        lambda view: view.data(data=False, keys=True),
    ],
    ids=["keyword", "positional", "positional-default", "all-keywords", "data"],
)
def test_directional_keyed_calls_keep_the_live_report(direction, subclass, call):
    for module in (nx, fnx):
        graph = _directional_keyed_graph(module, subclass)
        view = getattr(graph, direction)
        called = call(view)
        assert called is view
        assert isinstance(called, Set)
        assert isinstance(called, Mapping)
        assert called[0, 1, "parallel"] is graph[0][1]["parallel"]
        assert dict(called.items()) == {
            edge: graph[edge[0]][edge[1]][edge[2]] for edge in called
        }
        assert set(called.keys()) == set(view)
        assert called.get((8, 9, 0), "missing") == "missing"

        # The held keyed report reads later topology and shared attributes.
        graph.add_edge(2, 3, key=0, color="purple")
        graph.remove_edge(0, 1, "parallel")
        assert (2, 3) in called
        assert (0, 1, "parallel") not in called
        called[2, 3, 0]["color"] = "gold"
        assert graph[2][3][0]["color"] == "gold"
        assert list(called) == list(getattr(graph, direction))


def _keyed_set_outcome(view, operand, operation, reflected):
    try:
        result = operation(operand, view) if reflected else operation(view, operand)
    except Exception as error:
        return type(error), error.args
    return type(result), list(result) if isinstance(result, set) else result


@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize("subclass", [False, True])
@pytest.mark.parametrize("operand_type", [list, set, frozenset])
@pytest.mark.parametrize("operation", [operator.and_, operator.or_, operator.sub, operator.xor])
@pytest.mark.parametrize("reflected", [False, True])
def test_directional_keyed_set_operations_use_report_membership(
    direction, subclass, operand_type, operation, reflected
):
    operand = operand_type([(0, 1), (1, 0, 0), (1, 2), (2, 2, 0), (9, 8, 0)])
    expected_view = getattr(_directional_keyed_graph(nx, subclass), direction)(keys=True)
    actual_view = getattr(_directional_keyed_graph(fnx, subclass), direction)(keys=True)
    assert _keyed_set_outcome(actual_view, operand, operation, reflected) == (
        _keyed_set_outcome(expected_view, operand, operation, reflected)
    )


@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize("operation", [operator.and_, operator.sub, operator.xor])
@pytest.mark.parametrize("reflected", [False, True])
@pytest.mark.parametrize("edge", [(0,), (0, 1, 0, "extra"), 7])
def test_directional_keyed_set_operations_preserve_malformed_edge_errors(
    direction, operation, reflected, edge
):
    expected_view = getattr(_directional_keyed_graph(nx), direction)(keys=True)
    actual_view = getattr(_directional_keyed_graph(fnx), direction)(keys=True)
    assert _keyed_set_outcome(actual_view, [edge], operation, reflected) == (
        _keyed_set_outcome(expected_view, [edge], operation, reflected)
    )


@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize("operation", [operator.and_, operator.or_, operator.sub, operator.xor])
@pytest.mark.parametrize("reflected", [False, True])
def test_directional_keyed_set_results_keep_colliding_hash_iteration_order(
    direction, operation, reflected
):
    stride = 2**61 - 1
    edges = [(stride * u, stride * (u + 1), 0) for u in range(8)]
    operand = [edges[5], edges[2], (9 * stride, 10 * stride, 0)]
    views = []
    for module in (nx, fnx):
        graph = module.MultiDiGraph()
        graph.add_edges_from(edges)
        views.append(getattr(graph, direction)(keys=True))
    assert _keyed_set_outcome(views[1], operand, operation, reflected) == (
        _keyed_set_outcome(views[0], operand, operation, reflected)
    )


@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize(
    "args, kwargs",
    [
        ((), {"nbunch": [1], "keys": True}),
        ((), {"keys": True, "data": "color"}),
        ((), {"keys": True, "data": True}),
        ((), {"keys": False}),
        ((), {"keys": 1}),
        ((), {"keys": True, "data": 0}),
        ((None, False, True), {}),
        ((None, False, True), {"keys": True}),
        ((), {"keys": True, "unknown": True}),
        ((None, False, True, None, None), {}),
    ],
)
def test_directional_keyed_identity_keeps_projection_and_signature_contracts(
    direction, args, kwargs
):
    def outcome(module):
        view = getattr(_directional_keyed_graph(module), direction)
        try:
            result = view(*args, **kwargs)
        except Exception as error:
            return type(error)
        return result is view, type(result).__name__, list(result)

    assert outcome(fnx) == outcome(nx)


@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize("edge", [(0, 1), (1, 2), (0, 1, 0), (1, 2, "only"), (9, 8)])
def test_directional_restricted_keyed_calls_keep_data_view_membership(direction, edge):
    def outcome(module):
        view = getattr(_directional_keyed_graph(module), direction)([1], keys=True)
        try:
            return edge in view
        except Exception as error:
            return type(error), error.args

    assert outcome(fnx) == outcome(nx)
