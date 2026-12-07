"""NetworkX conformance for the graph-similarity algorithm family.

Existing ``test_graph_edit_distance_signature_parity.py`` covers
function-signature parity. Add a behavioral conformance harness that
asserts algorithm OUTPUT (edit distance, edit paths, simrank
scores) parity across small fixtures.

Covered functions:

- ``graph_edit_distance(G1, G2, ...)`` — exact simple/multigraph GED,
  or the best complete cost found before a requested timeout.
- ``optimal_edit_paths(G1, G2)`` — collects optimal paths and their cost.
- ``optimize_edit_paths`` and ``optimize_graph_edit_distance`` —
  incremental improving results with bounded prefix consumption.
- ``simrank_similarity(G, source=, target=, ...)`` — recursive
  similarity scores.

Exact edit search can be exponential. Most exhaustive fixtures are small;
larger fixtures exercise prefix work and the former eight-node boundary.
"""

from __future__ import annotations

from collections import Counter
import functools
import itertools
import math
import warnings

import pytest
import networkx as nx

import franken_networkx as fnx
import franken_networkx.backend as fnx_backend


def _equiv(a, b, tol=1e-9):
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return abs(a - b) < tol
    return a == b


# ---------------------------------------------------------------------------
# Small fixture pairs for bounded exhaustive comparisons
# ---------------------------------------------------------------------------


GED_FIXTURES = [
    ("identical_K2",
     lambda L: L.complete_graph(2),
     lambda L: L.complete_graph(2)),
    ("identical_K3",
     lambda L: L.complete_graph(3),
     lambda L: L.complete_graph(3)),
    ("identical_K4",
     lambda L: L.complete_graph(4),
     lambda L: L.complete_graph(4)),
    ("K2_vs_K3",
     lambda L: L.complete_graph(2),
     lambda L: L.complete_graph(3)),
    ("K3_vs_K4",
     lambda L: L.complete_graph(3),
     lambda L: L.complete_graph(4)),
    ("P_3_vs_C_3",
     lambda L: L.path_graph(3),
     lambda L: L.cycle_graph(3)),
    ("P_3_vs_S_2",
     lambda L: L.path_graph(3),
     lambda L: L.star_graph(2)),
    ("P_4_vs_C_4",
     lambda L: L.path_graph(4),
     lambda L: L.cycle_graph(4)),
    ("S_3_vs_P_3",
     lambda L: L.star_graph(3),
     lambda L: L.path_graph(3)),
    ("C_3_vs_S_3",
     lambda L: L.cycle_graph(3),
     lambda L: L.star_graph(3)),
    ("empty_vs_K_2",
     lambda L: L.empty_graph(2),
     lambda L: L.complete_graph(2)),
    ("singleton_vs_singleton",
     lambda L: L.empty_graph(1),
     lambda L: L.empty_graph(1)),
    ("singleton_vs_K_2",
     lambda L: L.empty_graph(1),
     lambda L: L.complete_graph(2)),
]


def _build_pair(builder_a, builder_b):
    return builder_a(fnx), builder_a(nx), builder_b(fnx), builder_b(nx)


# ---------------------------------------------------------------------------
# graph_edit_distance — exact value parity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,build_a,build_b", GED_FIXTURES,
                         ids=[fx[0] for fx in GED_FIXTURES])
def test_graph_edit_distance_matches_networkx(name, build_a, build_b):
    fg_a, ng_a, fg_b, ng_b = _build_pair(build_a, build_b)
    fr = fnx.graph_edit_distance(fg_a, fg_b)
    nr = nx.graph_edit_distance(ng_a, ng_b)
    assert _equiv(fr, nr), f"{name}: fnx={fr} nx={nr}"


def test_graph_edit_distance_edge_subst_cost_can_exceed_delete_insert_cost():
    fg_a = fnx.Graph()
    fg_b = fnx.Graph()
    ng_a = nx.Graph()
    ng_b = nx.Graph()
    for graph in (fg_a, ng_a):
        graph.add_edge(0, 1, kind="left")
    for graph in (fg_b, ng_b):
        graph.add_edge(0, 1, kind="right")

    def edge_subst_cost(left_attrs, right_attrs):
        return 0 if left_attrs.get("kind") == right_attrs.get("kind") else 5

    fr = fnx.graph_edit_distance(
        fg_a,
        fg_b,
        edge_subst_cost=edge_subst_cost,
    )
    nr = nx.graph_edit_distance(
        ng_a,
        ng_b,
        edge_subst_cost=edge_subst_cost,
    )
    assert _equiv(fr, nr)
    assert _equiv(fr, 2.0)

    paths, cost = fnx.optimal_edit_paths(fg_a, fg_b, edge_subst_cost=edge_subst_cost)
    assert cost == 2.0
    assert paths
    for _, edge_path in paths:
        # The reported cost must be realized by the returned operations.
        assert edge_path == [((0, 1), None), (None, (0, 1))]


@pytest.mark.parametrize("name,build_a,build_b", GED_FIXTURES,
                         ids=[fx[0] for fx in GED_FIXTURES])
def test_graph_edit_distance_is_symmetric(name, build_a, build_b):
    """``ged(G1, G2) == ged(G2, G1)`` (the metric is symmetric)."""
    fg_a, _, fg_b, _ = _build_pair(build_a, build_b)
    fwd = fnx.graph_edit_distance(fg_a, fg_b)
    rev = fnx.graph_edit_distance(fg_b, fg_a)
    assert _equiv(fwd, rev), f"{name}: fwd={fwd} rev={rev}"


@pytest.mark.parametrize("name,builder", [
    ("K_3", lambda L: L.complete_graph(3)),
    ("P_4", lambda L: L.path_graph(4)),
    ("C_3", lambda L: L.cycle_graph(3)),
])
def test_graph_edit_distance_self_is_zero(name, builder):
    """``ged(G, G) == 0`` for any G."""
    g_fnx = builder(fnx)
    assert fnx.graph_edit_distance(g_fnx, g_fnx) == 0.0


# ---------------------------------------------------------------------------
# Incremental search, time limits, and larger simple graphs
# ---------------------------------------------------------------------------


def test_graph_edit_distance_beyond_former_eight_node_limit():
    g_a = fnx.path_graph(5)
    g_b = fnx.cycle_graph(5)
    expected = nx.graph_edit_distance(nx.path_graph(5), nx.cycle_graph(5))
    assert fnx.graph_edit_distance(g_a, g_b) == expected == 1.0
    assert fnx.optimal_edit_paths(g_a, g_b)[1] == expected
    assert list(fnx.optimize_graph_edit_distance(g_a, g_b))[-1] == expected


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_unit_edit_distance_recognizes_a_bijection_without_edit_enumeration(monkeypatch, graph_type):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    size = 40
    left.add_nodes_from(range(size))
    right.add_nodes_from(reversed(range(size)))
    # Shift every index, reversing node insertion order. Include loops, isolates,
    # and repeated edge pairs whose multiplicity matters in the two multigraphs.
    for u, v in [(i, i + 1) for i in range(12)] + [(3, 3), (1, 2), (6, 7)]:
        left.add_edge(u, v)
        right.add_edge(u + 10, v + 10)

    def reject_edit_enumeration(*args):
        pytest.fail("an isomorphic pair reached the partial-edit assignment search")

    monkeypatch.setattr(fnx, "_graph_edit_assignment", reject_edit_enumeration)
    for bound in (None, 0, 1.5):
        assert fnx.graph_edit_distance(left, right, upper_bound=bound) == 0.0
    assert fnx.graph_edit_distance(left, right, upper_bound=-1) is None


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("callbacks", ["nodes", "edges", "both", "costs"])
@pytest.mark.parametrize("roots", [None, (18, 0), (0, 6)])
def test_attributed_edit_distance_proves_zero_without_edit_enumeration(
    graph_type, callbacks, roots
):
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    for node in range(24):
        left.add_node(node, color=node % 3)
        right.add_node(node, color=node % 3)
    edges = [(18 + i, 18 + (i + 1) % 6) for i in range(6)] + [(18, 18), (19, 20)]
    for index, (u, v) in enumerate(edges):
        left.add_edge(u, v, color=index % 3)
        right.add_edge((u + 6) % 24, (v + 6) % 24, color=index % 3)
    options = {}
    calls = []

    def match(a, b):
        calls.append((a, b))
        return a["color"] == b["color"]

    if callbacks in ("nodes", "both"):
        options["node_match"] = match
    if callbacks in ("edges", "both"):
        options["edge_match"] = match
    if callbacks == "costs":
        options["node_subst_cost"] = lambda a, b: float(not match(a, b))
        options["edge_subst_cost"] = lambda a, b: float(not match(a, b))
        options["node_del_cost"] = options["node_ins_cost"] = lambda a: 2.0
        options["edge_del_cost"] = options["edge_ins_cost"] = lambda a: 3.0

    # Bundle assignments belong to both the proof and the edit search. A
    # node-candidate enumeration belongs only to the latter.
    search_code = fnx._graph_edit_search_python.__code__
    import sys

    def reject_edit_search(frame, event, arg):
        if event == "call" and frame.f_code.co_name == "candidates":
            if frame.f_back is not None and frame.f_back.f_code is search_code:
                pytest.fail("a zero-cost attributed bijection reached edit enumeration")
        return reject_edit_search

    previous_trace = sys.gettrace()
    sys.settrace(reject_edit_search)
    try:
        assert fnx.graph_edit_distance(left, right, roots=roots, **options) == 0.0
    finally:
        sys.settrace(previous_trace)
    assert calls


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("change", ["node", "edge", "loop", "root"])
def test_attributed_edit_distance_keeps_positive_costs(graph_type, change):
    left = getattr(nx, graph_type)()
    left.add_nodes_from((node, {"color": node % 2}) for node in range(4))
    left.add_edges_from([(0, 1), (1, 2), (2, 0), (2, 3), (2, 2)])
    nx.set_edge_attributes(left, 1, "color")
    right = left.copy()
    options = {
        "node_match": lambda a, b: a["color"] == b["color"],
        "edge_match": lambda a, b: a["color"] == b["color"],
    }
    if change == "node":
        right.nodes[0]["color"] = 9
    elif change in ("edge", "loop"):
        edge = (2, 2) if change == "loop" else (1, 2)
        if right.is_multigraph():
            edge += (0,)
        right.edges[edge]["color"] = 9
    else:
        options["roots"] = (0, 1)
    expected = nx.graph_edit_distance(left, right, **options)
    assert expected > 0
    assert fnx.graph_edit_distance(left, right, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=0, **options) is None


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
def test_zero_edit_proof_resolves_parallel_edge_assignment(graph_type):
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    left.add_nodes_from(range(5))
    right.add_nodes_from(range(5))
    left.add_edge(0, 1, color="a")
    left.add_edge(0, 1, color="b")
    right.add_edge(0, 1, color="b")
    right.add_edge(0, 1, color="a")
    options = {"edge_match": lambda a, b: a["color"] == b["color"]}
    assert fnx.graph_edit_distance(left, right, **options) == nx.graph_edit_distance(
        left, right, **options
    ) == 0
    right.edges[0, 1, 1]["color"] = "b"
    assert fnx.graph_edit_distance(left, right, **options) == nx.graph_edit_distance(
        left, right, **options
    ) == 1


