"""Edge projections must track the same logical adjacency after a pickle round trip."""

import copy
import copyreg
import pickle

import networkx as nx
import pytest

import franken_networkx as fnx


_REPORTS = (
    ("DiGraph", "edges"),
    ("DiGraph", "in_edges"),
    ("DiGraph", "out_edges"),
    ("MultiGraph", "edges"),
    ("MultiDiGraph", "edges"),
    ("MultiDiGraph", "in_edges"),
    ("MultiDiGraph", "out_edges"),
)


def _round_trip(value, protocol):
    return pickle.loads(pickle.dumps(value, protocol))


@pytest.mark.parametrize("graph_type,accessor", _REPORTS)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
@pytest.mark.parametrize("restricted", (False, True))
@pytest.mark.parametrize("data", (True, "weight"))
def test_pickled_projection_tracks_restored_owner(graph_type, accessor, protocol, restricted, data):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        graph.add_edge(0, 1, weight=3)
        graph.add_edge(1, 0)
        multi = graph.is_multigraph()
        if multi:
            graph.add_edge(0, 1, weight=7)
        kwargs = {"keys": True} if multi else {}
        projection = getattr(graph, accessor).data(
            data, default=-1, nbunch=[0, 0, 9] if restricted else None, **kwargs
        )
        restored_view, restored = _round_trip([projection, graph], protocol)
        restored.add_edge(0, 2, weight=11)
        restored.add_edge(2, 0, weight=13)
        restored.add_edge(9, 3, weight=17)
        attrs = restored[0][2][0] if multi else restored[0][2]
        attrs["weight"] = 19
        rows = list(restored_view)
        assert len(restored_view) == len(rows)
        assert all(row in restored_view for row in rows)
        if data is True:
            for row in rows:
                u, v = row[:2]
                assert row[-1] is (restored[u][v][row[2]] if multi else restored[u][v])
        reloaded, reloaded_view = _round_trip([restored, restored_view], protocol)
        reloaded.remove_edge(0, 2)
        assert list(graph.edges) != list(restored.edges)
        observations.append((type(restored_view).__name__, rows, list(reloaded_view)))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("graph_type", ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph"))
@pytest.mark.parametrize("data", (True, None, ("weight", 1)))
def test_projection_created_on_restored_graph_tracks_mutation(graph_type, data):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        graph.add_edge("u", "v")
        graph = _round_trip(graph, pickle.HIGHEST_PROTOCOL)
        options = {"keys": True} if graph.is_multigraph() else {}
        projection = graph.edges.data(data, default=-1, **options)
        graph.add_edge("v", "w")
        attrs = graph["u"]["v"][0] if graph.is_multigraph() else graph["u"]["v"]
        attrs[("weight", 1)] = 31
        rows = list(projection)
        assert all(row in projection for row in rows)
        observations.append((type(projection).__name__, rows))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("graph_type,accessor", _REPORTS)
def test_pickled_projection_keeps_cycles_and_frozen_selection(graph_type, accessor):
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        graph.add_edge(0, 1)
        default = {}
        report = getattr(graph, accessor).data("missing", default=default)
        default["report"] = report
        graph.graph["report"] = report
        restored, projected_default = _round_trip((graph, default), pickle.HIGHEST_PROTOCOL)
        held = restored.graph["report"]
        assert projected_default["report"] is held
        assert next(iter(held))[-1] is projected_default
        restored.add_edge(1, 2)
        assert len(held) == 2

        restricted = getattr(graph, accessor).data("missing", nbunch=[0, 1, 9])
        graph.remove_node(0)
        copy, restricted = _round_trip((graph, restricted), pickle.HIGHEST_PROTOCOL)
        copy.add_edge(0, 9)
        assert list(restricted) == []


@pytest.mark.parametrize(
    ("graph_type", "store"),
    (("Graph", "_adj"), ("MultiGraph", "_adj"), ("DiGraph", "_adj"),
     ("DiGraph", "_succ"), ("MultiDiGraph", "_adj"), ("MultiDiGraph", "_succ")),
)
def test_restored_projection_keeps_captured_adjacency_after_replacement(graph_type, store):
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        graph.add_edge(0, 1, weight=5)
        graph = _round_trip(graph, pickle.HIGHEST_PROTOCOL)
        options = {"keys": True} if graph.is_multigraph() else {}
        view = graph.edges.data("weight", **options)
        replacement = {0: {}, 1: {}}
        setattr(graph, store, replacement)
        assert graph._adj is replacement
        if graph.is_directed():
            assert graph._succ is replacement
        expected = [(0, 1, 0, 5)] if graph.is_multigraph() else [(0, 1, 5)]
        assert list(graph.edges) == []
        assert list(view) == expected
        owner, detached = _round_trip([graph, view], pickle.HIGHEST_PROTOCOL)
        assert list(owner.edges) == []
        assert list(detached) == expected
        assert expected[0] in detached


class _LegacyProjection(fnx._ViewEdgeDataView):
    _kind = "out"

    def __reduce_ex__(self, protocol):
        # Use the default instance/slot state of the older class layout.
        names = ("_view", "_nbunch", "_nbset", "_data", "_default", "_keys", "_produce")
        slots = {name: getattr(self, name) for name in names}
        return copyreg.__newobj__, (type(self),), (vars(self), slots)


def _legacy_rows(nbunch):
    return [(0, 1)]


def test_legacy_projection_subclass_slot_state_preserves_its_producer():
    original = _LegacyProjection(nx.DiGraph([(0, 1)]), None, False, None, False, _legacy_rows)
    original.note = "user state"
    restored = _round_trip(original, pickle.HIGHEST_PROTOCOL)
    assert restored.note == "user state"
    assert list(restored) == [(0, 1)]
    assert (0, 1) in restored


@pytest.mark.parametrize("graph_type,accessor", _REPORTS)
def test_shallow_copy_of_projection_remains_live(graph_type, accessor):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        graph.add_edge(0, 1, weight=3)
        options = {"keys": True} if graph.is_multigraph() else {}
        view = copy.copy(getattr(graph, accessor).data("weight", **options))
        graph.add_edge(1, 2, weight=5)
        observations.append(list(view))
    assert observations[0] == observations[1]
