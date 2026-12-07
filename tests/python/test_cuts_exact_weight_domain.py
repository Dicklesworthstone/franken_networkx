"""Weighted cuts preserve the arithmetic and types of their crossing edges."""

from decimal import Decimal
from fractions import Fraction

import franken_networkx as fnx
import networkx as nx
import pytest


_MISSING = object()
_WEIGHT_CASES = {
    "large_int": [2**53 + 1, 2, 3, 4, 5],
    "accumulated_int": [2**52 + 1] * 5,
    "decimal": [Decimal("1.1"), 2, Decimal("0.3"), _MISSING, 4],
    "fraction": [Fraction(1, 3), 2, Fraction(1, 7), _MISSING, 4],
    "mixed_int_float": [2, 1.5, 3, _MISSING, 4],
    "float_cancellation": [1e16, 1.0, -1e16, 0.0, 0.0],
    "missing_default": [_MISSING, 2, _MISSING, 3, _MISSING],
    "bool": [True, False, True, False, True],
    "positive_infinity": [float("inf"), 2, 3, 4, 5],
    "negative_infinity": [float("-inf"), 2, 3, 4, 5],
    "nan": [float("nan"), 2, 3, 4, 5],
    "signed_zero": [-0.0, 0.0, -0.0, 0.0, 0.0],
    "complex": [1 + 2j, 2, 3, 4, 5],
    "invalid_none": [None, 2, 3, 4, 5],
    "invalid_string": ["invalid", 2, 3, 4, 5],
    "incompatible_scalars": [Decimal("1.1"), 1.5, 3, 4, 5],
}
_CUT_METRICS = (
    "cut_size",
    "conductance",
    "edge_expansion",
    "mixing_expansion",
    "normalized_cut_size",
)
_GRAPH_TYPES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")


def _outcome(function, *args, **kwargs):
    try:
        value = function(*args, **kwargs)
    except Exception as error:
        return ("error", type(error).__name__, str(error))
    # repr also distinguishes signed zero and compares NaN without NaN != NaN.
    return ("value", type(value).__name__, repr(value))


def _weighted_graph(owner, graph_type, values, selector="weight"):
    graph = getattr(owner, graph_type)()
    graph.add_nodes_from(range(4))
    for (left, right), value in zip(
        [(0, 2), (0, 3), (1, 2), (1, 3)], values
    ):
        attrs = {} if value is _MISSING else {selector: value}
        graph.add_edges_from([(left, right, attrs)])
    graph.add_edges_from([(0, 1), (2, 3)])
    if graph.is_directed():
        attrs = {} if values[4] is _MISSING else {selector: values[4]}
        graph.add_edges_from([(2, 0, attrs)])
    if graph.is_multigraph():
        graph.add_edge(0, 2)
    return graph


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
@pytest.mark.parametrize("graph_type", _GRAPH_TYPES)
@pytest.mark.parametrize("case", _WEIGHT_CASES)
def test_weighted_cut_metrics_preserve_numeric_domains(owner, graph_type, case):
    values = _WEIGHT_CASES[case]
    actual_graph = _weighted_graph(owner, graph_type, values)
    expected_graph = _weighted_graph(nx, graph_type, values)
    for name in _CUT_METRICS:
        actual = _outcome(getattr(fnx, name), actual_graph, [0, 1], [2, 3], weight="weight")
        expected = _outcome(getattr(nx, name), expected_graph, [0, 1], [2, 3], weight="weight")
        assert actual == expected, (name, graph_type, case, actual, expected)


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
@pytest.mark.parametrize("graph_type", _GRAPH_TYPES)
@pytest.mark.parametrize("selector", ["capacity", 0, 1, ("cost", "exact")])
def test_weighted_cut_uses_selected_attribute_key(owner, graph_type, selector):
    values = [Fraction(1, 3), 2, _MISSING, Fraction(2, 7), 4]
    actual_graph = _weighted_graph(owner, graph_type, values, selector)
    expected_graph = _weighted_graph(nx, graph_type, values, selector)
    for graph in (actual_graph, expected_graph):
        for _, _, attrs in graph.edges(data=True):
            attrs["weight"] = "unselected"
            if not isinstance(selector, str):
                attrs[str(selector)] = "different key"
    for name in _CUT_METRICS:
        assert _outcome(getattr(fnx, name), actual_graph, [0, 1], [2, 3], weight=selector) == (
            _outcome(getattr(nx, name), expected_graph, [0, 1], [2, 3], weight=selector)
        ), name


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
@pytest.mark.parametrize("graph_type", _GRAPH_TYPES)
@pytest.mark.parametrize(
    "source,target",
    [([0, 1], [2, 3]), ([0, 1], [1, 2]), ([0], [0]), ([0, 1, 2, 3], [])],
    ids=["disjoint", "overlap", "self-loop", "empty-cut"],
)
def test_exact_weighted_boundaries_include_loops_overlap_and_parallel_edges(
    owner, graph_type, source, target
):
    values = [2**53 + 1, 2, 3, 4, 5]
    actual_graph = _weighted_graph(owner, graph_type, values)
    expected_graph = _weighted_graph(nx, graph_type, values)
    for graph in (actual_graph, expected_graph):
        graph.add_edge(0, 0, weight=2**53 + 3)
        if graph.is_multigraph():
            graph.add_edge(0, 0, weight=2**53 + 5)
    actual = fnx.cut_size(actual_graph, source, target, weight="weight")
    expected = nx.cut_size(expected_graph, source, target, weight="weight")
    assert actual == expected
    assert type(actual) is type(expected)


