"""Numeric-domain admission must be invisible to Python shortest-path callers."""

import networkx as nx
import pytest

import franken_networkx as fnx


GRAPH_KINDS = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")


@pytest.mark.parametrize("kind", GRAPH_KINDS)
@pytest.mark.parametrize("conversion", ["__float__", "__index__"])
def test_weight_admission_does_not_call_numeric_conversion(kind, conversion):
    calls = []

    def on_conversion(self):
        calls.append(conversion)
        return 3.0 if conversion == "__float__" else 3

    weight_type = type("Weight", (), {conversion: on_conversion})
    graph = getattr(fnx, kind)()
    graph.add_edge("u", "v")
    attrs = graph.get_edge_data("u", "v", 0) if graph.is_multigraph() else graph["u"]["v"]
    attrs["weight"] = weight_type()
    calls.clear()
    _negative, nonfinite, unsupported = fnx._fnx.check_dijkstra_edge_weights_fast(
        graph, "weight"
    )
    assert nonfinite or unsupported
    assert calls == []


@pytest.mark.parametrize("kind", GRAPH_KINDS[:2])
def test_johnson_weight_admission_cannot_change_a_shortest_path(kind):
    def solve(module, graph_cls):
        graph = graph_cls()
        graph.add_weighted_edges_from([("a", "b", 1), ("a", "c", 2), ("c", "b", 2)])
        direct = graph["a"]["b"]
        calls = []

        class Weight(int):
            def __float__(self):
                calls.append("float")
                direct["weight"] = 9
                return 3.0

        graph.add_edge("x", "y", weight=Weight(3))
        direct["weight"] = 1
        calls.clear()
        path = module.johnson(graph)["a"]["b"]
        return path, calls

    assert solve(nx, getattr(nx, kind)) == (["a", "b"], [])
    assert solve(fnx, getattr(fnx, kind)) == (["a", "b"], [])


@pytest.mark.parametrize("kind", GRAPH_KINDS[2:])
def test_multigraph_negative_infinity_is_nonfinite_for_bellman_ford(kind):
    graph = getattr(fnx, kind)()
    key = graph.add_edge("u", "v", weight=1)
    graph["u"]["v"][key]["weight"] = float("-inf")
    assert fnx._fnx.check_dijkstra_edge_weights_fast(graph, "weight") == (True, True, False)
    assert fnx._sp_weights_need_networkx_for_type_parity(graph, "weight")


@pytest.mark.parametrize("kind", GRAPH_KINDS)
def test_weight_admission_preserves_the_sign_of_oversized_integers(kind):
    graph = getattr(fnx, kind)()
    graph.add_edge("u", "v")
    attrs = graph["u"]["v"][0] if graph.is_multigraph() else graph["u"]["v"]
    for weight in (-(1 << 2000), 1 << 2000):
        attrs["weight"] = weight
        negative, inexact, unsupported = fnx._fnx.check_dijkstra_edge_weights_fast(
            graph, "weight"
        )
        assert negative == (weight < 0)
        assert inexact or unsupported
