"""Cut statistics and community quality through NetworkX backend dispatch."""

from decimal import Decimal
from fractions import Fraction
import math

import networkx as nx
from networkx.algorithms.community import quality as nx_quality
import pytest

import franken_networkx as fnx
from franken_networkx import backend as fnx_backend


_CLASSES = ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
_CUTS = (
    "cut_size", "normalized_cut_size", "volume", "conductance",
    "edge_expansion", "node_expansion", "boundary_expansion", "mixing_expansion",
)
_QUALITY = (
    "is_partition", "partition_quality", "intra_community_edges",
    "inter_community_edges", "inter_community_non_edges",
)
_TUPLE_WEIGHT = ("cost", 0)
_WEIGHTED_CUTS = tuple(name for name in _CUTS if name not in ("node_expansion", "boundary_expansion"))
_CUT_CASES = tuple(
    (name, weight)
    for name in _CUTS
    for weight in ((None, "capacity", _TUPLE_WEIGHT) if name in _WEIGHTED_CUTS else (None,))
)


def _graph(library, cls_name="Graph"):
    graph = getattr(library, cls_name)()
    graph.graph["payload"] = ["original graph"]
    graph.add_nodes_from((node, {"payload": [node]}) for node in range(6))
    edges = [(0, 0), (0, 1), (1, 2), (2, 3), (1, 3), (3, 4), (4, 0), (4, 4)]
    if graph.is_directed():
        edges.extend(((3, 1), (4, 3), (2, 0)))
    for index, (u, v) in enumerate(edges):
        attrs = {"capacity": index + 2, _TUPLE_WEIGHT: index + 5, "payload": [index]}
        edge = (u, v, ("original", index), attrs) if graph.is_multigraph() else (u, v, attrs)
        graph.add_edges_from([edge])
    if graph.is_multigraph():
        graph.add_edge(1, 3, key="parallel", capacity=19)
    return graph


def _snapshot(graph):
    edges = graph.edges(keys=True, data=True) if graph.is_multigraph() else graph.edges(data=True)
    return (
        dict(graph.graph),
        [(node, dict(attrs)) for node, attrs in graph.nodes(data=True)],
        [(*edge[:-1], dict(edge[-1])) for edge in edges],
    )


def _warm(graph):
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _inputs(cls_name, route):
    reference = _graph(nx, cls_name)
    graph = _graph(fnx if route == "native" else nx, cls_name)
    if route == "warm":
        _warm(graph)
        for owner in (reference, graph):
            for _, _, attrs in owner.edges(data=True):
                attrs["capacity"] += 23
                attrs[_TUPLE_WEIGHT] = attrs.get(_TUPLE_WEIGHT, 1) + 31
    return reference, graph


def _cut_options(name, weight=None, *, S=None, T=None):
    options = {"S": {0, 1, 2} if S is None else S}
    if name not in ("volume", "node_expansion", "boundary_expansion"):
        # NX 3.6.1's directed cut_size has a documented T=None error; use
        # its explicit complement contract when comparing directed inputs.
        options["T"] = {3, 4, 5} if T is None else T
    if name in _WEIGHTED_CUTS:
        options["weight"] = weight
    return options


def _call(name, graph, route, **options):
    function = getattr(nx_quality if name in _QUALITY else nx, name)
    if route == "native":
        return function(graph, **options)
    return function(G=graph, backend="franken_networkx", **options)


def _outcome(call):
    try:
        value = call()
    except Exception as exc:
        return "error", type(exc), str(exc)
    return "value", type(value), value


@pytest.mark.parametrize("name,weight", _CUT_CASES)
@pytest.mark.parametrize("cls_name", _CLASSES)
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_cut_statistics_match_networkx(name, weight, cls_name, route):
    reference, graph = _inputs(cls_name, route)
    options = _cut_options(name, weight)
    expected = getattr(nx, name)(reference, backend="networkx", **options)
    before = _snapshot(graph)
    actual = _call(name, graph, route, **options)
    assert type(actual) is type(expected)
    assert actual == expected
    assert _snapshot(graph) == before


@pytest.mark.parametrize("name", _CUTS)
@pytest.mark.parametrize("route", ("cold", "native"))
def test_cut_statistics_default_complement_and_overlapping_sets(name, route):
    reference, graph = _inputs("Graph", route)
    options = {"S": {0, 1, 2}}
    assert _call(name, graph, route, **options) == getattr(nx, name)(reference, **options)
    if name not in ("volume", "node_expansion", "boundary_expansion"):
        options["T"] = {1, 2, 3}
        assert _call(name, graph, route, **options) == getattr(nx, name)(reference, **options)


