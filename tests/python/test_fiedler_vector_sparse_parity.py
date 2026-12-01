"""Fiedler eigenvector residuals, sparse storage, and native-route parity."""

import random

import numpy as np
import networkx as nx
import pytest

import franken_networkx as fnx


def _cp(Gx):
    Gf = fnx.Graph()
    Gf.add_nodes_from(Gx.nodes())
    Gf.add_edges_from(Gx.edges(data=True))
    return Gf


def _is_fiedler(Gf, v):
    # v must be an eigenvector of the Laplacian for the algebraic connectivity.
    L = fnx.laplacian_matrix(Gf).toarray()
    v = np.asarray(v, dtype=float)
    lam = fnx.algebraic_connectivity(Gf)
    return np.linalg.norm(L @ v - lam * v) < 1e-5 * max(1.0, np.linalg.norm(v))


def _canon(v):
    v = np.asarray(v, dtype=float)
    j = int(np.argmax(np.abs(v)))
    return v if v[j] >= 0 else -v


def test_returns_valid_fiedler_vector():
    for name, Gx in [
        ("watts400", nx.connected_watts_strogatz_graph(400, 6, 0.3, seed=1)),
        ("path100", nx.path_graph(100)),
        ("grid", nx.convert_node_labels_to_integers(nx.grid_2d_graph(15, 15))),
        ("complete40", nx.complete_graph(40)),
        ("cycle100", nx.cycle_graph(100)),
        ("tiny5", nx.path_graph(5)),
    ]:
        Gf = _cp(Gx)
        assert _is_fiedler(Gf, fnx.fiedler_vector(Gf)), name


def test_nondegenerate_matches_nx_up_to_sign():
    for seed in (1, 2, 3):
        Gx = nx.connected_watts_strogatz_graph(200, 6, 0.3, seed=seed)
        Gf = _cp(Gx)
        assert np.allclose(
            _canon(nx.fiedler_vector(Gx)), _canon(fnx.fiedler_vector(Gf)), atol=1e-5
        ), seed


def test_dense_unweighted_native_path_matches_nx_without_dense_eigh(monkeypatch):
    Gx = nx.gnp_random_graph(90, 0.2, seed=42)
    assert nx.is_connected(Gx)
    Gf = _cp(Gx)
    n = nx.fiedler_vector(Gx)

    def fail_dense_eigh(*_args, **_kwargs):
        raise AssertionError("dense eigh fallback should not run")

    monkeypatch.setattr(np.linalg, "eigh", fail_dense_eigh)
    f = fnx.fiedler_vector(Gf)

    assert np.allclose(_canon(n), _canon(f), atol=1e-5)
    assert _is_fiedler(Gf, f)


