"""Tests for approximation algorithms and related parity gaps."""

import pytest

import franken_networkx as fnx

try:
    import networkx as nx
    HAS_NX = True
except ImportError:
    HAS_NX = False

needs_nx = pytest.mark.skipif(not HAS_NX, reason="networkx not installed")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def triangle():
    G = fnx.Graph()
    G.add_edge(0, 1)
    G.add_edge(1, 2)
    G.add_edge(0, 2)
    return G


@pytest.fixture
def star5():
    """Star with hub 0 and leaves 1..4."""
    G = fnx.Graph()
    for i in range(1, 5):
        G.add_edge(0, i)
    return G


@pytest.fixture
def path4():
    G = fnx.Graph()
    G.add_edge(0, 1)
    G.add_edge(1, 2)
    G.add_edge(2, 3)
    return G


@pytest.fixture
def petersen():
    """Petersen graph — 10 nodes, 15 edges, 3-regular."""
    G = fnx.Graph()
    # Outer cycle
    for i in range(5):
        G.add_edge(i, (i + 1) % 5)
    # Inner star
    for i in range(5):
        G.add_edge(i + 5, ((i + 2) % 5) + 5)
    # Spokes
    for i in range(5):
        G.add_edge(i, i + 5)
    return G


def assert_valid_spanner(original, candidate, stretch, weight=None):
    assert set(original.nodes()) == set(candidate.nodes())
    for u, v in candidate.edges():
        assert original.has_edge(u, v)
        if weight is not None:
            assert candidate[u][v][weight] == original[u][v][weight]

    for u in original.nodes():
        for v in original.nodes():
            try:
                original_length = fnx.shortest_path_length(original, u, v, weight=weight)
            except Exception:
                continue
            candidate_length = fnx.shortest_path_length(candidate, u, v, weight=weight)
            assert candidate_length <= stretch * original_length + 1e-9


# ---------------------------------------------------------------------------
# min_weighted_vertex_cover
# ---------------------------------------------------------------------------


class TestMinWeightedVertexCover:
    def test_covers_all_edges(self, triangle):
        cover = fnx.approximation.min_weighted_vertex_cover(triangle)
        assert isinstance(cover, set)
        # Every edge must have at least one endpoint in the cover.
        for u, v in [(0, 1), (1, 2), (0, 2)]:
            assert u in cover or v in cover

    def test_complete_graph(self):
        G = fnx.complete_graph(5)
        cover = fnx.approximation.min_weighted_vertex_cover(G)
        for u in range(5):
            for v in range(u + 1, 5):
                assert u in cover or v in cover

    def test_star(self, star5):
        cover = fnx.approximation.min_weighted_vertex_cover(star5)
        # Hub must be in cover (connects to every leaf).
        # The 2-approx may include the hub + some leaves.
        for i in range(1, 5):
            assert 0 in cover or i in cover

    def test_single_edge(self):
        G = fnx.Graph()
        G.add_edge(0, 1)
        cover = fnx.approximation.min_weighted_vertex_cover(G)
        assert 0 in cover or 1 in cover

    def test_empty_graph(self):
        G = fnx.Graph()
        G.add_node(0)
        cover = fnx.approximation.min_weighted_vertex_cover(G)
        assert len(cover) == 0

    def test_path(self, path4):
        cover = fnx.approximation.min_weighted_vertex_cover(path4)
        for u, v in [(0, 1), (1, 2), (2, 3)]:
            assert u in cover or v in cover

    @needs_nx
    def test_unweighted_path_graph_matches_networkx_size(self):
        """Public approximation.min_weighted_vertex_cover must accept
        plain fnx.Graph inputs without raising
        TypeError("cannot convert dictionary update sequence ...").
        """
        fg = fnx.path_graph(4)
        ng = nx.path_graph(4)
        f_cover = fnx.approximation.min_weighted_vertex_cover(fg)
        n_cover = nx.approximation.min_weighted_vertex_cover(ng)
        assert isinstance(f_cover, set)
        assert isinstance(n_cover, set)
        # 2-approx may differ in exact set but size matches and covers all edges.
        assert len(f_cover) == len(n_cover)
        for u, v in fg.edges:
            assert u in f_cover or v in f_cover


