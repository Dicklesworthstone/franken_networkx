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


def _dot_payload(graph_type):
    directed = graph_type in ("DiGraph", "MultiDiGraph")
    multi = graph_type in ("MultiGraph", "MultiDiGraph")
    graph_kind = "digraph" if directed else "graph"
    operator = "->" if directed else "--"
    strict = "" if multi else "strict "
    parallel = (
        f'"start point" {operator} "終点" [key=second weight=7];'
        if multi else ""
    )
    return f'''{strict}{graph_kind} "weighted network" {{
        label="road map";
        node [shape=box];
        edge [color=blue];
        "start point" [label="first" count=2];
        "終点" [label="second"];
        isolate;
        "start point" {operator} "終点" [key="road A" weight=2];
        {parallel}
        "終点" {operator} "終点" [key=loop weight=1];
    }}'''


def _dot_read(reader, dispatch, value):
    if dispatch == "direct":
        return getattr(fnx.nx_pydot, reader)(value)
    return getattr(nx.nx_pydot, reader)(value, backend="franken_networkx")


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("reader", ["from_pydot", "read_dot"])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_dot_ingestion_preserves_graph_family_defaults_and_parallel_keys(
    graph_type, reader, dispatch
):
    pydot = pytest.importorskip("pydot")
    payload = _dot_payload(graph_type)
    expected = nx.nx_pydot.read_dot(io.StringIO(payload), backend="networkx")
    value = (
        pydot.graph_from_dot_data(payload)[0]
        if reader == "from_pydot" else io.StringIO(payload)
    )
    actual = _dot_read(reader, dispatch, value)
    _assert_graph(actual, expected)
    assert list(actual) == list(expected)
    assert list(actual.edges(data=True)) == list(expected.edges(data=True))
    assert actual.graph["graph"] == {"label": '"road map"'}
    assert actual.graph["node"] == {"shape": "box"}
    assert actual.graph["edge"] == {"color": "blue"}
    assert actual.nodes["start point"]["count"] == "2"
    if reader == "read_dot":
        assert not value.closed
        assert value.tell() == len(payload)


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_dot_ingestion_expands_endpoint_sets_and_preserves_quoted_labels(dispatch):
    pytest.importorskip("pydot")
    payload = '''digraph endpoints {
        "a:b" [label="first"];
        "a:b" [color=red];
        { "a:b" "space label" } -> { "終点" d } [key="group key" weight=3];
        "space label" -> "終点" [key=second label="parallel edge"];
    }'''
    expected = nx.nx_pydot.read_dot(io.StringIO(payload), backend="networkx")
    actual = _dot_read("read_dot", dispatch, io.StringIO(payload))
    _assert_graph(actual, expected)
    assert list(actual) == list(expected)
    assert list(actual.edges(keys=True, data=True)) == list(expected.edges(keys=True, data=True))


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_dot_ingestion_roundtrips_through_existing_pydot_export(graph_type, dispatch):
    pydot = pytest.importorskip("pydot")
    document = pydot.graph_from_dot_data(_dot_payload(graph_type))[0]
    expected = nx.nx_pydot.from_pydot(document, backend="networkx")
    actual = _dot_read("from_pydot", dispatch, document)
    exported = fnx.nx_pydot.to_pydot(actual)
    expected_exported = nx.nx_pydot.to_pydot(expected)
    expected_roundtrip = nx.nx_pydot.from_pydot(expected_exported, backend="networkx")
    roundtrip = _dot_read("from_pydot", dispatch, exported)
    _assert_graph(roundtrip, expected_roundtrip)


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize("use_path", [False, True])
def test_dot_ingestion_reads_first_document_graph_without_closing_stream(tmp_path, dispatch, use_path):
    pytest.importorskip("pydot")
    payload = "strict graph first { a -- b; isolate; } digraph second { c -> d; }"
    expected = nx.nx_pydot.read_dot(io.StringIO(payload), backend="networkx")
    if use_path:
        value = tmp_path / "network.dot"
        value.write_text(payload)
    else:
        value = io.StringIO("skip this\n" + payload)
        value.seek(len("skip this\n"))
    actual = _dot_read("read_dot", dispatch, value)
    _assert_graph(actual, expected)
    assert "c" not in actual
    if not use_path:
        assert not value.closed
        assert value.tell() == len("skip this\n" + payload)


