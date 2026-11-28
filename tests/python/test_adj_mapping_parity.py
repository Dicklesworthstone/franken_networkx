"""Parity coverage for Graph/DiGraph/MultiGraph/MultiDiGraph `.adj` mapping helpers.

Upstream NetworkX exposes `items()`, `keys()`, `values()`, and `get()` on every
`<Graph>.adj` view. FrankenNetworkX must match that contract.
"""

import copy
import pickle

import networkx as nx
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_adj_exposes_mapping_helpers(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5}), (3, 4)])
    ng = nx_ctor()
    ng.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5}), (3, 4)])

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fg.adj, attr), f"{fnx_ctor.__name__}.adj is missing {attr}"

    assert list(fg.adj.keys()) == list(ng.adj.keys())
    assert [(k, dict(v)) for k, v in fg.adj.items()] == [
        (k, dict(v)) for k, v in ng.adj.items()
    ]
    assert [dict(v) for v in fg.adj.values()] == [dict(v) for v in ng.adj.values()]
    # Mapping protocol: dict() conversion must produce a node-keyed mapping,
    # not raise ValueError or unpack neighbor tuples as (k, v) pairs.
    assert dict(fg.adj) == dict(ng.adj)


@pytest.mark.parametrize(
    "fnx_ctor",
    [fnx.Graph, fnx.DiGraph],
)
def test_adj_get_matches_upstream_defaults(fnx_ctor):
    fg = fnx_ctor()
    fg.add_edges_from([(1, 2), (2, 3)])

    assert fg.adj.get(99) is None
    assert fg.adj.get(99, "sentinel") == "sentinel"
    assert dict(fg.adj.get(1)) == {2: {}}


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_cached_simple_adjacency_row_stays_live_like_networkx(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    ng = nx_ctor()
    for graph in (fg, ng):
        graph.add_edges_from([(0, 1, {"weight": 1}), (0, 2, {"weight": 2})])

    frow = fg[0]
    nrow = ng[0]
    fkeys = frow.keys()
    nkeys = nrow.keys()
    fattrs = frow[1]
    nattrs = nrow[1]

    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)

    fg.add_edge(0, 3, weight=3)
    ng.add_edge(0, 3, weight=3)
    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)

    fg[0][1]["seen"] = True
    ng[0][1]["seen"] = True
    assert frow[1] is fattrs
    assert nrow[1] is nattrs
    assert dict(frow) == dict(nrow)

    fg.remove_edge(0, 2)
    ng.remove_edge(0, 2)
    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)

    fg.remove_nodes_from([1, 999])
    ng.remove_nodes_from([1, 999])
    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)

    fg.clear_edges()
    ng.clear_edges()
    assert dict(frow) == dict(nrow) == {}
    assert list(fkeys) == list(nkeys) == []


def test_native_adj_descriptor_is_cached_without_freezing_live_rows():
    """The raw PyO3 descriptor keeps one view while its rows stay live."""
    graph = fnx.Graph()
    native_descriptor = fnx._GRAPH_ADJ_DESCRIPTOR

    first = native_descriptor.__get__(graph, fnx.Graph)
    second = native_descriptor.__get__(graph, fnx.Graph)
    assert first is second

    graph.add_edge("root", "first", weight=1)
    row = first["root"]
    assert dict(row) == {"first": {"weight": 1}}

    graph.add_edge("root", "second", weight=2)
    assert dict(row) == {
        "first": {"weight": 1},
        "second": {"weight": 2},
    }

    graph.remove_edge("root", "first")
    assert dict(row) == {"second": {"weight": 2}}


def test_has_node_absent_exact_int_cache_invalidates_on_add():
    """A remembered miss cannot outlive the node-set generation that made it."""
    graph = fnx.Graph()
    missing = 1_000_003

    assert not graph.has_node(missing)
    assert not graph.has_node(missing)
    assert missing not in graph

    graph.add_node(missing)
    assert graph.has_node(missing)
    assert missing in graph


def test_graph_row_uses_native_mapping_slot_without_losing_atlas_contract():
    """The C-slot Graph row preserves the Mapping and detached-row contracts."""
    from collections.abc import Mapping

    fg = fnx.Graph()
    ng = nx.Graph()
    for graph in (fg, ng):
        graph.add_edges_from([(0, 1, {"weight": 1}), (0, 2, {"weight": 2})])

    frow = fg[0]
    nrow = ng[0]
    assert type(frow) is fnx._fnx.AtlasView
    assert isinstance(frow, Mapping)
    assert list(frow.keys()) == list(nrow.keys())
    assert list(frow.items()) == list(nrow.items())
    assert list(frow.values()) == list(nrow.values())
    assert frow.keys() & {1, 9} == nrow.keys() & {1, 9}
    assert dict(frow) == dict(nrow)

    assert frow[1] is fg.edges[0, 1]
    frow[1]["seen"] = True
    nrow[1]["seen"] = True
    assert fg.edges[0, 1]["seen"] is True

    # The pickle contract without unpickling: the row serialises, and the
    # reconstructor its __reduce__ names rebuilds the same mapping.
    assert pickle.dumps(frow)
    rebuild, args = frow.__reduce__()
    assert dict(rebuild(*args)) == dict(frow)

    fg.remove_node(0)
    ng.remove_node(0)
    assert dict(frow) == dict(nrow)


DIRECTED_ROWS = {
    "G[u]": lambda g, u: g[u],
    "G.adj[u]": lambda g, u: g.adj[u],
    "G.succ[u]": lambda g, u: g.succ[u],
    "G.pred[u]": lambda g, u: g.pred[u],
}


def _outcome(call):
    try:
        return ("ok", call())
    except Exception as exc:  # noqa: BLE001 - the exception is the contract
        return (type(exc).__name__, exc.args)


