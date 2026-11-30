"""NetworkX conformance for the planarity algorithm family.

No existing conformance test for planarity; the implementations
``is_planar``, ``check_planarity``, ``check_planarity_recursive``, and
``planar_layout`` are sensitive LR-planarity algorithms with subtle
embedding bookkeeping, so a broad differential test is warranted.

Asserts:

- ``is_planar`` and ``check_planarity`` (and the recursive variant)
  agree with NetworkX on a wide fixture set covering K_n
  (planar iff n ≤ 4), C_n / P_n / S_n (always planar), K_{m,n}
  (planar iff min(m,n) ≤ 2), Petersen (non-planar), 3-cube (planar),
  and 16 ``gnp_random_graph`` instances with seeds chosen so the
  set has both planar and non-planar samples.
- The boolean from ``is_planar(G)`` agrees with the boolean from
  ``check_planarity(G)``.
- When the graph IS planar, the embedding returned is itself
  planar (round-trip check).
- ``check_planarity(G, counterexample=True)`` returns the same
  K_5 / K_{3,3} subgraph in both libraries when the graph is
  non-planar.
- ``planar_layout(G)`` succeeds on every planar fixture and produces
  a position dict keyed by exactly the input nodes (we don't compare
  raw coordinates since the algorithm has internal randomness in
  some NX versions).
"""

from __future__ import annotations

import importlib
import itertools
import warnings

import pytest
import networkx as nx
from networkx.algorithms.planarity import (
    check_planarity_recursive as _nx_check_planarity_recursive,
)

import franken_networkx as fnx
from franken_networkx.backend import backend_interface, get_backend_info


def test_planarity_module_public_surface_matches_networkx():
    module = importlib.import_module("franken_networkx.planarity")
    expected = importlib.import_module("networkx.algorithms.planarity")

    assert set(module.__all__) == set(expected.__all__)


@pytest.mark.parametrize("name", ("is_planar", "check_planarity"))
def test_planarity_module_routes_root_checks_through_fnx(monkeypatch, name):
    module = importlib.import_module("franken_networkx.planarity")
    algorithms_module = importlib.import_module("franken_networkx.algorithms.planarity")
    marker = object()

    def sentinel(*args, **kwargs):
        return marker, args, kwargs

    monkeypatch.setattr(fnx, name, sentinel)

    if name == "is_planar":
        expected = (marker, ("graph",), {})
        assert module.is_planar("graph") == expected
        assert algorithms_module.is_planar("graph") == expected
    else:
        expected = (marker, ("graph",), {"counterexample": True})
        assert module.check_planarity("graph", counterexample=True) == expected
        assert algorithms_module.check_planarity("graph", counterexample=True) == expected


@pytest.mark.parametrize("name", ("is_planar", "check_planarity"))
def test_planarity_module_root_checks_are_not_networkx_versions(name):
    module = importlib.import_module("franken_networkx.planarity")
    expected = importlib.import_module("networkx.algorithms.planarity")

    assert getattr(module, name) is not getattr(expected, name)


def _pair(edges, nodes=None):
    fg = fnx.Graph()
    ng = nx.Graph()
    if nodes is not None:
        fg.add_nodes_from(nodes)
        ng.add_nodes_from(nodes)
    for u, v in edges:
        fg.add_edge(u, v)
        ng.add_edge(u, v)
    return fg, ng


# ---------------------------------------------------------------------------
# Hand-picked classifications
# ---------------------------------------------------------------------------


