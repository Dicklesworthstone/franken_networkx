"""Tree JSON import must retain depth-first construction and update order."""

import copy
import importlib
import json

import franken_networkx as fnx
import networkx as nx
import pytest


_ROUTES = ("top", "readwrite", "module", "backend")


def _read(payload, route, **options):
    if route == "backend":
        return nx.tree_graph(payload, backend="franken_networkx", **options)
    if route == "readwrite":
        return fnx.readwrite.tree_graph(payload, **options)
    if route == "module":
        module = importlib.import_module("franken_networkx.readwrite.json_graph.tree")
        return module.tree_graph(payload, **options)
    return fnx.tree_graph(payload, **options)


def _snapshot(graph):
    return (
        list(graph.nodes(data=True)),
        [(node, list(graph[node])) for node in graph],
        list(graph.edges(data=True)),
    )


@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("custom_names", (False, True))
@pytest.mark.parametrize("integer_ids", (False, True))
def test_tree_import_repeated_identifiers_apply_ancestor_attrs_last(
    route, custom_names, integer_ids,
):
    ident, children = ("node", "branches") if custom_names else ("id", "children")
    root, branch, leaf = (0, 1, 2) if integer_ids else ("root", "branch", "leaf")
    payload = {
        ident: root,
        "rank": "root",
        children: [{
            ident: branch,
            "rank": "outer",
            "outer_only": 1,
            children: [{
                ident: leaf,
                children: [
                    {ident: branch, "rank": "inner", "inner_only": 2},
                    {ident: root, "rank": "descendant"},
                ],
            }],
        }],
    }
    # This is ordinary serialized JSON: no custom mapping or label hooks.
    payload = json.loads(json.dumps(payload))
    before = copy.deepcopy(payload)
    options = {"ident": ident, "children": children}
    expected = nx.tree_graph(payload, backend="networkx", **options)

    actual = _read(payload, route, **options)

    assert isinstance(actual, fnx.DiGraph)
    assert _snapshot(actual) == _snapshot(expected)
    assert actual.nodes[branch] == {"rank": "outer", "outer_only": 1, "inner_only": 2}
    assert actual.nodes[root]["rank"] == "descendant"
    assert payload == before


@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("with_attrs", (False, True))
def test_tree_import_unique_tree_roundtrip_retains_node_and_edge_order(route, with_attrs):
    source = nx.DiGraph()
    source.add_edges_from([
        ("root", "left"), ("root", "right"), ("left", "deep"),
        ("left", "leaf"), ("deep", "bottom"), ("right", "last"),
    ])
    if with_attrs:
        for position, node in enumerate(source):
            source.nodes[node].update(rank=position, label=node, enabled=True)
    payload = json.loads(json.dumps(nx.tree_data(source, "root")))
    expected = nx.tree_graph(payload, backend="networkx")

    actual = _read(payload, route)

    assert _snapshot(actual) == _snapshot(expected)


@pytest.mark.parametrize("route", _ROUTES)
def test_tree_import_reads_parent_attributes_after_child_provider(route):
    def payload(events):
        branch = {"id": "branch", "phase": "before"}

        def children():
            events.append("children")
            branch["phase"] = "after"
            yield {"id": "leaf", "payload": {"values": [1, 2, 3]}}

        branch["children"] = children()
        return {"id": "root", "children": [branch]}

    expected_events, actual_events = [], []
    expected = nx.tree_graph(payload(expected_events), backend="networkx")

    actual = _read(payload(actual_events), route)

    assert _snapshot(actual) == _snapshot(expected)
    assert actual.nodes["branch"]["phase"] == "after"
    assert actual_events == expected_events == ["children"]


@pytest.mark.parametrize("route", _ROUTES)
def test_tree_import_reads_root_children_before_root_attributes(route):
    class RootRecord(dict):
        def get(self, key, default=None):
            if key == "children":
                self["phase"] = "children-read"
            return super().get(key, default)

    def payload():
        return RootRecord(id="root", phase="before", children=[{"id": "leaf"}])

    expected = nx.tree_graph(payload(), backend="networkx")

    actual = _read(payload(), route)

    assert _snapshot(actual) == _snapshot(expected)
    assert actual.nodes["root"]["phase"] == "children-read"


def test_tree_import_preserves_graph_mutation_hooks(monkeypatch):
    payload = {
        "id": "root",
        "rank": 0,
        "children": [{
            "id": "branch", "rank": 1,
            "children": [{"id": "leaf", "rank": 2}],
        }],
    }

    def run(module):
        events = []
        graph_type = module.DiGraph

        class RecordingDiGraph(graph_type):
            def add_node(self, node_for_adding, **attrs):
                events.append(("node", node_for_adding, dict(attrs)))
                return super().add_node(node_for_adding, **attrs)

            def add_edge(self, u_of_edge, v_of_edge, **attrs):
                events.append(("edge", u_of_edge, v_of_edge))
                return super().add_edge(u_of_edge, v_of_edge, **attrs)

        with monkeypatch.context() as patch:
            patch.setattr(module, "DiGraph", RecordingDiGraph)
            graph = module.tree_graph(copy.deepcopy(payload))
        return graph, events

    expected, expected_events = run(nx)

    actual, actual_events = run(fnx)

    assert _snapshot(actual) == _snapshot(expected)
    assert actual_events == expected_events
    assert actual_events == [
        ("node", "root", {"rank": 0}),
        ("edge", "root", "branch"),
        ("edge", "branch", "leaf"),
        ("node", "leaf", {"rank": 2}),
        ("node", "branch", {"rank": 1}),
    ]


@pytest.mark.parametrize("route", _ROUTES)
def test_tree_import_keeps_rich_attribute_objects_and_tuple_labels(route):
    attributes = {"values": [1, 2, 3]}
    payload = {
        "id": ("root", 1),
        "children": [{
            "id": ("branch", 2), "payload": attributes,
            "children": [{"id": ("branch", 2), "payload": {"temporary": True}}],
        }],
    }
    expected = nx.tree_graph(payload, backend="networkx")

    actual = _read(payload, route)

    assert _snapshot(actual) == _snapshot(expected)
    assert actual.nodes[("branch", 2)]["payload"] is attributes
