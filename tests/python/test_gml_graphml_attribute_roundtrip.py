"""Attribute-preserving round-trips for GML and GraphML.

Richer than the structural file-IO round-trip: GML and GraphML retain typed
node/edge/graph attributes, so a write+read cycle must recover their values.

br-r37-c1-fxrd4
"""

from __future__ import annotations

import os
import io
import random
import tempfile

import pytest
import franken_networkx as fnx
import networkx as nx


GRAPHML_READERS = [
    fnx.read_graphml,
    fnx.readwrite.read_graphml,
    fnx.readwrite.graphml.read_graphml,
]
GRAPHML_READER_IDS = ["top-level", "readwrite", "graphml-submodule"]
GRAPHML_PARSERS = [
    fnx.parse_graphml,
    fnx.readwrite.parse_graphml,
    fnx.readwrite.graphml.parse_graphml,
]


def _assert_graphml_matches(actual, expected):
    assert actual.is_directed() == expected.is_directed()
    assert actual.is_multigraph() == expected.is_multigraph()
    assert actual.graph == expected.graph
    assert list(actual.nodes(data=True)) == list(expected.nodes(data=True))
    kwargs = {"keys": True} if expected.is_multigraph() else {}
    assert list(actual.edges(data=True, **kwargs)) == list(expected.edges(data=True, **kwargs))
    for node in expected:
        assert list(actual.adj[node]) == list(expected.adj[node])
        if expected.is_directed():
            assert list(actual.pred[node]) == list(expected.pred[node])


def _typed_graphml_payload(directed):
    graph = nx.DiGraph() if directed else nx.Graph()
    graph.graph["name"] = "native integer labels"
    graph.add_nodes_from([(12, {"color": "red"}), (2, {"color": "blue"}), (7, {})])
    graph.add_edge(12, 2, weight=3.5)
    graph.add_edge(2, 7, kind="next")
    graph.add_edge(7, 7, weight=2)
    output = io.BytesIO()
    nx.write_graphml(graph, output)
    return output.getvalue()


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("as_bytes", [False, True])
def test_integer_graphml_parsing_uses_native_storage(parser, directed, as_bytes, monkeypatch):
    payload = _typed_graphml_payload(directed)
    if not as_bytes:
        payload = payload.decode("utf-8")
    expected = nx.parse_graphml(payload, node_type=int)

    def no_fallback(*args, **kwargs):
        pytest.fail("integer-labeled simple GraphML used the NetworkX parser")

    monkeypatch.setattr(nx, "parse_graphml", no_fallback)
    monkeypatch.setattr(nx, "read_graphml", no_fallback)
    actual = parser(payload, node_type=int)
    _assert_graphml_matches(actual, expected)
    assert all(type(node) is int for node in actual)


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("source", ["bytes", "text", "path", "gz", "bz2"])
def test_integer_graphml_reads_share_native_parser(
    reader, directed, source, monkeypatch, tmp_path
):
    import bz2
    import gzip

    payload = _typed_graphml_payload(directed)
    expected = nx.read_graphml(io.BytesIO(payload), node_type=int)
    if source == "bytes":
        path = io.BytesIO(payload)
    elif source == "text":
        path = io.StringIO(payload.decode("utf-8"))
    else:
        path = tmp_path / ("typed.graphml" + ("." + source if source != "path" else ""))
        encoded = gzip.compress(payload) if source == "gz" else (
            bz2.compress(payload) if source == "bz2" else payload
        )
        path.write_bytes(encoded)

    def no_fallback(*args, **kwargs):
        pytest.fail("integer-labeled simple GraphML used the NetworkX parser")

    monkeypatch.setattr(nx, "parse_graphml", no_fallback)
    monkeypatch.setattr(nx, "read_graphml", no_fallback)
    actual = reader(path, node_type=int)
    _assert_graphml_matches(actual, expected)
    if source in ("bytes", "text"):
        assert not path.closed, "reading must not close a caller-owned stream"


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("directed", [False, True])
def test_integer_graphml_merge_without_edge_ids_keeps_parallel_edges(parser, directed):
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="w" for="edge" attr.name="weight" attr.type="int"/>'
        f'<graph edgedefault="{direction}">'
        '<node id="01"/><node id="1"/><node id="2"/>'
        '<edge source="01" target="2"><data key="w">3</data></edge>'
        '<edge source="1" target="2"><data key="w">7</data></edge>'
        '</graph></graphml>'
    )
    expected = nx.parse_graphml(payload, node_type=int)
    actual = parser(payload, node_type=int)
    _assert_graphml_matches(actual, expected)
    assert actual.is_multigraph()
    assert actual.number_of_edges() == 2


_GRAPHML_NATIVE_GUARD_CASES = {
    "defaults": (
        '<key id="n" for="node" attr.name="color" attr.type="string">'
        '<default>red</default></key>'
        '<key id="e" for="edge" attr.name="weight" attr.type="int">'
        '<default>7</default></key>'
        '<graph edgedefault="undirected"><node id="1"/><node id="2"/>'
        '<edge source="1" target="2"/></graph>'
    ),
    "later_edge_id": (
        '<graph edgedefault="directed"><node id="1"/><node id="2"/><node id="3"/>'
        '<edge source="1" target="2"/><edge source="2" target="3" id="007"/></graph>'
    ),
    "escaped_labels": (
        '<graph edgedefault="undirected"><node id="&#49;"/><node id="2"/>'
        '<edge source="&#49;" target="2"/></graph>'
    ),
    "late_node": (
        '<graph edgedefault="undirected"><node id="1"/>'
        '<edge source="1" target="3"/><node id="2"/><node id="3"/></graph>'
    ),
    "multiple_graphs": (
        '<graph edgedefault="undirected"><node id="1"/></graph>'
        '<graph edgedefault="directed"><node id="2"/></graph>'
    ),
    "missing_graph": "",
    "string_whitespace": (
        '<key id="s" for="node" attr.name="label" attr.type="string"/>'
        '<graph edgedefault="undirected"><node id="1">'
        '<data key="s">  keep these spaces  </data></node></graph>'
    ),
}