# ---------------------------------------------------------------------------
# maximum_independent_set
# ---------------------------------------------------------------------------


class TestMaximumIndependentSet:
    def test_is_independent(self, triangle):
        iset = fnx.approximation.maximum_independent_set(triangle)
        assert isinstance(iset, set)
        iset_list = list(iset)
        # No two nodes in the set should be adjacent.
        for i in range(len(iset_list)):
            for j in range(i + 1, len(iset_list)):
                assert not triangle.has_edge(iset_list[i], iset_list[j])

    def test_triangle(self, triangle):
        iset = fnx.approximation.maximum_independent_set(triangle)
        # Triangle: max independent set size is 1.
        assert len(iset) >= 1

    def test_path(self, path4):
        iset = fnx.approximation.maximum_independent_set(path4)
        # Path 0-1-2-3: optimal independent set has size 2 (e.g., {0,2} or {1,3}).
        assert len(iset) >= 2
        iset_list = list(iset)
        for i in range(len(iset_list)):
            for j in range(i + 1, len(iset_list)):
                assert not path4.has_edge(iset_list[i], iset_list[j])

    def test_star(self, star5):
        iset = fnx.approximation.maximum_independent_set(star5)
        # All 4 leaves are independent, so MIS >= 4.
        assert len(iset) >= 4
        iset_list = list(iset)
        for i in range(len(iset_list)):
            for j in range(i + 1, len(iset_list)):
                assert not star5.has_edge(iset_list[i], iset_list[j])

    def test_empty(self):
        G = fnx.Graph()
        assert len(fnx.approximation.maximum_independent_set(G)) == 0

    def test_complete_graph(self):
        G = fnx.complete_graph(5)
        iset = fnx.approximation.maximum_independent_set(G)
        # In a complete graph, MIS = 1.
        assert len(iset) == 1


# ---------------------------------------------------------------------------
# maximal_independent_set
# ---------------------------------------------------------------------------


class TestMaximalIndependentSet:
    def test_seeded_empty_graph_matches_reference_order(self):
        G = fnx.empty_graph(5)
        assert fnx.maximal_independent_set(G, seed=1) == [1, 0, 3, 2, 4]

    def test_seeded_path_with_required_node(self):
        G = fnx.path_graph(5)
        assert fnx.maximal_independent_set(G, [1], seed=1) == [1, 3]

    @needs_nx
    def test_seeded_barabasi_albert_matches_networkx_order(self):
        nx_graph = nx.barabasi_albert_graph(100, 4, seed=42)
        G = fnx.Graph()
        G.add_nodes_from(nx_graph.nodes())
        G.add_edges_from(nx_graph.edges())

        assert fnx.maximal_independent_set(G, seed=1) == nx.maximal_independent_set(
            nx_graph, seed=1
        )

    def test_invalid_seed_nodes_raise(self, triangle):
        with pytest.raises(fnx.NetworkXUnfeasible):
            fnx.maximal_independent_set(triangle, [0, 1])

    def test_single_self_loop_raises(self):
        G = fnx.Graph()
        G.add_edge("a", "a")
        with pytest.raises(fnx.NetworkXUnfeasible):
            fnx.maximal_independent_set(G)

    def test_directed_not_implemented(self):
        G = fnx.DiGraph()
        G.add_edge(0, 1)
        with pytest.raises(fnx.NetworkXNotImplemented):
            fnx.maximal_independent_set(G)


# ---------------------------------------------------------------------------
# max_clique
# ---------------------------------------------------------------------------


