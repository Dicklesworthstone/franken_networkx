"""Differential lock for br-r37-c1-vfc2t — degree views are LIVE.

networkx's degree views reflect mutations made after the view is bound. fnx's
built their answers at construction and never refreshed, so a held view
reported pre-mutation degrees — and a degree is a number, so a stale one is
indistinguishable from a correct one::

    g.add_edges_from([(0,1),(1,2),(2,3)])
    v = g.degree([0, 1])
    g.add_edge(0, 3)

    list(v)   networkx -> [(0,2), (1,2)]
    list(v)   fnx      -> [(0,1), (1,2)]

Two shapes were affected and both are covered here: the nbunch-restricted views
(``degree(nbunch)``, ``out_degree(nbunch)``) and the unrestricted WEIGHTED one,
whose per-node values come from a native accumulator. The unweighted
unrestricted ``G.degree`` was live all along and is asserted alongside as the
control.

The two differ in what "live" means for the node SET, and the distinction is
asserted:

* an unrestricted view spans whatever the graph holds NOW, so nodes added after
  it was bound appear in it;
* an nbunch-restricted view keeps the node set it resolved at construction,
  because that is what networkx does with an nbunch (br-r37-c1-2pia7) — only
  the degrees go live.

A restricted view whose frozen nodes have since been REMOVED raises KeyError on
iteration, because networkx indexes the adjacency per frozen node — that is
br-r37-c1-pejo5, now fixed, and ``clear`` is covered below. Note the asymmetry
it turned on: ``len()`` does NOT raise, because networkx's ``__len__`` answers
``len(self._nodes)`` without touching the adjacency at all. Both halves are
asserted, since a check placed in ``__len__`` passes the iteration test while
breaking the length one.
"""

from __future__ import annotations

import networkx as nx
import pytest

import franken_networkx as fnx

CLASSES = ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"]
DIRECTED = ["DiGraph", "MultiDiGraph"]

RESTRICTED = {
    "degree(nbunch)": lambda g: g.degree([0, 1]),
    "degree(nbunch,weight)": lambda g: g.degree([0, 1], weight="w"),
}
DIRECTED_RESTRICTED = {
    "in_degree(nbunch)": lambda g: g.in_degree([0, 1]),
    "out_degree(nbunch)": lambda g: g.out_degree([0, 1]),
    "out_degree(nbunch,weight)": lambda g: g.out_degree([0, 1], weight="w"),
}
UNRESTRICTED = {
    "degree": lambda g: g.degree,
    "degree(weight)": lambda g: g.degree(weight="w"),
}
DIRECTED_UNRESTRICTED = {
    "in_degree": lambda g: g.in_degree,
    "out_degree": lambda g: g.out_degree,
}

MUTATIONS = {
    "clear": lambda g: g.clear(),
    "add_edge_existing_nodes": lambda g: g.add_edge(0, 3),
    "add_edge_new_nodes": lambda g: g.add_edge(8, 9),
    "remove_edge": lambda g: g.remove_edge(0, 1),
    "add_node": lambda g: g.add_node(9),
    "remove_node": lambda g: g.remove_node(3),
    "swap_edge": lambda g: (g.remove_edge(0, 1), g.add_edge(0, 1)),
}


def _build(lib, cls_name):
    graph = getattr(lib, cls_name)()
    graph.add_edges_from([(0, 1), (1, 2), (2, 3)])
    if graph.is_multigraph():
        graph[0][1][0]["w"] = 9
    else:
        graph[0][1]["w"] = 9
    return graph


def _forms(cls_name, restricted):
    if restricted:
        forms = dict(RESTRICTED)
        if cls_name in DIRECTED:
            forms.update(DIRECTED_RESTRICTED)
    else:
        forms = dict(UNRESTRICTED)
        if cls_name in DIRECTED:
            forms.update(DIRECTED_UNRESTRICTED)
    return forms


def _read(view):
    """Contents, length and dict — never the length alone.

    Returns the exception signature instead of raising, because after a
    ``clear()`` a restricted view is SUPPOSED to raise on iteration
    (br-r37-c1-pejo5) while still answering ``len()`` — so the comparison has
    to cover both outcomes rather than blow up on the first.
    """
    try:
        contents = sorted(map(str, view))
    except Exception as exc:  # noqa: BLE001
        contents = (type(exc).__name__, exc.args)
    try:
        length = len(view)
    except Exception as exc:  # noqa: BLE001
        length = (type(exc).__name__, exc.args)
    try:
        mapping = sorted(dict(view).items(), key=str)
    except Exception as exc:  # noqa: BLE001
        mapping = (type(exc).__name__, exc.args)
    return contents, length, mapping