def test_attributed_edit_proof_bounds_unmatched_isolate_search(monkeypatch):
    size = 24
    left, right = nx.Graph(), nx.Graph()
    for graph in (left, right):
        graph.add_nodes_from((node, {"color": 0}) for node in range(size))
        graph.add_edges_from((18 + i, 18 + (i + 1) % 6) for i in range(6))
    left.nodes[17]["color"] = 1
    scope = fnx._graph_edit_search_python.__globals__
    proof = scope["_graph_edit_isomorphic_topology"]
    comparisons = 0

    def guarded_proof(*args, **kwargs):
        match = kwargs["nodes_match"]

        def guarded_match(source, target):
            nonlocal comparisons
            comparisons += 1
            # Include the identity check before the bounded search. An
            # exhaustive proof otherwise permutes 18 equivalent isolates
            # before discovering the unmatched color at the final isolate.
            if comparisons > size * size + size:
                pytest.fail("the attributed proof exceeded its candidate budget")
            return match(source, target)

        kwargs["nodes_match"] = guarded_match
        return proof(*args, **kwargs)

    monkeypatch.setitem(scope, "_graph_edit_isomorphic_topology", guarded_proof)
    # One substitution is necessary and sufficient. The exact edit search
    # can prove it quickly once the optional zero-cost proof returns.
    assert fnx.graph_edit_distance(
        left, right, node_match=lambda a, b: a["color"] == b["color"]
    ) == 1.0
    assert comparisons > 0


@pytest.mark.parametrize(
    "cost_callback",
    [None, "node_del_cost", "node_ins_cost", "edge_del_cost", "edge_ins_cost"],
)
def test_edit_proof_bounds_custom_costs_and_keeps_unit_proof_exhaustive(
    cost_callback, monkeypatch
):
    size = 24
    left, right = nx.Graph(), nx.Graph()
    for graph in (left, right):
        graph.add_nodes_from(range(size))
    left.add_edges_from((18 + i, 18 + (i + 1) % 6) for i in range(6))
    right.add_edges_from((i, (i + 1) % 6) for i in range(6))
    scope = fnx._graph_edit_search_python.__globals__
    proof = scope["_graph_edit_isomorphic_topology"]
    limits = []

    def observed_proof(*args, **kwargs):
        limits.append(kwargs.get("candidate_limit"))
        return proof(*args, **kwargs)

    monkeypatch.setitem(scope, "_graph_edit_isomorphic_topology", observed_proof)
    options = {} if cost_callback is None else {cost_callback: lambda attrs: 1.0}
    assert fnx.graph_edit_distance(left, right, upper_bound=0, **options) == 0.0
    # Unit-cost failure establishes a positive lower bound, requiring an
    # exhaustive proof. Every callback-cost proof is only an optional shortcut.
    assert len(limits) == 1
    if cost_callback is None:
        assert limits[0] is None
    else:
        assert 0 < limits[0] <= size * size


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_rooted_edit_distance_uses_only_root_preserving_bijections(monkeypatch, graph_type):
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    left.add_nodes_from(range(12))
    right.add_nodes_from(reversed(range(12)))
    edges = [(i, i + 1) for i in range(8)] + [(0, 0), (3, 4)]
    left.add_edges_from(edges)
    right.add_edges_from(edges)

    def reject_edit_enumeration(*args):
        pytest.fail("the rooted isomorphism proof should decide this bound")

    monkeypatch.setattr(fnx, "_graph_edit_assignment", reject_edit_enumeration)
    # The relabeled indices require a nonidentity bijection. The two
    # interior path vertices have equal degree but cannot be exchanged.
    assert fnx.graph_edit_distance(left, right, roots=(2, 2)) == 0
    assert fnx.graph_edit_distance(left, right, roots=(2, 6), upper_bound=1.5) is None
    # Identical indexed topology alone cannot certify mismatched roots.
    assert fnx.graph_edit_distance(left, left, roots=(2, 6), upper_bound=0) is None
    assert fnx.graph_edit_distance(left, right, roots=(9, 11), upper_bound=0) == 0


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_unit_edit_identity_uses_multiplicities_before_bijection_search(monkeypatch, graph_type):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    left.add_nodes_from(range(9))
    right.add_nodes_from(f"v{i}" for i in range(9))
    edges = [(0, 0), (0, 1), (0, 2), (0, 2), (2, 3), (3, 1)]
    left.add_edges_from(edges)
    right.add_edges_from((f"v{u}", f"v{v}") for u, v in reversed(edges))

    def reject_candidate_search(*args):
        pytest.fail("identity of indexed edge multiplicities already proves zero")

    monkeypatch.setattr(fnx, "_vf2pp_search_rows", reject_candidate_search)
    assert fnx.graph_edit_distance(left, right) == 0.0


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
def test_unit_edit_identity_rejects_equal_keys_with_different_multiplicities(graph_type):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    for graph in (left, right):
        graph.add_nodes_from(range(9))
        graph.add_edges_from([(0, 0), (0, 1)])
    left.add_edge(0, 0)
    right.add_edge(0, 1)
    # Equal node counts, edge counts, and endpoint-pair sets. The extra loop
    # cannot be substituted for an ordinary edge under any node bijection.
    assert fnx.graph_edit_distance(left, right, upper_bound=0) is None


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
def test_tight_unit_edit_bound_rejects_different_cores_before_permuting_isolates(
    monkeypatch, graph_type
):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    for graph in (left, right):
        graph.add_nodes_from(range(46))
    left.add_edges_from((40 + i, 40 + (i + 1) % 6) for i in range(6))
    right.add_edges_from([(40, 41), (41, 42), (42, 40), (43, 44), (44, 45), (45, 43)])

    def reject_edit_enumeration(*args):
        pytest.fail("infeasible unit-cost bound reached the edit search")

    monkeypatch.setattr(fnx, "_graph_edit_assignment", reject_edit_enumeration)
    assert fnx.graph_edit_distance(left, right, upper_bound=1.75) is None


