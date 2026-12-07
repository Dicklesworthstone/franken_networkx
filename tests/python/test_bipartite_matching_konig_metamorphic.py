"""Oracle-free / metamorphic tests for bipartite matching + vertex cover.

These cross-check independent algorithms against each other and against the
theorems that define them — finding correctness bugs that differential-only
testing can miss:

- **König's theorem**: in a bipartite graph, the size of a maximum matching
  equals the size of a minimum vertex cover.
- **Definitional invariant**: the complement of a vertex cover is an
  independent set (no edge has both endpoints outside the cover).
- **Differential parity**: matching size matches networkx.

No mocks: real fnx + real networkx on randomly generated bipartite graphs.

br-r37-c1-a93hl
"""

from __future__ import annotations

import random
import sys

import pytest
import networkx as nx
import franken_networkx as fnx
from franken_networkx.algorithms import bipartite as fbp
from networkx.algorithms import bipartite as nbp


def _random_bipartite(seed):
    r = random.Random(seed)
    n1 = r.randint(2, 7)
    n2 = r.randint(2, 7)
    top = list(range(n1))
    bot = list(range(n1, n1 + n2))
    edges = [(u, v) for u in top for v in bot if r.random() < 0.4]
    g = fnx.Graph()
    g.add_nodes_from(top)
    g.add_nodes_from(bot)
    g.add_edges_from(edges)
    return g, top, bot, edges


@pytest.mark.parametrize("seed", range(60))
def test_konig_matching_equals_vertex_cover(seed):
    g, top, bot, edges = _random_bipartite(seed)
    if not edges:
        pytest.skip("empty graph")
    matching = fbp.hopcroft_karp_matching(g, top_nodes=top)
    matching_size = len(matching) // 2
    cover = fbp.to_vertex_cover(g, matching, top_nodes=top)
    # König: |max matching| == |min vertex cover|.
    assert matching_size == len(cover)


@pytest.mark.parametrize("seed", range(60))
def test_vertex_cover_complement_is_independent(seed):
    g, top, bot, edges = _random_bipartite(seed)
    if not edges:
        pytest.skip("empty graph")
    matching = fbp.hopcroft_karp_matching(g, top_nodes=top)
    cover = fbp.to_vertex_cover(g, matching, top_nodes=top)
    complement = set(g.nodes()) - set(cover)
    # The complement of a vertex cover must be an independent set.
    for u, v in edges:
        assert not (u in complement and v in complement), (
            f"edge ({u},{v}) uncovered: cover is not valid"
        )


@pytest.mark.parametrize("seed", range(60))
def test_matching_size_matches_networkx(seed):
    g, top, bot, edges = _random_bipartite(seed)
    if not edges:
        pytest.skip("empty graph")
    ng = nx.Graph()
    ng.add_nodes_from(top)
    ng.add_nodes_from(bot)
    ng.add_edges_from(edges)
    fnx_size = len(fbp.hopcroft_karp_matching(g, top_nodes=top)) // 2
    nx_size = len(nbp.hopcroft_karp_matching(ng, top_nodes=top)) // 2
    assert fnx_size == nx_size


def test_konig_on_complete_bipartite_closed_form():
    # K_{m,n}: maximum matching is min(m, n); so is the min vertex cover.
    for m, n in [(3, 5), (4, 4), (2, 7), (6, 3)]:
        g = fnx.complete_bipartite_graph(m, n)
        top = list(range(m))
        matching = fbp.hopcroft_karp_matching(g, top_nodes=top)
        assert len(matching) // 2 == min(m, n)
        cover = fbp.to_vertex_cover(g, matching, top_nodes=top)
        assert len(cover) == min(m, n)


def _maximum_matching_size(top, adjacency):
    """Kuhn's augmenting-path algorithm — an oracle that does not call fnx.

    König ties the matching to the cover, but a matching and a cover that were
    BOTH wrong by the same amount would still satisfy it. This computes the
    maximum independently. (Cross-checked against exhaustive search over all
    edge subsets on the smaller draws: they agree.)
    """
    partner = {}

    def augment(u, seen):
        for v in adjacency.get(u, ()):
            if v in seen:
                continue
            seen.add(v)
            if v not in partner or augment(partner[v], seen):
                partner[v] = u
                return True
        return False

    return sum(1 for u in top if augment(u, set()))


@pytest.mark.parametrize("seed", range(60))
def test_returned_matching_is_actually_a_matching(seed):
    """The suite validates the COVER thoroughly and never the matching itself."""
    g, top, bot, edges = _random_bipartite(seed)
    matching = fbp.hopcroft_karp_matching(g, top_nodes=top)

    # Symmetric: the dict reports both directions of each pair.
    for u, v in matching.items():
        assert matching.get(v) == u
        # A matched pair has to be an edge of the graph.
        assert g.has_edge(u, v)
    # No node is matched to two different partners.
    assert len(set(matching.values())) == len(matching)
    assert set(matching) <= set(g.nodes())


