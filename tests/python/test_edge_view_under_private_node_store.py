"""`G.edges()` must read the adjacency, not the node view.

br-r37-c1-ka7fd. Assigning ``G._node = {...}`` makes the node view report the
assigned mapping while ``_adj`` keeps the native rows. networkx's ``EdgeView``
iterates ``_adj`` and never consults ``_node``, so the edges held in ``_adj``
come back regardless. fnx iterated the NODE list and then indexed the adjacency
with each node, which raised ``KeyError`` for a node that exists only in the
assigned mapping:

    fnx  list(g.edges())  -> KeyError: 'private'
    nx   list(g.edges())  -> [('a', 'b')]

Two separate defects produced that, and the multigraph one hid behind the first:
the edge view's node-sourced iteration, and ``MultiAdjacencyView.__getitem__``
gating membership on the NODE view so ``adj['a']`` raised for a node with a real
adjacency row.

Every expectation is taken from live networkx on the same input.
"""

from __future__ import annotations

import copy
import pickle

import networkx as nx
import pytest

import franken_networkx as fnx

_CLASS_PAIRS = [
    pytest.param(nx.Graph, fnx.Graph, id="Graph"),
    pytest.param(nx.DiGraph, fnx.DiGraph, id="DiGraph"),
    pytest.param(nx.MultiGraph, fnx.MultiGraph, id="MultiGraph"),
    pytest.param(nx.MultiDiGraph, fnx.MultiDiGraph, id="MultiDiGraph"),
]


def _build(cls):
    graph = cls()
    graph.add_edge("a", "b")
    graph.add_node("native")
    graph._node = {"private": {"tag": 1}}
    return graph


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
def test_edges_match_networkx_under_an_assigned_node_store(nx_cls, fnx_cls):
    expected = sorted(map(str, _build(nx_cls).edges()))
    actual = sorted(map(str, _build(fnx_cls).edges()))
    assert actual == expected


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
def test_edges_with_data_match_networkx_under_an_assigned_node_store(nx_cls, fnx_cls):
    expected = list(_build(nx_cls).edges(data=True))
    actual = list(_build(fnx_cls).edges(data=True))
    assert len(actual) == len(expected)
    assert sorted((u, v) for u, v, _ in actual) == sorted(
        (u, v) for u, v, _ in expected
    )


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
def test_node_view_still_reports_the_assigned_mapping(nx_cls, fnx_cls):
    """The node half must NOT change — only the edge half was wrong."""
    assert list(_build(fnx_cls)) == list(_build(nx_cls)) == ["private"]
    assert len(_build(fnx_cls)) == len(_build(nx_cls)) == 1


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
def test_adjacency_lookup_of_a_real_row_does_not_raise(nx_cls, fnx_cls):
    """The multigraph half: `adj['a']` must work for a node with a real row.

    `MultiAdjacencyView.__getitem__` gated on node-view membership, so it raised
    for 'a' — which has an adjacency row — merely because 'a' was absent from
    the assigned mapping. That turned `edges()` silently empty once the outer
    KeyError was guarded, which is worse than the crash.
    """
    fnx_graph = _build(fnx_cls)
    nx_graph = _build(nx_cls)

    assert sorted(fnx_graph.adj) == sorted(nx_graph.adj)
    assert sorted(fnx_graph.adj["a"]) == sorted(nx_graph.adj["a"])


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
def test_adjacency_lookup_of_an_absent_node_still_raises(nx_cls, fnx_cls):
    """Loosening the gate must not stop `G.adj[missing]` raising."""
    for graph in (_build(nx_cls), _build(fnx_cls)):
        with pytest.raises(KeyError):
            graph.adj["definitely-not-a-node"]


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
def test_ordinary_graphs_are_untouched(nx_cls, fnx_cls):
    """No override: edge content and ORDER must match nx exactly.

    The fix changed which mapping the edge view iterates, so the thing most at
    risk is edge order on a normal graph. Asserted as an ordered sequence, not
    a set.
    """
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (0, 2)]
    nx_graph, fnx_graph = nx_cls(), fnx_cls()
    nx_graph.add_edges_from(edges)
    fnx_graph.add_edges_from(edges)

    assert list(fnx_graph.edges()) == list(nx_graph.edges())
    assert list(fnx_graph.nodes()) == list(nx_graph.nodes())
    assert [sorted(map(str, e)) for e in fnx_graph.edges(data=True)] == [
        sorted(map(str, e)) for e in nx_graph.edges(data=True)
    ]