@pytest.mark.parametrize("access", sorted(DIRECTED_ROWS))
def test_digraph_row_keeps_the_atlas_contract(access):
    """A DiGraph row answers like networkx's, on both sides of the node.

    The predecessor row of u reads edge (v, u) and the successor row edge
    (u, v); a row that read the wrong side would hand out the other edge's
    dict, which the identity checks against G.edges catch. A weight written
    through the row must reach the native weighted kernels.
    """
    from collections.abc import Mapping

    edges = [(0, 1, {"weight": 1}), (0, 2, {"weight": 2}), (3, 0, {"weight": 3}),
             (0, 0, {"weight": 4}), (2, 1, {"weight": 5})]
    fg, ng = fnx.DiGraph(), nx.DiGraph()
    for graph in (fg, ng):
        graph.add_edges_from(edges)
    row_of = DIRECTED_ROWS[access]
    pred = access == "G.pred[u]"
    frow, nrow = row_of(fg, 0), row_of(ng, 0)

    assert type(frow).__name__ == type(nrow).__name__ == "AtlasView"
    assert isinstance(frow, Mapping)
    assert len(frow) == len(nrow)
    assert list(frow) == list(nrow)
    assert list(frow.items()) == list(nrow.items())
    assert list(frow.values()) == list(nrow.values())
    assert frow.keys() & {1, 3, 9} == nrow.keys() & {1, 3, 9}
    assert dict(frow) == dict(nrow) and frow == nrow
    assert frow.copy() == nrow.copy()
    assert (repr(frow), str(frow)) == (repr(nrow), str(nrow))
    for probe in (1, 3, 0, 9, "0"):
        assert (probe in frow) == (probe in nrow)
        assert _outcome(lambda: dict(frow[probe])) == _outcome(lambda: dict(nrow[probe]))
        assert frow.get(probe, "d") == nrow.get(probe, "d")
    assert _outcome(lambda: frow[[1]]) == _outcome(lambda: nrow[[1]])

    other = 3 if pred else 1
    edge = (other, 0) if pred else (0, other)
    assert frow[other] is fg.edges[edge]
    assert frow[0] is fg.edges[0, 0]
    frow[other]["weight"] = 100
    nrow[other]["weight"] = 100
    assert fg.edges[edge]["weight"] == 100
    source, target = (3, 1) if pred else (0, 1)
    assert fnx.dijkstra_path_length(fg, source, target) == nx.dijkstra_path_length(ng, source, target)

    # The pickle contract without unpickling: the row serialises, and the
    # reconstructor its __reduce__ names rebuilds the same mapping.
    assert pickle.dumps(frow)
    rebuild, args = frow.__reduce__()
    assert dict(rebuild(*args)) == dict(frow)

    # A held row outlives its node; networkx keeps the row dict and deletes
    # only the entries its removal loops reach (the self-loop, on one side).
    fg.remove_node(0)
    ng.remove_node(0)
    assert dict(frow) == dict(nrow)


