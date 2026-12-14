"""Byte-exact seeded RNG parity for native random generators vs networkx.

franken_networkx implements many random graph generators natively in
Rust, reproducing networkx's MT19937 ``PythonRandom`` draw sequence so
that a given ``seed`` yields the *exact same* graph. The existing
generator tests check structural shape and that the native path does not
fall back to networkx (they monkeypatch ``nx`` to fail), but none assert
the produced edges equal those of the **real** upstream library.

This test closes that gap: for each generator and seed it asserts that
fnx and the real networkx produce identical node lists *and* identical
edge lists *in the same order*. It is a tripwire for any future drift in
the native RNG / draw-order reproduction.

br-r37-c1-0seyw
"""

from __future__ import annotations

import pytest
import networkx as nx

import franken_networkx as fnx


def _fingerprint(G):
    """Exact, order-sensitive fingerprint: nodes, edges, and graph kind."""
    return (
        [str(n) for n in G.nodes()],
        [tuple(str(x) for x in e) for e in G.edges()],
        G.is_directed(),
        G.is_multigraph(),
    )


# Each entry: (id, callable(lib, seed) -> graph). The callable must build
# the same graph from `lib` (fnx or nx) given the seed.
_GENERATORS = [
    ("gnp_random_graph",
     lambda lib, s: lib.gnp_random_graph(25, 0.2, seed=s)),
    ("gnp_random_graph_directed",
     lambda lib, s: lib.gnp_random_graph(20, 0.2, seed=s, directed=True)),
    ("fast_gnp_random_graph",
     lambda lib, s: lib.fast_gnp_random_graph(25, 0.2, seed=s)),
    ("gnm_random_graph",
     lambda lib, s: lib.gnm_random_graph(25, 40, seed=s)),
    ("erdos_renyi_graph",
     lambda lib, s: lib.erdos_renyi_graph(22, 0.25, seed=s)),
    ("barabasi_albert_graph",
     lambda lib, s: lib.barabasi_albert_graph(25, 3, seed=s)),
    ("dual_barabasi_albert_graph",
     lambda lib, s: lib.dual_barabasi_albert_graph(25, 1, 3, 0.5, seed=s)),
    ("extended_barabasi_albert_graph",
     lambda lib, s: lib.extended_barabasi_albert_graph(22, 2, 0.2, 0.2, seed=s)),
    ("watts_strogatz_graph",
     lambda lib, s: lib.watts_strogatz_graph(25, 4, 0.3, seed=s)),
    ("newman_watts_strogatz_graph",
     lambda lib, s: lib.newman_watts_strogatz_graph(25, 4, 0.3, seed=s)),
    ("connected_watts_strogatz_graph",
     lambda lib, s: lib.connected_watts_strogatz_graph(25, 4, 0.3, seed=s)),
    ("random_regular_graph",
     lambda lib, s: lib.random_regular_graph(4, 20, seed=s)),
    ("powerlaw_cluster_graph",
     lambda lib, s: lib.powerlaw_cluster_graph(30, 3, 0.4, seed=s)),
    ("random_lobster",
     lambda lib, s: lib.random_lobster(15, 0.4, 0.4, seed=s)),
    ("random_powerlaw_tree",
     lambda lib, s: lib.random_powerlaw_tree(15, seed=s, tries=1_000_000)),
    ("duplication_divergence_graph",
     lambda lib, s: lib.duplication_divergence_graph(20, 0.4, seed=s)),
]


@pytest.mark.parametrize("name,builder", _GENERATORS, ids=[g[0] for g in _GENERATORS])
@pytest.mark.parametrize("seed", range(20))
def test_seeded_generator_matches_networkx_byte_exact(name, builder, seed):
    fg = builder(fnx, seed)
    ng = builder(nx, seed)
    assert _fingerprint(fg) == _fingerprint(ng), (
        f"{name} seed={seed}: fnx graph diverges from networkx"
    )


@pytest.mark.parametrize("name,builder", _GENERATORS, ids=[g[0] for g in _GENERATORS])
def test_seeded_generator_is_reproducible(name, builder):
    """Same seed twice → identical graph (determinism)."""
    a = builder(fnx, 12345)
    b = builder(fnx, 12345)
    assert _fingerprint(a) == _fingerprint(b), f"{name}: not reproducible for fixed seed"


@pytest.mark.parametrize("name,builder", _GENERATORS, ids=[g[0] for g in _GENERATORS])
def test_distinct_seeds_usually_differ(name, builder):
    """A handful of distinct seeds should not all collapse to one graph.

    Guards against a broken RNG that ignores the seed entirely. Tiny
    deterministic generators may coincide for some pairs, so we only
    require that not *all* sampled seeds yield the same signature.
    """
    sigs = {repr(_fingerprint(builder(fnx, s))) for s in range(6)}
    assert len(sigs) > 1, f"{name}: every seed produced an identical graph"


