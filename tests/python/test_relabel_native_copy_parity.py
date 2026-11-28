"""Differential lock for br-r37-c1-native-relabel-attr-roundtrip-u3vvm.

`relabel_nodes(G, mapping, copy=True)` on an exact simple ``Graph`` with a dict
mapping now routes to `PyGraph::_native_relabel_copy`, which clones the store
`AttrMap` Rust-to-Rust and copies the Python mirror with `PyDict_Copy` instead
of materializing every attr dict out of the graph and re-ingesting it.

Everything here compares against the live networkx in the environment, because
the kernel's whole job is to be indistinguishable from the path it replaces.
The cases that matter are the ones where it must NOT take over:

* a MERGING mapping (two nodes onto one) — order-sensitive attr merge, stays on
  the Python path,
* a mapping target of ``None`` — not a legal node; `read_gexf(relabel=True)`
  depends on the ValueError, and an earlier version of the kernel swallowed it,
  which is why that case is pinned here explicitly,
* non-scalar attr values (tuples, lists, None), which live only in the Python
  mirror and would be silently dropped by a store-only clone.
"""

from __future__ import annotations

import copy
import pickle
import random

import networkx as nx
import pytest

import franken_networkx as fnx

SCALARS = {"w": 2, "f": 1.5, "s": "x", "b": True}
NONSCALARS = {"pos": (1, 2), "tags": ["a", "b"], "none": None}


def _build(lib, *, nattrs=3, nonscalar=False, n=30, e=70, seed=11, graph_attr=True):
    rng = random.Random(seed)
    graph = lib.Graph()
    attrs = {f"a{i}": i for i in range(nattrs)}
    if nonscalar:
        attrs = {**attrs, **NONSCALARS}
    graph.add_nodes_from((f"n{i}", dict(attrs)) for i in range(n))
    seen: set[tuple[int, int]] = set()
    while len(seen) < e:
        a, b = rng.randrange(n), rng.randrange(n)
        if a == b:
            continue
        pair = (min(a, b), max(a, b))
        if pair in seen:
            continue
        seen.add(pair)
        graph.add_edge(f"n{pair[0]}", f"n{pair[1]}", **attrs)
    if graph_attr:
        graph.graph["level"] = "top"
    return graph


def _pair(**kwargs):
    return _build(nx, **kwargs), _build(fnx, **kwargs)


def _shape(graph):
    return (
        list(graph.nodes()),
        list(graph.edges()),
        [dict(d) for _, d in graph.nodes(data=True)],
        [dict(d) for _, _, d in graph.edges(data=True)],
        dict(graph.graph),
    )


MAPPINGS = {
    "offset": lambda n: {f"n{i}": f"n{i + 500}" for i in range(n)},
    "prefix": lambda n: {f"n{i}": f"z{i}" for i in range(n)},
    "to-int": lambda n: {f"n{i}": i * 3 for i in range(n)},
    "to-tuple": lambda n: {f"n{i}": (i, "t") for i in range(n)},
    "partial": lambda n: {f"n{i}": f"p{i}" for i in range(0, n, 2)},
    "swap-two": lambda n: {"n0": "n1", "n1": "n0"},
    "empty": lambda n: {},
    "merging": lambda n: {f"n{i}": "ALL" for i in range(n)},
    "collide-unmapped": lambda n: {"n0": "n1"},
}


@pytest.mark.parametrize("mapping_name", list(MAPPINGS))
@pytest.mark.parametrize("nattrs", [0, 1, 5])
@pytest.mark.parametrize("nonscalar", [False, True], ids=["scalar", "nonscalar"])
def test_relabel_copy_matches_networkx(mapping_name, nattrs, nonscalar):
    gnx, gfx = _pair(nattrs=nattrs, nonscalar=nonscalar)
    mapping = MAPPINGS[mapping_name](30)
    assert _shape(fnx.relabel_nodes(gfx, mapping, copy=True)) == _shape(
        nx.relabel_nodes(gnx, mapping, copy=True)
    )


@pytest.mark.parametrize("seed", range(5))
def test_relabel_copy_matches_networkx_across_seeds(seed):
    gnx, gfx = _build(nx, seed=seed, nonscalar=True), _build(fnx, seed=seed, nonscalar=True)
    mapping = {f"n{i}": f"r{i}" for i in range(30)}
    assert _shape(fnx.relabel_nodes(gfx, mapping, copy=True)) == _shape(
        nx.relabel_nodes(gnx, mapping, copy=True)
    )


def test_relabel_to_none_raises_like_networkx():
    """`None` is not a legal node — `read_gexf(relabel=True)` relies on this.

    An earlier version of the kernel canonicalized the target instead of
    letting the established path reject it, which silently turned this
    ValueError into a graph containing a ``None`` node.
    """
    gnx, gfx = _pair(nattrs=1)
    mapping = {"n0": None}
    with pytest.raises(ValueError, match="None"):
        nx.relabel_nodes(gnx, mapping, copy=True)
    with pytest.raises(ValueError, match="None"):
        fnx.relabel_nodes(gfx, mapping, copy=True)


def test_relabel_result_does_not_alias_the_source():
    """The store clone and the mirror copy must both be independent."""
    _, gfx = _pair(nattrs=2, nonscalar=True)
    relabeled = fnx.relabel_nodes(gfx, {f"n{i}": f"r{i}" for i in range(30)}, copy=True)

    relabeled.nodes["r0"]["injected"] = 1
    relabeled.edges[list(relabeled.edges())[0]]["injected"] = 1
    relabeled.graph["injected"] = 1

    assert "injected" not in gfx.nodes["n0"]
    assert "injected" not in gfx.graph
    assert all("injected" not in d for _, _, d in gfx.edges(data=True))
    # And the source's own attrs are still intact and unrenamed.
    assert "n0" in gfx and "r0" not in gfx