@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("restricted", [True, False], ids=["restricted", "unrestricted"])
@pytest.mark.parametrize("mutation", list(MUTATIONS), ids=list(MUTATIONS))
def test_degree_views_reflect_mutations_like_networkx(cls_name, restricted, mutation):
    mutate = MUTATIONS[mutation]
    for name, form in _forms(cls_name, restricted).items():
        readings = []
        for lib in (nx, fnx):
            graph = _build(lib, cls_name)
            view = form(graph)
            mutate(graph)
            readings.append(_read(view))
        assert readings[1] == readings[0], f"{cls_name} {name} after {mutation}"


@pytest.mark.parametrize("cls_name", CLASSES)
def test_the_reported_case(cls_name):
    """The headline: a held restricted view reported a pre-mutation degree."""
    outcomes = []
    for lib in (nx, fnx):
        graph = _build(lib, cls_name)
        view = graph.degree([0, 1])
        graph.add_edge(0, 3)
        outcomes.append(sorted(view))
    assert outcomes[1] == outcomes[0]
    assert dict(outcomes[1])[0] == 2


@pytest.mark.parametrize("cls_name", CLASSES)
@pytest.mark.parametrize("restricted", [False, True], ids=["whole", "nbunch"])
@pytest.mark.parametrize("weighted", [False, True], ids=["plain", "weighted"])
def test_degree_iterator_defers_snapshot_until_first_next(cls_name, restricted, weighted):
    """`iter(view)` itself must not freeze degree values.

    This is deliberately broader than the original restricted/unweighted repro:
    a fix that only defers Graph's raw iterator misses multigraph native paths;
    a fix that only changes whole views misses `_FilteredDegreeView`; and a fix
    that only changes counts misses the weighted native accumulator.  In every
    case NetworkX sees the edge added *after* `iter()` but before `next()`.
    """
    outcomes = []
    for lib in (nx, fnx):
        graph = _build(lib, cls_name)
        if restricted:
            view = graph.degree([0, 1, 2, 3], weight="w" if weighted else None)
        else:
            view = graph.degree(weight="w") if weighted else graph.degree
        iterator = iter(view)
        graph.add_edge(0, 3, w=7)
        outcomes.append(list(iterator))

    assert outcomes[1] == outcomes[0]
    assert dict(outcomes[1])[0] == (16 if weighted else 2)


@pytest.mark.parametrize("cls_name", CLASSES)
def test_unrestricted_views_pick_up_new_nodes(cls_name):
    """An unrestricted view spans the graph's CURRENT nodes."""
    for name, form in _forms(cls_name, restricted=False).items():
        outcomes = []
        for lib in (nx, fnx):
            graph = _build(lib, cls_name)
            view = form(graph)
            graph.add_node(42)
            outcomes.append((sorted(map(str, view)), len(view)))
        assert outcomes[1] == outcomes[0], name
        assert "('42', 0)" in str(outcomes[1][0]) or "(42, 0)" in str(outcomes[1][0]), name


@pytest.mark.parametrize("cls_name", CLASSES)
def test_restricted_views_keep_their_frozen_node_set(cls_name):
    """br-r37-c1-2pia7: the nbunch is resolved once; only degrees go live.

    A node added after the view was bound must NOT join it, even though the
    degrees of the nodes already in it do update.
    """
    for name, form in _forms(cls_name, restricted=True).items():
        outcomes = []
        for lib in (nx, fnx):
            graph = _build(lib, cls_name)
            view = form(graph)
            graph.add_edge(0, 42)
            outcomes.append(sorted(map(str, view)))
        assert outcomes[1] == outcomes[0], name
        assert not any("42" in entry for entry in outcomes[1]), name


@pytest.mark.parametrize("cls_name", CLASSES)
def test_repeated_reads_are_stable(cls_name):
    """Refreshing must be idempotent, not accumulate or drift."""
    for restricted in (True, False):
        for name, form in _forms(cls_name, restricted).items():
            graph = _build(fnx, cls_name)
            view = form(graph)
            baseline = _read(view)
            for _ in range(3):
                assert _read(view) == baseline, name
            graph.add_edge(0, 3)
            moved = _read(view)
            for _ in range(3):
                assert _read(view) == moved, name


