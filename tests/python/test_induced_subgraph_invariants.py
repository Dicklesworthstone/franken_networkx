"""Induced subgraph + edge subgraph structural invariants.

``G.subgraph(S)`` is the node-induced subgraph: it has exactly the nodes S and
exactly the edges of G with BOTH endpoints in S. ``G.edge_subgraph(E)`` is the
edge-induced subgraph: exactly the edges E and the nodes incident to them. These
fundamental properties cross-check the subgraph views against the parent's
edges:
  - subgraph(S).nodes == S;
  - subgraph(S).edges == {(u,v) in G.edges : u in S and v in S};
  - edge_subgraph(E).edges == E, nodes == endpoints of E;
  - a node's degree in the subgraph is <= its degree in G.
Oracle-free, independent of networkx.

No mocks: real fnx.
"""

from __future__ import annotations

import itertools
import random

import networkx as nx
import pytest
import franken_networkx as fnx


def _graph(seed):
    r = random.Random(seed)
    n = r.randint(6, 12)
    edges = [(u, v) for u in range(n) for v in range(u + 1, n) if r.random() < 0.4]
    g = fnx.Graph(); g.add_nodes_from(range(n)); g.add_edges_from(edges)
    return g, n, r


def _edge_set(it):
    return {tuple(sorted((u, v))) for u, v in it}


@pytest.mark.parametrize("seed", range(40))
def test_node_induced_subgraph(seed):
    g, n, r = _graph(seed)
    S = set(r.sample(range(n), r.randint(2, n)))
    sub = g.subgraph(S)

    assert set(sub.nodes()) == S
    # Exactly the edges with both endpoints inside S.
    expected = {tuple(sorted((u, v))) for u, v in g.edges() if u in S and v in S}
    assert _edge_set(sub.edges()) == expected
    # Induced subgraph can only drop edges -> degree does not increase.
    for node in S:
        assert sub.degree(node) <= g.degree(node)