def test_nonisomorphic_equal_size_graphs_still_search_when_two_edits_are_allowed():
    left = nx.path_graph(6)
    right = left.copy()
    right.remove_edge(3, 4)
    right.add_edge(0, 3)
    assert fnx.graph_edit_distance(left, right, upper_bound=2) == nx.graph_edit_distance(
        left, right, upper_bound=2
    ) == 2


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("library", [fnx, nx], ids=["native", "foreign"])
def test_scalar_edit_search_does_not_permute_isolates_before_the_active_core(
    graph_type, library,
):
    import sys

    left, right = getattr(library, graph_type)(), getattr(library, graph_type)()
    for graph in (left, right):
        graph.add_nodes_from(range(46))
    left.add_edges_from((40 + i, 40 + (i + 1) % 6) for i in range(6))
    right.add_edges_from((i, (i + 1) % 6) for i in range(6))
    right.remove_edge(4, 5)
    right.add_edge(0, 4)
    # Equal node/edge counts and different degree multisets exclude costs
    # zero and one. Relabeling the core, deleting (4, 5), and inserting
    # (0, 4) witnesses the attainable cost of two independently of the search.
    assert sorted(dict(left.degree()).values()) != sorted(dict(right.degree()).values())
    code = fnx._graph_edit_search_python.__code__
    executed = 0

    def bounded_search(frame, event, arg):
        nonlocal executed
        if frame.f_code is code and event == "line":
            executed += 1
            if executed > 20_000:
                pytest.fail("scalar edit search spent its budget permuting isolated nodes")
        return bounded_search

    previous_trace = sys.gettrace()
    sys.settrace(bounded_search)
    try:
        assert fnx.graph_edit_distance(left, right, upper_bound=2) == 2.0
    finally:
        sys.settrace(previous_trace)
    assert executed > 0


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("roots", [None, (0, 3), (4, 3)])
@pytest.mark.parametrize("seed", range(4))
def test_scalar_edit_isolate_reduction_keeps_exact_costs_and_forced_roots(
    graph_type, roots, seed,
):
    import random

    rng = random.Random(seed)
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    left.add_nodes_from(range(5))
    right.add_nodes_from(range(4))
    for graph, active in ((left, range(2, 5)), (right, range(3))):
        pairs = (
            itertools.permutations(active, 2) if graph.is_directed()
            else itertools.combinations(active, 2)
        )
        for u, v in pairs:
            if rng.random() < 0.6:
                graph.add_edge(u, v)
                if graph.is_multigraph() and rng.random() < 0.5:
                    graph.add_edge(u, v)
    expected = nx.graph_edit_distance(left, right, roots=roots)
    assert fnx.graph_edit_distance(left, right, roots=roots) == expected
    assert fnx.graph_edit_distance(left, right, roots=roots, upper_bound=expected) == expected
    assert fnx.graph_edit_distance(left, right, roots=roots, upper_bound=expected - 0.5) is None


@pytest.mark.parametrize("directed", [False, True])
def test_scalar_edit_isolates_do_not_hide_custom_node_or_edge_costs(directed):
    cls = nx.DiGraph if directed else nx.Graph
    left, right = cls(), cls()
    left.add_nodes_from((i, {"label": i}) for i in range(5))
    right.add_nodes_from((i, {"label": 4 - i}) for i in range(5))
    left.add_edge(3, 4, label="left")
    right.add_edge(0, 1, label="right")
    for options in (
        {"node_subst_cost": lambda a, b: 0 if a["label"] == b["label"] else 10},
        {"edge_subst_cost": lambda a, b: 0.5 if a["label"] != b["label"] else 0},
        {"node_del_cost": lambda a: 0.25, "node_ins_cost": lambda b: 0.75},
    ):
        assert fnx.graph_edit_distance(left, right, **options) == nx.graph_edit_distance(
            left, right, **options,
        )


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("roots", [None, (0, 1)])
def test_scalar_attributed_isolate_tail_does_not_enumerate_free_isolates(
    graph_type, roots,
):
    import sys

    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    for graph in (left, right):
        graph.add_nodes_from((node, {"color": 0}) for node in range(24))
        graph.add_edge(22, 23)
    left.nodes[20]["color"] = 1
    left.nodes[21]["color"] = 1
    right.nodes[20]["color"] = 1
    code = fnx._graph_edit_search_python.__code__
    seen_search = False

    def reject_isolate_enumeration(frame, event, arg):
        nonlocal seen_search
        if frame.f_code is code:
            seen_search = True
        elif event == "call" and frame.f_code.co_name == "candidates":
            search = frame.f_back
            if search is not None and search.f_code is code:
                index = frame.f_locals["i"]
                root_pair = search.f_locals["root_pair"]
                if not search.f_locals["left_incident"][index] and (
                    root_pair is None or index != root_pair[0]
                ):
                    pytest.fail("scalar edit search enumerated a free isolated node")
        return reject_isolate_enumeration

    previous_trace = sys.gettrace()
    sys.settrace(reject_isolate_enumeration)
    try:
        # Two sources compete for one zero-cost target. Independent row
        # minima miss the necessary single color change; assignment proves it.
        # The optional zero-cost proof fails, and a forced isolated root must
        # remain fixed without exposing the other isolates to enumeration.
        assert fnx.graph_edit_distance(
            left, right, roots=roots,
            node_match=lambda a, b: a["color"] == b["color"],
        ) == 1.0
    finally:
        sys.settrace(previous_trace)
    assert seen_search


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("counts", [(3, 3), (3, 2), (2, 3)])
def test_scalar_attributed_isolate_tail_matches_color_count_oracle(graph_type, counts):
    def graphs(module):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        for graph, count in zip((left, right), counts):
            graph.add_nodes_from((node, {"color": 0}) for node in range(count))
            graph.add_node("u", color="u")
            graph.add_node("v", color="v")
            graph.add_edge("u", "v")
        left.nodes[counts[0] - 1]["color"] = 1
        return left, right

    options = {"node_match": lambda a, b: a["color"] == b["color"]}
    expected = nx.graph_edit_distance(*graphs(nx), **options)
    assert expected == (2.0 if counts[0] < counts[1] else 1.0)
    left, right = graphs(fnx)
    assert fnx.graph_edit_distance(left, right, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected - 0.25, **options) is None


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("case", ["delete-insert", "delete-cheapest", "insert-cheapest"])
def test_scalar_attributed_isolate_tail_preserves_unmatched_node_costs(graph_type, case):
    def graphs(module):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        if case == "delete-insert":
            left.add_node("left", kind="red", price=2)
            right.add_node("right", kind="blue", price=3)
        else:
            left.add_nodes_from([
                ("cheap", {"kind": "red", "price": 2}),
                ("expensive", {"kind": "red", "price": 7}),
                ("blue", {"kind": "blue", "price": 4}),
            ])
            right.add_nodes_from([
                ("red", {"kind": "red", "price": 50}),
                ("blue", {"kind": "blue", "price": 50}),
            ])
        for graph in (left, right):
            graph.add_node("u", kind="u", price=100)
            graph.add_node("v", kind="v", price=100)
            graph.add_edge("u", "v")
        return (right, left) if case == "insert-cheapest" else (left, right)

    options = {
        "node_subst_cost": lambda a, b: 0 if a["kind"] == b["kind"] else 9,
        "node_del_cost": lambda a: a["price"],
        "node_ins_cost": lambda a: a["price"],
    }
    expected = nx.graph_edit_distance(*graphs(nx), **options)
    assert expected == (5.0 if case == "delete-insert" else 2.0)
    left, right = graphs(fnx)
    assert fnx.graph_edit_distance(left, right, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected - 0.25, **options) is None


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_scalar_attributed_isolate_tail_inserts_incident_edges_once(graph_type):
    def graphs(module):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        for graph in (left, right):
            graph.add_nodes_from((node, {"kind": node}) for node in ("isolate", "u", "v"))
            graph.add_edge("u", "v", price=1)
        right.add_edge("isolate", "v", price=2)
        right.add_edge("isolate", "isolate", price=5)
        if right.is_directed():
            right.add_edge("v", "isolate", price=3)
        if right.is_multigraph():
            right.add_edge("isolate", "v", price=7)
        return left, right

    options = {
        "node_subst_cost": lambda a, b: 0 if a["kind"] == b["kind"] else 100,
        "node_del_cost": lambda a: 100,
        "node_ins_cost": lambda a: 100,
        "edge_ins_cost": lambda a: a["price"],
    }
    expected = nx.graph_edit_distance(*graphs(nx), **options)
    left, right = graphs(fnx)
    assert expected == 7 + (3 if right.is_directed() else 0) + (7 if right.is_multigraph() else 0)
    assert fnx.graph_edit_distance(left, right, upper_bound=expected, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected - 0.25, **options) is None


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_scalar_attributed_isolate_root_keeps_forced_substitution_cost(graph_type):
    def graphs(module):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        left.add_nodes_from((node, {"kind": node}) for node in ("root", "u", "v"))
        right.add_nodes_from((node.upper(), {"kind": node}) for node in ("root", "u", "v"))
        left.add_node("free", kind="free")
        right.add_node("FREE", kind="free")
        left.add_edge("u", "v")
        right.add_edge("ROOT", "U")
        return left, right

    def substitute(a, b):
        if a["kind"] != b["kind"]:
            return 100
        return 4 if a["kind"] == "root" else 0

    options = {
        "roots": ("root", "ROOT"),
        "node_subst_cost": substitute,
        "node_del_cost": lambda a: 100,
        "node_ins_cost": lambda a: 100,
    }
    expected = nx.graph_edit_distance(*graphs(nx), **options)
    assert expected == 6.0
    left, right = graphs(fnx)
    assert fnx.graph_edit_distance(left, right, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected, **options) == expected
    assert fnx.graph_edit_distance(
        left, right, upper_bound=math.nextafter(expected, -math.inf), **options,
    ) is None