def test_relabel_result_is_live_and_mutable():
    """The result is an ordinary graph, not a frozen snapshot."""
    gnx, gfx = _pair(nattrs=1)
    mapping = {f"n{i}": f"r{i}" for i in range(30)}
    hnx = nx.relabel_nodes(gnx, mapping, copy=True)
    hfx = fnx.relabel_nodes(gfx, mapping, copy=True)
    for graph in (hnx, hfx):
        graph.add_edge("brand", "new", weight=9)
        graph.nodes["r0"]["late"] = 2
    assert _shape(hfx) == _shape(hnx)


def test_relabel_after_attribute_mutation_sees_the_write():
    """A write through the live mirror must survive the relabel.

    Node-attr writes are not tracked by `edges_dirty`, so the kernel refreshes
    node attrs from the mirror where one exists. This is the case that would
    break if it cloned the store blindly.
    """
    gnx, gfx = _pair(nattrs=1)
    for graph in (gnx, gfx):
        graph.nodes["n0"]["mutated"] = "yes"
        graph.edges["n0", list(graph["n0"])[0]]["mutated"] = "yes"
    mapping = {f"n{i}": f"r{i}" for i in range(30)}
    assert _shape(fnx.relabel_nodes(gfx, mapping, copy=True)) == _shape(
        nx.relabel_nodes(gnx, mapping, copy=True)
    )


def test_relabel_copy_false_is_untouched():
    """The kernel is copy=True only."""
    gnx, gfx = _pair(nattrs=2)
    mapping = {f"n{i}": f"r{i}" for i in range(30)}
    rnx = nx.relabel_nodes(gnx, mapping, copy=False)
    rfx = fnx.relabel_nodes(gfx, mapping, copy=False)
    assert rfx is gfx
    assert _shape(rfx) == _shape(rnx)


@pytest.mark.parametrize("cls_name", ["DiGraph", "MultiGraph", "MultiDiGraph"])
def test_other_graph_classes_still_match(cls_name):
    """The kernel is gated to exact simple Graph; siblings keep the old path."""
    gnx, gfx = getattr(nx, cls_name)(), getattr(fnx, cls_name)()
    for graph in (gnx, gfx):
        graph.add_nodes_from((f"n{i}", {"w": i}) for i in range(8))
        for i in range(7):
            graph.add_edge(f"n{i}", f"n{i + 1}", w=i)
    mapping = {f"n{i}": f"r{i}" for i in range(8)}
    assert _shape(fnx.relabel_nodes(gfx, mapping, copy=True)) == _shape(
        nx.relabel_nodes(gnx, mapping, copy=True)
    )


def test_callable_mapping_matches_networkx():
    """A callable is pre-resolved to a dict before the kernel sees it."""
    gnx, gfx = _pair(nattrs=2)
    assert _shape(fnx.relabel_nodes(gfx, lambda n: f"c_{n}", copy=True)) == _shape(
        nx.relabel_nodes(gnx, lambda n: f"c_{n}", copy=True)
    )


def _private_relabel_graph(lib, graph_type, attributed):
    graph = getattr(lib, graph_type)()
    graph.graph.update(name="logical graph", payload=["graph metadata"])
    graph.add_nodes_from([
        (0, {"discard_on_merge": True} if attributed else {}),
        (1, {}),
        (2, {"payload": ["node value"]} if attributed else {}),
        (3, {"isolated": True} if attributed else {}),
    ])
    for u, v, weight in [(0, 2, 3), (1, 2, 7), (2, 0, 11)]:
        graph.add_edge(u, v, **({"weight": weight} if attributed else {}))
    return graph


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize("representation", ["pickle", "shallow", "assigned"])
@pytest.mark.parametrize("attributed", [False, True])
@pytest.mark.parametrize("mapping_name", ["full", "partial", "collision", "identity", "empty"])
def test_relabel_copy_preserves_private_graph_storage(
    graph_type, representation, attributed, mapping_name
):
    expected_source = _private_relabel_graph(nx, graph_type, attributed)
    graph = _private_relabel_graph(fnx, graph_type, attributed)
    if representation == "pickle":
        graph = pickle.loads(pickle.dumps(graph))
    elif representation == "shallow":
        graph = copy.copy(graph)
    else:
        logical = _private_relabel_graph(nx, graph_type, attributed)
        graph = getattr(fnx, graph_type)()
        graph.add_edge("stale native source", "stale native target")
        graph.graph.update(logical.graph)
        graph._node = logical._node
        if logical.is_directed():
            graph._succ = logical._succ
            graph._pred = logical._pred
        graph._adj = logical._adj

    assert fnx._has_networkx_private_storage(graph)
    mapping = {
        "full": {node: f"r{node}" for node in expected_source},
        "partial": {0: "renamed"},
        "collision": {0: 1},
        "identity": {node: node for node in expected_source},
        "empty": {},
    }[mapping_name]
    before = _shape(graph)
    expected = nx.relabel_nodes(expected_source, mapping, copy=True)
    actual = fnx.relabel_nodes(graph, mapping, copy=True)

    assert type(actual) is getattr(fnx, graph_type)
    assert actual is not graph
    assert _shape(actual) == _shape(expected)
    assert _shape(graph) == before
    # Copying creates fresh attribute dictionaries while keeping nested values.
    target = mapping.get(2, 2)
    assert actual.nodes[target] is not graph.nodes[2]
    if attributed:
        assert actual.nodes[target]["payload"] is graph.nodes[2]["payload"]
    assert actual.graph["payload"] is graph.graph["payload"]
    actual.nodes[target]["result only"] = True
    actual.graph["result only"] = True
    assert "result only" not in graph.nodes[2]
    assert "result only" not in graph.graph
