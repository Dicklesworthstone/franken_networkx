"""Parity for ``core_number`` dict iteration order.

Bead br-r37-c1-9fa26. fnx returned a dict with keys sorted (e.g. for
edges added in (2,3),(0,1),(1,2),(3,4) order: ``[0, 1, 2, 3, 4]``)
regardless of node-insertion order. nx returns the dict in node-
insertion order (``[2, 3, 0, 1, 4]``). Same iteration-order family
fixed earlier in ``communicability_betweenness_centrality``
(br-r37-c1-pm78h) and ``second_order_centrality`` (br-r37-c1-f6epo).
"""

from __future__ import annotations

import pytest

import franken_networkx as fnx

try:
    import networkx as nx
    HAS_NX = True
except ImportError:
    HAS_NX = False

needs_nx = pytest.mark.skipif(not HAS_NX, reason="networkx not installed")


@needs_nx
def test_core_number_iterates_in_node_insertion_order():
    """When edges are added in non-monotonic order, iteration follows
    node insertion order, not sorted-key order."""
    G = fnx.Graph()
    GX = nx.Graph()
    for u, v in [(2, 3), (0, 1), (1, 2), (3, 4)]:
        G.add_edge(u, v)
        GX.add_edge(u, v)
    f = fnx.core_number(G)
    n = nx.core_number(GX)
    assert list(f.keys()) == list(n.keys()) == [2, 3, 0, 1, 4]


@needs_nx
def test_core_number_path_graph_unchanged():
    """Path graph has natural sorted insertion order — must still match."""
    G = fnx.path_graph(5)
    GX = nx.path_graph(5)
    f = fnx.core_number(G)
    n = nx.core_number(GX)
    assert list(f.keys()) == list(n.keys()) == [0, 1, 2, 3, 4]


@needs_nx
def test_core_number_string_nodes():
    G = fnx.Graph()
    GX = nx.Graph()
    for u, v in [("c", "d"), ("a", "b"), ("b", "c")]:
        G.add_edge(u, v)
        GX.add_edge(u, v)
    f = fnx.core_number(G)
    n = nx.core_number(GX)
    assert list(f.keys()) == list(n.keys()) == ["c", "d", "a", "b"]


@needs_nx
def test_core_number_complete_graph():
    G = fnx.complete_graph(5)
    GX = nx.complete_graph(5)
    f = fnx.core_number(G)
    n = nx.core_number(GX)
    assert list(f.keys()) == list(n.keys())
    # All nodes in K5 have core number 4.
    assert all(v == 4 for v in f.values())


@needs_nx
def test_core_number_values_match_networkx():
    """Sanity: values still correct after reorder."""
    G = fnx.complete_graph(4)
    GX = nx.complete_graph(4)
    assert dict(fnx.core_number(G)) == dict(nx.core_number(GX))


@needs_nx
def test_core_number_isolated_nodes():
    """Isolated nodes get core number 0; iteration includes them."""
    G = fnx.Graph()
    GX = nx.Graph()
    G.add_nodes_from([0, 1, 2])
    GX.add_nodes_from([0, 1, 2])
    f = fnx.core_number(G)
    n = nx.core_number(GX)
    assert list(f.keys()) == list(n.keys())
    assert all(v == 0 for v in f.values())