class TestMaxClique:
    def test_complete_graph(self):
        G = fnx.complete_graph(5)
        clique = fnx.approximation.max_clique(G)
        assert isinstance(clique, set)
        assert len(clique) == 5

    def test_is_clique(self, petersen):
        clique = fnx.approximation.max_clique(petersen)
        clique_list = list(clique)
        for i in range(len(clique_list)):
            for j in range(i + 1, len(clique_list)):
                assert petersen.has_edge(clique_list[i], clique_list[j])

    def test_triangle(self, triangle):
        clique = fnx.approximation.max_clique(triangle)
        # Triangle is itself a clique of size 3.
        assert len(clique) == 3

    def test_star(self, star5):
        clique = fnx.approximation.max_clique(star5)
        # Star: max clique = {hub, one leaf} = size 2.
        assert len(clique) == 2
        assert 0 in clique  # hub must be in the clique

    def test_empty(self):
        G = fnx.Graph()
        assert len(fnx.approximation.max_clique(G)) == 0

    @needs_nx
    def test_approximation_max_clique_accepts_fnx_path_graph(self):
        """Public approximation.max_clique must accept fnx.Graph input
        without AttributeError on G._adj.
        """
        fg = fnx.path_graph(4)
        ng = nx.path_graph(4)
        f_clique = fnx.approximation.max_clique(fg)
        n_clique = nx.approximation.max_clique(ng)
        assert isinstance(f_clique, set)
        assert isinstance(n_clique, set)
        # Path graph's max clique is any edge endpoint pair (size 2).
        assert len(f_clique) == len(n_clique) == 2
        # The returned set must induce a clique in the graph.
        clique_list = list(f_clique)
        for i in range(len(clique_list)):
            for j in range(i + 1, len(clique_list)):
                assert fg.has_edge(clique_list[i], clique_list[j])

    def test_single_node(self):
        G = fnx.Graph()
        G.add_node(42)
        clique = fnx.approximation.max_clique(G)
        assert len(clique) == 1
        assert 42 in clique


# ---------------------------------------------------------------------------
# clique_removal
# ---------------------------------------------------------------------------


class TestCliqueRemoval:
    def test_returns_tuple(self, triangle):
        result = fnx.approximation.clique_removal(triangle)
        assert isinstance(result, tuple)
        assert len(result) == 2
        iset, cliques = result
        assert isinstance(iset, set)
        assert isinstance(cliques, list)

    def test_independent_set_valid(self, petersen):
        iset, _ = fnx.approximation.clique_removal(petersen)
        iset_list = list(iset)
        for i in range(len(iset_list)):
            for j in range(i + 1, len(iset_list)):
                assert not petersen.has_edge(iset_list[i], iset_list[j])

    def test_cliques_valid(self, petersen):
        _, cliques = fnx.approximation.clique_removal(petersen)
        for clique in cliques:
            clique_list = list(clique)
            for i in range(len(clique_list)):
                for j in range(i + 1, len(clique_list)):
                    assert petersen.has_edge(clique_list[i], clique_list[j])

    def test_cliques_cover_all_nodes(self, petersen):
        _, cliques = fnx.approximation.clique_removal(petersen)
        all_nodes = set()
        for clique in cliques:
            all_nodes.update(clique)
        assert all_nodes == set(petersen.nodes())

    def test_empty(self):
        # br-r37-c1-lhbai: nx's clique_removal on an empty graph returns
        # (set(), [set()]) — the cliques list contains one empty set.
        # Match that contract after migrating off the fnx top-level.
        G = fnx.Graph()
        iset, cliques = fnx.approximation.clique_removal(G)
        assert iset == set()
        assert cliques == [set()]


# ---------------------------------------------------------------------------
# large_clique_size
# ---------------------------------------------------------------------------