def test_digraph_directional_degree_arrays_refresh_at_every_native_generation():
    """The cached PyO3 arrays must never survive an edge or node generation."""
    graph_nx, graph_fx = _build(nx, "DiGraph"), _build(fnx, "DiGraph")
    for mutation in (
        lambda graph: graph.add_edge(0, 3),
        lambda graph: graph.remove_edge(0, 3),
        lambda graph: graph.add_edge(8, 9),
        lambda graph: graph.remove_node(9),
    ):
        for graph in (graph_nx, graph_fx):
            mutation(graph)
        assert list(graph_fx.in_degree) == list(graph_nx.in_degree)
        assert list(graph_fx.out_degree) == list(graph_nx.out_degree)


@pytest.mark.parametrize("cls_name", CLASSES)
def test_indexing_and_class_name_survive_a_mutation(cls_name):
    """The other contracts on these views must not regress while going live."""
    for restricted in (True, False):
        for name, form in _forms(cls_name, restricted).items():
            gnx, gfx = _build(nx, cls_name), _build(fnx, cls_name)
            view_nx, view_fx = form(gnx), form(gfx)
            assert type(view_fx).__name__ == type(view_nx).__name__, name
            for graph in (gnx, gfx):
                graph.add_edge(0, 3)
            for node in (0, 1, 2):
                assert view_fx[node] == view_nx[node], (name, node)
            assert type(view_fx).__name__ == type(view_nx).__name__, name


@pytest.mark.parametrize("cls_name", CLASSES)
def test_removing_a_frozen_node_raises_on_iteration_but_not_on_len(cls_name):
    """br-r37-c1-pejo5, including the asymmetry that makes it easy to get wrong.

    networkx's degree view indexes the adjacency for each frozen nbunch node
    when it iterates, so a removed one raises; its ``__len__`` answers from the
    frozen node list and never touches the adjacency, so it does NOT raise.
    """
    for name, form in _forms(cls_name, restricted=True).items():
        outcomes = []
        for lib in (nx, fnx):
            graph = _build(lib, cls_name)
            view = form(graph)
            graph.remove_node(0)
            try:
                outcomes.append(("iter", sorted(map(str, view))))
            except Exception as exc:  # noqa: BLE001
                outcomes.append(("iter", type(exc).__name__, exc.args))
            try:
                outcomes.append(("len", len(view)))
            except Exception as exc:  # noqa: BLE001
                outcomes.append(("len", type(exc).__name__, exc.args))
        assert outcomes[2:] == outcomes[:2], name
        assert outcomes[0][1] == "KeyError", (name, outcomes[0])
        assert outcomes[1][0] == "len" and not isinstance(outcomes[1][1], str), name


@pytest.mark.parametrize("cls_name", CLASSES)
def test_a_never_existing_nbunch_node_does_not_raise(cls_name):
    """The boundary: it was dropped at resolution, so it is not frozen IN."""
    outcomes = []
    for lib in (nx, fnx):
        graph = _build(lib, cls_name)
        view = graph.degree([0, "ghost"])
        graph.add_edge(5, 6)
        outcomes.append(sorted(map(str, view)))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("cls_name", CLASSES)
def test_removing_a_node_outside_the_nbunch_does_not_raise(cls_name):
    outcomes = []
    for lib in (nx, fnx):
        graph = _build(lib, cls_name)
        view = graph.degree([0, 1])
        graph.remove_node(3)
        outcomes.append(sorted(map(str, view)))
    assert outcomes[1] == outcomes[0]


UNWEIGHTED_VIEWS = [
    (cls_name, accessor)
    for cls_name in CLASSES
    for accessor in (
        ("degree", "in_degree", "out_degree") if cls_name in DIRECTED else ("degree",)
    )
]


def _unweighted_view(graph, accessor, form):
    view = getattr(graph, accessor)
    if form == "called":
        return view()
    if form == "subset":
        return view([0, 1, 2, 1, 3])
    return view


