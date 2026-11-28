"""Differential + golden parity for ``antichains`` / ``all_topological_sorts``.

``antichains(G)`` enumerates every antichain (set of pairwise-incomparable
nodes) of a DAG; ``all_topological_sorts(G)`` enumerates every valid
topological ordering. Neither had a dedicated test file. Both enumerate in
an implementation-defined order, so this compares the order-invariant set
of results.

br-r37-c1-fzpg2
"""

from __future__ import annotations

import random

import pytest
import networkx as nx
import franken_networkx as fnx


def _random_dag(seed, p=0.35):
    rng = random.Random(seed)
    n = rng.randint(3, 6)
    fg = fnx.DiGraph()
    ng = nx.DiGraph()
    fg.add_nodes_from(range(n))
    ng.add_nodes_from(range(n))
    for u in range(n):
        for v in range(u + 1, n):
            if rng.random() < p:
                fg.add_edge(u, v)
                ng.add_edge(u, v)
    return fg, ng


def _antichain_set(it):
    return sorted(tuple(sorted(a)) for a in it)


def _ordering_set(it):
    return sorted(tuple(t) for t in it)


@pytest.mark.parametrize("seed", range(50))
def test_antichains_match_networkx(seed):
    fg, ng = _random_dag(seed)
    assert _antichain_set(fnx.antichains(fg)) == _antichain_set(nx.antichains(ng))


@pytest.mark.parametrize("seed", range(50))
def test_all_topological_sorts_match_networkx(seed):
    fg, ng = _random_dag(seed)
    assert _ordering_set(fnx.all_topological_sorts(fg)) == _ordering_set(
        nx.all_topological_sorts(ng)
    )


def test_goldens():
    # A chain has only singleton (and empty) antichains and one ordering.
    chain = fnx.DiGraph([(0, 1), (1, 2)])
    assert _antichain_set(fnx.antichains(chain)) == [(), (0,), (1,), (2,)]
    assert list(fnx.all_topological_sorts(chain)) == [[0, 1, 2]]
    # A fork (0->2, 1->2): {0, 1} is an antichain; two valid orderings.
    fork = fnx.DiGraph([(0, 2), (1, 2)])
    assert (0, 1) in _antichain_set(fnx.antichains(fork))
    assert _ordering_set(fnx.all_topological_sorts(fork)) == [(0, 1, 2), (1, 0, 2)]


@pytest.mark.parametrize("fn", ["antichains", "all_topological_sorts"])
def test_cyclic_input_raises_like_networkx(fn):
    # Both raise NetworkXUnfeasible (a NetworkXException sibling of
    # NetworkXError, not a subclass) — fnx matches nx on the exact type.
    fg = fnx.DiGraph([(0, 1), (1, 2), (2, 0)])
    ng = nx.DiGraph([(0, 1), (1, 2), (2, 0)])
    with pytest.raises(nx.NetworkXUnfeasible) as fnx_exc:
        list(getattr(fnx, fn)(fg))
    with pytest.raises(nx.NetworkXUnfeasible) as nx_exc:
        list(getattr(nx, fn)(ng))
    assert type(fnx_exc.value) is type(nx_exc.value)


def _live_topological_graph(owner, graph_type):
    graph = getattr(owner, graph_type)()
    graph.add_nodes_from(range(3))
    graph.add_edges_from([(0, 2), (1, 2)])
    if graph.is_multigraph():
        # Every parallel edge contributes to the initial indegree and to
        # both the erase and restore phases of enumeration.
        graph.add_edges_from([(0, 2), (1, 2)])
    return graph