@pytest.mark.parametrize("case", ["zero", "fractional", "infinite-delete", "infinite-insert", "infinite-both"])
def test_scalar_attributed_isolate_tail_preserves_numeric_cost_boundaries(case):
    def graphs(module):
        left, right = module.Graph(), module.Graph()
        for graph in (left, right):
            graph.add_nodes_from((node, {"kind": node}) for node in ("a", "b", "u", "v"))
            graph.add_edge("u", "v")
        return left, right

    def substitute(a, b):
        if a["kind"] != b["kind"]:
            return 10
        return {"a": 0.1, "b": 0.2}.get(a["kind"], 0)

    options = {
        "node_subst_cost": substitute,
        "node_del_cost": lambda a: (
            math.inf if case in ("infinite-delete", "infinite-both")
            else 0 if case == "zero" else 10
        ),
        "node_ins_cost": lambda a: (
            math.inf if case in ("infinite-insert", "infinite-both")
            else 0 if case == "zero" else 10
        ),
    }
    expected = nx.graph_edit_distance(*graphs(nx), **options)
    assert expected == (0.0 if case == "zero" else 0.1 + 0.2)
    left, right = graphs(fnx)
    assert fnx.graph_edit_distance(left, right, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected, **options) == expected
    below = math.nextafter(expected, -math.inf)
    assert nx.graph_edit_distance(*graphs(nx), upper_bound=below, **options) is None
    assert fnx.graph_edit_distance(left, right, upper_bound=below, **options) is None


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("roots", [None, (4, 3)])
@pytest.mark.parametrize("seed", range(3))
def test_scalar_edit_isolate_reduction_matches_exhaustive_loop_and_parallel_edits(
    graph_type, roots, seed,
):
    import random

    rng = random.Random(seed)
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    left.add_nodes_from(range(5))
    right.add_nodes_from(range(4))
    directed = left.is_directed()

    def endpoints(u, v):
        return (u, v) if directed or u <= v else (v, u)

    counts = []
    for graph, active in ((left, range(2, 5)), (right, range(3))):
        pairs = (
            itertools.product(active, repeat=2) if directed
            else itertools.combinations_with_replacement(active, 2)
        )
        for u, v in pairs:
            for _ in range(rng.randrange(3 if graph.is_multigraph() else 2)):
                graph.add_edge(u, v)
        edges = graph.edges(keys=True) if graph.is_multigraph() else graph.edges()
        counts.append(Counter(endpoints(u, v) for u, v, *_ in edges))

    # Enumerate every injective partial correspondence independently. Unit
    # costs keep each edge shared by mapped endpoints and delete/insert every
    # other edge. This also checks loops where the NetworkX oracle has known
    # endpoint inconsistencies, without accepting an invalid edit script.
    expected = math.inf
    for mapping in itertools.product(range(-1, len(right)), repeat=len(left)):
        images = [j for j in mapping if j >= 0]
        if len(set(images)) != len(images):
            continue
        if roots is not None and mapping[roots[0]] != roots[1]:
            continue
        shared = sum(
            min(count, counts[1][endpoints(mapping[u], mapping[v])])
            for (u, v), count in counts[0].items()
            if mapping[u] >= 0 and mapping[v] >= 0
        )
        expected = min(
            expected,
            len(left) + len(right) - 2 * len(images)
            + sum(counts[0].values()) + sum(counts[1].values()) - 2 * shared,
        )
    assert fnx.graph_edit_distance(left, right, roots=roots) == expected
    assert fnx.graph_edit_distance(left, right, roots=roots, upper_bound=expected - 1) is None


def test_edit_search_prefix_does_not_depend_on_python_recursion_limit():
    graph = fnx.path_graph(1200)
    paths = fnx.optimize_edit_paths(graph, graph)
    nodes, edges, cost = next(paths)
    assert cost == 0.0
    assert len(nodes) == 1200
    assert len(edges) == 1199
    paths.close()


@pytest.mark.parametrize("timeout", [0, -1])
def test_edit_search_timeout_validation_matches_networkx(timeout):
    for lib in (fnx, nx):
        graph = lib.path_graph(3)
        with pytest.raises(lib.NetworkXError, match="Timeout value must be greater than 0"):
            lib.graph_edit_distance(graph, graph, timeout=timeout)
        with pytest.raises(lib.NodeNotFound, match="Root node not in graph"):
            lib.graph_edit_distance(graph, graph, roots=(0, "absent"), timeout=timeout)


def test_edit_search_timeout_stops_after_a_complete_incumbent(monkeypatch):
    import time

    clock = [0.0]
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])
    left, right = fnx.path_graph(4), fnx.star_graph(3)
    paths = fnx.optimize_edit_paths(left, right, timeout=1)
    assert next(paths)[2] == 4.0
    clock[0] = 2.0
    assert list(paths) == []

    # Advance the controlled clock when the real search yields its first
    # complete script; the public distance API must return that incumbent.
    original = fnx.optimize_edit_paths

    def expire_after_first(*args, **kwargs):
        for result in original(*args, **kwargs):
            yield result
            clock[0] = 2.0

    clock[0] = 0.0
    monkeypatch.setattr(fnx, "optimize_edit_paths", expire_after_first)
    assert fnx.graph_edit_distance(left, right, timeout=1) == 4.0


def test_edit_search_timeout_before_any_result_returns_none(monkeypatch):
    import time

    calls = itertools.count()
    monkeypatch.setattr(time, "perf_counter", lambda: float(next(calls)))
    graph = fnx.path_graph(3)
    assert fnx.graph_edit_distance(graph, graph, timeout=0.5) is None
    assert list(fnx.optimize_edit_paths(graph, graph, timeout=0.5)) == []


def test_edit_search_callbacks_are_lazy_and_see_original_attribute_dicts():
    left, right = nx.path_graph(2), nx.path_graph(2)
    seen_nodes, seen_edges = [], []

    def node_cost(a, b):
        assert any(a is left.nodes[u] for u in left)
        assert any(b is right.nodes[u] for u in right)
        seen_nodes.append((id(a), id(b)))
        return 0

    def edge_cost(a, b):
        assert a is left.edges[0, 1]
        assert b is right.edges[0, 1]
        seen_edges.append((id(a), id(b)))
        return 0

    def unexpected_match(*args):
        raise AssertionError("explicit substitution costs take precedence")

    paths = fnx.optimize_edit_paths(
        left, right, node_match=unexpected_match, edge_match=unexpected_match,
        node_subst_cost=node_cost, edge_subst_cost=edge_cost,
    )
    assert not seen_nodes and not seen_edges
    assert next(paths)[2] == 0.0
    assert len(seen_nodes) == 4
    assert len(seen_edges) == 1
    paths.close()


@pytest.mark.parametrize("cost_kind", ["edge_ins_cost", "edge_del_cost"])
def test_edit_search_zero_edge_imbalance_with_infinite_cost(cost_kind):
    graph = fnx.path_graph(2)
    kwargs = {cost_kind: lambda attrs: math.inf}
    assert list(fnx.optimize_graph_edit_distance(graph, graph, **kwargs)) == [0.0]


@pytest.mark.parametrize("strict", [True, False])
def test_edit_search_upper_bound_and_equal_cost_paths(strict):
    left, right = fnx.cycle_graph(4), fnx.path_graph(4)
    paths = list(fnx.optimize_edit_paths(left, right, upper_bound=1, strictly_decreasing=strict))
    assert len(paths) == (1 if strict else 8)
    assert all(cost == 1.0 for _, _, cost in paths)
    assert list(fnx.optimize_edit_paths(left, right, upper_bound=0, strictly_decreasing=strict)) == []


# ---------------------------------------------------------------------------
# Parallel-edge assignments and keyed edit scripts
# ---------------------------------------------------------------------------


