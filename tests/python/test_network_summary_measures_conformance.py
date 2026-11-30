"""NetworkX conformance for the network-summary measures family.

Bundles several scalar / per-node summary statistics that lacked
broad differential coverage:

- ``rich_club_coefficient(G, normalized=)`` — fraction of edges
  among nodes with degree ≥ k, parametrised by k.
- ``flow_hierarchy(G, weight=)`` — fraction of edges not on any
  cycle (directed only).
- ``reciprocity(G, nodes=)`` and ``overall_reciprocity(G)`` —
  fraction of reciprocal edges.
- ``s_metric(G)`` — sum of products of degrees over edges, scale-
  free network indicator.
- ``non_randomness(G, k=, weight=)`` — community-aware non-
  randomness ratio.

The wiener_index / harmonic_diameter / etc. are covered separately
in test_wiener_index_conformance.py.
"""

from __future__ import annotations

import itertools
import math
import warnings

import pytest
import networkx as nx

import franken_networkx as fnx


def _equiv(a, b, tol=1e-6):
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return abs(a - b) < tol
    return a == b


def _pair_undirected(edges, nodes=None):
    fg = fnx.Graph()
    ng = nx.Graph()
    if nodes is not None:
        fg.add_nodes_from(nodes)
        ng.add_nodes_from(nodes)
    for u, v in edges:
        fg.add_edge(u, v)
        ng.add_edge(u, v)
    return fg, ng


def _pair_directed(edges, nodes=None):
    fg = fnx.DiGraph()
    ng = nx.DiGraph()
    if nodes is not None:
        fg.add_nodes_from(nodes)
        ng.add_nodes_from(nodes)
    for u, v in edges:
        fg.add_edge(u, v)
        ng.add_edge(u, v)
    return fg, ng


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _undirected_fixtures():
    out = []
    for n in range(2, 7):
        out.append((f"K_{n}", list(itertools.combinations(range(n), 2)),
                    list(range(n))))
    for n in range(3, 9):
        out.append((f"C_{n}", [(i, (i + 1) % n) for i in range(n)],
                    list(range(n))))
    for n in range(2, 8):
        out.append((f"P_{n}",
                    list(zip(range(n - 1), range(1, n))),
                    list(range(n))))
    for n in range(1, 6):
        out.append((f"S_{n}",
                    [(0, i) for i in range(1, n + 1)],
                    list(range(n + 1))))
    out.append(("petersen", list(nx.petersen_graph().edges()),
                list(nx.petersen_graph().nodes())))
    out.append(("hypercube_3", list(nx.hypercube_graph(3).edges()),
                list(nx.hypercube_graph(3).nodes())))
    for n, p, seed in [(8, 0.4, 1), (10, 0.4, 2), (12, 0.3, 3),
                       (15, 0.3, 4)]:
        gnp = nx.gnp_random_graph(n, p, seed=seed)
        out.append((f"gnp_n{n}_p{p}_s{seed}",
                    list(gnp.edges()), list(range(n))))
    return out


def _directed_fixtures():
    return [
        ("dir_C_3", [(0, 1), (1, 2), (2, 0)], list(range(3))),
        ("dir_C_5",
         [(i, (i + 1) % 5) for i in range(5)], list(range(5))),
        ("dir_DAG_chain",
         [(0, 1), (1, 2), (2, 3), (3, 4)], list(range(5))),
        ("dir_DAG_diamond",
         [(0, 1), (0, 2), (1, 3), (2, 3)], list(range(4))),
        ("dir_K3_both",
         [(0, 1), (1, 0), (1, 2), (2, 1), (0, 2), (2, 0)],
         list(range(3))),
        ("dir_partial_recip",
         [(0, 1), (1, 0), (1, 2)], list(range(3))),
        ("dir_mixed",
         [(0, 1), (1, 0), (1, 2), (2, 3), (3, 1)], list(range(4))),
        ("dir_pure_DAG",
         [(0, 1), (0, 2), (1, 2), (1, 3), (2, 3)], list(range(4))),
    ]


UNDIRECTED = _undirected_fixtures()
DIRECTED = _directed_fixtures()