@pytest.mark.parametrize("seed", range(40))
def test_edge_induced_subgraph(seed):
    g, n, r = _graph(seed)
    if g.number_of_edges() == 0:
        pytest.skip("no edges")
    chosen = list(g.edges())[: max(1, g.number_of_edges() // 2)]
    esub = g.edge_subgraph(chosen)

    # Exactly the chosen edges, and exactly their incident nodes.
    assert _edge_set(esub.edges()) == _edge_set(chosen)
    incident = set()
    for u, v in chosen:
        incident.add(u); incident.add(v)
    assert set(esub.nodes()) == incident


def test_subgraph_of_complete_is_complete():
    # An induced subgraph of K_n on k nodes is K_k.
    k = fnx.complete_graph(6)
    sub = k.subgraph({0, 1, 2, 3})
    assert sub.number_of_edges() == 4 * 3 // 2   # C(4, 2)
    # The edge count forces K_4 only GIVEN four nodes, which was not asserted.
    # State both, so the claim does not rest on an unstated premise.
    assert set(sub.nodes()) == {0, 1, 2, 3}
    for a, b in itertools.combinations(sorted(sub.nodes()), 2):
        assert sub.has_edge(a, b)


def test_subgraph_is_a_live_frozen_view_sharing_attributes():
    """A subgraph is a VIEW, which the structural assertions cannot detect."""
    g = fnx.Graph()
    g.add_edge(0, 1, weight=5)
    g.add_edge(1, 2, weight=7)
    g.add_edge(2, 3)
    sub = g.subgraph({0, 1, 2})

    # Frozen: the view refuses direct edits.
    with pytest.raises(fnx.NetworkXError):
        sub.add_edge(9, 8)
    # Live: a parent edge added inside S appears in the view.
    g.add_edge(0, 2)
    assert sub.has_edge(0, 2)
    # Attributes are shared, not copied — the same dict object.
    g.edges[0, 1]["weight"] = 99
    assert sub.edges[0, 1]["weight"] == 99
    assert sub.edges[0, 1] is g.edges[0, 1]


def test_foreign_nodes_and_edges_are_ignored():
    """Both selectors filter to what the graph actually has, matching networkx."""
    g = fnx.Graph([(0, 1), (1, 2)])
    ng = nx.Graph([(0, 1), (1, 2)])

    assert set(g.subgraph({0, 1, "ghost"}).nodes()) == {0, 1}
    assert set(g.subgraph({0, 1, "ghost"}).nodes()) == set(ng.subgraph({0, 1, "ghost"}).nodes())

    assert _edge_set(g.edge_subgraph([(0, 1), (5, 6)]).edges()) == {(0, 1)}
    assert _edge_set(g.edge_subgraph([(0, 1), (5, 6)]).edges()) == _edge_set(
        ng.edge_subgraph([(0, 1), (5, 6)]).edges()
    )


def test_multigraph_subgraph_keeps_parallel_edges_and_keys():
    """An induced subgraph must not collapse parallel edges."""
    m = fnx.MultiGraph()
    m.add_edge(0, 1, key="a", weight=1)
    m.add_edge(0, 1, key="b")
    m.add_edge(1, 2)

    sub = m.subgraph({0, 1})
    assert sub.number_of_edges() == 2
    assert sorted(str(k) for _, _, k in sub.edges(keys=True)) == ["a", "b"]
    assert sub.get_edge_data(0, 1, "a") == m.get_edge_data(0, 1, "a")
    assert dict(sub[0][1]) == dict(m[0][1])


def test_multigraph_subgraph_view_is_keyed_like_networkx():
    """Regression for br-r37-c1-j0oc5.

    On a multigraph the KEY is part of an edge's identity, so the edge view is
    subscripted by (u, v, key) and membership is keyed too. The filtered view
    used to unpack every subscript into two names, which raised ValueError for
    the well-formed 3-tuple and silently answered membership without the key.
    """
    m = fnx.MultiGraph()
    m.add_edge(0, 1, key="a", weight=1)
    m.add_edge(0, 1, key="b")
    m.add_edge(1, 2)
    sub = m.subgraph({0, 1})

    ng = nx.MultiGraph()
    ng.add_edge(0, 1, key="a", weight=1)
    ng.add_edge(0, 1, key="b")
    ng.add_edge(1, 2)
    nsub = ng.subgraph({0, 1})

    # The keyed subscript resolves, and agrees with networkx.
    assert sub.edges[0, 1, "a"] == {"weight": 1}
    assert sub.edges[0, 1, "a"] == nsub.edges[0, 1, "a"]
    assert sub.edges[0, 1, "b"] == nsub.edges[0, 1, "b"]

    # A bare pair is not an edge identity on a multigraph.
    with pytest.raises(ValueError):
        sub.edges[0, 1]
    # An absent key is a KeyError, not an unpacking failure.
    with pytest.raises(KeyError):
        sub.edges[0, 1, "zz"]
    with pytest.raises(KeyError):
        sub.edges[0, 5, "a"]

    # Membership is keyed, and matches networkx on all three forms.
    assert ((0, 1, "a") in sub.edges) == ((0, 1, "a") in nsub.edges) is True
    assert ((0, 1) in sub.edges) == ((0, 1) in nsub.edges) is False
    assert ((0, 1, "zz") in sub.edges) == ((0, 1, "zz") in nsub.edges) is False


def test_simple_graph_subgraph_view_subscript_is_unchanged():
    """The multigraph split must not disturb the simple-graph path."""
    g = fnx.Graph([(0, 1), (1, 2)])
    sub = g.subgraph({0, 1})
    ng = nx.Graph([(0, 1), (1, 2)])
    nsub = ng.subgraph({0, 1})

    assert sub.edges[0, 1] == nsub.edges[0, 1] == {}
    with pytest.raises(ValueError):
        sub.edges[0, 1, "x"]
    with pytest.raises(KeyError):
        sub.edges[0, 9]
    assert ((0, 1) in sub.edges) == ((0, 1) in nsub.edges) is True
    assert ((0, 9) in sub.edges) == ((0, 9) in nsub.edges) is False


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("view_kind", ["subgraph", "filtered", "restricted"])
@pytest.mark.parametrize("subclass", [False, True])
def test_foreign_graph_views_keep_original_rows_and_attributes(
    graph_type, view_kind, subclass
):
    base = getattr(nx, graph_type)
    if subclass:
        class SourceGraph(base):
            def copy(self, as_view=False):
                raise AssertionError("view construction must retain its source")
    else:
        SourceGraph = base
    source = SourceGraph()
    source.graph["payload"] = ["source"]
    source.add_nodes_from((node, {"payload": [node]}) for node in range(4))
    source.add_edges_from([(0, 1), (1, 2), (2, 3)])
    kept = {0, 1, 2}
    if view_kind == "subgraph":
        view = fnx.subgraph(source, kept)
    elif view_kind == "filtered":
        view = fnx.subgraph_view(source, filter_node=lambda node: node in kept)
    else:
        view = fnx.restricted_view(source, [3], [])

    assert isinstance(view, getattr(fnx, graph_type))
    assert view.graph is source.graph
    assert view.nodes[0] is source.nodes[0]
    assert list(view) == [0, 1, 2]
    with pytest.raises(fnx.NetworkXError):
        view.add_edge(0, 2)

    source.add_edge(0, 2, payload=["edge"])
    assert view.has_edge(0, 2)
    if source.is_multigraph():
        assert view[0][2][0] is source[0][2][0]
    else:
        assert view[0][2] is source[0][2]

    copied = view.copy()
    assert isinstance(copied, getattr(fnx, graph_type))
    assert list(copied) == [0, 1, 2]
    assert copied.graph is not source.graph
    assert copied.graph["payload"] is source.graph["payload"]
    assert copied.nodes[0] is not source.nodes[0]
    assert copied.nodes[0]["payload"] is source.nodes[0]["payload"]

    nested = fnx.subgraph(view, [0, 2])
    source.remove_edge(0, 2)
    assert not view.has_edge(0, 2)
    assert not nested.has_edge(0, 2)
    assert copied.has_edge(0, 2)
    source.remove_node(1)
    assert list(view) == [0, 2]
    assert list(copied) == [0, 1, 2]
    if view_kind == "filtered":
        kept.remove(2)
        assert list(view) == [0]