PLANAR_FIXTURES = [
    ("empty", [], []),
    ("single", [], [0]),
    ("two_isolated", [], [0, 1]),
    ("K_1", [], [0]),
    ("K_2", [(0, 1)], [0, 1]),
    ("K_3", list(itertools.combinations(range(3), 2)), list(range(3))),
    ("K_4", list(itertools.combinations(range(4), 2)), list(range(4))),
    *[(f"C_{n}",
       [(i, (i + 1) % n) for i in range(n)],
       list(range(n))) for n in range(3, 9)],
    *[(f"P_{n}",
       list(zip(range(n - 1), range(1, n))),
       list(range(n))) for n in range(2, 9)],
    *[(f"S_{n}",
       [(0, i) for i in range(1, n + 1)],
       list(range(n + 1))) for n in range(1, 7)],
    ("K_2_3", list(nx.complete_bipartite_graph(2, 3).edges()),
     list(nx.complete_bipartite_graph(2, 3).nodes())),
    ("K_2_4", list(nx.complete_bipartite_graph(2, 4).edges()),
     list(nx.complete_bipartite_graph(2, 4).nodes())),
    ("K_2_5", list(nx.complete_bipartite_graph(2, 5).edges()),
     list(nx.complete_bipartite_graph(2, 5).nodes())),
    ("hypercube_2", list(nx.hypercube_graph(2).edges()),
     list(nx.hypercube_graph(2).nodes())),
    ("hypercube_3", list(nx.hypercube_graph(3).edges()),
     list(nx.hypercube_graph(3).nodes())),
    ("disjoint_K3_K3",
     [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3)],
     list(range(6))),
    ("two_triangles_share_edge",
     [(0, 1), (1, 2), (2, 0), (1, 3), (2, 3)],
     list(range(4))),
]


NON_PLANAR_FIXTURES = [
    ("K_5", list(itertools.combinations(range(5), 2)), list(range(5))),
    ("K_6", list(itertools.combinations(range(6), 2)), list(range(6))),
    ("K_7", list(itertools.combinations(range(7), 2)), list(range(7))),
    ("K_3_3", list(nx.complete_bipartite_graph(3, 3).edges()),
     list(nx.complete_bipartite_graph(3, 3).nodes())),
    ("K_3_4", list(nx.complete_bipartite_graph(3, 4).edges()),
     list(nx.complete_bipartite_graph(3, 4).nodes())),
    ("K_4_4", list(nx.complete_bipartite_graph(4, 4).edges()),
     list(nx.complete_bipartite_graph(4, 4).nodes())),
    ("petersen", list(nx.petersen_graph().edges()),
     list(nx.petersen_graph().nodes())),
]


def _random_fixtures():
    """gnp randoms — seeds chosen to cover both planar and non-planar
    cases empirically."""
    out = []
    for n, p, seed in [
        (8, 0.2, 1), (8, 0.3, 2), (10, 0.2, 3), (10, 0.3, 4),
        (12, 0.2, 5), (12, 0.3, 6), (15, 0.15, 7), (15, 0.2, 8),
        (15, 0.3, 9), (20, 0.1, 10), (20, 0.15, 11), (20, 0.2, 12),
        (25, 0.1, 13), (25, 0.15, 14), (30, 0.08, 15), (30, 0.12, 16),
    ]:
        gnp = nx.gnp_random_graph(n, p, seed=seed)
        out.append((f"gnp_n{n}_p{p}_s{seed}",
                    list(gnp.edges()), list(range(n))))
    return out


RANDOM_FIXTURES = _random_fixtures()
ALL_FIXTURES = PLANAR_FIXTURES + NON_PLANAR_FIXTURES + RANDOM_FIXTURES


# ---------------------------------------------------------------------------
# is_planar
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", ALL_FIXTURES,
                         ids=[fx[0] for fx in ALL_FIXTURES])
def test_is_planar_matches_networkx(name, edges, nodes):
    fg, ng = _pair(edges, nodes)
    assert fnx.is_planar(fg) == nx.is_planar(ng)


@pytest.mark.parametrize("name,edges,nodes", PLANAR_FIXTURES,
                         ids=[fx[0] for fx in PLANAR_FIXTURES])
def test_known_planar_fixtures_are_planar(name, edges, nodes):
    fg, _ = _pair(edges, nodes)
    assert fnx.is_planar(fg) is True, f"{name} should be planar"


@pytest.mark.parametrize("name,edges,nodes", NON_PLANAR_FIXTURES,
                         ids=[fx[0] for fx in NON_PLANAR_FIXTURES])
def test_known_non_planar_fixtures_are_not_planar(name, edges, nodes):
    fg, _ = _pair(edges, nodes)
    assert fnx.is_planar(fg) is False, f"{name} should be non-planar"


# ---------------------------------------------------------------------------
# check_planarity (boolean parity + embedding validity)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", ALL_FIXTURES,
                         ids=[fx[0] for fx in ALL_FIXTURES])