def _remaining_degree_events(iterator):
    values = []
    while True:
        try:
            values.append(next(iterator))
        except Exception as error:  # noqa: BLE001 - compare the complete iterator contract
            outcome = values, (type(error).__name__, error.args)
            break
    # A degree view returns a generator, which closes after any escaping
    # exception. A native guard must not keep raising or resume old pairs.
    with pytest.raises(StopIteration):
        next(iterator)
    return outcome


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("subset", [False, True])
@pytest.mark.parametrize("weight", [None, "w"])
@pytest.mark.parametrize("action", ["loop", "raise", "resize"])
def test_degree_iterator_hash_callbacks_read_each_row_live(
    cls_name, accessor, subset, weight, action
):
    def run(lib):
        graph = getattr(lib, cls_name)()
        armed = fired = False

        class Node(int):
            def __hash__(self):
                nonlocal fired
                if armed and not fired:
                    fired = True
                    if action == "raise":
                        raise LookupError("reading degree row")
                    if action == "resize":
                        graph.add_node(99)
                    else:
                        graph.add_edge(0, 0, w=7)
                return int.__hash__(self)

        labels = list(map(Node, range(4)))
        # A frozen nbunch can supply callback-bearing aliases even when the
        # graph itself uses only exact integers. Keep duplicate positions.
        nodes = list(range(4)) if subset else labels
        graph.add_edges_from(zip(nodes, nodes[1:] + nodes[:1]))
        if graph.is_multigraph():
            graph.add_edge(nodes[0], nodes[1], w=3)
        selected = [labels[0], labels[2], labels[0]] if subset else None
        view = getattr(graph, accessor)(selected, weight=weight)
        list(view)  # Warm the view before arming the label.
        iterator = iter(view)
        armed = True
        events = _remaining_degree_events(iterator)
        armed = False
        return events, fired, list(graph), list(graph.edges())

    expected = run(nx)
    assert expected[1]
    assert run(fnx) == expected


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("subset", [False, True])
@pytest.mark.parametrize("mutation", ["held_weight", "add_edge", "swap_edge", "remove_node"])
def test_weighted_degree_iterator_observes_edits(
    cls_name, accessor, subset, mutation
):
    def run(lib):
        graph = _build(lib, cls_name)
        edge = graph[1][2][0] if graph.is_multigraph() else graph[1][2]
        selected = [0, 1, 2, 1, 3] if subset else None
        view = getattr(graph, accessor)(selected, weight="w")
        iterator = iter(view)
        if mutation == "held_weight":
            # Updating a held dictionary does not advance edges_seq. A
            # retained view must notice the edit when iteration starts.
            edge["w"] = 7
            return list(iterator), list(view)
        first = next(iterator)
        if mutation == "add_edge":
            graph.add_edge(1, 3, w=7)
        elif mutation == "swap_edge":
            graph.remove_edge(1, 2)
            graph.add_edge(1, 3, w=7)
        else:
            graph.remove_node(2)
        return first, _remaining_degree_events(iterator)

    assert run(fnx) == run(nx)


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("subset", [False, True])
@pytest.mark.parametrize("exposure", ["held", "after_first_yield"])
@pytest.mark.parametrize("mutation", [
    "setitem", "base_setitem", "base_update", "delete_weight", "invalid_weight",
])
def test_weighted_degree_iterator_reads_attributes_between_yields(
    cls_name, accessor, subset, exposure, mutation
):
    def run(lib):
        graph = getattr(lib, cls_name)()
        graph.add_edges_from([
            (0, 1, {"w": 2}), (1, 2, {"w": 3}),
            (2, 2, {"w": 5}), (2, 3, {"w": 7}),
        ])
        if graph.is_multigraph():
            graph.add_edge(2, 2, w=11)

        def loop_attributes():
            return graph[2][2][0] if graph.is_multigraph() else graph[2][2]

        attrs = loop_attributes() if exposure == "held" else None
        selected = [0, 2, 1, 2, 3] if subset else None
        view = getattr(graph, accessor)(selected, weight="w")
        iterator = iter(view)
        first = next(iterator)
        if attrs is None:
            attrs = loop_attributes()
        if mutation == "setitem":
            attrs["w"] = 19
        elif mutation == "base_setitem":
            dict.__setitem__(attrs, "w", 19)
        elif mutation == "base_update":
            dict.update(attrs, {"w": 19})
        elif mutation == "delete_weight":
            dict.pop(attrs, "w")
        else:
            dict.__setitem__(attrs, "w", "invalid")
        return first, _remaining_degree_events(iterator)

    assert run(fnx) == run(nx)


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("subset", [False, True])
def test_weighted_degree_live_rows_do_not_rescan_all_edge_attributes(
    monkeypatch, cls_name, accessor, subset
):
    def no_global_scan(*args):
        pytest.fail("degree iteration must not scan every escaped edge dictionary")

    monkeypatch.setattr(fnx, "_edge_attr_freshness_token", no_global_scan)
    selected = [0, 2, 1, 2, 3] if subset else None
    expected = getattr(_build(nx, cls_name), accessor)(selected, weight="w")
    actual = getattr(_build(fnx, cls_name), accessor)(selected, weight="w")
    assert list(actual) == list(expected)


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("subset", [False, True])
def test_weighted_degree_keeps_native_snapshot_until_an_attribute_dict_escapes(
    monkeypatch, cls_name, accessor, subset
):
    proof = getattr(fnx._fnx, "_degree_attr_snapshot_token", None)
    if proof is None:
        pytest.skip("requires the current native degree snapshot proof")

    graph = getattr(fnx, cls_name)()
    reference = getattr(nx, cls_name)()
    for current in (graph, reference):
        # New exact-scalar edges need no Python attribute dictionaries.
        for u, v, value in ((0, 1, 2), (1, 2, 3), (2, 2, 5), (2, 3, 7)):
            current.add_edge(u, v, w=value)
    token = proof(graph)
    assert token is not None
    selected = [0, 2, 1, 2, 3] if subset else None
    view = getattr(graph, accessor)(selected, weight="w")
    expected = getattr(reference, accessor)(selected, weight="w")
    live_reads = []
    original = fnx._degree_view_live_pairs

    def live_rows(current, nodes):
        live_reads.append(current._graph)
        return original(current, nodes)

    monkeypatch.setattr(fnx, "_degree_view_live_pairs", live_rows)
    assert list(view) == list(expected)
    assert live_reads == []
    assert proof(graph) == token

    actual_iterator, expected_iterator = iter(view), iter(expected)
    assert next(actual_iterator) == next(expected_iterator)
    for current in (graph, reference):
        attrs = current[2][2][0] if current.is_multigraph() else current[2][2]
        dict.update(attrs, {"w": 19})
    assert proof(graph) is None
    assert list(actual_iterator) == list(expected_iterator)
    assert live_reads == [graph]


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("form", ("property", "called", "subset"))
@pytest.mark.parametrize("before_first", (False, True), ids=("suspended", "before_first"))
@pytest.mark.parametrize("mutation", (
    "add_edge", "replace_edge", "replace_future_node", "replace_yielded_node",
    "add_node", "remove_future_node",
))
def test_unweighted_degree_iterator_keeps_each_remaining_value_live(
    cls_name, accessor, form, before_first, mutation
):
    def run(lib):
        graph = _build(lib, cls_name)
        iterator = iter(_unweighted_view(graph, accessor, form))
        prefix = [] if before_first else [next(iterator)]
        if mutation == "add_edge":
            graph.add_edge(1, 3)
        elif mutation == "replace_edge":
            graph.remove_edge(1, 2)
            graph.add_edge(1, 3)
        elif mutation == "replace_future_node":
            graph.remove_node(2)
            graph.add_edge(1, 4)
        elif mutation == "replace_yielded_node":
            graph.remove_node(0)
            graph.add_edge(1, 4)
        elif mutation == "add_node":
            graph.add_node(4)
        else:
            graph.remove_node(3)
        return prefix, _remaining_degree_events(iterator)

    assert run(fnx) == run(nx)