# br-r37-c1-cdf1v: networkx's @py_random_state accepts a random.Random, a numpy
# RandomState or Generator (wrapped), and None - which means the GLOBAL random
# module state, so random.seed(k) makes networkx reproducible. These generators
# built random.Random(seed) themselves (TypeError on an instance, fresh entropy
# for None), or ran another algorithm (random_unlabeled_tree, the labeled rooted
# forest), or dropped graph attributes networkx sets (root, name).
_SEED_KIND_GENERATORS = [
    ("random_labeled_tree", lambda lib, s: lib.random_labeled_tree(9, seed=s)),
    ("random_labeled_rooted_tree", lambda lib, s: lib.random_labeled_rooted_tree(9, seed=s)),
    ("random_labeled_rooted_forest", lambda lib, s: lib.random_labeled_rooted_forest(9, seed=s)),
    ("random_unlabeled_tree", lambda lib, s: lib.random_unlabeled_tree(9, seed=s)),
    ("random_unlabeled_tree_many", lambda lib, s: lib.random_unlabeled_tree(8, number_of_trees=3, seed=s)),
    ("relaxed_caveman_graph", lambda lib, s: lib.relaxed_caveman_graph(3, 4, 0.3, seed=s)),
    ("soft_random_geometric_graph", lambda lib, s: lib.soft_random_geometric_graph(10, 0.4, seed=s)),
    ("thresholded_random_geometric_graph", lambda lib, s: lib.thresholded_random_geometric_graph(10, 0.4, 0.2, seed=s)),
    ("geographical_threshold_graph", lambda lib, s: lib.geographical_threshold_graph(10, 0.5, seed=s)),
    ("waxman_graph", lambda lib, s: lib.waxman_graph(10, seed=s)),
    ("navigable_small_world_graph", lambda lib, s: lib.navigable_small_world_graph(3, seed=s)),
    ("k_random_intersection_graph", lambda lib, s: lib.k_random_intersection_graph(8, 4, 2, seed=s)),
    ("k_random_intersection_k_over_m", lambda lib, s: lib.k_random_intersection_graph(5, 2, 3, seed=s)),
    ("dual_barabasi_albert_graph", lambda lib, s: lib.dual_barabasi_albert_graph(12, 1, 2, 0.5, seed=s)),
    ("uniform_random_intersection_graph", lambda lib, s: lib.uniform_random_intersection_graph(8, 4, 0.3, seed=s)),
    ("general_random_intersection_graph", lambda lib, s: lib.general_random_intersection_graph(9, 4, [0.1, 0.4, 0.6, 0.3], seed=s)),
    ("partial_duplication_graph", lambda lib, s: lib.partial_duplication_graph(10, 3, 0.5, 0.3, seed=s)),
    ("random_partition_graph", lambda lib, s: lib.random_partition_graph([4, 5], 0.5, 0.1, seed=s)),
    ("planted_partition_graph", lambda lib, s: lib.planted_partition_graph(2, 4, 0.5, 0.1, seed=s)),
    ("gaussian_random_partition_graph", lambda lib, s: lib.gaussian_random_partition_graph(18, 4, 2, 0.5, 0.1, seed=s)),
    ("gnm_random_graph", lambda lib, s: lib.gnm_random_graph(8, 10, seed=s)),
]


def _seeded(kind):
    import random

    import numpy as np

    if kind == "int":
        return 11
    if kind == "random.Random":
        return random.Random(11)
    if kind == "RandomState":
        return np.random.RandomState(11)
    if kind == "Generator":
        return np.random.default_rng(11)
    random.seed(11)
    np.random.seed(11)
    return None


def _outcome(builder, lib, kind):
    """The graphs built - order, data and graph attributes - or the exception."""
    try:
        result = builder(lib, _seeded(kind))
    except Exception as exc:  # noqa: BLE001 - the exception is the outcome
        return ("raise", type(exc).__name__, str(exc))
    graphs = result if isinstance(result, list) else [result]
    return [
        (
            _fingerprint(g),
            [repr(d) for _, d in g.nodes(data=True)],
            [repr(d) for *_, d in g.edges(data=True)],
            [list(g.adj[u]) for u in g],
            dict(g.graph),
        )
        for g in graphs
    ]


@pytest.mark.parametrize("kind", ["int", "random.Random", "RandomState", "Generator", "global None"])
@pytest.mark.parametrize("name,builder", _SEED_KIND_GENERATORS, ids=[g[0] for g in _SEED_KIND_GENERATORS])
def test_every_seed_kind_draws_networkx_graph(name, builder, kind):
    assert _outcome(builder, fnx, kind) == _outcome(builder, nx, kind)


def _native_seed(kind):
    import numpy as np

    return {
        "-1": -1,
        "-12345": -12345,
        "True": True,
        "1.5": 1.5,
        "nan": float("nan"),
        "str": "x",
        "numpy int": np.int64(3),
    }[kind]


def _call_outcome(builder, lib, seed):
    try:
        g = builder(lib, seed)
    except Exception as exc:  # noqa: BLE001 - the exception is the outcome
        return type(exc).__name__, str(exc)
    return _fingerprint(g)


# br-r37-c1-cdf1v: the native kernels seed MT19937 as random.seed(int) does -
# from abs(int) - but _native_random_seed masked a negative int to 2**64 - n
# (another graph), and handed a float / str / numpy int to the binding
# (TypeError, or a graph for a float) where networkx's create_py_random_state
# raises ValueError("... cannot be used to generate a random.Random instance").
@pytest.mark.parametrize("kind", ["-1", "-12345", "True", "1.5", "nan", "str", "numpy int"])
@pytest.mark.parametrize("name,builder", _GENERATORS, ids=[g[0] for g in _GENERATORS])
def test_int_like_and_invalid_seeds_match_networkx(name, builder, kind):
    assert _call_outcome(builder, fnx, _native_seed(kind)) == _call_outcome(builder, nx, _native_seed(kind))


