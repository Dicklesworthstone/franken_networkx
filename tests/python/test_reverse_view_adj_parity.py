"""Parity coverage for reverse_view adjacency mapping and item access.

Bead franken_networkx-b158: reverse_view must expose NetworkX's core
mapping interface — view.adj / view.adjacency() yield reversed-edge
adjacency with edge attributes, and view[node] returns the reversed
neighbor mapping directly.
"""

import networkx as nx
import pytest

import franken_networkx as fnx


def _deep_adjacency(view):
    return [
        (node, {nbr: dict(attrs) for nbr, attrs in inner.items()})
        for node, inner in view.adjacency()
    ]


def test_reverse_view_getitem_returns_reversed_adjacency_mapping():
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2, {"w": 3}), (2, 3)])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2, {"w": 3}), (2, 3)])

    frv = fnx.reverse_view(fg)
    nrv = nx.reverse_view(ng)

    # view[node] must return the reversed-neighbors mapping with edge attrs.
    assert dict(frv[2]) == dict(nrv[2])
    assert dict(frv[1]) == dict(nrv[1])
    assert dict(frv[3]) == dict(nrv[3])


def test_reverse_view_adjacency_yields_reversed_edge_attrs():
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2, {"w": 3}), (2, 3)])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2, {"w": 3}), (2, 3)])

    frv = fnx.reverse_view(fg)
    nrv = nx.reverse_view(ng)

    assert _deep_adjacency(frv) == _deep_adjacency(nrv)


def test_reverse_view_adj_indexing_matches_networkx():
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2), (2, 3)])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2), (2, 3)])

    frv = fnx.reverse_view(fg)
    nrv = nx.reverse_view(ng)

    # Going through .adj explicitly must produce the same dict.
    assert dict(frv.adj[2]) == dict(nrv.adj[2])
    assert dict(frv.adj[1]) == dict(nrv.adj[1])


def test_reverse_view_missing_node_raises():
    """view[missing_node] must raise, not return {}."""
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2)])
    frv = fnx.reverse_view(fg)
    with pytest.raises((KeyError, fnx.NodeNotFound, nx.NodeNotFound)):
        _ = frv[99]


def test_reverse_view_exposes_nbunch_iter():
    """Bead franken_networkx-9c3f: reverse_view exposes nbunch_iter
    matching upstream for subset+unknown, None, and single-node inputs.
    """
    fg = fnx.DiGraph()
    fg.add_edges_from([(1, 2), (2, 3)])
    ng = nx.DiGraph()
    ng.add_edges_from([(1, 2), (2, 3)])
    frv = fnx.reverse_view(fg)
    nrv = nx.reverse_view(ng)

    assert hasattr(frv, "nbunch_iter")
    assert list(frv.nbunch_iter([1, 99])) == list(nrv.nbunch_iter([1, 99]))
    assert sorted(frv.nbunch_iter(None)) == sorted(nrv.nbunch_iter(None))
    assert list(frv.nbunch_iter(2)) == list(nrv.nbunch_iter(2))


_LAZY_REVERSE_KINDS = (
    "reverse",
    "filter_then_reverse",
    "reverse_then_filter",
    "key_filter_then_reverse",
    "reverse_then_key_filter",
)


def _lazy_multidigraph_reverse(lib, kind):
    graph = lib.MultiDiGraph()
    graph.add_weighted_edges_from(
        [
            ("a", "s", 5), ("t", "a", 9),
            ("s", "t", 20), ("hidden", "s", 100),
        ]
    )
    graph.add_edge("a", "s", key="parallel", weight=40)
    graph.add_edge("a", "s", key=("route", 2), weight=12)
    graph.add_edge("a", "s", key="blocked", weight=3)
    if kind == "filter_then_reverse":
        view = graph.subgraph(["s", "a", "t"]).reverse(copy=False)
    elif kind == "reverse_then_filter":
        view = graph.reverse(copy=False).subgraph(["s", "a", "t"])
    elif kind == "key_filter_then_reverse":
        view = lib.subgraph_view(
            graph, filter_node=lambda node: node != "hidden",
            filter_edge=lambda u, v, key: key != "blocked",
        ).reverse(copy=False)
    elif kind == "reverse_then_key_filter":
        view = lib.subgraph_view(
            graph.reverse(copy=False), filter_node=lambda node: node != "hidden",
            filter_edge=lambda u, v, key: key != "blocked",
        )
    else:
        view = graph.reverse(copy=False)
    return graph, view