def _check_graphml_outcome(actual_parser, reference_parser, payload, node_type):
    try:
        expected = reference_parser(payload, node_type=node_type)
    except Exception as expected_error:
        with pytest.raises(type(expected_error)) as actual_error:
            actual_parser(payload, node_type=node_type)
        assert str(actual_error.value) == str(expected_error)
    else:
        _assert_graphml_matches(actual_parser(payload, node_type=node_type), expected)


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("as_bytes", [False, True])
@pytest.mark.parametrize("body", _GRAPHML_NATIVE_GUARD_CASES.values(), ids=_GRAPHML_NATIVE_GUARD_CASES)
def test_graphml_native_guard_preserves_document_semantics(parser, node_type, as_bytes, body):
    payload = '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">' + body + '</graphml>'
    if as_bytes:
        payload = payload.encode()
    _check_graphml_outcome(parser, nx.parse_graphml, payload, node_type)


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("namespace", ["", ' xmlns="urn:not-graphml"'])
def test_graphml_file_namespace_recovery_keeps_read_contract(reader, node_type, namespace):
    payload = (
        f'<graphml{namespace}><graph edgedefault="undirected">'
        '<node id="1"/><node id="2"/><edge source="1" target="2" id="01"/>'
        '</graph></graphml>'
    ).encode()
    _check_graphml_outcome(
        lambda content, **options: reader(io.BytesIO(content), **options),
        lambda content, **options: nx.read_graphml(io.BytesIO(content), **options),
        payload, node_type,
    )


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("encoding", ["ISO-8859-1", "unknown-encoding"])
def test_graphml_file_bytes_honor_xml_encoding(reader, encoding):
    payload = (
        f'<?xml version="1.0" encoding="{encoding}"?>'
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="undirected"><node id="café"/></graph></graphml>'
    ).encode("utf-8")
    _check_graphml_outcome(
        lambda content, **options: reader(io.BytesIO(content), **options),
        lambda content, **options: nx.read_graphml(io.BytesIO(content), **options),
        payload, str,
    )


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
def test_integer_graphml_custom_pathlike(reader, tmp_path):
    path = tmp_path / "typed.graphml"
    path.write_bytes(_typed_graphml_payload(False))

    class GraphPath:
        def __fspath__(self):
            return str(path)

    _assert_graphml_matches(
        reader(GraphPath(), node_type=int), nx.read_graphml(GraphPath(), node_type=int)
    )


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("suffix", [".graphml", ".graphml.gz"])
def test_graphml_bytes_path_is_opened_literally(reader, node_type, suffix, tmp_path):
    # NetworkX passes bytes filenames to ElementTree, so even a .gz suffix
    # names literal XML rather than requesting gzip decompression.
    path = tmp_path / ("typed" + suffix)
    path.write_bytes(_typed_graphml_payload(False))
    source = os.fsencode(path)
    _assert_graphml_matches(
        reader(source, node_type=node_type), nx.read_graphml(source, node_type=node_type)
    )


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("source_kind", ["bytes", "custom-path"])
@pytest.mark.parametrize("document", ["malformed", "missing-namespace"])
def test_graphml_literal_path_errors_keep_original_source(
    reader, node_type, source_kind, document, tmp_path
):
    payload = "<graphml>" if document == "malformed" else (
        '<graphml><graph edgedefault="undirected"><node id="1"/></graph></graphml>'
    )
    path = tmp_path / "invalid.graphml"
    path.write_text(payload, encoding="utf-8")

    class GraphPath:
        def __fspath__(self):
            return str(path)

    def source():
        return os.fsencode(path) if source_kind == "bytes" else GraphPath()

    # Give each reader a fresh path object for the same file. Neither invocation
    # can consume the other's input or turn literal-path recovery into a seekable
    # buffered-stream recovery.
    with pytest.raises(Exception) as reference_error:
        nx.read_graphml(source(), node_type=node_type)
    with pytest.raises(type(reference_error.value)) as actual_error:
        reader(source(), node_type=node_type)
    assert str(actual_error.value) == str(reference_error.value)


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("node_type", [str, int])
def test_graphml_none_source_preserves_reader_error(reader, node_type):
    _check_graphml_outcome(reader, nx.read_graphml, None, node_type)


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("text", [False, True])
def test_integer_graphml_read_size_stream_with_short_reads(reader, text):
    payload = _typed_graphml_payload(False)
    if text:
        payload = payload.decode("utf-8")

    class ChunkedStream:
        def __init__(self):
            self.stream = io.StringIO(payload) if text else io.BytesIO(payload)

        def read(self, size):
            return self.stream.read(min(size, 19))

    source = ChunkedStream()
    _assert_graphml_matches(
        reader(source, node_type=int), nx.read_graphml(ChunkedStream(), node_type=int)
    )
    assert not source.stream.closed


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("node_type", [str, int])
@pytest.mark.parametrize("source_kind", ["nonseekable", "offset", "sized-only"])
def test_graphml_namespace_recovery_retains_original_stream_contract(
    reader, node_type, source_kind
):
    payload = (
        b'<graphml><graph edgedefault="undirected">'
        b'<node id="1"/></graph></graphml>'
    )

    class Nonseekable:
        def __init__(self):
            self.stream = io.BytesIO(payload)

        def read(self, size=-1):
            return self.stream.read(size)

    class SizedOnly(Nonseekable):
        def read(self, size):
            return self.stream.read(size)

        def seek(self, offset):
            return self.stream.seek(offset)

    def source():
        if source_kind == "nonseekable":
            return Nonseekable()
        if source_kind == "sized-only":
            return SizedOnly()
        prefix = b"not XML\n"
        stream = io.BytesIO(prefix + payload)
        stream.seek(len(prefix))
        return stream

    _check_graphml_outcome(
        lambda _, **options: reader(source(), **options),
        lambda _, **options: nx.read_graphml(source(), **options),
        None, node_type,
    )


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("as_bytes", [False, True])
def test_parse_graphml_preserves_lexical_edge_keys(parser, mode, directed, as_bytes):
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="w" for="edge" attr.name="weight" attr.type="int"/>'
        f'<graph edgedefault="{direction}"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b" id="01"><data key="w">3</data></edge>'
        '<edge source="a" target="b" id="1"><data key="w">7</data></edge>'
        '</graph></graphml>'
    )
    if as_bytes:
        payload = payload.encode()
    expected = nx.parse_graphml(payload, edge_key_type=str)
    with fnx.compatibility_mode(mode):
        actual = parser(payload, edge_key_type=str)
    _assert_graphml_matches(actual, expected)
    assert actual.number_of_edges() == 2
    assert actual.mode == mode
    if mode == "hardened":
        assert actual.decision_records()


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("edge_key_type", [int, str])
def test_parse_graphml_force_multigraph_preserves_edge_id(parser, mode, directed, edge_key_type):
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        f'<graph edgedefault="{direction}"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b" id="007"/></graph></graphml>'
    )
    options = dict(force_multigraph=True, edge_key_type=edge_key_type)
    expected = nx.parse_graphml(payload, **options)
    with fnx.compatibility_mode(mode):
        actual = parser(payload, **options)
    _assert_graphml_matches(actual, expected)
    assert list(actual.edges(keys=True)) == [("a", "b", edge_key_type("007"))]


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("directed", [False, True])
def test_parse_graphml_converts_nodes_before_parallel_edge_detection(parser, mode, directed):
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="c" for="node" attr.name="color" attr.type="string"/>'
        f'<graph edgedefault="{direction}"><node id="01"><data key="c">red</data></node>'
        '<node id="1"><data key="c">blue</data></node><node id="2"/>'
        '<edge source="01" target="2" id="3"/>'
        '<edge source="1" target="2" id="4"/></graph></graphml>'
    )
    expected = nx.parse_graphml(payload, node_type=int)
    with fnx.compatibility_mode(mode):
        actual = parser(payload, node_type=int)
    _assert_graphml_matches(actual, expected)
    assert actual.is_multigraph()
    assert actual.number_of_edges() == 2


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
def test_parse_graphml_key_converter_retains_unconvertible_id(parser, mode):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="directed"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b" id="01"/>'
        '<edge source="a" target="b" id="other"/></graph></graphml>'
    )
    expected = nx.parse_graphml(payload, edge_key_type=float)
    with fnx.compatibility_mode(mode):
        actual = parser(payload, edge_key_type=float)
    _assert_graphml_matches(actual, expected)


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("options", [
    {"node_type": int}, {"node_type": None},
    {"node_type": lambda node: []}, {"edge_key_type": None},
])
def test_parse_graphml_conversion_errors_match_networkx(parser, mode, options):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="undirected"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b" id="01"/></graph></graphml>'
    )
    with pytest.raises(Exception) as expected:
        nx.parse_graphml(payload, **options)
    with fnx.compatibility_mode(mode):
        with pytest.raises(type(expected.value)) as actual:
            parser(payload, **options)
        assert str(actual.value) == str(expected.value)
        assert fnx.get_compatibility_mode() == mode


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
def test_parse_graphml_unicode_text_keeps_declared_encoding(parser, mode):
    payload = (
        '<?xml version="1.0" encoding="ISO-8859-1"?>'
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="directed"><node id="café"/><node id="naïve"/>'
        '<edge source="café" target="naïve" id="01"/></graph></graphml>'
    )
    options = dict(force_multigraph=True, edge_key_type=str)
    expected = nx.parse_graphml(payload, **options)
    with fnx.compatibility_mode(mode):
        actual = parser(payload, **options)
    _assert_graphml_matches(actual, expected)


@pytest.mark.parametrize("parser", GRAPHML_PARSERS, ids=GRAPHML_READER_IDS)
def test_parse_graphml_hardened_conversion_keeps_recovery_ledger(parser):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        '<graph edgedefault="undirected"><node id="01"><data key="z">1+2j</data>'
        '</node><node id="2"/><edge source="01" target="2"/></graph></graphml>'
    )
    with fnx.compatibility_mode("hardened"):
        with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
            actual = parser(payload, node_type=int)
    assert actual.mode == "hardened"
    assert list(actual) == [1, 2]
    assert actual.nodes[1]["z"] == "1+2j"
    assert any(
        record["action"] == "full_validate"
        and "unsupported attr.type `complex`" in record["rationale"]
        for record in actual.decision_records()
    )
    # The full decoder reconstructs a multigraph after scalar-key repairs,
    # while the original native validation remains its policy authority.
    with fnx.compatibility_mode("hardened"):
        with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
            multigraph = parser(payload, node_type=int, force_multigraph=True)
    assert multigraph.is_multigraph()
    assert list(multigraph.nodes(data=True)) == list(actual.nodes(data=True))
    assert list(multigraph.edges(keys=True, data=True)) == [(1, 2, 0, {})]
    assert multigraph.mode == "hardened"
    assert any(
        record["action"] == "full_validate"
        and "unsupported attr.type `complex`" in record["rationale"]
        for record in multigraph.decision_records()
    )


