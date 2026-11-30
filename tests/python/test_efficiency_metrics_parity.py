"""Differential + golden parity for efficiency / reaching metrics.

Covers ``global_efficiency``, ``local_efficiency`` and
``global_reaching_centrality``. None had a dedicated test file.

Locks fnx to upstream networkx across random graphs (including
disconnected ones, where some pairs have infinite distance), hand-
computed goldens, and the directed ``NetworkXNotImplemented`` contract
for the efficiency functions.

br-r37-c1-xtiuz
"""

from __future__ import annotations

import random

import pytest
import networkx as nx
import franken_networkx as fnx


def _pair(seed, p=0.4):
    rng = random.Random(seed)
    n = rng.randint(5, 11)
    fg = fnx.Graph()
    ng = nx.Graph()
    fg.add_nodes_from(range(n))
    ng.add_nodes_from(range(n))
    for u in range(n):
        for v in range(u + 1, n):
            if rng.random() < p:
                fg.add_edge(u, v)
                ng.add_edge(u, v)
    return fg, ng, n


# ---------------------------------------------------------------------------
# Differential parity (random graphs, possibly disconnected).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fn", ["global_efficiency", "local_efficiency"])
@pytest.mark.parametrize("seed", range(40))
def test_efficiency_matches_networkx(fn, seed):
    fg, ng, _ = _pair(seed)
    assert getattr(fnx, fn)(fg) == pytest.approx(getattr(nx, fn)(ng))


@pytest.mark.parametrize("seed", range(40))
def test_global_reaching_centrality_matches_networkx(seed):
    fg, ng, _ = _pair(seed)
    assert fnx.global_reaching_centrality(fg) == pytest.approx(
        nx.global_reaching_centrality(ng)
    )


# ---------------------------------------------------------------------------
# Hand-computed goldens.
# ---------------------------------------------------------------------------


def test_complete_graph_efficiency_is_one():
    k5 = fnx.complete_graph(5)
    assert fnx.global_efficiency(k5) == pytest.approx(1.0)
    assert fnx.local_efficiency(k5) == pytest.approx(1.0)


def test_path_graph_global_efficiency_golden():
    # P3 (0-1-2): pairs (0,1)=1, (1,2)=1, (0,2)=1/2 -> mean = (1+1+0.5)/3.
    p3 = fnx.path_graph(3)
    assert fnx.global_efficiency(p3) == pytest.approx((1 + 1 + 0.5) / 3)
    assert fnx.global_efficiency(p3) == pytest.approx(nx.global_efficiency(nx.path_graph(3)))


def test_trivial_graphs_efficiency_zero():
    for builder in (fnx.Graph(), _single_node()):
        assert fnx.global_efficiency(builder) == 0


def _single_node():
    g = fnx.Graph()
    g.add_node(0)
    return g


def test_disconnected_graph_matches_networkx():
    fg = fnx.Graph([(0, 1), (2, 3), (3, 4)])
    ng = nx.Graph([(0, 1), (2, 3), (3, 4)])
    assert fnx.global_efficiency(fg) == pytest.approx(nx.global_efficiency(ng))
    assert fnx.local_efficiency(fg) == pytest.approx(nx.local_efficiency(ng))