def _edit_script_cost(left, right, nodes, edges, **costs):
    """Check coverage/endpoints independently and sum the reported operations."""
    left_edges = list(left.edges(keys=True) if left.is_multigraph() else left.edges())
    right_edges = list(right.edges(keys=True) if right.is_multigraph() else right.edges())
    assert Counter(a for a, _ in nodes if a is not None) == Counter(left)
    assert Counter(b for _, b in nodes if b is not None) == Counter(right)
    assert Counter(a for a, _ in edges if a is not None) == Counter(left_edges)
    assert Counter(b for _, b in edges if b is not None) == Counter(right_edges)
    mapping = {a: b for a, b in nodes if a is not None and b is not None}
    total = 0.0
    for a, b in nodes:
        if a is None:
            total += costs.get("node_ins_cost", lambda d: 1)(right.nodes[b])
        elif b is None:
            total += costs.get("node_del_cost", lambda d: 1)(left.nodes[a])
        else:
            total += costs.get("node_subst_cost", lambda x, y: 0)(left.nodes[a], right.nodes[b])
    for a, b in edges:
        if a is None:
            total += costs.get("edge_ins_cost", lambda d: 1)(right.get_edge_data(*b))
        elif b is None:
            total += costs.get("edge_del_cost", lambda d: 1)(left.get_edge_data(*a))
        else:
            mapped = mapping[a[0]], mapping[a[1]]
            assert mapped == b[:2] or (not left.is_directed() and mapped == b[:2][::-1])
            total += costs.get("edge_subst_cost", lambda x, y: 0)(
                left.get_edge_data(*a), right.get_edge_data(*b)
            )
    return total


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_edit_script_against_edgeless_graph_has_only_forced_edits(directed, reverse, monkeypatch):
    import time

    clock = itertools.count()
    monkeypatch.setattr(time, "perf_counter", lambda: float(next(clock)))
    cls = fnx.MultiDiGraph if directed else fnx.MultiGraph
    left, right = cls(), cls()
    left.add_nodes_from(range(300))
    right.add_nodes_from(range(12))
    left.add_edge(0, 0, key="loop")
    left.add_edge(0, 1, key="first")
    left.add_edge(0, 1, key="second")
    if reverse:
        left, right = right, left

    roots = (5, 8)
    expected = 291.0
    paths = list(fnx.optimize_edit_paths(left, right, roots=roots, upper_bound=expected, timeout=20))
    assert len(paths) == 1
    nodes, edges, cost = paths[0]
    assert roots in nodes
    assert _edit_script_cost(left, right, nodes, edges) == cost == expected
    assert fnx.graph_edit_distance(left, right, roots=roots, upper_bound=expected, timeout=20) == expected
    assert fnx.graph_edit_distance(left, right, roots=roots, upper_bound=expected - 1, timeout=20) is None


def test_edit_search_keeps_ties_and_respects_node_substitution_costs_without_edges():
    left, right = fnx.empty_graph(3), fnx.empty_graph(2)
    for graph in (left, right):
        for node in graph:
            graph.nodes[node]["label"] = node
    # The complete set of edit paths has three choices of deletion and two
    # possible assignments of the remaining nodes.
    paths = list(fnx.optimize_edit_paths(left, right, strictly_decreasing=False, upper_bound=1))
    assert len(paths) == 6
    assert all(_edit_script_cost(left, right, nodes, edges) == cost == 1 for nodes, edges, cost in paths)

    node_cost = lambda a, b: 0 if a["label"] == 2 - b["label"] else 5
    weighted = list(fnx.optimize_edit_paths(left, right, node_subst_cost=node_cost))
    nodes, edges, cost = weighted[-1]
    assert set(nodes) == {(2, 0), (1, 1), (0, None)}
    assert _edit_script_cost(left, right, nodes, edges, node_subst_cost=node_cost) == cost == 1


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("roots", [None, (0, 2)])
def test_scalar_edgeless_assignment_matches_weighted_networkx(reverse, roots):
    def graphs(lib):
        left, right = lib.MultiDiGraph(), lib.MultiDiGraph()
        for g, labels in ((left, "ABCD"), (right, "CBX")):
            for i, label in enumerate(labels):
                g.add_node(i, label=label, cost=1 + i / 4)
        left.add_edge(0, 1, key="first", cost=2)
        left.add_edge(0, 1, key="second", cost=3)
        return (right, left) if reverse else (left, right)

    options = dict(
        node_subst_cost=lambda a, b: 0 if a["label"] == b["label"] else 6,
        node_del_cost=lambda d: d["cost"], node_ins_cost=lambda d: 2 * d["cost"],
        edge_del_cost=lambda d: d["cost"], edge_ins_cost=lambda d: 2 * d["cost"],
        roots=roots,
    )
    expected = nx.graph_edit_distance(*graphs(nx), **options)
    left, right = graphs(fnx)
    assert fnx.graph_edit_distance(left, right, upper_bound=expected, **options) == expected
    assert fnx.graph_edit_distance(left, right, upper_bound=expected - 0.25, **options) is None
    assert list(fnx.optimize_edit_paths(left, right, **options))[-1][2] == expected


def test_scalar_assignment_can_choose_deletion_and_insertion_over_substitution():
    left, right = fnx.empty_graph(8), fnx.empty_graph(8)
    for graph in (left, right):
        for node in graph:
            graph.nodes[node]["group"] = node % 4
    for node in right:
        right.nodes[node]["group"] += 1
    # Six nodes can keep their group. The remaining two each cost
    # one deletion and one insertion, cheaper than a substitution at ten.
    assert fnx.graph_edit_distance(
        left, right, node_subst_cost=lambda a, b: 0 if a["group"] == b["group"] else 10,
    ) == 4.0


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
def test_small_graph_edit_scripts_match_loop_cost_and_edge_orientation(graph_type):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    left.add_nodes_from(["a", "b", "c"])
    right.add_nodes_from(["c", "b", "a"])
    for graph in (left, right):
        graph.add_edges_from([("a", "a"), ("a", "b"), ("b", "c")])
    for extra_loop in (False, True):
        if extra_loop:
            right.add_edge("c", "c")
        expected = int(extra_loop)
        assert fnx.graph_edit_distance(left, right) == expected
        paths, cost = fnx.optimal_edit_paths(left, right, upper_bound=expected)
        assert cost == expected and paths
        for nodes, edges in paths:
            assert _edit_script_cost(left, right, nodes, edges) == expected


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("library", [fnx, nx], ids=["native", "foreign"])
@pytest.mark.parametrize("counts", [(0, 0), (2, 1), (1, 3), (2, 2)])
def test_multigraph_edit_api_family_matches_networkx(graph_type, library, counts):
    left, right = getattr(library, graph_type)(), getattr(library, graph_type)()
    for graph, count, side in ((left, counts[0], "left"), (right, counts[1], "right")):
        graph.add_nodes_from([0, 1])
        for key in range(count):
            graph.add_edge(0, 1, key=(side, key))
    expected = abs(counts[0] - counts[1])
    oracle_left, oracle_right = getattr(nx, graph_type)(left), getattr(nx, graph_type)(right)
    assert nx.graph_edit_distance(oracle_left, oracle_right) == expected
    assert fnx.graph_edit_distance(left, right) == expected
    paths, cost = fnx.optimal_edit_paths(left, right)
    assert cost == expected
    assert paths
    for nodes, edges in paths:
        assert _edit_script_cost(left, right, nodes, edges) == cost
    improving = list(fnx.optimize_edit_paths(left, right))
    assert improving[-1][2] == expected
    for nodes, edges, value in improving:
        assert _edit_script_cost(left, right, nodes, edges) == value
    estimates = list(fnx.optimize_graph_edit_distance(left, right))
    assert estimates[-1] == expected
    assert all(a > b for a, b in zip(estimates, estimates[1:]))


@pytest.mark.parametrize("types", [("Graph", "MultiGraph"), ("DiGraph", "MultiDiGraph")])
@pytest.mark.parametrize("reverse", [False, True])
def test_graph_edit_mixed_simple_multigraph_preserves_edge_shape(types, reverse):
    left, right = getattr(nx, types[0])(), getattr(fnx, types[1])()
    left.add_edge("u", "v")
    right.add_edge("u", "v", key="first")
    right.add_edge("u", "v", key=("second", 2))
    if reverse:
        left, right = right, left
    paths, cost = fnx.optimal_edit_paths(left, right)
    assert cost == 1
    for nodes, edges in paths:
        assert _edit_script_cost(left, right, nodes, edges) == cost


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("large_baseline", [False, True])
def test_multigraph_edit_uses_global_parallel_edge_assignment(graph_type, large_baseline):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    for graph in (left, right):
        graph.add_nodes_from([(0, {"rank": 0}), (1, {"rank": 1})])
        graph.add_edge(0, 1, key="a", rank=0)
        graph.add_edge(0, 1, key="b", rank=1)
    matrix = [[2, 1], [1, 2]] if large_baseline else [[1, 2], [2, 100]]
    baseline = 1e20 if large_baseline else 50
    costs = {
        "node_subst_cost": lambda a, b: 0 if a["rank"] == b["rank"] else baseline,
        "node_del_cost": lambda a: baseline,
        "node_ins_cost": lambda a: baseline,
        "edge_subst_cost": lambda a, b: matrix[a["rank"]][b["rank"]],
        "edge_del_cost": lambda a: baseline,
        "edge_ins_cost": lambda a: baseline,
    }
    expected = 2 if large_baseline else 4
    nodes, edges, value = list(fnx.optimize_edit_paths(left, right, **costs))[-1]
    assert value == expected
    assert _edit_script_cost(left, right, nodes, edges, **costs) == value
    assert {(a[2], b[2]) for a, b in edges} == {("a", "b"), ("b", "a")}
    assert fnx.graph_edit_distance(left, right, **costs) == expected


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
def test_multigraph_edit_prefers_deletion_and_insertion_to_expensive_substitution(graph_type):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    for key in ("a", "b"):
        left.add_edge(0, 1, key=key)
        right.add_edge(0, 1, key=key)
    costs = {"edge_subst_cost": lambda a, b: 5}
    paths, value = fnx.optimal_edit_paths(left, right, **costs)
    assert value == 4
    for nodes, edges in paths:
        assert len(edges) == 4
        assert all(a is None or b is None for a, b in edges)
        assert _edit_script_cost(left, right, nodes, edges, **costs) == value