_NBUNCH_SHAPES = [
    pytest.param("a", id="scalar-with-row"),
    pytest.param("private", id="scalar-without-row"),
    pytest.param("ghost", id="scalar-unknown"),
    pytest.param(["a", "private"], id="list-mixed"),
    pytest.param(["a", "b"], id="list-both-with-rows"),
]


@pytest.mark.parametrize("nx_cls, fnx_cls", _CLASS_PAIRS)
@pytest.mark.parametrize("nbunch", _NBUNCH_SHAPES)
def test_edges_nbunch_matches_networkx(nx_cls, fnx_cls, nbunch):
    """br-r37-c1-wzypa: the explicit-nbunch path, including its ASYMMETRY.

    This test previously asserted only that the path "still runs", as a
    placeholder while the divergence was tracked separately. That bead is fixed,
    so it now asserts real parity rather than a contract that has moved.

    networkx's nbunch handling is deliberately asymmetric and all of it is
    pinned here — a scalar is matched against the NODE view and returned
    unfiltered (so a node with no adjacency row RAISES), while an iterable is
    filtered against the ADJACENCY (so the same node is silently skipped):

        edges('a')             -> [('a','b')]
        edges('private')       -> KeyError
        edges('ghost')         -> []            (nx iterates the string)
        edges(['a','private']) -> [('a','b')]
    """

    def run(cls):
        graph = _build(cls)
        try:
            return sorted(map(str, graph.edges(nbunch)))
        except Exception as exc:  # noqa: BLE001 - the exception TYPE is the contract
            return type(exc).__name__

    assert run(fnx_cls) == run(nx_cls)


_REPORTS = [
    pytest.param("Graph", "edges", id="Graph-edges"),
    pytest.param("MultiGraph", "edges", id="MultiGraph-edges"),
    *[
        pytest.param(kind, direction, id=f"{kind}-{direction}")
        for kind in ("DiGraph", "MultiDiGraph")
        for direction in ("edges", "in_edges", "out_edges")
    ],
]


def _assign_edge_rows(graph, u, v, weight):
    """Assign real adjacency dictionaries, retaining their shared edge data."""
    graph.add_nodes_from(range(4))
    attrs = {"weight": weight}
    value = {0: attrs} if graph.is_multigraph() else attrs
    rows = {node: {} for node in range(4)}
    rows[u][v] = value
    if graph.is_directed():
        predecessors = {node: {} for node in range(4)}
        predecessors[v][u] = value
        graph._succ = rows
        graph._pred = predecessors
    else:
        rows[v][u] = value
        graph._adj = rows
        predecessors = rows
    return rows, predecessors, attrs