def _forbid_graphml_delegation(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("GraphML decoding delegated to NetworkX")

    monkeypatch.setattr(nx, "parse_graphml", forbidden)
    monkeypatch.setattr(nx, "read_graphml", forbidden)
    monkeypatch.setattr(nx.readwrite, "GraphMLReader", forbidden)
    monkeypatch.setattr(nx.readwrite.graphml, "GraphMLReader", forbidden)


@pytest.mark.parametrize("entry", ["parse-text", "parse-bytes", "read-text", "read-bytes"])
@pytest.mark.parametrize("document", ["wrong-namespace", "no-graphs"])
def test_owned_graphml_namespace_errors_retain_input_type(
    entry, document, monkeypatch
):
    payload = (
        '<graphml xmlns="urn:not-graphml"><graph><node id="a"/></graph></graphml>'
        if document == "wrong-namespace" else
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns"/>'
    )

    def invoke(module):
        value = payload if entry.endswith("text") else payload.encode()
        if entry.startswith("read"):
            stream = io.StringIO(value) if isinstance(value, str) else io.BytesIO(value)
            try:
                return module.read_graphml(stream)
            finally:
                assert not stream.closed
        return module.parse_graphml(value)

    with pytest.raises(Exception) as expected:
        invoke(nx)
    _forbid_graphml_delegation(monkeypatch)
    error_type = getattr(fnx, type(expected.value).__name__, type(expected.value))
    with pytest.raises(error_type) as actual:
        invoke(fnx)
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("entry", ["parse", "read"])
@pytest.mark.parametrize("converter", ["node_type", "edge_key_type"])
@pytest.mark.parametrize("error_type", [ValueError, TypeError, RuntimeError])
def test_owned_graphml_only_edge_key_valueerror_is_recoverable(
    entry, converter, error_type, monkeypatch
):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="directed"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b" id="007"/></graph></graphml>'
    )

    def invoke(module, events):
        def convert(value):
            events.append(value)
            raise error_type("custom GraphML conversion failed")

        options = {converter: convert, "force_multigraph": True}
        if entry == "read":
            return module.read_graphml(io.BytesIO(payload.encode()), **options)
        return module.parse_graphml(payload, **options)

    expected_events, actual_events = [], []
    if converter == "edge_key_type" and error_type is ValueError:
        expected = invoke(nx, expected_events)
        _forbid_graphml_delegation(monkeypatch)
        actual = invoke(fnx, actual_events)
        _assert_graphml_matches(actual, expected)
        assert list(actual.edges(keys=True)) == [("a", "b", "007")]
    else:
        with pytest.raises(error_type) as expected_error:
            invoke(nx, expected_events)
        _forbid_graphml_delegation(monkeypatch)
        with pytest.raises(error_type) as actual_error:
            invoke(fnx, actual_events)
        assert str(actual_error.value) == str(expected_error.value)
    assert actual_events == expected_events


_OWNED_YFILES_DOCUMENTS = {
    "geometry-and-labels": """
        <key id="n" for="node" yfiles.type="nodegraphics"/>
        <key id="e" for="edge" yfiles.type="edgegraphics"/>
        <graph edgedefault="directed">
          <node id="a"><data key="n"><y:ShapeNode>
            <y:Geometry x="12.5" y="34" width="25" height="40"/>
            <y:Shape type="ellipse"/><y:NodeLabel>first</y:NodeLabel>
            <y:NodeLabel>ignored second label</y:NodeLabel>
          </y:ShapeNode></data></node>
          <node id="b"><data key="n"><y:GenericNode configuration="process">
            <y:Geometry x="9"/><y:NodeLabel/>
          </y:GenericNode></data></node>
          <edge source="a" target="b"><data key="e"><y:PolyLineEdge>
            <y:EdgeLabel>A &amp; B</y:EdgeLabel>
          </y:PolyLineEdge></data></edge>
        </graph>""",
    "fixed-element-precedence": """
        <key id="n" for="node" yfiles.type="nodegraphics"/>
        <key id="e" for="edge" yfiles.type="edgegraphics"/>
        <graph edgedefault="directed">
          <node id="a"><data key="n">
            <y:ImageNode><y:Geometry x="image-x" y="image-y"/>
              <y:Shape type="image"/><y:NodeLabel>image</y:NodeLabel></y:ImageNode>
            <y:ShapeNode><y:Geometry x="shape-x" y="shape-y"/>
              <y:Shape type="shape"/><y:NodeLabel>shape</y:NodeLabel></y:ShapeNode>
            <y:GenericNode configuration="generic"><y:NodeLabel>generic</y:NodeLabel></y:GenericNode>
          </data></node>
          <edge source="a" target="b"><data key="e">
            <y:ArcEdge><y:EdgeLabel>arc</y:EdgeLabel></y:ArcEdge>
            <y:QuadCurveEdge><y:EdgeLabel>quad</y:EdgeLabel></y:QuadCurveEdge>
            <y:PolyLineEdge><y:EdgeLabel>polyline</y:EdgeLabel></y:PolyLineEdge>
          </data></edge>
        </graph>""",
    "nested-group": """
        <key id="g" for="graph" attr.name="label" attr.type="string"/>
        <graph edgedefault="directed">
          <node id="group" yfiles.foldertype="group">
            <graph edgedefault="undirected"><data key="g">nested</data>
              <node id="inside"/><edge source="inside" target="implicit"/>
            </graph>
          </node>
          <node id="ordinary"><graph edgedefault="directed"><node id="ignored"/></graph></node>
          <edge source="group" target="ordinary"/>
          <data key="g">outer</data>
        </graph>""",
}


@pytest.mark.parametrize("entry", ["parse", "read", "reader"])
@pytest.mark.parametrize("body", _OWNED_YFILES_DOCUMENTS.values(), ids=_OWNED_YFILES_DOCUMENTS)
def test_owned_graphml_yfiles_metadata_and_groups(body, entry, monkeypatch):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns" '
        'xmlns:y="http://www.yworks.com/xml/graphml">' + body + '</graphml>'
    )
    expected = nx.parse_graphml(payload)
    _forbid_graphml_delegation(monkeypatch)
    if entry == "read":
        actual = fnx.read_graphml(io.BytesIO(payload.encode()))
    elif entry == "reader":
        actual = next(fnx.readwrite.GraphMLReader()(string=payload))
    else:
        actual = fnx.parse_graphml(payload)
    _assert_graphml_matches(actual, expected)
    for node in expected:
        assert list(actual.nodes[node].items()) == list(expected.nodes[node].items())


_OWNED_GRAPHML_ERRORS = {
    "unknown-data-key": '<graph><node id="a"><data key="missing">x</data></node></graph>',
    "unsupported-attribute-type": '<key id="x" attr.name="value" attr.type="complex"/><graph/>',
    "missing-key-name": '<key id="x" attr.type="int"/><graph/>',
    "empty-integer-default": '<key id="x" for="node" attr.name="v" attr.type="int"><default/></key><graph/>',
    "invalid-boolean": (
        '<key id="x" for="node" attr.name="v" attr.type="boolean"/>'
        '<graph><node id="a"><data key="x"> true </data></node></graph>'
    ),
    "mixed-directions": '<graph edgedefault="undirected"><edge source="a" target="b" directed="true"/></graph>',
    "hyperedge": '<graph><node id="a"/><hyperedge><endpoint node="a"/></hyperedge></graph>',
    "group-without-graph": '<graph><node id="a" yfiles.foldertype="group"/></graph>',
}


@pytest.mark.parametrize("entry", ["parse", "read"])
@pytest.mark.parametrize("body", _OWNED_GRAPHML_ERRORS.values(), ids=_OWNED_GRAPHML_ERRORS)
def test_owned_graphml_format_errors_match_networkx(body, entry, monkeypatch):
    payload = '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">' + body + '</graphml>'

    def invoke(module):
        if entry == "read":
            return module.read_graphml(io.BytesIO(payload.encode()))
        return module.parse_graphml(payload)

    with pytest.raises(Exception) as expected:
        invoke(nx)
    _forbid_graphml_delegation(monkeypatch)
    error_type = getattr(fnx, type(expected.value).__name__, type(expected.value))
    with pytest.raises(error_type) as actual:
        invoke(fnx)
    assert str(actual.value) == str(expected.value)


