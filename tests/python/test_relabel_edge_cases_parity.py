"""relabel_nodes edge-case parity with networkx.

Relabeling has subtle behaviors: a non-injective mapping (two nodes -> one
label) MERGES those nodes, mapping to an existing node merges into it, a swap
must not lose edges, and copy vs in-place differ for collisions. These are
exactly the cases where a relabel implementation silently diverges. This pins
fnx to networkx on each.

No mocks: real fnx and real networkx.
"""

from __future__ import annotations

import pytest
import networkx as nx
import franken_networkx as fnx


def _g(lib):
    return lib.Graph([(0, 1), (1, 2), (2, 3), (0, 3)])


def _edges(g):
    return sorted(tuple(sorted((str(u), str(v)))) for u, v in g.edges())


def _nodes(g):
    return sorted(map(str, g.nodes()))


def _assert_same(fg, ng):
    assert _edges(fg) == _edges(ng)
    assert _nodes(fg) == _nodes(ng)


def test_non_injective_mapping_merges_nodes():
    # 1 and 2 both -> 'X' merges them.
    _assert_same(
        fnx.relabel_nodes(_g(fnx), {1: "X", 2: "X"}, copy=True),
        nx.relabel_nodes(_g(nx), {1: "X", 2: "X"}, copy=True),
    )


def test_collision_inplace_contract():
    def outcome(lib, g):
        try:
            return ("ok", _edges(lib.relabel_nodes(g, {1: "X", 2: "X"}, copy=False)))
        except Exception as exc:  # noqa: BLE001
            return ("err", type(exc).__name__)

    f = outcome(fnx, _g(fnx))
    n = outcome(nx, _g(nx))
    assert f[0] == n[0]
    if f[0] == "err":
        assert f[1] == n[1]


def test_merge_into_existing_node():
    # Mapping 3 -> 0 merges node 3 into existing node 0.
    _assert_same(
        fnx.relabel_nodes(_g(fnx), {3: 0}),
        nx.relabel_nodes(_g(nx), {3: 0}),
    )


def test_swap_preserves_edges():
    _assert_same(
        fnx.relabel_nodes(_g(fnx), {0: 1, 1: 0}),
        nx.relabel_nodes(_g(nx), {0: 1, 1: 0}),
    )


def test_partial_mapping():
    _assert_same(
        fnx.relabel_nodes(_g(fnx), {0: "a"}),
        nx.relabel_nodes(_g(nx), {0: "a"}),
    )


def test_convert_node_labels_to_integers():
    fg = fnx.convert_node_labels_to_integers(
        fnx.Graph([("a", "b"), ("b", "c")]), first_label=10
    )
    ng = nx.convert_node_labels_to_integers(
        nx.Graph([("a", "b"), ("b", "c")]), first_label=10
    )
    _assert_same(fg, ng)


# br-r37-c1-sfemy: `_nodes` / `_edges` above map every label through `str()` and
# sort. On THIS surface that is a poor fit twice over: relabel maps between
# types (``{3: 0}`` produces an int label, ``{0: "a"}`` a str), so a relabel
# emitting the string "0" where networkx emits the int 0 compares equal; and
# relabel node ORDER is load-bearing enough that two other modules exist for it
# (test_relabel_node_order_parity, test_relabel_order_parity_vs_networkx).
_MAPPINGS = [
    ("non_injective_merge", {1: "X", 2: "X"}),
    ("merge_into_existing", {3: 0}),
    ("swap", {0: 1, 1: 0}),
    ("partial", {0: "a"}),
]


@pytest.mark.parametrize("name,mapping", _MAPPINGS)
def test_relabel_preserves_label_types_and_order(name, mapping):
    fg = fnx.relabel_nodes(_g(fnx), mapping)
    ng = nx.relabel_nodes(_g(nx), mapping)
    # `==` on raw lists compares label VALUE and TYPE, not str(label).
    assert list(fg.nodes()) == list(ng.nodes())
    assert [type(n) for n in fg.nodes()] == [type(n) for n in ng.nodes()]
    assert list(fg.edges()) == list(ng.edges())