@pytest.mark.parametrize("cls_name,accessor", UNWEIGHTED_VIEWS)
@pytest.mark.parametrize("form", ("property", "called", "subset"))
def test_unweighted_degree_iterator_retains_bulk_values_until_mutation(
    monkeypatch, cls_name, accessor, form
):
    graph = _build(fnx, cls_name)
    view = _unweighted_view(graph, accessor, form)
    expected = list(_unweighted_view(_build(nx, cls_name), accessor, form))
    scalar_reads = []
    original = type(view).__getitem__

    def scalar(current, node):
        scalar_reads.append(node)
        return original(current, node)

    monkeypatch.setattr(type(view), "__getitem__", scalar)
    assert list(view) == expected
    assert scalar_reads == []
    if form != "subset":
        assert view() is view


@pytest.mark.parametrize("cls_name", CLASSES)
def test_unweighted_degree_iterator_captures_revision_before_native_pairs(
    monkeypatch, cls_name
):
    graph = _build(fnx, cls_name)
    view = graph.degree
    raw = view._raw if cls_name in ("Graph", "DiGraph") else view._raw_base_view
    original = type(raw).__iter__
    snapshots = []

    def snapshot_then_mutate(current):
        pairs = original(current)
        if current is raw:
            snapshots.append(True)
            graph.add_edge(1, 3)
        return pairs

    monkeypatch.setattr(type(raw), "__iter__", snapshot_then_mutate)
    expected = _build(nx, cls_name)
    expected.add_edge(1, 3)
    assert list(view) == list(expected.degree)
    assert snapshots == [True]