def _attributed_graph(seed, p=0.4):
    rng = random.Random(seed)
    n = rng.randint(4, 7)
    g = fnx.Graph()
    g.graph["name"] = "test"
    g.graph["level"] = 3
    for i in range(n):
        g.add_node(i, color=rng.choice(["red", "blue"]), size=rng.randint(1, 10))
    for u in range(n):
        for v in range(u + 1, n):
            if rng.random() < p:
                g.add_edge(u, v, weight=rng.randint(1, 9), kind=rng.choice(["a", "b"]))
    return g


@pytest.fixture
def tmpdir():
    with tempfile.TemporaryDirectory() as d:
        yield d


def _node_attrs(g):
    return {str(n): (d.get("color"), d.get("size")) for n, d in g.nodes(data=True)}


def _edge_attrs(g):
    return {
        (min(int(u), int(v)), max(int(u), int(v))): (d.get("weight"), d.get("kind"))
        for u, v, d in g.edges(data=True)
    }


@pytest.mark.parametrize("seed", range(30))
def test_gml_preserves_attributes(seed, tmpdir):
    g = _attributed_graph(seed)
    path = os.path.join(tmpdir, "g.gml")
    fnx.write_gml(g, path)
    rg = fnx.read_gml(path, destringizer=int)
    assert _node_attrs(rg) == _node_attrs(g)
    assert _edge_attrs(rg) == _edge_attrs(g)
    assert rg.graph.get("name") == "test"
    assert rg.graph.get("level") == 3


@pytest.mark.parametrize("seed", range(30))
def test_graphml_preserves_attributes(seed, tmpdir):
    g = _attributed_graph(seed)
    path = os.path.join(tmpdir, "g.graphml")
    fnx.write_graphml(g, path)
    rg = fnx.read_graphml(path, node_type=int)
    assert _node_attrs(rg) == _node_attrs(g)
    assert _edge_attrs(rg) == _edge_attrs(g)
    assert rg.graph.get("name") == "test"
    assert rg.graph.get("level") == 3


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("with_defaults", [False, True])
@pytest.mark.parametrize(
    "writer",
    [fnx.write_graphml, fnx.readwrite.write_graphml, fnx.readwrite.graphml.write_graphml],
    ids=GRAPHML_READER_IDS,
)
def test_graphml_read_mutate_write_preserves_defaults(graph_type, with_defaults, writer):
    """Reader metadata is valid writer input, including empty default maps."""
    original = getattr(nx, graph_type)()
    original.graph["name"] = "editable graph"
    if with_defaults:
        original.graph["node_default"] = {"color": "blue"}
        original.graph["edge_default"] = {"weight": 2.5}
    original.add_node("first", color="red")
    original.add_node("last", color="green")
    original.add_node("isolated")
    original.add_edge("first", "last", weight=3.5)
    if original.is_multigraph():
        original.add_edge("first", "last", weight=4.5)
    payload = io.BytesIO()
    nx.write_graphml(original, payload)
    expected = nx.read_graphml(io.BytesIO(payload.getvalue()))
    actual = fnx.read_graphml(io.BytesIO(payload.getvalue()))
    for graph in (expected, actual):
        graph.graph["name"] = "edited graph"
        graph.nodes["first"]["color"] = "purple"
        graph.add_edge("last", "isolated", weight=7.5)
    expected_output = io.BytesIO()
    actual_output = io.BytesIO()
    nx.write_graphml(expected, expected_output)
    writer(actual, actual_output)
    assert not actual_output.closed
    assert actual_output.getvalue() == expected_output.getvalue()
    _assert_graphml_matches(
        nx.read_graphml(io.BytesIO(actual_output.getvalue())),
        nx.read_graphml(io.BytesIO(expected_output.getvalue())),
    )
    assert actual.graph == expected.graph


_GRAPHML_NUMPY_SCALARS = [
    ("int8", -17),
    ("int16", -32767),
    ("int32", -(2**30)),
    ("int64", -(2**62) + 1),
    ("uint8", 255),
    ("uint16", 65535),
    ("uint32", 2**32 - 1),
    ("uint64", 2**64 - 1),
    ("float16", 1.25),
    ("float32", 0.1),
    ("float64", 2.25),
]


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("exporter", ["write_graphml", "generate_graphml"])
@pytest.mark.parametrize("scalar_name,value", _GRAPHML_NUMPY_SCALARS)
def test_graphml_numpy_scalars_preserve_types_and_values(graph_type, exporter, scalar_name, value):
    """Array-derived graph, node and edge values retain GraphML's numeric types."""
    np = pytest.importorskip("numpy")
    scalar = getattr(np, scalar_name)(value)
    original = getattr(nx, graph_type)()
    actual = getattr(fnx, graph_type)()
    for graph in (original, actual):
        graph.graph["value"] = scalar
        graph.add_node("first", value=scalar)
        graph.add_node("last")
        graph.add_edge("first", "last", value=scalar)
        if graph.is_multigraph():
            graph.add_edge("first", "last", value=scalar)
    if exporter == "generate_graphml":
        expected_payload = "\n".join(nx.generate_graphml(original))
        actual_payload = "\n".join(fnx.generate_graphml(actual))
    else:
        expected_output = io.BytesIO()
        actual_output = io.BytesIO()
        nx.write_graphml(original, expected_output)
        fnx.write_graphml(actual, actual_output)
        expected_payload = expected_output.getvalue()
        actual_payload = actual_output.getvalue()
    assert actual_payload == expected_payload
    _assert_graphml_matches(
        nx.parse_graphml(actual_payload), nx.parse_graphml(expected_payload)
    )


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize("infer_numeric_types", [False, True])
def test_graphml_numpy_defaults_and_numeric_inference(graph_type, infer_numeric_types):
    np = pytest.importorskip("numpy")
    original = getattr(nx, graph_type)()
    actual = getattr(fnx, graph_type)()
    for graph in (original, actual):
        graph.graph["node_default"] = {"score": np.float32(1.25)}
        graph.graph["edge_default"] = {"weight": np.int64(3)}
        graph.add_node("first", score=np.float32(2.5))
        graph.add_node("last", score=np.float64(5.0))
        graph.add_edge("first", "last", weight=np.int64(5))
        graph.add_edge("last", "last", weight=np.float32(3.5))
    expected_output = io.BytesIO()
    actual_output = io.BytesIO()
    nx.write_graphml(original, expected_output, infer_numeric_types=infer_numeric_types)
    fnx.write_graphml(actual, actual_output, infer_numeric_types=infer_numeric_types)
    assert actual_output.getvalue() == expected_output.getvalue()
    _assert_graphml_matches(
        nx.read_graphml(io.BytesIO(actual_output.getvalue())),
        nx.read_graphml(io.BytesIO(expected_output.getvalue())),
    )


@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("explicit_mode", [False, True])
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("source", ["stream", "path"])
@pytest.mark.parametrize("node_type", [str, int, lambda node: ("node", int(node))])
@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
def test_graphml_node_type_preserves_mode_and_attributes(
    mode, explicit_mode, directed, source, node_type, reader, tmp_path
):
    reference = nx.DiGraph() if directed else nx.Graph()
    reference.graph["name"] = "typed tutorial"
    reference.add_nodes_from([(12, {"color": "red"}), (2, {"color": "blue"}), (7, {})])
    reference.add_edge(12, 2, weight=3.5)
    reference.add_edge(2, 7, kind="next")
    output = io.BytesIO()
    nx.write_graphml(reference, output)
    payload = output.getvalue()
    expected = nx.read_graphml(io.BytesIO(payload), node_type=node_type)
    if source == "path":
        path = tmp_path / "typed.graphml"
        path.write_bytes(payload)
    else:
        path = io.BytesIO(payload)
    ambient_mode = "hardened" if explicit_mode and mode == "strict" else "strict"
    if not explicit_mode:
        ambient_mode = mode
    with fnx.compatibility_mode(ambient_mode):
        actual = reader(
            path, node_type=node_type, **({"mode": mode} if explicit_mode else {})
        )
        assert fnx.get_compatibility_mode() == ambient_mode
    assert actual.mode == mode
    assert actual.is_directed() == expected.is_directed()
    assert actual.is_multigraph() == expected.is_multigraph()
    assert list(actual.nodes(data=True)) == list(expected.nodes(data=True))
    assert actual.graph == expected.graph
    assert fnx.to_dict_of_dicts(actual) == nx.to_dict_of_dicts(expected)
    assert list(actual.edges(data=True)) == list(expected.edges(data=True))


