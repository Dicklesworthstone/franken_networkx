"""Differential + golden parity for community partition-quality metrics.

The deterministic community-quality functions — ``modularity``,
``partition_quality`` (returns ``(coverage, performance)``) and
``is_partition`` — score a *given* partition rather than discovering one,
so unlike the randomized detection algorithms they admit exact
differential testing against upstream networkx. ``partition_quality`` and
``is_partition`` had no dedicated test file, and ``modularity``'s
directed / weighted / ``resolution`` paths were thinly covered.

This locks fnx against the real upstream library across random graphs and
partitions, plus the ``NotAPartition`` error contract and ``is_partition``
goldens.

br-r37-c1-xk7jh
"""

from __future__ import annotations

import random

import pytest
import networkx as nx
import franken_networkx as fnx
from franken_networkx.algorithms.community import (
    modularity as fnx_modularity,
    partition_quality as fnx_partition_quality,
    is_partition as fnx_is_partition,
)
from networkx.algorithms.community import (
    modularity as nx_modularity,
    partition_quality as nx_partition_quality,
    is_partition as nx_is_partition,
)
from networkx.algorithms.community.quality import NotAPartition
from networkx.algorithms.community import quality as nx_quality


def _pair(seed, directed=False, weighted=False, p=0.3):
    rng = random.Random(seed)
    n = rng.randint(6, 14)
    fnx_cls, nx_cls = (
        (fnx.DiGraph, nx.DiGraph) if directed else (fnx.Graph, nx.Graph)
    )
    fg = fnx_cls()
    ng = nx_cls()
    fg.add_nodes_from(range(n))
    ng.add_nodes_from(range(n))
    for u in range(n):
        for v in range(n):
            if u == v:
                continue
            if (directed or u < v) and rng.random() < p:
                if weighted:
                    w = round(rng.uniform(1, 5), 2)
                    fg.add_edge(u, v, weight=w)
                    ng.add_edge(u, v, weight=w)
                else:
                    fg.add_edge(u, v)
                    ng.add_edge(u, v)
    k = rng.randint(2, 3)
    buckets = [set() for _ in range(k)]
    for node in range(n):
        buckets[rng.randint(0, k - 1)].add(node)
    partition = [c for c in buckets if c]
    return fg, ng, partition


# ---------------------------------------------------------------------------
# modularity.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("weighted", [False, True])
@pytest.mark.parametrize("seed", range(40))
def test_modularity_matches_networkx(directed, weighted, seed):
    fg, ng, partition = _pair(seed, directed=directed, weighted=weighted)
    kwargs = {"weight": "weight"} if weighted else {}
    fm = fnx_modularity(fg, partition, **kwargs)
    nm = nx_modularity(ng, partition, **kwargs)
    assert fm == pytest.approx(nm, abs=1e-9), f"seed={seed} dir={directed} w={weighted}"


@pytest.mark.parametrize("resolution", [0.5, 1.0, 1.5, 2.0])
@pytest.mark.parametrize("seed", range(30))
def test_modularity_resolution_matches_networkx(resolution, seed):
    fg, ng, partition = _pair(seed)
    fm = fnx_modularity(fg, partition, resolution=resolution)
    nm = nx_modularity(ng, partition, resolution=resolution)
    assert fm == pytest.approx(nm, abs=1e-9), f"seed={seed} res={resolution}"


# ---------------------------------------------------------------------------
# partition_quality (coverage, performance).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("seed", range(40))
def test_partition_quality_matches_networkx(directed, seed):
    fg, ng, partition = _pair(seed, directed=directed)
    fcov, fperf = fnx_partition_quality(fg, partition)
    ncov, nperf = nx_partition_quality(ng, partition)
    assert fcov == pytest.approx(ncov, abs=1e-9)
    assert fperf == pytest.approx(nperf, abs=1e-9)


# ---------------------------------------------------------------------------
# is_partition.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(40))
def test_is_partition_matches_networkx(seed):
    fg, ng, partition = _pair(seed)
    assert fnx_is_partition(fg, partition) == nx_is_partition(ng, partition)


