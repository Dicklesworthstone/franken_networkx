"""Native Gomory-Hu construction preserves the complete weighted cut tree."""

from fractions import Fraction
import random

import networkx as nx
import pytest

import franken_networkx as fnx


def _ordered(tree):
    return list(tree), [
        (node, [(neighbor, attrs["weight"], type(attrs["weight"])) for neighbor, attrs in tree[node].items()])
        for node in tree
    ]


def _network(module, seed):
    rng = random.Random(seed)
    nodes = list(range(8))
    rng.shuffle(nodes)
    graph = module.Graph()
    graph.add_nodes_from(nodes)
    for left in nodes:
        for right in nodes:
            if left <= right and rng.random() < 0.4:
                graph.add_edge(left, right, capacity=rng.randrange(9))
    return graph


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("input_module", [fnx, nx], ids=["native", "networkx"])
def test_native_cut_tree_matches_networkx_order_and_weights(seed, input_module, monkeypatch):
    graph = _network(input_module, seed)
    expected = nx.gomory_hu_tree(_network(nx, seed))
    before = [(u, v, dict(data)) for u, v, data in graph.edges(data=True)]
    namespace = fnx.gomory_hu_tree.__globals__

    def forbidden(*args, **kwargs):
        raise AssertionError("finite integer cut tree performed individual Python cuts")

    monkeypatch.setitem(namespace, "_minimum_cut_raw", forbidden)
    monkeypatch.setitem(namespace, "_gomory_hu_prepare_fallback", forbidden)
    actual = fnx.gomory_hu_tree(graph)
    assert _ordered(actual) == _ordered(expected)
    assert [(u, v, dict(data)) for u, v, data in graph.edges(data=True)] == before


