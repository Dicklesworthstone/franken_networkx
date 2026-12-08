"""Parity for write_graphml_xml / write_graphml_lxml signatures.

Self-review found the two GraphML writer aliases were missing
``infer_numeric_types`` in slot #5, even though the canonical
``write_graphml`` shipped with the kwarg already. Drop-in callers
hit ``TypeError: got an unexpected keyword argument
'infer_numeric_types'``. Aligned both wrappers to forward the kwarg
through to the core writer.
"""

from __future__ import annotations

import bz2
import gzip
import inspect
import io
import pathlib
import tempfile

import pytest

import franken_networkx as fnx

try:
    import networkx as nx
    HAS_NX = True
except ImportError:
    HAS_NX = False

needs_nx = pytest.mark.skipif(not HAS_NX, reason="networkx not installed")


@needs_nx
@pytest.mark.parametrize("fn_name", ["write_graphml_xml", "write_graphml_lxml"])
def test_writer_signatures_match_networkx(fn_name):
    fnx_sig = inspect.signature(getattr(fnx, fn_name))
    nx_sig = inspect.signature(getattr(nx, fn_name))
    fnx_params = list(fnx_sig.parameters.keys())
    nx_params = [
        k for k, v in nx_sig.parameters.items()
        if k not in ("backend", "backend_kwargs")
    ]
    assert fnx_params == nx_params
    # Confirm infer_numeric_types is at the documented position
    assert "infer_numeric_types" in fnx_params
    assert fnx_sig.parameters["infer_numeric_types"].default is False


@needs_nx
@pytest.mark.parametrize("fn_name", ["write_graphml_xml", "write_graphml_lxml"])
def test_writer_accepts_infer_numeric_types(fn_name):
    G = fnx.karate_club_graph()
    fn = getattr(fnx, fn_name)
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / "g.graphml"
        # Must not raise on the kwarg
        try:
            fn(G, str(p), infer_numeric_types=True)
        except ImportError:
            # write_graphml_lxml may need lxml; skip in that case
            if "lxml" in fn_name:
                pytest.skip("lxml not available")
            raise
        # File should exist and be non-empty
        assert p.exists() and p.stat().st_size > 0


@needs_nx
def test_write_graphml_xml_positional_call_matches_networkx():
    """Positional call ordering must match nx so positional usage is
    identical."""
    G = fnx.karate_club_graph()
    with tempfile.TemporaryDirectory() as td:
        p1 = pathlib.Path(td) / "f.graphml"
        # Positional: G, path, encoding, prettyprint, infer_numeric_types
        fnx.write_graphml_xml(G, str(p1), "utf-8", True, False)
        assert p1.exists()

@needs_nx
@pytest.mark.parametrize("writer", ["write_graphml", "write_graphml_xml", "write_graphml_lxml"])
@pytest.mark.parametrize("case", ["reciprocal", "filtered_multi", "edge_report"])
def test_graphml_writes_public_edge_rows(writer, case):
    def graph():
        if case == "reciprocal":
            directed = nx.DiGraph()
            directed.add_edge(0, 1, weight=13)
            directed.add_edge(1, 0, weight=29)
            result = directed.to_undirected(as_view=True)
        elif case == "filtered_multi":
            multi = nx.MultiGraph()
            multi.add_edge(0, 1, key="hidden", weight=2)
            multi.add_edge(1, 2, key="visible", weight=3)
            result = nx.subgraph_view(
                multi, filter_edge=lambda u, v, key: u > v or key == "visible"
            )
        else:
            result = nx.DiGraph([(0, 1), (1, 2)])
            reported = nx.DiGraph()
            reported.add_edge(2, 0, weight=97)
            result.edges = reported.edges
        result.graph["id"] = "source"
        return result

    expected_graph, actual_graph = graph(), graph()
    expected, actual = io.BytesIO(), io.BytesIO()
    getattr(nx, writer)(expected_graph, expected)
    getattr(fnx, writer)(actual_graph, actual)
    assert actual.getvalue() == expected.getvalue()
    assert actual_graph.graph == expected_graph.graph


@needs_nx
@pytest.mark.parametrize("writer", ["write_graphml", "write_graphml_xml", "write_graphml_lxml"])
@pytest.mark.parametrize("suffix,opener", [(".gz", gzip.open), (".bz2", bz2.open)])
def test_graphml_compressed_paths_preserve_writer_bytes(tmp_path, writer, suffix, opener):
    graphs = [module.MultiDiGraph() for module in (nx, fnx)]
    for graph in graphs:
        graph.add_edge("a", "b", key="first", cost=2)
        graph.add_edge("a", "b", key="second", cost=2.5)
        graph.nodes["a"]["label"] = "café"
    reference = io.BytesIO()
    getattr(nx, writer)(graphs[0], reference, infer_numeric_types=True)
    path = tmp_path / ("graph.graphml" + suffix)
    getattr(fnx, writer)(graphs[1], path, infer_numeric_types=True)
    with opener(path, "rb") as stream:
        assert stream.read() == reference.getvalue()
