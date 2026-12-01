"""Tests for graph6, sparse6, and weighted edgelist wrappers."""

import builtins
import bz2
import gzip
from io import BytesIO, StringIO
from pathlib import Path

import networkx as nx
import pytest

import franken_networkx as fnx


def _path_graph():
    graph = fnx.path_graph(4)
    return graph


def test_graph6_byte_and_parse_round_trip():
    graph = _path_graph()

    encoded = fnx.to_graph6_bytes(graph, header=False)
    parsed = fnx.readwrite.parse_graph6(encoded.decode("ascii"))
    restored = fnx.from_graph6_bytes(encoded)

    assert parsed.number_of_nodes() == 4
    assert parsed.number_of_edges() == 3
    assert restored.number_of_nodes() == 4
    assert restored.number_of_edges() == 3


def test_sparse6_byte_and_parse_round_trip():
    graph = _path_graph()

    encoded = fnx.to_sparse6_bytes(graph, header=False)
    parsed = fnx.readwrite.parse_sparse6(encoded.decode("ascii"))
    restored = fnx.from_sparse6_bytes(encoded)

    assert parsed.number_of_nodes() == 4
    assert parsed.number_of_edges() == 3
    assert restored.number_of_nodes() == 4
    assert restored.number_of_edges() == 3


def test_graph6_and_sparse6_file_round_trip(tmp_path: Path):
    graph = _path_graph()
    graph6_path = tmp_path / "graph.g6"
    sparse6_path = tmp_path / "graph.s6"

    fnx.write_graph6(graph, graph6_path)
    fnx.write_sparse6(graph, sparse6_path)

    graph6_loaded = fnx.read_graph6(graph6_path)
    sparse6_loaded = fnx.read_sparse6(sparse6_path)

    assert graph6_loaded.number_of_nodes() == 4
    assert graph6_loaded.number_of_edges() == 3
    assert sparse6_loaded.number_of_nodes() == 4
    assert sparse6_loaded.number_of_edges() == 3


def test_graph6_known_networkx_encodings():
    assert fnx.to_graph6_bytes(fnx.Graph()) == b">>graph6<<?\n"
    assert fnx.to_graph6_bytes(fnx.path_graph(2)) == b">>graph6<<A_\n"
    assert fnx.to_graph6_bytes(fnx.complete_graph(4)) == b">>graph6<<C~\n"
    assert fnx.to_graph6_bytes(fnx.complete_graph(4), header=False) == b"C~\n"


def test_sparse6_known_networkx_encodings():
    assert fnx.to_sparse6_bytes(fnx.Graph()) == b">>sparse6<<:?\n"
    assert fnx.to_sparse6_bytes(fnx.path_graph(2)) == b">>sparse6<<:An\n"
    assert fnx.to_sparse6_bytes(fnx.complete_graph(4)) == b">>sparse6<<:CcKI\n"
    assert fnx.to_sparse6_bytes(fnx.complete_graph(4), header=False) == b":CcKI\n"


def test_sparse6_directed_graph_bytes_match_networkx():
    graph = fnx.DiGraph([(0, 1), (1, 2), (2, 0)])
    expected = nx.DiGraph([(0, 1), (1, 2), (2, 0)])

    assert fnx.to_sparse6_bytes(graph) == nx.to_sparse6_bytes(expected)
    assert fnx.to_sparse6_bytes(graph, header=False) == nx.to_sparse6_bytes(
        expected, header=False
    )


def test_sparse6_directed_multigraph_bytes_match_networkx():
    graph = fnx.MultiDiGraph()
    expected = nx.MultiDiGraph()
    for target in (graph, expected):
        target.add_edges_from([(0, 1), (1, 0), (1, 0), (1, 2)])

    assert fnx.to_sparse6_bytes(graph) == nx.to_sparse6_bytes(expected)