def test_convert_node_labels_to_integers_label_types_and_order():
    fg = fnx.convert_node_labels_to_integers(
        fnx.Graph([("a", "b"), ("b", "c")]), first_label=10
    )
    ng = nx.convert_node_labels_to_integers(
        nx.Graph([("a", "b"), ("b", "c")]), first_label=10
    )
    assert list(fg.nodes()) == list(ng.nodes())
    assert [type(n) for n in fg.nodes()] == [type(n) for n in ng.nodes()]
    assert list(fg.edges()) == list(ng.edges())


def _attributed(lib):
    """br-r37-c1-sfemy: the fixture above carries NO attributes, so nothing
    tested what relabel does with them — and a MERGE has to resolve a conflict.
    """
    g = lib.Graph()
    for n in range(4):
        g.add_node(n, tag=f"t{n}")
    for u, v in [(0, 1), (1, 2), (2, 3), (0, 3)]:
        g.add_edge(u, v, w=u * 10 + v)
    return g


@pytest.mark.parametrize("name,mapping", _MAPPINGS)
def test_relabel_carries_attributes(name, mapping):
    fg = fnx.relabel_nodes(_attributed(fnx), mapping)
    ng = nx.relabel_nodes(_attributed(nx), mapping)
    assert {str(k): dict(v) for k, v in fg.nodes(data=True)} == (
        {str(k): dict(v) for k, v in ng.nodes(data=True)}
    )
    assert sorted(
        (str(u), str(v), tuple(sorted(d.items()))) for u, v, d in fg.edges(data=True)
    ) == sorted(
        (str(u), str(v), tuple(sorted(d.items()))) for u, v, d in ng.edges(data=True)
    )


def test_merge_resolves_attribute_conflict_last_writer_wins():
    """The subtle half of a non-injective merge: nodes 1 and 2 both become "X",
    so ONE set of node attributes survives. networkx keeps the LAST mapped
    node's — ``tag == "t2"``, not "t1" — and fnx matches. Pinning the winner
    matters because a merge that kept the first would still produce the right
    node and edge sets and pass every other assertion in this module
    (br-r37-c1-sfemy).
    """
    fg = fnx.relabel_nodes(_attributed(fnx), {1: "X", 2: "X"})
    ng = nx.relabel_nodes(_attributed(nx), {1: "X", 2: "X"})
    assert fg.nodes["X"] == ng.nodes["X"]
    assert fg.nodes["X"]["tag"] == "t2"


_GRAPH_CLASSES = ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"]


