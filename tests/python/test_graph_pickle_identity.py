"""Pickle preserves the graph's object relationships, not only its values."""

import copy
import pickle
from collections import UserDict

import networkx as nx
import pytest

import franken_networkx as fnx


_CLASSES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
_PROTOCOLS = range(pickle.HIGHEST_PROTOCOL + 1)


def _round_trip(value, protocol):
    return pickle.loads(pickle.dumps(value, protocol=protocol))


def _edge_data(graph):
    return graph[0][1][0] if graph.is_multigraph() else graph[0][1]


def _attribute_layers(graph):
    return graph.graph, graph.nodes[0], _edge_data(graph), vars(graph)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_graph_backrefs_self_cycles_and_cross_layer_aliases(name, protocol):
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        graph_data, node_data, edge_data, instance = _attribute_layers(graph)
        payload = []
        for data in (graph_data, node_data, edge_data, instance):
            data["owner"] = graph
            data["payload"] = payload
        for data in (graph_data, node_data, edge_data):
            data["self"] = data
            data["graph_data"] = graph_data
            data["node_data"] = node_data
            data["edge_data"] = edge_data

        restored = _round_trip(graph, protocol)
        restored_layers = _attribute_layers(restored)
        for data in restored_layers:
            assert data["owner"] is restored
            assert data["payload"] is restored.graph["payload"]
        for data in restored_layers[:3]:
            assert data["self"] is data
            assert data["graph_data"] is restored.graph
            assert data["node_data"] is restored.nodes[0]
            assert data["edge_data"] is _edge_data(restored)
        restored.graph["payload"].append("changed")
        assert payload == []
        assert graph_data["owner"] is graph


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("graph_first", (True, False))
def test_pickle_external_attribute_dictionary_identity(name, protocol, graph_first):
    # Even an empty dictionary may have aliases outside the graph. Native
    # rebuilding cannot decide that copying an apparently simple dict is safe.
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        objects = [graph, graph.nodes[0], _edge_data(graph), graph.graph]
        if not graph_first:
            objects.reverse()
        restored = _round_trip(objects, protocol)
        if not graph_first:
            restored.reverse()
        copied, node_data, edge_data, graph_data = restored
        assert copied.nodes[0] is node_data
        assert _edge_data(copied) is edge_data
        assert copied.graph is graph_data
        node_data["color"] = "green"
        edge_data["weight"] = 3
        graph_data["name"] = "restored"
        assert copied.nodes[0]["color"] == "green"
        assert _edge_data(copied)["weight"] == 3
        assert copied.name == "restored"
        assert "color" not in graph.nodes[0]
        assert "weight" not in _edge_data(graph)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_mutually_referring_graphs_and_repeated_graph(name, protocol):
    for module in (nx, fnx):
        first = getattr(module, name)([(0, 1)])
        second = getattr(module, name)([(0, 1)])
        first.graph["peer"] = second
        second.nodes[0]["peer"] = first
        _edge_data(second)["first_edge"] = _edge_data(first)
        copied_first, copied_second, repeated = _round_trip(
            [first, second, first], protocol
        )
        assert copied_first is repeated
        assert copied_first.graph["peer"] is copied_second
        assert copied_second.nodes[0]["peer"] is copied_first
        assert _edge_data(copied_second)["first_edge"] is _edge_data(copied_first)


@pytest.mark.parametrize("name", ("MultiGraph", "MultiDiGraph"))
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("graph_first", (True, False))
def test_pickle_multiedge_dictionary_cycles_and_outer_aliases(name, protocol, graph_first):
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        keydict = graph._adj[0][1]
        keydict[0]["keys"] = keydict
        graph.graph["keys"] = keydict
        objects = [graph, keydict] if graph_first else [keydict, graph]
        restored = _round_trip(objects, protocol)
        copied, copied_keys = restored if graph_first else reversed(restored)
        assert copied._adj[0][1] is copied_keys
        assert copied.graph["keys"] is copied_keys
        assert copied_keys[0]["keys"] is copied_keys
        assert copied._adj[0][1] is (
            copied._pred[1][0] if copied.is_directed() else copied._adj[1][0]
        )
        copied.add_edge(0, 1, key="new")
        assert list(copied_keys) == [0, "new"]
        assert list(keydict) == [0]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_after_deepcopy_keeps_live_metadata_and_mutation(name, protocol):
    for module in (nx, fnx):
        original = getattr(module, name)([(0, 1)])
        original.graph["metadata"] = {"version": 1}
        _edge_data(original)["weight"] = 7
        graph = copy.deepcopy(original)
        graph.graph["metadata"]["version"] = 2
        graph.graph["owner"] = graph
        graph.add_edge(1, 2, weight=3)
        restored = _round_trip(graph, protocol)
        assert restored.graph["metadata"] == {"version": 2}
        assert restored.graph["owner"] is restored
        assert list(restored) == [0, 1, 2]
        assert module.dijkstra_path_length(restored, 0, 2) == 10
        restored.add_edge(2, 3, weight=1)
        restored.remove_edge(0, 1)
        assert list(restored.edges()) == [(1, 2), (2, 3)]
        assert original.graph["metadata"] == {"version": 1}
        assert list(original.edges()) == [(0, 1)]
        assert _round_trip(restored, protocol).graph["metadata"] == {"version": 2}