def _report_observation(report, multi):
    """Compare the report's Mapping, Set, and projected-data contracts."""
    probes = {(u, v, 0) if multi else (u, v) for u, v in (
        (0, 1), (1, 2), (2, 3), (3, 2), (0, 3),
    )}
    kwargs = {"keys": True} if multi else {}
    rows = list(report)
    return (
        rows,
        len(report),
        [dict(report[edge]) for edge in rows],
        {edge: edge in report for edge in probes},
        report & probes,
        probes & report,
        report - probes,
        probes - report,
        report ^ probes,
        probes ^ report,
        list(report(data="weight", default=-1, **kwargs)),
        list(report(data=True, **kwargs)),
        list(report(nbunch=(n for n in range(4)), data="weight", **kwargs)),
    )


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
def test_directional_reports_use_their_own_assigned_rows(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        successors, _, _ = _assign_edge_rows(graph, 0, 1, 10)
        multi = graph.is_multigraph()
        extra = {"weight": 20}
        successors[1][2] = {0: extra} if multi else extra
        incoming = {"weight": 30}
        # The two stores deliberately disagree. InEdgeView is a reader of
        # _pred, even when public edge predicates report only the successors.
        graph._pred = {
            0: {}, 1: {}, 2: {},
            3: {2: {0: incoming} if multi else incoming},
        }
        outcomes.append(_report_observation(getattr(graph, direction), multi))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind,direction", _REPORTS)
def test_held_assigned_reports_keep_their_mapping_and_remain_live(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        old_rows, old_predecessors, old_attrs = _assign_edge_rows(graph, 0, 1, 10)
        multi = graph.is_multigraph()
        directed = graph.is_directed()
        report = getattr(graph, direction)
        kwargs = {"keys": True} if multi else {}
        projection = report(data="weight", **kwargs)

        _assign_edge_rows(graph, 2, 3, 20)
        before = _report_observation(report, multi)
        fresh = _report_observation(getattr(graph, direction), multi)

        # A held report keeps the old table but observes changes inside it.
        old_attrs["weight"] = 11
        added = {"weight": 12}
        value = {0: added} if multi else added
        old_rows[0][3] = value
        if directed:
            old_predecessors[3][0] = value
        else:
            old_rows[3][0] = value
        outcomes.append((
            before, fresh, _report_observation(report, multi), list(projection),
            _report_observation(getattr(graph, direction), multi),
        ))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
def test_held_native_directional_report_survives_assigned_rows(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        graph.add_nodes_from(range(4))
        graph.add_edge(0, 1, weight=10)
        multi = graph.is_multigraph()
        report = getattr(graph, direction)
        kwargs = {"keys": True} if multi else {}
        projection = report(data="weight", **kwargs)
        _assign_edge_rows(graph, 2, 3, 20)
        outcomes.append((
            _report_observation(report, multi), list(projection),
            _report_observation(getattr(graph, direction), multi),
        ))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind,direction", _REPORTS)
def test_bound_reports_do_not_consult_replaced_public_providers(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        _assign_edge_rows(graph, 0, 1, 10)
        multi = graph.is_multigraph()
        report = getattr(graph, direction)

        def unexpected_query(*args, **kwargs):
            raise AssertionError("bound edge report consulted a graph predicate")

        graph.adj = {}
        graph.edges = {}
        graph.has_edge = unexpected_query
        graph.is_directed = unexpected_query
        graph.is_multigraph = unexpected_query
        # No nbunch: its construction intentionally asks the current graph
        # to resolve the selected nodes, unlike the bound row reader itself.
        probes = {(0, 1, 0) if multi else (0, 1), (9, 8, 0) if multi else (9, 8)}
        kwargs = {"keys": True} if multi else {}
        projection = report(data="weight", **kwargs)
        rows = list(report)
        outcomes.append((
            rows, len(report), [dict(report[edge]) for edge in rows],
            report & probes, probes & report, list(projection),
            [edge in projection for edge in projection],
        ))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
def test_native_directional_reports_ignore_replaced_public_counts(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        graph.add_edge(0, 1, weight=10)
        multi = graph.is_multigraph()
        report = getattr(graph, direction)

        def unexpected_query(*args, **kwargs):
            raise AssertionError("bound edge report consulted a public count or predicate")

        graph.edges = {}
        graph.number_of_edges = unexpected_query
        graph.has_edge = unexpected_query
        graph.is_directed = unexpected_query
        graph.is_multigraph = unexpected_query
        kwargs = {"keys": True} if multi else {}
        projection = report(data="weight", **kwargs)
        rows = list(report)
        outcomes.append((
            rows, len(report), [dict(report[edge]) for edge in rows],
            [edge in report for edge in rows], list(projection),
            [edge in projection for edge in projection],
        ))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
def test_native_directional_boolean_projections_keep_bulk_producer(graph_kind, direction):
    graph = getattr(fnx, graph_kind)()
    oracle = getattr(nx, graph_kind)()
    for owner in (graph, oracle):
        owner.add_edge(0, 1, weight=10)
    report = getattr(graph, direction)
    original = report._method
    calls = []

    def trace(*args, **kwargs):
        calls.append(kwargs)
        return original(*args, **kwargs)

    report._method = trace
    for data in (True, False) if graph.is_multigraph() else (True,):
        projection = report(data=data)
        expected = getattr(oracle, direction)(data=data)
        before = len(calls)
        assert [edge for edge in projection] == [edge for edge in expected]
        assert len(calls) == before + 1
        for owner in (graph, oracle):
            owner.add_edge(2, 3, weight=20)
        assert [edge for edge in projection] == [edge for edge in expected]
        assert len(calls) == before + 2


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
@pytest.mark.parametrize("replacement", ["private", "instance", "class"])
def test_native_directional_projection_detaches_from_replaced_providers(
    graph_kind, direction, replacement, monkeypatch
):
    graph = getattr(fnx, graph_kind)()
    oracle = getattr(nx, graph_kind)()
    for owner in (graph, oracle):
        owner.add_nodes_from(range(4))
        owner.add_edge(0, 1, weight=10)
    report = getattr(graph, direction)
    expected_report = getattr(oracle, direction)
    projection = report(data=True)
    expected = expected_report(data=True)

    def unexpected_query(*args, **kwargs):
        raise AssertionError("detached report called a replaced producer or predicate")

    # This probe is only a route sentinel: all returned rows must come from
    # the actual captured graph storage, compared with an independent oracle.
    report._method = unexpected_query
    if replacement == "private":
        for owner in (graph, oracle):
            _assign_edge_rows(owner, 2, 3, 20)
    elif replacement == "instance":
        monkeypatch.setattr(graph, "is_multigraph", unexpected_query)
    else:
        monkeypatch.setattr(type(graph), "is_multigraph", unexpected_query)
    assert list(report) == list(expected_report)
    assert list(projection) == list(expected)
    assert all(edge in projection for edge in projection)


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("provider", ["edges", "is_multigraph"])
def test_directional_reports_ignore_preexisting_custom_providers(
    graph_kind, provider, monkeypatch
):
    for scope in ("instance", "class"):
        graph = getattr(fnx, graph_kind)()
        oracle = getattr(nx, graph_kind)()
        for owner in (graph, oracle):
            owner.add_edge(0, 1, weight=10)

        def unexpected_query(*args, **kwargs):
            raise AssertionError("edge report called a preexisting public provider")

        with monkeypatch.context() as patch:
            if provider == "edges":
                if scope == "instance":
                    patch.setattr(graph, provider, {})
                else:
                    patch.setattr(type(graph), provider, property(unexpected_query))
            else:
                patch.setattr(graph if scope == "instance" else type(graph),
                              provider, unexpected_query)
            for direction in ("in_edges", "out_edges"):
                report = getattr(graph, direction)
                expected = getattr(oracle, direction)
                assert list(report) == list(expected)
                assert [dict(report[edge]) for edge in report] == [
                    dict(expected[edge]) for edge in expected
                ]
                assert list(report(data=True)) == list(expected(data=True))
                assert list(report(data="weight")) == list(expected(data="weight"))


@pytest.mark.parametrize("graph_kind,direction", _REPORTS)
def test_assigned_report_iterator_observes_row_size_changes(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        rows, predecessors, _ = _assign_edge_rows(graph, 0, 1, 10)
        iterator = iter(getattr(graph, direction))
        first = next(iterator)
        attrs = {"weight": 11}
        value = {0: attrs} if graph.is_multigraph() else attrs
        if direction == "in_edges":
            predecessors[1][2] = value
        else:
            rows[0][2] = value
        try:
            remainder = list(iterator)
        except RuntimeError as exc:
            remainder = (type(exc).__name__, exc.args)
        outcomes.append((first, remainder))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["in_edges", "out_edges"])
def test_directional_report_lookup_errors_match_networkx(graph_kind, direction):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        _assign_edge_rows(graph, 0, 1, 10)
        report = getattr(graph, direction)
        key = (2, 3, 0) if graph.is_multigraph() else (2, 3)
        errors = []
        for probe in (key, slice(1, 4, 2)):
            try:
                report[probe]
            except Exception as exc:  # noqa: BLE001 - compare exception contract
                errors.append((type(exc).__name__, exc.args))
        outcomes.append(errors)
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("graph_kind,direction", _REPORTS)
@pytest.mark.parametrize("operation", ["deepcopy", "pickle"])
def test_copy_of_held_report_preserves_captured_rows_and_aliases(
    graph_kind, direction, operation
):
    outcomes = []
    for module in (nx, fnx):
        graph = getattr(module, graph_kind)()
        old_rows, old_predecessors, old_attrs = _assign_edge_rows(graph, 0, 1, 10)
        multi = graph.is_multigraph()
        report = getattr(graph, direction)
        _assign_edge_rows(graph, 2, 3, 20)
        bundle = (report, graph, old_rows, old_predecessors, old_attrs)
        if operation == "deepcopy":
            held, owner, rows, predecessors, attrs = copy.deepcopy(bundle)
        else:
            held, owner, rows, predecessors, attrs = pickle.loads(
                pickle.dumps(bundle, protocol=pickle.HIGHEST_PROTOCOL)
            )
        key = (0, 1, 0) if multi else (0, 1)
        assert held._graph is owner
        assert held[key] is attrs
        assert (rows[0][1][0] if multi else rows[0][1]) is attrs
        if owner.is_directed():
            assert (predecessors[1][0][0] if multi else predecessors[1][0]) is attrs
        attrs["weight"] = 99
        assert old_attrs["weight"] == 10
        outcomes.append((
            _report_observation(held, multi),
            _report_observation(getattr(owner, direction), multi),
        ))
    assert outcomes[1] == outcomes[0]