# br-r37-c1-cdf1v: spectral_graph_forge ran its own algorithm (a median threshold
# over a noise blend, relabelled to G's nodes), so no seed drew networkx's graph,
# and np.random.RandomState(seed) raised TypeError on a numpy RNG. It is
# networkx's algorithm on networkx's np_random_state now.
@pytest.mark.parametrize("kind", ["int", "RandomState", "Generator", "global None", "random.Random", "1.5"])
@pytest.mark.parametrize("transformation", ["identity", "modularity", "bogus"])
@pytest.mark.parametrize("alpha", [0.0, 0.4, 1.0, 1.7])
@pytest.mark.parametrize(
    "build",
    [
        lambda lib: lib.karate_club_graph(),
        lambda lib: lib.relabel_nodes(lib.cycle_graph(6), dict(enumerate("abcdef"))),
        lambda lib: lib.Graph([(0, 1, {"weight": 3}), (1, 2, {"weight": 0.5}), (2, 0, {})]),
    ],
    ids=["karate", "str_labels", "weighted"],
)
def test_spectral_graph_forge_is_networkx_for_every_seed_kind(build, alpha, transformation, kind):
    import numpy as np

    def seed():
        if kind == "int":
            return 11
        if kind == "RandomState":
            return np.random.RandomState(4)
        if kind == "Generator":
            return np.random.default_rng(4)
        if kind == "random.Random":
            import random

            return random.Random(3)
        if kind == "1.5":
            return 1.5
        np.random.seed(7)
        return None

    def outcome(lib):
        s = seed()
        try:
            g = lib.spectral_graph_forge(build(lib), alpha, transformation=transformation, seed=s)
        except Exception as exc:  # noqa: BLE001 - the exception is the outcome
            return type(exc).__name__, str(exc).replace(hex(id(s)), "ID")
        return list(g.nodes(data=True)), list(g.edges(data=True)), dict(g.graph)

    assert outcome(fnx) == outcome(nx)


# br-r37-c1-cdf1v: networkx's @py_random_state resolves the seed before
# navigable_small_world_graph's p / q / r checks.
@pytest.mark.parametrize("args", [(3, 0), (3, 1, -1), (3, 1, 1, -1)])
@pytest.mark.parametrize("seed", [1.5, "x"])
def test_navigable_small_world_resolves_the_seed_first(args, seed):
    assert _call_outcome(lambda lib, s: lib.navigable_small_world_graph(*args, seed=s), fnx, seed) == _call_outcome(
        lambda lib, s: lib.navigable_small_world_graph(*args, seed=s), nx, seed
    )


# br-r37-c1-ols3t: the native kernels draw networkx's stream for every seed
# networkx resolves to a random.Random - the instance a caller passes, the
# global random._inst for None (and for the random module), random.Random(seed)
# for an int of 2**64 or more - by running on its getstate() and setstate()ing
# the advanced state back, so the caller's generator ends where networkx leaves
# it. Before, the bridge drew ONE u64 from it (fresh entropy for None): another
# graph, and the generator left elsewhere. A numpy seed runs networkx's body.
_NATIVE_CALLS = [
    ("gnp", lambda lib, s: lib.gnp_random_graph(20, 0.3, seed=s)),
    ("gnp_directed", lambda lib, s: lib.gnp_random_graph(15, 0.3, seed=s, directed=True)),
    ("gnp_p0", lambda lib, s: lib.gnp_random_graph(6, 0, seed=s)),
    ("gnp_p1", lambda lib, s: lib.gnp_random_graph(6, 1, seed=s)),
    ("erdos_renyi_create_using", lambda lib, s: lib.erdos_renyi_graph(8, 0.4, seed=s, create_using=lib.Graph())),
    ("gnm", lambda lib, s: lib.gnm_random_graph(20, 30, seed=s)),
    ("gnm_directed", lambda lib, s: lib.gnm_random_graph(12, 40, seed=s, directed=True)),
    ("gnm_saturated", lambda lib, s: lib.gnm_random_graph(5, 50, seed=s)),
    ("fast_gnp", lambda lib, s: lib.fast_gnp_random_graph(40, 0.1, seed=s)),
    ("fast_gnp_directed", lambda lib, s: lib.fast_gnp_random_graph(30, 0.1, seed=s, directed=True)),
    ("watts_strogatz", lambda lib, s: lib.watts_strogatz_graph(25, 4, 0.3, seed=s)),
    ("newman_watts_strogatz", lambda lib, s: lib.newman_watts_strogatz_graph(25, 4, 0.3, seed=s)),
    ("newman_watts_strogatz_create_using", lambda lib, s: lib.newman_watts_strogatz_graph(9, 4, 0.5, seed=s, create_using=lib.Graph)),
    ("connected_watts_strogatz", lambda lib, s: lib.connected_watts_strogatz_graph(25, 4, 0.3, seed=s)),
    ("connected_watts_strogatz_exhausted", lambda lib, s: lib.connected_watts_strogatz_graph(10, 2, 0.9, tries=3, seed=s)),
    ("powerlaw_cluster", lambda lib, s: lib.powerlaw_cluster_graph(30, 3, 0.4, seed=s)),
    ("random_geometric", lambda lib, s: lib.random_geometric_graph(20, 0.3, seed=s)),
    ("gn", lambda lib, s: lib.gn_graph(15, seed=s)),
    ("gn_multidigraph", lambda lib, s: lib.gn_graph(6, create_using=lib.MultiDiGraph, seed=s)),
    ("gnc", lambda lib, s: lib.gnc_graph(15, seed=s)),
    ("gnc_multidigraph", lambda lib, s: lib.gnc_graph(6, create_using=lib.MultiDiGraph, seed=s)),
    ("gnr", lambda lib, s: lib.gnr_graph(15, 0.4, seed=s)),
    ("scale_free", lambda lib, s: lib.scale_free_graph(30, seed=s)),
]


