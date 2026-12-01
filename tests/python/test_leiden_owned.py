"""Owned Leiden phases, modularity invariants, and public API boundaries."""

import inspect
import math
import random
from dataclasses import dataclass
from fractions import Fraction

import franken_networkx as fnx
import networkx as nx
import pytest

from franken_networkx import _leiden


@dataclass(frozen=True)
class _Node:
    value: int


def _canonical(partition):
    return frozenset(frozenset(block) for block in partition)


_HAS_METRICS = "metric" in inspect.signature(fnx.community.leiden_communities).parameters


def _modularity_call(name, graph, **options):
    if _HAS_METRICS:
        options.setdefault("metric", "modularity")
    return getattr(fnx.community, name)(graph, **options)


def _modularity_communities(graph, **options):
    return _modularity_call("leiden_communities", graph, **options)


def _modularity_partitions(graph, **options):
    return _modularity_call("leiden_partitions", graph, **options)


def _result(name, graph, **options):
    result = _modularity_call(name, graph, **options)
    return list(result)[-1] if name == "leiden_partitions" else result


def _articulation_graph():
    graph = nx.Graph()
    graph.add_nodes_from(range(12))
    graph.add_weighted_edges_from(
        [(0, 1, 2), (0, 4, 2), (1, 2, 1), (1, 3, 1), (4, 5, 1), (4, 6, 1)]
    )
    graph.add_edges_from((u, v, {"weight": 1}) for u in range(7, 12) for v in range(u + 1, 12))
    graph.add_edges_from((0, node, {"weight": 1}) for node in range(7, 12))
    degrees = dict(graph.degree(weight="weight"))
    graph.add_edges_from((node, node, {"weight": (10 - degrees[node]) / 2}) for node in graph)
    return graph


@pytest.mark.parametrize("name", ["leiden_communities", "leiden_partitions"])
@pytest.mark.parametrize("graph_type", [nx.Graph, nx.MultiGraph, fnx.Graph, fnx.MultiGraph])
@pytest.mark.parametrize("weight", ["weight", "strength", None])
def test_separated_cliques_keep_custom_labels_and_isolated_nodes(name, graph_type, weight):
    nodes = [_Node(index) for index in range(10)]
    graph = graph_type()
    graph.add_nodes_from(nodes)
    for group in (nodes[:4], nodes[4:9]):
        for index, node in enumerate(group):
            for neighbor in group[index + 1:]:
                attributes = {"weight": 1, "strength": Fraction(3, 2)}
                graph.add_edge(node, neighbor, **attributes)
                if graph.is_multigraph():
                    graph.add_edge(node, neighbor, **attributes)
    result = _result(name, graph, weight=weight, seed=13)
    assert _canonical(result) == _canonical([set(nodes[:4]), set(nodes[4:9]), {nodes[9]}])
    assert all(any(node is original for original in nodes) for block in result for node in block)


def test_refinement_repairs_articulation_partition_and_improves_modularity():
    graph = _articulation_graph()
    resolution = Fraction(6, 35)
    disconnected = [{1, 2, 3, 4, 5, 6}, {0, 7, 8, 9, 10, 11}]
    assert not nx.is_connected(graph.subgraph(disconnected[0]))
    assert nx.community.modularity(graph, disconnected, resolution=resolution) == pytest.approx(Fraction(89, 105))

    partitions = list(_modularity_partitions(graph, resolution=resolution, seed=0))
    expected = [{1, 2, 3}, {4, 5, 6}, {0, 7, 8, 9, 10, 11}]
    assert _canonical(partitions[-1]) == _canonical(expected)
    assert all(nx.is_connected(graph.subgraph(block)) for level in partitions for block in level)
    assert nx.community.modularity(graph, partitions[-1], resolution=resolution) == pytest.approx(Fraction(73, 84))