# ---------------------------------------------------------------------------
# Error contract.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fn", ["global_efficiency", "local_efficiency"])
def test_efficiency_rejects_directed_like_networkx(fn):
    with pytest.raises(nx.NetworkXNotImplemented):
        getattr(fnx, fn)(fnx.DiGraph([(0, 1)]))
    with pytest.raises(nx.NetworkXNotImplemented):
        getattr(nx, fn)(nx.DiGraph([(0, 1)]))


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("surface", ["private", "filtered", "nested"])
@pytest.mark.parametrize("name", ["efficiency", "global_efficiency", "local_efficiency"])
@pytest.mark.parametrize("native", [False, True])
def test_efficiency_preserves_asymmetric_live_adjacency(kind, surface, name, native):
    def graph(module):
        result = getattr(module, kind)([(0, 1), (1, 2), (2, 3), (3, 0), (1, 3)])
        if surface == "private":
            result._adj = {
                u: {v: attrs for v, attrs in row.items() if (u, v) != (1, 3)}
                for u, row in result._adj.items()
            }
        else:
            def visible(u, v, *key):
                return (u, v) != (1, 3)

            result = module.subgraph_view(result, filter_edge=visible)
            if surface == "nested":
                result = module.subgraph_view(result, filter_node=lambda node: True)
        return result

    expected_graph = graph(nx)
    actual_graph = graph(fnx if native else nx)
    args = (1, 3) if name == "efficiency" else ()
    expected = getattr(nx, name)(expected_graph, *args)
    actual = getattr(fnx, name)(actual_graph, *args)
    assert actual == expected
    assert type(actual) is type(expected)


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("changes_order", [False, True])
def test_local_efficiency_uses_subgraph_provider_and_final_node_count(kind, native, changes_order):
    def run(module, algorithm):
        events = []

        class Graph(getattr(module, kind)):
            def __iter__(self):
                # A fixed outer sequence lets the provider add nodes while
                # their effect on the final denominator remains observable.
                return iter((0, 1, 2))

            def subgraph(self, nodes):
                events.append(tuple(nodes))
                if changes_order:
                    self.add_node(len(self))
                return module.complete_graph(3)

        result_graph = Graph([(0, 1), (1, 2)])
        result = algorithm(result_graph)
        return result, events, len(result_graph)

    expected = run(nx, nx.local_efficiency)
    actual = run(fnx if native else nx, fnx.local_efficiency)
    assert actual == expected
    assert actual[0] == (0.5 if changes_order else 1.0)
    assert actual[1] == [(1,), (0, 2), (1,)]


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
def test_local_efficiency_observes_native_class_subgraph_override(kind, monkeypatch):
    graph_type = getattr(fnx, kind)
    graph = graph_type([(0, 1), (1, 2)])
    events = []

    def subgraph(self, nodes):
        events.append((self is graph, tuple(nodes)))
        return fnx.complete_graph(3)

    monkeypatch.setattr(graph_type, "subgraph", subgraph)
    assert fnx.local_efficiency(graph) == 1.0
    assert events == [(True, (1,)), (True, (0, 2)), (True, (1,))]