def test_dense_native_path_falls_back_for_degenerate_lambda2(monkeypatch):
    Gx = nx.complete_bipartite_graph(20, 20)
    Gf = _cp(Gx)
    original_eigh = np.linalg.eigh
    calls = 0

    def counting_eigh(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_eigh(*args, **kwargs)

    monkeypatch.setattr(np.linalg, "eigh", counting_eigh)
    f = fnx.fiedler_vector(Gf)

    assert calls == 1
    assert np.asarray(f, dtype=float).shape == (40,)


def test_dense_native_path_preserves_spectral_bisection_order(monkeypatch):
    Gx = nx.gnp_random_graph(90, 0.2, seed=1)
    assert nx.is_connected(Gx)
    Gf = _cp(Gx)

    def fail_native(*_args, **_kwargs):
        raise AssertionError("spectral_bisection should keep dense sign convention")

    monkeypatch.setattr(fnx._fnx, "fiedler_vector_unweighted_lanczos_rust", fail_native)
    assert fnx.spectral_bisection(Gf) == nx.spectral_bisection(Gx)


def test_dense_native_path_skips_weighted_and_normalized(monkeypatch):
    Gx = nx.gnp_random_graph(90, 0.2, seed=7)
    assert nx.is_connected(Gx)
    for u, v in Gx.edges():
        Gx[u][v]["weight"] = 1.0
    Gf = _cp(Gx)

    def fail_native(*_args, **_kwargs):
        raise AssertionError("native unweighted shortcut should not run")

    monkeypatch.setattr(fnx._fnx, "fiedler_vector_unweighted_lanczos_rust", fail_native)

    weighted = fnx.fiedler_vector(Gf, weight="weight")
    normalized = fnx.fiedler_vector(Gf, normalized=True)

    assert np.all(np.isfinite(weighted))
    assert np.all(np.isfinite(normalized))
    assert weighted.shape == normalized.shape == (90,)


def test_dense_native_path_skips_multigraph(monkeypatch):
    Gx = nx.gnp_random_graph(90, 0.2, seed=8)
    assert nx.is_connected(Gx)
    Gf = fnx.MultiGraph()
    Gf.add_nodes_from(Gx.nodes())
    Gf.add_edges_from(Gx.edges())

    def fail_native(*_args, **_kwargs):
        raise AssertionError("native simple-graph shortcut should not run")

    monkeypatch.setattr(fnx._fnx, "fiedler_vector_unweighted_lanczos_rust", fail_native)
    v = fnx.fiedler_vector(Gf)

    assert np.all(np.isfinite(v))
    assert np.asarray(v, dtype=float).shape == (90,)


def test_dense_native_path_falls_back_for_self_loops(monkeypatch):
    Gx = nx.gnp_random_graph(90, 0.2, seed=9)
    assert nx.is_connected(Gx)
    Gx.add_edge(0, 0)
    Gf = _cp(Gx)
    original_eigh = np.linalg.eigh
    calls = 0

    def counting_eigh(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_eigh(*args, **kwargs)

    monkeypatch.setattr(np.linalg, "eigh", counting_eigh)
    v = fnx.fiedler_vector(Gf)

    assert calls == 1
    assert np.all(np.isfinite(v))
    assert np.asarray(v, dtype=float).shape == (90,)


def test_weighted_valid():
    Gx = nx.connected_watts_strogatz_graph(150, 6, 0.3, seed=7)
    rnd = random.Random(7)
    for u, v in Gx.edges():
        Gx[u][v]["weight"] = rnd.randint(1, 5)
    Gf = _cp(Gx)
    assert _is_fiedler(Gf, fnx.fiedler_vector(Gf))


def test_normalized_valid():
    Gx = nx.connected_watts_strogatz_graph(120, 6, 0.3, seed=2)
    Gf = _cp(Gx)
    v = np.asarray(fnx.fiedler_vector(Gf, normalized=True), dtype=float)
    assert np.all(np.isfinite(v)) and v.shape[0] == 120


def test_directed_raises():
    Gf = fnx.DiGraph([(0, 1), (1, 2), (2, 0)])
    try:
        fnx.fiedler_vector(Gf)
    except fnx.NetworkXNotImplemented:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected NetworkXNotImplemented for directed input")


def test_disconnected_raises():
    Gf = fnx.Graph([(0, 1), (2, 3)])
    try:
        fnx.fiedler_vector(Gf)
    except fnx.NetworkXError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected NetworkXError for disconnected input")


# br-r37-c1-atjs9: networkx's tracemin methods return the Fiedler vector with its
# FIRST component negative (when that component is ~0 the sign is its random
# start's - those rows are skipped); the dense / Lanczos / ARPACK solvers return
# either sign, so ~46% of fnx's vectors came out flipped, and spectral_bisection
# (negative side first in networkx) listed its sets in the other order.
def _sign_case(seed):
    r = random.Random(seed)
    n = r.randint(6, 26)
    Gx = nx.gnp_random_graph(n, r.choice((0.2, 0.35)), seed=seed)
    if r.random() < 0.5:
        for u, v in Gx.edges():
            Gx[u][v]["weight"] = r.uniform(0.5, 3.0)
    return Gx


@pytest.mark.parametrize(
    "method, normalized",
    # networkx's tracemin_pcg can take minutes to converge on a normalized
    # unweighted Laplacian; the normalized rows use tracemin_lu.
    [("tracemin_pcg", False), ("tracemin_lu", False), ("tracemin_lu", True)],
)
@pytest.mark.parametrize("seed", range(30))
def test_fiedler_vector_sign_and_bisection_order_match_networkx(seed, method, normalized):
    Gx = _sign_case(seed)
    if not nx.is_connected(Gx):
        pytest.skip("disconnected draw")
    expected = nx.fiedler_vector(Gx, normalized=normalized, method=method, seed=1)
    if abs(expected[0]) < 1e-6:
        pytest.skip("networkx's first component is ~0: its sign is its random start's")
    got = fnx.fiedler_vector(_cp(Gx), normalized=normalized, method=method)
    assert np.allclose(got, expected, atol=1e-5)
    assert fnx.spectral_bisection(_cp(Gx), normalized=normalized, method=method) == nx.spectral_bisection(
        Gx, normalized=normalized, method=method, seed=1
    )


def test_fiedler_vector_of_two_nodes_is_networkx_array():
    for build in (nx.path_graph, lambda n: nx.MultiGraph([(0, 1), (0, 1)])):
        got = fnx.fiedler_vector(_cp(build(2)) if build is nx.path_graph else fnx.MultiGraph([(0, 1), (0, 1)]))
        assert got.tolist() == nx.fiedler_vector(build(2)).tolist() == [1.0, -1.0]


@pytest.mark.parametrize("family", ["path", "cycle"])
@pytest.mark.parametrize("scale", [1e-160, 1.0, 1e160])
def test_singular_sparse_laplacian_stays_sparse(monkeypatch, family, scale):
    from scipy import sparse

    n = 256
    graph = fnx.Graph()
    graph.add_weighted_edges_from((i, i + 1, scale) for i in range(n - 1))
    if family == "cycle":
        graph.add_edge(n - 1, 0, weight=scale)
    # Path and cycle spectra are known analytically. A cycle also exercises
    # the repeated second eigenvalue, for which any unit eigenvector is valid.
    angle = np.pi / (2 * n) if family == "path" else np.pi / n
    expected = 4 * np.sin(angle) ** 2

    def forbid_dense(*args, **kwargs):
        pytest.fail("a sparse Laplacian was materialized as a dense matrix")

    monkeypatch.setattr(sparse.csr_array, "toarray", forbid_dense)
    monkeypatch.setattr(sparse.csc_array, "toarray", forbid_dense)
    value = fnx.algebraic_connectivity(graph)
    vector = fnx.fiedler_vector(graph)
    unit_laplacian = fnx.laplacian_matrix(graph, weight=None)
    assert value / scale == pytest.approx(expected, rel=1e-8)
    assert np.linalg.norm(vector) == pytest.approx(1.0)
    assert abs(vector.sum()) < 1e-7
    assert np.linalg.norm(unit_laplacian @ vector - expected * vector) < 1e-8