def test_check_planarity_boolean_matches_networkx(name, edges, nodes):
    fg, ng = _pair(edges, nodes)
    fr_planar, _ = fnx.check_planarity(fg)
    nr_planar, _ = nx.check_planarity(ng)
    assert fr_planar == nr_planar


@pytest.mark.parametrize("name,edges,nodes", ALL_FIXTURES,
                         ids=[fx[0] for fx in ALL_FIXTURES])
def test_check_planarity_recursive_matches_networkx(name, edges, nodes):
    fg, ng = _pair(edges, nodes)
    fr_planar, _ = fnx.algorithms.planarity.check_planarity_recursive(fg)
    nr_planar, _ = _nx_check_planarity_recursive(ng)
    assert fr_planar == nr_planar


@pytest.mark.parametrize("name,edges,nodes",
                         PLANAR_FIXTURES + RANDOM_FIXTURES,
                         ids=[fx[0] for fx in PLANAR_FIXTURES + RANDOM_FIXTURES])
def test_check_planarity_returns_valid_embedding_when_planar(name, edges, nodes):
    """When planar, the returned embedding must itself be a valid
    planar embedding (round-trip)."""
    fg, _ = _pair(edges, nodes)
    is_planar, emb = fnx.check_planarity(fg)
    if not is_planar:
        return
    if emb is None:
        return  # trivial graphs may return None
    # NX's check_planarity returns a PlanarEmbedding; check_structure
    # raises on invalid embeddings.
    if hasattr(emb, "check_structure"):
        emb.check_structure()


# ---------------------------------------------------------------------------
# is_planar agrees with check_planarity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", ALL_FIXTURES,
                         ids=[fx[0] for fx in ALL_FIXTURES])
def test_is_planar_agrees_with_check_planarity(name, edges, nodes):
    """``is_planar(G)`` must return the same boolean as
    ``check_planarity(G)[0]`` — they're documented to use the same
    LR-planarity test."""
    fg, _ = _pair(edges, nodes)
    is_planar = fnx.is_planar(fg)
    check_result, _ = fnx.check_planarity(fg)
    assert is_planar == check_result, (
        f"{name}: is_planar={is_planar} but check_planarity={check_result}"
    )


# ---------------------------------------------------------------------------
# Counterexample: non-planar input returns a Kuratowski subgraph
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,edges,nodes", NON_PLANAR_FIXTURES,
                         ids=[fx[0] for fx in NON_PLANAR_FIXTURES])
def test_check_planarity_counterexample_matches_networkx(name, edges, nodes):
    fg, ng = _pair(edges, nodes)
    fr_planar, fr_cex = fnx.check_planarity(fg, counterexample=True)
    nr_planar, nr_cex = nx.check_planarity(ng, counterexample=True)

    assert fr_planar == nr_planar is False
    if nr_cex is not None:
        assert fr_cex is not None
        # Edge sets must match — the counterexample is the actual
        # Kuratowski subgraph extracted by the algorithm and is
        # deterministic given the same input.
        assert sorted(fr_cex.edges()) == sorted(nr_cex.edges()), (
            f"{name}: counterexample edges diverged"
        )


# ---------------------------------------------------------------------------
# planar_layout
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,edges,nodes",
    [fx for fx in PLANAR_FIXTURES if len(fx[2]) >= 3],
    ids=[fx[0] for fx in PLANAR_FIXTURES if len(fx[2]) >= 3],
)
def test_planar_layout_returns_position_dict_keyed_by_input_nodes(
    name, edges, nodes,
):
    """``planar_layout`` succeeds on every planar fixture and produces
    a position dict whose keys are exactly the input nodes. We don't
    compare coordinates (the embedding-to-position step has internal
    randomness in some NX versions)."""
    fg, ng = _pair(edges, nodes)
    fr_pos = fnx.planar_layout(fg)
    nr_pos = nx.planar_layout(ng)
    assert set(fr_pos.keys()) == set(ng.nodes())
    assert set(nr_pos.keys()) == set(ng.nodes())