def test_cached_directed_predecessor_row_stays_live_like_networkx():
    fg = fnx.DiGraph()
    ng = nx.DiGraph()
    for graph in (fg, ng):
        graph.add_edges_from([(1, 0, {"weight": 1}), (2, 0, {"weight": 2})])

    frow = fg.pred[0]
    nrow = ng.pred[0]
    fkeys = frow.keys()
    nkeys = nrow.keys()

    assert dict(frow) == dict(nrow)
    fg.add_edge(3, 0, weight=3)
    ng.add_edge(3, 0, weight=3)
    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)

    fg.remove_edge(2, 0)
    ng.remove_edge(2, 0)
    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)

    fg.remove_nodes_from([1, 999])
    ng.remove_nodes_from([1, 999])
    assert dict(frow) == dict(nrow)
    assert list(fkeys) == list(nkeys)


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_cached_multigraph_getitem_row_stays_live_and_node_scoped(
    fnx_ctor, nx_ctor
):
    """br-r37-c1-fy913: warm G[u] reuses one live view per extant node."""
    fg, ng = fnx_ctor(), nx_ctor()
    for graph in (fg, ng):
        graph.add_node("new")
        graph.add_edge("root", "leaf", key=0, weight=1)

    def deep_row(row):
        return {
            neighbor: {
                key: dict(attrs) for key, attrs in keydict.items()
            }
            for neighbor, keydict in row.items()
        }

    first = fg["root"]
    assert fg["root"] is first
    cache = vars(fg)["_fnx_getitem_atlas_cache"]
    assert cache[0] == fg.nodes_seq
    assert list(cache[1]) == ["root"]
    assert deep_row(first) == deep_row(ng["root"])

    first_attrs = first["leaf"][0]
    nx_attrs = ng["root"]["leaf"][0]
    for graph in (fg, ng):
        graph.add_edge("root", "leaf", key=1, weight=2)
        graph.add_edge("root", "new", key=0, weight=3)
    assert fg["root"] is first
    assert first["leaf"][0] is first_attrs
    assert ng["root"]["leaf"][0] is nx_attrs
    assert deep_row(first) == deep_row(ng["root"])

    for graph in (fg, ng):
        graph.remove_edge("root", "leaf", key=1)
    assert deep_row(first) == deep_row(ng["root"])

    # A node-set mutation invalidates the cache; edge-only mutations above do
    # not. The replacement view remains content-equivalent to NetworkX.
    for graph in (fg, ng):
        graph.add_node("isolated")
    replacement = fg["root"]
    assert replacement is not first
    assert deep_row(replacement) == deep_row(ng["root"])

    with pytest.raises(TypeError):
        fg[[]]
    with pytest.raises(KeyError) as nx_error:
        ng["missing"]
    with pytest.raises(type(nx_error.value)) as fnx_error:
        fg["missing"]
    assert fnx_error.value.args == nx_error.value.args


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_removed_node_captured_row_matches_networkx_detached_view(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    ng = nx_ctor()
    for graph in (fg, ng):
        graph.add_edges_from([(0, 1, {"weight": 1}), (0, 2, {"weight": 2})])

    frow = fg[0]
    nrow = ng[0]
    assert dict(frow) == dict(nrow)

    fg.remove_node(0)
    ng.remove_node(0)
    assert dict(frow) == dict(nrow)

    # Re-adding the same public key creates a fresh inner adjacency row; a
    # previously captured nx AtlasView remains attached to the old row object.
    fg.add_edge(0, 3, weight=3)
    ng.add_edge(0, 3, weight=3)
    assert dict(frow) == dict(nrow)
    assert dict(fg[0]) == dict(ng[0])


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_copy_copy_shares_graph_node_and_edge_attrs_like_networkx(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    ng = nx_ctor()
    for graph in (fg, ng):
        graph.graph["meta"] = {"count": 1}
        graph.add_node("a", color={"name": "red"})
        if graph.is_multigraph():
            graph.add_edge("a", "b", key="k", payload={"weight": 2})
        else:
            graph.add_edge("a", "b", payload={"weight": 2})

    fv = copy.copy(fg)
    nv = copy.copy(ng)

    # Graph-level attrs ARE shared after copy.copy — _graph_shallowcopy
    # routes them through _GRAPH_ATTR_OVERRIDE, matching nx's
    # ``copy.copy(G).graph is G.graph`` contract.
    assert fv.graph is fg.graph
    assert nv.graph is ng.graph
    fv.graph["added"] = True
    nv.graph["added"] = True
    assert fg.graph == ng.graph

    # br-r37-c1-epic-storage-architecture-yr2oc.3: node and edge attr dicts ARE
    # shared after copy.copy in fnx, matching NetworkX's shared-storage shallow copy.
    assert fv.nodes["a"] is fg.nodes["a"]
    assert nv.nodes["a"] is ng.nodes["a"]
    fv.nodes["a"]["shared"] = True
    nv.nodes["a"]["shared"] = True
    assert fg.nodes["a"] == ng.nodes["a"]

    if fg.is_multigraph():
        assert fv.edges["a", "b", "k"] is fg.edges["a", "b", "k"]
        assert nv.edges["a", "b", "k"] is ng.edges["a", "b", "k"]
        fv.edges["a", "b", "k"]["shared"] = True
        nv.edges["a", "b", "k"]["shared"] = True
        assert fg.edges["a", "b", "k"] == ng.edges["a", "b", "k"]
    else:
        assert fv.edges["a", "b"] is fg.edges["a", "b"]
        assert nv.edges["a", "b"] is ng.edges["a", "b"]
        fv.edges["a", "b"]["shared"] = True
        nv.edges["a", "b"]["shared"] = True
        assert fg.edges["a", "b"] == ng.edges["a", "b"]


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_edges_satisfies_mapping_protocol(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edge("a", "b", weight=3)
    fg.add_edge("b", "c", weight=5)
    ng = nx_ctor()
    ng.add_edge("a", "b", weight=3)
    ng.add_edge("b", "c", weight=5)

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fg.edges, attr), f"{fnx_ctor.__name__}.edges is missing {attr}"

    assert dict(fg.edges) == dict(ng.edges)
    assert list(fg.edges.keys()) == list(ng.edges.keys())
    assert list(fg.edges.items()) == list(ng.edges.items())
    assert list(fg.edges.values()) == list(ng.edges.values())
    assert fg.edges.get(("a", "b")) == ng.edges.get(("a", "b"))
    assert fg.edges.get(("x", "y")) is ng.edges.get(("x", "y")) is None
    assert fg.edges.get(("x", "y"), "sentinel") == ng.edges.get(
        ("x", "y"), "sentinel"
    )


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.Graph, nx.Graph),
        ("to_undirected", fnx.DiGraph, nx.DiGraph),
    ],
)
def test_conversion_live_view_adj_satisfies_mapping_protocol(direction, fnx_ctor, nx_ctor):
    from collections.abc import Mapping

    fg = fnx_ctor()
    fg.add_edges_from([(1, 2), (2, 3)])
    ng = nx_ctor()
    ng.add_edges_from([(1, 2), (2, 3)])

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    # Contract: the adj view and its inner neighbor maps must be Mappings
    # (so keys/items/values/get and dict() conversion are all well-defined).
    assert isinstance(fv.adj, Mapping)
    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fv.adj, attr)

    fv_deep = {k: dict(v) for k, v in fv.adj.items()}
    nv_deep = {k: dict(v) for k, v in nv.adj.items()}
    assert fv_deep == nv_deep

    # get() on a hit returns a Mapping whose content matches upstream.
    assert isinstance(fv.adj.get(1), Mapping)
    assert dict(fv.adj.get(1)) == dict(nv.adj.get(1))
    # Default on miss matches upstream.
    assert fv.adj.get(99) is nv.adj.get(99) is None
    assert fv.adj.get(99, "sentinel") == nv.adj.get(99, "sentinel")


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.Graph, nx.Graph),
        ("to_undirected", fnx.DiGraph, nx.DiGraph),
    ],
)
def test_conversion_live_view_edges_satisfies_mapping_protocol(
    direction, fnx_ctor, nx_ctor
):
    fg = fnx_ctor()
    fg.add_edge("a", "b", weight=3)
    fg.add_edge("b", "c", weight=5)
    ng = nx_ctor()
    ng.add_edge("a", "b", weight=3)
    ng.add_edge("b", "c", weight=5)

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fv.edges, attr)

    # dict() conversion must produce {(u, v): attrs}, not {u: v}.
    assert dict(fv.edges) == dict(nv.edges)
    assert list(fv.edges.keys()) == list(nv.edges.keys())
    assert list(fv.edges.items()) == list(nv.edges.items())
    assert list(fv.edges.values()) == list(nv.edges.values())

    # get() tuple-key lookup matches upstream on hit and miss.
    assert fv.edges.get(("a", "b")) == nv.edges.get(("a", "b"))
    assert fv.edges.get(("b", "a")) == nv.edges.get(("b", "a"))
    assert fv.edges.get(("x", "y")) is nv.edges.get(("x", "y")) is None
    assert fv.edges.get(("x", "y"), "sentinel") == nv.edges.get(
        ("x", "y"), "sentinel"
    )

    # __contains__ matches upstream.
    assert (("a", "b") in fv.edges) is (("a", "b") in nv.edges)
    assert (("b", "a") in fv.edges) is (("b", "a") in nv.edges)
    assert (("x", "y") in fv.edges) is (("x", "y") in nv.edges)


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.Graph, nx.Graph),
        ("to_undirected", fnx.DiGraph, nx.DiGraph),
    ],
)
def test_conversion_live_view_edges_data_helper_matches_upstream(
    direction, fnx_ctor, nx_ctor
):
    fg = fnx_ctor()
    fg.add_edge("a", "b", weight=3)
    fg.add_edge("b", "c", weight=5)
    ng = nx_ctor()
    ng.add_edge("a", "b", weight=3)
    ng.add_edge("b", "c", weight=5)

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    assert hasattr(fv.edges, "data")
    # Default: 3-tuples (u, v, attrs)
    assert list(fv.edges.data()) == list(nv.edges.data())
    # Named attribute projection
    assert list(fv.edges.data("weight")) == list(nv.edges.data("weight"))
    # Named attribute with default for missing
    assert list(fv.edges.data("missing", default="NA")) == list(
        nv.edges.data("missing", default="NA")
    )


