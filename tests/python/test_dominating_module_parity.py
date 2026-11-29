"""Parity coverage for the ``franken_networkx.dominating`` module."""

from __future__ import annotations

import importlib
import inspect

import franken_networkx as fnx
import networkx as nx
import pytest


PUBLIC_FUNCTIONS = (
    "dominating_set",
    "is_dominating_set",
    "connected_dominating_set",
    "is_connected_dominating_set",
)


def test_direct_dominating_module_import_exposes_wrappers():
    module = importlib.import_module("franken_networkx.dominating")

    for name in PUBLIC_FUNCTIONS:
        assert callable(getattr(module, name))


def test_algorithms_dominating_import_routes_to_same_module():
    direct = importlib.import_module("franken_networkx.dominating")
    via_algorithms = importlib.import_module("franken_networkx.algorithms.dominating")

    assert via_algorithms is direct
    assert fnx.algorithms.dominating is direct


def test_dominating_module_public_surface_matches_networkx():
    module = importlib.import_module("franken_networkx.dominating")
    expected = importlib.import_module("networkx.algorithms.dominating")

    assert set(module.__all__) == set(expected.__all__)


def test_dominating_function_signatures_match_networkx():
    module = importlib.import_module("franken_networkx.dominating")
    expected = importlib.import_module("networkx.algorithms.dominating")

    for name in PUBLIC_FUNCTIONS:
        actual_repr = str(inspect.signature(getattr(module, name)))
        expected_repr = str(inspect.signature(getattr(expected, name)))
        if actual_repr != expected_repr:
            raise AssertionError(
                f"{name} signature mismatch: "
                f"{actual_repr} != {expected_repr}"
            )


def test_dominating_values_match_networkx_on_path_graph():
    module = importlib.import_module("franken_networkx.dominating")
    fnx_graph = fnx.path_graph(5)
    nx_graph = nx.path_graph(5)

    dominating_nodes = {0, 2, 4}
    connected_nodes = {1, 2, 3}

    assert module.dominating_set(fnx_graph, start_with=0) == nx.dominating_set(
        nx_graph, start_with=0
    )
    assert module.is_dominating_set(
        fnx_graph, dominating_nodes
    ) == nx.is_dominating_set(nx_graph, dominating_nodes)
    assert module.connected_dominating_set(
        fnx_graph
    ) == nx.connected_dominating_set(nx_graph)
    assert module.is_connected_dominating_set(
        fnx_graph, connected_nodes
    ) == nx.is_connected_dominating_set(nx_graph, connected_nodes)


def test_dominating_start_validation_matches_networkx():
    module = importlib.import_module("franken_networkx.dominating")
    graph = fnx.path_graph(3)

    with pytest.raises(nx.NetworkXError, match="node 99 is not in G"):
        module.dominating_set(graph, start_with=99)


def test_dominating_rejects_backend_kwargs_like_networkx_dispatch():
    module = importlib.import_module("franken_networkx.dominating")
    graph = fnx.path_graph(3)

    with pytest.raises(TypeError):
        module.is_dominating_set(graph, {0, 2}, unsupported=True)


_CONNECTED_DOMINATION_ROUTES = (
    "direct", "module", "networkx-input", "backend", "backend-warm",
)


def _connected_domination_library(route):
    return fnx if route in {"direct", "module"} else nx