def test_planar_layout_on_non_planar_raises_matching_networkx():
    fg, ng = _pair(list(itertools.combinations(range(5), 2)), list(range(5)))
    with pytest.raises(nx.NetworkXException):
        nx.planar_layout(ng)
    with pytest.raises(fnx.NetworkXException):
        fnx.planar_layout(fg)


# ---------------------------------------------------------------------------
# Extra-edge contract: adding any edge to a maximal planar graph
# (including K_5 / K_{3,3} subdivisions) makes it non-planar
# ---------------------------------------------------------------------------


def test_adding_edge_to_K4_keeps_it_planar():
    """K_4 is planar; remains planar even when we add a pendant."""
    fg, _ = _pair(list(itertools.combinations(range(4), 2)) + [(3, 4)],
                   list(range(5)))
    assert fnx.is_planar(fg) is True


def test_K5_is_non_planar_but_K5_minus_edge_is_planar():
    """Classic Kuratowski boundary: K_5 minus any single edge is
    planar; K_5 itself is not."""
    K5 = list(itertools.combinations(range(5), 2))
    fg_full, _ = _pair(K5, list(range(5)))
    assert fnx.is_planar(fg_full) is False

    fg_minus, _ = _pair(K5[:-1], list(range(5)))  # drop last edge
    assert fnx.is_planar(fg_minus) is True


def test_K33_minus_edge_is_planar():
    K33_edges = list(nx.complete_bipartite_graph(3, 3).edges())
    K33_nodes = list(nx.complete_bipartite_graph(3, 3).nodes())
    fg_full, _ = _pair(K33_edges, K33_nodes)
    assert fnx.is_planar(fg_full) is False

    fg_minus, _ = _pair(K33_edges[:-1], K33_nodes)
    assert fnx.is_planar(fg_minus) is True


def test_native_planarity_certificate_multigraph_digraph_subclass_and_recursive():
    """br-r37-c1-epic-native-algorithms-1g0lj.2: verify native Boyer-Myrvold
    certificate extraction and Kuratowski counterexample parity across
    Graph, MultiGraph, DiGraph, MultiDiGraph, subclasses, and recursive=True.
    """
    import json
    import random
    from pathlib import Path

    class SubGraph(fnx.Graph):
        pass

    class SubMultiGraph(fnx.MultiGraph):
        pass

    records = []
    for cls_name, nx_cls, fnx_cls in [
        ("Graph", nx.Graph, fnx.Graph),
        ("MultiGraph", nx.MultiGraph, fnx.MultiGraph),
        ("DiGraph", nx.DiGraph, fnx.DiGraph),
        ("MultiDiGraph", nx.MultiDiGraph, fnx.MultiDiGraph),
        ("SubGraph", nx.Graph, SubGraph),
        ("SubMultiGraph", nx.MultiGraph, SubMultiGraph),
    ]:
        planar_count = 0
        nonplanar_count = 0
        for seed in range(25):
            rng = random.Random(seed)
            n = rng.randint(4, 9)
            ng = nx_cls()
            ng.add_nodes_from(range(n))
            for _ in range(rng.randint(n, 3 * n)):
                ng.add_edge(rng.randrange(n), rng.randrange(n))
            fg = fnx_cls()
            fg.add_nodes_from(ng.nodes)
            fg.add_edges_from(ng.edges)

            for rec in (False, True):
                for cex in (False, True):
                    p_fnx, cert_fnx = fnx._check_planarity_certificate(
                        fg, counterexample=cex, recursive=rec
                    )
                    if rec:
                        p_nx, cert_nx = _nx_check_planarity_recursive(
                            ng, counterexample=cex
                        )
                    else:
                        p_nx, cert_nx = nx.check_planarity(ng, counterexample=cex)
                    assert p_fnx == p_nx
                    if p_fnx:
                        planar_count += 1
                        assert cert_fnx.get_data() == cert_nx.get_data()
                    elif cex:
                        nonplanar_count += 1
                        assert list(cert_fnx.nodes) == list(cert_nx.nodes)
                        assert list(cert_fnx.edges) == list(cert_nx.edges)
                        cex_rec = fnx.planarity.get_counterexample_recursive(fg)
                        assert list(cex_rec.edges) == list(cert_nx.edges)
        records.append(
            {
                "class": cls_name,
                "planar_verified": planar_count,
                "nonplanar_cex_verified": nonplanar_count,
                "status": "pass",
            }
        )

    out_path = (
        Path(__file__).resolve().parents[2]
        / "artifacts"
        / "conformance"
        / "latest"
        / "planarity_native_certificate_e2e.jsonl"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(json.dumps(r, sort_keys=True) for r in records) + "\n",
        encoding="utf-8",
    )