@pytest.mark.parametrize("infinite", ["delete", "insert", "both"])
def test_multigraph_edit_infinite_costs_still_admit_finite_substitutions(infinite):
    left, right = fnx.MultiGraph(), fnx.MultiGraph()
    for graph in (left, right):
        graph.add_edge(0, 1, key="a")
        graph.add_edge(0, 1, key="b")
    costs = {}
    if infinite in ("delete", "both"):
        costs["edge_del_cost"] = lambda a: math.inf
    if infinite in ("insert", "both"):
        costs["edge_ins_cost"] = lambda a: math.inf
    nodes, edges, value = next(fnx.optimize_edit_paths(left, right, **costs))
    assert value == 0
    assert _edit_script_cost(left, right, nodes, edges, **costs) == value


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
def test_multigraph_edit_callbacks_see_individual_original_dictionaries(graph_type):
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    for graph in (left, right):
        graph.add_edge(0, 1, key="a", color="red")
        graph.add_edge(0, 1, key="b", color="blue")
    left_attrs = [left.edges[e] for e in left.edges(keys=True)]
    right_attrs = [right.edges[e] for e in right.edges(keys=True)]
    calls = []

    def substitution(a, b):
        assert any(a is data for data in left_attrs)
        assert any(b is data for data in right_attrs)
        calls.append((a, b))
        return int(a["color"] != b["color"])

    def overridden_match(a, b):
        raise AssertionError("explicit edge cost overrides edge_match")

    paths = fnx.optimize_edit_paths(left, right, edge_subst_cost=substitution, edge_match=overridden_match)
    assert calls == []
    assert next(paths)[2] == 0
    assert len(calls) == 4
    paths.close()


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("library", [fnx, nx], ids=["native", "foreign"])
def test_multigraph_edit_views_remain_live_until_first_advance(graph_type, library):
    left, right = getattr(library, graph_type)(), getattr(library, graph_type)()
    left.add_edge(0, 1, key="a", color="red")
    right.add_edge(0, 1, key="other", color="red")
    view = left.subgraph([0, 1])
    paths = fnx.optimize_edit_paths(view, right, edge_match=lambda a, b: a["color"] == b["color"])
    left.add_edge(0, 1, key="b", color="blue")
    nodes, edges, value = next(paths)
    assert value == 1
    assert len(edges) == 2
    assert any(a[2] == "a" and b[2] == "other" for a, b in edges if b is not None)
    paths.close()


@pytest.mark.parametrize("graph_type", ["MultiGraph", "MultiDiGraph"])
def test_multigraph_edit_scripts_cover_parallel_self_loops(graph_type):
    left, right = getattr(fnx, graph_type)(), getattr(fnx, graph_type)()
    left.add_edge("root", "root", key="a")
    left.add_edge("root", "root", key="b")
    right.add_edge("root", "root", key="x")
    # NetworkX 3.6.1 omits singleton loops in some edit scripts. Assert valid
    # operations directly instead of treating that omission as an oracle.
    nodes, edges, value = next(fnx.optimize_edit_paths(left, right, roots=("root", "root")))
    assert value == 1
    assert _edit_script_cost(left, right, nodes, edges) == value


def test_multigraph_edit_preserves_unorderable_node_and_key_objects():
    a, b, key = object(), object(), object()
    left, right = nx.MultiGraph(), fnx.MultiGraph()
    for graph in (left, right):
        graph.add_edge(a, b, key=key)
        graph.add_edge(a, b, key=("tuple", 1))
    nodes, edges, value = next(fnx.optimize_edit_paths(left, right, roots=(a, a)))
    assert value == 0
    assert any(x is a and y is a for x, y in nodes)
    assert any(x[2] is key and y[2] is key for x, y in edges)
    assert _edit_script_cost(left, right, nodes, edges) == value


@pytest.mark.parametrize("strict", [False, True])
def test_multigraph_edit_roots_bounds_and_equal_cost_paths(strict):
    left, right = fnx.MultiDiGraph(), fnx.MultiDiGraph()
    left.add_nodes_from([0, 1])
    right.add_nodes_from([0, 1])
    left.add_edge(0, 1, key="a")
    left.add_edge(0, 1, key="b")
    right.add_edge(1, 0, key="c")
    assert fnx.graph_edit_distance(left, right) == 1
    assert fnx.graph_edit_distance(left, right, roots=(0, 0)) == 3
    assert fnx.graph_edit_distance(left, right, roots=(0, 1)) == 1
    assert fnx.graph_edit_distance(left, right, upper_bound=0) is None
    assert fnx.optimal_edit_paths(left, right, upper_bound=0) == ([], None)
    assert list(fnx.optimize_edit_paths(left, right, upper_bound=0, strictly_decreasing=strict)) == []
    results = list(fnx.optimize_edit_paths(left, right, upper_bound=1, strictly_decreasing=strict))
    assert results and all(value == 1 for _, _, value in results)


def test_multigraph_edit_prefix_scales_with_parallel_edges_and_can_close():
    graph = fnx.MultiGraph()
    for key in range(1500):
        graph.add_edge(0, 1, key=key)
    paths = fnx.optimize_edit_paths(graph, graph)
    nodes, edges, value = next(paths)
    assert value == 0
    assert len(nodes) == 2
    assert len(edges) == 1500
    paths.close()


# ---------------------------------------------------------------------------
# optimal_edit_paths — cost parity (paths may differ between equivalent
# tie-broken solutions, but cost is unique)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,build_a,build_b", GED_FIXTURES,
                         ids=[fx[0] for fx in GED_FIXTURES])
def test_optimal_edit_paths_cost_matches_networkx(name, build_a, build_b):
    fg_a, ng_a, fg_b, ng_b = _build_pair(build_a, build_b)
    _, fr_cost = fnx.optimal_edit_paths(fg_a, fg_b)
    _, nr_cost = nx.optimal_edit_paths(ng_a, ng_b)
    assert _equiv(fr_cost, nr_cost), (
        f"{name}: fnx_cost={fr_cost} nx_cost={nr_cost}"
    )


@pytest.mark.parametrize("name,build_a,build_b", GED_FIXTURES,
                         ids=[fx[0] for fx in GED_FIXTURES])
def test_optimal_edit_paths_cost_equals_graph_edit_distance(
    name, build_a, build_b,
):
    """``optimal_edit_paths`` returns ``(paths, cost)`` where ``cost``
    must equal ``graph_edit_distance(G1, G2)``."""
    fg_a, _, fg_b, _ = _build_pair(build_a, build_b)
    _, paths_cost = fnx.optimal_edit_paths(fg_a, fg_b)
    ged = fnx.graph_edit_distance(fg_a, fg_b)
    assert _equiv(paths_cost, ged)


# ---------------------------------------------------------------------------
# simrank_similarity — full-matrix, single-source, single-pair
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,builder",
    [
        ("path_5", lambda L: L.path_graph(5)),
        ("K_4", lambda L: L.complete_graph(4)),
        ("C_5", lambda L: L.cycle_graph(5)),
        ("S_4_star", lambda L: L.star_graph(4)),
        ("petersen", lambda L: L.petersen_graph()),
    ],
)
def test_simrank_similarity_all_pairs_matches_networkx(name, builder):
    g_fnx = builder(fnx)
    g_nx = builder(nx)
    fr = fnx.simrank_similarity(g_fnx)
    nr = nx.simrank_similarity(g_nx)
    # Both return dict-of-dicts mapping node -> dict of similarities.
    assert set(fr.keys()) == set(nr.keys())
    for u in fr:
        assert set(fr[u].keys()) == set(nr[u].keys())
        for v in fr[u]:
            assert _equiv(fr[u][v], nr[u][v], tol=1e-6), (
                f"{name}: simrank[{u}][{v}] fnx={fr[u][v]} nx={nr[u][v]}"
            )