def _streamed_seed(kind):
    import random

    import numpy as np

    random.seed(99)
    np.random.seed(99)
    return {
        "random.Random": lambda: random.Random(5),
        "global None": lambda: None,
        "random module": lambda: random,
        "int >= 2**64": lambda: 2**64 + 5,
        "RandomState": lambda: np.random.RandomState(5),
        "Generator": lambda: np.random.default_rng(5),
        "numpy.random module": lambda: np.random,
    }[kind]()


def _outcome_and_rng_state(builder, lib, kind):
    import random

    import numpy as np

    seed = _streamed_seed(kind)
    try:
        g = builder(lib, seed)
    except Exception as exc:  # noqa: BLE001 - the exception is the outcome
        result = (type(exc).__name__, str(exc))
    else:
        kw = {"keys": True} if g.is_multigraph() else {}
        result = (
            type(g).__name__,
            [repr(x) for x in g.nodes(data=True)],
            [repr(e) for e in g.edges(data=True, **kw)],
            [list(map(repr, g.adj[u])) for u in g],
        )
    if isinstance(seed, random.Random):
        instance = seed.getstate()
    elif isinstance(seed, np.random.RandomState):
        instance = repr(seed.get_state(legacy=False))
    elif isinstance(seed, np.random.Generator):
        instance = repr(seed.bit_generator.state)
    else:
        instance = None
    return result, instance, random.getstate(), repr(np.random.get_state(legacy=False))


@pytest.mark.parametrize(
    "kind",
    ["random.Random", "global None", "random module", "int >= 2**64", "RandomState", "Generator",
     "numpy.random module"],
)
@pytest.mark.parametrize("name,builder", _NATIVE_CALLS, ids=[c[0] for c in _NATIVE_CALLS])
def test_native_generators_draw_and_advance_networkx_stream(name, builder, kind):
    assert _outcome_and_rng_state(builder, fnx, kind) == _outcome_and_rng_state(builder, nx, kind)


# br-r37-c1-cdf1v: networkx's decorator resolves the seed before any argument
# check, so an invalid seed raises its ValueError whatever else is wrong.
_BAD_ARGUMENT_CALLS = [
    ("barabasi_albert_graph", (5, 0)), ("dual_barabasi_albert_graph", (5, 0, 1, 0.5)),
    ("extended_barabasi_albert_graph", (5, 0, 0.1, 0.1)), ("duplication_divergence_graph", (5, 1.5)),
    ("gn_graph", (-1,)), ("geographical_threshold_graph", (-1, 0.5)), ("planted_partition_graph", (2, 3, 1.5, 0.1)),
    ("random_partition_graph", ([3, 3], 1.5, 0.1)), ("random_regular_graph", (3, 5)), ("random_labeled_tree", (0,)),
    ("random_labeled_rooted_tree", (0,)), ("random_unlabeled_tree", (0,)), ("random_unlabeled_rooted_tree", (0,)),
    ("soft_random_geometric_graph", (-1, 0.3)), ("thresholded_random_geometric_graph", (-1, 0.3, 0.1)),
    ("waxman_graph", (-1,)), ("random_powerlaw_tree", (0,)), ("random_powerlaw_tree_sequence", (0,)),
    ("gnp_random_graph", (-1, 0.5)), ("fast_gnp_random_graph", (-1, 0.5)), ("gnm_random_graph", (-1, 3)),
    ("watts_strogatz_graph", (5, 7, 0.1)), ("newman_watts_strogatz_graph", (5, 7, 0.1)),
    ("connected_watts_strogatz_graph", (5, 7, 0.1)), ("powerlaw_cluster_graph", (5, 0, 0.1)),
    ("random_geometric_graph", (-1, 0.3)), ("gnc_graph", (-1,)), ("gnr_graph", (5, 1.5)), ("scale_free_graph", (5, -1)),
]


@pytest.mark.parametrize("seed", [1.5, "x"])
@pytest.mark.parametrize("name,args", _BAD_ARGUMENT_CALLS, ids=[c[0] for c in _BAD_ARGUMENT_CALLS])
def test_an_invalid_seed_is_rejected_before_the_arguments(name, args, seed):
    assert _call_outcome(lambda lib, s: getattr(lib, name)(*args, seed=s), fnx, seed) == _call_outcome(
        lambda lib, s: getattr(lib, name)(*args, seed=s), nx, seed
    )


_BACKEND_RANDOM_CASES = [
    ("fast_gnp_random_graph", (14, 0.3), {}),
    ("fast_gnp_random_graph", (14, 0.3), {"directed": True}),
    ("gnm_random_graph", (14, 28), {}),
    ("gnm_random_graph", (14, 28), {"directed": True}),
    ("dense_gnm_random_graph", (12, 30), {}),
    ("newman_watts_strogatz_graph", (14, 4, 0.3), {}),
    ("connected_watts_strogatz_graph", (14, 4, 0.3), {}),
    ("random_regular_graph", (3, 12), {}),
    ("configuration_model", ([3, 2, 2, 1],), {}),
    ("directed_configuration_model", ([2, 1, 1, 0], [1, 1, 1, 1]), {}),
    ("expected_degree_graph", ([3, 2, 2, 1, 0],), {"selfloops": False}),
    ("powerlaw_cluster_graph", (14, 2, 0.3), {}),
    ("dual_barabasi_albert_graph", (14, 1, 3, 0.4), {}),
    ("extended_barabasi_albert_graph", (14, 2, 0.1, 0.2), {}),
    ("scale_free_graph", (14,), {}),
    ("stochastic_block_model", ([4, 3], [[0.7, 0.2], [0.2, 0.6]]), {}),
    ("stochastic_block_model", ([4, 3], [[0.7, 0.2], [0.4, 0.6]]),
     {"directed": True, "selfloops": True, "sparse": False}),
    ("random_partition_graph", ([4, 3], 0.6, 0.2), {"directed": True}),
    ("planted_partition_graph", (2, 4, 0.6, 0.2), {}),
    ("gaussian_random_partition_graph", (15, 4, 2, 0.6, 0.2), {}),
]