@pytest.mark.parametrize("base", [2**53 + 1, ((1 << 63) - 1) // 3 - 2])
@pytest.mark.parametrize("input_module", [fnx, nx], ids=["native", "networkx"])
def test_native_cut_tree_keeps_wide_integer_capacities_exact(base, input_module, monkeypatch):
    graph = input_module.Graph()
    oracle = nx.Graph()
    for current in (graph, oracle):
        current.add_edge("a", "b", units=base - 1)
        current.add_edge("a", "c", units=base)
        current.add_edge("b", "c", units=base + 1)
    expected = nx.gomory_hu_tree(oracle, capacity="units")

    def forbidden(*args, **kwargs):
        raise AssertionError("wide integer capacities fell back to individual cuts")

    monkeypatch.setitem(fnx.gomory_hu_tree.__globals__, "_minimum_cut_raw", forbidden)
    monkeypatch.setitem(fnx.gomory_hu_tree.__globals__, "_gomory_hu_prepare_fallback", forbidden)
    actual = fnx.gomory_hu_tree(graph, capacity="units")
    assert _ordered(actual) == _ordered(expected)
    assert all(type(data["weight"]) is int for _, _, data in actual.edges(data=True))


def test_native_cut_tree_tied_partitions_use_maximal_source_side():
    graph = fnx.Graph()
    graph.add_edges_from([(0, 1), (0, 2), (1, 2)], capacity=1)
    result = fnx.gomory_hu_tree(graph)
    assert list(result.edges(data="weight")) == [(0, 2, 2), (1, 2, 2)]


def test_native_cut_tree_all_pairs_represent_actual_network_cuts():
    graph = _network(fnx, 12)
    oracle = _network(nx, 12)
    tree = fnx.gomory_hu_tree(graph)
    for source in graph:
        for target in graph:
            if source == target:
                continue
            path = fnx.shortest_path(tree, source, target)
            actual = min(tree[u][v]["weight"] for u, v in zip(path, path[1:]))
            assert actual == nx.minimum_cut_value(oracle, source, target)


@pytest.mark.parametrize("input_module", [fnx, nx], ids=["native", "networkx"])
def test_native_cut_tree_singleton_loops_and_disconnected_nodes(input_module):
    graph = input_module.Graph()
    graph.add_nodes_from(["alone", ("pair", 1), ("pair", 2), "zero"])
    graph.add_edge(("pair", 1), ("pair", 2), capacity=7)
    graph.add_edge("alone", "alone")
    graph.add_edge("zero", ("pair", 1), capacity=0)
    oracle = nx.Graph()
    oracle.add_nodes_from(graph)
    oracle.add_edges_from(graph.edges(data=True))
    assert _ordered(fnx.gomory_hu_tree(graph)) == _ordered(nx.gomory_hu_tree(oracle))
    singleton = input_module.Graph()
    singleton.add_edge("only", "only", capacity=-100)
    result = fnx.gomory_hu_tree(singleton)
    assert list(result) == ["only"]
    assert list(result.edges()) == []


@pytest.mark.parametrize("capacity", [0.5, Fraction(3, 2), 2**80, -1])
def test_cut_tree_other_numeric_domains_keep_owned_solver(capacity, monkeypatch):
    graph = fnx.Graph()
    graph.add_edge("s", "t", capacity=capacity)
    oracle = nx.Graph()
    oracle.add_edge("s", "t", capacity=capacity)
    expected = nx.gomory_hu_tree(oracle)

    def forbidden(*args, **kwargs):
        raise AssertionError("unsupported numeric domain entered native integer kernel")

    monkeypatch.setattr(fnx._fnx, "gomory_hu_tree_integer_rust", forbidden)
    assert _ordered(fnx.gomory_hu_tree(graph)) == _ordered(expected)


def test_cut_tree_custom_solver_keeps_shared_residual_and_original_graph(monkeypatch):
    graph = _network(fnx, 3)
    expected = nx.gomory_hu_tree(_network(nx, 3))
    calls = []
    residuals = []

    def solver(original, source, target, **kwargs):
        assert original is graph
        calls.append((source, target))
        residuals.append(kwargs["residual"])
        return fnx.flow.edmonds_karp(original, source, target, **kwargs)

    def forbidden(*args, **kwargs):
        raise AssertionError("custom solver entered native integer kernel")

    monkeypatch.setattr(fnx._fnx, "gomory_hu_tree_integer_rust", forbidden)
    result = fnx.gomory_hu_tree(graph, flow_func=solver)
    assert _ordered(result) == _ordered(expected)
    assert len(calls) == len(graph) - 1
    assert all(residual is residuals[0] for residual in residuals)


def test_raw_native_cut_tree_rejects_invalid_endpoints_and_overflow():
    solve = fnx._fnx.gomory_hu_tree_integer_rust
    with pytest.raises(ValueError, match="endpoint"):
        solve(2, [(0, 2, 1)])
    with pytest.raises(OverflowError, match="capacity total"):
        solve(2, [(0, 1, (1 << 64) - 1)])
    assert solve(2, [(0, 1, (1 << 63) - 1)]) == [(1, 0, (1 << 63) - 1)]


@pytest.mark.parametrize("input_module", [fnx, nx], ids=["native", "networkx"])
@pytest.mark.parametrize("family", ["path", "star", "branch"])
@pytest.mark.parametrize("base", [1, (1 << 63) + 7, 10**120])
def test_positive_tree_support_preserves_order_and_exact_weights(
    input_module, family, base, monkeypatch,
):
    # Shuffle node insertion separately from edge insertion. The correct
    # output edge order follows child-node order, including at equal cuts.
    edges = {
        "path": [(i - 1, i) for i in range(1, 9)],
        "star": [(4, i) for i in range(9) if i != 4],
        "branch": [(0, 2), (2, 8), (1, 2), (1, 5), (7, 5), (3, 5), (3, 6), (3, 4)],
    }[family]
    graph, oracle = input_module.Graph(), nx.Graph()
    for current in (graph, oracle):
        current.add_nodes_from([7, 2, 6, 3, 0, 5, 8, 1, 4])
        for i, (u, v) in enumerate(reversed(edges)):
            current.add_edge(v, u, units=base + i % 3)
        current.add_edge(2, 2, units=99)
        current.add_edge(0, 7, units=0)
    expected = nx.gomory_hu_tree(oracle, capacity="units")

    def forbid_cut(*args, **kwargs):
        raise AssertionError("tree construction ran a max-flow solver")

    monkeypatch.setattr(fnx._fnx, "gomory_hu_tree_integer_rust", forbid_cut, raising=False)
    monkeypatch.setattr(fnx, "_gomory_hu_prepare_fallback", forbid_cut)
    actual = fnx.gomory_hu_tree(graph, capacity="units")
    assert _ordered(actual) == _ordered(expected)


@pytest.mark.parametrize("order", [4, 7])
def test_cut_tree_edge_count_alone_does_not_admit_disconnected_cycle(order, monkeypatch):
    graph = fnx.Graph()
    graph.add_nodes_from(range(order))
    graph.add_edges_from([(0, 1), (1, 2), (2, 0)], capacity=3)
    graph.add_edge(2, 3, capacity=0)

    class NativeCutRequested(Exception):
        pass

    def native_cut(node_count, edges):
        assert node_count == order and len(edges) == 3
        raise NativeCutRequested

    monkeypatch.setattr(fnx._fnx, "gomory_hu_tree_integer_rust", native_cut, raising=False)
    with pytest.raises(NativeCutRequested):
        fnx.gomory_hu_tree(graph)


def test_tree_input_preserves_all_custom_flow_calls():
    graph = nx.path_graph(7)
    nx.set_edge_attributes(graph, 3, "capacity")
    calls = []

    def solver(G, source, target, **kwargs):
        calls.append((G, kwargs["residual"]))
        solved = fnx.flow.edmonds_karp(G, source, target, **kwargs)
        return nx.DiGraph(solved)

    assert _ordered(fnx.gomory_hu_tree(graph, flow_func=solver)) == _ordered(
        nx.gomory_hu_tree(graph)
    )
    assert len(calls) == len(graph) - 1
    assert all(G is graph and residual is calls[0][1] for G, residual in calls)


@pytest.mark.parametrize("input_module", [fnx, nx], ids=["native", "networkx"])
@pytest.mark.parametrize("seed", range(12))
def test_disconnected_forest_cut_tree_order_and_wide_capacities(input_module, seed, monkeypatch):
    rng = random.Random(seed)
    nodes = list(range(31))
    rng.shuffle(nodes)
    graph = input_module.Graph()
    oracle = nx.Graph()
    edges = []
    for node in range(1, 30):
        if node % 6:
            edges.append((node, rng.randrange(node - node % 6, node), 2**100 + rng.randrange(3)))
    rng.shuffle(edges)
    # Join the positive components with zero-capacity edges and retain
    # one completely isolated vertex.
    edges.extend([(0, 6, 0), (6, 12, 0), (18, 0, 0), (24, 18, 0), (4, 4, 10)])
    for current in (graph, oracle):
        current.add_nodes_from(nodes)
        current.add_weighted_edges_from(edges, weight="units")

    def forbid_flow(*args, **kwargs):
        raise AssertionError("forest construction invoked a flow solver")

    monkeypatch.setattr(fnx._fnx, "gomory_hu_tree_integer_rust", forbid_flow, raising=False)
    monkeypatch.setattr(fnx, "_gomory_hu_prepare_fallback", forbid_flow)
    actual = fnx.gomory_hu_tree(graph, capacity="units")
    expected = nx.gomory_hu_tree(oracle, capacity="units")
    assert _ordered(actual) == _ordered(expected)


def test_disconnected_forest_maximal_source_star():
    graph = nx.Graph()
    graph.add_nodes_from(range(7))
    graph.add_weighted_edges_from(
        [(1, 3, 3), (1, 5, 3), (1, 6, 1), (2, 4, 2)], weight="capacity"
    )
    result = fnx.gomory_hu_tree(graph)
    # The last component first encountered is {2, 4}. Its endpoint 4
    # connects both to the isolate and to vertex 3 in the other tree.
    assert list(result.edges(data="weight")) == [
        (0, 4, 0), (1, 3, 3), (1, 5, 3), (1, 6, 1),
        (2, 4, 2), (3, 4, 0),
    ]
