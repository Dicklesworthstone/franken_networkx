"""Electrical and random-walk queries through NetworkX backend dispatch."""

import networkx as nx
import pytest


@pytest.mark.parametrize("name", ["effective_graph_resistance", "resistance_distance", "kemeny_constant"])
@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("multi", [False, True])
def test_backend_reads_live_weights_and_node_selection(name, warm, multi, monkeypatch):
    graph = nx.MultiGraph() if multi else nx.Graph()
    graph.add_weighted_edges_from([(0, 1, 4), (1, 2, 3), (0, 2, 5), (2, 3, 2), (0, 3, 7)])
    if multi:
        graph.add_edge(2, 3, weight=3)
    hidden = set()
    view = nx.subgraph_view(graph, filter_node=lambda node: node not in hidden)
    if warm:
        monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
        nx.relabel_nodes(view, {}, backend="franken_networkx")
        assert view.__networkx_cache__["backends"]["franken_networkx"]
    hidden.add(1)
    edge_data = graph[0][2][0] if multi else graph[0][2]
    edge_data["weight"] = 11
    edge_data[17] = "unrelated metadata"
    opts = {"weight": "weight"}
    if name == "resistance_distance":
        opts["nodeB"] = 3
    query = getattr(nx, name)
    expected = query(view, backend="networkx", **opts)
    assert query(view, backend="franken_networkx", **opts) == pytest.approx(expected)
    assert edge_data["weight"] == 11


@pytest.mark.parametrize("name", ["effective_graph_resistance", "resistance_distance", "kemeny_constant"])
def test_directed_input_keeps_public_exception(name):
    with pytest.raises(nx.NetworkXNotImplemented, match="directed"):
        getattr(nx, name)(nx.DiGraph([(1, 2)]), backend="franken_networkx")