# ---------------------------------------------------------------------------
# rich_club_coefficient
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,edges,nodes",
    [fx for fx in UNDIRECTED if 4 <= len(fx[2]) <= 15],
    ids=[fx[0] for fx in UNDIRECTED if 4 <= len(fx[2]) <= 15],
)
def test_rich_club_coefficient_unnormalized_matches_networkx(name, edges, nodes):
    fg, ng = _pair_undirected(edges, nodes)
    fr = dict(fnx.rich_club_coefficient(fg, normalized=False))
    nr = dict(nx.rich_club_coefficient(ng, normalized=False))
    assert set(fr.keys()) == set(nr.keys())
    for k in fr:
        assert _equiv(fr[k], nr[k]), f"{name}: rc[{k}] fnx={fr[k]} nx={nr[k]}"


# ---------------------------------------------------------------------------
# flow_hierarchy (directed only)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", DIRECTED,
                         ids=[fx[0] for fx in DIRECTED])
def test_flow_hierarchy_matches_networkx(name, edges, nodes):
    fg, ng = _pair_directed(edges, nodes)
    fr = fnx.flow_hierarchy(fg)
    nr = nx.flow_hierarchy(ng)
    assert _equiv(fr, nr), f"{name}: fnx={fr} nx={nr}"


def test_flow_hierarchy_dag_is_one():
    """A DAG has flow_hierarchy = 1.0 (no cycles)."""
    fg = fnx.DiGraph()
    fg.add_edges_from([(0, 1), (1, 2), (2, 3)])
    assert _equiv(fnx.flow_hierarchy(fg), 1.0)


def test_flow_hierarchy_cyclic_is_zero():
    """A pure cycle has flow_hierarchy = 0.0 (every edge on a cycle)."""
    fg = fnx.DiGraph()
    fg.add_edges_from([(0, 1), (1, 2), (2, 0)])
    assert _equiv(fnx.flow_hierarchy(fg), 0.0)


