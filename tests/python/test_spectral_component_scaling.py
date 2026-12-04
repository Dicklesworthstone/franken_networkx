"""Exact spectral scores without a global dense matrix for disconnected graphs."""

from __future__ import annotations

import math
import random

import franken_networkx as fnx
import networkx as nx
import pytest

np = pytest.importorskip("numpy")
sla = pytest.importorskip("scipy.linalg")


def _disconnected_pair(seed):
    rng = random.Random(seed)
    labels = [("component", i % 8, i // 8) for i in range(96)]
    graphs = fnx.Graph(), nx.Graph()
    for graph in graphs:
        graph.add_nodes_from(labels)
    for component in range(8):
        nodes = labels[component::8]
        edges = list(zip(nodes, nodes[1:]))
        edges.extend(
            (u, v)
            for i, u in enumerate(nodes)
            for v in nodes[i:]
            if rng.random() < 0.18
        )
        for index, (u, v) in enumerate(edges):
            for graph in graphs:
                graph.add_edge(u, v, weight=(-3 if index % 2 else 4), payload=[seed])
    return graphs


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("normalized", [False, True])
def test_disconnected_spectral_scores_match_networkx(seed, normalized):
    graph, reference = _disconnected_pair(seed)
    expected = nx.subgraph_centrality(reference, normalized=normalized)
    actual = fnx.subgraph_centrality(graph, normalized=normalized)
    assert list(actual) == list(reference)
    assert all(type(value) is float for value in actual.values())
    assert actual == pytest.approx(expected, rel=1e-11, abs=1e-11)
    assert fnx.estrada_index(graph) == pytest.approx(nx.estrada_index(reference), rel=1e-11)


def test_normalization_uses_the_largest_component_eigenvalue():
    graph = fnx.Graph()
    sizes = (2, 5, 11, 16)
    nodes = [(component, i) for i in range(16) for component, size in enumerate(sizes) if i < size]
    graph.add_nodes_from(nodes)
    graph.add_nodes_from(range(64))
    graph.add_edge(0, 0)
    for component, size in enumerate(sizes):
        graph.add_edges_from(
            ((component, i), (component, j))
            for i in range(size)
            for j in range(i + 1, size)
        )
    actual = fnx.subgraph_centrality(graph, normalized=True)
    for component, size in enumerate(sizes):
        expected = (math.exp(size - 16) + (size - 1) * math.exp(-16)) / size
        for i in range(size):
            assert actual[component, i] == pytest.approx(expected, rel=1e-11)
    assert actual[0] == pytest.approx(math.exp(-14), rel=1e-11)
    assert actual[1] == pytest.approx(math.exp(-15), rel=1e-11)
    assert list(actual) == list(graph)


@pytest.mark.parametrize("metric", ["centrality", "normalized", "estrada"])
def test_thousands_of_small_components_bound_dense_allocations(monkeypatch, metric):
    graph = fnx.Graph()
    pairs = 1000
    isolates = 512
    graph.add_nodes_from(range(2 * pairs + isolates))
    graph.add_edges_from((2 * i, 2 * i + 1) for i in range(pairs))
    graph.add_edge(2 * pairs, 2 * pairs)

    # An O(n) result must not require an n-by-n intermediate. Check the actual
    # NumPy allocation boundary, so the old dense route fails before allocating.
    for name in ("zeros", "full"):
        original = getattr(np, name)

        def bounded_array(shape, *args, _original=original, **kwargs):
            if isinstance(shape, tuple) and len(shape) == 2:
                assert max(shape) <= 2, f"unexpected dense allocation {shape}"
            return _original(shape, *args, **kwargs)

        monkeypatch.setattr(np, name, bounded_array)

    if metric == "estrada":
        expected = 2 * pairs * math.cosh(1) + isolates - 1 + math.e
        assert fnx.estrada_index(graph) == pytest.approx(expected, rel=1e-12)
    else:
        normalized = metric == "normalized"
        actual = fnx.subgraph_centrality(graph, normalized=normalized)
        scale = math.exp(-1) if normalized else 1.0
        assert len(actual) == len(graph)
        assert actual[0] == pytest.approx(math.cosh(1) * scale, rel=1e-12)
        assert actual[2 * pairs] == pytest.approx(math.e * scale, rel=1e-12)
        assert actual[2 * pairs + 1] == pytest.approx(scale, rel=1e-12)


@pytest.mark.parametrize("normalized", [False, True])
def test_literal_none_attributes_preserve_existing_dense_semantics(normalized):
    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edges_from([(0, 1), (2, 3), (4, 4), (5, 5), (6, 7)])
    graph[0][1][None] = 0
    graph[2][3][None] = -3
    graph[4][4][None] = 0
    graph[5][5][None] = float("nan")
    graph[6][7]["weight"] = 0
    # FNX's existing weight=None exporter observes literal None keys. Its
    # string-weight behavior differs from NetworkX on zero-weight edges; this
    # optimization preserves that existing behavior rather than changing it.
    matrix = fnx.to_numpy_array(graph, weight=None)
    matrix[np.nonzero(matrix)] = 1
    values, vectors = sla.eigh(matrix)
    expected = (vectors ** 2) @ np.exp(values - values[-1] if normalized else values)
    actual = fnx.subgraph_centrality(graph, normalized=normalized)
    assert list(actual.values()) == pytest.approx(expected, rel=1e-12, abs=1e-12)
    assert fnx.estrada_index(graph) == pytest.approx(float(np.exp(values).sum()), rel=1e-12)


def test_all_components_are_snapshotted_before_the_first_eigensolve(monkeypatch):
    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edges_from([(0, 1), (2, 3)])
    original = sla.eigh
    calls = []

    def mutate_after_snapshot(matrix, *args, **kwargs):
        calls.append(matrix.shape)
        if len(calls) == 1:
            graph.remove_edge(2, 3)
            graph.add_edge(70, 71)
        return original(matrix, *args, **kwargs)

    monkeypatch.setattr(sla, "eigh", mutate_after_snapshot)
    actual = fnx.subgraph_centrality(graph)
    assert actual[2] == pytest.approx(math.cosh(1), rel=1e-12)
    assert actual[70] == pytest.approx(1.0)


def test_custom_normalization_retains_one_truthiness_callback(monkeypatch):
    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edges_from([(0, 1), (2, 3)])
    events = []
    original = sla.eigh

    class Normalized:
        def __bool__(self):
            events.append("bool")
            return True

    def solve(matrix, *args, **kwargs):
        events.append(("solve", matrix.shape))
        return original(matrix, *args, **kwargs)

    monkeypatch.setattr(sla, "eigh", solve)
    actual = fnx.subgraph_centrality(graph, normalized=Normalized())
    assert events == [("solve", (80, 80)), "bool"]
    assert actual[0] == pytest.approx(math.cosh(1) / math.e, rel=1e-12)


def test_strict_underflow_mode_retains_the_global_normalization_path(monkeypatch):
    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edges_from([(0, 1), (2, 3)])
    original = sla.eigh
    shapes = []

    def solve(matrix, *args, **kwargs):
        shapes.append(matrix.shape)
        return original(matrix, *args, **kwargs)

    monkeypatch.setattr(sla, "eigh", solve)
    with np.errstate(under="raise"):
        actual = fnx.subgraph_centrality(graph, normalized=True)
    assert shapes == [(80, 80)]
    assert actual[0] == pytest.approx(math.cosh(1) / math.e, rel=1e-12)


def test_component_discovery_does_not_introduce_private_adjacency_reads(monkeypatch):
    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edges_from([(0, 1), (2, 3)])

    def unexpected_adjacency_read(self):
        raise AssertionError("dense spectral export does not read _adj")

    monkeypatch.setattr(fnx.Graph, "_adj", property(unexpected_adjacency_read))
    actual = fnx.subgraph_centrality(graph)
    assert actual[0] == pytest.approx(math.cosh(1), rel=1e-12)
    assert fnx.estrada_index(graph) == pytest.approx(76 + 4 * math.cosh(1), rel=1e-12)


def test_custom_none_weight_metaclass_is_not_compared_during_admission():
    events = []

    class NumericType(type):
        __hash__ = type.__hash__

        def __eq__(cls, other):
            events.append("class equality")
            return False

    class NumericValue(metaclass=NumericType):
        def __float__(self):
            events.append("float")
            return 0.0

    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edge(0, 1)
    graph[0][1][None] = NumericValue()
    events.clear()
    actual = fnx.subgraph_centrality(graph)
    assert actual[0] == 1.0
    assert events == ["float", "float"]


def test_estrada_aggregate_overflow_obeys_numpy_error_policy(monkeypatch):
    graph = fnx.Graph()
    graph.add_nodes_from(range(80))
    graph.add_edges_from([(0, 1), (2, 3), (4, 5)])
    # Finite component traces can overflow only when summed. Supply the
    # spectrum of a near-overflow clique at the LAPACK boundary to exercise
    # that policy without constructing three enormous complete graphs.
    monkeypatch.setattr(np.linalg, "eigvalsh", lambda matrix: np.array([-1.0, 709.0]))
    with np.errstate(over="raise"):
        with pytest.raises(FloatingPointError, match="overflow"):
            fnx.estrada_index(graph)


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("metric", ["subgraph_centrality", "estrada_index"])
def test_unsupported_graph_types_preserve_networkx_errors(graph_type, metric):
    messages = []
    for library in (nx, fnx):
        graph = getattr(library, graph_type)()
        graph.add_nodes_from(range(80))
        with pytest.raises(library.NetworkXNotImplemented) as error:
            getattr(library, metric)(graph)
        messages.append(str(error.value))
    assert messages[0] == messages[1]


def test_overflow_propagation_and_stable_normalization(monkeypatch):
    graph = fnx.complete_graph(711)
    graph.add_node("isolate")
    original = sla.eigh
    shapes = []

    def record_solve(matrix, *args, **kwargs):
        shapes.append(matrix.shape)
        return original(matrix, *args, **kwargs)

    monkeypatch.setattr(sla, "eigh", record_solve)
    with np.errstate(over="ignore", invalid="ignore"):
        actual = fnx.subgraph_centrality(graph)
    assert shapes == [(712, 712)]
    assert math.isnan(actual["isolate"])
    assert math.isinf(actual[0])
    normalized = fnx.subgraph_centrality(graph, normalized=True)
    assert normalized[0] == pytest.approx(1 / 711, rel=1e-10)
    assert normalized["isolate"] == pytest.approx(math.exp(-710), rel=1e-10, abs=0)