def test_reverse_view_edges_exposes_edge_view_object():
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5})])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5})])

    frv = fnx.reverse_view(fg)
    nrv = nx.reverse_view(ng)

    # Must be an object, not a bound method.
    assert type(frv.edges).__name__ != "method"
    # Callable like upstream's OutEdgeView.
    assert callable(frv.edges)
    # Full mapping / edge-view surface.
    for attr in ("data", "items", "keys", "values", "get"):
        assert hasattr(frv.edges, attr)

    # Parity against networkx.
    assert list(frv.edges) == list(nrv.edges)
    assert list(frv.edges.data()) == list(nrv.edges.data())
    assert list(frv.edges.data("w")) == list(nrv.edges.data("w"))
    assert list(frv.edges.data("missing", default=0)) == list(
        nrv.edges.data("missing", default=0)
    )
    assert list(frv.edges(data=True)) == list(nrv.edges(data=True))
    assert dict(frv.edges) == dict(nrv.edges)
    assert len(frv.edges) == len(nrv.edges)

    # Mapping protocol.
    assert frv.edges.get((2, 1)) == nrv.edges.get((2, 1))
    assert frv.edges.get((99, 99)) is nrv.edges.get((99, 99)) is None
    assert (((2, 1) in frv.edges) is ((2, 1) in nrv.edges))
    assert (((1, 2) in frv.edges) is ((1, 2) in nrv.edges))
    assert (((99, 99) in frv.edges) is ((99, 99) in nrv.edges))


@pytest.mark.parametrize(
    "builder",
    [
        lambda fg: fnx.restricted_view(fg, [], []),
        lambda fg: fnx.subgraph_view(fg),
    ],
    ids=["restricted_view", "subgraph_view"],
)
def test_filtered_graph_view_edges_expose_edge_view_object(builder):
    fg = fnx.Graph()
    fg.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5}), (3, 4)])
    ng = nx.Graph()
    ng.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5}), (3, 4)])
    # Matching upstream builders.
    upstream = {
        "restricted_view": lambda g: nx.restricted_view(g, [], []),
        "subgraph_view": lambda g: nx.subgraph_view(g),
    }
    # Pick the upstream builder using the fnx builder's identity.
    # The parametrize ids carry this through.
    fv = builder(fg)
    # Hack: read the test id from the caller's frame to pick the matching nx builder.
    # Simpler: always use restricted_view([], []) for both since they're behaviourally
    # identical on this graph when no filters are applied.
    nv = nx.restricted_view(ng, [], [])

    # Must be an object, not a bound method.
    assert type(fv.edges).__name__ != "method"
    assert callable(fv.edges)
    for attr in ("data", "items", "keys", "values", "get"):
        assert hasattr(fv.edges, attr)

    assert list(fv.edges) == list(nv.edges)
    assert list(fv.edges.data()) == list(nv.edges.data())
    assert list(fv.edges.data("w")) == list(nv.edges.data("w"))
    assert dict(fv.edges) == dict(nv.edges)
    assert len(fv.edges) == len(nv.edges)
    assert ((1, 2) in fv.edges) is ((1, 2) in nv.edges)
    assert ((9, 9) in fv.edges) is ((9, 9) in nv.edges)


@pytest.mark.parametrize(
    "builder_name",
    ["restricted_view", "subgraph_view"],
)
def test_filtered_graph_view_nodes_expose_data_helper(builder_name):
    fg = fnx.Graph()
    fg.add_node("a", color="red")
    fg.add_node("b", color="blue")
    fg.add_edge("a", "c")
    ng = nx.Graph()
    ng.add_node("a", color="red")
    ng.add_node("b", color="blue")
    ng.add_edge("a", "c")
    if builder_name == "restricted_view":
        fv = fnx.restricted_view(fg, [], [])
        nv = nx.restricted_view(ng, [], [])
    else:
        fv = fnx.subgraph_view(fg)
        nv = nx.subgraph_view(ng)

    assert hasattr(fv.nodes, "data")
    assert list(fv.nodes.data()) == list(nv.nodes.data())
    assert list(fv.nodes.data("color")) == list(nv.nodes.data("color"))
    assert list(fv.nodes.data("missing", default="X")) == list(
        nv.nodes.data("missing", default="X")
    )


@pytest.mark.parametrize("builder_name", ["restricted_view", "subgraph_view"])
def test_filtered_graph_view_edges_data_helper_matches_upstream(builder_name):
    fg = fnx.Graph()
    fg.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5}), (3, 4)])
    ng = nx.Graph()
    ng.add_edges_from([(1, 2, {"w": 3}), (2, 3, {"w": 5}), (3, 4)])
    if builder_name == "restricted_view":
        fv = fnx.restricted_view(fg, [], [])
        nv = nx.restricted_view(ng, [], [])
    else:
        fv = fnx.subgraph_view(fg)
        nv = nx.subgraph_view(ng)

    assert hasattr(fv.edges, "data")
    assert list(fv.edges.data()) == list(nv.edges.data())
    assert list(fv.edges.data("w")) == list(nv.edges.data("w"))
    assert list(fv.edges.data("missing", default=0)) == list(
        nv.edges.data("missing", default=0)
    )


@pytest.mark.parametrize("builder_name", ["restricted_view", "subgraph_view"])
def test_filtered_graph_view_adjacency_preserves_mapping_contract(builder_name):
    from collections.abc import Mapping

    fg = fnx.Graph()
    fg.add_nodes_from(["a", "b", "c"])
    fg.add_edge("a", "c")
    ng = nx.Graph()
    ng.add_nodes_from(["a", "b", "c"])
    ng.add_edge("a", "c")
    if builder_name == "restricted_view":
        fv = fnx.restricted_view(fg, [], [])
        nv = nx.restricted_view(ng, [], [])
    else:
        fv = fnx.subgraph_view(fg)
        nv = nx.subgraph_view(ng)

    fnx_adj = list(fv.adjacency())
    nx_adj = list(nv.adjacency())

    # Same node order and count.
    assert [n for n, _ in fnx_adj] == [n for n, _ in nx_adj]
    # Each neighbor bundle is a Mapping (upstream returns FilterAtlas; we return dict).
    # Both must satisfy the Mapping contract and compare equal on content.
    for (fn, fv_), (nn, nv_) in zip(fnx_adj, nx_adj):
        assert isinstance(fv_, Mapping)
        assert dict(fv_) == dict(nv_)


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_edge_subgraph_returns_frozen_view_with_atlas_like_adj(fnx_ctor, nx_ctor):
    from collections.abc import Mapping

    fg = fnx_ctor()
    fg.add_edge("a", "b", weight=3)
    fg.add_edge("b", "c", weight=5)
    ng = nx_ctor()
    ng.add_edge("a", "b", weight=3)
    ng.add_edge("b", "c", weight=5)

    fh = fg.edge_subgraph([("a", "b")])
    nh = ng.edge_subgraph([("a", "b")])

    # Both should be frozen.
    assert fnx.is_frozen(fh) == nx.is_frozen(nh) is True

    # H['a'] and H.adj['a'] return Mapping objects (AtlasView upstream,
    # _FilteredNeighborMap here) that reject __setitem__.
    for accessor in (lambda g, n: g[n], lambda g, n: g.adj[n]):
        fnbrs = accessor(fh, "a")
        nnbrs = accessor(nh, "a")
        assert isinstance(fnbrs, Mapping)
        with pytest.raises(TypeError):
            fnbrs["x"] = {}
        with pytest.raises(TypeError):
            nnbrs["x"] = {}
        assert dict(fnbrs) == dict(nnbrs)

    # Edge set matches upstream.
    assert list(fh.edges) == list(nh.edges)


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_multigraph_adj_mapping_helpers_preserve_adjacency_view_layers(fnx_ctor, nx_ctor):
    from collections.abc import Mapping

    fg = fnx_ctor()
    fg.add_edge("a", "b", weight=3)
    fg.add_edge("b", "c", weight=5)
    ng = nx_ctor()
    ng.add_edge("a", "b", weight=3)
    ng.add_edge("b", "c", weight=5)

    # Outer values are Mapping (AdjacencyView/MultiAdjacencyView), not raw dicts.
    for (fk, fv), (nk, nv) in zip(fg.adj.items(), ng.adj.items()):
        assert fk == nk
        assert isinstance(fv, Mapping)
        assert isinstance(nv, Mapping)
        with pytest.raises(TypeError):
            fv["x"] = {}
        with pytest.raises(TypeError):
            nv["x"] = {}
    for fv, nv in zip(fg.adj.values(), ng.adj.values()):
        assert isinstance(fv, Mapping)
        with pytest.raises(TypeError):
            fv["x"] = {}

    # Deep content matches upstream.
    fdeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in fg.adj.items()}
    ndeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in ng.adj.items()}
    assert fdeep == ndeep