class _PickleDict(dict):
    """A user mapping with its own instance state."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.marker = "user storage"


def _with_assigned_storage(module, name, mapping_class):
    graph = getattr(module, name)()
    node_data = mapping_class(label="first")
    edge_data = mapping_class(weight=2)
    graph.graph = mapping_class(name="custom")
    graph._node = mapping_class({0: node_data, 1: mapping_class()})
    adjacent = mapping_class({0: edge_data}) if graph.is_multigraph() else edge_data
    adjacency = mapping_class({0: mapping_class({1: adjacent}), 1: mapping_class()})
    if graph.is_directed():
        graph._succ = adjacency
        graph._pred = mapping_class(
            {0: mapping_class(), 1: mapping_class({0: adjacent})}
        )
    else:
        adjacency[1][0] = adjacent
    graph._adj = adjacency
    graph.graph["nodes"] = graph._node
    graph.graph["adjacency"] = graph._adj
    graph.graph["edge_data"] = edge_data
    return graph


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("mapping_class", (_PickleDict, UserDict))
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_custom_logical_storage_types_and_sharing(name, mapping_class, protocol):
    for module in (nx, fnx):
        graph = _with_assigned_storage(module, name, mapping_class)
        restored = _round_trip(graph, protocol)
        assert type(restored._node) is mapping_class
        assert type(restored._adj) is mapping_class
        assert type(restored.graph) is type(graph.graph)
        assert type(restored.nodes[0]) is mapping_class
        assert type(_edge_data(restored)) is mapping_class
        assert restored.graph["nodes"] is restored._node
        assert restored.graph["adjacency"] is restored._adj
        assert restored.graph["edge_data"] is _edge_data(restored)
        if mapping_class is _PickleDict:
            assert restored._node.marker == "user storage"
            assert _edge_data(restored).marker == "user storage"
        if restored.is_directed():
            assert restored._succ is restored._adj
            assert restored._succ[0][1] is restored._pred[1][0]
        else:
            assert restored._adj[0][1] is restored._adj[1][0]
        restored.add_edge(1, 2)
        assert list(restored) == [0, 1, 2]
        assert list(graph) == [0, 1]


def _make_required_init_subclass(module, name):
    base = getattr(module, name)
    class_name = f"_{module.__name__}_{name}_RequiredInit"

    def initialize(self, payload):
        base.__init__(self)
        type(self).initializations += 1
        self.payload = payload
        self.slot_payload = payload
        setattr(self, f"_{class_name.lstrip('_')}__private_payload", payload)

    cls = type(
        class_name,
        (base,),
        {
            "__module__": __name__,
            "__slots__": ("slot_payload", "__private_payload", "unassigned"),
            "__init__": initialize,
            "initializations": 0,
            "graph_attr_dict_factory": _PickleDict,
        },
    )
    globals()[class_name] = cls
    return cls


_SUBCLASSES = {
    (module.__name__, name): _make_required_init_subclass(module, name)
    for module in (nx, fnx)
    for name in _CLASSES
}


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_subclass_slots_factories_without_reinitializing(name, protocol):
    for module in (nx, fnx):
        cls = _SUBCLASSES[module.__name__, name]
        graph = cls([])
        graph.add_edge(0, 1)
        graph.graph["payload"] = graph.payload
        graph.nodes[0]["payload"] = graph.payload
        initializations = cls.initializations
        restored = _round_trip(graph, protocol)
        assert type(restored) is cls
        assert cls.initializations == initializations
        assert type(restored.graph) is _PickleDict
        assert restored.payload is restored.slot_payload
        assert restored.payload is getattr(
            restored, f"_{cls.__name__.lstrip('_')}__private_payload"
        )
        assert restored.payload is restored.graph["payload"]
        assert restored.payload is restored.nodes[0]["payload"]
        assert restored.payload is not graph.payload
        assert not hasattr(restored, "unassigned")


class _PickleLabel:
    pass


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_node_and_multiedge_key_object_identity(name, protocol):
    for module in (nx, fnx):
        graph = getattr(module, name)()
        node, key = _PickleLabel(), _PickleLabel()
        if graph.is_multigraph():
            graph.add_edge(node, 1, key=key)
        else:
            graph.add_edge(node, 1)
        graph.graph.update(node=node, key=key)
        graph.nodes[node]["label"] = node
        restored, restored_node, restored_key = _round_trip([graph, node, key], protocol)
        assert next(iter(restored)) is restored_node
        assert restored.graph["node"] is restored_node
        assert restored.nodes[restored_node]["label"] is restored_node
        assert restored.graph["key"] is restored_key
        if restored.is_multigraph():
            assert next(iter(restored[restored_node][1])) is restored_key


_PICKLE_VIEW_CASES = [
    (name, kind)
    for name in _CLASSES
    for kind in ("subgraph", "edge_subgraph", "copy", "directed", "undirected", "nested")
] + [(name, "reverse") for name in ("DiGraph", "MultiDiGraph")]


def _pickle_snapshot_view(graph, kind):
    if kind == "subgraph":
        return graph.subgraph(list(graph)[:3])
    if kind == "edge_subgraph":
        return graph.edge_subgraph(list(graph.edges)[:2])
    if kind == "copy":
        return graph.copy(as_view=True)
    if kind == "directed":
        return graph.to_directed(as_view=True)
    if kind == "undirected":
        return graph.to_undirected(as_view=True)
    if kind == "nested":
        return graph.subgraph(list(graph)[:3]).to_directed(as_view=True).reverse(copy=False)
    return graph.reverse(copy=False)


def _pickle_view_layers(graph):
    node = next(iter(graph))
    edge = next(iter(graph.edges))
    attrs = graph[edge[0]][edge[1]]
    if graph.is_multigraph():
        attrs = attrs[edge[2]]
    return graph.graph, graph.nodes[node], attrs


@pytest.mark.parametrize("name,kind", _PICKLE_VIEW_CASES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_view_snapshot_preserves_recursive_attributes(name, kind, protocol):
    graph = getattr(fnx, name)([(0, 1), (1, 2), (2, 0), (3, 3)])
    view = _pickle_snapshot_view(graph, kind)
    layers = _pickle_view_layers(view)
    payload = []
    for attrs in layers:
        attrs.update(owner=view, payload=payload)
        attrs["self"] = attrs
        attrs["graph_data"], attrs["node_data"], attrs["edge_data"] = layers
    # Read logical iteration order without an edge-count length hint, which
    # may independently materialize a nested conversion view.
    nodes, edges = list(view), [edge for edge in view.edges]

    restored = _round_trip(view, protocol)
    restored_layers = _pickle_view_layers(restored)
    assert list(restored) == nodes
    assert list(restored.edges) == edges
    assert fnx.is_frozen(restored)
    for attrs in restored_layers:
        assert attrs["owner"] is restored
        assert attrs["self"] is attrs
        assert attrs["payload"] is restored.graph["payload"]
        for label, expected in zip(("graph_data", "node_data", "edge_data"), restored_layers):
            assert attrs[label] is expected
    restored.graph["payload"].append("restored only")
    assert payload == []
    graph.add_node(99)
    assert 99 not in restored
    with pytest.raises(fnx.NetworkXError, match="Frozen graph"):
        restored.add_node(100)


@pytest.mark.parametrize("name,kind", _PICKLE_VIEW_CASES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
@pytest.mark.parametrize("view_first", (False, True))
def test_pickle_view_snapshot_keeps_outer_dictionary_aliases(name, kind, protocol, view_first):
    graph = getattr(fnx, name)([(0, 1), (1, 2), (2, 0)])
    view = _pickle_snapshot_view(graph, kind)
    layers = _pickle_view_layers(view)
    objects = [view, *layers] if view_first else [*layers, view]
    restored = _round_trip(objects, protocol)
    copied = restored[0] if view_first else restored[-1]
    copied_layers = restored[1:] if view_first else restored[:-1]
    for actual, expected in zip(_pickle_view_layers(copied), copied_layers):
        assert actual is expected
    copied_layers[1]["color"] = "green"
    copied_layers[2]["weight"] = 7
    assert "color" not in layers[1]
    assert "weight" not in layers[2]


@pytest.mark.parametrize("name,kind", _PICKLE_VIEW_CASES)
def test_pickle_view_snapshot_remaps_nodes_and_parallel_keys(name, kind):
    graph = getattr(fnx, name)()
    node, key = _PickleLabel(), _PickleLabel()
    if graph.is_multigraph():
        graph.add_edge(node, "target", key=key, label=key)
    else:
        graph.add_edge(node, "target", label=key)
    view = _pickle_snapshot_view(graph, kind)
    view.graph.update(owner=view, node=node, key=key)
    view.nodes[node]["label"] = node
    restored, copied_node, copied_key = _round_trip(
        [view, node, key], pickle.HIGHEST_PROTOCOL
    )
    assert restored.graph["owner"] is restored
    assert next(iter(restored)) is copied_node
    assert restored.graph["node"] is copied_node
    assert restored.nodes[copied_node]["label"] is copied_node
    assert restored.graph["key"] is copied_key
    edge = next(iter(restored.edges))
    data = restored[edge[0]][edge[1]]
    if restored.is_multigraph():
        assert edge[2] is copied_key
        data = data[copied_key]
    assert data["label"] is copied_key


@pytest.mark.parametrize("name,kind", [
    (name, kind) for name, kind in _PICKLE_VIEW_CASES
    if name in ("MultiGraph", "MultiDiGraph")
])
def test_pickle_view_snapshot_keeps_shared_parallel_key_dictionaries(name, kind):
    graph = getattr(fnx, name)()
    graph.add_edges_from([(0, 1, "first"), (0, 1, "second"), (1, 2, "last")])
    restored = _round_trip(_pickle_snapshot_view(graph, kind), pickle.HIGHEST_PROTOCOL)
    opposite = restored._pred if restored.is_directed() else restored._adj
    for node, row in restored._adj.items():
        for neighbor, keys in row.items():
            assert keys is opposite[neighbor][node]


@pytest.mark.parametrize("name", _CLASSES)
def test_pickle_view_snapshot_excludes_hidden_unpicklable_data(name):
    graph = getattr(fnx, name)([(0, 1), (1, 2)])
    graph.nodes[2]["hidden"] = _Unpicklable()
    view = fnx.subgraph_view(graph, filter_node=lambda node: node < 2)
    restored = _round_trip(view, pickle.HIGHEST_PROTOCOL)
    assert list(restored) == [0, 1]
    assert list(restored.edges()) == [(0, 1)]
    view.nodes[0]["visible"] = _Unpicklable()
    with pytest.raises(ValueError, match="^cannot serialize payload$"):
        pickle.dumps(view)


@pytest.mark.parametrize("name", ("DiGraph", "MultiDiGraph"))
def test_pickle_view_snapshot_keeps_distinct_reciprocal_attributes(name):
    graph = getattr(fnx, name)()
    graph.add_edge(0, 1, direction="forward", payload=[])
    graph.add_edge(1, 0, direction="backward", payload=[])
    view = graph.to_undirected(as_view=True)
    view.graph["owner"] = view
    restored = _round_trip(view, pickle.HIGHEST_PROTOCOL)
    forward, backward = restored[0][1], restored[1][0]
    if restored.is_multigraph():
        forward, backward = forward[0], backward[0]
    assert forward["direction"] == "forward"
    assert backward["direction"] == "backward"
    assert forward is not backward
    assert forward["payload"] is not backward["payload"]
    assert restored.graph["owner"] is restored


@pytest.mark.parametrize("name", ("DiGraph", "MultiDiGraph"))
def test_pickle_view_snapshot_reverse_preserves_parent_class_without_init(name):
    cls = _SUBCLASSES[fnx.__name__, name]
    graph = cls([])
    graph.add_edge(0, 1)
    view = graph.reverse(copy=False)
    view.graph["owner"] = view
    initializations = cls.initializations
    restored = _round_trip(view, pickle.HIGHEST_PROTOCOL)
    assert type(restored) is cls
    assert cls.initializations == initializations
    assert restored.graph["owner"] is restored
    assert list(restored.edges()) == [(1, 0)]
    assert fnx.is_frozen(restored)


@pytest.mark.parametrize("name,kind", _PICKLE_VIEW_CASES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_view_snapshot_preserves_user_instance_state(name, kind, protocol):
    graph = getattr(fnx, name)([(0, 1), (1, 2), (2, 0), (2, 3)])
    view = _pickle_snapshot_view(graph, kind)
    layers = _pickle_view_layers(view)
    payload = {"owner": view, "layers": layers, "items": [1]}
    view.payload = payload
    view._private_payload = payload
    vars(view)[7] = payload
    view.graph["payload"] = payload

    restored, copied_payload = _round_trip([view, payload], protocol)
    assert restored.payload is copied_payload
    assert restored._private_payload is copied_payload
    assert vars(restored)[7] is copied_payload
    assert restored.graph["payload"] is copied_payload
    assert copied_payload["owner"] is restored
    for actual, expected in zip(copied_payload["layers"], _pickle_view_layers(restored)):
        assert actual is expected
    copied_payload["items"].append(2)
    assert payload["items"] == [1]
    graph.add_node(99)
    assert 99 not in restored
    assert fnx.is_frozen(restored)


@pytest.mark.parametrize("name,kind", _PICKLE_VIEW_CASES)
def test_pickle_view_snapshot_propagates_user_instance_errors(name, kind):
    graph = getattr(fnx, name)([(0, 1), (1, 2)])
    view = _pickle_snapshot_view(graph, kind)
    view.payload = _Unpicklable()
    with pytest.raises(ValueError, match="^cannot serialize payload$"):
        pickle.dumps(view)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("through_dict", [False, True])
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_view_snapshot_keeps_replaced_cached_reader(name, through_dict, protocol):
    view = getattr(fnx, name)([(0, 1), (1, 2)]).subgraph([0, 1])
    _ = view.degree
    payload = {"owner": view, "items": [1]}
    if through_dict:
        vars(view)["degree"] = payload
    else:
        view.degree = payload
    assert view.degree is payload
    restored = _round_trip(view, protocol)
    assert restored.degree["owner"] is restored
    assert restored.degree["items"] == [1]
    assert restored.degree["items"] is not payload["items"]
    assert list(restored) == [0, 1]


def _custom_frozen_override(*args, **kwargs):
    return "custom"


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_frozen_status_and_user_override(name, protocol):
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        graph.graph["owner"] = graph
        module.freeze(graph)
        graph.add_node = _custom_frozen_override
        restored = _round_trip(graph, protocol)
        assert module.is_frozen(restored)
        assert restored.graph["owner"] is restored
        assert restored.add_node(2) == "custom"
        with pytest.raises(nx.NetworkXError, match="Frozen graph"):
            restored.add_edge(1, 2)
        assert list(restored) == [0, 1]


class _Unpicklable:
    def __reduce__(self):
        raise ValueError("cannot serialize payload")


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("layer", range(4))
def test_pickle_propagates_user_serialization_errors(name, layer):
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        _attribute_layers(graph)[layer]["payload"] = _Unpicklable()
        with pytest.raises(ValueError, match="^cannot serialize payload$"):
            pickle.dumps(graph)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("mode", ("strict", "hardened"))
def test_pickle_retains_native_compatibility_policy(name, mode):
    with fnx.compatibility_mode(mode):
        graph = getattr(fnx, name)([(0, 1)])
    before = graph.__getstate__()
    restored = _round_trip(graph, pickle.HIGHEST_PROTOCOL)
    after = restored.__getstate__()
    assert after["mode"] == before["mode"] == mode
    assert after["runtime_policy"] == before["runtime_policy"]
    assert list(restored.edges()) == [(0, 1)]


def _graph_and_view_round_trip(graph, view, protocol, order):
    if order == "cycle":
        graph.graph["held"] = view
        restored = _round_trip(graph, protocol)
        return restored, restored.graph["held"]
    objects = [graph, view] if order == "graph_first" else [view, graph]
    restored = _round_trip(objects, protocol)
    return restored if order == "graph_first" else restored[::-1]


def _weighted_view_graph(module, name):
    graph = getattr(module, name)()
    graph.add_nodes_from(range(4))
    graph.add_edge(0, 1, weight=2)
    graph.add_edge(1, 2, weight=3)
    graph.add_edge(1, 1, weight=5)
    if graph.is_multigraph():
        graph.add_edge(0, 1, weight=7)
    return graph


@pytest.mark.parametrize("name", ("DiGraph", "MultiDiGraph"))
@pytest.mark.parametrize("accessor", ("in_edges", "out_edges"))
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("order", ("graph_first", "view_first", "cycle"))
def test_pickle_directional_edge_report_stays_callable_on_its_owner(
    name, accessor, protocol, order
):
    observations = []
    for module in (nx, fnx):
        graph = _weighted_view_graph(module, name)
        restored, report = _graph_and_view_round_trip(
            graph, getattr(graph, accessor), protocol, order
        )
        assert report is getattr(restored, accessor)
        assert report._graph is restored
        before = list(report)
        restored.remove_edge(1, 2)
        restored.add_edge(3, 1, weight=11)
        edge = (3, 1, 0) if restored.is_multigraph() else (3, 1)
        attrs = restored[3][1][0] if restored.is_multigraph() else restored[3][1]
        assert report[edge] is attrs
        attrs["weight"] = 13
        assert not graph.has_edge(3, 1)
        observations.append((type(report).__name__, before, list(report),
                             list(report(1, data="weight")), list(report.items())))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
@pytest.mark.parametrize("order", ("graph_first", "view_first", "cycle"))
def test_pickle_edge_view_keeps_restored_owner_and_live_readers(name, protocol, order):
    observations = []
    for module in (nx, fnx):
        graph = _weighted_view_graph(module, name)
        restored, view = _graph_and_view_round_trip(graph, graph.edges, protocol, order)
        assert view._graph is restored
        before = list(view)
        restored.add_edge(2, 3, weight=11)
        _edge_data(restored)["weight"] = 13
        edge = (0, 1, 0) if restored.is_multigraph() else (0, 1)
        assert view[edge] is _edge_data(restored)
        assert view[edge]["weight"] == 13
        options = {"data": "weight"}
        if restored.is_multigraph():
            options["keys"] = True
        after = (list(view), list(view(**options)), len(view))
        repeated_graph, repeated_view = _round_trip([restored, view], protocol)
        assert repeated_view._graph is repeated_graph
        assert list(repeated_view) == list(view)
        assert _edge_data(graph)["weight"] == 2
        assert not graph.has_edge(2, 3)
        observations.append((before, after))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("spelling", ("bare", "false", "nbunch", "data", "default"))
def test_edge_view_empty_projection_keeps_identity_and_pickle_owner(protocol, spelling):
    for module in (nx, fnx):
        graph = module.Graph([(0, 1)])
        view = graph.edges
        if spelling == "bare":
            selected = view()
        elif spelling == "false":
            selected = view(data=False)
        elif spelling == "nbunch":
            selected = view(nbunch=None, data=False)
        elif spelling == "data":
            selected = view.data(data=False)
        else:
            selected = view.data(data=False, default="ignored")
        assert selected is view
        restored, restored_view = _round_trip([graph, selected], protocol)
        assert type(restored_view).__name__ == "EdgeView"
        assert restored_view._graph is restored
        restored.add_edge(1, 2)
        assert list(restored_view) == [(0, 1), (1, 2)]
        assert not graph.has_edge(1, 2)


@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize(
    ("restricted", "order"),
    (
        (False, "graph_first"),
        (False, "view_first"),
        (False, "cycle"),
        (True, "graph_first"),
        (True, "view_first"),
    ),
)
@pytest.mark.parametrize("data", (False, True, "weight", None, ("metric", 1)))
def test_pickle_edge_data_view_keeps_projection_and_live_owner(
    protocol, order, data, restricted
):
    # NetworkX reconstructs restricted readers through graph.nbunch_iter.
    # Keep owner-attribute cycles to unrestricted readers, whose restoration
    # does not require a graph that is itself still being unpickled.
    observations = []
    for module in (nx, fnx):
        graph = _weighted_view_graph(module, "Graph")
        graph[0][1][("metric", 1)] = 17
        default = ["missing"]
        nbunch = [1, 1, 99] if restricted else None
        view = graph.edges.data(data=data, default=default, nbunch=nbunch)
        view_name = type(view).__name__
        restored, view = _graph_and_view_round_trip(graph, view, protocol, order)
        assert type(view).__name__ == view_name
        before = list(view)
        restored.add_edge(1, 3, weight=11)
        restored.add_edge(99, 3, weight=19)
        restored[0][1]["weight"] = 13
        restored[0][1][("metric", 1)] = 23
        after = list(view)
        if data is True:
            for source, target, attrs in view:
                assert attrs is restored[source][target]
        repeated_graph, repeated_view = _round_trip([restored, view], protocol)
        repeated_graph.add_edge(1, 4, weight=29)
        repeated = list(repeated_view)
        if restricted:
            assert all(99 not in edge[:2] for edge in after)
            restored.remove_node(1)
            with pytest.raises(KeyError) as error:
                list(view)
            assert error.value.args == (1,)
        assert graph[0][1]["weight"] == 2
        assert not graph.has_edge(1, 3)
        observations.append((before, after, repeated))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
@pytest.mark.parametrize("order", ("graph_first", "view_first"))
@pytest.mark.parametrize("removed", ((1,), (1, 2)))
def test_pickle_edge_data_view_revalidates_saved_node_selection(
    protocol, order, removed
):
    observations = []
    for module in (nx, fnx):
        graph = _weighted_view_graph(module, "Graph")
        view = graph.edges.data(data="weight", nbunch=[1, 2, 99])
        assert (1, 0, 2) in view  # Populate any membership cache before dumping.
        graph.remove_nodes_from(removed)
        restored, view = _graph_and_view_round_trip(graph, view, protocol, order)
        assert list(view) == []
        restored.add_edge(1, 3, weight=11)
        restored.add_edge(2, 4, weight=13)
        restored.add_edge(99, 5, weight=17)
        after = list(view)
        assert after == ([(2, 4, 13)] if removed == (1,) else [])
        assert (1, 3, 11) not in view
        assert (99, 5, 17) not in view
        observations.append(after)
    assert observations[0] == observations[1]


@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_edge_data_view_preserves_attribute_cycles_and_outer_aliases(protocol):
    for module in (nx, fnx):
        graph = module.Graph([(0, 1)])
        view = graph.edges.data()
        attrs = graph[0][1]
        attrs["view"] = view
        attrs["self"] = attrs
        restored, restored_view, restored_attrs = _round_trip(
            [graph, view, attrs], protocol
        )
        assert restored[0][1] is restored_attrs
        assert restored_attrs["view"] is restored_view
        assert restored_attrs["self"] is restored_attrs
        assert next(iter(restored_view))[2] is restored_attrs
        restored.add_edge(1, 2)
        assert len(restored_view) == 2


class _PickleSelector:
    def __init__(self):
        self.armed = True

    def __hash__(self):
        if self.armed:
            raise RuntimeError("attribute projection happened during pickle")
        return 123


@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_edge_data_view_does_not_evaluate_attribute_selector(protocol):
    for module in (nx, fnx):
        graph = module.Graph([(0, 1)])
        selector = _PickleSelector()
        view = graph.edges.data(data=selector, default="absent")
        restored, restored_view, restored_selector = _round_trip(
            [graph, view, selector], protocol
        )
        assert restored_view._data is restored_selector
        restored_selector.armed = False
        assert list(restored_view) == [(0, 1, "absent")]
        restored.add_edge(1, 2)
        assert list(restored_view) == [(0, 1, "absent"), (1, 2, "absent")]
        assert selector.armed


@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
def test_pickle_edge_data_view_preserves_self_referential_default(protocol):
    for module in (nx, fnx):
        graph = module.Graph([(0, 1)])
        default = {}
        view = graph.edges.data(data="missing", default=default)
        default["view"] = view
        restored_view, restored_default = _round_trip([view, default], protocol)
        assert restored_default["view"] is restored_view
        assert next(iter(restored_view))[2] is restored_default


_DEGREE_VIEWS = (
    ("MultiGraph", "degree"),
    ("MultiDiGraph", "degree"),
    ("DiGraph", "in_degree"),
    ("DiGraph", "out_degree"),
    ("MultiDiGraph", "in_degree"),
    ("MultiDiGraph", "out_degree"),
)


@pytest.mark.parametrize("name, accessor", _DEGREE_VIEWS)
@pytest.mark.parametrize("configuration", ("bare", "weighted", "subset"))
@pytest.mark.parametrize("protocol", (2, pickle.HIGHEST_PROTOCOL))
@pytest.mark.parametrize("order", ("graph_first", "view_first", "cycle"))
def test_pickle_degree_view_keeps_direction_weight_subset_and_owner(
    name, accessor, configuration, protocol, order
):
    observations = []
    for module in (nx, fnx):
        graph = _weighted_view_graph(module, name)
        view = getattr(graph, accessor)
        if configuration == "weighted":
            view = view(weight="weight")
        elif configuration == "subset":
            view = view([0, 2], weight="weight")
        restored, view = _graph_and_view_round_trip(graph, view, protocol, order)
        assert view._graph is restored
        before = (list(view), view[0], len(view))
        restored.add_edge(2, 3, weight=11)
        _edge_data(restored)["weight"] = 13
        after = (list(view), view[0], len(view), list(view([0, 1], weight="weight")))
        repeated_graph, repeated_view = _round_trip([restored, view], protocol)
        assert repeated_view._graph is repeated_graph
        assert list(repeated_view) == list(view)
        assert repeated_view[0] == view[0]
        assert _edge_data(graph)["weight"] == 2
        assert not graph.has_edge(2, 3)
        observations.append((before, after))
    assert observations[0] == observations[1]



def _node_report(graph, kind, default="absent"):
    if kind == "nodes":
        return graph.nodes
    if kind == "data":
        return graph.nodes(data=True)
    return graph.nodes(data="color", default=default)


def _node_report_values(report, kind):
    if kind == "data":
        return [(node, dict(attrs)) for node, attrs in report]
    return list(report)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("order", ("graph_first", "view_first", "cycle"))
def test_pickle_node_reports_keep_type_mapping_and_restored_graph(name, kind, protocol, order):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1), (1, 2)])
        graph.nodes[0]["color"] = "red"
        graph.nodes[2]["color"] = "blue"
        report = _node_report(graph, kind)
        expected = _node_report_values(report, kind)
        restored, report = _graph_and_view_round_trip(graph, report, protocol, order)
        assert type(report).__name__ == ("NodeView" if kind == "nodes" else "NodeDataView")
        assert _node_report_values(report, kind) == expected
        if kind != "attribute":
            assert report[0] is restored.nodes[0]
        if kind == "nodes":
            assert report() is report
            assert report & {0, 2, 99} == {0, 2}
            assert list(report.data("color", default="absent")) == [
                (0, "red"), (1, "absent"), (2, "blue")
            ]

        restored.add_node(3, color="green")
        restored.remove_node(1)
        restored.nodes[0]["color"] = "orange"
        after = _node_report_values(report, kind)
        assert len(report) == 3
        assert (3 in report) if kind == "nodes" else ((3, report[3]) in report)
        repeated_graph, repeated_report = _round_trip([restored, report], protocol)
        assert type(repeated_report).__name__ == type(report).__name__
        assert _node_report_values(repeated_report, kind) == after
        repeated_graph.add_node(4, color="purple")
        assert len(repeated_report) == 4
        if kind != "attribute":
            assert repeated_report[4] is repeated_graph.nodes[4]
        else:
            assert repeated_report[4] == "purple"
        assert list(graph) == [0, 1, 2]
        assert graph.nodes[0]["color"] == "red"
        observations.append((expected, after))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", _PROTOCOLS)
@pytest.mark.parametrize("view_first", (False, True))
def test_pickle_node_reports_preserve_store_row_and_report_cycles(name, protocol, view_first):
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        store = graph._node
        nodes = graph.nodes
        data = graph.nodes(data=True)
        default = {}
        selected = graph.nodes(data="payload", default=default)
        default["report"] = selected
        payload = [nodes, data, selected]
        row = graph.nodes[0]
        row.update(owner=graph, nodes=nodes, data=data, store=store, payload=payload)
        row["self"] = row
        parts = [graph, store, nodes, data, selected, row, default, payload]
        if view_first:
            parts = parts[2:] + parts[:2]
        for _ in range(2):
            parts = _round_trip(parts, protocol)
            ordered = parts[-2:] + parts[:-2] if view_first else parts
            restored, store, nodes, data, selected, row, default, payload = ordered
            assert restored._node is store
            assert restored.nodes[0] is row
            assert nodes[0] is row
            assert data[0] is row
            assert row["owner"] is restored
            assert row["nodes"] is nodes
            assert row["data"] is data
            assert row["store"] is store
            assert row["self"] is row
            assert row["payload"] is payload
            assert payload[0] is nodes
            assert payload[1] is data
            assert payload[2] is selected
            assert selected[0] is payload
            assert selected[1] is default
            assert default["report"] is selected
            restored.add_node(9)
            assert 9 in nodes
            assert data[9] is restored.nodes[9]
            assert selected[9] is default


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_standalone_node_reports_do_not_serialize_unrelated_graph_data(
    name, kind, protocol
):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        graph.nodes[0]["color"] = "red"
        graph.graph["unrelated"] = _Unpicklable()
        _edge_data(graph)["unrelated"] = _Unpicklable()
        graph.unrelated = _Unpicklable()
        report = _node_report(graph, kind)
        restored = _round_trip(report, protocol)
        assert type(restored).__name__ == type(report).__name__
        assert _node_report_values(restored, kind) == _node_report_values(report, kind)
        graph.add_node(2, color="blue")
        assert len(restored) == 2
        observations.append(_node_report_values(restored, kind))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_node_projection_preserves_unselected_attribute_serialization(name, protocol):
    for module in (nx, fnx):
        graph = getattr(module, name)()
        graph.add_node(0, color="red", unselected=_Unpicklable())
        report = graph.nodes(data="color")
        # A projection persists its complete node mapping, as NetworkX does;
        # materializing just the requested values would hide this error.
        with pytest.raises(ValueError, match="^cannot serialize payload$"):
            _round_trip(report, protocol)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
@pytest.mark.parametrize("order", ("graph_first", "view_first"))
def test_pickle_node_report_retains_captured_native_store_after_reassignment(
    name, kind, protocol, order
):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, name)()
        graph.add_nodes_from([(0, {"color": "old"}), (1, {})])
        report = _node_report(graph, kind)
        original = _node_report_values(report, kind)
        graph._node = {"replacement": {"color": "new"}}
        graph._adj = {"replacement": {}}
        if graph.is_directed():
            graph._pred = {"replacement": {}}
        restored, report = _graph_and_view_round_trip(graph, report, protocol, order)
        assert list(restored) == ["replacement"]
        assert _node_report_values(report, kind) == original
        restored.add_node("later", color="later")
        assert len(report) == 2
        assert "later" not in report
        observations.append((list(restored), _node_report_values(report, kind)))
    assert observations[0] == observations[1]


class _ReducingNodeStore(dict):
    def __reduce__(self):
        return (type(self), (), {"restored_by_reducer": True}, None, iter(self.items()))


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("mapping_class", (_PickleDict, UserDict, _ReducingNodeStore))
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_node_reports_keep_assigned_mapping_protocol(name, kind, mapping_class, protocol):
    observations = []
    for module in (nx, fnx):
        graph = _with_assigned_storage(module, name, mapping_class)
        report = _node_report(graph, kind)
        restored, report, store = _round_trip([graph, report, graph._node], protocol)
        assert type(store) is mapping_class
        assert restored._node is store
        if mapping_class is _ReducingNodeStore:
            assert store.restored_by_reducer
        if kind != "attribute":
            assert report[0] is store[0]
        restored.add_node(2, color="green")
        assert len(report) == 3
        assert report[2] is store[2] if kind != "attribute" else report[2] == "green"
        observations.append(_node_report_values(report, kind))
    assert observations[0] == observations[1]


_NODE_REPORT_GRAPH_VIEWS = [
    (name, kind)
    for name in _CLASSES
    for kind in ("subgraph", "directed", "undirected")
] + [(name, "reverse") for name in ("DiGraph", "MultiDiGraph")]


@pytest.mark.parametrize("name,view_kind", _NODE_REPORT_GRAPH_VIEWS)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_graph_view_node_reports_keep_visible_data_and_attribute_rows(
    name, view_kind, kind, protocol
):
    observations = []
    for module in (nx, fnx):
        for order in ("graph_first", "view_first"):
            parent = getattr(module, name)([(0, 1), (1, 2), (2, 0), (3, 3)])
            parent.nodes[0]["color"] = "red"
            graph = _pickle_snapshot_view(parent, view_kind)
            report = _node_report(graph, kind)
            expected = _node_report_values(report, kind)
            restored, report = _graph_and_view_round_trip(graph, report, protocol, order)
            assert type(report).__name__ == ("NodeView" if kind == "nodes" else "NodeDataView")
            assert _node_report_values(report, kind) == expected
            assert module.is_frozen(restored)
            restored.nodes[0]["color"] = "green"
            if kind != "attribute":
                assert report[0] is restored.nodes[0]
            else:
                assert report[0] == "green"
            repeated_graph, repeated_report = _round_trip([restored, report], protocol)
            repeated_graph.nodes[0]["color"] = "blue"
            assert repeated_report[0] is repeated_graph.nodes[0] if kind != "attribute" else (
                repeated_report[0] == "blue"
            )
            assert parent.nodes[0]["color"] == "red"
            observations.append((expected, _node_report_values(repeated_report, kind)))
    assert observations[0] == observations[1] == observations[2] == observations[3]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_filtered_node_reports_keep_the_visible_snapshot_boundary(name, kind, protocol):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1), (1, 9)])
        graph.nodes[0]["color"] = "red"
        graph.nodes[9]["hidden"] = _Unpicklable()
        graph.graph["unrelated"] = _Unpicklable()
        graph = graph.subgraph([0, 1])
        if module is nx:
            # FNX graph views intentionally persist visible concrete snapshots.
            # The corresponding concrete NetworkX graph is the data oracle.
            graph = graph.copy()
        report = _node_report(graph, kind)
        restored = _round_trip(report, protocol)
        assert type(restored).__name__ == type(report).__name__
        assert len(restored) == 2
        observations.append(_node_report_values(restored, kind))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("name,view_kind", _NODE_REPORT_GRAPH_VIEWS)
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_node_report_pickle_does_not_couple_frozen_snapshot_topology_to_parent(
    name, view_kind, protocol
):
    parent = getattr(fnx, name)([(0, 1), (1, 2), (2, 0), (3, 3)])
    graph = _pickle_snapshot_view(parent, view_kind)
    report = graph.nodes
    report_belongs_to_parent = report is parent.nodes
    restored_parent, restored_graph, restored_report = _round_trip(
        [parent, graph, report], protocol
    )
    original_nodes = list(restored_graph)
    restored_parent.add_edge("new-source", "new-target")
    assert list(restored_graph) == original_nodes
    assert set(restored_graph._adj) == set(original_nodes)
    assert restored_graph.nodes[0] is restored_parent.nodes[0]
    if report_belongs_to_parent:
        # reverse.nodes is the parent's literal report. The reverse graph
        # itself retains FNX's independently frozen snapshot topology.
        assert "new-source" in restored_report
    else:
        assert list(restored_report) == original_nodes


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_node_data_view_does_not_evaluate_attribute_selector(name, protocol):
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        selector = _PickleSelector()
        report = graph.nodes(data=selector, default="absent")
        restored, report, selector = _round_trip([graph, report, selector], protocol)
        assert report._data is selector
        selector.armed = False
        assert list(report) == [(0, "absent"), (1, "absent")]
        restored.add_node(2)
        assert list(report) == [(0, "absent"), (1, "absent"), (2, "absent")]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_node_report_preserves_label_and_attribute_key_identity(name, protocol):
    for module in (nx, fnx):
        graph = getattr(module, name)()
        node, attribute = _PickleLabel(), _PickleLabel()
        graph.add_node(node)
        graph.nodes[node][attribute] = node
        nodes = graph.nodes
        selected = graph.nodes(data=attribute)
        restored_nodes, restored_selected, restored_node, restored_attribute = _round_trip(
            [nodes, selected, node, attribute], protocol
        )
        assert next(iter(restored_nodes)) is restored_node
        assert next(iter(restored_nodes[restored_node])) is restored_attribute
        assert restored_nodes[restored_node][restored_attribute] is restored_node
        assert restored_selected[restored_node] is restored_node


@pytest.mark.parametrize("source_kind", ("assigned", "subgraph", "directed"))
@pytest.mark.parametrize("protocol", _PROTOCOLS)
def test_pickle_logical_node_data_view_preserves_default_cycles(source_kind, protocol):
    for module in (nx, fnx):
        graph = module.Graph([(0, 1), (1, 2)])
        if source_kind == "assigned":
            graph._node = {node: dict(attrs) for node, attrs in graph.nodes(data=True)}
        elif source_kind == "subgraph":
            graph = graph.subgraph([0, 1])
        else:
            graph = graph.to_directed(as_view=True)
        default = {}
        report = graph.nodes(data="missing", default=default)
        default["report"] = report
        for _ in range(2):
            report, default = _round_trip([report, default], protocol)
            assert type(report).__name__ == "NodeDataView"
            assert report._default is default
            assert report[0] is default
            assert default["report"] is report
            assert all(value is default for _, value in report)


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("kind", ("nodes", "data", "attribute"))
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
def test_pickle_raw_native_node_reports_preserve_rows_without_graph_state(name, kind, protocol):
    observations = []
    for module in (nx, fnx):
        graph = getattr(module, name)([(0, 1)])
        graph.nodes[0]["color"] = "red"
        graph.graph["unrelated"] = _Unpicklable()
        _edge_data(graph)["unrelated"] = _Unpicklable()
        if module is fnx:
            descriptor = fnx._private_native_method(graph, fnx._RAW_NODE_VIEWS_BY_CLASS)
            nodes = descriptor.__get__(graph, type(graph))
            assert fnx._NODE_VIEW_GRAPH_OWNER.get(id(nodes)) is None
        else:
            nodes = graph.nodes
        if kind == "nodes":
            report = nodes
        elif kind == "data":
            report = nodes(data=True)
        else:
            report = nodes(data="color", default="absent")
        restored, row = _round_trip([report, nodes[0]], protocol)
        assert type(restored).__name__ == ("NodeView" if kind == "nodes" else "NodeDataView")
        if kind != "attribute":
            assert restored[0] is row
        row["color"] = "blue"
        if kind == "attribute":
            assert restored[0] == "blue"
        else:
            assert restored[0]["color"] == "blue"
        assert graph.nodes[0]["color"] == "red"
        observations.append(_node_report_values(restored, kind))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("name", _CLASSES)
@pytest.mark.parametrize("protocol", (0, pickle.HIGHEST_PROTOCOL))
@pytest.mark.parametrize("parent_first", (False, True))
def test_node_report_pickle_preserves_native_shallow_copy_snapshot_topology(
    name, protocol, parent_first
):
    parent = getattr(fnx, name)([(0, 1)])
    graph = copy.copy(parent)
    report = graph.nodes
    parts = [parent, graph, report] if parent_first else [graph, parent, report]
    parts = _round_trip(parts, protocol)
    restored_parent, restored_graph, restored_report = (
        parts if parent_first else [parts[1], parts[0], parts[2]]
    )
    assert list(restored_graph) == [0, 1]
    assert restored_graph.nodes[0] is restored_parent.nodes[0]
    restored_parent.add_edge("parent-source", "parent-target")
    assert list(restored_graph) == [0, 1]
    assert set(restored_graph._adj) == {0, 1}
    # The captured native reader belongs to the shared native source. Keeping
    # that association must not merge a separately persisted copy's topology.
    assert "parent-source" in restored_report
    restored_graph.add_edge("copy-source", "copy-target")
    assert "copy-source" not in restored_parent
    assert "copy-source" not in restored_report
    assert set(restored_graph._adj) == set(restored_graph)
    assert set(restored_parent._adj) == set(restored_parent)