def test_refined_quotient_preserves_weight_loops_and_coarse_membership():
    graph = _articulation_graph()
    labels, level = _leiden._snapshot(graph, "weight")
    assert labels == list(range(12))
    assert level.total_weight == 60
    assert level.degrees == [10] * 12
    refined = [{1, 2, 3}, {4, 5, 6}, {0, 7, 8, 9, 10, 11}]
    coarse = [refined[0] | refined[1], refined[2]]
    quotient, membership = _leiden._aggregate(level, refined, coarse)
    assert quotient.total_weight == 60
    assert quotient.loops == [14, 14, 28]
    assert quotient.degrees == [30, 30, 60]
    assert quotient.adjacency == [{2: 2}, {2: 2}, {0: 2, 1: 2}]
    assert quotient.members == refined
    assert membership == [0, 0, 1]

    # Splitting either star out of its inherited coarse block gains 3/140 Q.
    # No original individual node could make that improving move.
    merge_score = _leiden._delta(quotient, 0, 30, 30, Fraction(6, 35))
    assert -merge_score / quotient.total_weight == pytest.approx(Fraction(3, 140))
    moved = _leiden._fast_local_move(quotient, membership, Fraction(6, 35), random.Random(0))
    assert _canonical(moved) == _canonical([{0}, {1}, {2}])


@pytest.mark.parametrize("seed", [0, 1, 7, 42])
def test_public_levels_are_nested_connected_and_modularity_nondecreasing(seed):
    graph = nx.path_graph(32)
    levels = list(_modularity_partitions(graph, resolution=0.1, seed=seed))
    assert len(levels) >= 2
    previous = [{node} for node in graph]
    previous_score = nx.community.modularity(graph, previous, resolution=0.1)
    for partition in levels:
        assert len(partition) < len(previous)
        assert all(partition)
        assert set().union(*partition) == set(graph)
        assert sum(map(len, partition)) == len(graph)
        assert all(nx.is_connected(graph.subgraph(block)) for block in partition)
        assert all(any(block <= larger for larger in partition) for block in previous)
        score = nx.community.modularity(graph, partition, resolution=0.1)
        assert score >= previous_score - 1e-14
        previous, previous_score = partition, score


def test_snapshot_occurs_on_first_advance_and_yielded_sets_are_independent():
    graph = nx.path_graph(32)
    iterator = _modularity_partitions(graph, resolution=0.1, seed=0)
    graph.add_node("added before first advance")
    expected = list(_modularity_partitions(graph, resolution=0.1, seed=0))
    first = next(iterator)
    assert _canonical(first) == _canonical(expected[0])
    assert {"added before first advance"} in first
    assert len(expected) > 1
    for block in first:
        block.clear()
    graph.clear()
    assert [_canonical(level) for level in iterator] == [_canonical(level) for level in expected[1:]]


@pytest.mark.parametrize("max_level", [1, 2, 3, None])
def test_max_level_limits_public_refined_contractions(max_level):
    graph = nx.path_graph(32)
    levels = list(_modularity_partitions(graph, resolution=0.1, seed=0))
    position = -1 if max_level is None else min(max_level, len(levels)) - 1
    result = _modularity_communities(graph, resolution=0.1, max_level=max_level, seed=0)
    assert _canonical(result) == _canonical(levels[position])


@pytest.mark.parametrize("max_level", [0, -1, -100])
def test_nonpositive_max_level_is_rejected(max_level):
    with pytest.raises(ValueError, match="positive integer or None"):
        _modularity_communities(nx.path_graph(2), max_level=max_level)


def test_noninteger_max_level_retains_islice_validation():
    with pytest.raises(ValueError, match="islice"):
        _modularity_communities(nx.path_graph(2), max_level=1.5)


@pytest.mark.parametrize("name", ["leiden_communities", "leiden_partitions"])
@pytest.mark.parametrize("graph_type", [nx.DiGraph, nx.MultiDiGraph, fnx.DiGraph, fnx.MultiDiGraph])
def test_directed_graph_seed_validation_matches_installed_contract(name, graph_type):
    if _HAS_METRICS:
        with pytest.raises(ValueError):
            getattr(fnx.community, name)(graph_type(), seed=object())
    else:
        with pytest.raises(nx.NetworkXNotImplemented, match="directed"):
            getattr(fnx.community, name)(graph_type(), seed=object())


