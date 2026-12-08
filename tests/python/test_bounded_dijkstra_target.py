"""A bounded point query stops at its target and retains the caller's endpoints."""

import tracemalloc

import networkx as nx
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph"])
def test_bounded_point_query_does_not_materialize_distant_paths(graph_class):
    graph = getattr(fnx, graph_class)()
    graph.add_weighted_edges_from((u, u + 1, 1) for u in range(1200))
    # A source-wide traversal emits 720,000+ prefix entries past the target.
    # Start after construction and compare against a bound well above the
    # fixed overhead of this three-edge query, including cold weight checks.
    tracemalloc.start()
    try:
        result = fnx.single_source_dijkstra(graph, 0, target=3, cutoff=1200)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert result == (3, [0, 1, 2, 3])
    assert peak < 1024 * 1024


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph"])
@pytest.mark.parametrize("cutoff", [0, 1.5, 2, float("inf")])
def test_bounded_point_query_ties_cutoff_and_endpoint_identity(graph_class, cutoff):
    actual, oracle = getattr(fnx, graph_class)(), getattr(nx, graph_class)()
    source, target = float(0), float(3)
    for graph in (actual, oracle):
        graph.add_nodes_from(range(5))
        graph.add_weighted_edges_from([(0, 2, 1), (0, 1, 1), (2, 3, 1.0), (1, 3, 1)])
        if graph.is_multigraph():
            graph.add_edge(0, 2, weight=4)
    for end in (target, source, "missing"):
        try:
            length, expected = nx.single_source_dijkstra(
                oracle, source, target=end, cutoff=cutoff
            )
        except nx.NetworkXNoPath as error:
            with pytest.raises(fnx.NetworkXNoPath) as got:
                fnx.single_source_dijkstra(actual, source, target=end, cutoff=cutoff)
            assert got.value.args == error.args
        else:
            distance, path = fnx.single_source_dijkstra(actual, source, target=end, cutoff=cutoff)
            assert distance == length and type(distance) is type(length)
            assert path == expected
            assert path[0] is source and path[-1] is end
