"""Parity coverage for graph product wrappers."""

import networkx as nx
import pytest

import franken_networkx as fnx


def _canonical_nodes(graph):
    return sorted((repr(node), dict(attrs)) for node, attrs in graph.nodes(data=True))


def _canonical_edges(graph):
    if graph.is_multigraph():
        return sorted(
            (tuple(sorted((repr(u), repr(v)))), dict(attrs))
            for u, v, _key, attrs in graph.edges(keys=True, data=True)
        )
    return sorted(
        (tuple(sorted((repr(u), repr(v)))), dict(attrs)) for u, v, attrs in graph.edges(data=True)
    )


def _canonical_edges_with_keys(graph):
    if graph.is_multigraph():
        return sorted(
            (tuple(sorted((repr(u), repr(v)))), repr(key), dict(attrs))
            for u, v, key, attrs in graph.edges(keys=True, data=True)
        )
    return _canonical_edges(graph)


def _normalize_graph_product_edges_with_keys(graph):
    if graph.is_multigraph():
        edges = []
        for u, v, key, attrs in graph.edges(keys=True, data=True):
            if not graph.is_directed():
                endpoints = tuple(sorted((repr(u), repr(v))))
            else:
                endpoints = (repr(u), repr(v))
            edges.append((endpoints, repr(key), dict(attrs)))
        return sorted(edges)
    return _canonical_edges(graph)


def test_cartesian_product_matches_nx():
    product = fnx.cartesian_product(fnx.path_graph(2), fnx.path_graph(3))
    expected = nx.cartesian_product(nx.path_graph(2), nx.path_graph(3))

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_tensor_product_matches_nx():
    product = fnx.tensor_product(fnx.complete_graph(3), fnx.path_graph(3))
    expected = nx.tensor_product(nx.complete_graph(3), nx.path_graph(3))

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_strong_product_matches_nx():
    product = fnx.strong_product(fnx.path_graph(2), fnx.path_graph(3))
    expected = nx.strong_product(nx.path_graph(2), nx.path_graph(3))

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_lexicographic_product_matches_nx():
    product = fnx.lexicographic_product(fnx.path_graph(3), fnx.path_graph(2))
    expected = nx.lexicographic_product(nx.path_graph(3), nx.path_graph(2))

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_corona_product_matches_nx():
    product = fnx.corona_product(fnx.path_graph(2), fnx.path_graph(2))
    expected = nx.corona_product(nx.path_graph(2), nx.path_graph(2))

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_corona_product_directed_error_contract_matches_nx():
    cases = (
        (fnx.DiGraph, fnx.Graph, nx.DiGraph, nx.Graph),
        (fnx.Graph, fnx.DiGraph, nx.Graph, nx.DiGraph),
        (fnx.DiGraph, fnx.DiGraph, nx.DiGraph, nx.DiGraph),
    )

    for fnx_left_type, fnx_right_type, nx_left_type, nx_right_type in cases:
        left = fnx_left_type()
        left.add_edge("g0", "g1")
        right = fnx_right_type()
        right.add_edge("h0", "h1")

        left_nx = nx_left_type()
        left_nx.add_edge("g0", "g1")
        right_nx = nx_right_type()
        right_nx.add_edge("h0", "h1")

        with pytest.raises(Exception) as nx_exc:
            nx.corona_product(left_nx, right_nx)
        with pytest.raises(Exception) as fnx_exc:
            fnx.corona_product(left, right)

        assert type(fnx_exc.value).__name__ == type(nx_exc.value).__name__
        assert str(fnx_exc.value) == str(nx_exc.value)