def test_seed_resolution_occurs_when_iterator_is_created():
    with pytest.raises(ValueError):
        _modularity_partitions(nx.Graph(), seed=object())


def test_seed_is_repeatable_and_integer_seed_does_not_mutate_global_random():
    graph = nx.karate_club_graph()
    before = random.getstate()
    first = list(_modularity_partitions(graph, seed=314))
    assert random.getstate() == before
    second = list(_modularity_partitions(graph, seed=314))
    assert [_canonical(level) for level in first] == [_canonical(level) for level in second]
    supplied = random.Random(314)
    state = supplied.getstate()
    third = list(_modularity_partitions(graph, seed=supplied))
    assert supplied.getstate() != state
    assert [_canonical(level) for level in first] == [_canonical(level) for level in third]


@pytest.mark.parametrize("seed_factory", ["default_rng", "RandomState"])
def test_numpy_random_sources_are_supported(seed_factory):
    import numpy as np

    graph = nx.path_graph(16)
    factory = getattr(np.random, seed_factory)
    first = _modularity_communities(graph, seed=factory(19))
    second = _modularity_communities(graph, seed=factory(19))
    assert _canonical(first) == _canonical(second)


@pytest.mark.parametrize("value", [-1, math.inf, -math.inf, math.nan, "1", 1j, None])
@pytest.mark.parametrize("name", ["leiden_communities", "leiden_partitions"])
def test_invalid_edge_weights_are_rejected(name, value):
    graph = nx.Graph()
    graph.add_edge("a", "b", weight=value)
    with pytest.raises(nx.NetworkXError, match="finite nonnegative"):
        _result(name, graph, seed=0)


@pytest.mark.parametrize("resolution", [0, -1, math.inf, -math.inf, math.nan, "1", 1j, None])
def test_invalid_resolution_is_rejected(resolution):
    with pytest.raises(nx.NetworkXError, match="finite positive"):
        _modularity_communities(nx.path_graph(3), resolution=resolution)


@pytest.mark.parametrize("weights", [(1e308,), (9e307, 9e307)])
def test_nonfinite_total_degree_is_reported(weights):
    graph = nx.MultiGraph()
    for weight in weights:
        graph.add_edge(0, 1, weight=weight)
    with pytest.raises(nx.NetworkXError, match="not finite"):
        _modularity_communities(graph)


def test_nonfinite_modularity_arithmetic_is_reported():
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=1e100)
    with pytest.raises(nx.NetworkXError, match="arithmetic is not finite"):
        _modularity_communities(graph, resolution=1e300)


def test_subtract_max_refinement_handles_large_finite_scores():
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=1e100)
    assert _modularity_communities(graph, seed=0) == [{0, 1}]


def test_unweighted_mode_ignores_stored_weight_values():
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=math.nan)
    graph.add_edge(1, 2, weight=-10)
    graph.add_edge(0, 2, weight="unweighted")
    assert _modularity_communities(graph, weight=None, seed=0) == [{0, 1, 2}]


@pytest.mark.parametrize("graph_type", [nx.Graph, nx.MultiGraph, fnx.Graph, fnx.MultiGraph])
@pytest.mark.parametrize("empty", [False, True])
def test_zero_total_weight_yields_singletons_once(graph_type, empty):
    graph = graph_type()
    if not empty:
        graph.add_nodes_from(range(4))
        graph.add_edge(0, 1, weight=0)
        graph.add_edge(2, 2, weight=0)
    expected = [{node} for node in graph]
    assert list(_modularity_partitions(graph, seed=0)) == [expected]
    assert _modularity_communities(graph, seed=0) == expected


def test_loops_count_twice_in_degree_and_can_prevent_merging():
    graph = nx.Graph()
    graph.add_edge(0, 0, weight=2)
    graph.add_edge(0, 1, weight=1)
    assert _modularity_communities(graph, resolution=2, seed=0) == [{0}, {1}]
    assert list(_modularity_partitions(nx.path_graph(2), seed=0)) == [[{0, 1}]]


class _ScriptedRandom(random.Random):
    def __init__(self, draws):
        super().__init__(0)
        self.draws = iter(draws)
        self.calls = 0

    def shuffle(self, sequence):
        pass

    def random(self):
        self.calls += 1
        return next(self.draws)