def _ordered_data(graph):
    edges = (
        graph.edges(keys=True, data=True)
        if graph.is_multigraph()
        else graph.edges(data=True)
    )
    return (
        [(node, list(attrs.items())) for node, attrs in graph.nodes(data=True)],
        [(edge[:-1], list(edge[-1].items())) for edge in edges],
    )


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("node_order", [("a", "b"), ("b", "a")])
@pytest.mark.parametrize("mapping_kind", ["new_label", "existing_label", "callable"])
@pytest.mark.parametrize("last_empty", [False, True])
def test_copy_relabel_replaces_merged_node_attribute_dicts(
    class_name, node_order, mapping_kind, last_empty
):
    results = []
    for lib in (fnx, nx):
        graph = getattr(lib, class_name)()
        for node in node_order:
            graph.add_node(node, **{f"only_{node}": node, "common": node})
        if last_empty:
            graph.nodes[node_order[-1]].clear()
        else:
            graph.nodes[node_order[-1]][("nonstring", 1)] = "last"
        graph.add_edge("a", "tail", only_a=1, common="a")
        graph.add_edge("b", "tail", only_b=2, common="b")
        original = _ordered_data(graph)
        if mapping_kind == "existing_label":
            mapping = {"a": "b"}
            target = "b"
        elif mapping_kind == "callable":
            mapping = lambda node: "merged" if node in {"a", "b"} else node
            target = "merged"
        else:
            # Mapping iteration order must not determine the winning attrs.
            mapping = {node: "merged" for node in reversed(node_order)}
            target = "merged"

        result = lib.relabel_nodes(graph, mapping, copy=True)
        assert dict(result.nodes[target]) == dict(graph.nodes[node_order[-1]])
        assert _ordered_data(graph) == original
        results.append(_ordered_data(result))
    assert results[0] == results[1]


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("merge", [False, True])
def test_copy_relabel_keeps_independent_dicts_and_shared_nested_values(class_name, merge):
    results = []
    for lib in (fnx, nx):
        graph = getattr(lib, class_name)()
        node_payload = ["node"]
        edge_payload = ["edge"]
        graph_payload = ["graph"]
        graph.graph["payload"] = graph_payload
        graph.add_node("a", obsolete=True)
        graph.add_node("b", payload=node_payload)
        graph.add_edge("a", "tail", earlier=True)
        graph.add_edge("b", "tail", payload=edge_payload)
        mapping = {"a": "merged", "b": "merged" if merge else "separate"}
        target = mapping["b"]

        result = lib.relabel_nodes(graph, mapping, copy=True)
        source_node_attrs = graph.nodes["b"]
        copied_node_attrs = result.nodes[target]
        source_edge_attrs = next(
            attrs for _, _, attrs in graph.edges(data=True) if "payload" in attrs
        )
        copied_edge_attrs = next(
            attrs for _, _, attrs in result.edges(data=True) if "payload" in attrs
        )
        assert copied_node_attrs is not source_node_attrs
        assert copied_edge_attrs is not source_edge_attrs
        assert result.graph is not graph.graph
        assert copied_node_attrs["payload"] is node_payload
        assert copied_edge_attrs["payload"] is edge_payload
        assert result.graph["payload"] is graph_payload
        copied_node_attrs["new"] = 1
        copied_edge_attrs["new"] = 2
        result.graph["new"] = 3
        assert "new" not in source_node_attrs
        assert "new" not in source_edge_attrs
        assert "new" not in graph.graph
        copied_node_attrs["payload"].append("shared")
        assert source_node_attrs["payload"] == ["node", "shared"]
        results.append(_ordered_data(result))
    assert results[0] == results[1]


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
def test_inplace_relabel_still_merges_node_attribute_fields(class_name):
    results = []
    for lib in (fnx, nx):
        graph = getattr(lib, class_name)()
        graph.add_node("a", only_a=1, common="a")
        graph.add_node("b", only_b=2, common="b")
        result = lib.relabel_nodes(graph, {"a": "b"}, copy=False)
        assert result is graph
        assert result.nodes["b"] == {"only_b": 2, "common": "a", "only_a": 1}
        results.append(_ordered_data(result))
    assert results[0] == results[1]


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("graph_module", [nx, fnx], ids=["networkx", "franken_networkx"])
@pytest.mark.parametrize("failure", ["invalid_target", "node_attributes", "mapping"])
def test_inplace_relabel_preserves_completed_renames_after_failure(
    class_name, graph_module, failure
):
    def run(module, relabel):
        graph = getattr(module, class_name)([(0, 1), (1, 2)])
        graph.nodes[0]["tag"] = "first"
        mapping = {0: 10, 1: 11}
        if failure == "invalid_target":
            mapping[1] = None
            error, message = ValueError, "None cannot be a node"
        elif failure == "node_attributes":
            graph.nodes[1][7] = "not a keyword"
            error, message = TypeError, "keywords must be strings"
        else:
            class FailingMapping(dict):
                def __getitem__(self, node):
                    if node == 1:
                        raise ValueError("mapping failed")
                    return super().__getitem__(node)

            mapping = FailingMapping(mapping)
            error, message = ValueError, "mapping failed"

        with pytest.raises(error, match=message):
            relabel(graph, mapping, copy=False)

        # The first rename succeeded. Its old label must not survive as an
        # isolated node when a later rename fails. Scalar attributes keep the
        # ordinary native graph eligible for batched deletion.
        assert list(graph) == [1, 2, 10]
        assert graph.nodes[10]["tag"] == "first"
        assert graph.has_edge(10, 1)
        return _ordered_data(graph)

    expected = run(nx, nx.relabel_nodes)
    assert run(graph_module, fnx.relabel_nodes) == expected


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("graph_module", [nx, fnx], ids=["networkx", "franken_networkx"])
@pytest.mark.parametrize("provider", ["subclass", "instance", "mapping", "node_reader"])
def test_inplace_relabel_callbacks_see_completed_previous_rename(
    class_name, graph_module, provider
):
    def run(module, relabel):
        observations = []
        base = getattr(module, class_name)

        def observe(graph):
            observations.append(tuple(graph))
            data = graph[1][2][0] if graph.is_multigraph() else graph[1][2]
            # This affects a later remapped edge, so stale intermediate
            # topology changes the final answer as well as the callback trace.
            data["weight"] = len(graph)

        if provider == "subclass":
            class ObservedGraph(base):
                def add_node(self, node, **attrs):
                    if node == 11:
                        observe(self)
                    return super().add_node(node, **attrs)

            graph = ObservedGraph()
        else:
            graph = base()
        graph.add_edges_from([(0, 1, {"weight": 2}), (1, 2, {"weight": 2})])
        mapping = {0: 10, 1: 11}

        if provider == "instance":
            add_node = graph.add_node

            def observed_add_node(node, **attrs):
                if node == 11:
                    observe(graph)
                return add_node(node, **attrs)

            graph.add_node = observed_add_node
        elif provider == "mapping":
            class ObservedMapping(dict):
                def __getitem__(self, node):
                    if node == 1:
                        observe(graph)
                    return super().__getitem__(node)

            mapping = ObservedMapping(mapping)
        elif provider == "node_reader":
            original_nodes = graph.nodes

            class NodeReader:
                def __getitem__(self, node):
                    if node == 1:
                        observe(graph)
                    return original_nodes[node]

                def __call__(self, *args, **kwargs):
                    return original_nodes(*args, **kwargs)

                def __iter__(self):
                    return iter(original_nodes)

                def __len__(self):
                    return len(original_nodes)

            graph.nodes = NodeReader()

        result = relabel(graph, mapping, copy=False)
        assert result is graph
        assert observations == [(1, 2, 10)]
        data = graph[11][2][0] if graph.is_multigraph() else graph[11][2]
        assert data["weight"] == 3
        return observations, _ordered_data(graph)

    expected = run(nx, nx.relabel_nodes)
    assert run(graph_module, fnx.relabel_nodes) == expected


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("nested_payload", [False, True])
def test_inplace_relabel_plain_attributed_graph_keeps_order_and_sharing(
    class_name, nested_payload
):
    results = []
    for module in (nx, fnx):
        graph = getattr(module, class_name)([(0, 1), (1, 2), (0, 2)])
        payload = ["shared"] if nested_payload else "shared"
        graph.nodes[0]["payload"] = payload
        for index, (_, _, attrs) in enumerate(graph.edges(data=True)):
            attrs["weight"] = index + 1
        # Cached ordinary readers must remain usable with the batched route.
        list(graph.nodes)
        list(graph.edges)
        list(graph.adj)
        result = module.relabel_nodes(graph, {0: 10, 1: 11}, copy=False)
        assert result is graph
        assert list(result) == [2, 10, 11]
        assert result.nodes[10]["payload"] == payload
        if nested_payload:
            assert result.nodes[10]["payload"] is payload
        results.append(_ordered_data(result))
    assert results[0] == results[1]


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("attributes", [False, True], ids=["empty", "scalar"])
def test_inplace_relabel_plain_graph_keeps_bulk_removal_admission(class_name, attributes):
    graph = getattr(fnx, class_name)()
    node_attrs = {"tag": "ordinary", "rank": 7} if attributes else {}
    edge_attrs = {"weight": 2.5, "active": True} if attributes else {}
    graph.add_nodes_from(range(3), **node_attrs)
    graph.add_edges_from([(0, 1), (1, 2), (0, 2)], **edge_attrs)
    mapping = {0: 10, 1: 11}

    # Correct final output alone does not establish that the ordinary native
    # bulk route remains reachable after tightening its safety conditions.
    assert fnx._relabel_can_defer_removals(graph, mapping) is True
    readers = ("nodes", "edges", "adj")
    if graph.is_directed():
        readers += ("succ", "pred")
    for name in readers:
        list(getattr(graph, name))
    assert fnx._relabel_can_defer_removals(graph, mapping) is True

    # A graph can acquire observable payloads after its readers are cached.
    # That transition must stop deferring removals on this same instance.
    graph.nodes[0]["payload"] = ["shared"]
    assert fnx._relabel_can_defer_removals(graph, mapping) is False


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("mapping", [{1: True}, {True: True}])
@pytest.mark.parametrize("attributed", [False, True])
def test_copied_relabel_inserts_equal_target_label(class_name, mapping, attributed):
    for module in (nx, fnx):
        graph = getattr(module, class_name)()
        graph.add_edge(1, "other")
        if attributed:
            graph.nodes[1]["tag"] = "source"
        result = module.relabel_nodes(graph, mapping)
        assert list(result)[0] is True
        assert type(list(graph)[0]) is int
        assert result.nodes[True] == graph.nodes[1]
        assert result.has_edge(True, "other")


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("view_kind", ["convert", "reverse", "filtered"])
def test_relabel_copies_visible_view_into_concrete_graph(class_name, view_kind):
    def run(module):
        graph = getattr(module, class_name)()
        graph.add_node("a", color="red")
        graph.add_edge("a", "b", weight=2)
        if graph.is_multigraph():
            graph.add_edge("a", "b", key="second", weight=3)
        if view_kind == "reverse":
            if not graph.is_directed():
                pytest.skip("reverse views require a directed graph")
            view = graph.reverse(copy=False)
        elif view_kind == "filtered":
            graph.add_edge("b", "hidden")
            view = graph.subgraph(["a", "b"])
        else:
            view = (
                graph.to_undirected(as_view=True)
                if graph.is_directed() else graph.to_directed(as_view=True)
            )

        result = module.relabel_nodes(view, {"a": "relabeled"})
        assert type(result) is getattr(module, type(result).__name__)
        assert result.is_directed() == view.is_directed()
        assert result.is_multigraph() == view.is_multigraph()
        assert dict(result.nodes["relabeled"]) == {"color": "red"}
        result.nodes["relabeled"]["color"] = "blue"
        result.add_node("independent")
        assert graph.nodes["a"]["color"] == "red"
        assert "independent" not in view
        return _ordered_data(result)

    assert run(fnx) == run(nx)


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
def test_inplace_identity_relabel_observes_node_attributes(class_name):
    for module in (nx, fnx):
        graph = getattr(module, class_name)()
        graph.add_node("same")
        graph.nodes["same"][7] = "not a keyword"
        with pytest.raises(TypeError, match="keywords must be strings"):
            module.relabel_nodes(graph, {"same": "same"}, copy=False)


@pytest.mark.parametrize("class_name", _GRAPH_CLASSES)
@pytest.mark.parametrize("attributed", [False, True])
def test_copied_relabel_uses_mapping_get(class_name, attributed):
    class Mapping(dict):
        def items(self):
            raise AssertionError("copied relabel only requires mapping.get")

        def get(self, node, default=None):
            return "from_get" if node == "a" else super().get(node, default)

    results = []
    for module in (nx, fnx):
        graph = getattr(module, class_name)()
        graph.add_edge("a", "b", **({"weight": 2} if attributed else {}))
        results.append(_ordered_data(module.relabel_nodes(graph, Mapping(a="raw"))))
    assert results[0] == results[1]
