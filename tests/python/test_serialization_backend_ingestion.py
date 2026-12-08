"""Owned serialization readers must be usable through NetworkX dispatch."""

import copy
import io
import json

import franken_networkx as fnx
import networkx as nx
import pytest


GRAPH_TYPES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")


def _read(algorithm, dispatch, payload, **kwargs):
    if dispatch == "direct":
        return getattr(fnx, algorithm)(payload, **kwargs)
    return getattr(nx, algorithm)(payload, backend="franken_networkx", **kwargs)


def _edge_rows(graph):
    def endpoints(u, v):
        return (u, v) if graph.is_directed() else frozenset((u, v))

    if graph.is_multigraph():
        return {
            (endpoints(u, v), key): dict(data)
            for u, v, key, data in graph.edges(keys=True, data=True)
        }
    return {endpoints(u, v): dict(data) for u, v, data in graph.edges(data=True)}


def _assert_graph(actual, expected):
    graph_type = type(expected).__name__
    assert isinstance(actual, getattr(fnx, graph_type))
    assert actual.is_directed() == expected.is_directed()
    assert actual.is_multigraph() == expected.is_multigraph()
    assert dict(actual.graph) == dict(expected.graph)
    assert dict(actual.nodes(data=True)) == dict(expected.nodes(data=True))
    assert _edge_rows(actual) == _edge_rows(expected)


def _source_graph(graph_type):
    graph = getattr(nx, graph_type)(name="ingestion", revision=3)
    graph.add_node("1", color="red", code="10")
    graph.add_node("2", color="blue", code="20")
    graph.add_node("3", color="green", code="30")
    edge = {"weight": 2.5, "capacity": 7, "enabled": True}
    if graph.is_multigraph():
        graph.add_edge("1", "2", key=7, **edge)
        graph.add_edge("1", "2", key=9, weight=4.0, capacity=11)
        graph.add_edge("2", "2", key=13, weight=1.0)
    else:
        graph.add_edge("1", "2", **edge)
        graph.add_edge("2", "2", weight=1.0)
    return graph


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("custom_schema", [False, True])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize("reader", ["adjacency_graph", "cytoscape_graph"])
def test_json_backend_ingestion_preserves_graph_rows(
    graph_type, custom_schema, dispatch, reader
):
    graph = _source_graph(graph_type)
    graph.graph["metadata"] = {"tags": ["one", "two"]}
    graph.nodes["1"]["payload"] = {"values": [1, 2, 3]}
    if reader == "adjacency_graph":
        options = {"attrs": {"id": "node", "key": "edge"}} if custom_schema else {}
        payload = nx.adjacency_data(graph, **options)
    else:
        options = {"name": "display", "ident": "identifier"} if custom_schema else {}
        payload = nx.cytoscape_data(graph, **options)
    payload = json.loads(json.dumps(payload))
    before = copy.deepcopy(payload)
    expected = getattr(nx, reader)(payload, backend="networkx", **options)

    actual = _read(reader, dispatch, payload, **options)

    _assert_graph(actual, expected)
    assert payload == before
    assert actual.nodes["1"]["payload"] == {"values": [1, 2, 3]}
    assert actual.graph["metadata"] == {"tags": ["one", "two"]}