def test_is_partition_goldens():
    g = fnx.Graph([(0, 1), (1, 2), (2, 3)])
    assert fnx_is_partition(g, [{0, 1}, {2, 3}])
    assert fnx_is_partition(g, [{0, 1, 2, 3}])
    # overlapping communities are not a partition.
    assert not fnx_is_partition(g, [{0, 1}, {1, 2, 3}])
    # missing a node is not a partition.
    assert not fnx_is_partition(g, [{0, 1}])


# ---------------------------------------------------------------------------
# Error contract: scoring an invalid partition raises NotAPartition.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "partition",
    [
        [{0, 1}, {1, 2, 3}],   # overlapping
        [{0, 1}],              # missing nodes
        [{0, 1}, {2, 3, 9}],   # extraneous node
    ],
)
def test_modularity_rejects_invalid_partition_like_networkx(partition):
    fg = fnx.Graph([(0, 1), (1, 2), (2, 3)])
    ng = nx.Graph([(0, 1), (1, 2), (2, 3)])
    with pytest.raises(NotAPartition):
        fnx_modularity(fg, partition)
    with pytest.raises(NotAPartition):
        nx_modularity(ng, partition)


# The three count helpers have different contracts from partition_quality:
# intra counts each supplied induced subgraph independently, whereas inter
# counts distinct endpoint pairs in a disjoint, possibly partial partition.
_COUNT_HELPERS = (
    "intra_community_edges",
    "inter_community_edges",
    "inter_community_non_edges",
)


def _count_partition(shape):
    if shape == "full":
        return [{0, 1}, {2, 3}, {4, 5}]
    if shape == "partial":
        return [{0, 1}, {2}]
    if shape == "overlap":
        return [{0, 1}, {1, 2, 3}]
    if shape == "foreign":
        return [{0, 1}, {2, 9}]
    if shape == "duplicate":
        return [[0, 0, 1], [2, 3]]
    if shape == "outer_iterator":
        return iter(({0, 1}, {2, 3}))
    if shape == "inner_iterator":
        return [iter((0, 1)), {2, 3}]
    if shape == "empty_inner_iterator":
        return [iter(())]
    if shape == "foreign_outer_iterator":
        return iter(({9},))
    if shape == "empty_outer_iterator":
        return iter(())
    if shape == "empty_blocks":
        return [set(), set()]
    if shape == "dictionary":
        return {"left": {0, 1}, "right": {2, 3}}
    if shape == "tuple":
        return ({0, 1}, {2, 3}, {4, 5})
    if shape == "callable":
        return lambda left, right: left % 2 == right % 2
    raise AssertionError(shape)


def _count_outcome(function, graph, partition):
    try:
        return ("value", function(graph, partition))
    except Exception as error:
        return (type(error), str(error))


def _count_graph(graph_type):
    graph = graph_type()
    graph.add_nodes_from(range(6))
    graph.add_edges_from(
        [(0, 0), (0, 1), (1, 2), (2, 1), (0, 3), (2, 3), (3, 4), (5, 5)]
    )
    if graph.is_multigraph():
        graph.add_edges_from([(0, 0), (0, 1), (1, 2), (1, 2), (2, 1)])
    # These helpers are unweighted: arbitrary values under the conventional
    # weight name must never be summed or converted to numbers.
    for _left, _right, data in graph.edges(data=True):
        data["weight"] = {"not": "numeric"}
    return graph


@pytest.mark.parametrize("helper", _COUNT_HELPERS)
@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize(
    "shape",
    [
        "full", "partial", "overlap", "foreign", "duplicate", "outer_iterator",
        "inner_iterator", "empty_inner_iterator", "foreign_outer_iterator",
        "empty_outer_iterator", "empty_blocks", "dictionary", "tuple", "callable",
    ],
)
def test_community_count_helpers_match_networkx(helper, graph_name, shape):
    native = _count_graph(getattr(fnx, graph_name))
    oracle = _count_graph(getattr(nx, graph_name))
    function = getattr(fnx.community, helper)
    expected = _count_outcome(getattr(nx_quality, helper), oracle, _count_partition(shape))
    assert _count_outcome(function, native, _count_partition(shape)) == expected
    assert _count_outcome(function, oracle, _count_partition(shape)) == expected