def _reverse_pair_items(view, access):
    if access == "getitem":
        return list(view["s"]["a"].items())
    if access in ("pred", "_pred"):
        return list(getattr(view, access)["a"]["s"].items())
    if access == "adjacency":
        return list(dict(view.adjacency())["s"]["a"].items())
    if access == "edges":
        return [
            (key, attrs) for u, v, key, attrs in view.edges(keys=True, data=True)
            if (u, v) == ("s", "a")
        ]
    return list(getattr(view, access)["s"]["a"].items())


@pytest.mark.parametrize("kind", _LAZY_REVERSE_KINDS)
@pytest.mark.parametrize("access", ["getitem", "adj", "pred", "_adj", "_pred", "adjacency", "edges"])
def test_lazy_reverse_multidigraph_attributes_write_through(kind, access):
    def mutate(lib):
        graph, view = _lazy_multidigraph_reverse(lib, kind)
        # Read through the view before touching any base-graph attribute view:
        # lazy native dictionaries must be live on their very first exposure.
        items = _reverse_pair_items(view, access)
        for key, attrs in items:
            attrs["visited"] = True
            attrs["weight"] += 0.25
            assert attrs is graph.get_edge_data("a", "s", key)
        return (
            list(view),
            [key for key, _ in items],
            [(u, v, key, dict(attrs)) for u, v, key, attrs in graph.edges(keys=True, data=True)],
        )

    expected = mutate(nx)
    assert mutate(fnx) == expected


@pytest.mark.parametrize("direction", ["adj", "pred"])
@pytest.mark.parametrize("mutation", ["add", "remove", "remove_readd"])
def test_lazy_reverse_multidigraph_held_parallel_keys_remain_live(direction, mutation):
    def mutate(lib):
        graph, view = _lazy_multidigraph_reverse(lib, "reverse")
        held = view.adj["s"]["a"] if direction == "adj" else view.pred["a"]["s"]
        if mutation == "add":
            graph.add_edge("a", "s", key=("new", 3), weight=7)
        elif mutation == "remove":
            graph.remove_edge("a", "s", key="parallel")
        else:
            for key in (0, "parallel", ("route", 2), "blocked"):
                graph.remove_edge("a", "s", key=key)
            graph.add_edge("a", "s", key="replacement", weight=8)
        fresh = view.adj["s"]["a"] if direction == "adj" else view.pred["a"]["s"]
        return (
            [(key, dict(attrs)) for key, attrs in held.items()],
            [(key, dict(attrs)) for key, attrs in fresh.items()],
        )

    assert mutate(fnx) == mutate(nx)