class TestLargeCliqueSize:
    def test_complete_graph(self):
        assert fnx.approximation.large_clique_size(fnx.complete_graph(5)) == 5

    def test_triangle(self, triangle):
        assert fnx.approximation.large_clique_size(triangle) == 3

    def test_star(self, star5):
        assert fnx.approximation.large_clique_size(star5) == 2

    def test_empty(self):
        G = fnx.Graph()
        assert fnx.approximation.large_clique_size(G) == 0

    def test_path(self, path4):
        # Path: max clique size is 2 (any edge).
        assert fnx.approximation.large_clique_size(path4) == 2


# ---------------------------------------------------------------------------
# chordal_graph_treewidth
# ---------------------------------------------------------------------------


class TestChordalGraphTreewidth:
    def test_trees_have_treewidth_one(self):
        assert fnx.chordal_graph_treewidth(fnx.path_graph(5)) == 1
        assert fnx.chordal_graph_treewidth(fnx.star_graph(6)) == 1

    def test_largest_clique_drives_treewidth(self):
        G = fnx.star_graph(10)
        for left in "abcde":
            G.add_node(left)
        clique = list("abcde")
        for i, left in enumerate(clique):
            for right in clique[i + 1 :]:
                G.add_edge(left, right)
        G.add_edge(5, "a")
        assert fnx.chordal_graph_treewidth(G) == 4

    def test_non_chordal_graph_raises(self):
        with pytest.raises(fnx.NetworkXError):
            fnx.chordal_graph_treewidth(fnx.cycle_graph(5))

    def test_empty_graph_matches_current_networkx_contract(self):
        assert fnx.chordal_graph_treewidth(fnx.Graph()) == -2


@needs_nx
class TestChordalGraphTreewidthParity:
    @pytest.mark.parametrize(
        "graph_builder",
        [
            lambda mod: mod.Graph(),
            lambda mod: mod.path_graph(5),
            lambda mod: mod.barbell_graph(4, 6),
        ],
    )
    def test_matches_networkx_without_fallback(self, monkeypatch, graph_builder):
        graph = graph_builder(fnx)
        expected = graph_builder(nx)

        expected_value = nx.chordal_graph_treewidth(expected)

        monkeypatch.setattr(
            nx,
            "chordal_graph_treewidth",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError(
                    "NetworkX chordal_graph_treewidth fallback should not be used"
                )
            ),
        )

        assert fnx.chordal_graph_treewidth(graph) == expected_value

    @pytest.mark.parametrize(
        ("fnx_builder", "nx_builder"),
        [
            (lambda: fnx.cycle_graph(5), lambda: nx.cycle_graph(5)),
            (lambda: fnx.DiGraph([(0, 1)]), lambda: nx.DiGraph([(0, 1)])),
            (lambda: fnx.MultiGraph([(0, 1)]), lambda: nx.MultiGraph([(0, 1)])),
            (lambda: fnx.MultiDiGraph([(0, 1)]), lambda: nx.MultiDiGraph([(0, 1)])),
        ],
    )
    def test_error_contract_matches_networkx_without_fallback(
        self, monkeypatch, fnx_builder, nx_builder
    ):
        graph = fnx_builder()
        expected = nx_builder()

        with pytest.raises(Exception) as nx_exc:
            nx.chordal_graph_treewidth(expected)

        monkeypatch.setattr(
            nx,
            "chordal_graph_treewidth",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError(
                    "NetworkX chordal_graph_treewidth fallback should not be used"
                )
            ),
        )

        with pytest.raises(Exception) as fnx_exc:
            fnx.chordal_graph_treewidth(graph)

        assert type(fnx_exc.value).__name__ == type(nx_exc.value).__name__
        assert str(fnx_exc.value) == str(nx_exc.value)


# ---------------------------------------------------------------------------
# treewidth_min_degree parity
# ---------------------------------------------------------------------------


