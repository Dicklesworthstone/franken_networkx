"""Adjacency pickle preserves storage identity, cycles and captured boundaries."""

import copy
import pickle
from collections import UserDict

import networkx as nx
import pytest

import franken_networkx as fnx


_CLASSES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
_PROTOCOLS = range(pickle.HIGHEST_PROTOCOL + 1)
_VIEW_CASES = [
    (name, level)
    for name in _CLASSES
    for level in ("outer", "row", "cell")
    if level != "cell" or name.startswith("Multi")
]


def _round_trip(value, protocol):
    return pickle.loads(pickle.dumps(value, protocol=protocol))


def _graph(module, name):
    graph = getattr(module, name)()
    graph.add_nodes_from((0, 1, 2))
    graph.add_edge(0, 1, weight=3, payload=[])
    graph.add_edge(0, 0, weight=7)
    graph.add_edge(2, 0, weight=11)
    if graph.is_multigraph():
        graph.add_edge(0, 1, key="second", weight=5)
    return graph


def _attrs(graph):
    return graph[0][1][0] if graph.is_multigraph() else graph[0][1]


def _view_attrs(view, multigraph, level, predecessor=False):
    if level == "outer":
        view = view[1] if predecessor else view[0]
    if level != "cell":
        view = view[0] if predecessor else view[1]
    return view[0] if multigraph else view


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("graph_first", (True, False))
def test_pickle_graph_adjacency_and_private_stores_share_identity(
    name, protocol, graph_first
):
    for module in (nx, fnx):
        graph = _graph(module, name)
        readers = {
            "adj": graph.adj,
            "row": graph[0],
            "private": graph._adj,
            "private_row": graph._adj[0],
            "attrs": _attrs(graph),
        }
        if graph.is_multigraph():
            readers["cell"] = graph[0][1]
            readers["keys"] = graph.get_edge_data(0, 1)
        if graph.is_directed():
            readers.update(
                succ=graph.succ,
                pred=graph.pred,
                pred_row=graph.pred[1],
                private_succ=graph._succ,
                private_pred=graph._pred,
            )
        parts = [graph, readers] if graph_first else [readers, graph]
        parts = _round_trip(parts, protocol)
        restored, views = parts if graph_first else parts[::-1]

        assert restored.adj is views["adj"]
        assert restored._adj is views["private"]
        assert restored._adj[0] is views["private_row"]
        assert _attrs(restored) is views["attrs"]
        assert _view_attrs(views["row"], restored.is_multigraph(), "row") is views["attrs"]
        if restored.is_multigraph():
            assert restored._adj[0][1] is views["keys"]
            assert views["cell"][0] is views["attrs"]
            restored.add_edge(0, 1, key="later", weight=17)
            assert "later" in views["cell"]
        restored.add_edge(0, 3, weight=13)
        restored.add_node("isolated")
        assert 3 in views["row"]
        assert "isolated" in views["adj"]
        assert 3 in views["private_row"]
        assert "isolated" in views["private"]
        if restored.is_directed():
            assert restored.succ is views["succ"]
            assert restored.pred is views["pred"]
            assert restored._adj is restored._succ is views["private_succ"]
            assert restored._pred is views["private_pred"]
            restored.add_edge(4, 1, weight=19)
            assert 4 in views["pred_row"]
            assert 4 in views["pred"][1]
        assert 3 not in graph[0]
        assert "isolated" not in graph