@pytest.mark.parametrize(
    "name,builder,source",
    [
        ("path_5_src_0", lambda L: L.path_graph(5), 0),
        ("path_5_src_2", lambda L: L.path_graph(5), 2),
        ("K_4_src_1", lambda L: L.complete_graph(4), 1),
        ("petersen_src_0", lambda L: L.petersen_graph(), 0),
    ],
)
def test_simrank_similarity_single_source_matches_networkx(
    name, builder, source,
):
    g_fnx = builder(fnx)
    g_nx = builder(nx)
    fr = fnx.simrank_similarity(g_fnx, source=source)
    nr = nx.simrank_similarity(g_nx, source=source)
    assert set(fr.keys()) == set(nr.keys())
    for v in fr:
        assert _equiv(fr[v], nr[v], tol=1e-6), (
            f"{name}: simrank[{v}] fnx={fr[v]} nx={nr[v]}"
        )


@pytest.mark.parametrize(
    "name,builder,source,target",
    [
        ("path_5_endpoints", lambda L: L.path_graph(5), 0, 4),
        ("path_5_mid", lambda L: L.path_graph(5), 1, 3),
        ("K_4_two_nodes", lambda L: L.complete_graph(4), 0, 2),
        ("S_4_leaf_pair", lambda L: L.star_graph(4), 1, 2),
    ],
)
def test_simrank_similarity_single_pair_matches_networkx(
    name, builder, source, target,
):
    g_fnx = builder(fnx)
    g_nx = builder(nx)
    fr = fnx.simrank_similarity(g_fnx, source=source, target=target)
    nr = nx.simrank_similarity(g_nx, source=source, target=target)
    assert _equiv(fr, nr, tol=1e-6), (
        f"{name}: fnx={fr} nx={nr}"
    )


# ---------------------------------------------------------------------------
# simrank invariants
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,builder",
    [
        ("path_5", lambda L: L.path_graph(5)),
        ("K_4", lambda L: L.complete_graph(4)),
        ("C_6", lambda L: L.cycle_graph(6)),
    ],
)
def test_simrank_self_similarity_is_one(name, builder):
    """``simrank(u, u) == 1`` by definition."""
    g_fnx = builder(fnx)
    sim = fnx.simrank_similarity(g_fnx)
    for u in g_fnx.nodes():
        assert _equiv(sim[u][u], 1.0), (
            f"{name}: simrank[{u}][{u}] = {sim[u][u]} != 1.0"
        )


@pytest.mark.parametrize(
    "name,builder",
    [
        ("path_5", lambda L: L.path_graph(5)),
        ("K_4", lambda L: L.complete_graph(4)),
        ("C_5", lambda L: L.cycle_graph(5)),
    ],
)
def test_simrank_is_symmetric(name, builder):
    """``simrank(u, v) == simrank(v, u)`` for undirected graphs."""
    g_fnx = builder(fnx)
    sim = fnx.simrank_similarity(g_fnx)
    nodes = list(g_fnx.nodes())
    for u in nodes:
        for v in nodes:
            assert _equiv(sim[u][v], sim[v][u], tol=1e-6), (
                f"{name}: simrank[{u}][{v}]={sim[u][v]} != "
                f"simrank[{v}][{u}]={sim[v][u]}"
            )


_EDIT_BACKEND_APIS = (
    "graph_edit_distance", "optimal_edit_paths",
    "optimize_graph_edit_distance", "optimize_edit_paths",
)


def _backend_edit_cost(name, result):
    if name == "graph_edit_distance":
        return result
    if name == "optimal_edit_paths":
        return result[1]
    values = list(result)
    return values[-1] if name == "optimize_graph_edit_distance" else values[-1][2]


def _edit_backend_inputs(graph_type, route):
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    left.add_edge(0, 1, label="left")
    right.add_edge(0, 1, label="right")
    for graph in (left, right):
        graph.nodes[0]["label"] = "start"
        graph.nodes[1]["label"] = "end"
    if route in {"native", "mixed"}:
        left = fnx_backend.BackendInterface.convert_from_nx(left, preserve_all_attrs=True)
    if route == "native":
        right = fnx_backend.BackendInterface.convert_from_nx(right, preserve_all_attrs=True)
    if route == "warm":
        for graph in (left, right):
            nx.relabel_nodes(graph, {}, backend="franken_networkx")
            assert graph.__networkx_cache__["backends"]["franken_networkx"]
    return left, right


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
def test_edit_backend_metadata_and_signature(name):
    assert name in fnx_backend.get_backend_info()["functions"]
    left, right = nx.path_graph(2), nx.path_graph(2)
    assert fnx_backend.BackendInterface.can_run(name, (left, right), {}) is True
    assert fnx_backend.BackendInterface.can_run(name, (left,), {}) is False


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["cold", "warm", "native", "mixed"])
def test_edit_backend_preserves_both_graphs_and_callback_dicts(name, graph_type, route):
    left, right = _edit_backend_inputs(graph_type, route)
    left_nodes = tuple(left.nodes.values())
    right_nodes = tuple(right.nodes.values())
    left_edges = tuple(data for *_, data in left.edges(data=True))
    right_edges = tuple(data for *_, data in right.edges(data=True))
    seen = set()

    def node_cost(a, b):
        assert any(a is attrs for attrs in left_nodes)
        assert any(b is attrs for attrs in right_nodes)
        a["visited"] = b["visited"] = True
        seen.add("node")
        return 0 if a["label"] == b["label"] else 4

    def edge_cost(a, b):
        assert any(a is attrs for attrs in left_edges)
        assert any(b is attrs for attrs in right_edges)
        a["visited"] = b["visited"] = True
        seen.add("edge")
        return 0.5

    result = getattr(nx, name)(
        left, right, node_subst_cost=node_cost, edge_subst_cost=edge_cost,
        backend="franken_networkx",
    )
    assert _backend_edit_cost(name, result) == 0.5
    assert seen == {"node", "edge"}
    assert all(attrs["visited"] for attrs in left_nodes + right_nodes + left_edges + right_edges)
    for graph in (left, right):
        assert not getattr(graph, "__networkx_cache__", {}).get("backends")


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_edit_backend_default_cost_matches_networkx(name, graph_type):
    left, right = getattr(nx, graph_type)(), getattr(nx, graph_type)()
    left.add_edges_from([(0, 1), (1, 2)])
    right.add_edges_from([(0, 1), (1, 2), (0, 2)])
    if left.is_multigraph():
        right.add_edge(0, 1, key="parallel")
    expected = nx.graph_edit_distance(left, right, backend="networkx")
    actual = getattr(nx, name)(left, right, backend="franken_networkx")
    assert _backend_edit_cost(name, actual) == expected


@pytest.mark.parametrize("name", ["optimize_edit_paths", "optimize_graph_edit_distance"])
@pytest.mark.parametrize("route", ["cold", "warm", "native", "mixed"])
def test_edit_backend_defers_both_inputs_until_first_advancement(name, route):
    left, right = _edit_backend_inputs("Graph", route)
    result = getattr(nx, name)(left, right, backend="franken_networkx")
    left.add_edge(1, 2)
    right.add_edges_from([(1, 2), (2, 3)])
    assert _backend_edit_cost(name, result) == 2.0


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
def test_edit_backend_invalidates_both_caches_when_callback_raises(name):
    left, right = _edit_backend_inputs("Graph", "warm")

    def reject(a, b):
        a["visited"] = b["visited"] = True
        # A callback can itself populate another backend's cache.
        for graph in (left, right):
            graph.__networkx_cache__["backends"] = {"other_backend": {"stale": graph.copy()}}
        raise ValueError("cost callback failed")

    with pytest.raises(ValueError, match="cost callback failed"):
        result = getattr(nx, name)(
            left, right, node_subst_cost=reject, backend="franken_networkx"
        )
        _backend_edit_cost(name, result)
    assert left.nodes[0]["visited"] and right.nodes[0]["visited"]
    assert "backends" not in left.__networkx_cache__
    assert "backends" not in right.__networkx_cache__


def test_edit_backend_keeps_explicit_native_input_independent_from_its_source():
    source = nx.path_graph(2)
    nx.relabel_nodes(source, {}, backend="franken_networkx")
    native = next(iter(source.__networkx_cache__["backends"]["franken_networkx"].values()))
    assert isinstance(native, fnx.Graph)
    native.add_edge(1, 2)
    assert nx.graph_edit_distance(source, native, backend="franken_networkx") == 2.0
    assert set(source) == {0, 1}
    assert set(native) == {0, 1, 2}


