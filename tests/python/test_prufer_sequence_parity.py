"""Differential + bijection parity for Prüfer sequence encode/decode.

``to_prufer_sequence(T)`` maps a labeled tree on nodes ``0..n-1`` to its
length ``n-2`` Prüfer sequence; ``from_prufer_sequence(seq)`` is the
inverse. Neither had a dedicated test file.

This locks fnx against the real upstream networkx with:

* differential parity for both directions on random labeled trees and
  random sequences,
* the bijection round-trips (``to ∘ from`` and ``from ∘ to`` are
  identities),
* metamorphic invariants independent of the reference — node ``v``
  appears exactly ``deg(v) - 1`` times in the sequence, and the sequence
  length is ``n - 2``,
* hand-computed goldens (star → all-center, path → interior chain), and
* error contracts: non-tree input raises ``NotATree`` and a tree whose
  nodes are not ``0..n-1`` raises ``KeyError`` — in both libraries.

br-r37-c1-srrd2
"""

from __future__ import annotations

import copy
import pickle
import random
from collections import Counter

import pytest
import networkx as nx

import franken_networkx as fnx


def _random_labeled_tree_pair(seed):
    """Build the same random tree on nodes 0..n-1 in fnx and nx."""
    rng = random.Random(seed)
    n = rng.randint(3, 13)
    nodes = list(range(n))
    rng.shuffle(nodes)
    ftree = fnx.Graph()
    ntree = nx.Graph()
    ftree.add_node(nodes[0])
    ntree.add_node(nodes[0])
    for i in range(1, n):
        parent = nodes[rng.randint(0, i - 1)]
        ftree.add_edge(nodes[i], parent)
        ntree.add_edge(nodes[i], parent)
    return ftree, ntree, n


def _edge_set(G):
    return sorted(tuple(sorted(e)) for e in G.edges())


# ---------------------------------------------------------------------------
# Differential parity, both directions.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(60))
def test_to_prufer_sequence_matches_networkx(seed):
    ftree, ntree, n = _random_labeled_tree_pair(seed)
    fs = fnx.to_prufer_sequence(ftree)
    ns = nx.to_prufer_sequence(ntree)
    assert fs == ns, f"seed={seed}: fnx={fs} nx={ns}"
    assert len(fs) == n - 2


@pytest.mark.parametrize("seed", range(60))
def test_from_prufer_sequence_matches_networkx(seed):
    rng = random.Random(seed * 31 + 7)
    k = rng.randint(1, 11)
    n = k + 2
    seq = [rng.randint(0, n - 1) for _ in range(k)]
    ftree = fnx.from_prufer_sequence(list(seq))
    ntree = nx.from_prufer_sequence(list(seq))
    assert _edge_set(ftree) == _edge_set(ntree), f"seed={seed} seq={seq}"
    assert sorted(map(int, ftree.nodes())) == list(range(n))


# ---------------------------------------------------------------------------
# Bijection round-trips.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(60))
def test_tree_roundtrips_through_prufer(seed):
    ftree, _, _ = _random_labeled_tree_pair(seed)
    recovered = fnx.from_prufer_sequence(fnx.to_prufer_sequence(ftree))
    assert _edge_set(recovered) == _edge_set(ftree)


@pytest.mark.parametrize("seed", range(60))
def test_sequence_roundtrips_through_tree(seed):
    rng = random.Random(seed * 17 + 3)
    k = rng.randint(1, 11)
    n = k + 2
    seq = [rng.randint(0, n - 1) for _ in range(k)]
    back = fnx.to_prufer_sequence(fnx.from_prufer_sequence(list(seq)))
    assert back == seq


# ---------------------------------------------------------------------------
# Metamorphic invariant: node v appears deg(v) - 1 times.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(40))
def test_prufer_degree_invariant(seed):
    ftree, _, n = _random_labeled_tree_pair(seed)
    seq = fnx.to_prufer_sequence(ftree)
    counts = Counter(seq)
    for v in range(n):
        assert counts.get(v, 0) == ftree.degree(v) - 1, f"seed={seed} node={v}"


# ---------------------------------------------------------------------------
# Hand-computed goldens.
# ---------------------------------------------------------------------------


def test_star_graph_golden():
    # star_graph(4): center 0 with leaves 1..4 → Prüfer is [0, 0, 0].
    assert fnx.to_prufer_sequence(fnx.star_graph(4)) == [0, 0, 0]
    assert _edge_set(fnx.from_prufer_sequence([0, 0, 0])) == [
        (0, 1), (0, 2), (0, 3), (0, 4)
    ]


def test_path_graph_golden():
    # path 0-1-2-3-4 → Prüfer is the interior chain [1, 2, 3].
    assert fnx.to_prufer_sequence(fnx.path_graph(5)) == [1, 2, 3]
    assert _edge_set(fnx.from_prufer_sequence([1, 2, 3])) == [
        (0, 1), (1, 2), (2, 3), (3, 4)
    ]


