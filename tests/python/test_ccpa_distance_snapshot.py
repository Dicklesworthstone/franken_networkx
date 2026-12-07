"""CCPA distances are frozen at call time, even for pairs supplied later."""

import networkx as nx
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize("module", [fnx, nx])
def test_sparse_ccpa_avoids_all_pairs_and_reads_live_scores(module, monkeypatch):
    graph = module.path_graph(9)
    graph.add_node(10)
    reference = nx.Graph()
    reference.add_nodes_from(graph)
    reference.add_edges_from(graph.edges)
    candidates = [(0, 8), (2, 7)]
    expected = nx.common_neighbor_centrality(reference, candidates, backend="networkx")

    def forbid_all_pairs(*args, **kwargs):
        pytest.fail("a sparse prediction computed all-pairs distances")

    scope = fnx.common_neighbor_centrality.__globals__
    monkeypatch.setitem(scope, "shortest_path_length", forbid_all_pairs)
    actual = fnx.common_neighbor_centrality(graph, candidates)
    for g in (graph, reference):
        g.add_edges_from([(0, 11), (11, 8), (10, 8)])
    assert next(actual) == next(expected)
    # Neither source was requested before these edits. The old topology has
    # a path from 1 to 8, while node 10 was isolated at construction time.
    candidates[1:] = [(1, 8), (10, 8), (0, 8)]
    assert list(actual) == list(expected)


@pytest.mark.parametrize("module", [fnx, nx])
def test_ccpa_new_source_and_target_use_snapshot_membership(module):
    graph = module.path_graph(4)
    pairs = [(0, 3), (0, 3)]
    scores = fnx.common_neighbor_centrality(graph, pairs, alpha=0)
    graph.add_edge(0, 4)
    pairs[:] = [(0, 4), (4, 3)]
    assert next(scores) == (0, 4, 0.0)
    with pytest.raises(KeyError) as exc:
        next(scores)
    assert exc.value.args == (4,)


@pytest.mark.parametrize("module", [fnx, nx])
def test_ccpa_freezes_distances_before_ebunch_validation(module):
    graph = module.path_graph(5)

    class Pairs:
        def __iter__(self):
            graph.add_edge(0, 4)
            return iter([(0, 4)])

    assert list(fnx.common_neighbor_centrality(graph, Pairs(), alpha=0)) == [
        (0, 4, 5 / 4)
    ]


@pytest.mark.parametrize("module", [fnx, nx])
def test_ccpa_distance_rows_follow_source_demand(module):
    graph = module.path_graph(5)
    grouped = fnx._ccpa_distance_rows(graph, grouped=True)
    a = grouped(0)
    assert grouped(0) is a
    assert grouped(2)[4] == 2
    assert grouped(0) is not a

    shuffled = fnx._ccpa_distance_rows(graph, grouped=False)
    a = shuffled(0)
    assert shuffled(2)[4] == 2
    assert shuffled(0) is a


@pytest.mark.parametrize("module", [fnx, nx])
def test_ccpa_evicted_source_keeps_call_time_distances(module):
    graph = module.path_graph(400)
    rows = fnx._ccpa_distance_rows(graph, grouped=False)
    original = rows(0)
    assert original[399] == 399

    # Every later source has a distinct full row. Retaining all of them
    # would turn a sparse explicit pair stream into an all-pairs table.
    graph.add_edge(0, 399)
    for source in range(1, 400):
        assert rows(source)[399] == 399 - source

    refreshed = rows(0)
    assert refreshed is not original
    assert refreshed == original
    assert refreshed[399] == 399


@pytest.mark.parametrize("module", [fnx, nx])
def test_ccpa_nearby_target_does_not_build_a_full_distance_row(module):
    import tracemalloc

    graph = module.path_graph(12000)
    pairs = [(0, 2), (0, 8), (0, 3), (0, 11999)]
    scores = fnx.common_neighbor_centrality(graph, pairs, alpha=0)
    graph.add_edge(0, 11999)
    # The topology snapshot already exists. Discovering nearby targets must
    # allocate only a few distances, even when a far target follows them.
    started = not tracemalloc.is_tracing()
    if started:
        tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        assert [next(scores) for _ in range(3)] == [
            (0, target, 12000 / target) for target in (2, 8, 3)
        ]
        retained = tracemalloc.get_traced_memory()[0] - before
    finally:
        if started:
            tracemalloc.stop()
    assert retained < 128 * 1024
    assert next(scores) == (0, 11999, 12000 / 11999)


def test_ccpa_caller_target_alias_uses_one_distance_lookup():
    graph = nx.path_graph(12)
    distances = fnx._ccpa_distance_rows(graph, grouped=False)
    assert distances(0, 1) == 1
    events = []

    class Alias:
        def __hash__(self):
            events.append("hash")
            return hash(11)

        def __eq__(self, other):
            events.append(("equal", other))
            return other == 11

    target = Alias()
    assert distances(0, target) == 11
    observed = events.copy()
    events.clear()
    assert nx.single_source_shortest_path_length(graph, 0).get(target) == 11
    assert events == observed


def test_explicit_ccpa_stream_does_not_retain_all_consumed_distance_rows():
    import gc
    import tracemalloc

    graph = nx.path_graph(1200)
    candidates = [(source, source + 600) for source in range(300)]
    # Measure only the prediction iterator, excluding graph and input setup.
    # All paths have length 600, so the independent alpha=0 score is 2.
    gc.collect()
    tracemalloc.start()
    try:
        predictions = fnx.common_neighbor_centrality(graph, candidates, alpha=0)
        for source, target, score in predictions:
            assert target == source + 600
            assert score == 2.0
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 12 * 1024 * 1024, (
        f"a consumed pair stream retained {peak / 1024 / 1024:.1f} MiB "
        "of distance rows"
    )


def test_ccpa_custom_graph_keeps_eager_distance_providers(monkeypatch):
    class CustomGraph(nx.Graph):
        pass

    graph = CustomGraph([(0, 1), (1, 2)])
    events = []

    class Candidates:
        def __iter__(self):
            events.append("pairs")
            return iter([(0, 2)])

    scope = fnx.common_neighbor_centrality.__globals__
    original = scope["shortest_path_length"]

    def observed(graph):
        events.append("distances")
        return original(graph)

    monkeypatch.setitem(scope, "shortest_path_length", observed)
    scores = fnx.common_neighbor_centrality(graph, Candidates(), alpha=0)
    assert events == ["distances", "pairs", "pairs"]
    assert list(scores) == [(0, 2, 1.5)]
