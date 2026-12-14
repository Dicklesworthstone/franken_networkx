"""Differential + golden parity for semi-supervised node classification.

Covers ``harmonic_function`` and ``local_and_global_consistency`` from
``networkx.algorithms.node_classification``. Neither had a dedicated test
file. Both propagate a handful of seed labels across the graph and return
a predicted label per node (in node order).

Locks fnx to upstream networkx across random connected labeled graphs, a
custom ``label_name``, a two-cluster golden, and the no-label
``NetworkXError`` contract.

br-r37-c1-9gol0
"""

from __future__ import annotations

import importlib.util
import inspect
import random
import sys
from functools import lru_cache, wraps
from pathlib import Path

import franken_networkx as fnx
import networkx as nx
import pytest
from franken_networkx.algorithms import node_classification as fnx_nc
from networkx.algorithms import node_classification as nx_nc


@lru_cache(maxsize=1)
def _legacy_networkx():
    module_name = "franken_networkx_legacy_node_classification_oracle"
    legacy_init = (
        Path(__file__).resolve().parents[2]
        / "legacy_networkx_code"
        / "networkx"
        / "networkx"
        / "__init__.py"
    )
    spec = importlib.util.spec_from_file_location(module_name, legacy_init)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _labeled_pair(seed, p=0.4):
    rng = random.Random(seed)
    n = rng.randint(6, 12)
    p_cur = p
    for _ in range(60):
        fg = fnx.Graph()
        ng = nx.Graph()
        fg.add_nodes_from(range(n))
        ng.add_nodes_from(range(n))
        for u in range(n):
            for v in range(u + 1, n):
                if rng.random() < p_cur:
                    fg.add_edge(u, v)
                    ng.add_edge(u, v)
        if nx.is_connected(ng):
            # seed two labels at the extreme nodes.
            for node, label in [(0, "A"), (n - 1, "B")]:
                fg.nodes[node]["label"] = label
                ng.nodes[node]["label"] = label
            return fg, ng, n
        p_cur = min(0.9, p_cur + 0.05)
    return None


@pytest.mark.parametrize("fn", ["harmonic_function", "local_and_global_consistency"])
@pytest.mark.parametrize("seed", range(40))
def test_node_classification_matches_networkx(fn, seed):
    pair = _labeled_pair(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, _ = pair
    assert getattr(fnx_nc, fn)(fg) == getattr(nx_nc, fn)(ng)


@pytest.mark.parametrize("seed", range(20))
def test_harmonic_function_custom_label_name_matches_networkx(seed):
    pair = _labeled_pair(seed)
    if pair is None:
        pytest.skip("no connected graph")
    fg, ng, n = pair
    # Re-key the seed labels under a custom attribute name.
    for g in (fg, ng):
        for node in (0, n - 1):
            g.nodes[node]["community"] = g.nodes[node].pop("label")
    assert fnx_nc.harmonic_function(fg, label_name="community") == (
        nx_nc.harmonic_function(ng, label_name="community")
    )


def test_two_cluster_golden():
    # Two triangles joined by a bridge; seed one label in each triangle.
    edges = [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (2, 3)]
    fg = fnx.Graph(edges)
    fg.nodes[0]["label"] = "X"
    fg.nodes[5]["label"] = "Y"
    result = fnx_nc.harmonic_function(fg)
    assert result == ["X", "X", "X", "Y", "Y", "Y"]
    ng = nx.Graph(edges)
    ng.nodes[0]["label"] = "X"
    ng.nodes[5]["label"] = "Y"
    assert result == nx_nc.harmonic_function(ng)


@pytest.mark.parametrize("fn", ["harmonic_function", "local_and_global_consistency"])
def test_no_labels_raises_like_networkx(fn):
    fg = fnx.Graph([(0, 1), (1, 2)])
    ng = nx.Graph([(0, 1), (1, 2)])
    with pytest.raises(nx.NetworkXError):
        getattr(fnx_nc, fn)(fg)
    with pytest.raises(nx.NetworkXError):
        getattr(nx_nc, fn)(ng)


@pytest.mark.parametrize("fn", ["harmonic_function", "local_and_global_consistency"])
def test_node_classification_public_contract_matches_legacy_oracle(fn):
    legacy = _legacy_networkx()
    actual = getattr(fnx_nc, fn)
    expected = getattr(legacy.algorithms.node_classification, fn)
    assert str(inspect.signature(actual)) == str(inspect.signature(expected))

    graph = fnx.path_graph(4)
    legacy_graph = legacy.path_graph(4)
    for candidate in (graph, legacy_graph):
        candidate.nodes[0]["label"] = "left"
        candidate.nodes[3]["label"] = "right"
    assert actual(graph) == expected(legacy_graph)

    with pytest.raises(ImportError):
        actual(graph, backend="missing")
    with pytest.raises(TypeError):
        actual(graph, unexpected=True)


def test_fnx_top_level_node_classification_namespace():
    assert hasattr(fnx, "node_classification")
    assert fnx.node_classification is fnx_nc
    assert fnx.node_classification.harmonic_function is fnx_nc.harmonic_function
    assert fnx.node_classification.local_and_global_consistency is fnx_nc.local_and_global_consistency


_CLASSIFIERS = ("harmonic_function", "local_and_global_consistency")


def _backend_label_graph(library, cls_name="Graph", label_name="label"):
    graph = getattr(library, cls_name)()
    graph.add_nodes_from(("right", "middle", "left", "leaf", "isolated"))
    graph.add_weighted_edges_from([
        ("right", "middle", 1), ("left", "middle", 8),
        ("middle", "leaf", 2), ("middle", "middle", 0.5),
    ])
    if graph.is_multigraph():
        graph.add_edge("right", "middle", weight=3)
    graph.nodes["right"][label_name] = "B"
    graph.nodes["left"][label_name] = "A"
    graph.nodes["isolated"][label_name] = "C"
    return graph


def _warm_classification_graph(graph):
    # This creates a reusable conversion with both seed labels and weights.
    # Direct edits below bypass NetworkX's graph-mutator invalidation hooks.
    nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("name", _CLASSIFIERS)
@pytest.mark.parametrize("cls_name", ("Graph", "MultiGraph"))
@pytest.mark.parametrize("route", ("explicit", "keyword", "automatic", "native"))
@pytest.mark.parametrize("max_iter", (0, 1, 30))
def test_backend_node_classification_routes(name, cls_name, route, max_iter, monkeypatch):
    from franken_networkx import backend as fnx_backend

    expected_graph = _backend_label_graph(nx, cls_name, "seed")
    graph = _backend_label_graph(fnx if route == "native" else nx, cls_name, "seed")
    function = getattr(nx_nc, name)
    options = {"max_iter": max_iter, "label_name": "seed"}
    if name == "local_and_global_consistency":
        options["alpha"] = 0.8
    expected = function(expected_graph, **options)
    implementation = fnx_backend._SUPPORTED_ALGORITHMS[name]
    calls = []

    @wraps(implementation)
    def record(G, *args, **kwargs):
        calls.append(G)
        return implementation(G, *args, **kwargs)

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, name, record)
    if route == "automatic":
        with nx.config.backend_priority(algos=["franken_networkx"]):
            actual = function(graph, **options)
    elif route == "keyword":
        actual = function(G=graph, backend="franken_networkx", **options)
    elif route == "native":
        actual = function(graph, **options)
    else:
        actual = function(graph, backend="franken_networkx", **options)
    assert actual == expected
    assert len(actual) == len(graph)
    assert len(calls) == 1
    assert calls[0] is graph