@pytest.mark.parametrize("helper", _COUNT_HELPERS)
@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("shape", ["empty_blocks", "outer_iterator", "empty_inner_iterator", "callable"])
def test_community_count_helpers_empty_graphs(helper, graph_name, shape):
    expected = _count_outcome(
        getattr(nx_quality, helper), getattr(nx, graph_name)(), _count_partition(shape)
    )
    assert _count_outcome(
        getattr(fnx.community, helper), getattr(fnx, graph_name)(), _count_partition(shape)
    ) == expected


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("seed", range(6))
def test_community_count_helpers_random_distinct_edge_support(graph_name, seed):
    rng = random.Random(seed)
    native, oracle = getattr(fnx, graph_name)(), getattr(nx, graph_name)()
    for graph in (native, oracle):
        graph.add_nodes_from(range(12))
    for left in range(12):
        for right in range(12):
            if rng.random() < 0.15:
                repetitions = rng.randrange(1, 4) if oracle.is_multigraph() else 1
                for _ in range(repetitions):
                    native.add_edge(left, right)
                    oracle.add_edge(left, right)
    partition = [set(), set(), set()]
    for node in range(12):
        partition[rng.randrange(3)].add(node)
    for helper in _COUNT_HELPERS:
        assert getattr(fnx.community, helper)(native, partition) == getattr(nx_quality, helper)(oracle, partition)


@pytest.mark.parametrize("helper", ["inter_community_edges", "inter_community_non_edges"])
def test_community_count_helpers_partition_edge_mutation_order(helper):
    def evaluate(function, graph_type):
        graph = graph_type([(0, 1), (1, 2)])

        class Partition(list):
            changed = False

            def __iter__(self):
                if not self.changed:
                    graph.remove_edge(1, 2)
                    self.changed = True
                return super().__iter__()

        return function(graph, Partition([{0, 1}, {2}]))

    assert evaluate(getattr(fnx.community, helper), fnx.Graph) == evaluate(
        getattr(nx_quality, helper), nx.Graph
    )


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_community_nonedge_count_does_not_construct_dense_complement(monkeypatch, graph_name):
    graph_type = getattr(nx, graph_name)
    graph = graph_type()
    block_size = 2048
    graph.add_nodes_from(range(2 * block_size))
    graph.add_edges_from([(0, block_size), (1, block_size + 1)])
    if graph.is_multigraph():
        graph.add_edge(0, block_size)
    partition = [set(range(block_size)), set(range(block_size, 2 * block_size))]

    def forbid_graph_construction(*args, **kwargs):
        pytest.fail("A sparse community nonedge count must not construct a complement or quotient")

    # Complement construction would instantiate the input's class before
    # allocating millions of absent edges. Fail deterministically at that
    # boundary, without depending on wall time or exhausting memory.
    for name in ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph"):
        monkeypatch.setattr(getattr(nx, name), "__init__", forbid_graph_construction)
    monkeypatch.setattr(nx, "complement", forbid_graph_construction)
    monkeypatch.setattr(fnx, "complement", forbid_graph_construction)
    monkeypatch.setattr(fnx, "quotient_graph", forbid_graph_construction)
    possible = block_size * block_size * (2 if graph.is_directed() else 1)
    assert fnx.community.inter_community_non_edges(graph, partition) == possible - 2


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("container", [list, tuple])
def test_partition_quality_singleton_blocks_avoid_pair_enumeration(monkeypatch, directed, container):
    import itertools

    graph = (fnx.DiGraph if directed else fnx.Graph)()
    graph.add_nodes_from(range(2048))
    graph.add_edges_from([(0, 1), (1, 2)])
    partition = container({node} for node in graph)

    def forbid_pairs(*args, **kwargs):
        pytest.fail("Ordinary partition sizes must be accumulated without enumerating block pairs")

    monkeypatch.setattr(itertools, "combinations", forbid_pairs)
    possible = len(graph) * (len(graph) - 1)
    if not directed:
        possible //= 2
    assert fnx_partition_quality(graph, partition) == (0.0, (possible - 2) / possible)


@pytest.mark.parametrize("graph_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_partition_quality_outer_iterator_is_validated_once(graph_name):
    native, oracle = getattr(fnx, graph_name)([(0, 1)]), getattr(nx, graph_name)([(0, 1)])
    expected = _count_outcome(nx_partition_quality, oracle, iter(({0}, {1})))
    assert expected == (KeyError, "0")
    assert _count_outcome(fnx_partition_quality, native, iter(({0}, {1}))) == expected
