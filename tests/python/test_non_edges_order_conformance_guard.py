"""Order-exact conformance guard for non_edges (default-ebunch substrate).

non_edges underpins the default-ebunch link-prediction path; the swarm optimized
it to a native node-key-snapshot + raw-neighbor-row substrate (ledger 9143), whose
keep criterion is "preserving NetworkX set-pop pair semantics". This pins that:
non_edges(G) yields exactly nx's pairs in nx's order, for Graph and DiGraph,
including isolated nodes and near-complete graphs.

Cache and provider tests compare suspended iterators against NetworkX.
"""

from __future__ import annotations

import random

import pytest
import networkx as nx
import franken_networkx as fnx


@pytest.mark.parametrize("cls,ncls", [(fnx.Graph, nx.Graph), (fnx.DiGraph, nx.DiGraph)])
@pytest.mark.parametrize("seed", range(20))
def test_non_edges_order_exact(cls, ncls, seed):
    r = random.Random(seed)
    n = r.randint(5, 12)
    directed = cls is fnx.DiGraph
    edges = [(u, v) for u in range(n) for v in range(n)
             if u != v and (directed or u < v) and r.random() < 0.4]
    fg = cls(list(edges)); fg.add_nodes_from(range(n))
    ng = ncls(list(edges)); ng.add_nodes_from(range(n))
    # nx's non_edges order is deterministic (set-pop over the adjacency) — match it.
    assert list(fnx.non_edges(fg)) == list(nx.non_edges(ng))


@pytest.mark.parametrize("cls,ncls", [(fnx.Graph, nx.Graph), (fnx.DiGraph, nx.DiGraph)])
def test_non_edges_edge_shapes(cls, ncls):
    # complete graph -> no non-edges; empty graph with isolated nodes -> all pairs.
    k = cls(); nk = ncls()
    k.add_nodes_from(range(4)); nk.add_nodes_from(range(4))
    directed = cls is fnx.DiGraph
    for u in range(4):
        for v in range(4):
            if u != v and (directed or u < v):
                k.add_edge(u, v); nk.add_edge(u, v)
    assert list(fnx.non_edges(k)) == list(nx.non_edges(nk))   # complete -> []

    iso = cls(); niso = ncls()
    iso.add_nodes_from(range(4)); niso.add_nodes_from(range(4))
    assert list(fnx.non_edges(iso)) == list(nx.non_edges(niso))  # all pairs


def _large_sparse_graphs():
    fg = fnx.Graph()
    ng = nx.Graph()
    fg.add_nodes_from(range(140))
    ng.add_nodes_from(range(140))
    edges = [(i, i + 1) for i in range(0, 120, 3)]
    fg.add_edges_from(edges)
    ng.add_edges_from(edges)
    return fg, ng


def test_non_edges_row_cache_preserves_order_on_warm_call():
    fg, ng = _large_sparse_graphs()

    assert list(fnx.non_edges(fg)) == list(nx.non_edges(ng))
    assert "_fnx_non_edges_row_cache" in vars(fg)
    assert list(fnx.non_edges(fg)) == list(nx.non_edges(ng))


def test_non_edges_row_cache_sees_pre_iteration_mutation():
    fg, ng = _large_sparse_graphs()
    assert list(fnx.non_edges(fg)) == list(nx.non_edges(ng))

    fg_iter = fnx.non_edges(fg)
    ng_iter = nx.non_edges(ng)
    fg.add_edge(2, 3)
    ng.add_edge(2, 3)

    assert list(fg_iter) == list(ng_iter)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda g: g.add_node(200),
        lambda g: g.add_edge(2, 3),
        lambda g: g.remove_edge(0, 1),
    ],
)
def test_non_edges_row_cache_falls_back_after_row_boundary_mutation(mutate):
    fg, ng = _large_sparse_graphs()
    assert list(fnx.non_edges(fg)) == list(nx.non_edges(ng))

    fg_iter = fnx.non_edges(fg)
    ng_iter = nx.non_edges(ng)
    assert next(fg_iter) == next(ng_iter)
    mutate(fg)
    mutate(ng)

    assert list(fg_iter) == list(ng_iter)