@pytest.mark.parametrize("kind", _LAZY_REVERSE_KINDS)
def test_lazy_reverse_multidigraph_weight_callback_changes_path_lengths(kind):
    from networkx.algorithms.shortest_paths.weighted import _dijkstra_multisource

    def distances(lib):
        graph, view = _lazy_multidigraph_reverse(lib, kind)

        def weight(u, v, keyed_attrs):
            for attrs in keyed_attrs.values():
                attrs["weight"] = 1
            # A callback may read the same original edges after updating the
            # dictionaries it received. A detached snapshot returns old costs.
            key = "parallel" if "parallel" in keyed_attrs else next(iter(keyed_attrs))
            return graph.get_edge_data(v, u, key)["weight"]

        # Exercise both graph surfaces through the same reference Python
        # search so backend dispatch cannot convert away the view under test.
        return _dijkstra_multisource(view, ["s"], weight)

    expected = distances(nx)
    assert expected["a"] == 1
    assert expected["t"] == 2
    assert distances(fnx) == expected


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("access", ["edges", "out_edges", "in_edges"])
def test_reverse_edge_mapping_reads_writes_and_held_collections(graph_class, access):
    def exercise(lib):
        graph = getattr(lib, graph_class)()
        multi = graph.is_multigraph()
        edge_key = ("route", 2)
        options = {"key": edge_key} if multi else {}
        graph.add_edge("a", "s", weight=5, **options)
        graph.add_edge("s", "a", weight=20, **options)
        view = graph.reverse(copy=False)
        edges = getattr(view, access)
        edge = ("s", "a", edge_key) if multi else ("s", "a")
        attrs = edges[edge]
        original = graph.get_edge_data("a", "s", edge_key) if multi else graph.get_edge_data("a", "s")
        assert attrs is original
        attrs["weight"] = 7
        assert original["weight"] == 7
        assert dict(edges)[edge] is attrs

        keys, items, values = edges.keys(), edges.items(), edges.values()
        snapshots = []

        def snapshot():
            snapshots.append((
                list(keys),
                [(key, dict(data)) for key, data in items],
                [dict(data) for data in values],
            ))

        snapshot()
        graph.add_edge("b", "s", weight=11, **options)
        snapshot()
        if multi:
            graph.add_edge("a", "s", key="parallel", weight=13)
            snapshot()
            graph.remove_edge("a", "s", edge_key)
        else:
            graph.remove_edge("a", "s")
        snapshot()
        missing = ("s", "missing", edge_key) if multi else ("s", "missing")
        marker = object()
        assert edges.get(missing, marker) is marker
        return snapshots

    assert exercise(fnx) == exercise(nx)


def _reverse_with_replaced_rows(lib, graph_class, *, empty=False):
    graph = getattr(lib, graph_class)()
    graph.add_nodes_from((node, {"label": f"node-{node}"}) for node in range(4))
    graph.add_edges_from([(0, 1), (1, 2), (2, 3), (3, 0)])
    graph.graph["name"] = "parent metadata"
    view = graph.reverse(copy=False)
    successors = {node: {} for node in graph}
    predecessors = {node: {} for node in graph}
    if not empty:
        for u, v, weight in [(3, 1, 7), (1, 0, 5)]:
            attrs = {"weight": weight, "payload": [u, v]}
            edge = {("route", u): attrs} if graph.is_multigraph() else attrs
            successors[u][v] = edge
            predecessors[v][u] = edge
    view._succ = successors
    view._adj = successors
    view._pred = predecessors
    return graph, view


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("query", [
    "single_source_shortest_path_length", "single_source_shortest_path",
    "single_target_shortest_path_length", "single_target_shortest_path",
    "bfs_edges", "bfs_tree", "dfs_edges", "descendants", "ancestors",
])
def test_reverse_queries_read_rows_replaced_on_the_view(graph_class, empty, query):
    """The parent's native topology must not escape through a reverse view."""
    observed = []
    for lib in (fnx, nx):
        graph, view = _reverse_with_replaced_rows(lib, graph_class, empty=empty)
        source = 0 if query.startswith("single_target") or query == "ancestors" else 3
        answer = getattr(lib, query)(view, source)
        if query in ("bfs_edges", "dfs_edges"):
            answer = list(answer)
        elif query == "bfs_tree":
            answer = list(answer), list(answer.edges)
        elif isinstance(answer, dict):
            answer = list(answer.items())
        observed.append(answer)
        assert list(graph.edges()) == [(0, 1), (1, 2), (2, 3), (3, 0)]
    assert observed[0] == observed[1]


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("direction", ["successors", "predecessors"])
def test_reverse_bfs_reads_each_replacement_direction(graph_class, direction):
    observations = []
    for lib in (fnx, nx):
        _, view = _reverse_with_replaced_rows(lib, graph_class)
        reverse = direction == "predecessors"
        observations.append(list(lib.bfs_edges(view, 0 if reverse else 3, reverse=reverse)))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("nested", [False, True])