@pytest.mark.parametrize("name,level", _VIEW_CASES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("view_first", (True, False))
def test_pickle_adjacency_cycles_and_external_attribute_aliases(
    name, protocol, level, view_first
):
    for module in (nx, fnx):
        graph = _graph(module, name)
        view = (
            graph.adj if level == "outer"
            else graph[0] if level == "row"
            else graph[0][1]
        )
        attrs = _attrs(graph)
        attrs["reader"] = view
        attrs["self"] = attrs
        attrs["payload"].append(view)
        parts = [view, attrs] if view_first else [attrs, view]
        parts = _round_trip(parts, protocol)
        restored, copied_attrs = parts if view_first else parts[::-1]
        observed = _view_attrs(restored, graph.is_multigraph(), level)
        assert type(restored).__name__ == type(view).__name__
        assert observed is copied_attrs
        assert copied_attrs["reader"] is restored
        assert copied_attrs["self"] is copied_attrs
        assert copied_attrs["payload"][0] is restored
        copied_attrs["weight"] = 29
        assert observed["weight"] == 29
        assert attrs["weight"] == 3
        repickled = _round_trip(restored, protocol)
        assert _view_attrs(repickled, graph.is_multigraph(), level)["reader"] is repickled


@pytest.mark.parametrize("name", ("DiGraph", "MultiDiGraph"))
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_directed_adjacency_keeps_both_sides_and_row_cycles(name, protocol):
    for module in (nx, fnx):
        graph = _graph(module, name)
        successor = graph.succ[0]
        predecessor = graph.pred[1]
        attrs = _attrs(graph)
        attrs.update(successor=successor, predecessor=predecessor)
        restored, succ, pred, data = _round_trip(
            (graph, successor, predecessor, attrs), protocol
        )
        assert _view_attrs(succ, graph.is_multigraph(), "row") is data
        assert _view_attrs(pred, graph.is_multigraph(), "row", True) is data
        assert data["successor"] is succ
        assert data["predecessor"] is pred
        restored.add_edge(0, 4)
        restored.add_edge(5, 1)
        assert 4 in succ
        assert 5 in pred


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_standalone_adjacency_omits_unrelated_owner_state(name, protocol):
    for module in (nx, fnx):
        graph = _graph(module, name)
        graph.graph["unpicklable"] = lambda: None
        graph.nodes[0]["unpicklable"] = lambda: None
        for view, level in ((graph.adj, "outer"), (graph[0], "row")):
            restored = _round_trip(view, protocol)
            assert _view_attrs(restored, graph.is_multigraph(), level)["weight"] == 3
            graph.add_node("outside")
            if level == "outer":
                assert "outside" not in restored
        graph.remove_edge(0, 1, 0) if graph.is_multigraph() else graph.remove_edge(0, 1)
        assert _view_attrs(restored, graph.is_multigraph(), "row")["weight"] == 3


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("operation", ("remove_node", "clear"))
def test_pickle_held_rows_do_not_reattach_to_recreated_nodes(name, protocol, operation):
    for module in (nx, fnx):
        graph = _graph(module, name)
        held = graph[0]
        original_attrs = _attrs(graph)
        # Materialize the captured row before the storage transition, as ordinary
        # iteration does. Both implementations must keep that old row alive.
        assert 1 in list(held)
        if operation == "clear":
            graph.clear()
        else:
            graph.remove_node(0)
        graph.add_edge(0, "new")
        restored, row, data = _round_trip((graph, held, original_attrs), protocol)
        assert "new" not in row
        assert _view_attrs(row, restored.is_multigraph(), "row") is data
        restored.add_edge(0, "later")
        assert "later" not in row
        assert "later" in restored[0]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_held_native_adjacency_survives_private_storage_replacement(name, protocol):
    for module in (nx, fnx):
        graph = _graph(module, name)
        held = graph.adj
        old_data = _attrs(graph)
        graph._adj = {0: {}, 1: {}, 2: {}}
        if graph.is_directed():
            graph._pred = {0: {}, 1: {}, 2: {}}
        restored, view, data = _round_trip((graph, held, old_data), protocol)
        assert _view_attrs(view, graph.is_multigraph(), "outer") is data
        assert 1 not in restored.adj[0]
        restored.add_edge(0, "new")
        assert "new" not in view[0]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_assigned_mapping_protocol_and_adjacency_aliases(name, protocol):
    for module in (nx, fnx):
        graph = _graph(module, name)
        original = graph._adj
        assigned = UserDict({node: dict(original[node]) for node in original})
        if graph.is_multigraph():
            assigned = UserDict({
                node: {neighbor: dict(keys) for neighbor, keys in row.items()}
                for node, row in assigned.items()
            })
        graph._adj = assigned
        view = graph.adj
        restored, reader, mapping = _round_trip((graph, view, assigned), protocol)
        assert isinstance(mapping, UserDict)
        assert restored._adj is mapping
        mapping["late"] = {}
        assert "late" in reader
        assert reader is restored.adj


@pytest.mark.parametrize("name,level", _VIEW_CASES)
def test_deepcopy_standalone_adjacency_retains_cycles_and_attribute_aliases(name, level):
    for module in (nx, fnx):
        graph = _graph(module, name)
        view = (
            graph.adj if level == "outer"
            else graph[0] if level == "row"
            else graph[0][1]
        )
        attrs = _attrs(graph)
        attrs["reader"] = view
        restored, copied_attrs = copy.deepcopy((view, attrs))
        assert _view_attrs(restored, graph.is_multigraph(), level) is copied_attrs
        assert copied_attrs["reader"] is restored
        assert copied_attrs is not attrs

@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_restored_adjacency_cache_is_reset_by_private_reassignment(name, protocol):
    for module in (nx, fnx):
        graph = _graph(module, name)
        readers = [graph.adj]
        if graph.is_directed():
            readers.extend((graph.succ, graph.pred))
        restored, held = _round_trip((graph, readers), protocol)
        assert restored.adj is held[0]
        restored._adj = {0: {}, 1: {}, 2: {}}
        assert restored.adj is not held[0]
        assert 1 not in restored.adj[0]
        assert 1 in held[0][0]
        if restored.is_directed():
            assert restored.succ is not held[1]
            restored._pred = {0: {}, 1: {}, 2: {}}
            assert restored.pred is not held[2]
            assert 0 not in restored.pred[1]
            assert 0 in held[2][1]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_view_can_be_the_only_attribute_value_in_its_own_mapping(name, protocol):
    for module in (nx, fnx):
        graph = _graph(module, name)
        multigraph = graph.is_multigraph()
        view = graph[0][1] if multigraph else graph[0]
        level = "cell" if multigraph else "row"
        data = _attrs(graph)
        data.clear()
        data["reader"] = view
        restored = _round_trip(view, protocol)
        assert _view_attrs(restored, multigraph, level)["reader"] is restored