def test_write_sparse6_undirected_graphs_match_networkx(tmp_path: Path):
    cases = []

    graph = fnx.Graph([(2, 0), (0, 1)])
    expected = nx.Graph([(2, 0), (0, 1)])
    cases.append((graph, expected))

    multigraph = fnx.MultiGraph()
    multi_expected = nx.MultiGraph()
    for target in (multigraph, multi_expected):
        target.add_edges_from([("b", "a"), ("b", "a"), ("a", "c")])
    cases.append((multigraph, multi_expected))

    for index, (graph, expected) in enumerate(cases):
        fnx_path = tmp_path / f"fnx-{index}.s6"
        nx_path = tmp_path / f"nx-{index}.s6"

        fnx.write_sparse6(graph, fnx_path, header=False)
        nx.write_sparse6(expected, nx_path, header=False)

        assert fnx_path.read_bytes() == nx_path.read_bytes()


@pytest.mark.parametrize(
    "fnx_cls,nx_cls",
    [(fnx.DiGraph, nx.DiGraph), (fnx.MultiDiGraph, nx.MultiDiGraph)],
)
def test_write_sparse6_rejects_directed_graphs_like_networkx(fnx_cls, nx_cls):
    graph = fnx_cls()
    expected = nx_cls()
    for target in (graph, expected):
        target.add_edges_from([(0, 1), (1, 2)])

    with pytest.raises(fnx.NetworkXNotImplemented) as fnx_exc:
        fnx.write_sparse6(graph, BytesIO())
    with pytest.raises(nx.NetworkXNotImplemented) as nx_exc:
        nx.write_sparse6(expected, BytesIO())

    assert str(fnx_exc.value) == str(nx_exc.value)


def test_graph6_sparse6_nodes_filter_matches_networkx():
    graph = fnx.Graph()
    graph.add_nodes_from([2, 1, 0, 3])
    graph.add_edges_from([(2, 1), (1, 0), (0, 3), (2, 3)])

    expected = nx.Graph()
    expected.add_nodes_from([2, 1, 0, 3])
    expected.add_edges_from([(2, 1), (1, 0), (0, 3), (2, 3)])

    node_cases = ([1, 2, 0], [3, 0, 2], [1, 1, 2], [99, 1, 2], [99])
    for nodes in node_cases:
        assert fnx.to_graph6_bytes(graph, nodes=nodes, header=False) == nx.to_graph6_bytes(
            expected, nodes=nodes, header=False
        )
        assert fnx.to_sparse6_bytes(graph, nodes=nodes, header=False) == nx.to_sparse6_bytes(
            expected, nodes=nodes, header=False
        )


@pytest.mark.parametrize("header", [False, True])
def test_graph6_uses_induced_node_order_for_small_selections(header):
    # The parent visits 31 first, while its small induced view visits 17 first.
    labels = [31, 26, 17, 40, 11, 7, 20, 5, 4, 2]
    source = fnx.Graph()
    oracle = nx.Graph()
    for graph in (source, oracle):
        graph.add_nodes_from(labels)
        graph.add_edge(31, 26)
        graph.add_edge(17, 17)
    chosen = [31, 26, 17, 31, 99]
    expected = nx.to_graph6_bytes(oracle, nodes=iter(chosen), header=header)
    assert fnx.to_graph6_bytes(source, nodes=iter(chosen), header=header) == expected
    stream = BytesIO()
    fnx.write_graph6(source, stream, nodes=iter(chosen), header=header)
    assert stream.getvalue() == expected
    assert list(nx.from_graph6_bytes(expected.strip()).edges()) == [(1, 2)]