@pytest.mark.parametrize("custom_schema", [False, True])
@pytest.mark.parametrize("single_node", [False, True])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_tree_backend_ingestion_keeps_nested_nodes(custom_schema, single_node, dispatch):
    graph = nx.DiGraph()
    graph.add_node("root", payload={"rank": 0})
    if not single_node:
        graph.add_edge("root", "left")
        graph.add_edge("root", "right")
        graph.add_edge("left", "leaf")
        graph.nodes["leaf"]["payload"] = [1, 2]
    options = {"ident": "node", "children": "branches"} if custom_schema else {}
    payload = json.loads(json.dumps(nx.tree_data(graph, "root", **options)))
    before = copy.deepcopy(payload)
    expected = nx.tree_graph(payload, backend="networkx", **options)

    actual = _read("tree_graph", dispatch, payload, **options)

    _assert_graph(actual, expected)
    assert list(actual) == list(expected)
    assert payload == before


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("force_multigraph", [False, True])
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_graphml_backend_ingestion_honors_graph_and_conversion_options(
    graph_type, force_multigraph, node_type, dispatch
):
    graph = _source_graph(graph_type)
    graph.graph["node_default"] = {"color": "gray"}
    graph.graph["edge_default"] = {"capacity": 1}
    payload = "\n".join(nx.generate_graphml(graph))
    options = {
        "node_type": node_type,
        "edge_key_type": str,
        "force_multigraph": force_multigraph,
    }
    expected = nx.parse_graphml(payload, backend="networkx", **options)

    actual = _read("parse_graphml", dispatch, payload, **options)

    _assert_graph(actual, expected)
    assert actual.graph["node_default"] == {"color": "gray"}
    assert actual.graph["edge_default"] == {"capacity": 1}
    assert all(isinstance(node, node_type) for node in actual)


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_graphml_backend_ingestion_keeps_default_parser_options(graph_type, dispatch):
    graph = getattr(nx, graph_type)()
    graph.add_nodes_from(["1", "2", "isolated"])
    graph.add_edge("1", "2")
    if graph.is_multigraph():
        graph.add_edge("1", "2", key=7)
    payload = "\n".join(nx.generate_graphml(graph))
    expected = nx.parse_graphml(payload, backend="networkx")

    actual = _read("parse_graphml", dispatch, payload)

    _assert_graph(actual, expected)


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("label", ["label", None, "code"])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_gml_backend_ingestion_preserves_values_and_label_options(graph_type, label, dispatch):
    graph = _source_graph(graph_type)
    graph.graph["metadata"] = {"tags": ["one", "two"]}
    graph.nodes["1"]["payload"] = {"values": [1, 2, 3]}
    payload = ("\n".join(nx.generate_gml(graph)) + "\n").encode("ascii")
    options = {"label": label}
    expected = nx.read_gml(io.BytesIO(payload), backend="networkx", **options)
    stream = io.BytesIO(payload)

    actual = _read("read_gml", dispatch, stream, **options)

    _assert_graph(actual, expected)
    assert not stream.closed
    assert stream.tell() == len(payload)
    assert actual.graph["metadata"] == {"tags": ["one", "two"]}


@pytest.mark.parametrize("extension", [".gml", ".gml.gz", ".gml.bz2"])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_gml_backend_ingestion_opens_compressed_paths(tmp_path, extension, dispatch):
    graph = _source_graph("MultiDiGraph")
    path = tmp_path / ("graph" + extension)
    nx.write_gml(graph, path)
    expected = nx.read_gml(path, backend="networkx", destringizer=int)

    actual = _read("read_gml", dispatch, path, destringizer=int)

    _assert_graph(actual, expected)
    assert set(actual) == {1, 2, 3}


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize(
    "reader,payload,options",
    [
        ("adjacency_graph", {"nodes": [{}], "adjacency": [[]]}, {}),
        ("cytoscape_graph", {}, {"name": "same", "ident": "same"}),
        ("tree_graph", {"id": "root", "children": [{}]}, {}),
        (
            "parse_graphml",
            '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
            '<graph edgedefault="undirected"><node id="1">'
            '<data key="missing">value</data></node></graph></graphml>',
            {},
        ),
        ("read_gml", b'graph [ node [ id 0 label "one" ] node [ id 0 label "two" ] ]', {}),
    ],
)
def test_serialization_backend_ingestion_keeps_parser_errors(reader, payload, options, dispatch):
    def fresh_input():
        return io.BytesIO(payload) if reader == "read_gml" else copy.deepcopy(payload)

    with pytest.raises(Exception) as reference:
        getattr(nx, reader)(fresh_input(), backend="networkx", **options)
    with pytest.raises(type(reference.value)) as actual:
        _read(reader, dispatch, fresh_input(), **options)
    assert str(actual.value) == str(reference.value)


