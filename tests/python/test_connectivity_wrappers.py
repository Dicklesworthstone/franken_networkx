"""br-r37-c1-c1gz0: node/edge_connectivity disconnected short-circuit parity.

nx's GLOBAL connectivity branch returns 0 for disconnected inputs
(is_weakly_connected for directed, is_connected for undirected) before
any flow computation. The fnx wrappers mirror that natively so
disconnected graphs that would otherwise DELEGATE (self-loops,
multigraphs, flow_func) don't pay the _fnx_to_nx conversion tax
(562x on a disconnected self-loop graph) — and, more importantly,
return the identical value/error surface.
"""

import random

import networkx as nx
import pytest

import franken_networkx as fnx

FNS = ["node_connectivity", "edge_connectivity"]


def _rand(mod, directed, multi, n, m, selfloops, seed=7):
    cls = (
        (mod.MultiDiGraph if multi else mod.DiGraph)
        if directed
        else (mod.MultiGraph if multi else mod.Graph)
    )
    g = cls()
    g.add_nodes_from(range(n))
    r = random.Random(seed)
    for _ in range(m):
        u, v = r.randrange(n), r.randrange(n)
        if not selfloops and u == v:
            continue
        g.add_edge(u, v)
    return g


@pytest.mark.parametrize("fn", FNS)
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("selfloops", [False, True])
def test_disconnected_returns_zero_like_nx(fn, directed, multi, selfloops):
    # sparse: components guaranteed (n=30, m=25)
    gn = _rand(nx, directed, multi, 30, 25, selfloops)
    gf = _rand(fnx, directed, multi, 30, 25, selfloops)
    assert getattr(fnx, fn)(gf) == getattr(nx, fn)(gn) == 0


@pytest.mark.parametrize("fn", FNS)
@pytest.mark.parametrize("directed", [False, True])
def test_connected_values_unchanged(fn, directed):
    gn = _rand(nx, directed, False, 12, 100, False)
    gf = _rand(fnx, directed, False, 12, 100, False)
    expected = getattr(nx, fn)(gn)
    assert getattr(fnx, fn)(gf) == expected
    assert expected > 0


@pytest.mark.parametrize("fn", FNS)
def test_st_pair_on_disconnected_not_short_circuited(fn):
    # local (s, t) connectivity must NOT hit the global short-circuit
    gn = _rand(nx, False, False, 20, 10, False)
    gf = _rand(fnx, False, False, 20, 10, False)
    assert getattr(fnx, fn)(gf, 0, 19) == getattr(nx, fn)(gn, 0, 19)


@pytest.mark.parametrize("fn", FNS)
def test_flow_func_disconnected_returns_zero(fn):
    from networkx.algorithms.flow import edmonds_karp

    gn = _rand(nx, False, False, 20, 8, False)
    gf = _rand(fnx, False, False, 20, 8, False)
    assert (
        getattr(fnx, fn)(gf, flow_func=edmonds_karp)
        == getattr(nx, fn)(gn, flow_func=edmonds_karp)
        == 0
    )


def test_edge_connectivity_cutoff_disconnected():
    gn = _rand(nx, True, False, 20, 8, False)
    gf = _rand(fnx, True, False, 20, 8, False)
    assert fnx.edge_connectivity(gf, cutoff=2) == nx.edge_connectivity(gn, cutoff=2) == 0


@pytest.mark.parametrize("base", [nx.Graph, nx.DiGraph])
@pytest.mark.parametrize("start_empty", [False, True])
def test_global_edge_connectivity_observes_topology_from_edge_provider(base, start_empty):
    class ConnectOnRead(base):
        def edges(self, *args, **kwargs):
            self.add_edge(0, 1)
            if self.is_directed():
                self.add_edge(1, 0)
            return super().edges(*args, **kwargs)

    def run(connectivity):
        graph = ConnectOnRead()
        if not start_empty:
            graph.add_nodes_from([0, 1])
        value = connectivity(graph, flow_func=nx.algorithms.flow.edmonds_karp)
        return value, list(graph.adj[0])

    assert run(fnx.edge_connectivity) == run(nx.edge_connectivity) == (1, [1])