def test_refinement_randomly_permits_staying_and_retries_failed_contraction():
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=0.001)
    _, level = _leiden._snapshot(graph, "weight")
    assert _leiden._refine(level, [{0, 1}], 1, _ScriptedRandom([0])) == [{0, 1}]
    assert _leiden._refine(level, [{0, 1}], 1, _ScriptedRandom([0.99, 0.99])) == [{0}, {1}]
    rng = _ScriptedRandom([0.99, 0.99, 0])
    assert list(_modularity_partitions(graph, seed=rng)) == [[{0, 1}]]
    assert rng.calls == 3


def test_repeated_staying_is_reported_as_nonprogress_not_convergence():
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=1e-100)
    rng = _ScriptedRandom([0.75] * 128)
    with pytest.raises(nx.NetworkXError, match="no progress after 64 attempts"):
        list(_modularity_partitions(graph, seed=rng))
    assert rng.calls == 128


@pytest.mark.parametrize("seed", [0, 1, 7, 42])
def test_tiny_weight_graph_progresses_with_normal_random_seeds(seed):
    graph = nx.Graph()
    graph.add_edge(0, 1, weight=1e-100)
    assert _modularity_communities(graph, seed=seed) == [{0, 1}]


def _metric_graph(graph_type):
    graph = graph_type()
    graph.add_nodes_from(range(8))
    graph.add_weighted_edges_from([
        (0, 1, 4), (1, 2, 6), (2, 0, 8),
        (3, 4, 5), (4, 5, 7), (5, 3, 9),
        (2, 3, 0.125), (4, 0, 0.25), (0, 0, 0.75), (5, 5, 0.5),
    ])
    if graph.is_directed():
        graph.add_weighted_edges_from([(1, 0, 1), (3, 5, 2), (4, 3, 3)])
    if graph.is_multigraph():
        graph.add_weighted_edges_from([(0, 1, 2), (4, 5, 3), (0, 0, 0.25)])
    return graph


def _matrix_quality(graph, partition, metric, resolution):
    """Independent ordered-pair definition, including both loop incidences."""
    nodes = list(graph)
    matrix = {u: dict.fromkeys(nodes, 0.0) for u in nodes}
    for u, v, data in graph.edges(data=True):
        value = data.get("weight", 1)
        matrix[u][v] += value
        if not graph.is_directed():
            matrix[v][u] += value
    if metric == "cpm":
        return math.fsum(
            matrix[u][v] - resolution
            for block in partition for u in block for v in block
        )
    outgoing = {u: math.fsum(matrix[u].values()) for u in nodes}
    incoming = {v: math.fsum([matrix[u][v] for u in nodes]) for v in nodes}
    total = math.fsum(outgoing.values())
    return math.fsum(
        matrix[u][v] / total - resolution * (outgoing[u] / total) * (incoming[v] / total)
        for block in partition for u in block for v in block
    )


def _assert_metric_levels(graph, levels, metric, resolution):
    reference = (
        nx.MultiDiGraph() if graph.is_directed() and graph.is_multigraph()
        else nx.DiGraph() if graph.is_directed()
        else nx.MultiGraph() if graph.is_multigraph() else nx.Graph()
    )
    reference.add_nodes_from(graph)
    reference.add_edges_from(graph.edges(data=True))
    previous = [{node} for node in graph]
    previous_score = _matrix_quality(reference, previous, metric, resolution)
    connected = nx.is_weakly_connected if graph.is_directed() else nx.is_connected
    for partition in levels:
        assert partition
        assert set().union(*partition) == set(graph)
        assert sum(map(len, partition)) == len(graph)
        assert all(connected(reference.subgraph(block)) for block in partition)
        assert all(any(block <= larger for larger in partition) for block in previous)
        score = _matrix_quality(reference, partition, metric, resolution)
        if metric == "modularity":
            assert score == pytest.approx(
                nx.community.modularity(reference, partition, resolution=resolution)
            )
        assert score >= previous_score - 1e-12
        previous, previous_score = partition, score


