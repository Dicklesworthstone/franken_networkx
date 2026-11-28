"""G[node] follows the currently installed public adjacency mapping."""

import networkx as nx
import pytest

import franken_networkx as fnx


GRAPH_TYPES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")


@pytest.mark.parametrize("name", GRAPH_TYPES)
@pytest.mark.parametrize("warm", [False, True])
def test_graph_subscript_follows_replacement_rows(name, warm):
    for module in (nx, fnx):
        graph = getattr(module, name)()
        graph.add_edge("a", "native")
        original = graph["a"] if warm else None

        rows = {"a": {"first": {}}, "extra": {"other": {}}}
        graph.adj = rows
        assert graph["a"] is rows["a"]
        assert graph["extra"] is rows["extra"]
        rows["a"] = {"replacement": {}}
        assert graph["a"] is rows["a"]
        del rows["a"]
        with pytest.raises(KeyError, match="a"):
            graph["a"]
        if warm:
            assert list(original) == ["native"]

        del graph.adj
        assert list(graph["a"]) == ["native"]
        with pytest.raises(KeyError):
            graph["extra"]


@pytest.mark.parametrize("name", GRAPH_TYPES)
def test_graph_subscript_defers_validation_to_public_provider(name):
    class Rows:
        def __getitem__(self, node):
            if node == "bad":
                raise ValueError("provider lookup failed")
            return node

    for module in (nx, fnx):
        graph = getattr(module, name)()
        graph.add_edge(0, 1)
        _ = graph[0]
        graph.adj = Rows()
        key = []
        assert graph[key] is key
        with pytest.raises(ValueError, match="provider lookup failed"):
            graph["bad"]


def test_public_adjacency_changes_default_link_candidates_between_scores():
    def consume(module):
        graph = module.empty_graph(140)
        list(module.non_edges(graph))
        scores = module.preferential_attachment(graph)
        first = next(scores)
        graph.adj = {node: {} for node in graph}
        graph.adj[1][2] = {}
        return first, list(scores)

    assert consume(fnx) == consume(nx)


@pytest.mark.parametrize("name", GRAPH_TYPES)
def test_graph_subscript_reflects_row_replacement_in_assigned_storage(name):
    def consume(module):
        graph = getattr(module, name)()
        graph.add_nodes_from([0, 1, 2])
        rows = {0: {1: {}}, 1: {}, 2: {}}
        graph._adj = rows
        seen = [list(graph[0])]
        rows[0] = {2: {}}
        seen.append(list(graph[0]))
        del rows[0]
        with pytest.raises(KeyError) as caught:
            graph[0]
        return seen, caught.value.args

    assert consume(fnx) == consume(nx)