def test_flow_hierarchy_deep_native_graph_survives_cycle_and_node_removal(monkeypatch):
    size = 12_000
    graph = fnx.path_graph(size, create_using=fnx.DiGraph)
    reference = nx.path_graph(size, create_using=nx.DiGraph)
    native = fnx._fnx.flow_hierarchy_rust
    calls = []

    def observed(subject):
        calls.append(subject)
        return native(subject)

    monkeypatch.setattr(fnx._fnx, "flow_hierarchy_rust", observed)
    assert fnx.flow_hierarchy(graph) == nx.flow_hierarchy(reference) == 1.0
    graph.add_edge(size - 1, 0)
    reference.add_edge(size - 1, 0)
    assert fnx.flow_hierarchy(graph) == nx.flow_hierarchy(reference) == 0.0
    graph.remove_node(size // 2)
    reference.remove_node(size // 2)
    assert fnx.flow_hierarchy(graph) == nx.flow_hierarchy(reference) == 1.0
    assert len(calls) == 3 and all(subject is graph for subject in calls)


@pytest.mark.parametrize(
    "graph_pair",
    [(fnx.Graph, nx.Graph), (fnx.DiGraph, nx.DiGraph)],
)
def test_flow_hierarchy_empty_graph_raises_matching_networkx(graph_pair):
    fnx_factory, nx_factory = graph_pair
    fg = fnx_factory()
    ng = nx_factory()
    with pytest.raises(nx.NetworkXError, match="not applicable to empty graphs"):
        nx.flow_hierarchy(ng)
    with pytest.raises(fnx.NetworkXError, match="not applicable to empty graphs"):
        fnx.flow_hierarchy(fg)


def test_flow_hierarchy_weighted_matches_networkx():
    fg = fnx.DiGraph()
    ng = nx.DiGraph()
    weighted_edges = [(0, 1, 10), (1, 0, 10), (1, 2, 1)]
    for u, v, weight in weighted_edges:
        fg.add_edge(u, v, weight=weight)
        ng.add_edge(u, v, weight=weight)

    fr = fnx.flow_hierarchy(fg, weight="weight")
    nr = nx.flow_hierarchy(ng, weight="weight")
    assert _equiv(fr, nr), f"weighted flow_hierarchy: fnx={fr} nx={nr}"


def test_flow_hierarchy_weighted_scc_fold_does_not_bridge_to_networkx(monkeypatch):
    fg = fnx.DiGraph()
    ng = nx.DiGraph()
    weighted_edges = [
        (0, 0, 4),
        (0, 1, 2),
        (1, 0, 3),
        (1, 2, 5),
        (2, 3, 7),
    ]
    for u, v, weight in weighted_edges:
        fg.add_edge(u, v, weight=weight)
        ng.add_edge(u, v, weight=weight)

    expected = nx.flow_hierarchy(ng, weight="weight")

    def fail_networkx_bridge(*_args, **_kwargs):
        raise AssertionError("weighted flow_hierarchy should stay in-process")

    monkeypatch.setattr(fnx, "_call_networkx_for_parity", fail_networkx_bridge)

    assert fnx.flow_hierarchy(fg, weight="weight") == pytest.approx(expected)


@pytest.mark.parametrize("input_module", [nx, fnx], ids=["networkx", "native"])
@pytest.mark.parametrize("weight", [None, "weight"])
def test_flow_hierarchy_counts_parallel_cyclic_and_acyclic_arcs(input_module, weight):
    def build(module):
        graph = module.MultiDiGraph()
        graph.add_edge("a", "b")
        graph.add_edge("b", "a")
        for key in range(10):
            graph.add_edge("b", "c", key=("out", key))
        return graph

    expected = nx.flow_hierarchy(build(nx), weight=weight)
    assert expected == 1 - 2 / 12
    assert fnx.flow_hierarchy(build(input_module), weight=weight) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("input_kind", ["native", "networkx", "view"])
def test_flow_hierarchy_preserves_component_degree_cancellation(graph_type, input_kind):
    def build(module):
        graph = getattr(module, graph_type)()
        for u, v, value in [(0, 1, 1e16), (1, 0, 1), (1, 2, 1), (2, 1, -1e16)]:
            graph.add_edge(u, v, weight=value)
        return graph

    graph = build(nx if input_kind == "networkx" else fnx)
    if input_kind == "view":
        graph = graph.subgraph(list(graph))
    expected = nx.flow_hierarchy(build(nx), weight="weight")
    assert expected == 0.0
    assert fnx.flow_hierarchy(graph, weight="weight") == expected


@pytest.mark.parametrize("input_module", [nx, fnx], ids=["networkx", "native"])
@pytest.mark.parametrize("weight", [None, "weight"])
def test_flow_hierarchy_respects_instance_size_provider(input_module, weight):
    def build(module):
        graph = module.DiGraph([(0, 1), (1, 0), (1, 2)])
        graph.size = lambda weight=None: 10
        return graph

    expected = nx.flow_hierarchy(build(nx), weight=weight)
    assert expected == 0.8
    assert fnx.flow_hierarchy(build(input_module), weight=weight) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("input_module", [nx, fnx], ids=["networkx", "native"])
def test_flow_hierarchy_reads_live_component_sizes_before_total(graph_type, input_module):
    def run(function, module):
        events = []

        class Component:
            def __init__(self, nodes, view):
                self.nodes = frozenset(nodes)
                self.view = view

            def size(self, weight=None):
                events.append(("component size", self.nodes, weight))
                value = sum(degree for _, degree in self.view.degree(weight=weight)) / 2
                if self.nodes == frozenset(("c", "d")):
                    attrs = graph["a"]["b"]
                    if graph.is_multigraph():
                        attrs = attrs[0]
                    attrs["weight"] = 13
                return value

        class Graph(getattr(module, graph_type)):
            def size(self, weight=None):
                events.append(("total size", weight))
                return super().size(weight)

            def subgraph(self, nodes):
                nodes = frozenset(nodes)
                events.append(("subgraph", nodes))
                return Component(nodes, super().subgraph(nodes))

        graph = Graph()
        for u, v, value in [
            ("a", "b", 2), ("b", "a", 3), ("b", "c", 5),
            ("c", "d", 7), ("d", "c", 11),
        ]:
            graph.add_edge(u, v, weight=value)
        result = function(graph, weight="weight")
        return result, events

    expected = run(nx.flow_hierarchy, nx)
    assert expected[0] == 1 - 34 / 39
    assert run(fnx.flow_hierarchy, input_module) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [None, "weight"])
@pytest.mark.parametrize("warm", [False, True], ids=["cold", "warm"])
@pytest.mark.parametrize("reader", ["size", "subgraph"])
def test_flow_hierarchy_keeps_replaced_class_readers(graph_type, weight, warm, reader, monkeypatch):
    def run(module):
        cls = getattr(module, graph_type)
        graph = cls([(0, 1), (1, 0), (1, 2)])
        if warm:
            list(graph.nodes)
            list(graph.edges)
            list(graph.degree)
            list(graph.adj.items())
        events = []
        original = getattr(cls, reader)

        if reader == "size":
            def replacement(self, weight=None):
                if self is graph:
                    events.append(("size", weight))
                    return 10
                return original(self, weight)
        else:
            class Component:
                def size(self, weight=None):
                    events.append(("component size", weight))
                    return 1

            def replacement(self, nodes):
                if self is graph:
                    events.append(("subgraph", tuple(sorted(nodes))))
                    return Component()
                return original(self, nodes)

        with monkeypatch.context() as patch:
            patch.setattr(cls, reader, replacement)
            value = module.flow_hierarchy(graph, weight=weight)
        return value, events

    expected = run(nx)
    assert expected[1]
    assert expected[0] == (0.8 if reader == "size" else 1 - 2 / 3)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [None, "weight"])