@pytest.mark.parametrize("graph_type", [
    nx.Graph, nx.MultiGraph, nx.DiGraph, nx.MultiDiGraph,
    fnx.Graph, fnx.MultiGraph, fnx.DiGraph, fnx.MultiDiGraph,
])
@pytest.mark.parametrize("metric", ["modularity", "cpm"])
@pytest.mark.parametrize("seed", [0, 17])
def test_metric_levels_cover_loops_parallel_arcs_and_isolated_nodes(graph_type, metric, seed):
    # Exercise the new owned implementation even with the older NetworkX API.
    graph = _metric_graph(graph_type)
    resolution = 0.3
    levels = list(fnx.community._leiden_partitions_with_metrics(
        graph, metric=metric, resolution=resolution, seed=seed, theta=0.2
    ))
    assert levels
    _assert_metric_levels(graph, levels, metric, resolution)
    final = fnx.community._leiden_communities_with_metrics(
        graph, metric=metric, resolution=resolution, seed=seed, theta=0.2
    )
    assert _canonical(final) == _canonical(levels[-1])
    assert {6} in final and {7} in final


@pytest.mark.parametrize("graph_type", [nx.Graph, nx.MultiGraph, nx.DiGraph, nx.MultiDiGraph])
@pytest.mark.parametrize("metric", ["modularity", "cpm"])
def test_metric_merge_gain_and_quotient_match_independent_objective(graph_type, metric):
    graph = _metric_graph(graph_type)
    _, level = _leiden._snapshot(
        graph, "weight", directed=graph.is_directed(), metric=metric, theta=0.7
    )
    groups = [{0, 1, 2}, {3, 4}, {5, 6, 7}]
    resolution = 0.4
    before = _matrix_quality(graph, groups, metric, resolution)
    after = _matrix_quality(graph, [groups[0] | groups[1], groups[2]], metric, resolution)
    between = math.fsum(
        weight for node in groups[0] for neighbor, weight in level.adjacency[node].items()
        if neighbor in groups[1]
    )
    delta = _leiden._delta(
        level, between, _leiden._group_mass(level, groups[0]),
        _leiden._group_mass(level, groups[1]), resolution,
    )
    scale = (
        1 / level.total_weight if metric == "modularity"
        else 1 if graph.is_directed() else 2
    )
    assert delta * scale == pytest.approx(after - before, abs=1e-12)

    quotient, membership = _leiden._aggregate(level, groups, [set(graph)])
    assert quotient.members == groups
    assert quotient.metric == metric and quotient.theta == 0.7
    assert quotient.total_weight == level.total_weight
    assert membership == [0, 0, 0]
    assert sum(quotient.degrees) == pytest.approx(sum(level.degrees))
    if graph.is_directed():
        assert quotient.degrees == pytest.approx([
            sum(graph.out_degree(node, weight="weight") for node in block)
            for block in groups
        ])
        assert quotient.in_degrees == pytest.approx([
            sum(graph.in_degree(node, weight="weight") for node in block)
            for block in groups
        ])
    quotient_delta = _leiden._delta(
        quotient, quotient.adjacency[0].get(1, 0),
        _leiden._node_mass(quotient, 0), _leiden._node_mass(quotient, 1), resolution,
    )
    assert quotient_delta * scale == pytest.approx(after - before, abs=1e-12)