@pytest.mark.parametrize("name", _CLASSIFIERS)
@pytest.mark.parametrize("cls_name", ("Graph", "MultiGraph"))
@pytest.mark.parametrize("change", ("labels", "weights", "both"))
def test_backend_node_classification_reads_current_cached_inputs(name, cls_name, change):
    graph = _backend_label_graph(nx, cls_name)
    expected_graph = _backend_label_graph(nx, cls_name)
    _warm_classification_graph(graph)
    for candidate in (graph, expected_graph):
        if change in ("labels", "both"):
            candidate.nodes["left"]["label"] = "changed-left"
            candidate.nodes["right"]["label"] = "changed-right"
        if change in ("weights", "both"):
            for u, v, attrs in candidate.edges(data=True):
                attrs["weight"] = 100 if "right" in (u, v) else 0.01
    function = getattr(nx_nc, name)
    assert function(graph, backend="franken_networkx") == function(expected_graph)


@pytest.mark.parametrize("name", _CLASSIFIERS)
@pytest.mark.parametrize("cls_name", ("Graph", "MultiGraph"))
def test_backend_node_classification_reads_current_filtered_view(name, cls_name):
    graph = _backend_label_graph(nx, cls_name)
    visible = set(graph)
    view = nx.subgraph_view(graph, filter_node=lambda node: node in visible)
    _warm_classification_graph(view)
    visible.remove("left")
    graph.nodes["leaf"]["label"] = "new-seed"
    function = getattr(nx_nc, name)
    expected = function(view)
    assert function(view, backend="franken_networkx") == expected
    assert len(expected) == len(visible)


@pytest.mark.parametrize("name", _CLASSIFIERS)
def test_backend_node_classification_label_reader_runs_after_matrix(name):
    outcomes = []
    for route in ("networkx", "franken_networkx"):
        graph = _backend_label_graph(nx)
        if route == "franken_networkx":
            _warm_classification_graph(graph)
        nodes = graph.nodes
        events = []

        def read_nodes(*args, **kwargs):
            events.append((args, kwargs))
            graph["left"]["middle"]["weight"] = 0.001
            graph["right"]["middle"]["weight"] = 1000
            return nodes(*args, **kwargs)

        graph.nodes = read_nodes
        result = getattr(nx_nc, name)(graph, backend=route)
        outcomes.append((result, events))
    assert outcomes[1] == outcomes[0]
    assert outcomes[1][1] == [((), {"data": True})]


@pytest.mark.parametrize("name", _CLASSIFIERS)
@pytest.mark.parametrize("warm", (False, True))
@pytest.mark.parametrize("provider", ("nodes", "edges"))
def test_backend_node_classification_preserves_provider_exception(name, warm, provider):
    graph = _backend_label_graph(nx)
    if warm:
        _warm_classification_graph(graph)
    error = nx.NetworkXNotImplemented("classification provider stopped")
    calls = []

    def fail(*args, **kwargs):
        calls.append((args, kwargs))
        raise error

    setattr(graph, provider, fail)
    with nx.config(fallback_to_nx=True):
        with pytest.raises(nx.NetworkXNotImplemented) as caught:
            getattr(nx_nc, name)(graph, backend="franken_networkx")
    assert caught.value is error
    assert len(calls) == 1


@pytest.mark.parametrize("name", _CLASSIFIERS)
@pytest.mark.parametrize("scenario", ("empty", "unlabeled", "directed", "multidirected"))
def test_backend_node_classification_errors(name, scenario):
    graph = {
        "empty": nx.Graph,
        "unlabeled": lambda: nx.path_graph(3),
        "directed": nx.DiGraph,
        "multidirected": nx.MultiDiGraph,
    }[scenario]()
    function = getattr(nx_nc, name)
    with pytest.raises(nx.NetworkXException) as expected:
        function(graph)
    with pytest.raises(type(expected.value)) as actual:
        function(graph, backend="franken_networkx")
    assert str(actual.value) == str(expected.value)