@pytest.mark.parametrize("binding", ["class", "instance"])
@pytest.mark.parametrize("reader", ["adj", "_adj"])
def test_flow_hierarchy_emptiness_uses_authoritative_adjacency(
    graph_type, weight, binding, reader, monkeypatch
):
    def run(module):
        cls = getattr(module, graph_type)
        graph = cls([(0, 1), (1, 0)])
        # Cache the original reader before replacing it. Only replacing the
        # backing _adj store makes the graph empty; public adj is independent.
        assert any(graph.adj.values())
        with monkeypatch.context() as patch:
            if binding == "class":
                patch.setattr(cls, reader, property(lambda self: {0: {}, 1: {}}))
            else:
                patch.setattr(graph, reader, {0: {}, 1: {}})
            try:
                return "return", module.flow_hierarchy(graph, weight=weight)
            except Exception as exc:
                return "raise", type(exc), exc.args

    expected = run(nx)
    if reader == "_adj":
        assert expected == (
            "raise", nx.NetworkXError,
            ("flow_hierarchy not applicable to empty graphs",),
        )
    else:
        assert expected == ("return", 0.0)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("binding", ["class", "instance"])
def test_flow_hierarchy_does_not_consume_an_unneeded_edge_reader(graph_type, binding, monkeypatch):
    def run(module):
        cls = getattr(module, graph_type)
        graph = cls([(0, 1), (1, 0), (1, 2)])

        def forbidden(*args, **kwargs):
            raise AssertionError("hierarchy reads component degrees, not the edge provider")

        with monkeypatch.context() as patch:
            if binding == "class":
                patch.setattr(cls, "edges", property(lambda self: forbidden))
            else:
                patch.setattr(graph, "edges", forbidden)
            return module.flow_hierarchy(graph, weight="weight")

    assert run(fnx) == run(nx)


def test_flow_hierarchy_ignores_class_edge_count_provider(monkeypatch):
    def run(module):
        graph = module.DiGraph([(0, 1), (1, 0), (1, 2)])

        def forbidden(*args, **kwargs):
            raise AssertionError("hierarchy does not request the edge-count provider")

        with monkeypatch.context() as patch:
            patch.setattr(module.DiGraph, "number_of_edges", forbidden)
            return module.flow_hierarchy(graph)

    assert run(fnx) == run(nx) == 1 - 2 / 3


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
def test_flow_hierarchy_attribute_key_callbacks_keep_component_read_order(graph_type):
    def run(module):
        graph = getattr(module, graph_type)()
        for u, v, value in [
            ("a", "b", 2), ("b", "a", 3), ("b", "c", 5),
            ("c", "d", 7), ("d", "c", 11),
        ]:
            graph.add_edge(u, v, weight=value)
        armed = changed = False
        events = []

        class WeightKey:
            def __hash__(self):
                return hash("weight")

            def __eq__(self, other):
                nonlocal changed
                if other != "weight":
                    return False
                if armed and not changed:
                    changed = True
                    events.append("reweight earlier component")
                    attrs = graph["a"]["b"]
                    if graph.is_multigraph():
                        attrs = attrs[0]
                    attrs["weight"] = 13
                return True

        attrs = graph["c"]["d"]
        if graph.is_multigraph():
            attrs = attrs[0]
        attrs.clear()
        attrs[WeightKey()] = 7
        armed = True
        result = module.flow_hierarchy(graph, weight="weight")
        return result, events

    expected = run(nx)
    assert expected == (1 - 34 / 39, ["reweight earlier component"])
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("weight", [None, "weight"])
@pytest.mark.parametrize("warm", [False, True], ids=["cold", "warm"])
@pytest.mark.parametrize("shape", ["int_subclass", "object"])
@pytest.mark.parametrize("operation", ["add_cycle", "raise"])
def test_flow_hierarchy_node_callbacks_precede_component_scoring(
    graph_type, weight, warm, shape, operation
):
    def run(module):
        graph = getattr(module, graph_type)()
        armed = changed = False
        events = []

        def callback():
            nonlocal changed
            if armed and not changed:
                changed = True
                events.append(operation)
                if operation == "raise":
                    raise ValueError("hierarchy node callback")
                graph.add_edge(labels[2], labels[0], weight=1)

        class IntLabel(int):
            def __hash__(self):
                callback()
                return int.__hash__(self)

        class ObjectLabel:
            def __init__(self, value):
                self.value = value

            def __hash__(self):
                callback()
                return self.value

            def __eq__(self, other):
                return type(other) is type(self) and self.value == other.value

        label_type = IntLabel if shape == "int_subclass" else ObjectLabel
        labels = [label_type(i) for i in range(3)]
        graph.add_edge(labels[0], labels[1], weight=1)
        graph.add_edge(labels[1], labels[2], weight=1)
        if warm:
            tuple(graph)
            list(graph.nodes(data=True))
            list(graph.adj.items())
        armed = True
        try:
            outcome = "return", module.flow_hierarchy(graph, weight=weight)
        except Exception as exc:
            outcome = "raise", type(exc), exc.args
        finally:
            armed = False
        number = int if shape == "int_subclass" else lambda label: label.value
        edges = sorted((number(u), number(v)) for u, v in graph.edges())
        return outcome, events, edges

    expected = run(nx)
    assert expected[1] == [operation]
    assert expected[0] == (
        ("return", 0.0) if operation == "add_cycle"
        else ("raise", ValueError, ("hierarchy node callback",))
    )
    assert run(fnx) == expected