def test_edit_backend_stale_probe_does_not_replace_direct_call_inputs():
    interface = fnx_backend.BackendInterface()
    assert interface.can_run("graph_edit_distance", (nx.path_graph(1), nx.path_graph(1)), {})
    assert hasattr(interface, "graph_edit_distance")
    left, right = nx.path_graph(2), nx.path_graph(3)
    assert interface.graph_edit_distance(left, right) == 2.0


def test_edit_backend_clears_both_caches_when_generator_close_raises(monkeypatch):
    name = "optimize_edit_paths"
    implementation = fnx_backend._SUPPORTED_ALGORITHMS[name]
    left, right = nx.path_graph(2), nx.path_graph(2)

    @functools.wraps(implementation)
    def search(*args, **kwargs):
        try:
            yield [], [], 0.0
        finally:
            for graph in (left, right):
                graph.__networkx_cache__["backends"] = {"other_backend": {"stale": graph.copy()}}
            raise ValueError("search cleanup failed")

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, name, search)
    result = nx.optimize_edit_paths(left, right, backend="franken_networkx")
    assert next(result) == ([], [], 0.0)
    with pytest.raises(ValueError, match="search cleanup failed"):
        result.close()
    assert "backends" not in left.__networkx_cache__
    assert "backends" not in right.__networkx_cache__


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
def test_edit_backend_uses_owned_search_without_networkx_fallback(monkeypatch, name):
    def forbidden(*args, **kwargs):
        pytest.fail("the edit backend delegated its solver to NetworkX")

    for api in _EDIT_BACKEND_APIS:
        monkeypatch.setattr(nx.algorithms.similarity, api, forbidden)
    left, right = nx.path_graph(2), nx.path_graph(3)
    actual = getattr(nx, name)(
        left, right, node_subst_cost=lambda a, b: 0,
        backend="franken_networkx",
    )
    assert _backend_edit_cost(name, actual) == 2.0


# Callback setup is observable: node costs can change the subsequent edge
# problem, and a forced root removes impossible edits before cost evaluation.
def _prime_edit_protocol_cache(left, right):
    for graph in (left, right):
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _call_edit_protocol(module, name, left, right, route, **options):
    if route == "warm":
        _prime_edit_protocol_cache(left, right)
    if route in ("cold", "warm"):
        return getattr(nx, name)(left, right, backend="franken_networkx", **options)
    if module is nx:
        return getattr(nx, name)(left, right, backend="networkx", **options)
    return getattr(module, name)(left, right, **options)


def _edit_cost_with_script_checks(name, result, left, right):
    if name == "graph_edit_distance":
        return result
    if name == "optimize_graph_edit_distance":
        return list(result)[-1]
    if name == "optimal_edit_paths":
        paths, value = result
        assert paths
        for nodes, edges in paths:
            assert _edit_script_cost(left, right, nodes, edges) == value
        return value
    results = list(result)
    assert results
    for nodes, edges, value in results:
        assert _edit_script_cost(left, right, nodes, edges) == value
    return results[-1][2]


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["direct", "cold", "warm"])
@pytest.mark.parametrize("callback_name", ["node_subst_cost", "node_del_cost", "node_ins_cost"])
@pytest.mark.parametrize("operation", ["add", "remove"])
def test_edit_node_callbacks_define_the_subsequent_edge_problem(
    name, graph_type, route, callback_name, operation, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(module, selected_route):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        for graph in (left, right):
            graph.add_nodes_from(range(3))
            graph.add_edge(0, 1)
        if operation == "remove":
            left.add_edge(1, 2)
        changed = False

        def cost(*attrs):
            nonlocal changed
            if not changed:
                changed = True
                if operation == "add":
                    left.add_edge(1, 2)
                else:
                    left.remove_edge(1, 2)
            return 0 if len(attrs) == 2 else 1

        result = _call_edit_protocol(
            module, name, left, right, selected_route, **{callback_name: cost}
        )
        if name in ("optimize_edit_paths", "optimize_graph_edit_distance"):
            assert not changed
        value = _edit_cost_with_script_checks(name, result, left, right)
        assert changed
        return value, list(left.edges), list(right.edges)

    expected = run(nx, "reference")
    actual = run(fnx if route == "direct" else nx, route)
    assert actual == expected
    assert expected[0] == (1 if operation == "add" else 0)


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["direct", "cold", "warm"])
def test_edit_costs_use_the_edge_view_not_get_edge_data(
    name, graph_type, route, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(module, selected_route):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        left.add_edge(0, 1, cost=3)
        right.add_nodes_from([0, 1])
        if selected_route == "warm":
            _prime_edit_protocol_cache(left, right)
            selected_route = "cold"  # Invoke through the already populated cache.
        expected_attrs = next(iter(left.edges(data=True)))[-1]
        left.get_edge_data = lambda *args, **kwargs: {"cost": 7}

        def cost(attrs):
            assert attrs is expected_attrs
            return attrs["cost"]

        result = _call_edit_protocol(
            module, name, left, right, selected_route, edge_del_cost=cost
        )
        return _backend_edit_cost(name, result)

    assert run(fnx if route == "direct" else nx, route) == run(nx, "reference") == 3


@pytest.mark.parametrize("name", ["graph_edit_distance", "optimize_edit_paths"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["direct", "cold", "warm"])
@pytest.mark.parametrize("edgeless", [False, True])
def test_edit_roots_exclude_impossible_costs_and_preserve_setup_order(
    name, graph_type, route, edgeless, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)

    def run(module, selected_route):
        left, right = getattr(module, graph_type)(), getattr(module, graph_type)()
        for graph in (left, right):
            graph.add_nodes_from([(0, {"label": "root"}), (1, {"label": "other"})])
            if not edgeless:
                graph.add_edge(0, 1)
        events = []

        def substitution(a, b):
            assert (a["label"] == "root") == (b["label"] == "root")
            events.append(("sub", a["label"], b["label"]))
            return 1 if a["label"] == "root" else 0

        def deletion(a):
            assert a["label"] != "root"
            events.append(("del", a["label"]))
            return 1

        def insertion(b):
            assert b["label"] != "root"
            events.append(("ins", b["label"]))
            return 1

        result = _call_edit_protocol(
            module, name, left, right, selected_route, roots=(0, 0),
            node_subst_cost=substitution, node_del_cost=deletion, node_ins_cost=insertion,
        )
        return _backend_edit_cost(name, result), events

    expected = run(nx, "reference")
    actual = run(fnx if route == "direct" else nx, route)
    assert actual == expected == (1, [
        ("sub", "other", "other"), ("sub", "root", "root"),
        ("del", "other"), ("ins", "other"),
    ])


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_edit_search_captures_the_node_view_instead_of_graph_iteration(graph_type):
    class SelectedIterator(getattr(nx, graph_type)):
        def __iter__(self):
            return iter((0, 1))

    left, right = SelectedIterator(), SelectedIterator()
    for graph in (left, right):
        graph.add_edges_from([(0, 1), (1, 2)])
    options = {"node_subst_cost": lambda a, b: 0}
    assert fnx.graph_edit_distance(left, right, **options) == nx.graph_edit_distance(
        left, right, backend="networkx", **options
    ) == 0


@pytest.mark.parametrize("edgeless", [False, True])
def test_edit_scripts_retain_the_supplied_root_objects(edgeless):
    class Node:
        def __init__(self, value):
            self.value = value

        def __hash__(self):
            return hash(self.value)

        def __eq__(self, other):
            return isinstance(other, Node) and self.value == other.value

    for module in (nx, fnx):
        left, right = module.Graph(), module.Graph()
        stored_left, stored_right = Node("left"), Node("right")
        left.add_node(stored_left)
        right.add_node(stored_right)
        if not edgeless:
            left.add_edge(stored_left, "leaf")
            right.add_edge(stored_right, "leaf")
        root_left, root_right = Node("left"), Node("right")
        paths = module.optimize_edit_paths(left, right, roots=(root_left, root_right))
        nodes, edges, value = next(paths)
        assert value == 0
        assert any(a is root_left and b is root_right for a, b in nodes)
        paths.close()


@pytest.mark.parametrize("name", _EDIT_BACKEND_APIS)
@pytest.mark.parametrize("route", ["direct", "cold", "warm"])
@pytest.mark.parametrize("callback_name", ["node_subst_cost", "edge_subst_cost"])
def test_edit_callback_not_implemented_exception_is_not_backend_fallback(
    name, route, callback_name, monkeypatch
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    module = fnx if route == "direct" else nx
    left, right = module.path_graph(2), module.path_graph(2)
    error = nx.NetworkXNotImplemented("edit-cost provider refused")

    def reject(*attrs):
        raise error

    with pytest.raises(nx.NetworkXNotImplemented) as caught:
        result = _call_edit_protocol(
            module, name, left, right, route, **{callback_name: reject}
        )
        _backend_edit_cost(name, result)
    assert caught.value is error