@pytest.mark.parametrize("dispatch", ["direct", "backend"])
@pytest.mark.parametrize("payload", ["", "not a DOT graph", "digraph { a -> ; }"])
def test_dot_ingestion_preserves_parser_errors_and_stream_ownership(dispatch, payload):
    pytest.importorskip("pydot")
    with pytest.raises(Exception) as expected:
        nx.nx_pydot.read_dot(io.StringIO(payload), backend="networkx")
    stream = io.StringIO(payload)
    with pytest.raises(type(expected.value)) as actual:
        _dot_read("read_dot", dispatch, stream)
    assert str(actual.value) == str(expected.value)
    assert not stream.closed


@pytest.mark.parametrize("reader", ["from_pydot", "read_dot"])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_dot_ingestion_owns_graph_construction_without_networkx_converter_retry(
    monkeypatch, reader, dispatch
):
    pydot = pytest.importorskip("pydot")
    payload = _dot_payload("MultiDiGraph")
    document = pydot.graph_from_dot_data(payload)[0]
    expected = nx.nx_pydot.from_pydot(document, backend="networkx")
    # Keep the actual dispatcher available while replacing its NetworkX
    # implementation. The owned route must construct directly from Pydot.
    monkeypatch.setattr(
        nx.nx_pydot.from_pydot.__wrapped__, "orig_func",
        lambda *args, **kwargs: pytest.fail("NetworkX converter was retried"),
    )
    value = document if reader == "from_pydot" else io.StringIO(payload)
    _assert_graph(_dot_read(reader, dispatch, value), expected)


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("reader", ["from_pydot", "read_dot"])
def test_dot_backend_preserves_provider_rejection_without_retrying(monkeypatch, fallback, reader):
    pydot = pytest.importorskip("pydot")
    error = nx.NetworkXNotImplemented("DOT provider rejected this document")
    calls = []

    def reject(*args, **kwargs):
        calls.append(1)
        raise error

    if reader == "from_pydot":
        value = pydot.Dot(graph_type="digraph")
        monkeypatch.setattr(value, "get_name", reject)
    else:
        value = io.StringIO("digraph { a -> b; }")
        monkeypatch.setattr(pydot, "graph_from_dot_data", reject)
    with nx.config(fallback_to_nx=fallback):
        with pytest.raises(nx.NetworkXNotImplemented) as caught:
            _dot_read(reader, "backend", value)
    assert caught.value is error
    assert calls == [1]
    if reader == "read_dot":
        assert not value.closed


def test_dot_ingestion_public_module_aliases_use_owned_functions():
    import importlib

    module = importlib.import_module("franken_networkx.drawing.nx_pydot")
    assert fnx.drawing.nx_pydot is module
    assert fnx.nx_pydot is module
    assert module.from_pydot.__module__ == "franken_networkx.drawing.nx_pydot"
    assert module.read_dot.__module__ == "franken_networkx.drawing.nx_pydot"
    assert "nx_pydot" in fnx.drawing.__all__


_LINE_PARSERS = {
    "parse_adjlist": ["1 2 3", "2 2", "4"],
    "parse_edgelist": ["1 2 {'weight': 2.5, 'color': 'red'}", "1 2 {'weight': 7}", "2 2"],
    "parse_multiline_adjlist": ["1 2", "2 {'weight': 2.5}", "3", "2 1", "2", "4 0"],
}


@pytest.mark.parametrize("reader", tuple(_LINE_PARSERS))
@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_line_parser_dispatch_preserves_parallel_edges_and_isolates(
    reader, graph_type, node_type, dispatch
):
    lines = _LINE_PARSERS[reader]
    expected = getattr(nx, reader)(
        iter(lines), create_using=getattr(nx, graph_type), nodetype=node_type,
        backend="networkx",
    )
    actual = _read(
        reader, dispatch, iter(lines), create_using=getattr(fnx, graph_type),
        nodetype=node_type,
    )
    _assert_graph(actual, expected)
    assert list(actual) == list(expected)
    assert list(actual.edges(data=True)) == list(expected.edges(data=True))