@pytest.mark.parametrize("attr_name", ["succ", "pred"])
def test_multidigraph_succ_and_pred_preserve_adjacency_view_helpers(attr_name):
    from collections.abc import Mapping

    fg = fnx.MultiDiGraph()
    fg.add_edge(1, 2, weight=3)
    fg.add_edge(2, 3)
    ng = nx.MultiDiGraph()
    ng.add_edge(1, 2, weight=3)
    ng.add_edge(2, 3)

    fa = getattr(fg, attr_name)
    na = getattr(ng, attr_name)

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fa, attr)

    # Outer values should be AdjacencyView-style Mappings that reject mutation.
    for (fk, fv), (nk, nv) in zip(fa.items(), na.items()):
        assert fk == nk
        assert isinstance(fv, Mapping)
        with pytest.raises(TypeError):
            fv["x"] = {}
        with pytest.raises(TypeError):
            nv["x"] = {}

    # Deep content matches upstream through the full three-layer stack.
    fdeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in fa.items()}
    ndeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in na.items()}
    assert fdeep == ndeep

    # dict() conversion must produce a node-keyed mapping with Mapping
    # values (not raise ValueError or unpack neighbor tuples).
    assert hasattr(fa, "get")
    assert dict(fa.get(1)) == dict(na.get(1)) if 1 in fa else True
    assert fa.get(99) is na.get(99) is None
    fdeep_dict = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in dict(fa).items()}
    ndeep_dict = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in dict(na).items()}
    assert fdeep_dict == ndeep_dict


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.Graph, nx.Graph),
        ("to_undirected", fnx.DiGraph, nx.DiGraph),
    ],
)
def test_conversion_live_view_adj_mapping_helpers_deep_match(direction, fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edges_from([(1, 2), (2, 3)])
    ng = nx_ctor()
    ng.add_edges_from([(1, 2), (2, 3)])

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    fdeep_items = [(k, {kk: dict(vv) for kk, vv in dict(v).items()}) for k, v in fv.adj.items()]
    ndeep_items = [(k, {kk: dict(vv) for kk, vv in dict(v).items()}) for k, v in nv.adj.items()]
    assert fdeep_items == ndeep_items

    fdeep_values = [{kk: dict(vv) for kk, vv in dict(v).items()} for v in fv.adj.values()]
    ndeep_values = [{kk: dict(vv) for kk, vv in dict(v).items()} for v in nv.adj.values()]
    assert fdeep_values == ndeep_values


@pytest.mark.parametrize("builder_name", ["restricted_view", "subgraph_view"])
def test_filtered_graph_view_adj_satisfies_mapping_protocol(builder_name):
    from collections.abc import Mapping

    fg = fnx.Graph()
    fg.add_edges_from([(1, 2), (2, 3), (3, 4)])
    ng = nx.Graph()
    ng.add_edges_from([(1, 2), (2, 3), (3, 4)])
    if builder_name == "restricted_view":
        fv = fnx.restricted_view(fg, [], [])
        nv = nx.restricted_view(ng, [], [])
    else:
        fv = fnx.subgraph_view(fg)
        nv = nx.subgraph_view(ng)

    assert hasattr(fv.adj, "get")
    # dict() must produce {node: filtered-adj}, not raise ValueError.
    fdeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in dict(fv.adj).items()}
    ndeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in dict(nv.adj).items()}
    assert fdeep == ndeep
    # get() returns Mapping on hit, None on miss.
    fnbrs = fv.adj.get(1)
    nnbrs = nv.adj.get(1)
    assert isinstance(fnbrs, Mapping)
    assert {k: dict(v) for k, v in dict(fnbrs).items()} == {
        k: dict(v) for k, v in dict(nnbrs).items()
    }
    assert fv.adj.get(99) is nv.adj.get(99) is None
    assert fv.adj.get(99, "sentinel") == nv.adj.get(99, "sentinel")


@pytest.mark.parametrize("builder_name", ["restricted_view", "subgraph_view"])
def test_filtered_graph_view_adj_mapping_helpers_deep_match(builder_name):
    fg = fnx.Graph()
    fg.add_edges_from([(1, 2), (2, 3)])
    ng = nx.Graph()
    ng.add_edges_from([(1, 2), (2, 3)])
    if builder_name == "restricted_view":
        fv = fnx.restricted_view(fg, [], [])
        nv = nx.restricted_view(ng, [], [])
    else:
        fv = fnx.subgraph_view(fg)
        nv = nx.subgraph_view(ng)

    fdeep = [(k, {kk: dict(vv) for kk, vv in dict(v).items()}) for k, v in fv.adj.items()]
    ndeep = [(k, {kk: dict(vv) for kk, vv in dict(v).items()}) for k, v in nv.adj.items()]
    assert fdeep == ndeep