def _core_node_callback_outcome(module, graph_type, input_kind, label_kind,
                                warm, mutation, algorithm):
    """Capture both the answer and the original graph's callback effects."""
    graph_module = nx if input_kind == "networkx" else module
    graph = getattr(graph_module, graph_type)()
    armed = fired = False
    nodes = []

    def fire():
        nonlocal fired
        if not armed or fired:
            return
        fired = True
        if mutation == "error":
            raise LookupError("core node callback")
        if mutation == "resize":
            graph.add_node(99)
        elif mutation == "self-loop":
            graph.add_edge(nodes[0], nodes[0])
        else:
            graph.add_edge(nodes[0], nodes[2])

    if label_kind == "int-subclass":
        class Node(int):
            def __hash__(self):
                fire()
                return int.__hash__(self)
    else:
        class Node:
            def __init__(self, value):
                self.value = value

            def __hash__(self):
                fire()
                return hash(self.value)

            def __eq__(self, other):
                return isinstance(other, Node) and self.value == other.value

            def __int__(self):
                return self.value

    nodes = [Node(node) for node in range(4)]
    graph.add_edges_from(zip(nodes, nodes[1:] + nodes[:1]))
    if warm:
        list(graph)
        list(graph.adj.items())
        list(graph.degree())
    armed = True
    result = failure = None
    try:
        kwargs = {"k": 2} if algorithm != "core_number" else {}
        result = getattr(module, algorithm)(graph, **kwargs)
    except Exception as error:
        failure = (type(error).__name__, error.args)
    finally:
        armed = False
    if result is not None:
        if algorithm == "core_number":
            result = [(int(node), value) for node, value in result.items()]
        else:
            result = (
                list(map(int, result)),
                [(int(u), int(v)) for u, v in result.edges()],
            )
    return (
        result, failure, fired, list(map(int, graph)),
        graph.has_edge(nodes[0], nodes[2]), graph.has_edge(nodes[0], nodes[0]),
    )


@needs_nx
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize("input_kind", ["native", "networkx"])
@pytest.mark.parametrize("label_kind", ["int-subclass", "custom"])
@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("mutation", ["edge", "error", "resize", "self-loop"])
def test_core_number_node_callbacks_preserve_live_input(
    graph_type, input_kind, label_kind, warm, mutation
):
    args = (graph_type, input_kind, label_kind, warm, mutation, "core_number")
    expected = _core_node_callback_outcome(nx, *args)
    actual = _core_node_callback_outcome(fnx, *args)
    assert expected[2] is True, "the oracle must exercise the callback"
    assert actual == expected


@needs_nx
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize("input_kind", ["native", "networkx"])
@pytest.mark.parametrize("algorithm", ["k_core", "k_shell", "k_crust", "k_corona"])
def test_core_family_node_callbacks_use_the_mutated_decomposition(
    graph_type, input_kind, algorithm
):
    args = (graph_type, input_kind, "int-subclass", False, "edge", algorithm)
    expected = _core_node_callback_outcome(nx, *args)
    actual = _core_node_callback_outcome(fnx, *args)
    assert expected[1] is None
    assert expected[2] is True
    assert expected[4] is True
    assert actual == expected


@needs_nx
@pytest.mark.parametrize("labels", [[0, 1, 2], ["a", "b", "c"], [(0,), (1,), (2,)]])
def test_core_number_passive_labels_keep_native_kernel(monkeypatch, labels):
    graph = fnx.Graph(zip(labels, labels[1:]))
    expected = nx.core_number(nx.Graph(zip(labels, labels[1:])))

    def reject_live_path(*args, **kwargs):
        raise AssertionError("passive labels must retain the native kernel")

    monkeypatch.setattr(fnx, "_core_number_inproc", reject_live_path)
    assert fnx.core_number(graph) == expected


@needs_nx
@pytest.mark.parametrize("orientation", ["in", "out", "both"])
def test_directed_core_numbers_on_a_hub_with_a_dense_core(orientation):
    # Reverse the incident-edge insertion order relative to vertex insertion.
    # Removing each leaf from the hub row used to search the row from its head.
    leaves = range(4, 1028)
    edges = [(u, v) for u in range(4) for v in range(4) if u != v]
    for leaf in reversed(leaves):
        if orientation in ("out", "both"):
            edges.append((0, leaf))
        if orientation in ("in", "both"):
            edges.append((leaf, 0))

    reference = nx.DiGraph()
    reference.add_nodes_from(range(1029))
    reference.add_edges_from(edges)
    native = fnx.DiGraph()
    native.add_nodes_from(reference)
    native.add_edges_from(edges)
    expected = list(nx.core_number(reference, backend="networkx").items())
    assert dict(expected) == {
        **dict.fromkeys(range(4), 6),
        **dict.fromkeys(leaves, 2 if orientation == "both" else 1),
        1028: 0,
    }
    assert list(fnx.core_number(native).items()) == expected
    assert list(nx.core_number(reference, backend="franken_networkx").items()) == expected