@pytest.mark.parametrize("name", _QUALITY)
@pytest.mark.parametrize("cls_name", _CLASSES)
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_community_quality_matches_networkx(name, cls_name, route):
    reference, graph = _inputs(cls_name, route)
    partition = [{0, 1, 2}, {3, 4}, {5}]
    parameter = "communities" if name == "is_partition" else "partition"
    options = {parameter: partition}
    expected = getattr(nx_quality, name)(reference, backend="networkx", **options)
    before = _snapshot(graph)
    actual = _call(name, graph, route, **options)
    assert type(actual) is type(expected)
    assert actual == expected
    assert _snapshot(graph) == before


def _partition(shape):
    if shape == "partial":
        return [{0, 1}, {3, 4}]
    if shape == "overlap":
        return [{0, 1, 2}, {2, 3, 4, 5}]
    if shape == "unknown":
        return [{0, 1, 2}, {3, 4, 5, 99}]
    if shape == "duplicates":
        return [[0, 1, 1, 2], [3, 4, 5]]
    if shape == "empty":
        return []
    blocks = [{0, 1, 2}, set(), {3, 4, 5}]
    if shape == "generator":
        return (block for block in blocks)
    if shape == "inner-iterators":
        return [iter(block) for block in blocks]
    if shape == "dictionary":
        return {"first": blocks[0], "empty": blocks[1], "last": blocks[2]}
    return tuple(blocks)


@pytest.mark.parametrize("name", _QUALITY)
@pytest.mark.parametrize("shape", (
    "partial", "overlap", "unknown", "duplicates", "empty",
    "generator", "inner-iterators", "dictionary", "tuple",
))
@pytest.mark.parametrize("route", ("cold", "native"))
def test_quality_partition_contracts_match_networkx(name, shape, route):
    reference, graph = _inputs("MultiDiGraph", route)
    parameter = "communities" if name == "is_partition" else "partition"
    expected = _outcome(lambda: getattr(nx_quality, name)(
        reference, backend="networkx", **{parameter: _partition(shape)}
    ))
    actual = _outcome(lambda: _call(name, graph, route, **{parameter: _partition(shape)}))
    assert actual == expected


@pytest.mark.parametrize("cls_name", _CLASSES)
@pytest.mark.parametrize("shape", ("empty", "isolated", "loop"))
@pytest.mark.parametrize("route", ("cold", "native"))
def test_partition_quality_zero_denominator_contracts(cls_name, shape, route):
    reference = getattr(nx, cls_name)()
    graph = getattr(fnx if route == "native" else nx, cls_name)()
    for owner in (reference, graph):
        if shape != "empty":
            owner.add_node(0)
        if shape == "loop":
            owner.add_edge(0, 0)
    partition = [] if shape == "empty" else [{0}]
    expected = _outcome(lambda: nx_quality.partition_quality(
        reference, partition, backend="networkx"
    ))
    actual = _outcome(lambda: _call("partition_quality", graph, route, partition=partition))
    assert actual == expected


@pytest.mark.parametrize("name", _CUTS + _QUALITY)
def test_statistics_observe_changed_view_filters_after_cached_conversion(name):
    source = _graph(nx)
    selected = set(source)
    graph = nx.subgraph_view(source, filter_node=selected.__contains__)
    _warm(graph)
    selected.remove(4)
    if name in _CUTS:
        options = _cut_options(name, "capacity", T={3, 5})
    else:
        parameter = "communities" if name == "is_partition" else "partition"
        options = {parameter: [{0, 1, 2}, {3, 5}]}
    function = getattr(nx_quality if name in _QUALITY else nx, name)
    expected = _outcome(lambda: function(graph, backend="networkx", **options))
    actual = _outcome(lambda: _call(name, graph, "warm", **options))
    assert actual == expected


@pytest.mark.parametrize("name", ("cut_size", "conductance"))
@pytest.mark.parametrize("value", (2**80 + 1, Decimal("1.25"), Fraction(7, 3)))
@pytest.mark.parametrize("cls_name", _CLASSES)
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_weighted_backend_preserves_exact_numeric_values_and_types(name, value, cls_name, route):
    reference = getattr(nx, cls_name)([(0, 1), (1, 2)])
    graph = getattr(fnx if route == "native" else nx, cls_name)([(0, 1), (1, 2)])
    if route == "warm":
        _warm(graph)
    for owner in (reference, graph):
        for _, _, attrs in owner.edges(data=True):
            attrs["weight"] = value
    options = {"S": {0}, "T": {1, 2}, "weight": "weight"}
    expected = getattr(nx, name)(reference, backend="networkx", **options)
    actual = _call(name, graph, route, **options)
    assert type(actual) is type(expected)
    assert actual == expected