@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("node_type", [int, None, lambda node: []])
@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
def test_graphml_node_type_errors_propagate_without_poisoning_mode(mode, node_type, reader):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="undirected"><node id="not-an-integer"/></graph></graphml>'
    ).encode()
    with pytest.raises(Exception) as expected:
        nx.read_graphml(io.BytesIO(payload), node_type=node_type)
    with fnx.compatibility_mode("strict"):
        with pytest.raises(type(expected.value)) as actual_error:
            reader(io.BytesIO(payload), node_type=node_type, mode=mode)
        assert str(actual_error.value) == str(expected.value)
        assert fnx.get_compatibility_mode() == "strict"
        good = payload.replace(b"not-an-integer", b"12")
        assert list(reader(io.BytesIO(good), node_type=int, mode=mode)) == [12]


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
def test_hardened_graphml_node_type_keeps_recovery_warning_and_ledger(reader):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="d0" for="node" attr.name="z" attr.type="complex"/>'
        '<graph edgedefault="undirected"><node id="12"><data key="d0">1+2j</data>'
        '</node><node id="2"/><edge source="12" target="2"/></graph></graphml>'
    ).encode()
    with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
        graph = reader(io.BytesIO(payload), node_type=int, mode="hardened")
    assert graph.mode == "hardened"
    assert list(graph) == [12, 2]
    assert graph.nodes[12]["z"] == "1+2j"
    assert list(graph.edges()) == [(12, 2)]
    records = graph.decision_records()
    assert any(
        record["mode"] == "hardened"
        and record["action"] == "full_validate"
        and "unsupported attr.type `complex`" in record["rationale"]
        for record in records
    )
    assert graph.drain_decision_records() == records
    assert graph.decision_records() == []


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
def test_hardened_graphml_merging_node_type_keeps_attributes_and_recovery(directed, reader):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="d0" for="node" attr.name="left" attr.type="complex"/>'
        '<key id="d1" for="node" attr.name="shared" attr.type="string"/>'
        '<key id="d2" for="node" attr.name="right" attr.type="string"/>'
        '<key id="d3" for="edge" attr.name="weight" attr.type="int"/>'
        '<key id="d4" for="graph" attr.name="title" attr.type="string"/>'
        f'<graph edgedefault="{"directed" if directed else "undirected"}">'
        '<data key="d4">recovered merge</data>'
        '<node id="01"><data key="d0">1+2j</data><data key="d1">old</data></node>'
        '<node id="1"><data key="d2">R</data><data key="d1">new</data></node>'
        '<node id="2"/><node id="3"/>'
        '<edge source="01" target="2"><data key="d3">3</data></edge>'
        '<edge source="1" target="3"><data key="d3">7</data></edge>'
        '</graph></graphml>'
    ).encode()
    clean = payload.replace(b'attr.type="complex"', b'attr.type="string"')
    expected = nx.read_graphml(io.BytesIO(clean), node_type=int)
    with fnx.compatibility_mode("strict"):
        with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
            graph = reader(io.BytesIO(payload), node_type=int, mode="hardened")
        assert fnx.get_compatibility_mode() == "strict"
    assert graph.mode == "hardened"
    _assert_graphml_matches(graph, expected)
    assert list(graph.nodes[1].items()) == [
        ("left", "1+2j"), ("shared", "new"), ("right", "R"),
    ]
    assert any(
        "unsupported attr.type `complex`" in record["rationale"]
        for record in graph.decision_records()
    )


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("kind", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("force_multigraph", [False, True])
@pytest.mark.parametrize("edge_key_type", [int, str])
def test_mode_graphml_preserves_edge_keys_parallel_edges_and_force(
    reader, mode, kind, force_multigraph, edge_key_type
):
    reference = getattr(nx, kind)()
    reference.add_nodes_from([12, 2, 7])
    if reference.is_multigraph():
        reference.add_edge(12, 2, key="01", weight=1.25)
        reference.add_edge(12, 2, key="other", weight=2.5)
    else:
        reference.add_edge(12, 2, weight=1.25)
    reference.add_edge(2, 7, weight=3)
    output = io.BytesIO()
    nx.write_graphml(reference, output)
    kwargs = dict(node_type=int, edge_key_type=edge_key_type, force_multigraph=force_multigraph)
    expected = nx.read_graphml(io.BytesIO(output.getvalue()), **kwargs)
    actual = reader(io.BytesIO(output.getvalue()), mode=mode, **kwargs)
    assert actual.mode == mode
    assert actual.is_directed() == expected.is_directed()
    assert actual.is_multigraph() == expected.is_multigraph()
    assert list(actual.nodes(data=True)) == list(expected.nodes(data=True))
    assert actual.graph == expected.graph
    assert fnx.to_dict_of_dicts(actual) == nx.to_dict_of_dicts(expected)
    assert list(actual.edges(data=True, **({"keys": True} if actual.is_multigraph() else {}))) == (
        list(expected.edges(data=True, **({"keys": True} if expected.is_multigraph() else {})))
    )
    assert actual.decision_records(), "Mode-aware reads must keep the native validation ledger"


@pytest.mark.parametrize("directed", [False, True])
def test_graphml_validation_projection_preserves_ordinary_native_rejection(directed):
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        f'<graph edgedefault="{direction}"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b"/><edge source="a" target="b"/>'
        '</graph></graphml>'
    ).encode()
    # Raw native I/O has always mapped ReadWriteError to Python OSError.
    with pytest.raises(OSError, match="multiedge not supported") as first_error:
        fnx._fnx.read_graphml(io.BytesIO(payload), mode="strict")
    expected_error = (
        'readwrite `read_graphml` failed closed: graphml multiedge not supported: '
        'source="a" target="b"'
    )
    assert type(first_error.value) is OSError
    assert str(first_error.value) == expected_error
    projected = fnx._fnx.validate_graphml(io.BytesIO(payload), mode="strict")
    assert projected.is_directed() == directed
    assert projected.number_of_edges() == 1
    assert any(
        record["rationale"] == "graphml parallel edges require multigraph reconstruction"
        for record in projected.decision_records()
    )
    with pytest.raises(OSError, match="multiedge not supported") as second_error:
        fnx._fnx.read_graphml(io.BytesIO(payload), mode="strict")
    assert type(second_error.value) is OSError
    assert str(second_error.value) == expected_error


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("mode", ["strict", "hardened"])
def test_mode_graphml_validates_later_parallel_edge_before_returning(reader, directed, mode):
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="w" for="edge" attr.name="weight" attr.type="int"/>'
        f'<graph edgedefault="{direction}"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b"><data key="w">1</data></edge>'
        '<edge source="a" target="b"><data key="w">not-an-int</data></edge>'
        '</graph></graphml>'
    ).encode()
    if mode == "strict":
        with pytest.raises(OSError, match="not-an-int") as error:
            reader(io.BytesIO(payload), mode=mode)
        assert type(error.value) is OSError
        assert str(error.value) == (
            'readwrite `read_graphml` failed closed: graphml attr parse failed: '
            'key=w type=int expected=int value="not-an-int"'
        )
    else:
        with pytest.warns(RuntimeWarning, match="not-an-int"):
            actual = reader(io.BytesIO(payload), mode=mode)
        assert actual.is_multigraph() and actual.is_directed() == directed
        assert [attrs["weight"] for _, _, attrs in actual.edges(data=True)] == [1, "not-an-int"]
        assert any(record["action"] == "full_validate" for record in actual.decision_records())


@pytest.mark.parametrize("mode", ["strict", "hardened"])
@pytest.mark.parametrize("source_kind", ["Graph", "DiGraph"])
@pytest.mark.parametrize("target_kind", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_readwrite_policy_copy_isolated_from_source_and_ambient(mode, source_kind, target_kind):
    direction = "directed" if source_kind == "DiGraph" else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        f'<graph edgedefault="{direction}"><node id="a"/></graph></graphml>'
    ).encode()
    source = fnx._fnx.validate_graphml(io.BytesIO(payload), mode=mode)
    records = source.decision_records()
    assert records
    ambient = "hardened" if mode == "strict" else "strict"
    with fnx.compatibility_mode(ambient):
        target = getattr(fnx, target_kind)()
        target.add_edge(1, 2, weight=3)
        before = fnx.to_dict_of_dicts(target)
        fnx._fnx.copy_readwrite_policy(source, target)
        assert fnx.get_compatibility_mode() == ambient
    assert target.mode == mode
    assert target.decision_records() == records
    assert target.drain_decision_records() == records
    assert source.decision_records() == records
    fnx._fnx.copy_readwrite_policy(source, source)
    assert source.mode == mode
    assert source.decision_records() == records
    assert fnx.to_dict_of_dicts(target) == before


