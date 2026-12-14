"""Differential + metamorphic parity for matrix-exponential spectral metrics.

Covers ``communicability_exp`` (G[u][v] = (exp(A))_{uv}),
``subgraph_centrality`` (diagonal of exp(A)) and ``estrada_index``
(trace of exp(A) = sum of eigenvalue exponentials). None had a dedicated
test file.

Locks fnx to upstream networkx across random connected graphs, the
metamorphic trace identity ``estrada_index == sum(subgraph_centrality)``,
and an empty-graph golden. scipy/numpy is warmed first so cold-init
timing/precision noise never enters the comparison.

br-r37-c1-d1nzg
"""

from __future__ import annotations

import math
import random

import pytest
import networkx as nx
import franken_networkx as fnx


@pytest.fixture(scope="module", autouse=True)
def _warm_scipy():
    # Trigger one expm so the first measured call isn't cold.
    fnx.subgraph_centrality(fnx.path_graph(3))
    nx.subgraph_centrality(nx.path_graph(3))


def _connected_pair(seed, p=0.45):
    rng = random.Random(seed)
    n = rng.randint(4, 9)
    p_cur = p
    for _ in range(60):
        fg = fnx.Graph()
        ng = nx.Graph()
        fg.add_nodes_from(range(n))
        ng.add_nodes_from(range(n))
        for u in range(n):
            for v in range(u + 1, n):
                if rng.random() < p_cur:
                    fg.add_edge(u, v)
                    ng.add_edge(u, v)
        if nx.is_connected(ng):
            return fg, ng, n
        p_cur = min(0.9, p_cur + 0.05)
    return None