def _live_topological_iterator(graph, route):
    if route == "backend-cached":
        nx.dag_longest_path_length(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if route.startswith("backend"):
        return nx.all_topological_sorts(graph, backend="franken_networkx")
    return fnx.all_topological_sorts(graph)


def _topological_tail(iterator):
    orders = []
    for _ in range(100):
        try:
            orders.append(next(iterator))
        except StopIteration:
            return orders, None
        except Exception as error:
            return orders, (type(error), str(error))
    pytest.fail("Topological enumeration did not finish on a four-node graph")


def _change_topological_graph(graph, mutation):
    if mutation == "remove-constraint":
        # Remove all parallel copies so the precedence constraint disappears.
        while graph.has_edge(1, 2):
            graph.remove_edge(1, 2)
    elif mutation == "add-constraint":
        graph.add_edge(0, 1)
    elif mutation == "add-node":
        graph.add_node(3)
    elif mutation == "add-cycle":
        graph.add_edge(2, 0)
    else:
        raise AssertionError(mutation)


_TOPOLOGICAL_ROUTES = [
    "native-input", "networkx-input", "backend-cold", "backend-cached",
]


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", _TOPOLOGICAL_ROUTES)
@pytest.mark.parametrize(
    "mutation", ["remove-constraint", "add-constraint", "add-node", "add-cycle"]
)
def test_all_topological_sorts_reads_graph_on_first_advance(
    graph_type, route, mutation
):
    owner = fnx if route == "native-input" else nx
    actual_graph = _live_topological_graph(owner, graph_type)
    expected_graph = _live_topological_graph(nx, graph_type)
    actual = _live_topological_iterator(actual_graph, route)
    expected = nx.all_topological_sorts(expected_graph)
    assert iter(actual) is actual
    _change_topological_graph(actual_graph, mutation)
    _change_topological_graph(expected_graph, mutation)
    assert _topological_tail(actual) == _topological_tail(expected)


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", _TOPOLOGICAL_ROUTES)
@pytest.mark.parametrize(
    "mutation", ["remove-constraint", "add-constraint", "add-node"]
)
def test_all_topological_sorts_reads_edges_between_yields(
    graph_type, route, mutation
):
    owner = fnx if route == "native-input" else nx
    actual_graph = _live_topological_graph(owner, graph_type)
    expected_graph = _live_topological_graph(nx, graph_type)
    actual = _live_topological_iterator(actual_graph, route)
    expected = nx.all_topological_sorts(expected_graph)
    first = next(actual)
    assert first == next(expected) == [1, 0, 2]
    _change_topological_graph(actual_graph, mutation)
    _change_topological_graph(expected_graph, mutation)
    wanted = _topological_tail(expected)
    if mutation == "remove-constraint":
        # The graph now permits this additional schedule. A precomputed
        # successor table silently omits it after the caller removes 1 -> 2.
        assert wanted == ([[0, 2, 1], [0, 1, 2]], None)
    assert _topological_tail(actual) == wanted
    assert first == [1, 0, 2]


def _topological_provider_outcome(owner, graph_type, route, failure):
    graph = _live_topological_graph(owner, graph_type)
    original_degree = graph.in_degree
    original_out_edges = graph.out_edges
    trace = []

    def degree_reader():
        trace.append(("degree",))
        if failure:
            raise RuntimeError("degree provider failed")
        if len(trace) == 1:
            graph.add_edge(0, 1)
        return original_degree()

    def out_edge_reader(node):
        trace.append(("out", node))
        return original_out_edges(node)

    graph.in_degree = degree_reader
    graph.out_edges = out_edge_reader
    if route == "reference":
        iterator = nx.all_topological_sorts(graph)
    else:
        iterator = _live_topological_iterator(graph, route)
    # The eager graph-kind check must not consume degree or edge providers.
    assert trace == []
    return _topological_tail(iterator), trace


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["native-input", "networkx-input", "backend-cold"])
@pytest.mark.parametrize("failure", [False, True])
def test_all_topological_sorts_preserves_degree_and_edge_providers(
    graph_type, route, failure
):
    expected = _topological_provider_outcome(nx, graph_type, "reference", failure)
    owner = fnx if route == "native-input" else nx
    actual = _topological_provider_outcome(owner, graph_type, route, failure)
    assert actual == expected
    if failure:
        assert actual == (([], (RuntimeError, "degree provider failed")), [("degree",)])
    else:
        assert actual[0] == ([[0, 1, 2]], None)
        assert actual[1][:2] == [("degree",), ("degree",)]


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
def test_all_topological_sorts_remains_owned_and_counts_parallel_edges(
    graph_type, monkeypatch
):
    actual_graph = _live_topological_graph(fnx, graph_type)
    expected_graph = _live_topological_graph(nx, graph_type)
    wanted = list(nx.all_topological_sorts(expected_graph))

    def no_reference_algorithm(*args, **kwargs):
        raise AssertionError("Topological enumeration must remain owned")

    monkeypatch.setattr(nx, "all_topological_sorts", no_reference_algorithm)
    assert list(fnx.all_topological_sorts(actual_graph)) == wanted