def test_reverse_native_snapshots_follow_replaced_rows_and_later_edits(graph_class, nested):
    _, view = _reverse_with_replaced_rows(fnx, graph_class)
    _, expected = _reverse_with_replaced_rows(nx, graph_class)
    selected = view.subgraph([0, 1, 2, 3]) if nested else view

    def snapshot(graph):
        edges = graph.edges(keys=True, data=True) if graph.is_multigraph() else graph.edges(data=True)
        return dict(graph.graph), list(graph.nodes(data=True)), list(edges)

    first = fnx._materialize_view(selected)
    assert snapshot(first) == snapshot(expected.copy())
    assert fnx._reverse_view_root(view) is None
    assert fnx._view_row_root(selected) is None
    assert fnx._native_view_copy(view) is None
    # These are ordinary Python dict writes; no parent topology epoch moves.
    for graph in (view, expected):
        graph._succ[3].clear()
        graph._pred[1].pop(3)
    second = fnx._materialize_view(selected)
    assert second is not first
    assert snapshot(second) == snapshot(expected.copy())
    assert list(first.edges()) == [(1, 0), (3, 1)]


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
def test_reverse_default_adapters_keep_native_admission(graph_class):
    graph = getattr(fnx, graph_class)([(0, 1), (1, 2)])
    view = graph.reverse(copy=False)
    assert fnx._reverse_view_root(view) is graph
    assert fnx._view_row_root(view) == (graph, True, None)
    native = fnx._native_view_copy(view)
    assert native is not None
    assert list(native.edges()) == list(view.edges())


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
def test_reverse_row_admission_does_not_consume_mapping_providers(graph_class):
    outcomes = []
    for lib in (fnx, nx):
        graph = getattr(lib, graph_class)([(0, 1), (1, 2)])
        view = graph.reverse(copy=False)
        calls = []

        class Rows(dict):
            def __getitem__(self, node):
                calls.append(node)
                raise LookupError("replacement row")

        view._adj = Rows({node: {} for node in graph})
        with pytest.raises(LookupError, match="replacement row"):
            lib.single_source_shortest_path_length(view, 2)
        outcomes.append(calls)
    assert outcomes[0] == outcomes[1] == [2]


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
def test_reverse_assigned_nodes_keep_node_and_adjacency_scopes_distinct(graph_class):
    def exercise(lib):
        graph = getattr(lib, graph_class)([(0, 1), (1, 2), (2, 3)])
        view = graph.reverse(copy=False)
        view._node = {0: {"label": "zero"}, 1: {"label": "one"}}
        nodes = view.nodes
        observations = [
            list(view), len(view), view.number_of_nodes(), view.order(),
            [node in view for node in (0, 2, [])],
            [view.has_node(node) for node in (0, 2, [])],
            list(nodes(data=True)),
            list(view.nbunch_iter()), list(view.nbunch_iter([0, 2])),
            [(list(rows), len(rows)) for rows in (view.adj, view.succ, view.pred)],
            list(lib.bfs_edges(view, 0, reverse=True)),
            lib.single_source_shortest_path_length(view, 1),
        ]
        assert nodes is view.nodes
        with pytest.raises(lib.NodeNotFound, match="Source 3 is not in G"):
            lib.single_source_shortest_path_length(view, 3)
        with pytest.raises(lib.NetworkXError):
            list(view.nbunch_iter(2))
        if lib is fnx:
            assert lib._reverse_view_root(view) is None
        # An in-place node-map edit remains visible without changing the parent.
        view._node[2] = {"label": "two"}
        observations.extend([list(view), list(nodes(data=True)), len(view)])
        assert list(graph) == [0, 1, 2, 3]
        return observations

    assert exercise(fnx) == exercise(nx)


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("reader", ["neighbors", "predecessors", "is_directed"])
def test_reverse_native_admission_respects_assigned_traversal_readers(graph_class, reader):
    observations = []
    for lib in (fnx, nx):
        graph = getattr(lib, graph_class)([(0, 1), (1, 2), (2, 3)])
        view = graph.reverse(copy=False)
        calls = []
        if reader == "is_directed":
            def direction():
                calls.append("direction")
                return False
            view.is_directed = direction
        else:
            def neighbors(node):
                calls.append(node)
                return iter(())
            setattr(view, reader, neighbors)
        if lib is fnx:
            assert lib._reverse_view_root(view) is None
            assert calls == []
        reverse = reader != "neighbors"
        edges = list(lib.bfs_edges(view, 0 if reverse else 3, reverse=reverse))
        observations.append((edges, calls))
    assert observations[0] == observations[1]