def test_non_edges_row_cache_preserves_node_removal_exception():
    fg, ng = _large_sparse_graphs()
    assert list(fnx.non_edges(fg)) == list(nx.non_edges(ng))

    fg_iter = fnx.non_edges(fg)
    ng_iter = nx.non_edges(ng)
    assert next(fg_iter) == next(ng_iter)
    fg.remove_node(139)
    ng.remove_node(139)

    with pytest.raises(KeyError) as fnx_exc:
        list(fg_iter)
    with pytest.raises(KeyError) as nx_exc:
        list(ng_iter)
    assert str(fnx_exc.value) == str(nx_exc.value)


def test_warm_non_edges_keeps_original_set_order_after_mutation():
    # These labels leave collisions and vacated slots in the set as it pops.
    labels = random.Random(2).sample(range(65536), 140)
    graphs = [module.empty_graph(labels) for module in (fnx, nx)]
    expected = list(nx.non_edges(graphs[1]))
    assert list(fnx.non_edges(graphs[0])) == expected

    streams = [module.non_edges(graph) for module, graph in zip((fnx, nx), graphs)]
    assert next(streams[0]) == next(streams[1])
    for graph in graphs:
        graph.add_edge(labels[20], labels[30])
    assert list(streams[0]) == list(streams[1])


@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("predict", [False, True])
def test_non_edges_resumes_with_current_adjacency_provider(warm, predict, monkeypatch):
    def consume(module):
        graph = module.empty_graph(140)
        if warm:
            list(module.non_edges(graph))
        make_stream = module.preferential_attachment if predict else module.non_edges
        stream = make_stream(graph)
        first = next(stream)
        with monkeypatch.context() as patch:
            original = type(graph).__getitem__

            # Replace one row while the first row's iterator is suspended.
            def get_row(owner, node):
                return {2: {}, 3: {}} if node == 1 else original(owner, node)

            patch.setattr(type(graph), "__getitem__", get_row)
            remainder = list(stream)
        # A transient provider must not poison later calls on the ordinary graph.
        return first, remainder, list(module.non_edges(graph))

    assert consume(fnx) == consume(nx)


def test_warm_non_edges_observes_replaced_private_adjacency():
    def consume(module):
        graph = module.empty_graph(140)
        list(module.non_edges(graph))
        stream = module.non_edges(graph)
        next(stream)
        graph._adj = {n: {} for n in graph}
        graph._adj[1][2] = graph._adj[2][1] = {}
        return list(stream)

    assert consume(fnx) == consume(nx)


def test_warm_non_edges_reads_caller_node_hashes():
    class Label:
        armed = False

        def __hash__(self):
            if self.armed:
                raise LookupError("node hash changed")
            return 300

    for module in (fnx, nx):
        label = Label()
        graph = module.empty_graph(140)
        graph.add_node(label)
        list(module.non_edges(graph))
        label.armed = True
        stream = module.non_edges(graph)
        with pytest.raises(LookupError, match="node hash changed"):
            next(stream)


@pytest.mark.parametrize("name", ["DiGraph", "MultiDiGraph"])
def test_directed_non_edges_respects_collision_order(name):
    rng = random.Random(0)
    labels = rng.sample(range(65536), 140)
    edges = [(rng.choice(labels), rng.choice(labels)) for _ in range(450)]

    def collect(module):
        graph = getattr(module, name)()
        graph.add_nodes_from(labels)
        graph.add_edges_from(edges)
        return list(module.non_edges(graph))

    assert collect(fnx) == collect(nx)


@pytest.mark.parametrize("name", ["DiGraph", "MultiDiGraph"])
def test_directed_non_edges_reads_current_adjacency_keys_per_row(name):
    def consume(module):
        graph = getattr(module, name)()
        graph.add_nodes_from(range(4))
        stream = module.non_edges(graph)
        first = next(stream)
        graph._adj = {n: {} for n in range(5)}
        graph._adj[1][2] = {}
        return first, list(stream)

    assert consume(fnx) == consume(nx)


@pytest.mark.parametrize("name", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("reverse", [False, True])
def test_directed_non_edges_on_live_views(name, reverse):
    def consume(module):
        graph = getattr(module, name)()
        labels = [1024 * n for n in random.Random(31).sample(range(40), 40)]
        graph.add_nodes_from(labels)
        graph.add_edges_from(zip(labels, labels[1:]))
        visible = set(labels[:-3])
        view = module.subgraph_view(graph, filter_node=visible.__contains__)
        if reverse:
            view = view.reverse(copy=False)
        stream = module.non_edges(view)
        first = next(stream)
        visible.remove(labels[7])
        return first, list(stream)

    assert consume(fnx) == consume(nx)