def _backend_planarity_graph(graph_type, fixture):
    graph = getattr(nx, graph_type)()
    if fixture == "empty":
        edges = []
    elif fixture == "planar":
        graph.add_nodes_from(range(5))
        # This order gives directed and undirected projections the same rows.
        edges = [(0, 1), (0, 3), (1, 2), (2, 3)]
    elif fixture == "K5":
        graph.add_nodes_from(range(5))
        edges = list(itertools.combinations(range(5), 2))
    else:
        graph.add_nodes_from(range(6))
        edges = [(u, v) for u in range(3) for v in range(3, 6)]
    graph.add_edges_from(edges, label="input edge")
    if edges:
        graph.add_edge(0, 0, label="ignored self-loop")
        if graph.is_multigraph():
            graph.add_edge(*edges[0], key="parallel", label="parallel edge")
    graph.graph["label"] = "input graph"
    for node in graph:
        graph.nodes[node]["label"] = f"node {node}"
    return graph


def _backend_planarity_input(graph, route):
    if route == "warm":
        nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if route != "native":
        return graph
    result = getattr(fnx, type(graph).__name__)()
    result.graph.update(graph.graph)
    result.add_nodes_from(graph.nodes(data=True))
    if graph.is_multigraph():
        result.add_edges_from(graph.edges(keys=True, data=True))
    else:
        result.add_edges_from(graph.edges(data=True))
    return result


def _planarity_input_state(graph):
    edges = (
        graph.edges(keys=True, data=True)
        if graph.is_multigraph() else graph.edges(data=True)
    )
    return (
        dict(graph.graph),
        [(node, dict(attrs)) for node, attrs in graph.nodes(data=True)],
        [(edge[:-1], dict(edge[-1])) for edge in edges],
    )


@pytest.mark.parametrize("name", ["check_planarity", "check_planarity_recursive"])
def test_backend_registers_planarity_certificate_queries(name):
    graph = nx.cycle_graph(4)
    assert name in get_backend_info()["functions"]
    assert backend_interface.can_run(name, (graph,), {"counterexample": True})
    assert backend_interface.can_run(name, (), {"G": graph, "counterexample": False})
    assert not backend_interface.can_run(name, (), {})
    with pytest.raises(TypeError):
        getattr(backend_interface, name)(graph, unknown_option=True)
    assert not hasattr(fnx, "check_planarity_recursive")