@pytest.mark.parametrize("reader", tuple(_LINE_PARSERS))
@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("owner", ["networkx", "franken_networkx"])
def test_line_parser_backend_retains_supplied_graph_and_stream_boundary(reader, graph_type, owner):
    """Converters and line generators observe the graph being populated."""
    module = nx if owner == "networkx" else fnx
    actual = getattr(module, graph_type)()
    actual.add_edge("old", "state")
    observations = []

    def lines():
        observations.append((list(actual), list(actual.edges())))
        yield from _LINE_PARSERS[reader]
        observations.append((list(actual), list(actual.edges())))

    result = getattr(nx, reader)(
        lines(), create_using=actual, nodetype=int, backend="franken_networkx"
    )
    assert result is actual
    assert observations[0] == ([], [])
    assert observations[1] == (list(actual), list(actual.edges()))
    assert "old" not in actual
    expected = getattr(nx, reader)(
        iter(_LINE_PARSERS[reader]), create_using=getattr(nx, graph_type), nodetype=int,
        backend="networkx",
    )
    assert list(actual) == list(expected)
    assert _edge_rows(actual) == _edge_rows(expected)


@pytest.mark.parametrize("reader", ["read_weighted_edgelist", "read_multiline_adjlist"])
@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_additional_text_readers_keep_caller_streams_open(reader, graph_type, dispatch):
    if reader == "read_weighted_edgelist":
        payload = b"1 2 2.5\n1 2 7\n2 2 -1\n"
    else:
        payload = ("\n".join(_LINE_PARSERS["parse_multiline_adjlist"]) + "\n").encode()
    expected = getattr(nx, reader)(
        io.BytesIO(payload), create_using=getattr(nx, graph_type), nodetype=int,
        backend="networkx",
    )
    stream = io.BytesIO(payload)
    actual = _read(
        reader, dispatch, stream, create_using=getattr(fnx, graph_type), nodetype=int
    )
    _assert_graph(actual, expected)
    assert not stream.closed
    assert stream.tell() == len(payload)


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_gml_text_parser_dispatch_preserves_nested_metadata(graph_type, dispatch):
    graph = _source_graph(graph_type)
    graph.graph["payload"] = {"tags": ["first", "second"]}
    lines = list(nx.generate_gml(graph))
    expected = nx.parse_gml(iter(lines), backend="networkx")
    actual = _read("parse_gml", dispatch, iter(lines))
    _assert_graph(actual, expected)


@pytest.mark.parametrize("graph_type", GRAPH_TYPES)
@pytest.mark.parametrize("node_type", [None, int])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_gexf_reader_dispatch_preserves_typed_attributes_and_parallel_edges(
    graph_type, node_type, dispatch
):
    graph = _source_graph(graph_type)
    payload = io.BytesIO()
    nx.write_gexf(graph, payload)
    contents = payload.getvalue()
    expected = nx.read_gexf(io.BytesIO(contents), node_type=node_type, backend="networkx")
    stream = io.BytesIO(contents)
    actual = _read("read_gexf", dispatch, stream, node_type=node_type)
    _assert_graph(actual, expected)
    assert not stream.closed


@pytest.mark.parametrize("reader", ["read_weighted_edgelist", "read_multiline_adjlist", "read_gexf"])
@pytest.mark.parametrize("suffix", ["", ".gz", ".bz2"])
def test_additional_readers_dispatch_compressed_paths(tmp_path, reader, suffix):
    graph = nx.Graph()
    graph.add_edge("1", "2", weight=2.5)
    graph.add_edge("2", "2", weight=7.0)
    writer = {
        "read_weighted_edgelist": nx.write_weighted_edgelist,
        "read_multiline_adjlist": nx.write_multiline_adjlist,
        "read_gexf": nx.write_gexf,
    }[reader]
    path = tmp_path / ("network" + suffix)
    writer(graph, path)
    expected = getattr(nx, reader)(path, backend="networkx")
    actual = getattr(nx, reader)(path, backend="franken_networkx")
    _assert_graph(actual, expected)