@pytest.mark.parametrize("seed", range(40))
def test_subgraph_centrality_and_estrada_match_networkx(seed):
    pair = _connected_pair(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, _ = pair
    fsc = fnx.subgraph_centrality(fg)
    nsc = nx.subgraph_centrality(ng)
    assert set(fsc) == set(nsc)
    for k in nsc:
        assert fsc[k] == pytest.approx(nsc[k], rel=1e-6)
    assert fnx.estrada_index(fg) == pytest.approx(nx.estrada_index(ng), rel=1e-6)


@pytest.mark.parametrize("seed", range(40))
def test_communicability_exp_matches_networkx(seed):
    pair = _connected_pair(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, _ = pair
    fc = fnx.communicability_exp(fg)
    nc = nx.communicability_exp(ng)
    for u in nc:
        for v in nc[u]:
            assert fc[u][v] == pytest.approx(nc[u][v], rel=1e-6)


@pytest.mark.parametrize("seed", range(40))
def test_estrada_equals_trace_of_subgraph_centrality(seed):
    # estrada_index = trace(exp(A)) = sum of the diagonal = sum of the
    # subgraph centralities. Holds regardless of the reference.
    pair = _connected_pair(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, _, _ = pair
    assert fnx.estrada_index(fg) == pytest.approx(
        sum(fnx.subgraph_centrality(fg).values()), rel=1e-9
    )


def test_empty_graph_golden():
    # No edges -> A = 0 -> exp(A) = I -> every subgraph centrality is 1 and
    # estrada_index == number of nodes.
    fg = fnx.empty_graph(4)
    ng = nx.empty_graph(4)
    for value in fnx.subgraph_centrality(fg).values():
        assert value == pytest.approx(1.0)
    assert fnx.estrada_index(fg) == pytest.approx(4.0)
    assert fnx.estrada_index(fg) == pytest.approx(nx.estrada_index(ng))


@pytest.mark.parametrize("library", [fnx, nx], ids=["native", "networkx"])
def test_zero_weight_bridges_and_loops_have_no_spectral_walks(library):
    graph = library.Graph()
    graph.add_nodes_from(["isolated", "left", "right", "loop"])
    graph.add_edges_from(
        [
            ("isolated", "left", {"weight": 0.0}),
            ("left", "right", {}),
            ("right", "loop", {"weight": -0.0}),
            ("isolated", "isolated", {"weight": 0}),
            ("loop", "loop", {"weight": -4}),
        ]
    )

    # The binary matrix consists of an isolated node, K2, and one loop.
    # Its exponential has closed-form blocks independent of either library.
    diagonal = {
        "isolated": 1.0,
        "left": math.cosh(1.0),
        "right": math.cosh(1.0),
        "loop": math.e,
    }
    for name in ("communicability", "communicability_exp"):
        result = getattr(fnx, name)(graph)
        for u in graph:
            for v in graph:
                expected = diagonal[u] if u == v else 0.0
                if {u, v} == {"left", "right"}:
                    expected = math.sinh(1.0)
                assert result[u][v] == pytest.approx(expected, abs=1e-12)

    for name in ("subgraph_centrality", "subgraph_centrality_exp"):
        assert getattr(fnx, name)(graph) == pytest.approx(diagonal, abs=1e-12)
    assert fnx.estrada_index(graph) == pytest.approx(sum(diagonal.values()))
    assert fnx.subgraph_centrality(graph, normalized=True) == pytest.approx(
        {node: value / math.e for node, value in diagonal.items()}, abs=1e-12
    )


@pytest.mark.parametrize("library", [fnx, nx], ids=["native", "networkx"])
@pytest.mark.parametrize(
    "attributes",
    [
        {},
        {"weight": 0},
        {"weight": -0.0},
        {"weight": -4.0},
        {"weight": 3.5},
        {None: 0.0},
        {"weight": 0.0, None: 3.0},
    ],
    ids=["missing", "zero", "negative-zero", "negative", "positive", "none-key", "both-keys"],
)
def test_spectral_scores_use_default_weight_before_binarization(library, attributes):
    edges = [
        (0, 1, attributes),
        (1, 2, {"weight": 2}),
        (2, 3, {}),
        (3, 0, {"weight": 0}),
        (0, 0, attributes),
    ]
    graph = library.Graph()
    reference = nx.Graph()
    graph.add_edges_from(edges)
    reference.add_edges_from(edges)

    for name in ("communicability", "communicability_exp"):
        actual = getattr(fnx, name)(graph)
        expected = getattr(nx, name)(reference)
        assert actual.keys() == expected.keys()
        for node in expected:
            assert actual[node] == pytest.approx(expected[node], rel=1e-10, abs=1e-12)

    centrality = fnx.subgraph_centrality(graph)
    assert centrality == pytest.approx(nx.subgraph_centrality(reference), rel=1e-10)
    assert fnx.subgraph_centrality(graph, normalized=True) == pytest.approx(
        nx.subgraph_centrality(reference, normalized=True), rel=1e-10
    )
    assert fnx.subgraph_centrality_exp(graph) == pytest.approx(
        nx.subgraph_centrality_exp(reference), rel=1e-10
    )
    communicability = fnx.communicability_exp(graph)
    assert centrality == pytest.approx(
        {node: communicability[node][node] for node in graph}, rel=1e-10
    )
    assert fnx.estrada_index(graph) == pytest.approx(nx.estrada_index(reference), rel=1e-10)
    assert fnx.estrada_index(graph) == pytest.approx(sum(centrality.values()), rel=1e-10)


@pytest.mark.parametrize("normalized", [False, True])
def test_disconnected_spectral_blocks_preserve_zero_weight_edges(normalized):
    graph = fnx.Graph()
    reference = nx.Graph()
    edges = [
        (0, 1, {"weight": 0}),
        (1, 2, {"weight": 3}),
        (0, 2, {"weight": -3}),
        (3, 4, {}),
        (4, 5, {"weight": 4}),
        (5, 3, {"weight": -2}),
        (6, 6, {"weight": 0}),
        (7, 7, {"weight": -5}),
        (8, 9, {None: 0}),
        (10, 11, {"weight": 0, None: 3}),
    ]
    for target in (graph, reference):
        target.add_nodes_from(range(72))
        target.add_edges_from(edges)

    # This size and disconnected topology exercise the component shortcut,
    # which must build the same binary adjacency as the dense route.
    assert fnx._subgraph_spectral_component_rows(graph, list(graph)) is not None
    actual = fnx.subgraph_centrality(graph, normalized=normalized)
    expected = nx.subgraph_centrality(reference, normalized=normalized)
    assert actual == pytest.approx(expected, rel=1e-10, abs=1e-12)

    index = fnx.estrada_index(graph)
    assert index == pytest.approx(nx.estrada_index(reference), rel=1e-10)
    # The triangle on 3, 4, 5 has the largest eigenvalue, exactly 2.
    assert sum(actual.values()) == pytest.approx(
        index * math.exp(-2) if normalized else index, rel=1e-10
    )
    if not normalized:
        assert fnx.subgraph_centrality_exp(graph) == pytest.approx(expected, rel=1e-10)
