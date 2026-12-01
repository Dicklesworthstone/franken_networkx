"""Kanevsky cut enumeration on the condensation of the flow residual."""

import itertools
import random

import networkx as nx
import pytest

import franken_networkx as fnx
from franken_networkx.connectivity import _node_cut_partitions


def _reference_partitions(dag, incident, source, target):
    closure = nx.transitive_closure_dag(dag)
    result = []
    for maxima in nx.antichains(dag):
        if not incident.issuperset(maxima):
            continue
        closed = set(maxima)
        for node in maxima:
            closed.update(closure.predecessors(node))
        if source in closed and target not in closed:
            result.append(closed)
    return result


@pytest.mark.parametrize("seed", range(40))
def test_filtered_partitions_preserve_order_and_ancestry(seed):
    rng = random.Random(seed)
    nodes = list(range(8))
    rng.shuffle(nodes)
    dag = nx.DiGraph()
    dag.add_nodes_from(nodes)
    dag.add_edges_from(
        (u, v) for u, v in itertools.combinations(nodes, 2) if rng.random() < 0.3
    )
    incident = {u for u in nodes if rng.random() < 0.6}
    source, target = rng.sample(nodes, 2)
    assert list(_node_cut_partitions(dag, incident, source, target)) == (
        _reference_partitions(dag, incident, source, target)
    )


def test_flow_inactive_sccs_do_not_expand_the_antichain_search():
    dag = nx.DiGraph()
    dag.add_nodes_from(range(84))
    dag.add_edges_from([(0, 1), (1, 2)])
    # The 80 isolated components alone admit 2**80 antichains. Only nodes
    # 0 and 2 are eligible, and their comparability runs through inactive 1.
    assert list(_node_cut_partitions(dag, {0, 2}, 0, 3)) == [{0, 1, 2}, {0}]


@pytest.mark.parametrize("solver", [None, nx.algorithms.flow.shortest_augmenting_path])
@pytest.mark.parametrize("family", ["cycle", "grid", "barbell"])
def test_all_node_cuts_still_separates_every_minimum_set(family, solver):
    graph = {
        "cycle": lambda: nx.cycle_graph(8), "grid": lambda: nx.grid_2d_graph(3, 3),
        "barbell": lambda: nx.barbell_graph(4, 1),
    }[family]()
    k = nx.node_connectivity(graph)
    expected = {
        frozenset(cut) for cut in itertools.combinations(graph, k)
        if not nx.is_connected(graph.subgraph(set(graph) - set(cut)))
    }
    cuts = list(fnx.all_node_cuts(fnx.Graph(graph), k=k, flow_func=solver))
    assert {frozenset(cut) for cut in cuts} == expected
    assert len(cuts) == len(expected)