@pytest.mark.parametrize("native", [False, True])
def test_pair_efficiency_does_not_reprobe_a_failed_membership_provider(native):
    def run(module, algorithm):
        failure = nx.NodeNotFound("membership provider stopped")
        events = []
        armed = False

        class Graph(module.Graph):
            def __contains__(self, node):
                if armed:
                    events.append(node)
                    raise failure
                return super().__contains__(node)

        graph = Graph([(0, 1), (1, 2)])
        armed = True
        with pytest.raises(nx.NodeNotFound) as caught:
            algorithm(graph, 0, 2)
        assert caught.value is failure
        return events

    assert run(fnx if native else nx, fnx.efficiency) == run(nx, nx.efficiency) == [0]


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("name", ["efficiency", "global_efficiency", "local_efficiency"])
def test_efficiency_rejects_directed_providers_before_conversion(kind, name):
    class DirectedProvider(getattr(nx, kind)):
        def is_directed(self):
            return True

        def __iter__(self):
            raise AssertionError("directed rejection must precede graph conversion")

    graph = DirectedProvider()
    args = (0, 1) if name == "efficiency" else ()
    with pytest.raises(nx.NetworkXNotImplemented, match="directed"):
        getattr(fnx, name)(graph, *args)


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("warm", [False, True])
def test_global_efficiency_observes_node_hash_mutations(kind, warm):
    def run(module, algorithm):
        state = {"armed": False, "changed": False}

        class Node(int):
            def __hash__(self):
                if state["armed"]:
                    state["armed"] = False
                    state["changed"] = True
                    graph.add_edge(nodes[0], nodes[2])
                return int.__hash__(self)

        nodes = [Node(index) for index in range(4)]
        graph = getattr(module, kind)()
        graph.add_edges_from(zip(nodes, nodes[1:] + nodes[:1]))
        if warm:
            list(graph.nodes)
            list(graph.adj)
        state["armed"] = True
        result = algorithm(graph)
        return result, state["changed"], graph.number_of_edges()

    expected = run(nx, nx.global_efficiency)
    assert expected[1:] == (True, 5)
    assert run(fnx, fnx.global_efficiency) == expected


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
def test_ordinary_global_efficiency_retains_native_kernel(kind, monkeypatch):
    calls = []
    original = fnx._raw_global_efficiency

    def record(graph):
        calls.append(graph)
        return original(graph)

    graph = getattr(fnx, kind)([(0, 1), (1, 2)])
    monkeypatch.setattr(fnx, "_raw_global_efficiency", record)
    assert fnx.global_efficiency(graph) == nx.global_efficiency(nx.path_graph(3))
    assert calls == [graph]


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
def test_ordinary_local_efficiency_retains_neighborhood_snapshot(kind, monkeypatch):
    graph = getattr(fnx, kind)([(0, 1), (1, 2), (2, 0)])

    def unexpected(*args, **kwargs):
        raise AssertionError("ordinary neighborhood snapshot used live metric")

    monkeypatch.setattr(fnx, "global_efficiency", unexpected)
    assert fnx.local_efficiency(graph) == 1.0


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("name", ["efficiency", "global_efficiency", "local_efficiency"])
@pytest.mark.parametrize("provider", ["filtered", "private"])
def test_backend_efficiency_keeps_live_rows_after_cache_warming(
    cached, kind, name, provider, monkeypatch
):
    from functools import wraps
    from franken_networkx import backend as backend_module

    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    active = False
    graph = getattr(nx, kind)([(0, 1), (1, 2), (2, 3), (3, 0), (1, 3)])
    if provider == "filtered":
        def visible(u, v, *key):
            return not active or (u, v) != (1, 3)

        graph = nx.subgraph_view(graph, filter_edge=visible)
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if provider == "private":
        graph._adj = {
            u: {v: attrs for v, attrs in row.items() if (u, v) != (1, 3)}
            for u, row in graph._adj.items()
        }
    active = True
    args = (1, 3) if name == "efficiency" else ()
    expected = getattr(nx, name)(graph, *args, backend="networkx")
    received = []
    original = backend_module._SUPPORTED_ALGORITHMS[name]

    @wraps(original)
    def record_input(G, *args, **kwargs):
        received.append(G)
        return original(G, *args, **kwargs)

    monkeypatch.setitem(backend_module._SUPPORTED_ALGORITHMS, name, record_input)
    assert getattr(nx, name)(graph, *args, backend="franken_networkx") == expected
    assert received == [graph]
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("failure_type", [ValueError, nx.NetworkXNotImplemented])
def test_backend_local_efficiency_preserves_subgraph_failure_and_mutation(
    cached, failure_type, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = nx.Graph([(0, 1), (1, 2)])
    if cached:
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    failure = failure_type("subgraph provider stopped")
    seen = []

    def subgraph(nodes):
        seen.append(tuple(nodes))
        # Bypass public invalidation deliberately, as a provider is allowed
        # to mutate its own dictionaries during the algorithm.
        graph._adj[0][2] = {}
        graph._adj[2][0] = graph._adj[0][2]
        raise failure

    graph.subgraph = subgraph
    with pytest.raises(failure_type) as caught:
        nx.local_efficiency(graph, backend="franken_networkx")
    assert caught.value is failure
    assert seen == [(1,)]
    assert graph.has_edge(0, 2)
    assert not graph.__networkx_cache__.get("backends")