def test_corona_product_multigraph_error_precedence_matches_nx():
    cases = (
        (fnx.MultiGraph, fnx.DiGraph, nx.MultiGraph, nx.DiGraph),
        (fnx.MultiGraph, fnx.MultiDiGraph, nx.MultiGraph, nx.MultiDiGraph),
        (fnx.MultiDiGraph, fnx.Graph, nx.MultiDiGraph, nx.Graph),
        (fnx.MultiDiGraph, fnx.DiGraph, nx.MultiDiGraph, nx.DiGraph),
        (fnx.MultiDiGraph, fnx.MultiGraph, nx.MultiDiGraph, nx.MultiGraph),
        (fnx.MultiDiGraph, fnx.MultiDiGraph, nx.MultiDiGraph, nx.MultiDiGraph),
    )

    for fnx_left_type, fnx_right_type, nx_left_type, nx_right_type in cases:
        left = fnx_left_type()
        left.add_edge("g0", "g1", key=1)
        right = fnx_right_type()
        if right.is_multigraph():
            right.add_edge("h0", "h1", key=1)
        else:
            right.add_edge("h0", "h1")

        left_nx = nx_left_type()
        left_nx.add_edge("g0", "g1", key=1)
        right_nx = nx_right_type()
        if right_nx.is_multigraph():
            right_nx.add_edge("h0", "h1", key=1)
        else:
            right_nx.add_edge("h0", "h1")

        with pytest.raises(Exception) as nx_exc:
            nx.corona_product(left_nx, right_nx)
        with pytest.raises(Exception) as fnx_exc:
            fnx.corona_product(left, right)

        assert type(fnx_exc.value).__name__ == type(nx_exc.value).__name__
        assert str(fnx_exc.value) == str(nx_exc.value)


def test_corona_product_multigraph_outer_edge_keys_match_nx():
    left = fnx.path_graph(2)
    right = fnx.MultiGraph()
    right.add_edge("h0", "h1", key=7, weight=2)
    right.add_edge("h0", "h1", key=11, weight=3)

    left_nx = nx.path_graph(2)
    right_nx = nx.MultiGraph()
    right_nx.add_edge("h0", "h1", key=7, weight=2)
    right_nx.add_edge("h0", "h1", key=11, weight=3)

    product = fnx.corona_product(left, right)
    expected = nx.corona_product(left_nx, right_nx)

    assert product.is_multigraph() is expected.is_multigraph()
    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges_with_keys(product) == _canonical_edges_with_keys(expected)


def test_modular_product_matches_nx():
    left = fnx.Graph()
    left.add_edge(0, 1, weight=2)
    right = fnx.Graph()
    right.add_edge("a", "b", cost=3)
    left_nx = nx.Graph()
    left_nx.add_edge(0, 1, weight=2)
    right_nx = nx.Graph()
    right_nx.add_edge("a", "b", cost=3)

    product = fnx.modular_product(left, right)
    expected = nx.modular_product(left_nx, right_nx)

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