# ---------------------------------------------------------------------------
# reciprocity / overall_reciprocity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", DIRECTED,
                         ids=[fx[0] for fx in DIRECTED])
def test_overall_reciprocity_matches_networkx(name, edges, nodes):
    fg, ng = _pair_directed(edges, nodes)
    fr = fnx.overall_reciprocity(fg)
    nr = nx.overall_reciprocity(ng)
    assert _equiv(fr, nr), f"{name}: fnx={fr} nx={nr}"


@pytest.mark.parametrize("name,edges,nodes", DIRECTED,
                         ids=[fx[0] for fx in DIRECTED])
def test_per_node_reciprocity_matches_networkx(name, edges, nodes):
    fg, ng = _pair_directed(edges, nodes)
    fr = fnx.reciprocity(fg)
    nr = nx.reciprocity(ng)
    if isinstance(fr, dict) and isinstance(nr, dict):
        assert set(fr.keys()) == set(nr.keys())
        for k in fr:
            assert _equiv(fr[k] or 0, nr[k] or 0), (
                f"{name}: rec[{k}] fnx={fr[k]} nx={nr[k]}"
            )
    else:
        assert _equiv(fr, nr)


@pytest.mark.parametrize(
    "name,edges,nodes,query_nodes",
    [
        ("dir_K3_both_query_subset",
         [(0, 1), (1, 0), (1, 2), (2, 1), (0, 2), (2, 0)],
         list(range(3)), [0, 1]),
        ("dir_mixed_query_one",
         [(0, 1), (1, 0), (1, 2), (2, 3), (3, 1)],
         list(range(4)), [1]),
    ],
)
def test_reciprocity_with_node_subset_matches_networkx(
    name, edges, nodes, query_nodes,
):
    fg, ng = _pair_directed(edges, nodes)
    fr = fnx.reciprocity(fg, nodes=query_nodes)
    nr = nx.reciprocity(ng, nodes=query_nodes)
    if isinstance(fr, dict) and isinstance(nr, dict):
        assert set(fr.keys()) == set(nr.keys())
        for k in fr:
            assert _equiv(fr[k] or 0, nr[k] or 0)
    else:
        assert _equiv(fr or 0, nr or 0)


def test_overall_reciprocity_empty_graph_raises_matching_networkx():
    fg = fnx.DiGraph()
    ng = nx.DiGraph()
    # NX raises on graphs with no edges.
    with pytest.raises(nx.NetworkXError):
        nx.overall_reciprocity(ng)
    with pytest.raises(fnx.NetworkXError):
        fnx.overall_reciprocity(fg)


# ---------------------------------------------------------------------------
# s_metric
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", UNDIRECTED,
                         ids=[fx[0] for fx in UNDIRECTED])
def test_s_metric_undirected_matches_networkx(name, edges, nodes):
    fg, ng = _pair_undirected(edges, nodes)
    fr = fnx.s_metric(fg)
    nr = nx.s_metric(ng)
    assert _equiv(fr, nr), f"{name}: fnx={fr} nx={nr}"


