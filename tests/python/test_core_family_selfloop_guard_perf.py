"""Parity of computed and caller-supplied core-number mappings."""

from __future__ import annotations

import random

import pytest

import franken_networkx as fnx

try:
    import networkx as nx
    HAS_NX = True
except ImportError:
    HAS_NX = False

needs_nx = pytest.mark.skipif(not HAS_NX, reason="networkx not installed")

FNS = ["k_core", "k_shell", "k_crust", "k_corona"]


def _fbuild(g):
    f = fnx.Graph()
    for n in g.nodes():
        f.add_node(n)
    for u, v in g.edges():
        f.add_edge(u, v)
    return f


@needs_nx
@pytest.mark.parametrize("name", FNS)
@pytest.mark.parametrize("seed", list(range(25)))
def test_structural_parity_with_nx(name, seed):
    rng = random.Random(seed * 7 + 3)
    n = rng.randint(0, 30)
    g = nx.gnm_random_graph(n, rng.randint(0, n * 2), seed=seed) if n else nx.Graph()
    f = _fbuild(g)
    nfn, ffn = getattr(nx, name), getattr(fnx, name)
    if name == "k_corona":
        k = rng.randint(0, 4)
        nargs, fargs = (g, k), (f, k)
    else:
        nargs, fargs = (g,), (f,)
    try:
        expected = set(nfn(*nargs))
        err = None
    except Exception as e:  # e.g. empty graph -> ValueError from max()
        expected, err = None, type(e).__name__
    if err is None:
        assert set(ffn(*fargs)) == expected
    else:
        with pytest.raises(Exception) as ei:
            ffn(*fargs)
        assert type(ei.value).__name__ == err


@needs_nx
@pytest.mark.parametrize("name", FNS)
@pytest.mark.parametrize("kind", ["Graph", "DiGraph"])
@pytest.mark.parametrize("backend", [False, True], ids=["direct", "backend"])
def test_selfloop_checked_only_when_computing_core_numbers(name, kind, backend):
    edges = [(0, 0), (0, 1), (1, 2), (2, 0)]
    reference = getattr(nx, kind)(edges)
    source = getattr(nx if backend else fnx, kind)(edges)
    fn = getattr(nx if backend else fnx, name)
    options = {"backend": "franken_networkx"} if backend else {}

    with pytest.raises(nx.NetworkXNotImplemented, match="self loops"):
        fn(source, k=1, **options)

    for k in (None, 0, 1, 2):
        scores = {0: 2, 1: 2, 2: 1}
        actual = fn(source, k=k, core_number=scores, **options)
        expected = getattr(nx, name)(reference, k=k, core_number=scores)
        assert list(actual) == list(expected)
        assert list(actual.edges) == list(expected.edges)


@needs_nx
@pytest.mark.parametrize("name", FNS)
def test_supplied_core_mapping_reads_node_scores(name):
    # Dynamic mappings may compute scores at lookup rather than storing them.
    class Scores(dict):
        def __getitem__(self, key):
            return super().__getitem__(key) + 1

    scores = Scores.fromkeys(range(4), 0)
    expected = getattr(nx, name)(nx.path_graph(4), k=1, core_number=scores)
    actual = getattr(fnx, name)(fnx.path_graph(4), k=1, core_number=scores)
    assert list(actual) == list(expected)
    assert list(actual.edges) == list(expected.edges)


@needs_nx
def test_corona_reads_each_candidate_neighbor_from_supplied_scores():
    scores = {0: 1}
    for module in (nx, fnx):
        with pytest.raises(KeyError) as error:
            module.k_corona(module.path_graph(3), k=1, core_number=scores)
        assert error.value.args == (1,)


@needs_nx
@pytest.mark.parametrize("name", ["k_core", "k_shell", "k_crust", "k_corona"])
def test_supplied_core_number_no_selfloop_matches_computed(name):
    # When a (correct) core_number is supplied for a loop-free graph the result
    # must equal the computed-core_number result.
    g = nx.gnm_random_graph(40, 120, seed=4)
    f = _fbuild(g)
    cn = fnx.core_number(f)
    ffn = getattr(fnx, name)
    if name == "k_corona":
        assert set(ffn(f, 2, core_number=cn)) == set(ffn(f, 2))
    else:
        assert set(ffn(f, core_number=cn)) == set(ffn(f))