def test_readwrite_policy_copy_rejects_non_native_objects_without_mutation():
    source = fnx.Graph()
    records = source.decision_records()
    with pytest.raises(TypeError, match="source must be a native Graph or DiGraph"):
        fnx._fnx.copy_readwrite_policy(object(), source)
    with pytest.raises(TypeError, match="target must be a native graph"):
        fnx._fnx.copy_readwrite_policy(source, object())
    assert source.decision_records() == records


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("mode", ["strict", "hardened"])
def test_mode_graphml_unicode_text_stream_retains_declared_encoding(reader, mode):
    payload = (
        '<?xml version="1.0" encoding="ISO-8859-1"?>'
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="label" for="node" attr.name="label" attr.type="string"/>'
        '<graph edgedefault="undirected"><node id="café">'
        '<data key="label">naïve</data></node></graph></graphml>'
    )
    expected = nx.read_graphml(io.StringIO(payload))
    stream = io.StringIO(payload)
    graph = reader(stream, mode=mode)
    assert not stream.closed
    assert list(graph.nodes(data=True)) == list(expected.nodes(data=True))
    assert graph.mode == mode


@pytest.mark.parametrize("encoding,declaration", [
    ("iso-8859-1", "ISO-8859-1"), ("cp1252", "windows-1252"),
    ("utf-16", "UTF-16"), ("utf-16-be", "UTF-16"), ("utf-16-le", None),
])
@pytest.mark.parametrize("entry", ["strict-read", "hardened-read", "hardened-parse"])
def test_graphml_encoded_bytes_validate_and_decode_the_same_graph(encoding, declaration, entry):
    header = f'<?xml version="1.0" encoding="{declaration}"?>' if declaration else ""
    body = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="w" for="edge" attr.name="poids" attr.type="long"><default>2</default></key>'
        '<key id="n" for="node" attr.name="ville" attr.type="string"/>'
        '<graph edgedefault="directed"><node id="été"><data key="n">Montréal</data></node>'
        '<node id="café"/><edge source="été" target="café" id="01"><data key="w">7</data></edge>'
        '<edge source="été" target="café" id="deux"/></graph></graphml>'
    )
    if encoding == "cp1252":
        body = body.replace("Montréal", "Montréal €")
    payload = (header + body).encode(encoding)
    expected = nx.read_graphml(io.BytesIO(payload), edge_key_type=str)
    mode = entry.split("-")[0]
    if entry.endswith("parse"):
        with fnx.compatibility_mode(mode):
            actual = fnx.parse_graphml(payload, edge_key_type=str)
    else:
        stream = io.BytesIO(payload)
        actual = fnx.read_graphml(stream, edge_key_type=str, mode=mode)
        assert not stream.closed and stream.getvalue() == payload
    _assert_graphml_matches(actual, expected)
    assert actual.mode == mode
    records = actual.decision_records()
    assert records and all(record["action"] == "allow" for record in records)


@pytest.mark.parametrize("encoding", ["iso-8859-1", "utf-16"])
def test_graphml_encoded_scalar_repair_retains_multigraph_and_policy(encoding):
    text = (
        f'<?xml version="1.0" encoding="{encoding}"?>'
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="edge" attr.name="donnée" attr.type="complex"/>'
        '<graph edgedefault="undirected"><node id="été"/><node id="café"/>'
        '<edge id="01" source="été" target="café"><data key="z">mesuré</data></edge>'
        '<edge id="02" source="café" target="été"/></graph></graphml>'
    )
    payload = text.encode(encoding)
    with pytest.raises(OSError):
        fnx.read_graphml(io.BytesIO(payload), edge_key_type=str, mode="strict")
    clean = text.replace('attr.type="complex"', 'attr.type="string"').encode(encoding)
    expected = nx.read_graphml(io.BytesIO(clean), edge_key_type=str)
    with pytest.warns(RuntimeWarning, match="unsupported attr.type"):
        actual = fnx.read_graphml(io.BytesIO(payload), edge_key_type=str, mode="hardened")
    _assert_graphml_matches(actual, expected)
    assert actual.mode == "hardened"
    assert any(record["action"] == "full_validate" for record in actual.decision_records())


@pytest.mark.parametrize("reader", GRAPHML_READERS[1:], ids=GRAPHML_READER_IDS[1:])
@pytest.mark.parametrize("mode", ["strict", "hardened"])
def test_namespace_default_graphml_keeps_full_numeric_and_encoding_surface(reader, mode):
    reference = nx.MultiDiGraph()
    reference.graph["large"] = 2**70
    reference.add_edge("café", "naïve", key="01", weight=2**70)
    reference.add_edge("café", "naïve", key="other", weight=2**71)
    output = io.BytesIO()
    nx.write_graphml(reference, output, encoding="ISO-8859-1")
    payload = output.getvalue()
    expected = nx.read_graphml(io.BytesIO(payload), edge_key_type=str)
    with fnx.compatibility_mode(mode):
        graph = reader(io.BytesIO(payload), edge_key_type=str)
    assert graph.mode == mode
    assert graph.graph == expected.graph
    assert list(graph.nodes(data=True)) == list(expected.nodes(data=True))
    assert list(graph.edges(keys=True, data=True)) == list(expected.edges(keys=True, data=True))


@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
@pytest.mark.parametrize("directed", [False, True])
def test_hardened_parallel_recovery_cannot_lose_marker_during_large_reconstruction(reader, directed):
    # More than the native ledger's 8192-record retention window. Internal
    # reconstruction must keep the full multigraph and original parser ledger.
    direction = "directed" if directed else "undirected"
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        f'<graph edgedefault="{direction}"><node id="a"><data key="z">1+2j</data>'
        '</node><node id="b"/>'
        + ''.join(f'<node id="isolate-{i}"/>' for i in range(9000))
        + '<edge source="a" target="b"/><edge source="a" target="b"/>'
        '</graph></graphml>'
    ).encode()
    clean = payload.replace(b'attr.type="complex"', b'attr.type="string"')
    expected = nx.read_graphml(io.BytesIO(clean))
    assert expected.is_multigraph()
    assert expected.number_of_nodes() == 9002
    assert expected.number_of_edges() == 2
    with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
        actual = reader(io.BytesIO(payload), mode="hardened")
    _assert_graphml_matches(actual, expected)
    assert actual.mode == "hardened"
    assert any(
        record["action"] == "full_validate"
        and "unsupported attr.type `complex`" in record["rationale"]
        for record in actual.decision_records()
    )


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("topology", ["parallel-neighbors", "collapsed-self-loops"])
@pytest.mark.parametrize("reader", GRAPHML_READERS, ids=GRAPHML_READER_IDS)
def test_hardened_graphml_node_merge_preserves_new_parallel_edges(
    directed, topology, reader, monkeypatch
):
    edge_xml = (
        '<edge source="01" target="2"/><edge source="1" target="2"/>'
        if topology == "parallel-neighbors" else
        '<edge source="01" target="1"/><edge source="01" target="01"/>'
    )
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        f'<graph edgedefault="{"directed" if directed else "undirected"}">'
        '<node id="01"><data key="z">1+2j</data></node>'
        '<node id="1"/><node id="2"/>'
        + edge_xml + '</graph></graphml>'
    ).encode()
    clean = payload.replace(b'attr.type="complex"', b'attr.type="string"')
    expected = nx.read_graphml(io.BytesIO(clean), node_type=int)
    assert expected.is_multigraph()
    assert expected.number_of_edges() == 2

    validate = fnx._fnx.validate_graphml
    validated = []

    def capture_validation(*args, **kwargs):
        graph = validate(*args, **kwargs)
        validated.append((
            graph,
            [(node, dict(attrs)) for node, attrs in graph.nodes(data=True)],
            [(u, v, dict(attrs)) for u, v, attrs in graph.edges(data=True)],
            graph.decision_records(),
        ))
        return graph

    monkeypatch.setattr(fnx._fnx, "validate_graphml", capture_validation)
    with fnx.compatibility_mode("strict"):
        with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
            actual = reader(io.BytesIO(payload), node_type=int, mode="hardened")
        assert fnx.get_compatibility_mode() == "strict"
    _assert_graphml_matches(actual, expected)
    assert actual.mode == "hardened"

    # Strict revalidation and reconstruction never mutate the policy owner.
    assert len(validated) == 2
    graph, nodes, edges, records = validated[0]
    assert graph.mode == "hardened"
    assert list(graph.nodes(data=True)) == nodes
    assert list(graph.edges(data=True)) == edges
    assert graph.decision_records() == records
    assert actual.decision_records() == records