@pytest.mark.parametrize("seed", range(60))
def test_matching_is_maximum_not_merely_maximal(seed):
    """König holds for a wrong matching paired with an equally wrong cover."""
    g, top, bot, edges = _random_bipartite(seed)
    adjacency = {u: list(g.neighbors(u)) for u in top}
    assert len(fbp.hopcroft_karp_matching(g, top_nodes=top)) // 2 == _maximum_matching_size(
        top, adjacency
    )


@pytest.mark.parametrize("size", [1200, 1201], ids=["perfect", "unmatched-endpoint"])
def test_vertex_cover_scans_alternating_chain_rows_linearly(size):
    graph = nx.path_graph(size)
    matched_size = size - size % 2
    matching = {
        node: node + 1 if node % 2 == 0 else node - 1
        for node in range(matched_size)
    }
    reads = 0
    read_code = nx.Graph.__getitem__.__code__

    def count_reads(frame, event, arg):
        nonlocal reads
        if event == "call" and frame.f_code is read_code and frame.f_locals["self"] is graph:
            reads += 1
            if reads > 12 * size:
                pytest.fail("vertex-cover extraction repeated whole-chain searches")

    previous_profile = sys.getprofile()
    sys.setprofile(count_reads)
    try:
        cover = fbp.to_vertex_cover(graph, matching, top_nodes=range(0, size, 2))
    finally:
        sys.setprofile(previous_profile)
    # With a perfect matching no left vertex starts an alternating path.
    # The unmatched endpoint of an odd chain reaches every vertex instead.
    assert cover == set(range(size % 2, size, 2))
    assert len(cover) == len(matching) // 2


@pytest.mark.parametrize("owner", [nx, fnx], ids=["networkx-input", "fnx-input"])
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("labels", ["integers", "strings", "colliding-integers"])
@pytest.mark.parametrize("seed", range(4))
def test_vertex_cover_alternating_region_matches_networkx(owner, graph_type, labels, seed):
    rng = random.Random(seed)
    left_size, right_size = 4 + seed, 7 - seed
    count = left_size + right_size
    if labels == "strings":
        nodes = [f"node-{node}" for node in range(count)]
    elif labels == "colliding-integers":
        nodes = [node * sys.hash_info.modulus for node in range(count)]
    else:
        nodes = list(range(count))
    edges = [
        (u, v) for u in nodes[:left_size] for v in nodes[left_size:]
        if rng.random() < 0.4
    ]
    reference, graph = getattr(nx, graph_type)(), getattr(owner, graph_type)()
    for current in (reference, graph):
        current.add_nodes_from(nodes)
        current.add_edges_from(edges)
        if current.is_multigraph():
            current.add_edges_from(edges[::2])
    top = nodes[:left_size] if seed % 2 else nodes[left_size:]
    matching = nbp.hopcroft_karp_matching(reference, top_nodes=top)
    expected = nbp.to_vertex_cover(reference, matching, top_nodes=top)
    actual = fbp.to_vertex_cover(graph, matching, top_nodes=top)
    assert actual == expected
    assert list(actual) == list(expected)
    assert len(actual) == len(matching) // 2
    assert all(u in actual or v in actual for u, v in edges)


@pytest.mark.parametrize(
    "matching,top",
    [
        ({0: 1}, [0, 2, 4]),
        ({0: 1, 1: 0, 8: 9, 9: 8}, [0, 2, 4]),
        ({0: 2, 2: 0}, [0, 2, 4]),
        ({0: 1, 1: 0}, [0, 1]),
        ({0: 1, 1: 0}, [0, 2, 4, 99]),
    ],
    ids=["asymmetric-matching", "unknown-match", "nonedge-match", "invalid-partition", "unknown-top"],
)
def test_vertex_cover_retains_unvalidated_input_behavior(matching, top):
    graph = nx.path_graph(5)
    assert fbp.to_vertex_cover(graph, matching, top_nodes=top) == nbp.to_vertex_cover(
        graph, matching, top_nodes=top
    )


def test_vertex_cover_retains_matching_provider_effects():
    def observe(implementation):
        graph = nx.Graph([(0, 3), (1, 3), (1, 4), (2, 4)])
        events = []

        class Matching(dict):
            def items(self):
                events.append("items")
                graph.remove_edge(2, 4)
                return super().items()

        matching = Matching({0: 3, 3: 0, 1: 4, 4: 1})
        cover = implementation(graph, matching, top_nodes=[0, 1, 2])
        return cover, events, list(graph.edges)

    expected = observe(nbp.to_vertex_cover)
    assert expected[0] == {0, 1}
    assert expected[1] == ["items"]
    assert observe(fbp.to_vertex_cover) == expected