def _backend_random_graph_state(graph):
    edge_kwargs = {"keys": True} if graph.is_multigraph() else {}
    return (
        graph.is_directed(), graph.is_multigraph(), dict(graph.graph),
        list(graph.nodes(data=True)), list(graph.edges(data=True, **edge_kwargs)),
        [(node, list(graph.adj[node])) for node in graph],
    )


@pytest.mark.parametrize("name,args,kwargs", _BACKEND_RANDOM_CASES)
@pytest.mark.parametrize("kind", ["int", "random.Random", "RandomState", "Generator"])
def test_random_generator_backend_preserves_graph_and_rng_stream(name, args, kwargs, kind):
    import random

    import numpy as np

    def run(backend):
        seed = _seeded(kind)
        graph = getattr(nx, name)(*args, seed=seed, backend=backend, **kwargs)
        if isinstance(seed, random.Random):
            state = seed.getstate()
        elif isinstance(seed, np.random.RandomState):
            state = repr(seed.get_state(legacy=False))
        elif isinstance(seed, np.random.Generator):
            state = repr(seed.bit_generator.state)
        else:
            state = None
        return graph, state

    expected, expected_state = run("networkx")
    actual, actual_state = run("franken_networkx")
    assert isinstance(actual, (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph))
    assert _backend_random_graph_state(actual) == _backend_random_graph_state(expected)
    assert actual_state == expected_state


_BACKEND_CREATE_USING_CASES = [
    ("fast_gnp_random_graph", (12, 0.3), {}, "Graph"),
    ("gnm_random_graph", (12, 24), {"directed": True}, "DiGraph"),
    ("dense_gnm_random_graph", (12, 24), {}, "Graph"),
    ("newman_watts_strogatz_graph", (12, 4, 0.3), {}, "Graph"),
    ("connected_watts_strogatz_graph", (12, 4, 0.3), {}, "Graph"),
    ("random_regular_graph", (3, 12), {}, "Graph"),
    ("configuration_model", ([3, 2, 2, 1],), {}, "MultiGraph"),
    ("directed_configuration_model", ([2, 1, 1, 0], [1, 1, 1, 1]), {}, "MultiDiGraph"),
    ("powerlaw_cluster_graph", (12, 2, 0.3), {}, "Graph"),
    ("dual_barabasi_albert_graph", (12, 1, 3, 0.4), {}, "Graph"),
    ("extended_barabasi_albert_graph", (12, 2, 0.1, 0.2), {}, "Graph"),
]


@pytest.mark.parametrize("name,args,kwargs,graph_kind", _BACKEND_CREATE_USING_CASES)
@pytest.mark.parametrize("owner", ["networkx", "franken_networkx"])
def test_random_generator_backend_populates_the_supplied_graph(name, args, kwargs, graph_kind, owner):
    module = nx if owner == "networkx" else fnx
    actual = getattr(module, graph_kind)(name="discarded")
    actual.add_edge("old", "edge", weight=99)
    expected = getattr(nx, graph_kind)(name="discarded")
    expected.add_edge("old", "edge", weight=99)

    reference = getattr(nx, name)(
        *args, seed=11, create_using=expected, backend="networkx", **kwargs
    )
    result = getattr(nx, name)(
        *args, seed=11, create_using=actual, backend="franken_networkx", **kwargs
    )
    assert reference is expected
    assert result is actual
    assert "old" not in actual
    assert _backend_random_graph_state(actual) == _backend_random_graph_state(expected)


@pytest.mark.parametrize("owner", ["networkx", "franken_networkx"])
@pytest.mark.parametrize("positional", [False, True])
def test_scale_free_backend_grows_the_original_initial_graph(owner, positional):
    module = nx if owner == "networkx" else fnx
    actual = module.MultiDiGraph(name="seed-network")
    expected = nx.MultiDiGraph(name="seed-network")
    for graph in (actual, expected):
        graph.add_nodes_from((node, {"label": node}) for node in (2, 5, 9))
        graph.add_edges_from([(2, 5, {"weight": 3}), (5, 9), (9, 2)])

    reference = nx.scale_free_graph(12, seed=7, initial_graph=expected, backend="networkx")
    if positional:
        result = nx.scale_free_graph(
            12, 0.41, 0.54, 0.05, 0.2, 0, 7, actual, backend="franken_networkx"
        )
    else:
        result = nx.scale_free_graph(12, seed=7, initial_graph=actual, backend="franken_networkx")
    assert reference is expected
    assert result is actual
    assert _backend_random_graph_state(actual) == _backend_random_graph_state(expected)