# ---------------------------------------------------------------------------
# Error contracts.
# ---------------------------------------------------------------------------


def test_to_prufer_rejects_non_tree_like_networkx():
    fg = fnx.Graph([(0, 1), (1, 2), (2, 0)])
    ng = nx.Graph([(0, 1), (1, 2), (2, 0)])
    with pytest.raises(nx.NotATree):
        fnx.to_prufer_sequence(fg)
    with pytest.raises(nx.NotATree):
        nx.to_prufer_sequence(ng)


def test_to_prufer_rejects_non_contiguous_labels_like_networkx():
    fg = fnx.Graph([(1, 2), (2, 3)])
    ng = nx.Graph([(1, 2), (2, 3)])
    with pytest.raises(KeyError):
        fnx.to_prufer_sequence(fg)
    with pytest.raises(KeyError):
        nx.to_prufer_sequence(ng)


def _prufer_logical_tree(module, graph_type, representation):
    tree = getattr(module, graph_type)([(0, 1), (1, 2), (1, 3), (3, 4)])
    # Mutable metadata sends deepcopy through its complete object-graph route.
    tree.graph["payload"] = []
    if representation == "pickle":
        return pickle.loads(pickle.dumps(tree))
    if representation == "deepcopy":
        return copy.deepcopy(tree)
    if representation in ("subgraph", "edge_subgraph"):
        tree.add_edge(4, 99)
        if representation == "subgraph":
            return tree.subgraph(range(5))
        edges = [(0, 1), (1, 2), (1, 3), (3, 4)]
        if tree.is_multigraph():
            edges = [(source, target, 0) for source, target in edges]
        return tree.edge_subgraph(edges)
    if representation == "copy_view":
        return tree.copy(as_view=True)
    if representation == "undirected_view":
        return tree.to_directed().to_undirected(as_view=True)
    return tree


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("representation", [
    "original", "pickle", "deepcopy", "subgraph", "edge_subgraph",
    "copy_view", "undirected_view",
])
@pytest.mark.parametrize("owner", [fnx, nx], ids=["native", "networkx"])
def test_to_prufer_reads_the_logical_tree(owner, graph_type, representation):
    tree = _prufer_logical_tree(owner, graph_type, representation)
    expected = _prufer_logical_tree(nx, graph_type, representation)
    sequence = fnx.to_prufer_sequence(tree)
    assert sequence == nx.to_prufer_sequence(expected) == [1, 1, 3]
    assert _edge_set(fnx.from_prufer_sequence(sequence)) == _edge_set(expected)
    # Restoring a tree must not freeze an old native snapshot for later queries.
    if representation in ("original", "pickle", "deepcopy"):
        for graph in (tree, expected):
            graph.remove_edge(1, 2)
            graph.add_edge(2, 4)
        assert fnx.to_prufer_sequence(tree) == nx.to_prufer_sequence(expected)


@pytest.mark.parametrize("representation", ["pickle", "deepcopy"])
@pytest.mark.parametrize("defect", ["directed", "singleton", "cycle", "labels"])
def test_to_prufer_logical_storage_keeps_validation_errors(representation, defect):
    outcomes = []
    for owner, encode in ((nx, nx.to_prufer_sequence), (fnx, fnx.to_prufer_sequence)):
        cls = owner.DiGraph if defect == "directed" else owner.Graph
        graph = cls([(0, 1), (1, 2)])
        graph.graph["payload"] = []
        if defect == "singleton":
            graph.remove_nodes_from([1, 2])
        elif defect == "cycle":
            graph.add_edge(2, 0)
        elif defect == "labels":
            graph = owner.relabel_nodes(graph, {0: 3})
        graph = (
            pickle.loads(pickle.dumps(graph))
            if representation == "pickle"
            else copy.deepcopy(graph)
        )
        with pytest.raises(Exception) as error:
            encode(graph)
        outcomes.append((type(error.value), str(error.value)))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("representation", ["original", "pickle", "subgraph"])
@pytest.mark.parametrize("cached", [False, True])
def test_prufer_backend_encodes_logical_trees_and_decodes_sequences(
    graph_type, representation, cached, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    tree = _prufer_logical_tree(nx, graph_type, representation)
    if cached:
        nx.number_connected_components(tree, backend="franken_networkx")
        assert tree.__networkx_cache__["backends"]["franken_networkx"]
    sequence = nx.to_prufer_sequence(tree, backend="franken_networkx")
    assert sequence == nx.to_prufer_sequence(tree) == [1, 1, 3]
    decoded = nx.from_prufer_sequence(sequence, backend="franken_networkx")
    assert isinstance(decoded, fnx.Graph)
    assert _edge_set(decoded) == _edge_set(tree)