@pytest.mark.parametrize("graph_type", _GRAPH_TYPES)
def test_weighted_cut_type_ignores_weights_outside_the_boundary(graph_type):
    graph = getattr(fnx, graph_type)()
    graph.add_edge(0, 1, weight=2)
    graph.add_edge(2, 3, weight=1.5)
    result = fnx.cut_size(graph, [0], [1], weight="weight")
    assert result == 2
    assert type(result) is int


@pytest.mark.parametrize("graph_type", _GRAPH_TYPES)
def test_exact_weighted_default_cut_uses_complement(graph_type):
    values = [Decimal("1.1"), 2, Decimal("0.3"), _MISSING, 4]
    graph = _weighted_graph(fnx, graph_type, values)
    reference = _weighted_graph(nx, graph_type, values)
    # FNX intentionally supports directed T=None, for which NX3.6.1's
    # cut_size/mixing_expansion raise. Compare the explicit complement.
    for name in _CUT_METRICS:
        assert _outcome(getattr(fnx, name), graph, [0, 1], weight="weight") == (
            _outcome(getattr(nx, name), reference, [0, 1], [2, 3], weight="weight")
        ), name


@pytest.mark.parametrize("graph_type", _GRAPH_TYPES)
@pytest.mark.parametrize("weight", [0.0, Decimal("0"), Fraction(0)])
def test_zero_volume_preserves_numeric_division_errors(graph_type, weight):
    graph = getattr(fnx, graph_type)()
    reference = getattr(nx, graph_type)()
    for candidate in (graph, reference):
        candidate.add_edge(0, 1, weight=weight)
    for name in _CUT_METRICS:
        assert _outcome(getattr(fnx, name), graph, [0], [1], weight="weight") == (
            _outcome(getattr(nx, name), reference, [0], [1], weight="weight")
        ), name


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
def test_unweighted_simple_cut_retains_native_counter(graph_type, monkeypatch):
    graph = getattr(fnx, graph_type)()
    graph.add_edges_from([(0, 1), (0, 2), (2, 0)])
    original = fnx._raw_cut_size
    calls = []

    def counted(*args, **kwargs):
        calls.append(kwargs.get("weight"))
        return original(*args, **kwargs)

    monkeypatch.setattr(fnx, "_raw_cut_size", counted)
    reference = getattr(nx, graph_type)()
    reference.add_edges_from([(0, 1), (0, 2), (2, 0)])
    assert fnx.cut_size(graph, [0], [1, 2]) == nx.cut_size(reference, [0], [1, 2])
    assert calls == [None]