@pytest.mark.parametrize("reader", ["node_link_graph", "adjacency_graph"])
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_json_readers_bound_batches_and_preserve_duplicate_updates(
    reader, directed, dispatch, monkeypatch
):
    limit = 4
    nodes = [{"id": i, "value": i} for i in range(9)]
    nodes.append({"id": 0, "extra": "updated"})
    rows = [[{"id": (i + 1) % 9, "cost": i}] for i in range(9)]
    rows.append([{"id": 1, "extra": 11}, {"id": 0, "cost": 17}, {"id": 13}])
    payload = {"nodes": nodes, "multigraph": False, "directed": directed}
    if reader == "adjacency_graph":
        payload["adjacency"] = rows
    else:
        payload["edges"] = [
            {"source": node["id"], "target": row["id"],
             **{k: v for k, v in row.items() if k != "id"}}
            for node, neighbors in zip(nodes, rows)
            for row in neighbors
        ]
    oracle = getattr(nx, reader)(copy.deepcopy(payload), backend="networkx")
    graph_class = fnx.DiGraph if directed else fnx.Graph
    sizes = {}
    monkeypatch.setattr(fnx, "_JSON_GRAPH_BATCH_SIZE", limit)

    def observe(method_name):
        original = getattr(graph_class, method_name)
        sizes[method_name] = []

        def insert(graph, batch, **kwargs):
            sizes[method_name].append(len(batch))
            return original(graph, batch, **kwargs)

        monkeypatch.setattr(graph_class, method_name, insert)

    observe("add_nodes_from")
    observe("add_edges_from")
    actual = _read(reader, dispatch, payload)
    _assert_graph(actual, oracle)
    assert list(actual) == list(oracle)
    assert list(actual.edges(data=True)) == list(oracle.edges(data=True))
    assert sizes["add_nodes_from"] == [4, 4, 2]
    assert sizes["add_edges_from"] == [4, 4, 4]


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize("stage", ["nodes", "edges"])
@pytest.mark.parametrize("directed", [False, True])
def test_cytoscape_streams_insert_each_record_before_reading_the_next(dispatch, stage, directed):
    def run(module):
        inserted = []

        class Label:
            def __hash__(self):
                inserted.append(True)
                return 37

        label = Label()

        def records():
            if stage == "nodes":
                yield {"data": {"value": label}}
                yield {"data": {"value": "result", "inserted": bool(inserted)}}
            else:
                yield {"data": {"source": label, "target": "mid"}}
                yield {"data": {"source": "mid", "target": "result", "inserted": bool(inserted)}}

        contents = {"nodes": [], "edges": []}
        contents[stage] = records()
        payload = {"data": [], "directed": directed, "elements": contents}
        if module is nx:
            graph = nx.cytoscape_graph(payload, backend="networkx")
        else:
            graph = _read("cytoscape_graph", dispatch, payload)
        if stage == "nodes":
            return graph.nodes["result"]["inserted"]
        return graph.edges["mid", "result"]["inserted"]

    assert run(nx) is True
    assert run(fnx) is True


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize("stage", ["nodes", "edges"])
def test_cytoscape_reports_first_invalid_record(dispatch, stage):
    elements = {"nodes": [], "edges": [{}]}
    if stage == "nodes":
        elements["nodes"] = [{"data": {"value": None}}]
    else:
        elements["edges"].insert(0, {"data": {"source": 0, "target": None}})
    payload = {"data": [], "elements": elements}
    with pytest.raises(ValueError) as expected:
        nx.cytoscape_graph(payload, backend="networkx")
    with pytest.raises(type(expected.value)) as actual:
        _read("cytoscape_graph", dispatch, payload)
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize("directed", [False, True])
def test_cytoscape_explicit_null_edge_key_precedes_later_invalid_record(dispatch, directed):
    records = [{"data": {"source": "a", "target": "b", "key": None}}, {}]
    payload = {
        "data": [],
        "multigraph": True,
        "directed": directed,
        "elements": {"nodes": [], "edges": records},
    }
    with pytest.raises(KeyError) as expected:
        nx.cytoscape_graph(payload, backend="networkx")
    with pytest.raises(KeyError) as actual:
        _read("cytoscape_graph", dispatch, payload)
    assert actual.value.args == expected.value.args == (None,)


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_cytoscape_bulk_ingestion_bounds_temporary_records(monkeypatch, dispatch):
    payload = nx.cytoscape_data(nx.path_graph(11, create_using=nx.DiGraph))
    graph_class = fnx.DiGraph
    counts = {}
    monkeypatch.setattr(fnx, "_JSON_GRAPH_BATCH_SIZE", 4)

    def observe(name):
        original = getattr(graph_class, name)
        counts[name] = []

        def insert(graph, records, **kwargs):
            counts[name].append(len(records))
            return original(graph, records, **kwargs)

        monkeypatch.setattr(graph_class, name, insert)

    observe("add_nodes_from")
    observe("add_edges_from")
    result = _read("cytoscape_graph", dispatch, payload)
    _assert_graph(result, nx.cytoscape_graph(payload, backend="networkx"))
    assert counts == {"add_nodes_from": [4, 4, 3], "add_edges_from": [4, 4, 2]}