@pytest.mark.parametrize("kind", _LAZY_REVERSE_KINDS)
@pytest.mark.parametrize("access", ["edges", "out_edges", "in_edges"])
def test_lazy_reverse_multidigraph_keyed_edge_lookup_writes_through(kind, access):
    def exercise(lib):
        graph, view = _lazy_multidigraph_reverse(lib, kind)
        edges = getattr(view, access)
        for edge in edges:
            u, v, key = edge
            attrs = edges[edge]
            assert attrs is graph.get_edge_data(v, u, key)
            attrs["visited"] = True
            attrs["weight"] += 0.5
        return [
            (u, v, key, dict(attrs))
            for u, v, key, attrs in graph.edges(keys=True, data=True)
        ]

    assert exercise(fnx) == exercise(nx)


def _held_reverse_row(view, access):
    if access == "getitem":
        return view["center"]
    if access == "adjacency":
        return dict(view.adjacency())["center"]
    return getattr(view, access)["center"]


@pytest.mark.parametrize("graph_class", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("access", ["getitem", "adj", "succ", "pred", "adjacency"])
@pytest.mark.parametrize("detach", ["clear", "remove_node"])
@pytest.mark.parametrize("read_before_mutation", [False, True])
def test_reverse_held_neighbor_rows_follow_edges_then_detach(
    graph_class, access, detach, read_before_mutation,
):
    def exercise(lib):
        graph = getattr(lib, graph_class)()
        multi = graph.is_multigraph()
        options = {"key": ("route", 1)} if multi else {}

        def endpoints(neighbor):
            return ("center", neighbor) if access == "pred" else (neighbor, "center")

        graph.add_edge(*endpoints("a"), weight=5, **options)
        graph.add_edge(*endpoints("b"), weight=7, **options)
        view = graph.reverse(copy=False)
        row = _held_reverse_row(view, access)
        collections = None
        snapshots = []

        def data_dict(data):
            return {key: dict(attrs) for key, attrs in data.items()} if multi else dict(data)

        def snapshot():
            nonlocal collections
            if collections is None:
                collections = row.keys(), row.items(), row.values()
            keys, items, values = collections
            snapshots.append((
                list(row), list(keys),
                [(neighbor, data_dict(data)) for neighbor, data in items],
                [data_dict(data) for data in values],
            ))

        if read_before_mutation:
            snapshot()
        graph.add_edge(*endpoints("c"), weight=11, **options)
        snapshot()
        graph.remove_edge(*endpoints("a"))
        snapshot()
        if multi:
            graph.add_edge(*endpoints("b"), key="parallel", weight=13)
            snapshot()
        if detach == "clear":
            graph.clear()
        else:
            graph.remove_node("center")
        snapshot()
        graph.add_edge(*endpoints("replacement"), weight=17, **options)
        snapshot()
        return snapshots, list(_held_reverse_row(view, access))

    assert exercise(fnx) == exercise(nx)