@pytest.mark.parametrize("name", ["check_planarity", "check_planarity_recursive"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["cold", "warm", "native"])
@pytest.mark.parametrize("fixture,counterexample", [
    ("empty", False), ("planar", True), ("K5", False), ("K5", True), ("K33", True),
])
def test_backend_planarity_keeps_native_embeddings_and_certificates(
    monkeypatch, name, graph_type, route, fixture, counterexample
):
    reference = _backend_planarity_graph(graph_type, fixture)
    algorithm = (
        nx.check_planarity if name == "check_planarity"
        else _nx_check_planarity_recursive
    )
    expected_planar, expected_certificate = algorithm(
        reference, counterexample=counterexample, backend="networkx"
    )
    graph = _backend_planarity_input(reference.copy(), route)
    before = _planarity_input_state(graph)

    def no_networkx_search(*args, **kwargs):
        pytest.fail("Backend certificate query must use the native planarity kernel")

    monkeypatch.setattr(nx.algorithms.planarity, "LRPlanarity", no_networkx_search)
    result = algorithm(G=graph, counterexample=counterexample, backend="franken_networkx")
    planar, certificate = result
    assert planar is expected_planar
    assert _planarity_input_state(graph) == before

    if planar:
        assert isinstance(certificate, nx.PlanarEmbedding)
        certificate.check_structure()
        assert certificate.get_data() == expected_certificate.get_data()
        for node in certificate:
            assert list(certificate.neighbors_cw_order(node)) == list(
                expected_certificate.neighbors_cw_order(node)
            )
        for u, v in certificate.edges():
            assert certificate.traverse_face(u, v) == expected_certificate.traverse_face(u, v)
        assert backend_interface.convert_to_nx(result, name=name) is result
    elif counterexample:
        expected_type = nx.Graph if name == "check_planarity_recursive" else fnx.Graph
        assert type(certificate) is expected_type
        assert list(certificate.nodes) == list(expected_certificate.nodes)
        assert list(certificate.edges) == list(expected_certificate.edges)
        assert _planarity_input_state(certificate) == _planarity_input_state(expected_certificate)
        converted = backend_interface.convert_to_nx(result, name=name)
        assert type(converted[1]) is nx.Graph
        assert _planarity_input_state(converted[1]) == _planarity_input_state(expected_certificate)
    else:
        assert certificate is None


@pytest.mark.parametrize("name", ["check_planarity", "check_planarity_recursive"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_backend_planarity_rechecks_filtered_topology_after_cached_conversion(name, graph_type):
    graph = _backend_planarity_graph(graph_type, "K5")
    hidden = {frozenset((3, 4))}
    view = nx.subgraph_view(
        graph, filter_edge=lambda u, v, *key: frozenset((u, v)) not in hidden
    )
    algorithm = (
        nx.check_planarity if name == "check_planarity"
        else _nx_check_planarity_recursive
    )
    assert algorithm(view, backend="networkx")[0] is True
    nx.convert_node_labels_to_integers(view, backend="franken_networkx")
    assert view.__networkx_cache__["backends"]["franken_networkx"]
    hidden.clear()
    expected = algorithm(view, counterexample=True, backend="networkx")
    actual = algorithm(view, counterexample=True, backend="franken_networkx")
    assert actual[0] is expected[0] is False
    assert list(actual[1].nodes) == list(expected[1].nodes)
    assert list(actual[1].edges) == list(expected[1].edges)


@pytest.mark.parametrize("name", ["check_planarity", "check_planarity_recursive"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("route", ["direct", "backend"])
@pytest.mark.parametrize("fixture,counterexample", [
    ("planar", True), ("K5", False), ("K5", True),
])
def test_planarity_certificates_use_assigned_native_stores(
    name, graph_type, route, fixture, counterexample
):
    reference = _backend_planarity_graph(graph_type, fixture)
    # Leave the native core with the opposite planarity classification. The
    # assigned dictionaries below are the graph's authoritative topology.
    stale_fixture = "K5" if fixture == "planar" else "planar"
    graph = _backend_planarity_input(
        _backend_planarity_graph(graph_type, stale_fixture), "native"
    )
    graph._node = reference._node
    graph._adj = reference._adj
    if reference.is_directed():
        graph._succ = reference._succ
        graph._pred = reference._pred
    before = _planarity_input_state(graph)

    oracle = (
        nx.check_planarity if name == "check_planarity"
        else _nx_check_planarity_recursive
    )
    expected_planar, expected_certificate = oracle(
        reference, counterexample=counterexample, backend="networkx"
    )
    if route == "direct":
        planar, certificate = getattr(fnx.planarity, name)(
            graph, counterexample=counterexample
        )
    else:
        planar, certificate = oracle(
            graph, counterexample=counterexample, backend="franken_networkx"
        )

    assert planar is expected_planar
    assert _planarity_input_state(graph) == before
    assert graph._node is reference._node
    assert graph._adj is reference._adj
    if reference.is_directed():
        assert graph._succ is reference._succ
        assert graph._pred is reference._pred
    if planar:
        assert type(certificate) is nx.PlanarEmbedding
        certificate.check_structure()
        assert certificate.get_data() == expected_certificate.get_data()
    elif counterexample:
        expected_type = nx.Graph if name == "check_planarity_recursive" else fnx.Graph
        assert type(certificate) is expected_type
        assert list(certificate.nodes) == list(expected_certificate.nodes)
        assert list(certificate.edges) == list(expected_certificate.edges)
    else:
        assert certificate is None