@pytest.mark.parametrize("probability", [0, 0.4, 1])
@pytest.mark.parametrize("dispatch", ["direct", "backend"])
def test_dual_ba_backend_preserves_initial_graph_and_target_contracts(probability, dispatch):
    initial = nx.Graph(name="initial")
    initial.add_edges_from([(0, 2), (2, 1), (1, 0)])
    payload = {"nested": []}
    initial.nodes[0]["payload"] = payload
    target = nx.Graph(name="unused")
    target.add_edge("old", "edge")
    before = _backend_random_graph_state(target)
    initial_before = _backend_random_graph_state(initial)
    expected_target = nx.Graph(name="unused")
    expected_target.add_edge("old", "edge")
    expected = nx.dual_barabasi_albert_graph(
        12, 1, 2, probability, seed=11, initial_graph=initial,
        create_using=expected_target, backend="networkx",
    )
    kwargs = {"backend": "franken_networkx"} if dispatch == "backend" else {}
    function = nx.dual_barabasi_albert_graph if dispatch == "backend" else fnx.dual_barabasi_albert_graph
    actual = function(
        12, 1, 2, probability, seed=11, initial_graph=initial, create_using=target, **kwargs
    )
    assert actual is not initial
    assert (actual is target) == (expected is expected_target)
    assert _backend_random_graph_state(initial) == initial_before
    if 0 < probability < 1:
        assert actual.nodes[0]["payload"] is payload
        assert _backend_random_graph_state(target) == before
    assert _backend_random_graph_state(target) == _backend_random_graph_state(expected_target)
    assert _backend_random_graph_state(actual) == _backend_random_graph_state(expected)


@pytest.mark.parametrize(
    "name,args,kwargs",
    [
        ("gnm_random_graph", (-1, 2), {}),
        ("fast_gnp_random_graph", (8, float("nan")), {}),
        ("random_regular_graph", (3, 5), {}),
        ("connected_watts_strogatz_graph", (8, 2, 0.1), {"tries": 0}),
        ("configuration_model", ([1, 2],), {}),
        ("directed_configuration_model", ([1], [2]), {}),
        ("powerlaw_cluster_graph", (8, 0, 0.2), {}),
        ("scale_free_graph", (8,), {"alpha": -1}),
        ("stochastic_block_model", ([2, 2], [[0.5, 0.1], [0.3, 0.5]]), {}),
        ("stochastic_block_model", ([2, 2], [[0.5, 0.1]]), {}),
        ("stochastic_block_model", ([2, 2], [[0.5], [0.1]]), {}),
        ("stochastic_block_model", ([2, 2], [[0.5, 2], [2, 0.5]]), {}),
        ("stochastic_block_model", ([2, 2], [[0.5, 0.1], [0.1, 0.5]]), {"nodelist": [0]}),
        ("stochastic_block_model", ([2, 2], [[0.5, 0.1], [0.1, 0.5]]), {"nodelist": [0, 1, 2, 2]}),
        ("random_partition_graph", ([3, 2], 1.5, 0.2), {}),
        ("planted_partition_graph", (2, 3, 0.2, -1), {}),
        ("gaussian_random_partition_graph", (8, 9, 2, 0.5, 0.1), {}),
    ],
)
def test_random_generator_backend_preserves_validation_errors(name, args, kwargs):
    def outcome(backend):
        with pytest.raises(Exception) as error:
            getattr(nx, name)(*args, seed=11, backend=backend, **kwargs)
        return type(error.value), str(error.value)

    assert outcome("franken_networkx") == outcome("networkx")


def test_random_generator_backend_does_not_reclassify_rng_callback_errors():
    import random

    error = nx.NetworkXNotImplemented("random source rejected the draw")
    calls = []

    class RejectingRandom(random.Random):
        def randrange(self, *args, **kwargs):
            calls.append(args)
            raise error

    # This is a user RNG failure, not a request to retry another backend.
    with pytest.raises(nx.NetworkXNotImplemented) as raised:
        nx.dense_gnm_random_graph(
            8, 6, seed=RejectingRandom(11), create_using=nx.Graph(), backend="franken_networkx"
        )
    assert raised.value is error
    assert len(calls) == 1


# These owned constructors are also a public graph-creation backend. Exercise
# NetworkX's real dispatcher, including its seed decorators and generator
# priority, rather than calling the backend object directly.
_GENERATOR_BACKEND_CASES = {
    "gnm_random_graph": ((14, 25), {}),
    "dense_gnm_random_graph": ((12, 30), {}),
    "fast_gnp_random_graph": ((14, 0.25), {}),
    "newman_watts_strogatz_graph": ((14, 4, 0.4), {}),
    "connected_watts_strogatz_graph": ((14, 4, 0.4), {}),
    "random_regular_graph": ((3, 12), {}),
    "powerlaw_cluster_graph": ((14, 2, 0.4), {}),
    "dual_barabasi_albert_graph": ((16, 1, 3, 0.35), {}),
    "extended_barabasi_albert_graph": ((16, 2, 0.2, 0.2), {}),
    "scale_free_graph": ((16,), {}),
    "configuration_model": (([2, 2, 2, 2, 0],), {}),
    "directed_configuration_model": (([1, 2, 1, 0], [2, 1, 0, 1]), {}),
    "havel_hakimi_graph": (([3, 2, 2, 1, 0],), {}),
    "directed_havel_hakimi_graph": (([1, 2, 1, 0], [2, 1, 0, 1]), {}),
    "degree_sequence_tree": (([3, 2, 1, 1, 1],), {}),
    "expected_degree_graph": (([2.5, 2, 1.5, 1, 0.25],), {}),
    "joint_degree_graph": (({1: {2: 2}, 2: {1: 2, 2: 2}},), {}),
    "directed_joint_degree_graph": (([1, 1, 1, 1], [1, 1, 1, 1], {1: {1: 4}}), {}),
    "stochastic_block_model": (([4, 5], [[0.6, 0.15], [0.15, 0.5]]), {}),
    "planted_partition_graph": ((2, 4, 0.6, 0.15), {}),
    "random_partition_graph": (([3, 5], 0.6, 0.15), {}),
    "gaussian_random_partition_graph": ((18, 4, 2, 0.6, 0.15), {}),
}
_UNSEEDED_BACKEND_GENERATORS = {
    "havel_hakimi_graph", "directed_havel_hakimi_graph", "degree_sequence_tree",
}


