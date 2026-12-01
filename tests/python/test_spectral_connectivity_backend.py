"""Public dispatch and solver contracts for spectral connectivity."""
import networkx as nx
import numpy as np
import pytest

import franken_networkx as fnx


@pytest.mark.parametrize("name", ["algebraic_connectivity", "fiedler_vector", "spectral_bisection", "spectral_ordering"])
@pytest.mark.parametrize("warm", [False, True])
def test_spectral_backend_reads_current_multigraph_view(name, warm, monkeypatch):
    graph = nx.MultiGraph()
    graph.add_weighted_edges_from([(0, 1, -1), (0, 1, 2), (1, 2, 3), (2, 3, 4), (3, 0, 5)])
    hidden = set()
    view = nx.subgraph_view(graph, filter_node=lambda node: node not in hidden)
    if warm:
        monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
        nx.relabel_nodes(view, {}, backend="franken_networkx")
        assert view.__networkx_cache__["backends"]["franken_networkx"]
    hidden.add(1)
    graph[2][3][0]["weight"] = -7
    algorithm = getattr(nx, name)
    kwargs = dict(seed=23, normalized=True, method="tracemin_lu")
    actual = algorithm(view, backend="franken_networkx", **kwargs)
    expected = algorithm(view, backend="networkx", **kwargs)
    if name in ("fiedler_vector", "algebraic_connectivity"):
        np.testing.assert_allclose(actual, expected, atol=1e-8)
    else:
        assert actual == expected


@pytest.mark.parametrize("name", ["algebraic_connectivity", "fiedler_vector", "spectral_bisection"])
@pytest.mark.parametrize("method", ["tracemin_pcg", "tracemin_lu"])
def test_seeded_spectral_queries_share_reference_trial_space(name, method):
    # The cycle's second eigenvalue is repeated. A different starting vector
    # can yield a mathematically valid but different vector and partition.
    graph = nx.cycle_graph(10)
    left = np.random.RandomState(142)
    right = np.random.RandomState(142)
    expected = getattr(nx, name)(graph, method=method, tol=1e-7, seed=left, backend="networkx")
    actual = getattr(fnx, name)(graph, method=method, tol=1e-7, seed=right)
    if name == "spectral_bisection":
        assert actual == expected
    else:
        np.testing.assert_allclose(actual, expected, atol=1e-6)
    assert left.uniform() == right.uniform()


@pytest.mark.parametrize("name", ["algebraic_connectivity", "fiedler_vector", "spectral_bisection"])
def test_spectral_backend_preserves_directed_graph_error(name):
    with pytest.raises(nx.NetworkXNotImplemented, match="directed"):
        getattr(nx, name)(nx.DiGraph([(0, 1)]), backend="franken_networkx")


@pytest.mark.parametrize("method", ["lanczos", "lobpcg"])
def test_spectral_backend_iterative_methods_on_path(method):
    n = 32
    graph = nx.path_graph(n)
    # An eigenvector may have either sign. Check its defining equation.
    vector = nx.fiedler_vector(graph, method=method, backend="franken_networkx")
    value = 4 * np.sin(np.pi / (2 * n)) ** 2
    assert abs(nx.algebraic_connectivity(graph, method=method, backend="franken_networkx") - value) < 1e-6
    assert np.linalg.norm(nx.laplacian_matrix(graph) @ vector - value * vector) < 1e-5


@pytest.mark.parametrize("normalized", [False, True])
def test_sparse_factorization_failure_uses_known_null_mode(monkeypatch, normalized):
    from scipy.sparse import linalg

    graph = fnx.path_graph(70)
    graph[0][1]["weight"] = 8.0
    matrix = (fnx.normalized_laplacian_matrix if normalized else fnx.laplacian_matrix)(graph)
    expected = np.linalg.eigvalsh(matrix.toarray())[1]
    eigsh = linalg.eigsh

    def disable_factorization(*args, **kwargs):
        if "sigma" in kwargs:
            raise RuntimeError("factorization unavailable")
        return eigsh(*args, **kwargs)

    monkeypatch.setattr(linalg, "eigsh", disable_factorization)
    assert fnx.algebraic_connectivity(graph, normalized=normalized) == pytest.approx(expected)
    vector = fnx.fiedler_vector(graph, normalized=normalized)
    assert np.linalg.norm(matrix @ vector - expected * vector) < 1e-8