@pytest.mark.parametrize("entry", ["parse-text", "parse-bytes", "read-text", "read-bytes"])
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("repair", ["unsupported", "missing", "blank"])
@pytest.mark.parametrize("edge_key_type", [int, str])
@pytest.mark.parametrize("force_multigraph", [False, True])
def test_hardened_graphml_scalar_type_recovery_keeps_complete_graph(
    entry, directed, repair, edge_key_type, force_multigraph, monkeypatch
):
    declaration = {
        "unsupported": 'attr.type="complex"',
        "missing": "",
        "blank": 'attr.type=" "',
    }[repair]
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        f'<key id="n" for="node" attr.name="label" {declaration}>'
        '<default>node default</default></key>'
        f'<key id="e" for="edge" attr.name="label" {declaration}>'
        '<default>edge default</default></key>'
        '<key id="w" for="edge" attr.name="weight" attr.type="int"/>'
        '<key id="g" for="graph" attr.name="title" attr.type="string"/>'
        f'<graph edgedefault="{"directed" if directed else "undirected"}">'
        '<data key="g">multigraph recovery</data>'
        '<node id="01"><data key="n">first</data></node>'
        '<node id="1"><data key="n">merged</data></node><node id="2"/>'
        '<edge source="01" target="2" id="007"><data key="e">A</data></edge>'
        '<edge source="1" target="2" id="7"><data key="w">9</data></edge>'
        '<edge source="01" target="2" id="other"><data key="e">B</data></edge>'
        '<edge source="2" target="2" id="007"><data key="e">loop</data></edge>'
        '</graph></graphml>'
    )
    clean = payload.replace(declaration, 'attr.type="string"') if declaration else (
        payload.replace('attr.name="label" >', 'attr.name="label" attr.type="string">')
    )
    options = dict(node_type=int, edge_key_type=edge_key_type, force_multigraph=force_multigraph)
    expected = nx.parse_graphml(clean, **options)
    _forbid_graphml_delegation(monkeypatch)
    original = payload if entry.endswith("text") else payload.encode()
    with fnx.compatibility_mode("hardened"):
        with pytest.warns(RuntimeWarning, match="graphml key"):
            if entry.startswith("parse"):
                actual = fnx.parse_graphml(original, **options)
            else:
                stream = io.StringIO(original) if isinstance(original, str) else io.BytesIO(original)
                actual = fnx.read_graphml(stream, **options)
                assert not stream.closed
                assert stream.getvalue() == original
    _assert_graphml_matches(actual, expected)
    assert actual.mode == "hardened"
    assert any(record["action"] == "full_validate" for record in actual.decision_records())


@pytest.mark.parametrize("entry", ["parse", "read"])
@pytest.mark.parametrize("converter_error", [None, ValueError, TypeError])
def test_hardened_graphml_recovery_retains_converter_order_and_errors(
    entry, converter_error, monkeypatch
):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        '<graph edgedefault="directed"><node id="01"><data key="z">1+2j</data>'
        '</node><node id="1"/><node id="2"/>'
        '<edge source="01" target="2" id="007"/>'
        '<edge source="1" target="2" id="other"/></graph></graphml>'
    )
    clean = payload.replace('attr.type="complex"', 'attr.type="string"')

    def invoke(module, content, events):
        def node_type(value):
            events.append(("node", value))
            return int(value)

        def edge_key_type(value):
            events.append(("edge", value))
            if converter_error is not None and value == "other":
                raise converter_error("custom recovery key conversion")
            return value

        options = dict(node_type=node_type, edge_key_type=edge_key_type)
        if entry == "read":
            return module.read_graphml(io.BytesIO(content.encode()), **options)
        return module.parse_graphml(content, **options)

    expected_events, actual_events = [], []
    if converter_error is TypeError:
        with pytest.raises(TypeError) as expected_error:
            invoke(nx, clean, expected_events)
        _forbid_graphml_delegation(monkeypatch)
        with fnx.compatibility_mode("hardened"):
            with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
                with pytest.raises(TypeError) as actual_error:
                    invoke(fnx, payload, actual_events)
        assert str(actual_error.value) == str(expected_error.value)
    else:
        expected = invoke(nx, clean, expected_events)
        _forbid_graphml_delegation(monkeypatch)
        with fnx.compatibility_mode("hardened"):
            with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
                actual = invoke(fnx, payload, actual_events)
        _assert_graphml_matches(actual, expected)
    assert actual_events == expected_events


@pytest.mark.parametrize("entry", ["parse", "read"])
@pytest.mark.parametrize("extra", [
    '<node/>',
    '<edge source="a" target="b"><data key="w">not-an-int</data></edge>',
    '<edge source="a" target="b"><data key="z">wrong scope</data></edge>',
    '<edge source="a" target="b" directed="true"/>',
    '<hyperedge><endpoint node="a"/></hyperedge>',
    '<node id="nested"><data key="z"><unsupported/></data></node>',
])
def test_hardened_graphml_type_repair_does_not_admit_other_recoveries(
    entry, extra, monkeypatch
):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        '<key id="w" for="edge" attr.name="weight" attr.type="int"/>'
        '<graph edgedefault="undirected"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b"/><edge source="a" target="b"/>'
        + extra + '</graph></graphml>'
    )
    events = []

    def node_type(value):
        events.append(value)
        return value

    _forbid_graphml_delegation(monkeypatch)
    with fnx.compatibility_mode("hardened"):
        with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
            with pytest.raises(fnx.NetworkXNotImplemented, match="GraphML recovery"):
                if entry == "read":
                    fnx.read_graphml(io.BytesIO(payload.encode()), node_type=node_type)
                else:
                    fnx.parse_graphml(payload, node_type=node_type)
    assert events == [], "Rejected recovery must not invoke user conversion callbacks"


def test_hardened_graphml_mixed_repairs_revalidate_after_ledger_retirement(monkeypatch):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="w" for="edge" attr.name="weight" attr.type="int"/>'
        '<graph edgedefault="undirected"><node id="a"/><node id="b"/>'
        '<edge source="a" target="b"><data key="w">not-an-int</data></edge>'
        + '<edge source="a" target="b"/>' * 8300
        + '</graph><key id="late" for="node" attr.name="late" attr.type="complex"/>'
        '</graphml>'
    ).encode()
    validate = fnx._fnx.validate_graphml
    modes, validated = [], []

    def capture_validation(*args, **kwargs):
        modes.append(kwargs["mode"])
        graph = validate(*args, **kwargs)
        validated.append(graph)
        return graph

    monkeypatch.setattr(fnx._fnx, "validate_graphml", capture_validation)
    with pytest.warns(RuntimeWarning, match="not-an-int"):
        with pytest.raises(fnx.NetworkXNotImplemented, match="GraphML recovery"):
            fnx.read_graphml(io.BytesIO(payload), mode="hardened")
    assert modes == ["hardened", "strict"]
    assert len(validated) == 1, "Strict revalidation must reject the invalid earlier edge"
    records = validated[0].decision_records()
    # The runtime retires older Allow decisions while keeping both recoveries.
    assert any("not-an-int" in record["rationale"] for record in records)
    assert any("unsupported attr.type `complex`" in record["rationale"] for record in records)


@pytest.mark.parametrize("entry", ["parse", "read"])
@pytest.mark.parametrize("construct", ["internal-entity", "cdata"])
def test_hardened_graphml_type_repair_cannot_normalize_other_xml_constructs(
    entry, construct
):
    header, value = (
        ('<!DOCTYPE graphml [<!ENTITY recovered "entity text">]>', '&recovered;')
        if construct == "internal-entity" else
        ("", '<![CDATA[cdata text]]>')
    )
    payload = (
        header + '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        '<graph edgedefault="undirected"><node id="a"><data key="z">'
        + value + '</data></node><node id="b"/>'
        '<edge source="a" target="b"/><edge source="a" target="b"/>'
        '</graph></graphml>'
    )
    with fnx.compatibility_mode("hardened"):
        with pytest.warns(RuntimeWarning, match="unsupported attr.type `complex`"):
            with pytest.raises(fnx.NetworkXNotImplemented, match="GraphML recovery"):
                if entry == "read":
                    fnx.read_graphml(io.BytesIO(payload.encode()))
                else:
                    fnx.parse_graphml(payload)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("construct", ["internal-entity", "cdata"])