@pytest.mark.parametrize(
    ("fnx_left_type", "fnx_right_type", "nx_left_type", "nx_right_type"),
    [
        (fnx.DiGraph, fnx.DiGraph, nx.DiGraph, nx.DiGraph),
        (fnx.DiGraph, fnx.Graph, nx.DiGraph, nx.Graph),
        (fnx.Graph, fnx.DiGraph, nx.Graph, nx.DiGraph),
        (fnx.MultiGraph, fnx.Graph, nx.MultiGraph, nx.Graph),
        (fnx.Graph, fnx.MultiGraph, nx.Graph, nx.MultiGraph),
        (fnx.MultiDiGraph, fnx.MultiDiGraph, nx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_modular_product_error_contract_matches_nx(
    fnx_left_type, fnx_right_type, nx_left_type, nx_right_type
):
    left = fnx_left_type()
    right = fnx_right_type()
    left_nx = nx_left_type()
    right_nx = nx_right_type()

    if left.is_multigraph():
        left.add_edge(0, 1, key="k")
        left_nx.add_edge(0, 1, key="k")
    else:
        left.add_edge(0, 1)
        left_nx.add_edge(0, 1)

    if right.is_multigraph():
        right.add_edge("a", "b", key="x")
        right_nx.add_edge("a", "b", key="x")
    else:
        right.add_edge("a", "b")
        right_nx.add_edge("a", "b")

    with pytest.raises(Exception) as nx_exc:
        nx.modular_product(left_nx, right_nx)
    with pytest.raises(Exception) as fnx_exc:
        fnx.modular_product(left, right)

    assert type(fnx_exc.value).__name__ == type(nx_exc.value).__name__
    assert str(fnx_exc.value) == str(nx_exc.value)


def test_rooted_product_matches_nx():
    product = fnx.rooted_product(fnx.path_graph(3), fnx.path_graph(2), 0)
    expected = nx.rooted_product(nx.path_graph(3), nx.path_graph(2), 0)

    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_rooted_product_directed_inputs_match_nx():
    left = fnx.DiGraph()
    left.add_edge("g0", "g1")
    right = fnx.DiGraph()
    right.add_edge("r", "x")
    right.add_edge("x", "y")

    left_nx = nx.DiGraph()
    left_nx.add_edge("g0", "g1")
    right_nx = nx.DiGraph()
    right_nx.add_edge("r", "x")
    right_nx.add_edge("x", "y")

    product = fnx.rooted_product(left, right, "r")
    expected = nx.rooted_product(left_nx, right_nx, "r")

    assert product.is_directed() is expected.is_directed()
    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _canonical_edges(product) == _canonical_edges(expected)


def test_rooted_product_mixed_directedness_matches_nx():
    cases = (
        (fnx.DiGraph, fnx.Graph, nx.DiGraph, nx.Graph),
        (fnx.Graph, fnx.DiGraph, nx.Graph, nx.DiGraph),
    )

    for fnx_left_type, fnx_right_type, nx_left_type, nx_right_type in cases:
        left = fnx_left_type()
        left.add_edge("g0", "g1")
        right = fnx_right_type()
        right.add_edge("r", "x")
        right.add_edge("x", "y")

        left_nx = nx_left_type()
        left_nx.add_edge("g0", "g1")
        right_nx = nx_right_type()
        right_nx.add_edge("r", "x")
        right_nx.add_edge("x", "y")

        product = fnx.rooted_product(left, right, "r")
        expected = nx.rooted_product(left_nx, right_nx, "r")

        assert product.is_directed() is expected.is_directed()
        assert _canonical_nodes(product) == _canonical_nodes(expected)
        assert _canonical_edges(product) == _canonical_edges(expected)


def test_rooted_product_right_hand_multigraph_matches_nx():
    cases = (
        (fnx.Graph, fnx.MultiGraph, nx.Graph, nx.MultiGraph),
        (fnx.DiGraph, fnx.MultiDiGraph, nx.DiGraph, nx.MultiDiGraph),
    )

    for fnx_left_type, fnx_right_type, nx_left_type, nx_right_type in cases:
        left = fnx_left_type()
        left.add_edge("g0", "g1")
        right = fnx_right_type()
        right.add_edge("r", "x", key=1)
        right.add_edge("x", "y", key=2)
        right.add_edge("x", "y", key=3)

        left_nx = nx_left_type()
        left_nx.add_edge("g0", "g1")
        right_nx = nx_right_type()
        right_nx.add_edge("r", "x", key=1)
        right_nx.add_edge("x", "y", key=2)
        right_nx.add_edge("x", "y", key=3)

        product = fnx.rooted_product(left, right, "r")
        expected = nx.rooted_product(left_nx, right_nx, "r")

        assert product.is_directed() is expected.is_directed()
        assert _canonical_nodes(product) == _canonical_nodes(expected)
        assert _canonical_edges(product) == _canonical_edges(expected)


def test_product_nodes_are_tuples():
    product = fnx.cartesian_product(fnx.path_graph(2), fnx.path_graph(2))
    assert all(isinstance(node, tuple) for node in product.nodes())


def test_multigraph_attributes_match_nx_for_tuple_products():
    left = fnx.MultiGraph()
    left.add_node(0, a1=True)
    left.add_edge(0, 1, key=7, w=2)
    right = fnx.MultiGraph()
    right.add_node("a", a2="Spam")
    right.add_edge("a", "b", key=3, c=4)

    left_nx = nx.MultiGraph()
    left_nx.add_node(0, a1=True)
    left_nx.add_edge(0, 1, key=7, w=2)
    right_nx = nx.MultiGraph()
    right_nx.add_node("a", a2="Spam")
    right_nx.add_edge("a", "b", key=3, c=4)

    for name in ("cartesian_product", "tensor_product", "strong_product", "lexicographic_product"):
        product = getattr(fnx, name)(left, right)
        expected = getattr(nx, name)(left_nx, right_nx)
        assert _canonical_nodes(product) == _canonical_nodes(expected)
        assert _canonical_edges(product) == _canonical_edges(expected)


@pytest.mark.parametrize("product_name", ["tensor_product", "strong_product"])
@pytest.mark.parametrize(
    ("fnx_left_type", "fnx_right_type", "nx_left_type", "nx_right_type"),
    [
        (fnx.Graph, fnx.MultiGraph, nx.Graph, nx.MultiGraph),
        (fnx.MultiGraph, fnx.Graph, nx.MultiGraph, nx.Graph),
        (fnx.MultiGraph, fnx.MultiGraph, nx.MultiGraph, nx.MultiGraph),
        (fnx.DiGraph, fnx.MultiDiGraph, nx.DiGraph, nx.MultiDiGraph),
        (fnx.MultiDiGraph, fnx.DiGraph, nx.MultiDiGraph, nx.DiGraph),
        (fnx.MultiDiGraph, fnx.MultiDiGraph, nx.MultiDiGraph, nx.MultiDiGraph),
    ],
)
def test_product_cross_edge_keys_match_nx(
    product_name, fnx_left_type, fnx_right_type, nx_left_type, nx_right_type
):
    left = fnx_left_type()
    right = fnx_right_type()
    left_nx = nx_left_type()
    right_nx = nx_right_type()

    if left.is_multigraph():
        left.add_edge("g0", "g1", key=7, weight=2)
        left_nx.add_edge("g0", "g1", key=7, weight=2)
    else:
        left.add_edge("g0", "g1", weight=2)
        left_nx.add_edge("g0", "g1", weight=2)

    if right.is_multigraph():
        right.add_edge("h0", "h1", key=11, cost=3)
        right_nx.add_edge("h0", "h1", key=11, cost=3)
    else:
        right.add_edge("h0", "h1", cost=3)
        right_nx.add_edge("h0", "h1", cost=3)

    product = getattr(fnx, product_name)(left, right)
    expected = getattr(nx, product_name)(left_nx, right_nx)

    assert product.is_directed() is expected.is_directed()
    assert product.is_multigraph() is expected.is_multigraph()
    assert _canonical_nodes(product) == _canonical_nodes(expected)
    assert _normalize_graph_product_edges_with_keys(product) == _normalize_graph_product_edges_with_keys(expected)


def test_modular_product_pairs_selfloops_like_networkx():
    # br-r37-c1-1076l: nx pairs every edge of G with every edge of H - a
    # selfloop included - then does the same over both complements; fnx's
    # selfloop fallback only visited distinct node pairs, so (1, 1) in G with
    # (0, 1) in H never joined (1, 0) and (1, 1).
    import random

    def canon(p):
        return (
            sorted(p.nodes(data=True), key=repr),
            sorted(
                (tuple(sorted((u, v), key=repr)), tuple(sorted(d.items())))
                for u, v, d in p.edges(data=True)
            ),
        )

    for seed in range(60):
        pair = []
        for lib in (fnx, nx):
            rng = random.Random(seed)
            graphs = []
            for _ in range(2):
                k = rng.randint(1, 4)
                g = lib.Graph()
                g.add_nodes_from((i, {"c": i}) for i in range(k))
                g.add_edges_from(
                    (rng.randrange(k), rng.randrange(k), {"w": rng.randint(0, 3)})
                    for _ in range(rng.randint(0, 2 * k))
                )
                graphs.append(g)
            pair.append(canon(lib.modular_product(*graphs)))
        assert pair[0] == pair[1], seed


# br-r37-c1-45koy: a view factor is materialised before the product is built, so
# an edge-attributed subgraph view reaches the native kernels (which take exact
# classes) instead of the O(product) Python build.

VIEW_PRODUCTS = {
    "cartesian": "cartesian_product",
    "tensor": "tensor_product",
    "strong": "strong_product",
    "lexicographic": "lexicographic_product",
    "corona": "corona_product",
}


def _view_factors(lib, weighted, view, directed=False):
    g = lib.DiGraph() if directed else lib.Graph()
    g.graph["name"] = "factor"
    g.add_nodes_from((i, {"c": i % 3}) for i in range(12))
    if weighted:
        g.add_weighted_edges_from((i, (i * 5 + 1) % 12, i % 4 + 1) for i in range(12))
    else:
        g.add_edges_from((i, (i * 5 + 1) % 12) for i in range(12))
    if view == "subgraph":
        return g.subgraph(range(7)), g.subgraph(range(3, 9))
    if view == "concrete":
        return g.subgraph(range(7)).copy(), g.subgraph(range(3, 9)).copy()
    return lib.restricted_view(g, [11], [(0, 1)]), g.subgraph(range(5))


@pytest.mark.parametrize("directed", [False, True], ids=["undirected", "directed"])
@pytest.mark.parametrize("view", ["subgraph", "restricted", "concrete"])
@pytest.mark.parametrize("weighted", [False, True], ids=["plain", "weighted"])
@pytest.mark.parametrize("product", list(VIEW_PRODUCTS))
def test_products_of_views_match_networkx(product, weighted, view, directed):
    name = VIEW_PRODUCTS[product]
    if directed and product == "corona":
        for lib in (fnx, nx):
            with pytest.raises(lib.NetworkXNotImplemented):
                getattr(lib, name)(*_view_factors(lib, weighted, view, directed))
        return
    actual = getattr(fnx, name)(*_view_factors(fnx, weighted, view, directed))
    expected = getattr(nx, name)(*_view_factors(nx, weighted, view, directed))
    assert type(actual).__name__ == type(expected).__name__
    assert actual.graph == expected.graph
    assert [repr(n) for n in actual] == [repr(n) for n in expected]
    assert _canonical_nodes(actual) == _canonical_nodes(expected)
    assert _canonical_edges(actual) == _canonical_edges(expected)
    assert [(repr(u), repr(v)) for u, v in actual.edges()] == [
        (repr(u), repr(v)) for u, v in expected.edges()
    ]


@pytest.mark.parametrize("product", ["cartesian", "tensor", "strong", "lexicographic"])
def test_edge_attributed_view_factor_takes_the_native_kernel(product, monkeypatch):
    kernel = f"{product}_product_edge_attrs_fast"
    native = getattr(fnx._fnx, kernel)
    answered = []

    def counting(*args):
        built = native(*args)
        answered.append(built is not None)
        return built

    monkeypatch.setattr(fnx._fnx, kernel, counting)
    getattr(fnx, VIEW_PRODUCTS[product])(*_view_factors(fnx, True, "subgraph"))
    assert answered == [True]


SPECIALIZED_PRODUCTS = ("corona_product", "rooted_product", "modular_product")


def _specialized_product_signature(graph):
    return (
        list(graph.nodes(data=True)),
        list(graph.edges(data=True)),
        [(node, list(graph[node])) for node in graph],
    )


@pytest.mark.parametrize("name", SPECIALIZED_PRODUCTS)
@pytest.mark.parametrize("shape", ["foreign", "view", "assigned", "subclass", "asymmetric"])
def test_specialized_products_retain_logical_factors(name, shape):
    results = []
    for library in (nx, fnx):
        graph_type = nx.Graph if shape == "foreign" else library.Graph
        if shape == "subclass":
            class ProductFactor(graph_type):
                pass

            graph_type = ProductFactor
        left = graph_type()
        left.add_nodes_from([(0, {"left": "zero"}), (1, {}), (2, {})])
        left.add_edges_from([(0, 1), (1, 2)])
        right = graph_type()
        right.add_edges_from([(3, 4), (4, 5)])
        if shape == "view":
            left = left.subgraph([0, 1])
            right = right.subgraph([3, 4])
        elif shape == "assigned":
            replacement = nx.Graph()
            replacement.add_nodes_from([0, 2, 1])
            replacement.add_edge(0, 2)
            left._node = replacement._node
            left._adj = replacement._adj
        elif shape == "asymmetric":
            left = library.subgraph_view(left, filter_edge=lambda u, v: u < v)
            right = library.subgraph_view(right, filter_edge=lambda u, v: u < v)
        args = (left, right, 3) if name == "rooted_product" else (left, right)
        results.append(_specialized_product_signature(getattr(library, name)(*args)))
    assert results[0] == results[1]


@pytest.mark.parametrize("name", SPECIALIZED_PRODUCTS)
def test_specialized_products_keep_ordinary_native_kernel(name, monkeypatch):
    kernel_name = name + "_fast"
    kernel = getattr(fnx._fnx, kernel_name)
    answered = []

    def record(*args):
        result = kernel(*args)
        answered.append(result is not None)
        return result

    monkeypatch.setattr(fnx._fnx, kernel_name, record)
    left = fnx.path_graph(3)
    right = fnx.path_graph(2)
    args = (left, right, 0) if name == "rooted_product" else (left, right)
    getattr(fnx, name)(*args)
    assert answered == [True]


@pytest.mark.parametrize("name", ["corona_product", "rooted_product"])
def test_specialized_products_do_not_read_discarded_node_data(name):
    class ForbiddenNodes:
        def __call__(self, *args, **kwargs):
            raise AssertionError("discarded node data was read")

        def __iter__(self):
            raise AssertionError("discarded node data was read")

    results = []
    for library in (nx, fnx):
        left = nx.path_graph(3)
        right = nx.path_graph(2)
        left.nodes = ForbiddenNodes()
        right.nodes = ForbiddenNodes()
        args = (left, right, 0) if name == "rooted_product" else (left, right)
        results.append(_specialized_product_signature(getattr(library, name)(*args)))
    assert results[0] == results[1]


def test_corona_product_reads_original_edge_data_for_each_copy():
    results = []
    for library in (nx, fnx):
        left = nx.path_graph(3)
        right = nx.Graph([(3, 4)])
        payload = []
        attrs = {"payload": payload}
        reads = []

        class CopyEdges:
            def data(self):
                reads.append("H edges")
                return iter([(3, 4, attrs)])

        right.edges = CopyEdges()
        product = library.corona_product(left, right)
        for node in left:
            copied = product[(node, 3)][(node, 4)]
            assert copied is not attrs
            assert copied["payload"] is payload
        results.append((_specialized_product_signature(product), reads))
    assert results[0] == results[1]


def test_modular_product_node_readers_can_change_later_edge_layers():
    results = []
    for library in (nx, fnx):
        left = nx.path_graph(3)
        right = nx.empty_graph([3, 4, 5])
        payload = []
        reads = []

        class NodeAttrs(dict):
            def get(self, key, default=None):
                reads.append(key)
                right.add_edge(3, 4)
                return super().get(key, default)

        left._node[0] = NodeAttrs({7: payload})
        product = library.modular_product(left, right)
        assert product.nodes[(0, 3)][7][0] is payload
        results.append((_specialized_product_signature(product), reads))
    assert results[0] == results[1]


def test_modular_product_complements_follow_live_positive_edges():
    results = []
    for library in (nx, fnx):
        left = nx.Graph()
        left.add_nodes_from([0, 1, 2])
        left.add_edge(0, 1)
        right = nx.Graph()
        right.add_nodes_from([3, 4, 5])
        right.add_edge(3, 4)
        payload = []
        reads = []

        class EdgeAttrs(dict):
            def get(self, key, default=None):
                reads.append(key)
                left.add_edge(1, 2)
                if key == "weight":
                    return len(reads)
                return super().get(key, default)

        attrs = EdgeAttrs(weight=1, payload=payload)
        right._adj[3][4] = attrs
        right._adj[4][3] = attrs
        product = library.modular_product(left, right)
        assert product[(0, 3)][(1, 4)]["payload"][1] is payload
        results.append((_specialized_product_signature(product), reads))
    assert results[0] == results[1]