@pytest.mark.parametrize("fn", FNS)
def test_null_graph_still_raises(fn):
    with pytest.raises(fnx.NetworkXPointlessConcept):
        getattr(fnx, fn)(fnx.Graph())


@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("selfloop", [False, True])
def test_edge_connectivity_single_node_digraph_raises_like_nx(multi, selfloop):
    # br-r37-c1-0d8y3: nx's Algorithm 8 wraps to local_edge_connectivity(
    # G, n, n) on a single-node digraph and raises; the Rust path
    # silently returned 0.
    gf = fnx.MultiDiGraph() if multi else fnx.DiGraph()
    gn = nx.MultiDiGraph() if multi else nx.DiGraph()
    gf.add_node(0)
    gn.add_node(0)
    if selfloop:
        gf.add_edge(0, 0)
        gn.add_edge(0, 0)
    with pytest.raises(nx.NetworkXError, match="source and sink are the same node"):
        nx.edge_connectivity(gn)
    with pytest.raises(fnx.NetworkXError, match="source and sink are the same node"):
        fnx.edge_connectivity(gf)
    # node_connectivity is NOT affected (0 plain, 2 with self-loop)
    assert fnx.node_connectivity(gf) == nx.node_connectivity(gn)


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("capacity", [-7, 0, float("nan"), "not a capacity"])
def test_native_edge_connectivity_ignores_user_capacity(graph_class, capacity, monkeypatch):
    from franken_networkx import _fnx

    edges = [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3), (3, 0), (1, 2)]
    expected_graph = getattr(nx, graph_class)()
    graph = getattr(fnx, graph_class)()
    for current in (expected_graph, graph):
        current.add_nodes_from(range(4))
        for source, target in edges:
            current.add_edge(source, target, capacity=capacity)
            if current.is_multigraph():
                current.add_edge(source, target, capacity=1000)
        current.add_edge(0, 0, capacity=capacity)

    expected = nx.edge_connectivity(expected_graph, 0, 3)
    # The old native binding treated arbitrary capacities as edge counts.
    assert _fnx.edge_connectivity(graph, 0, 3) == expected == 3
    assert _fnx.edge_connectivity(graph, 0, 3, cutoff=1) == 1

    def no_auxiliary(*args, **kwargs):
        raise AssertionError("passive local edge connectivity built a Python auxiliary")

    monkeypatch.setitem(
        fnx.edge_connectivity.__globals__,
        "_build_auxiliary_edge_connectivity_fast",
        no_auxiliary,
    )
    assert fnx.edge_connectivity(graph, 0, 3) == expected


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("cutoff", [-10, 0, 1, 2, 100, 10**200])
def test_native_local_edge_connectivity_bounds_integer_cutoff(graph_class, cutoff, monkeypatch):
    edges = [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3)]
    graph = getattr(fnx, graph_class)(edges)
    expected_graph = getattr(nx, graph_class)(edges)
    namespace = fnx.edge_connectivity.__globals__
    raw = namespace["_raw_edge_connectivity"]
    calls = []

    def native(current, source=None, target=None, cutoff=None):
        calls.append(cutoff)
        return raw(current, source, target, cutoff=cutoff)

    monkeypatch.setitem(namespace, "_raw_edge_connectivity", native)
    result = fnx.edge_connectivity(graph, 0, 3, cutoff=cutoff)
    assert result == nx.edge_connectivity(expected_graph, 0, 3, cutoff=cutoff)
    assert type(result) is int
    assert calls == [max(0, min(cutoff, len(graph)))]


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiDiGraph"])
def test_native_global_edge_connectivity_avoids_python_auxiliary(graph_class, monkeypatch):
    # Two dense regions joined by a thin cut exercise the global sweep beyond
    # degree bounds. Directed queries must retain both cut orientations.
    edges = [
        (0, 1), (1, 0), (0, 2), (2, 0), (1, 2), (2, 1),
        (3, 4), (4, 3), (3, 5), (5, 3), (4, 5), (5, 4),
        (2, 3), (3, 2),
    ]
    graph = getattr(fnx, graph_class)(edges)
    expected_graph = getattr(nx, graph_class)(edges)
    if graph.is_multigraph():
        graph.add_edges_from(edges)
        expected_graph.add_edges_from(edges)
    if graph.is_directed():
        graph.add_edge(0, 0)
        expected_graph.add_edge(0, 0)

    def no_auxiliary(*args, **kwargs):
        raise AssertionError("passive global edge connectivity built a Python auxiliary")

    monkeypatch.setitem(
        fnx.edge_connectivity.__globals__,
        "_build_auxiliary_edge_connectivity_fast",
        no_auxiliary,
    )
    assert fnx.edge_connectivity(graph) == nx.edge_connectivity(expected_graph) == 1


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_native_local_edge_connectivity_equal_numeric_keys(graph_class):
    edges = [(0, 1), (1, 2), (0, 2)]
    graph = getattr(fnx, graph_class)(edges)
    expected_graph = getattr(nx, graph_class)(edges)
    assert fnx.edge_connectivity(graph, 0.0, 2 + 0j) == nx.edge_connectivity(
        expected_graph, 0.0, 2 + 0j
    )
    with pytest.raises(fnx.NetworkXError, match="source and sink are the same node"):
        fnx.edge_connectivity(graph, 1, True, cutoff=0)