@needs_nx
class TestTreewidthMinDegreeParity:
    @pytest.mark.parametrize(
        "graph_builder",
        [
            lambda mod: mod.path_graph(5),
            lambda mod: mod.cycle_graph(5),
            lambda mod: mod.complete_graph(4),
        ],
    )
    def test_matches_networkx_without_fallback(self, monkeypatch, graph_builder):
        graph = graph_builder(fnx)
        expected = graph_builder(nx)

        expected_width, expected_decomp = nx.approximation.treewidth_min_degree(expected)
        expected_bags = {frozenset(bag) for bag in expected_decomp.nodes()}
        expected_edges = {
            frozenset((frozenset(u), frozenset(v))) for u, v in expected_decomp.edges()
        }

        monkeypatch.setattr(
            nx.approximation,
            "treewidth_min_degree",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError(
                    "NetworkX approximation.treewidth_min_degree fallback should not be used"
                )
            ),
        )

        actual_width, actual_decomp = fnx.approximation.treewidth_min_degree(graph)
        actual_bags = {frozenset(bag) for bag in actual_decomp.nodes()}
        actual_edges = {
            frozenset((frozenset(u), frozenset(v))) for u, v in actual_decomp.edges()
        }

        assert actual_width == expected_width
        assert actual_bags == expected_bags
        assert actual_edges == expected_edges

    @pytest.mark.parametrize(
        ("fnx_builder", "nx_builder"),
        [
            (lambda: fnx.DiGraph([(0, 1)]), lambda: nx.DiGraph([(0, 1)])),
            (lambda: fnx.MultiGraph([(0, 1)]), lambda: nx.MultiGraph([(0, 1)])),
        ],
    )
    def test_error_contract_matches_networkx_without_fallback(
        self, monkeypatch, fnx_builder, nx_builder
    ):
        graph = fnx_builder()
        expected = nx_builder()

        try:
            nx.approximation.treewidth_min_degree(expected)
        except Exception as exc:
            expected_type = type(exc).__name__
            expected_message = str(exc)

        monkeypatch.setattr(
            nx.approximation,
            "treewidth_min_degree",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError(
                    "NetworkX approximation.treewidth_min_degree fallback should not be used"
                )
            ),
        )

        with pytest.raises(Exception) as fnx_exc:
            fnx.approximation.treewidth_min_degree(graph)

        assert type(fnx_exc.value).__name__ == expected_type
        assert str(fnx_exc.value) == expected_message


# ---------------------------------------------------------------------------
# spanner
# ---------------------------------------------------------------------------


class TestSpanner:
    def test_stretch_one_returns_all_edges(self):
        G = fnx.complete_graph(5)
        S = fnx.spanner(G, 1, seed=2)
        assert set(G.nodes()) == set(S.nodes())
        assert set(G.edges()) == set(S.edges())

    def test_unweighted_complete_graph(self):
        G = fnx.complete_graph(8)
        S = fnx.spanner(G, 4, seed=2)
        assert_valid_spanner(G, S, 4)

    def test_weighted_complete_graph_preserves_weights(self):
        G = fnx.Graph()
        for node in range(6):
            G.add_node(node)
        for left in range(6):
            for right in range(left + 1, 6):
                G.add_edge(left, right, weight=left + right + 0.5)

        S = fnx.spanner(G, 4, weight="weight", seed=2)
        assert_valid_spanner(G, S, 4, weight="weight")

    def test_disconnected_graph_keeps_components(self):
        G = fnx.Graph()
        G.add_edge(0, 1)
        G.add_edge(1, 2)
        G.add_edge(3, 4)
        G.add_edge(4, 5)
        S = fnx.spanner(G, 4, seed=2)
        assert set(G.nodes()) == set(S.nodes())
        for u, v in S.edges():
            assert G.has_edge(u, v)

    def test_invalid_stretch_raises(self):
        with pytest.raises(ValueError, match="stretch must be at least 1"):
            fnx.spanner(fnx.Graph(), 0)