@pytest.mark.parametrize("metric", ["modularity", "cpm"])
def test_directed_metric_is_invariant_under_transposition_and_parallel_weight_sum(metric):
    graph = _metric_graph(nx.MultiDiGraph)
    reverse = nx.MultiDiGraph()
    reverse.add_nodes_from(graph)
    reverse.add_edges_from((v, u, dict(data)) for u, v, data in graph.edges(data=True))
    summed = nx.DiGraph()
    summed.add_nodes_from(graph)
    for u, v, data in graph.edges(data=True):
        if summed.has_edge(u, v):
            summed[u][v]["weight"] += data["weight"]
        else:
            summed.add_edge(u, v, **data)
    snapshots = [
        _leiden._snapshot(candidate, "weight", directed=True, metric=metric)[1]
        for candidate in (graph, reverse, summed)
    ]
    original, transposed, combined = snapshots
    assert original.adjacency == transposed.adjacency == combined.adjacency
    assert original.loops == transposed.loops == combined.loops
    assert original.degrees == transposed.in_degrees == combined.degrees
    assert original.in_degrees == transposed.degrees == combined.in_degrees
    partition = [{0, 1, 2}, {3, 4, 5}, {6}, {7}]
    scores = [_matrix_quality(candidate, partition, metric, 0.3)
              for candidate in (graph, reverse, summed)]
    assert scores == pytest.approx([scores[0]] * 3)
    for candidate in (graph, reverse, summed):
        levels = list(fnx.community._leiden_partitions_with_metrics(
            candidate, metric=metric, resolution=0.3, seed=7, theta=0.1
        ))
        _assert_metric_levels(candidate, levels, metric, 0.3)


def test_cpm_default_and_modularity_are_distinct_quality_objectives():
    graph = nx.complete_graph(6)
    assert fnx.community._leiden_communities_with_metrics(graph, seed=0) == [
        {node} for node in graph
    ]
    assert fnx.community._leiden_communities_with_metrics(
        graph, metric="modularity", seed=0
    ) == [set(graph)]
    directed = nx.DiGraph(graph)
    assert fnx.community._leiden_communities_with_metrics(directed, seed=0) == [
        {node} for node in graph
    ]


def test_temperature_controls_refinement_probabilities():
    cold = _leiden._choose_refinement([(0, 0.0), (1, 1.0)], _ScriptedRandom([0.9]), 0.01)
    warm = _leiden._choose_refinement([(0, 0.0), (1, 1.0)], _ScriptedRandom([0.9]), 10)
    assert cold == 1
    assert warm == 0


@pytest.mark.parametrize("name", ["_leiden_communities_with_metrics", "_leiden_partitions_with_metrics"])
@pytest.mark.parametrize("theta", [0, -1, math.inf, math.nan, None, "0.1"])
def test_metric_api_rejects_invalid_temperature(name, theta):
    with pytest.raises(nx.NetworkXError, match="theta must be a finite positive"):
        result = getattr(fnx.community, name)(nx.path_graph(3), theta=theta)
        if name.endswith("partitions_with_metrics"):
            list(result)


@pytest.mark.parametrize("metric", ["CPM", "quality", None])
def test_metric_api_rejects_unsupported_quality_name(metric):
    with pytest.raises(nx.NetworkXError, match="only supports metrics"):
        fnx.community._leiden_communities_with_metrics(nx.path_graph(3), metric=metric)


@pytest.mark.parametrize("metric", ["modularity", "cpm"])
def test_directed_metric_snapshot_is_lazy_and_public_levels_are_independent(metric):
    graph = nx.path_graph(32, create_using=nx.DiGraph)
    iterator = fnx.community._leiden_partitions_with_metrics(
        graph, metric=metric, resolution=0.05, seed=0
    )
    graph.add_node("before")
    expected = list(fnx.community._leiden_partitions_with_metrics(
        graph, metric=metric, resolution=0.05, seed=0
    ))
    first = next(iterator)
    assert _canonical(first) == _canonical(expected[0])
    assert {"before"} in first
    assert len(expected) > 1
    first.clear()
    graph.clear()
    assert [_canonical(level) for level in iterator] == [
        _canonical(level) for level in expected[1:]
    ]


def test_public_leiden_contract_tracks_installed_networkx_api():
    upstream = getattr(nx.community, "leiden_communities", None)
    upstream_metrics = upstream is not None and "metric" in inspect.signature(upstream).parameters
    assert _HAS_METRICS == upstream_metrics
    for name in ("leiden_communities", "leiden_partitions"):
        parameters = inspect.signature(getattr(fnx.community, name)).parameters
        if _HAS_METRICS:
            assert parameters["metric"].default == "cpm"
            assert parameters["theta"].default == 0.01
            assert parameters["weight"].kind == inspect.Parameter.KEYWORD_ONLY
        else:
            assert "metric" not in parameters and "theta" not in parameters
            assert parameters["weight"].kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