def _generator_backend_snapshot(graph):
    edges = (
        list(graph.edges(keys=True, data=True))
        if graph.is_multigraph() else list(graph.edges(data=True))
    )
    return (
        graph.is_directed(), graph.is_multigraph(), list(graph.nodes(data=True)),
        edges, [(node, list(graph.adj[node])) for node in graph], dict(graph.graph),
    )


def _generator_backend_call(name, args, kwargs, dispatch):
    if dispatch == "automatic":
        with nx.config.backend_priority(generators=["franken_networkx"]):
            return getattr(nx, name)(*args, **kwargs)
    return getattr(nx, name)(*args, backend=dispatch, **kwargs)


def _generator_backend_seeded_outcome(name, kind, dispatch):
    import random

    import numpy as np

    random.seed(1729)
    np.random.seed(1729)
    args, options = _GENERATOR_BACKEND_CASES[name]
    kwargs = dict(options)
    seed = None
    if name not in _UNSEEDED_BACKEND_GENERATORS:
        seed = _seeded(kind)
        kwargs["seed"] = seed
    graph = _generator_backend_call(name, args, kwargs, dispatch)
    if dispatch != "networkx":
        assert isinstance(graph, (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph))
    if isinstance(seed, random.Random):
        state = seed.getstate()
    elif isinstance(seed, np.random.RandomState):
        state = repr(seed.get_state(legacy=False))
    elif isinstance(seed, np.random.Generator):
        state = repr(seed.bit_generator.state)
    else:
        state = None
    return (
        _generator_backend_snapshot(graph), state,
        random.getstate(), repr(np.random.get_state(legacy=False)),
    )


@pytest.mark.parametrize("dispatch", ["franken_networkx", "automatic"])
@pytest.mark.parametrize(
    "name,kind",
    [
        pytest.param(name, kind, id=f"{name}-{kind}")
        for name in _GENERATOR_BACKEND_CASES
        for kind in (
            ["unseeded"] if name in _UNSEEDED_BACKEND_GENERATORS else
            ["int", "random.Random", "RandomState", "Generator", "global None"]
        )
    ],
)
def test_generator_backend_preserves_order_metadata_and_rng_state(name, kind, dispatch):
    expected = _generator_backend_seeded_outcome(name, kind, "networkx")
    actual = _generator_backend_seeded_outcome(name, kind, dispatch)
    assert actual == expected


_GENERATOR_CREATE_USING = {
    name: (
        "MultiGraph" if name == "configuration_model" else
        "MultiDiGraph" if name == "directed_configuration_model" else
        "DiGraph" if name == "directed_havel_hakimi_graph" else "Graph"
    )
    for name in (
        "gnm_random_graph", "dense_gnm_random_graph", "fast_gnp_random_graph",
        "newman_watts_strogatz_graph", "connected_watts_strogatz_graph",
        "random_regular_graph", "powerlaw_cluster_graph", "dual_barabasi_albert_graph",
        "extended_barabasi_albert_graph", "configuration_model",
        "directed_configuration_model", "havel_hakimi_graph",
        "directed_havel_hakimi_graph", "degree_sequence_tree",
    )
}


@pytest.mark.parametrize("name", _GENERATOR_CREATE_USING)
@pytest.mark.parametrize("owner", ["networkx", "franken_networkx"])
@pytest.mark.parametrize("factory", [False, True], ids=["instance", "class"])
def test_generator_backend_honors_create_using_identity_and_kind(name, owner, factory):
    graph_kind = _GENERATOR_CREATE_USING[name]
    outcomes = []
    for module, backend in ((nx, "networkx"), (nx if owner == "networkx" else fnx, "franken_networkx")):
        cls = getattr(module, graph_kind)
        target = cls if factory else cls(name="discarded", old=True)
        if not factory:
            target.add_edge("old", "edge", discarded=True)
        args, options = _GENERATOR_BACKEND_CASES[name]
        kwargs = {**options, "create_using": target}
        seed = None
        if name not in _UNSEEDED_BACKEND_GENERATORS:
            seed = kwargs["seed"] = _seeded("random.Random")
        result = getattr(nx, name)(*args, backend=backend, **kwargs)
        assert isinstance(result, cls)
        if not factory:
            assert result is target
        assert "old" not in result
        outcomes.append((
            _generator_backend_snapshot(result), None if seed is None else seed.getstate(),
        ))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("owner", ["networkx", "franken_networkx"])
@pytest.mark.parametrize("dispatch", ["franken_networkx", "automatic"])
def test_generator_backend_scale_free_grows_the_supplied_initial_graph(owner, dispatch):
    outcomes = []
    for module, backend in ((nx, "networkx"), (nx if owner == "networkx" else fnx, "franken_networkx")):
        initial = module.MultiDiGraph(name="retained", payload={"source": "caller"})
        initial.add_node("root", color="blue")
        initial.add_edge("root", 4, key="existing", weight=7)
        initial.add_edge(4, "root", key="return", weight=3)
        seed = _seeded("random.Random")
        result = _generator_backend_call(
            "scale_free_graph", (12,),
            {"initial_graph": initial, "seed": seed},
            "networkx" if backend == "networkx" else dispatch,
        )
        assert result is initial
        assert result.nodes["root"]["color"] == "blue"
        assert result["root"][4]["existing"]["weight"] == 7
        outcomes.append((_generator_backend_snapshot(result), seed.getstate()))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("kind", ["Graph", "DiGraph", "MultiGraph"])