# ---------------------------------------------------------------------------
# Traveling Salesman Problem (franken_networkx-oe3t)
# ---------------------------------------------------------------------------


@needs_nx
class TestTravelingSalesmanProblem:
    """Public approximation.traveling_salesman_problem must accept
    FrankenNetworkX graph inputs, not raise AttributeError on missing
    private adjacency attributes.
    """

    def _weighted_complete(self, ctor, n=4):
        g = ctor()
        for u in range(n):
            for v in range(u + 1, n):
                g.add_edge(u, v, weight=1)
        return g

    def test_complete_graph_returns_valid_cycle(self):
        fg = self._weighted_complete(fnx.Graph)
        ng = self._weighted_complete(nx.Graph)
        f_route = fnx.approximation.traveling_salesman_problem(fg)
        n_route = nx.approximation.traveling_salesman_problem(ng)
        # Same total weight / cycle structure.
        assert f_route[0] == f_route[-1]
        assert n_route[0] == n_route[-1]
        # Visits every node at least once.
        assert set(f_route) == set(fg.nodes)
        assert set(n_route) == set(ng.nodes)

    def test_asadpour_atsp_incomplete_digraph_raises_networkx_error(self):
        """asadpour_atsp on an incomplete fnx.DiGraph must raise the same
        NetworkXError("G is not a complete DiGraph") as upstream — not the
        backend-mutation RuntimeError previously surfaced.
        """
        fdg = fnx.DiGraph()
        fdg.add_edge(0, 1, weight=1)
        ndg = nx.DiGraph()
        ndg.add_edge(0, 1, weight=1)
        with pytest.raises(
            (fnx.NetworkXError, nx.NetworkXError), match="not a complete DiGraph"
        ):
            fnx.approximation.asadpour_atsp(fdg)
        with pytest.raises(nx.NetworkXError, match="not a complete DiGraph"):
            nx.approximation.asadpour_atsp(ndg)

    def test_christofides_path_graph_raises_complete_graph_error(self):
        """christofides on a non-complete fnx.Graph must raise the same
        NetworkXError(G must be a complete graph.) as upstream — not
        AttributeError on G._adj before validation runs.
        """
        fg = fnx.path_graph(4)
        ng = nx.path_graph(4)
        # Both flavors raise a NetworkXError (fnx wraps nx's, types are
        # distinct classes). Match by either-type and the canonical message.
        with pytest.raises(
            (fnx.NetworkXError, nx.NetworkXError), match="must be a complete graph"
        ):
            fnx.approximation.christofides(fg)
        with pytest.raises(nx.NetworkXError, match="must be a complete graph"):
            nx.approximation.christofides(ng)

    def test_path_graph_returns_walk(self):
        fg = fnx.path_graph(4)
        for u, v in fg.edges:
            fg[u][v]["weight"] = 1
        ng = nx.path_graph(4)
        for u, v in ng.edges:
            ng[u][v]["weight"] = 1
        f_route = fnx.approximation.traveling_salesman_problem(fg, cycle=False)
        n_route = nx.approximation.traveling_salesman_problem(ng, cycle=False)
        assert set(f_route) == set(fg.nodes)
        assert set(n_route) == set(ng.nodes)


# ---------------------------------------------------------------------------
# Ordered Ramsey recursion and clique removal
# ---------------------------------------------------------------------------


_RAMSEY_FAMILY = ("ramsey_R2", "clique_removal", "maximum_independent_set", "max_clique")


class _RamseyCollisionLabel:
    def __init__(self, value):
        self.value = value

    def __hash__(self):
        return 7

    def __eq__(self, other):
        return isinstance(other, _RamseyCollisionLabel) and self.value == other.value

    def __repr__(self):
        return f"RamseyLabel({self.value})"