@pytest.mark.parametrize("graph_class", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("selfloops", [False, True])
def test_global_edge_connectivity_preserves_degree_shortcut(graph_class, selfloops, monkeypatch):
    graph = getattr(fnx, graph_class)([(0, 1), (1, 2), (2, 0)])
    expected_graph = getattr(nx, graph_class)([(0, 1), (1, 2), (2, 0)])
    if graph.is_multigraph():
        for current in (graph, expected_graph):
            current.add_edges_from([(0, 1), (1, 2), (2, 0)])
    if selfloops:
        for current in (graph, expected_graph):
            current.add_edges_from((node, node) for node in range(3))
    if graph.is_multigraph() or selfloops:
        def no_native(*args, **kwargs):
            raise AssertionError("global degree convention reached the simple native cut")
        monkeypatch.setitem(fnx.edge_connectivity.__globals__, "_raw_edge_connectivity", no_native)
    assert fnx.edge_connectivity(graph) == nx.edge_connectivity(expected_graph)


@pytest.mark.parametrize("local", [False, True])
def test_edge_connectivity_keeps_noninteger_cutoffs_and_callbacks(local, monkeypatch):
    from decimal import Decimal
    from fractions import Fraction

    graph = fnx.Graph([(0, 1), (1, 2), (2, 0)])
    expected_graph = nx.Graph([(0, 1), (1, 2), (2, 0)])
    endpoints = (0, 2) if local else ()

    def no_native(*args, **kwargs):
        raise AssertionError("observable cutoff or solver reached native edge connectivity")

    monkeypatch.setitem(fnx.edge_connectivity.__globals__, "_raw_edge_connectivity", no_native)
    for cutoff in [True, False, 0.5, Fraction(3, 2), Decimal("1.5")]:
        expected = nx.edge_connectivity(expected_graph, *endpoints, cutoff=cutoff)
        result = fnx.edge_connectivity(graph, *endpoints, cutoff=cutoff)
        assert result == expected
        assert type(result) is type(expected)
    calls = []

    def solver(*args, **kwargs):
        calls.append(kwargs.get("cutoff"))
        return nx.algorithms.flow.edmonds_karp(*args, **kwargs)

    assert fnx.edge_connectivity(graph, *endpoints, flow_func=solver) == 2
    if local:
        assert calls == [None]


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_native_edge_connectivity_after_node_removal(graph_class):
    graph = getattr(fnx, graph_class)()
    expected_graph = getattr(nx, graph_class)()
    for current in (graph, expected_graph):
        current.add_nodes_from(["remove", "s", "a", "b", "t"])
        current.add_edges_from([("s", "a"), ("a", "t"), ("s", "b"), ("b", "t")])
        current.remove_node("remove")
        current.add_node("isolated")
    assert fnx.edge_connectivity(graph, "s", "t") == nx.edge_connectivity(
        expected_graph, "s", "t"
    ) == 2
    assert fnx.edge_connectivity(graph) == nx.edge_connectivity(expected_graph) == 0


@pytest.mark.parametrize(
    "name, graph_class",
    [
        (name, graph_class)
        for name in (
            "local_node_connectivity",
            "local_edge_connectivity",
            "is_locally_k_edge_connected",
        )
        for graph_class in (
            ("Graph",)
            if name == "is_locally_k_edge_connected"
            else ("Graph", "DiGraph", "MultiGraph", "MultiDiGraph")
        )
    ],
)
@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
@pytest.mark.parametrize("behavior", ["mutate", "raise"])
def test_local_connectivity_does_not_probe_original_membership(
    name, graph_class, owner, behavior
):
    from franken_networkx import connectivity

    def run(module, function):
        events = []

        class GraphWithMembership(getattr(module, graph_class)):
            armed = False

            def __contains__(self, node):
                if self.armed:
                    events.append(node)
                    if behavior == "raise":
                        raise RuntimeError("original membership reader")
                    self.add_edge(0, 3)
                return super().__contains__(node)

        graph = GraphWithMembership()
        graph.add_edges_from([(0, 1), (1, 3), (0, 2), (2, 3)])
        graph.armed = True
        kwargs = {"k": 2} if name == "is_locally_k_edge_connected" else {}
        value = function(graph, 0, 3, **kwargs)
        return value, events, list(graph.edges())

    expected = run(nx, getattr(nx.algorithms.connectivity, name))
    expected_value = True if name == "is_locally_k_edge_connected" else 2
    assert expected[:2] == (expected_value, [])
    assert run(owner, getattr(connectivity, name)) == expected


@pytest.mark.parametrize("graph_class", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
def test_local_node_connectivity_resolves_endpoints_through_auxiliary(graph_class, owner):
    from franken_networkx import connectivity

    def run(module, function):
        events = []

        class Endpoint(int):
            armed = False

            def __ne__(self, other):
                if self.armed:
                    events.append((int(self), int(other)))
                    raise RuntimeError("unexpected original endpoint inequality")
                return super().__ne__(other)

        source, target = Endpoint(0), Endpoint(3)
        graph = getattr(module, graph_class)()
        graph.add_edges_from(
            [(source, 1), (1, target), (source, 2), (2, target)]
        )
        source.armed = target.armed = True
        return function(graph, source, target), events

    # Local node connectivity maps these labels to split-node string IDs.
    # Unlike edge flow, its solver never needs original endpoint inequality.
    expected = run(nx, nx.algorithms.connectivity.local_node_connectivity)
    assert expected == (2, [])
    assert run(owner, connectivity.local_node_connectivity) == expected


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
def test_local_k_connectivity_retains_cutoff_protocol(owner):
    from franken_networkx import connectivity

    def outcome(algorithm, graph_owner):
        graph = graph_owner.Graph([(0, 1), (1, 2), (2, 0)])
        calls = []

        class Threshold(int):
            def __gt__(self, value):
                calls.append(value)
                if value == 0:
                    raise LookupError("connectivity cutoff comparison")
                return int.__gt__(self, value)

        try:
            result = ("value", algorithm(graph, 0, 2, Threshold(2)))
        except Exception as exc:
            result = ("error", type(exc).__name__, exc.args)
        return result, calls

    expected = outcome(nx.algorithms.connectivity.is_locally_k_edge_connected, nx)
    assert expected[0] == (
        "error", "LookupError", ("connectivity cutoff comparison",)
    )
    assert outcome(connectivity.is_locally_k_edge_connected, owner) == expected


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
@pytest.mark.parametrize("cutoff", [2, 3])
def test_local_k_connectivity_keeps_bounded_native_route(owner, cutoff, monkeypatch):
    from franken_networkx import connectivity

    edges = [(u, v) for u in range(4) for v in range(u + 1, 4)]
    graph = owner.Graph(edges)
    namespace = fnx.edge_connectivity.__globals__
    raw = namespace["_raw_edge_connectivity"]
    calls = []

    def native(current, source=None, target=None, cutoff=None):
        calls.append(cutoff)
        return raw(current, source, target, cutoff=cutoff)

    monkeypatch.setitem(namespace, "_raw_edge_connectivity", native)
    expected = nx.algorithms.connectivity.is_locally_k_edge_connected(
        nx.Graph(edges), 0, 3, cutoff
    )
    assert connectivity.is_locally_k_edge_connected(graph, 0, 3, cutoff) == expected is True
    assert calls == [cutoff]