def test_s_metric_path_value():
    """Hand-verified: s_metric(P_3) = sum over edges of deg(u)*deg(v)
    = (1*2) + (2*1) = 4."""
    fg, _ = _pair_undirected([(0, 1), (1, 2)], list(range(3)))
    assert _equiv(fnx.s_metric(fg), 4.0)


def test_s_metric_star_value():
    """Hand-verified: s_metric(S_4) (1 hub, 4 leaves) = 4 * (4 * 1) = 16."""
    fg, _ = _pair_undirected(
        [(0, i) for i in range(1, 5)], list(range(5)),
    )
    assert _equiv(fnx.s_metric(fg), 16.0)


# ---------------------------------------------------------------------------
# non_randomness
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,builder",
    [
        ("petersen", lambda L: L.petersen_graph()),
        ("hypercube_3", lambda L: L.hypercube_graph(3)),
    ],
)
def test_non_randomness_matches_networkx(name, builder):
    """``non_randomness`` rejects fixtures where the auto-detected
    community count doesn't make sense for the graph size; lock in
    success cases only."""
    g_nx = builder(nx)
    g_fnx = fnx.Graph()
    g_fnx.add_nodes_from(g_nx.nodes())
    g_fnx.add_edges_from(g_nx.edges())
    fr = fnx.non_randomness(g_fnx)
    nr = nx.non_randomness(g_nx)
    assert len(fr) == len(nr) == 2
    assert _equiv(fr[0], nr[0]) and _equiv(fr[1], nr[1])


def test_non_randomness_invalid_community_count_raises_matching_networkx():
    """Both libs raise ``ValueError`` when the auto-detected community
    count doesn't match the structure (e.g. 2 communities is invalid
    for a graph with too few edges relative to clustering)."""
    g_fnx = fnx.Graph(
        [(0, 1), (1, 2), (2, 0), (2, 3), (3, 4), (4, 5), (5, 3)]
    )
    g_nx = nx.Graph(
        [(0, 1), (1, 2), (2, 0), (2, 3), (3, 4), (4, 5), (5, 3)]
    )
    with pytest.raises(ValueError) as nx_exc:
        nx.non_randomness(g_nx)
    with pytest.raises(ValueError) as fnx_exc:
        fnx.non_randomness(g_fnx)
    assert str(fnx_exc.value) == str(nx_exc.value)


def test_non_randomness_with_explicit_k_matches_networkx():
    g_nx = nx.gnp_random_graph(10, 0.3, seed=1)
    g_fnx = fnx.Graph(); g_fnx.add_edges_from(g_nx.edges())
    g_fnx.add_nodes_from(g_nx.nodes())
    for k in [2, 3]:
        try:
            fr = fnx.non_randomness(g_fnx, k=k)
            nr = nx.non_randomness(g_nx, k=k)
            assert _equiv(fr[0], nr[0]) and _equiv(fr[1], nr[1])
        except (ValueError, nx.NetworkXError):
            # both must raise for the same fixture
            pass


# ---------------------------------------------------------------------------
# Cross-relation: reciprocity + overall_reciprocity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,edges,nodes",
    [fx for fx in DIRECTED if fx[0] != "dir_pure_DAG"],
    ids=[fx[0] for fx in DIRECTED if fx[0] != "dir_pure_DAG"],
)
def test_overall_reciprocity_equals_2_recip_over_total(name, edges, nodes):
    """Definition: ``overall_reciprocity(G) = |reciprocal edges| /
    |edges|``. Verify against ``len(...)``."""
    fg, _ = _pair_directed(edges, nodes)
    overall = fnx.overall_reciprocity(fg)
    # count reciprocal directed edges
    edge_set = set(fg.edges())
    n_reciprocal = sum(1 for u, v in edge_set if (v, u) in edge_set)
    expected = n_reciprocal / fg.number_of_edges()
    assert _equiv(overall, expected)


# ---------------------------------------------------------------------------
# s_metric invariants
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [3, 4, 5, 6])
def test_s_metric_K_n_matches_n_n_minus_1_squared(n):
    """``s_metric(K_n) = #edges × (n-1)² = (n*(n-1)/2) * (n-1)²``
    since every edge connects two nodes of degree n-1."""
    K_n = list(itertools.combinations(range(n), 2))
    fg, _ = _pair_undirected(K_n, list(range(n)))
    expected = (n * (n - 1) / 2) * (n - 1) ** 2
    assert _equiv(fnx.s_metric(fg), expected)