@pytest.mark.parametrize("format_name", ["graph6", "sparse6"])
@pytest.mark.parametrize("order", [0, 1, 7])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_compact_graph_parser_dispatch_preserves_graph_structure(format_name, order, dispatch):
    graph = nx.path_graph(order)
    payload = getattr(nx, f"to_{format_name}_bytes")(graph)
    reader = f"from_{format_name}_bytes"
    expected = getattr(nx, reader)(payload, backend="networkx")
    actual = _read(reader, dispatch, payload)
    _assert_graph(actual, expected)
    assert list(actual) == list(expected)


@pytest.mark.parametrize("format_name", ["graph6", "sparse6"])
@pytest.mark.parametrize("count", [0, 1, 3])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_compact_graph_file_dispatch_keeps_single_and_multiple_graph_contract(
    format_name, count, dispatch
):
    payload = b"".join(
        getattr(nx, f"to_{format_name}_bytes")(nx.path_graph(order))
        for order in range(2, 2 + count)
    )
    reader = f"read_{format_name}"
    expected = getattr(nx, reader)(io.BytesIO(payload), backend="networkx")
    stream = io.BytesIO(payload)
    actual = _read(reader, dispatch, stream)
    assert isinstance(actual, list) == isinstance(expected, list)
    if count == 1:
        _assert_graph(actual, expected)
    else:
        assert len(actual) == count
        for result, reference in zip(actual, expected):
            _assert_graph(result, reference)
    assert not stream.closed


@pytest.mark.parametrize("format_name", ["pajek", "leda"])
@pytest.mark.parametrize("read_file", [False, True])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_interchange_text_dispatch_preserves_labels_and_edge_data(format_name, read_file, dispatch):
    if format_name == "pajek":
        text = '*vertices 3\n1 "alpha"\n2 "beta"\n3 "isolated"\n*arcs\n1 2 2.5\n1 2 7\n'
    else:
        text = "LEDA.GRAPH\nstring\nstring\n-1\n3\n|{alpha}|\n|{beta}|\n|{isolated}|\n1\n1 2 0 |{cost}|\n"
    reader = f"{'read' if read_file else 'parse'}_{format_name}"

    def source():
        return io.BytesIO(text.encode()) if read_file else iter(text.splitlines())

    expected = getattr(nx, reader)(source(), backend="networkx")
    payload = source()
    actual = _read(reader, dispatch, payload)
    _assert_graph(actual, expected)
    if read_file:
        assert not payload.closed


@pytest.mark.parametrize(
    "reader,payload,options",
    [
        ("parse_edgelist", ["1 2 broken"], {}),
        ("parse_edgelist", ["1 2 1 2"], {"data": [("weight", float)]}),
        ("parse_adjlist", ["bad 2"], {"nodetype": int}),
        ("parse_multiline_adjlist", ["1 2", "2"], {}),
        ("parse_gml", ['graph [ node [ id 0 ] node [ id 0 ] ]'], {"label": None}),
        ("from_graph6_bytes", b"~", {}),
        ("from_sparse6_bytes", b"not-sparse6", {}),
    ],
)
def test_new_parser_backend_routes_preserve_failure_types_and_messages(reader, payload, options):
    def source():
        copied = copy.deepcopy(payload)
        return iter(copied) if isinstance(copied, list) else copied

    with pytest.raises(Exception) as reference:
        getattr(nx, reader)(source(), backend="networkx", **options)
    with pytest.raises(type(reference.value)) as actual:
        getattr(nx, reader)(source(), backend="franken_networkx", **options)
    assert str(actual.value) == str(reference.value)


@pytest.mark.parametrize("fallback", [False, True])
def test_parser_backend_preserves_converter_rejection_without_retrying(fallback):
    """A converter's rejection is an input error, not a request to fall back."""
    calls = []
    failure = nx.NetworkXNotImplemented("unsupported application attribute")

    def reject(value):
        calls.append(value)
        raise failure

    with nx.config(fallback_to_nx=fallback):
        with pytest.raises(nx.NetworkXNotImplemented) as actual:
            nx.parse_gml(
                ['graph [ node [ id 0 label "node" ] ]'], destringizer=reject,
                backend="franken_networkx",
            )
    assert actual.value is failure
    assert calls == ["node"]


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