def _ramsey_labels(size, kind):
    if kind == "collision":
        return [_RamseyCollisionLabel(index) for index in range(size)]
    if kind == "mixed":
        return [
            index if index % 3 == 0 else str(index) if index % 3 == 1 else (index,)
            for index in range(size)
        ]
    return list(range(size))


def _ramsey_pair(nodes, edges, source):
    reference = nx.Graph()
    actual = fnx.Graph() if source == "native" else nx.Graph()
    for graph in (reference, actual):
        graph.add_nodes_from(nodes)
        graph.add_edges_from(edges)
    return actual, reference


def _ramsey_input_order(graph):
    return list(graph), [(node, list(graph[node])) for node in graph]


def _assert_ramsey_validity(name, result, graph):
    import itertools

    if name == "ramsey_R2":
        cliques, independent = [result[0]], result[1]
    elif name == "clique_removal":
        independent, cliques = result
        assert set().union(*cliques) == set(graph)
        assert sum(map(len, cliques)) == len(graph)
    elif name == "max_clique":
        cliques, independent = [result], set()
    else:
        cliques, independent = [], result
    for clique in cliques:
        assert all(graph.has_edge(u, v) for u, v in itertools.combinations(clique, 2))
    assert all(not graph.has_edge(u, v) for u, v in itertools.combinations(independent, 2))


@needs_nx
@pytest.mark.parametrize("name", ["ramsey_R2", "clique_removal"])
@pytest.mark.parametrize("source", ["native", "networkx"])
@pytest.mark.parametrize("order", [4, 5, 6])
def test_ramsey_induced_selection_uses_the_strict_sparse_threshold(name, source, order):
    graph, reference = _ramsey_pair(
        [0, 3, 1, 2, 4, 5][:order], [(0, 3), (0, 1)], source
    )
    expected = getattr(nx.approximation, name)(reference, backend="networkx")
    actual = getattr(fnx.approximation, name)(graph)
    assert actual == expected
    clique = actual[0] if name == "ramsey_R2" else actual[1][0]
    assert clique == ({0, 3} if order == 4 else {0, 1})


@needs_nx
@pytest.mark.parametrize("name", _RAMSEY_FAMILY)
@pytest.mark.parametrize("source", ["native", "networkx"])
@pytest.mark.parametrize("labels", ["int", "mixed", "collision"])
@pytest.mark.parametrize("seed", range(12))
def test_ramsey_family_matches_ordered_recursive_copies(name, source, labels, seed):
    import random

    rng = random.Random(seed)
    nodes = _ramsey_labels(7 + seed % 5, labels)
    probability = (0.0, 0.2, 0.6, 1.0)[seed % 4]
    edges = [
        (u, v)
        for index, u in enumerate(nodes)
        for v in nodes[index + 1:]
        if rng.random() < probability
    ]
    rng.shuffle(nodes)
    rng.shuffle(edges)
    edges = [(v, u) if rng.random() < 0.5 else (u, v) for u, v in edges]
    if seed % 2:
        edges.extend((node, node) for node in nodes[::3])
    graph, reference = _ramsey_pair(nodes, edges, source)
    before = _ramsey_input_order(graph)
    expected = getattr(nx.approximation, name)(reference, backend="networkx")
    actual = getattr(fnx.approximation, name)(graph)
    assert actual == expected
    assert _ramsey_input_order(graph) == before
    _assert_ramsey_validity(name, actual, reference)


@needs_nx
@pytest.mark.parametrize("name", _RAMSEY_FAMILY)
@pytest.mark.parametrize("source", ["native", "networkx"])
@pytest.mark.parametrize("order,loops", [(0, False), (1, False), (1, True), (6, True)])
def test_ramsey_family_empty_and_loop_only_graphs(name, source, order, loops):
    nodes = _ramsey_labels(order, "collision")
    edges = [(node, node) for node in nodes] if loops else []
    graph, reference = _ramsey_pair(nodes, edges, source)
    actual = getattr(fnx.approximation, name)(graph)
    expected = getattr(nx.approximation, name)(reference, backend="networkx")
    assert actual == expected
    _assert_ramsey_validity(name, actual, reference)