def _view_snapshot(graph):
    if graph.is_multigraph():
        edges = list(graph.edges(keys=True, data=True))
    else:
        edges = list(graph.edges(data=True))
    return {
        "nodes": list(graph),
        "node_data": list(graph.nodes(data=True)),
        "edges": edges,
        "degree": dict(graph.degree()),
        "adj": {
            node: sorted(graph.adj[node])
            for node in graph
        },
    }


def test_upstream_networkx_subgraph_view_filters_fnx_graph_private_storage():
    fg = fnx.Graph()
    fg.add_edges_from([(0, 1, {"weight": 2}), (1, 2, {"weight": 3}), (2, 3)])
    ng = nx.Graph()
    ng.add_edges_from([(0, 1, {"weight": 2}), (1, 2, {"weight": 3}), (2, 3)])

    fv = nx.subgraph_view(fg, filter_node=lambda node: node != 2)
    nv = nx.subgraph_view(ng, filter_node=lambda node: node != 2)

    assert list(fv) == list(nv)
    assert list(fv.nodes(data=True)) == list(nv.nodes(data=True))
    assert list(fv.edges(data=True)) == list(nv.edges(data=True))
    assert {node: sorted(fv.adj[node]) for node in fv} == {
        node: sorted(nv.adj[node]) for node in nv
    }
    assert dict(fv.degree()) == dict(nv.degree())
    assert fv.has_edge(0, 1) is nv.has_edge(0, 1)
    assert fv.has_edge(1, 2) is nv.has_edge(1, 2)


def test_upstream_networkx_subgraph_view_filters_fnx_digraph_succ_pred():
    fg = fnx.DiGraph()
    fg.add_edges_from([("a", "b", {"weight": 2}), ("b", "c"), ("c", "a")])
    ng = nx.DiGraph()
    ng.add_edges_from([("a", "b", {"weight": 2}), ("b", "c"), ("c", "a")])

    fv = nx.subgraph_view(fg, filter_edge=lambda u, v: (u, v) != ("b", "c"))
    nv = nx.subgraph_view(ng, filter_edge=lambda u, v: (u, v) != ("b", "c"))

    assert list(fv) == list(nv)
    assert list(fv.edges(data=True)) == list(nv.edges(data=True))
    assert {node: sorted(fv.succ[node]) for node in fv} == {
        node: sorted(nv.succ[node]) for node in nv
    }
    assert {node: sorted(fv.pred[node]) for node in fv} == {
        node: sorted(nv.pred[node]) for node in nv
    }
    assert dict(fv.degree()) == dict(nv.degree())
    assert fv.has_edge("a", "b") is nv.has_edge("a", "b")
    assert fv.has_edge("b", "c") is nv.has_edge("b", "c")


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
@pytest.mark.parametrize("utility_name", ["induced_subgraph", "restricted_view"])
def test_upstream_networkx_view_helpers_accept_fnx_graphs(fnx_ctor, nx_ctor, utility_name):
    fg = fnx_ctor()
    ng = nx_ctor()
    for graph in (fg, ng):
        graph.add_node("a", color="red")
        graph.add_node("d", color="hidden")
        if graph.is_multigraph():
            graph.add_edge("a", "b", key="keep", weight=1)
            graph.add_edge("b", "c", key="drop", weight=2)
            graph.add_edge("c", "d", key="hidden", weight=3)
        else:
            graph.add_edge("a", "b", weight=1)
            graph.add_edge("b", "c", weight=2)
            graph.add_edge("c", "d", weight=3)

    if utility_name == "induced_subgraph":
        fv = nx.induced_subgraph(fg, ["a", "b", "c"])
        nv = nx.induced_subgraph(ng, ["a", "b", "c"])
    elif fg.is_multigraph():
        fv = nx.restricted_view(fg, ["d"], [("b", "c", "drop")])
        nv = nx.restricted_view(ng, ["d"], [("b", "c", "drop")])
    else:
        fv = nx.restricted_view(fg, ["d"], [("b", "c")])
        nv = nx.restricted_view(ng, ["d"], [("b", "c")])

    assert fv.is_directed() is nv.is_directed()
    assert fv.is_multigraph() is nv.is_multigraph()
    assert _view_snapshot(fv) == _view_snapshot(nv)