@pytest.mark.parametrize("dispatch", ["franken_networkx", "automatic"])
def test_generator_backend_scale_free_rejects_incompatible_initial_graph(kind, dispatch):
    initial = getattr(fnx, kind)()
    initial.add_edge("source", "target", weight=7)
    before = _generator_backend_snapshot(initial)
    with pytest.raises(nx.NetworkXError) as expected:
        nx.scale_free_graph(12, initial_graph=getattr(nx, kind)(), seed=11, backend="networkx")
    with pytest.raises(nx.NetworkXError) as actual:
        _generator_backend_call(
            "scale_free_graph", (12,), {"initial_graph": initial, "seed": 11}, dispatch,
        )
    assert actual.value.args == expected.value.args
    assert _generator_backend_snapshot(initial) == before


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("selfloops", [False, True])
@pytest.mark.parametrize("sparse", [False, True])
def test_generator_backend_block_model_preserves_labels_and_partitions(directed, selfloops, sparse):
    labels = ["west", ("west", 1), "east", ("east", 1), "isolate"]
    kwargs = dict(
        nodelist=labels, directed=directed, selfloops=selfloops, sparse=sparse,
    )
    args = ([2, 2, 1], [[0.8, 0.3, 0], [0.3, 0.7, 0], [0, 0, 0]])
    expected = nx.stochastic_block_model(*args, seed=11, backend="networkx", **kwargs)
    actual = nx.stochastic_block_model(*args, seed=11, backend="franken_networkx", **kwargs)
    assert _generator_backend_snapshot(actual) == _generator_backend_snapshot(expected)
    assert list(actual) == list(expected)
    assert actual.graph["partition"] == [set(labels[:2]), set(labels[2:4]), {"isolate"}]


@pytest.mark.parametrize("name", [
    "configuration_model", "havel_hakimi_graph", "degree_sequence_tree", "expected_degree_graph",
])
def test_generator_backend_preserves_one_shot_degree_input_consumption(name):
    outcomes = []
    for backend in ("networkx", "franken_networkx"):
        consumed = []

        def sequence():
            for degree in [3, 2, 1, 1, 1]:
                consumed.append(degree)
                yield degree

        kwargs = {} if name in _UNSEEDED_BACKEND_GENERATORS else {"seed": 11}
        try:
            graph = getattr(nx, name)(sequence(), backend=backend, **kwargs)
            outcome = _generator_backend_snapshot(graph)
        except Exception as exc:  # noqa: BLE001 - the iterable's failure is part of the contract
            outcome = (type(exc).__name__, exc.args)
        outcomes.append((outcome, consumed))
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("name", _GENERATOR_CREATE_USING)
@pytest.mark.parametrize("kind", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_generator_backend_create_using_restrictions_match_networkx(name, kind):
    outcomes = []
    for module, backend in ((nx, "networkx"), (fnx, "franken_networkx")):
        args, options = _GENERATOR_BACKEND_CASES[name]
        kwargs = {**options, "create_using": getattr(module, kind)}
        if name not in _UNSEEDED_BACKEND_GENERATORS:
            kwargs["seed"] = 11
        try:
            result = getattr(nx, name)(*args, backend=backend, **kwargs)
            outcome = _generator_backend_snapshot(result)
        except Exception as exc:  # noqa: BLE001 - graph-kind restrictions are the contract
            outcome = (type(exc).__name__, exc.args)
        outcomes.append(outcome)
    assert outcomes[1] == outcomes[0]


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("name", ["configuration_model", "gnm_random_graph", "havel_hakimi_graph"])
def test_generator_backend_keeps_factory_errors_without_retry(name, fallback):
    failure = nx.NetworkXNotImplemented("application graph construction failed")
    calls = []

    class RejectingGraph(nx.Graph):
        def clear(self):
            calls.append("clear")
            raise failure

    target = RejectingGraph()
    args, options = _GENERATOR_BACKEND_CASES[name]
    kwargs = {**options, "create_using": target}
    if name not in _UNSEEDED_BACKEND_GENERATORS:
        kwargs["seed"] = 11
    with nx.config(fallback_to_nx=fallback):
        with pytest.raises(nx.NetworkXNotImplemented) as actual:
            getattr(nx, name)(*args, backend="franken_networkx", **kwargs)
    assert actual.value is failure
    assert calls == ["clear"]


@pytest.mark.parametrize("name", ["random_regular_graph", "stochastic_block_model", "scale_free_graph"])
def test_generator_backend_keeps_rng_callback_errors_without_retry(name):
    import random

    failure = nx.NetworkXNotImplemented("application random stream failed")
    calls = []

    class RejectingRandom(random.Random):
        def random(self):
            calls.append("draw")
            raise failure

        def getrandbits(self, count):
            calls.append("draw")
            raise failure

    args, options = _GENERATOR_BACKEND_CASES[name]
    with nx.config(fallback_to_nx=True):
        with pytest.raises(nx.NetworkXNotImplemented) as actual:
            getattr(nx, name)(
                *args, seed=RejectingRandom(11), backend="franken_networkx", **options
            )
    assert actual.value is failure
    assert calls == ["draw"]