@pytest.mark.parametrize("size", [0, 1, 5, 62, 63, 64, 257])
def test_graph6_packed_edge_positions_match_networkx(size):
    source = fnx.Graph()
    oracle = nx.Graph()
    labels = [(i, "vertex") for i in reversed(range(size))]
    for graph in (source, oracle):
        graph.add_nodes_from(labels)
        for j in range(1, size):
            # Non-adjacent triangle columns, reversed endpoints, self-loops,
            # and multiple bits in the same output byte.
            graph.add_edge(labels[j], labels[j // 3])
            graph.add_edge(labels[j - 1], labels[j])
            graph.add_edge(labels[j], labels[j])
    expected = nx.to_graph6_bytes(oracle)
    assert fnx.to_graph6_bytes(source) == expected
    assert set(fnx.from_graph6_bytes(expected).edges()) == set(
        nx.from_graph6_bytes(expected.strip()).edges()
    )


@pytest.mark.parametrize("size", [1, 2, 4, 8, 16, 32, 63, 64, 65, 257])
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph", "DiGraph", "MultiDiGraph"])
def test_sparse6_packed_records_match_networkx(size, graph_type):
    graph = getattr(fnx, graph_type)()
    oracle = getattr(nx, graph_type)()
    for target in (graph, oracle):
        target.add_nodes_from(reversed(range(size)))
        target.add_edge(0, 0)
        if size > 2:
            row = size // 2
            target.add_edges_from([(row, 1), (0, row), (row, 1), (1, row)])
    # Vary the ending record and number of residual bits in the power-of-two
    # padding case. Keep the final vertex isolated for the full-graph input.
    for nodes in (None, [0], [0, size // 2], list(range(0, size, 3))):
        expected = nx.to_sparse6_bytes(oracle, nodes=nodes)
        assert fnx.to_sparse6_bytes(graph, nodes=nodes) == expected
        actual = fnx.from_sparse6_bytes(expected.rstrip(b"\n"))
        reference = nx.from_sparse6_bytes(expected.rstrip(b"\n"))
        assert _compact_graph_snapshot(actual) == _compact_graph_snapshot(reference)


def test_sparse6_single_node_selection_uses_graph_node_semantics():
    # A string that names a graph node is one vertex, even though its letters
    # are iterable and may independently name different vertices.
    labels = ["alpha", "a", "l", "p", "h"]
    edges = [("alpha", "alpha"), ("a", "l"), ("p", "h")]
    graph, oracle = fnx.MultiGraph(), nx.MultiGraph()
    for target in (graph, oracle):
        target.add_nodes_from(labels)
        target.add_edges_from(edges)
    expected = nx.to_sparse6_bytes(oracle, nodes="alpha", header=False)
    assert fnx.to_sparse6_bytes(graph, nodes="alpha", header=False) == expected
    sink = BytesIO()
    fnx.write_sparse6(graph, sink, nodes="alpha", header=False)
    assert sink.getvalue() == expected


def test_sparse6_nonconsecutive_parallel_records_keep_keys_and_neighbor_order():
    # In row 3 the stream lists neighbors 0, 1, 0 rather than canonical order.
    payload = b":CwG"
    graph = fnx.from_sparse6_bytes(payload)
    expected = nx.from_sparse6_bytes(payload)
    assert graph.is_multigraph()
    assert list(graph[3]) == list(expected[3]) == [0, 1]
    assert list(graph.edges(keys=True)) == list(expected.edges(keys=True))


def test_sparse6_out_of_order_simple_row_preserves_projection_order():
    # Row 3 lists neighbors 2, 1, 0. NetworkX builds the simple result from
    # node-ordered adjacency, which exposes these neighbors as 0, 1, 2.
    payload = b":CyG"
    expected = nx.from_sparse6_bytes(payload)
    actual = fnx.from_sparse6_bytes(payload)
    assert not actual.is_multigraph()
    assert list(actual[3]) == list(expected[3]) == [0, 1, 2]


def test_sparse6_duplicate_edges_return_multigraph():
    graph = fnx.from_sparse6_bytes(b":A_")

    assert graph.is_multigraph()
    assert graph.number_of_nodes() == 2
    assert graph.number_of_edges() == 3
    assert list(graph.edges()) == [(0, 1), (0, 1), (0, 1)]


def test_sparse6_direct_bytes_keep_trailing_newline_payload():
    graph = fnx.from_sparse6_bytes(b":@\n")
    expected = nx.from_sparse6_bytes(b":@\n")

    assert graph.number_of_nodes() == expected.number_of_nodes() == 1
    assert graph.number_of_edges() == expected.number_of_edges() == 1
    assert list(graph.edges()) == list(expected.edges()) == [(0, 0)]


def test_sparse6_direct_bytes_do_not_reject_high_byte_upfront():
    with pytest.raises(IndexError, match="list index out of range"):
        fnx.from_sparse6_bytes(b":\x7f")
    with pytest.raises(IndexError, match="list index out of range"):
        nx.from_sparse6_bytes(b":\x7f")

    with pytest.raises(ValueError, match="must be in range"):
        fnx.from_graph6_bytes(b"\x7f")


def test_graph6_and_sparse6_read_multiple_graphs_from_binary_stream():
    graph6_graphs = fnx.read_graph6(BytesIO(b"A_\nC~\n\n"))
    sparse6_graphs = fnx.read_sparse6(BytesIO(b":An\n:CcKI\n\n"))

    assert [graph.number_of_edges() for graph in graph6_graphs] == [1, 6]
    assert [graph.number_of_edges() for graph in sparse6_graphs] == [1, 6]


def _compact_graph_snapshot(graph):
    return graph.is_multigraph(), list(graph), list(graph.edges())


@pytest.mark.parametrize("kind", ("graph6", "sparse6"))
@pytest.mark.parametrize("suffix", (".gz", ".gzip", ".bz2"))
@pytest.mark.parametrize("header", (False, True))
@pytest.mark.parametrize("path_type", (str, Path))
def test_compressed_compact_writes_are_readable_by_networkx(
    tmp_path, kind, suffix, header, path_type
):
    graph_type = "MultiGraph" if kind == "sparse6" else "Graph"
    actual_graph = getattr(fnx, graph_type)()
    expected_graph = getattr(nx, graph_type)()
    for graph in (actual_graph, expected_graph):
        graph.add_nodes_from(["c", "b", "a", "isolated"])
        graph.add_edges_from([("c", "b"), ("b", "a")])
        if kind == "sparse6":
            graph.add_edges_from([("c", "b"), ("a", "a")])
    path = path_type(tmp_path / (kind + suffix))
    assert getattr(fnx, "write_" + kind)(actual_graph, path, header=header) is None
    decompress = bz2.decompress if suffix == ".bz2" else gzip.decompress
    payload = decompress(Path(path).read_bytes())
    expected_payload = getattr(nx, "to_" + kind + "_bytes")(
        expected_graph, header=header
    )
    assert payload == expected_payload
    expected = getattr(nx, "read_" + kind)(BytesIO(expected_payload))
    assert _compact_graph_snapshot(getattr(nx, "read_" + kind)(path)) == (
        _compact_graph_snapshot(expected)
    )
    assert _compact_graph_snapshot(getattr(fnx, "read_" + kind)(path)) == (
        _compact_graph_snapshot(expected)
    )


@pytest.mark.parametrize("kind", ("graph6", "sparse6"))
@pytest.mark.parametrize("suffix", (".txt", ".gz", ".gzip", ".bz2"))
@pytest.mark.parametrize("count", (0, 1, 2))
def test_compact_dataset_reads_keep_single_and_multiple_result_shapes(
    tmp_path, kind, suffix, count
):
    encoder = getattr(nx, "to_" + kind + "_bytes")
    payload = b"\n  \n" + b"\n".join(
        encoder(nx.path_graph(index + 2), header=index == 0)
        for index in range(count)
    )
    compressed = (
        bz2.compress(payload) if suffix == ".bz2"
        else gzip.compress(payload) if suffix in (".gz", ".gzip")
        else payload
    )
    path = tmp_path / ("dataset" + suffix)
    path.write_bytes(compressed)
    expected = getattr(nx, "read_" + kind)(path)
    actual = getattr(fnx, "read_" + kind)(path)
    assert isinstance(actual, list) == isinstance(expected, list) == (count != 1)
    if count == 1:
        actual, expected = [actual], [expected]
    assert list(map(_compact_graph_snapshot, actual)) == list(
        map(_compact_graph_snapshot, expected)
    )


@pytest.mark.parametrize("kind", ("graph6", "sparse6"))
@pytest.mark.parametrize("text", (False, True))
def test_compact_readers_iterate_nonseekable_streams_without_closing(kind, text):
    base = StringIO if text else BytesIO

    class LineOnly(base):
        def read(self, *args):
            raise AssertionError("compact readers must consume one line at a time")

        def readlines(self, *args):
            raise AssertionError("compact readers must not buffer every line")

        def seek(self, *args):
            raise AssertionError("compact readers must not seek")

    payload = getattr(nx, "to_" + kind + "_bytes")(nx.path_graph(3))
    stream = LineOnly(payload.decode("ascii") if text else payload)
    actual = getattr(fnx, "read_" + kind)(stream)
    expected = getattr(nx, "read_" + kind)(BytesIO(payload))
    assert _compact_graph_snapshot(actual) == _compact_graph_snapshot(expected)
    assert not stream.closed


@pytest.mark.parametrize("kind", ("graph6", "sparse6"))
def test_compact_reader_stops_at_malformed_record_and_keeps_stream_open(kind):
    valid = getattr(nx, "to_" + kind + "_bytes")(nx.path_graph(3))
    observations = []
    for lib in (nx, fnx):
        stream = BytesIO(valid + b"invalid\n" + valid)
        with pytest.raises(Exception) as exc:
            getattr(lib, "read_" + kind)(stream)
        observations.append((type(exc.value), str(exc.value), stream.tell()))
        assert not stream.closed
        assert stream.readline() == valid
    assert observations[0] == observations[1]


@pytest.mark.parametrize("kind", ("graph6", "sparse6"))
def test_compact_reader_parses_before_requesting_the_next_record(kind):
    valid = getattr(nx, "to_" + kind + "_bytes")(nx.path_graph(3))
    observations = []
    for lib in (nx, fnx):
        events = []

        def records():
            events.append("first")
            yield valid
            events.append("invalid")
            yield b"invalid\n"
            events.append("unreachable")
            raise AssertionError("read beyond the malformed graph")

        with pytest.raises(Exception) as exc:
            getattr(lib, "read_" + kind)(records())
        observations.append((type(exc.value), str(exc.value), events))
    assert observations[0] == observations[1]
    assert observations[0][2] == ["first", "invalid"]


@pytest.mark.parametrize("kind", ("graph6", "sparse6"))
@pytest.mark.parametrize("text", (False, True))
def test_compact_writers_leave_caller_owned_destinations_open(kind, text):
    stream = StringIO() if text else BytesIO()
    getattr(fnx, "write_" + kind)(fnx.path_graph(3), stream)
    assert not stream.closed
    actual = stream.getvalue()
    if text:
        actual = actual.encode("ascii")
    assert actual == getattr(nx, "to_" + kind + "_bytes")(nx.path_graph(3))


def test_graph6_sparse6_do_not_import_networkx(monkeypatch):
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "networkx" or name.startswith("networkx."):
            raise AssertionError(f"unexpected NetworkX import: {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)

    graph = fnx.path_graph(3)
    assert fnx.from_graph6_bytes(fnx.to_graph6_bytes(graph)).number_of_edges() == 2
    assert fnx.read_sparse6(BytesIO(fnx.to_sparse6_bytes(graph))).number_of_edges() == 2


def test_graph6_rejects_directed_and_multigraph_writes():
    with pytest.raises(fnx.NetworkXNotImplemented, match="not implemented for directed type"):
        fnx.to_graph6_bytes(fnx.DiGraph())
    with pytest.raises(fnx.NetworkXNotImplemented, match="not implemented for multigraph type"):
        fnx.to_graph6_bytes(fnx.MultiGraph())
    with pytest.raises(fnx.NetworkXNotImplemented, match="not implemented for multigraph type"):
        fnx.to_graph6_bytes(fnx.MultiDiGraph())


def test_weighted_edgelist_round_trip(tmp_path: Path):
    graph = fnx.Graph()
    graph.add_edge("a", "b", weight=2.5)
    graph.add_edge("b", "c", weight=1.5)
    path = tmp_path / "weighted.edgelist"

    fnx.write_weighted_edgelist(graph, path)
    restored = fnx.read_weighted_edgelist(path)

    assert restored["a"]["b"]["weight"] == 2.5
    assert restored["b"]["c"]["weight"] == 1.5