def _connected_domination_warm(graph, route):
    if route == "backend-warm":
        nx.is_weighted(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _connected_domination_outcome(graph, candidates, route):
    try:
        if route == "reference":
            result = nx.is_connected_dominating_set(
                graph, candidates, backend="networkx"
            )
        elif route in {"backend", "backend-warm"}:
            result = nx.is_connected_dominating_set(
                graph, candidates, backend="franken_networkx"
            )
        elif route == "module":
            from franken_networkx.algorithms import dominating
            result = dominating.is_connected_dominating_set(graph, candidates)
        else:
            result = fnx.is_connected_dominating_set(graph, candidates)
        return "return", result
    except Exception as error:
        return "raise", type(error).__name__, error.args


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", _CONNECTED_DOMINATION_ROUTES)
@pytest.mark.parametrize("form", ["list", "set", "iterator", "generator"])
def test_connected_domination_preserves_candidate_reuse(graph_type, route, form):
    def run(lib, dispatch):
        graph = getattr(lib, graph_type)([(0, 1), (0, 2), (0, 3)])
        _connected_domination_warm(graph, dispatch)
        if form == "list":
            candidates = [0]
        elif form == "set":
            candidates = {0}
        elif form == "iterator":
            candidates = iter([0])
        else:
            candidates = (node for node in [0])
        return _connected_domination_outcome(graph, candidates, dispatch)

    assert run(_connected_domination_library(route), route) == run(nx, "reference")


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", _CONNECTED_DOMINATION_ROUTES)
@pytest.mark.parametrize("change", ["second_selection", "second_error", "remove_edge"])
def test_connected_domination_keeps_candidate_passes_live(graph_type, route, change):
    def run(lib, dispatch):
        graph = getattr(lib, graph_type)([(0, 1), (0, 2), (0, 3)])
        _connected_domination_warm(graph, dispatch)
        events = []

        class Candidates:
            calls = 0

            def __iter__(self):
                self.calls += 1
                events.append(("pass", self.calls))
                if self.calls == 1:
                    if change == "remove_edge":
                        graph.remove_edge(0, 3)
                    values = [0]
                elif change == "second_error":
                    raise LookupError("second candidate traversal")
                else:
                    values = [1, 2, 3]
                for node in values:
                    events.append(("yield", node))
                    yield node

        outcome = _connected_domination_outcome(graph, Candidates(), dispatch)
        return outcome, events, list(graph.edges())

    assert run(_connected_domination_library(route), route) == run(nx, "reference")


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", _CONNECTED_DOMINATION_ROUTES)
@pytest.mark.parametrize("shape", ["inward_star", "outward_star", "asymmetric_induced"])
def test_connected_domination_reads_visible_rows(graph_type, route, shape):
    def run(lib, dispatch):
        graph = getattr(lib, graph_type)()
        if shape == "asymmetric_induced":
            graph.add_nodes_from(range(3))
            graph.add_edges_from([(0, 2), (1, 2)])
            predicate = lambda u, v, *key: u < v
            candidates = [0, 1, 2]
        else:
            graph.add_edges_from([(0, 1), (0, 2), (0, 3)])
            predicate = (
                (lambda u, v, *key: v == 0)
                if shape == "inward_star"
                else (lambda u, v, *key: u == 0)
            )
            candidates = [0]
        view = lib.subgraph_view(graph, filter_edge=predicate)
        _connected_domination_warm(view, dispatch)
        return _connected_domination_outcome(view, candidates, dispatch)

    assert run(_connected_domination_library(route), route) == run(nx, "reference")


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph", "DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", _CONNECTED_DOMINATION_ROUTES)
def test_connected_domination_orders_graph_and_candidate_errors(graph_type, route):
    def run(lib, dispatch):
        graph = getattr(lib, graph_type)()
        _connected_domination_warm(graph, dispatch)
        events = []

        def candidates():
            events.append("consume")
            raise LookupError("candidate iteration")
            yield 0

        outcome = _connected_domination_outcome(graph, candidates(), dispatch)
        return outcome, events

    assert run(_connected_domination_library(route), route) == run(nx, "reference")


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", _CONNECTED_DOMINATION_ROUTES)
@pytest.mark.parametrize("behavior", ["raise", "add_isolate"])
def test_connected_domination_observes_singleton_subgraph_provider(
    graph_type, route, behavior
):
    def run(lib, dispatch):
        armed = False
        events = []

        class ProvidedGraph(getattr(lib, graph_type)):
            def subgraph(self, nodes):
                if not armed:
                    return super().subgraph(nodes)
                events.append("subgraph")
                if behavior == "raise":
                    raise LookupError("subgraph provider")
                selected = super().subgraph(nodes).copy()
                selected.add_node(99)
                return selected

        graph = ProvidedGraph([(0, 1), (0, 2), (0, 3)])
        _connected_domination_warm(graph, dispatch)
        events.clear()
        armed = True
        outcome = _connected_domination_outcome(graph, [0], dispatch)
        return outcome, events

    assert run(_connected_domination_library(route), route) == run(nx, "reference")