def test_graphml_type_repair_guard_recognizes_encoded_xml_constructs(encoding, construct):
    header, value = (
        ('<!DOCTYPE graphml [<!ENTITY recovered "entity text">]>', '&recovered;')
        if construct == "internal-entity" else
        ("", '<![CDATA[cdata text]]>')
    )
    payload = (
        f'<?xml version="1.0" encoding="{encoding}"?>' + header
        + '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        '<graph edgedefault="undirected"><node id="a"><data key="z">'
        + value + '</data></node></graph></graphml>'
    ).encode(encoding)
    assert fnx._graphml_repaired_type_payload(payload) is None


def test_graphml_type_repair_declines_unknown_byte_encoding():
    payload = (
        '<?xml version="1.0" encoding="unknown-graphml-encoding"?>'
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="z" for="node" attr.name="z" attr.type="complex"/>'
        '<graph edgedefault="undirected"><node id="a"/></graph></graphml>'
    ).encode()
    assert fnx._graphml_repaired_type_payload(payload) is None


@pytest.mark.parametrize("entry", ["file", "string"])
def test_graphml_malformed_values_keep_typed_defaults_and_keyed_edges(entry):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="n" for="node" attr.name="rank" attr.type="long"><default>5</default></key>'
        '<key id="e" for="edge" attr.name="measured" attr.type="double"><default>7.5</default></key>'
        '<key id="_fnx_recovered_0" for="graph" attr.name="calibrated" attr.type="boolean"/>'
        '<graph edgedefault="directed"><data key="_fnx_recovered_0">maybe</data>'
        '<node id="01"><data key="n">6</data></node><node id="1"><data key="n">unknown</data></node>'
        '<node id="2"/><edge id="01" source="01" target="2"><data key="e">2.5</data></edge>'
        '<edge id="1" source="1" target="2"><data key="e">pending</data></edge>'
        '</graph></graphml>'
    )
    with fnx.compatibility_mode("hardened"), pytest.warns(RuntimeWarning, match="attr parse failed"):
        if entry == "file":
            graph = fnx.read_graphml(io.BytesIO(payload.encode()), node_type=int, edge_key_type=str)
        else:
            graph = fnx.parse_graphml(payload, node_type=int, edge_key_type=str)
    assert graph.is_directed() and graph.is_multigraph()
    assert dict(graph.graph) == {
        "node_default": {"rank": 5}, "edge_default": {"measured": 7.5}, "calibrated": "maybe",
    }
    assert list(graph.nodes(data=True)) == [(1, {"rank": "unknown"}), (2, {})]
    assert list(graph.edges(keys=True, data=True)) == [
        (1, 2, "01", {"measured": 2.5}), (1, 2, "1", {"measured": "pending"}),
    ]
    assert graph.mode == "hardened"
    assert sum(r["action"] == "full_validate" for r in graph.decision_records()) >= 3


@pytest.mark.parametrize("entry", ["read", "parse"])
@pytest.mark.parametrize("directed", [False, True])
def test_hardened_graphml_keeps_yfiles_drawing_data(entry, directed):
    body = _OWNED_YFILES_DOCUMENTS["geometry-and-labels"].replace(
        '<edge source="a" target="b">', '<edge source="a" target="b" id="first">',
    ).replace('</graph>', '<edge id="parallel" source="a" target="b"/></graph>')
    if not directed:
        body = body.replace('edgedefault="directed"', 'edgedefault="undirected"')
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns" '
        'xmlns:y="http://www.yworks.com/xml/graphml">' + body + '</graphml>'
    )
    expected = nx.parse_graphml(payload, edge_key_type=str)
    with pytest.warns(RuntimeWarning, match="data contains nested elements"):
        if entry == "read":
            stream = io.BytesIO(payload.encode())
            actual = fnx.read_graphml(stream, edge_key_type=str, mode="hardened")
            assert stream.getvalue() == payload.encode() and not stream.closed
        else:
            with fnx.compatibility_mode("hardened"):
                actual = fnx.parse_graphml(payload, edge_key_type=str)
    _assert_graphml_matches(actual, expected)
    assert actual.mode == "hardened"
    assert actual.nodes["a"]["label"] == "first"
    assert actual["a"]["b"]["first"]["label"] == "A & B"
    assert any(
        record["action"] == "full_validate" and "nested elements" in record["rationale"]
        for record in actual.decision_records()
    )


@pytest.mark.parametrize("extra", [
    '<node/>',
    '<node id="other"><data key="n"><unknown/></data></node>',
])
def test_graphml_drawing_reconstruction_cannot_hide_other_repairs(extra):
    body = _OWNED_YFILES_DOCUMENTS["geometry-and-labels"].replace('</graph>', extra + '</graph>')
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns" '
        'xmlns:y="http://www.yworks.com/xml/graphml">' + body + '</graphml>'
    ).encode()
    with pytest.warns(RuntimeWarning):
        with pytest.raises(fnx.NetworkXNotImplemented, match="drawing metadata"):
            fnx.read_graphml(io.BytesIO(payload), mode="hardened")
    with pytest.raises(OSError):
        fnx.read_graphml(io.BytesIO(payload), mode="strict")


@pytest.mark.parametrize("entry", ("read", "parse"))
@pytest.mark.parametrize("directed", (False, True))
@pytest.mark.parametrize("parallel", (False, True))
def test_hardened_graphml_undeclared_data_preserves_graph_boundaries(entry, directed, parallel):
    direction = "directed" if directed else "undirected"
    unknown = '<data key="absent">orphaned</data>'
    second_edge = '<edge id="1" source="01" target="2"/>' if parallel else ''
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<key id="k" for="node" attr.name="rank" attr.type="int"><default>3</default></key>'
        f'<graph edgedefault="{direction}">{unknown}'
        f'<node id="01"><data key="k">7</data>{unknown}</node><node id="2"/>'
        f'<edge id="01" source="01" target="2">{unknown}</edge>{second_edge}</graph>'
        f'<graph edgedefault="{direction}"><node id="3"/><node id="4"/>'
        f'<edge source="3" target="4">{unknown}</edge></graph></graphml>'
    )
    options = {"node_type": int, "edge_key_type": str} if parallel else {}
    clean = payload.replace(unknown, "")
    expected = nx.parse_graphml(clean, **options)
    with pytest.raises(OSError, match="data key not declared"):
        fnx.read_graphml(io.BytesIO(payload.encode()), mode="strict", **options)
    with pytest.warns(RuntimeWarning, match="data key not declared"):
        if entry == "read":
            stream = io.BytesIO(payload.encode())
            actual = fnx.read_graphml(stream, mode="hardened", **options)
            assert not stream.closed and stream.getvalue() == payload.encode()
        else:
            with fnx.compatibility_mode("hardened"):
                actual = fnx.parse_graphml(payload, **options)
    _assert_graphml_matches(actual, expected)
    assert actual.mode == "hardened"
    assert any(
        row["action"] == "full_validate" and row["rationale"].endswith("key=absent")
        for row in actual.decision_records()
    )


@pytest.mark.parametrize("body", (
    '<graph><node id="a"><data key="x"><other/></data></node></graph>',
    '<graph><node id="a"><data key="x">v</data></node></graph>'
    '<key id="x" for="node" attr.type="string" attr.name="value"/>',
    '<graph><node id="a"/><meta><data key="x">v</data></meta></graph>',
))
def test_graphml_undeclared_data_skips_only_owned_scalar_records(body):
    payload = '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">' + body + '</graphml>'
    assert fnx._graphml_without_undeclared_data(payload, {"x"}) is None


@pytest.mark.parametrize("entry", ("read", "parse"))
def test_hardened_graphml_unresolved_repairs_never_merge_graphs(entry):
    payload = (
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">'
        '<graph edgedefault="undirected"><node id="a"/>'
        '<hyperedge><endpoint node="a"/></hyperedge></graph>'
        '<graph edgedefault="undirected"><node id="b"/></graph></graphml>'
    )
    with pytest.warns(RuntimeWarning, match="hyperedges"):
        with pytest.raises(fnx.NetworkXNotImplemented, match="graph boundaries"):
            if entry == "read":
                fnx.read_graphml(io.BytesIO(payload.encode()), mode="hardened")
            else:
                with fnx.compatibility_mode("hardened"):
                    fnx.parse_graphml(payload)