@pytest.mark.parametrize("attr_name", ["succ", "pred"])
def test_digraph_succ_and_pred_expose_mapping_helpers(attr_name):
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2), (2, 3), (3, 4)])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2), (2, 3), (3, 4)])

    fa = getattr(fg, attr_name)
    na = getattr(ng, attr_name)

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fa, attr)

    assert list(fa.keys()) == list(na.keys())
    assert [(k, dict(v)) for k, v in fa.items()] == [(k, dict(v)) for k, v in na.items()]
    assert [dict(v) for v in fa.values()] == [dict(v) for v in na.values()]
    assert fa.get(99) is na.get(99) is None
    assert fa.get(99, "sentinel") == na.get(99, "sentinel")
    assert dict(fa.get(1)) == dict(na.get(1))
    # dict() conversion must produce a node-keyed mapping, not raise ValueError
    # or unpack neighbor tuples as (k, v) pairs.
    assert dict(fa) == dict(na)


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_edge_subgraph_adj_exposes_mapping_helpers(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edges_from([(1, 2), (2, 3), (3, 4)])
    ng = nx_ctor()
    ng.add_edges_from([(1, 2), (2, 3), (3, 4)])

    fh = fg.edge_subgraph([(1, 2), (2, 3)])
    nh = ng.edge_subgraph([(1, 2), (2, 3)])

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fh.adj, attr)

    assert list(fh.adj.keys()) == list(nh.adj.keys())
    fdeep = [(k, {kk: dict(vv) for kk, vv in dict(v).items()}) for k, v in fh.adj.items()]
    ndeep = [(k, {kk: dict(vv) for kk, vv in dict(v).items()}) for k, v in nh.adj.items()]
    assert fdeep == ndeep
    assert fh.adj.get(99) is nh.adj.get(99) is None
    assert dict(fh.adj.get(1)) == dict(nh.adj.get(1))
    # dict() conversion must produce {node: filtered-adj}, not raise ValueError.
    fdeep_dict = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in dict(fh.adj).items()}
    ndeep_dict = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in dict(nh.adj).items()}
    assert fdeep_dict == ndeep_dict


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_multigraph_edges_satisfies_keyed_mapping_protocol(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edge("a", "b", key="k1", weight=3)
    fg.add_edge("b", "c", key="k2", weight=5)
    ng = nx_ctor()
    ng.add_edge("a", "b", key="k1", weight=3)
    ng.add_edge("b", "c", key="k2", weight=5)

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fg.edges, attr)

    # dict() must produce {(u, v, k): attrs}, not {u: v}.
    assert dict(fg.edges) == dict(ng.edges)
    assert list(fg.edges.keys()) == list(ng.edges.keys())
    assert list(fg.edges.items()) == list(ng.edges.items())
    assert list(fg.edges.values()) == list(ng.edges.values())

    # __getitem__ with keyed 3-tuple returns edge attrs.
    assert fg.edges[("a", "b", "k1")] == ng.edges[("a", "b", "k1")]
    # get() matches upstream on hit / miss / sentinel.
    assert fg.edges.get(("a", "b", "k1")) == ng.edges.get(("a", "b", "k1"))
    assert fg.edges.get(("x", "y", "z")) is ng.edges.get(("x", "y", "z")) is None
    assert fg.edges.get(("x", "y", "z"), "sentinel") == ng.edges.get(
        ("x", "y", "z"), "sentinel"
    )


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_multigraph_adj_satisfies_mapping_protocol(fnx_ctor, nx_ctor):
    from collections.abc import Mapping

    fg = fnx_ctor()
    fg.add_edge("a", "b", weight=3)
    fg.add_edge("b", "c")
    ng = nx_ctor()
    ng.add_edge("a", "b", weight=3)
    ng.add_edge("b", "c")

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fg.adj, attr)

    # dict() must produce {node: adjacency-view-like}, not unpack 2-tuples.
    fdeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in fg.adj.items()}
    ndeep = {k: {kk: dict(vv) for kk, vv in dict(v).items()} for k, v in ng.adj.items()}
    assert fdeep == ndeep

    # get() returns Mapping on hit, None on miss.
    fv = fg.adj.get("a")
    nv = ng.adj.get("a")
    assert isinstance(fv, Mapping)
    assert {k: dict(v) for k, v in dict(fv).items()} == {
        k: dict(v) for k, v in dict(nv).items()
    }
    assert fg.adj.get("missing") is ng.adj.get("missing") is None


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
    ],
)
def test_simple_graph_nodes_satisfies_mapping_protocol(fnx_ctor, nx_ctor):
    """Bead franken_networkx-yxpi: Graph.nodes / DiGraph.nodes must
    satisfy the ordinary NodeView mapping contract — dict(G.nodes) must
    yield {node: attrs}, not raise ValueError("dictionary update
    sequence element #0 has length 1; 2 is required").
    """
    fg = fnx_ctor()
    fg.add_node("a", color="red")
    fg.add_node("b")
    ng = nx_ctor()
    ng.add_node("a", color="red")
    ng.add_node("b")

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fg.nodes, attr)

    assert dict(fg.nodes) == dict(ng.nodes)
    assert list(fg.nodes.keys()) == list(ng.nodes.keys())
    assert list(fg.nodes.items()) == list(ng.nodes.items())
    assert list(fg.nodes.values()) == list(ng.nodes.values())
    assert fg.nodes.get("a") == ng.nodes.get("a")
    assert fg.nodes.get("missing") is ng.nodes.get("missing") is None


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_multigraph_nodes_satisfies_mapping_protocol(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_node("a", color="red")
    fg.add_node("b")
    ng = nx_ctor()
    ng.add_node("a", color="red")
    ng.add_node("b")

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(fg.nodes, attr)

    # dict() must produce {node: attrs}, not raise ValueError.
    assert dict(fg.nodes) == dict(ng.nodes)
    assert list(fg.nodes.keys()) == list(ng.nodes.keys())
    assert list(fg.nodes.items()) == list(ng.nodes.items())
    assert list(fg.nodes.values()) == list(ng.nodes.values())
    assert fg.nodes.get("a") == ng.nodes.get("a")
    assert fg.nodes.get("missing") is ng.nodes.get("missing") is None


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.Graph, nx.Graph),
        ("to_undirected", fnx.DiGraph, nx.DiGraph),
        ("to_directed", fnx.MultiGraph, nx.MultiGraph),
        ("to_undirected", fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_conversion_live_view_node_view_supports_set_algebra(direction, fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edges_from([(1, 2), (2, 3), (3, 4)])
    ng = nx_ctor()
    ng.add_edges_from([(1, 2), (2, 3), (3, 4)])

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    other = {1, 5}
    assert fv.nodes & other == nv.nodes & other
    assert other & fv.nodes == other & nv.nodes
    assert fv.nodes | other == nv.nodes | other
    assert fv.nodes - other == nv.nodes - other
    assert other - fv.nodes == other - nv.nodes
    assert fv.nodes ^ other == nv.nodes ^ other


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.Graph, nx.Graph),
        ("to_undirected", fnx.DiGraph, nx.DiGraph),
    ],
)
def test_conversion_live_view_simple_edges_supports_set_algebra(direction, fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edges_from([(1, 2), (2, 3)])
    ng = nx_ctor()
    ng.add_edges_from([(1, 2), (2, 3)])

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    other = {(1, 2), (9, 9)}
    assert fv.edges & other == nv.edges & other
    assert fv.edges | other == nv.edges | other
    assert fv.edges - other == nv.edges - other
    assert fv.edges ^ other == nv.edges ^ other
    # Reflected
    assert other & fv.edges == other & nv.edges
    assert other | fv.edges == other | nv.edges


@pytest.mark.parametrize("class_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_set_membership_on_converted_reversed_and_assigned_views(class_name):
    from collections.abc import Mapping, Set

    def outcomes(mod):
        graph = getattr(mod, class_name)()
        graph.add_edges_from([(1, 2), (1, 2), (3, 2)])
        if graph.is_directed():
            views = [graph.reverse(copy=False), graph.to_undirected(as_view=True)]
        else:
            views = [graph.to_directed(as_view=True)]
        # Use a different backing graph for the private-node assignment.
        assigned = getattr(mod, class_name)()
        assigned.add_edges_from([(1, 2), (1, 2), (3, 2)])
        assigned._node = {node: {} for node in (1, 2, 3)}
        views.append(assigned)
        results = []
        for view in views:
            edges, nodes = view.edges, view.nodes
            assert isinstance(edges, Set) and isinstance(edges, Mapping)
            assert isinstance(nodes, Set) and isinstance(nodes, Mapping)
            probes = [(2, 1), (1, 2), (2, 3), (9, 9)]
            for operand in (probes, set(probes), frozenset(probes)):
                results.append(list(operand - edges))
                results.append(list(edges & operand))
                results.append(list(operand | edges))
                results.append(list(operand ^ edges))
            if view.is_multigraph():
                results.append(list(edges & [(1, 2, 1), (1, 2, 99), (2, 1)]))
            results.append(edges.isdisjoint([(2, 3)]))
            results.append(nodes() >= {1, 2})
            with pytest.raises(TypeError):
                nodes() <= [1, 2, 3]

        rows = assigned.nodes(data="color", default="absent")
        assigned._node[1]["color"] = "red"
        assigned._node[7] = {}
        results.append(list(rows))
        return results

    assert outcomes(fnx) == outcomes(nx)


@pytest.mark.parametrize(
    ("direction", "fnx_ctor", "nx_ctor"),
    [
        ("to_directed", fnx.MultiGraph, nx.MultiGraph),
        ("to_undirected", fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_conversion_live_view_keyed_edge_query_returns_view(direction, fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    fg.add_edge("a", "b", key="k1", weight=3)
    fg.add_edge("a", "b", key="k2")
    ng = nx_ctor()
    ng.add_edge("a", "b", key="k1", weight=3)
    ng.add_edge("a", "b", key="k2")

    fv = getattr(fg, direction)(as_view=True)
    nv = getattr(ng, direction)(as_view=True)

    fkv = fv.edges(keys=True)
    nkv = nv.edges(keys=True)

    # Not a plain list — view-backed object with iter/len/contains/set algebra.
    assert not isinstance(fkv, list)
    # Set-equality (order may differ for to_undirected merging two parallel edges).
    assert set(fkv) == set(nkv)
    assert len(fkv) == len(nkv)
    assert (("a", "b", "k1") in fkv) is (("a", "b", "k1") in nkv)
    other = {("a", "b", "k1"), ("z", "z", "z")}
    assert (fkv & other) == (nkv & other)
    assert (fkv | other) == (nkv | other)
    assert (fkv - other) == (nkv - other)
    assert (fkv ^ other) == (nkv ^ other)


def test_digraph_edge_subgraph_preserves_node_iteration_order():
    fg = fnx.DiGraph()
    fg.add_edge("a", "b")
    fg.add_edge("b", "c")
    ng = nx.DiGraph()
    ng.add_edge("a", "b")
    ng.add_edge("b", "c")

    # Each selected edge produces the same node ordering as upstream.
    assert list(fg.edge_subgraph([("a", "b")])) == list(ng.edge_subgraph([("a", "b")]))
    assert list(fg.edge_subgraph([("b", "c")])) == list(ng.edge_subgraph([("b", "c")]))
    assert list(fg.edge_subgraph([("a", "b"), ("b", "c")])) == list(
        ng.edge_subgraph([("a", "b"), ("b", "c")])
    )


def test_restricted_view_with_filter_preserves_edge_view_parity():
    fg = fnx.Graph()
    fg.add_edges_from([(1, 2), (2, 3), (3, 4)])
    ng = nx.Graph()
    ng.add_edges_from([(1, 2), (2, 3), (3, 4)])

    fv = fnx.restricted_view(fg, [3], [])
    nv = nx.restricted_view(ng, [3], [])

    assert list(fv.edges) == list(nv.edges)
    assert list(fv.edges.data()) == list(nv.edges.data())


def test_reverse_view_adj_exposes_mapping_helpers():
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2), (2, 3), (3, 4)])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2), (2, 3), (3, 4)])

    frv = fnx.reverse_view(fg)
    nrv = nx.reverse_view(ng)

    for attr in ("items", "keys", "values", "get"):
        assert hasattr(frv.adj, attr), f"reverse_view.adj is missing {attr}"

    assert list(frv.adj.keys()) == list(nrv.adj.keys())
    assert [(k, dict(v)) for k, v in frv.adj.items()] == [
        (k, dict(v)) for k, v in nrv.adj.items()
    ]
    assert [dict(v) for v in frv.adj.values()] == [dict(v) for v in nrv.adj.values()]
    assert frv.adj.get(99) is None
    assert frv.adj.get(99, "sentinel") == "sentinel"


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_add_weighted_edges_from_streams_partial_progress(fnx_ctor, nx_ctor):
    def exploding_edges():
        yield (1, 2, 3)
        raise RuntimeError("boom")

    fg = fnx_ctor()
    ng = nx_ctor()

    with pytest.raises(RuntimeError, match="boom"):
        fg.add_weighted_edges_from(exploding_edges())
    with pytest.raises(RuntimeError, match="boom"):
        ng.add_weighted_edges_from(exploding_edges())

    assert list(fg.edges(data=True)) == list(ng.edges(data=True))


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor", "bad_edge", "exc_type", "message"),
    [
        (fnx.Graph, nx.Graph, [None, 4, 5], ValueError, "None cannot be a node"),
        (fnx.DiGraph, nx.DiGraph, [[], 4, 5], TypeError, "unhashable type: 'list'"),
        (fnx.MultiGraph, nx.MultiGraph, [None, 4, 5], ValueError, "None cannot be a node"),
        (
            fnx.MultiDiGraph,
            nx.MultiDiGraph,
            [[], 4, 5],
            TypeError,
            "unhashable type: 'list'",
        ),
    ],
)
def test_add_weighted_edges_from_preserves_prior_edges_before_bad_endpoint(
    fnx_ctor,
    nx_ctor,
    bad_edge,
    exc_type,
    message,
):
    fg = fnx_ctor()
    ng = nx_ctor()
    edges = [(1, 2, 3), bad_edge]

    with pytest.raises(exc_type, match=message):
        fg.add_weighted_edges_from(edges)
    with pytest.raises(exc_type, match=message):
        ng.add_weighted_edges_from(edges)

    assert list(fg.edges(data=True)) == list(ng.edges(data=True))


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_add_weighted_edges_from_accepts_non_string_weight_key(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    ng = nx_ctor()

    fg.add_weighted_edges_from([(1, 2, 3)], weight=("w",))
    ng.add_weighted_edges_from([(1, 2, 3)], weight=("w",))

    assert list(fg.edges(data=True)) == list(ng.edges(data=True))


@pytest.mark.parametrize(
    ("fnx_ctor", "nx_ctor"),
    [
        (fnx.Graph, nx.Graph),
        (fnx.DiGraph, nx.DiGraph),
        (fnx.MultiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_add_weighted_edges_from_weight_value_overrides_common_attr(fnx_ctor, nx_ctor):
    fg = fnx_ctor()
    ng = nx_ctor()

    fg.add_weighted_edges_from([(1, 2, 3)], weight="w", w=9, color="red")
    ng.add_weighted_edges_from([(1, 2, 3)], weight="w", w=9, color="red")

    assert list(fg.edges(data=True)) == list(ng.edges(data=True))