@needs_nx
@pytest.mark.parametrize("name", _RAMSEY_FAMILY)
@pytest.mark.parametrize("source", ["native", "networkx"])
@pytest.mark.parametrize("labels", ["int", "collision"])
def test_ramsey_family_copies_asymmetric_visible_rows(name, source, labels):
    nodes = _ramsey_labels(7, labels)
    edges = [
        (nodes[u], nodes[v]) for u, v in
        [(0, 3), (0, 1), (1, 3), (1, 4), (2, 4), (2, 5), (4, 5), (5, 6)]
    ]
    order = [nodes[index] for index in (0, 3, 1, 2, 4, 6, 5)]
    graph, reference = _ramsey_pair(order, edges, source)
    indices = {node: index for index, node in enumerate(nodes)}
    predicate = lambda u, v: indices[u] < indices[v]
    graph = (fnx if source == "native" else nx).subgraph_view(graph, filter_edge=predicate)
    reference = nx.subgraph_view(reference, filter_edge=predicate)
    before = _ramsey_input_order(graph)
    assert getattr(fnx.approximation, name)(graph) == getattr(nx.approximation, name)(
        reference, backend="networkx"
    )
    assert _ramsey_input_order(graph) == before


@needs_nx
@pytest.mark.parametrize("name", _RAMSEY_FAMILY)
@pytest.mark.parametrize("source", ["native", "networkx"])
def test_ramsey_family_owns_the_search_without_graph_conversion(monkeypatch, name, source):
    graph, reference = _ramsey_pair(
        [0, 3, 1, 2, 4, 5], [(0, 3), (0, 1), (1, 4), (2, 5)], source
    )
    expected = getattr(nx.approximation, name)(reference, backend="networkx")

    def no_delegation(*args, **kwargs):
        pytest.fail("Ramsey approximations must use the owned ordered-row search")

    monkeypatch.setattr(fnx, "_coerce_arg_to_fnx_graph", no_delegation)
    for algorithm in _RAMSEY_FAMILY:
        monkeypatch.setattr(nx.approximation, algorithm, no_delegation)
    assert getattr(fnx.approximation, name)(graph) == expected


@needs_nx
@pytest.mark.parametrize("source", ["native", "networkx"])
@pytest.mark.parametrize("selection", ["subgraph", "predicate"])
@pytest.mark.parametrize("labels", ["int", "collision"])
def test_ramsey_first_induced_copy_uses_filtered_views_parent(source, selection, labels):
    nodes = _ramsey_labels(6, labels)
    order = [nodes[index] for index in (0, 3, 1, 2, 4, 5)]
    graph, reference = _ramsey_pair(
        order, [(nodes[0], nodes[3]), (nodes[0], nodes[1])], source
    )
    selected = {nodes[index] for index in range(4)}
    if selection == "subgraph":
        graph = graph.subgraph(selected)
        reference = reference.subgraph(selected)
    else:
        graph = (fnx if source == "native" else nx).subgraph_view(
            graph, filter_node=lambda node: node in selected
        )
        reference = nx.subgraph_view(reference, filter_node=lambda node: node in selected)
    actual = fnx.approximation.ramsey_R2(graph)
    expected = nx.approximation.ramsey_R2(reference, backend="networkx")
    assert actual == expected
    if labels == "int":
        assert actual[0] == {0, 1}


@needs_nx
@pytest.mark.parametrize("source", ["native", "networkx"])
def test_ramsey_non_neighbors_excludes_a_non_reflexive_pivot(source):
    node = float("nan")
    graph, reference = _ramsey_pair([node], [], source)
    expected = nx.approximation.ramsey_R2(reference, backend="networkx")
    assert fnx.approximation.ramsey_R2(graph) == expected == ({node}, {node})