@pytest.mark.parametrize("value", (float("inf"), float("nan")))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_cut_backend_retains_nonfinite_weights(value, route):
    reference = nx.Graph([(0, 1)])
    graph = (fnx if route == "native" else nx).Graph([(0, 1)])
    if route == "warm":
        _warm(graph)
    for owner in (reference, graph):
        owner[0][1]["weight"] = value
    options = {"S": {0}, "T": {1}, "weight": "weight"}
    expected = nx.cut_size(reference, backend="networkx", **options)
    actual = _call("cut_size", graph, route, **options)
    assert type(actual) is type(expected)
    assert math.isnan(actual) if math.isnan(expected) else actual == expected


@pytest.mark.parametrize("name", _CUTS)
@pytest.mark.parametrize("nodes", (set(), {99}))
@pytest.mark.parametrize("route", ("cold", "native"))
def test_cut_backend_empty_and_unknown_node_contracts(name, nodes, route):
    reference, graph = _inputs("Graph", route)
    options = _cut_options(name, S=nodes)
    expected = _outcome(lambda: getattr(nx, name)(reference, backend="networkx", **options))
    actual = _outcome(lambda: _call(name, graph, route, **options))
    assert actual == expected


@pytest.mark.parametrize("value", (None, "not a number"))
@pytest.mark.parametrize("route", ("cold", "native"))
def test_cut_backend_invalid_weights_preserve_arithmetic_errors(value, route):
    reference = nx.Graph([(0, 1)])
    graph = (fnx if route == "native" else nx).Graph([(0, 1)])
    for owner in (reference, graph):
        owner[0][1]["weight"] = value
    options = {"S": {0}, "T": {1}, "weight": "weight"}
    expected = _outcome(lambda: nx.cut_size(reference, backend="networkx", **options))
    actual = _outcome(lambda: _call("cut_size", graph, route, **options))
    assert actual == expected


@pytest.mark.parametrize("name", _QUALITY)
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
def test_quality_backend_retains_partition_iterator_errors(name, route):
    class FailingPartition:
        def __iter__(self):
            raise nx.NetworkXNotImplemented("partition stream failed")

    _, graph = _inputs("Graph", route)
    parameter = "communities" if name == "is_partition" else "partition"
    with pytest.raises(nx.NetworkXNotImplemented, match="partition stream failed"):
        _call(name, graph, route, **{parameter: FailingPartition()})


@pytest.mark.parametrize("name", ("inter_community_edges", "inter_community_non_edges"))
@pytest.mark.parametrize("route", ("cold", "warm", "native"))
@pytest.mark.parametrize("positional", (False, True))
@pytest.mark.parametrize("error_type", (None, LookupError, nx.NetworkXNotImplemented))
def test_callable_partitions_discard_callback_conversions(name, route, positional, error_type):
    reference, graph = _inputs("Graph", route)
    observed = []

    def relation(u, v):
        if not observed:
            observed.append((u, v))
            graph.nodes[0]["callback"] = ["partition mutation"]
            graph[0][1]["capacity"] = 101
            if route != "native":
                # A callback can populate a conversion cache through another
                # backend algorithm, even if this call began without a cache.
                _warm(graph)
            if error_type is not None:
                raise error_type("partition callback failed")
        return (u < 3) == (v < 3)

    def invoke():
        function = getattr(nx_quality, name)
        options = {} if route == "native" else {"backend": "franken_networkx"}
        if positional:
            return function(graph, relation, **options)
        return function(G=graph, partition=relation, **options)

    if error_type is None:
        expected = getattr(nx_quality, name)(
            reference, [{0, 1, 2}, {3, 4, 5}], backend="networkx"
        )
        assert invoke() == expected
    else:
        with pytest.raises(error_type, match="partition callback failed"):
            invoke()
    assert observed
    assert graph.nodes[0]["callback"] == ["partition mutation"]
    assert graph[0][1]["capacity"] == 101
    if route != "native":
        assert not graph.__networkx_cache__.get("backends", {}).get("franken_networkx")
        converted = nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
        assert converted[0][1]["capacity"] == 101


def test_cut_quality_backend_metadata_contains_owned_canonical_routes():
    from fnx_backend_info import get_backend_info

    metadata = get_backend_info()["functions"]
    for name in _CUTS + _QUALITY:
        assert name in metadata
        assert name in fnx_backend.get_backend_info()["functions"]
        implementation = getattr(fnx.community if name in _QUALITY else fnx, name)
        if name == "partition_quality":
            implementation = fnx.community._partition_quality
        assert fnx_backend._SUPPORTED_ALGORITHMS[name] is implementation
