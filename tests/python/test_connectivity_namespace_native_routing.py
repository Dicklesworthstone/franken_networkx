"""``franken_networkx.connectivity`` routes to fnx-native connectivity fns.

``from networkx.algorithms.connectivity import *`` left node/edge
connectivity, cuts, disjoint paths, k-edge components and stoer_wagner
bound to networkx's implementations instead of fnx's native versions
(``node_connectivity`` even carries the br-r37-c1-cqlms / ebd8d local
connectivity fixes). These now route to the fnx top-level functions.

br-r37-c1-2qsqf
"""

from __future__ import annotations

import importlib.util
import inspect
import math
import sys
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache, wraps
from pathlib import Path

import franken_networkx as fnx
import networkx as nx
import pytest
from franken_networkx import connectivity as fnx_conn

_NAMES = [
    "all_node_cuts", "all_pairs_node_connectivity", "average_node_connectivity",
    "edge_connectivity", "edge_disjoint_paths", "is_k_edge_connected",
    "k_components", "k_edge_augmentation", "k_edge_components", "k_edge_subgraphs",
    "minimum_edge_cut", "minimum_node_cut", "node_connectivity",
    "node_disjoint_paths", "stoer_wagner",
]


@lru_cache(maxsize=1)
def _legacy_networkx():
    module_name = "franken_networkx_legacy_networkx_connectivity_surface"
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


@pytest.mark.parametrize("name", _NAMES)
def test_connectivity_fn_is_not_networkx_version(name):
    fn = getattr(fnx_conn, name)
    if hasattr(nx, name):
        assert fn is not getattr(nx, name)


@pytest.mark.parametrize("name", _NAMES)
def test_connectivity_module_signatures_match_legacy_networkx(name):
    legacy = _legacy_networkx()
    assert str(inspect.signature(getattr(fnx_conn, name))) == str(
        inspect.signature(getattr(legacy.algorithms.connectivity, name))
    )


def test_connectivity_values_match_networkx():
    g = fnx.complete_graph(5)
    ng = nx.complete_graph(5)
    assert fnx_conn.node_connectivity(g) == nx.node_connectivity(ng)
    assert fnx_conn.edge_connectivity(g) == nx.edge_connectivity(ng)
    # The cqlms/ebd8d local-connectivity fixes flow through the namespace too:
    # adjacent pair in K5 has local node connectivity 4 (not 0).
    assert fnx_conn.node_connectivity(g, 0, 4) == 4
    assert fnx_conn.node_connectivity(g, 0, 4) == nx.node_connectivity(ng, 0, 4)
    assert fnx_conn.stoer_wagner(g)[0] == nx.stoer_wagner(ng)[0]
    assert len(list(fnx_conn.edge_disjoint_paths(g, 0, 4))) == (
        len(list(nx.edge_disjoint_paths(ng, 0, 4)))
    )


@pytest.mark.parametrize("directed", [False, True])
def test_default_flow_function_paths_match_networkx(directed):
    """flow_func=None with a cutoff, an auxiliary digraph or a residual network
    takes networkx's default, edmonds_karp; it was looked up at fnx's top level,
    which neither library exports it from, so every such call raised
    AttributeError (br-r37-c1-7jhpr)."""
    from networkx.algorithms import connectivity as nx_conn
    from networkx.algorithms.flow import build_residual_network as nx_residual

    from franken_networkx.flow import build_residual_network as fnx_residual

    edges = [(0, 1), (0, 2), (1, 2), (1, 3), (2, 4), (3, 4), (3, 5), (4, 5), (0, 5)]
    fg = (fnx.DiGraph if directed else fnx.Graph)(edges)
    ng = (nx.DiGraph if directed else nx.Graph)(edges)
    f_node_aux = fnx_conn.build_auxiliary_node_connectivity(fg)
    n_node_aux = nx_conn.build_auxiliary_node_connectivity(ng)
    f_edge_aux = fnx_conn.build_auxiliary_edge_connectivity(fg)
    n_edge_aux = nx_conn.build_auxiliary_edge_connectivity(ng)
    for cutoff in (1, 2, None):
        assert fnx_conn.local_node_connectivity(fg, 0, 5, cutoff=cutoff, auxiliary=f_node_aux) == (
            nx_conn.local_node_connectivity(ng, 0, 5, cutoff=cutoff, auxiliary=n_node_aux)
        )
        assert fnx_conn.local_edge_connectivity(fg, 0, 5, cutoff=cutoff, auxiliary=f_edge_aux) == (
            nx_conn.local_edge_connectivity(ng, 0, 5, cutoff=cutoff, auxiliary=n_edge_aux)
        )
    f_cut = fnx_conn.minimum_st_edge_cut(
        fg, 0, 5, auxiliary=f_edge_aux, residual=fnx_residual(f_edge_aux, "capacity")
    )
    n_cut = nx_conn.minimum_st_edge_cut(
        ng, 0, 5, auxiliary=n_edge_aux, residual=nx_residual(n_edge_aux, "capacity")
    )
    assert len(f_cut) == len(n_cut)
    cut_graph = fg.copy()
    cut_graph.remove_edges_from(f_cut)
    assert not fnx.has_path(cut_graph, 0, 5)
    with pytest.raises(KeyError):
        fnx_conn.local_node_connectivity(fg, 99, 5, cutoff=1)


def _connectivity_pair(graph_type):
    nodes = [1024 * i for i in range(6)]
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0),
        (0, 2), (0, 3), (1, 3), (2, 4), (3, 5),
    ]
    graphs = []
    for module in (fnx, nx):
        graph = getattr(module, graph_type)()
        graph.add_nodes_from(nodes)
        graph.add_edges_from((nodes[u], nodes[v], {"capacity": 23}) for u, v in edges)
        if graph.is_multigraph():
            graph.add_edge(nodes[0], nodes[1], capacity=37)
        graphs.append(graph)
    return graphs


def _forbid_connectivity_delegation(*args, **kwargs):
    raise AssertionError("connectivity query delegated to NetworkX")


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("name", ["edge_connectivity", "minimum_edge_cut", "minimum_node_cut"])
@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize(
    "algorithm", ["edmonds_karp", "dinitz", "shortest_augmenting_path", "preflow_push"]
)
def test_connectivity_owned_solver_routes_match_networkx(
    monkeypatch, graph_type, name, local, algorithm
):
    from networkx.algorithms import connectivity as nx_conn
    from networkx.algorithms import flow as nx_flow
    from franken_networkx import backend as fnx_backend
    from franken_networkx import flow as fnx_flow

    fg, ng = _connectivity_pair(graph_type)
    kwargs = {"s": 0, "t": 4096} if local else {}
    expected = getattr(nx, name)(ng, flow_func=getattr(nx_flow, algorithm), **kwargs)
    for module in (nx, nx_conn, nx_conn.connectivity, nx_conn.cuts):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, _forbid_connectivity_delegation)
    monkeypatch.setattr(fnx_backend, "_fnx_to_nx", _forbid_connectivity_delegation)

    actual = getattr(fnx_conn, name)(fg, flow_func=getattr(fnx_flow, algorithm), **kwargs)
    assert actual == expected
    assert type(actual) is type(expected)


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("cutoff", [-1, 0, Fraction(1, 2), Fraction(3, 2), 2, math.inf, math.nan])
def test_connectivity_owned_cutoff_keeps_exact_value_and_local_flow(
    monkeypatch, graph_type, local, cutoff
):
    from networkx.algorithms import connectivity as nx_conn

    fg, ng = _connectivity_pair(graph_type)
    kwargs = {"s": 0, "t": 4096} if local else {}
    expected = nx.edge_connectivity(ng, cutoff=cutoff, **kwargs)
    monkeypatch.setattr(
        nx_conn.connectivity, "edge_connectivity", _forbid_connectivity_delegation
    )
    actual = fnx.edge_connectivity(fg, cutoff=cutoff, **kwargs)
    if isinstance(expected, float) and math.isnan(expected):
        assert math.isnan(actual)
    else:
        assert actual == expected
    assert type(actual) is type(expected)


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("name", ["edge_connectivity", "minimum_edge_cut", "minimum_node_cut"])
@pytest.mark.parametrize("local", [False, True])
def test_connectivity_solver_callback_schedule_and_shared_residual(graph_type, name, local):
    """Check callback options, graph snapshots, residual order and state reuse."""
    from networkx.algorithms.flow import edmonds_karp

    outcomes = []
    for module, graph in zip((fnx, nx), _connectivity_pair(graph_type)):
        run_flow = fnx.flow.edmonds_karp if module is fnx else edmonds_karp
        calls = []
        auxiliaries = []
        residuals = []
        returned_residuals = []

        class Solver:
            def __bool__(self):
                return False

            def __call__(self, auxiliary, source, target, **kwargs):
                residual = kwargs["residual"]
                calls.append((
                    source,
                    target,
                    tuple((key, value) for key, value in kwargs.items() if key != "residual"),
                    list(auxiliary.nodes(data=True)),
                    list(auxiliary.edges(data=True)),
                    list(residual.edges()) if residual is not None else None,
                    residual.graph.get("callback_visits", 0) if residual is not None else None,
                ))
                auxiliaries.append(auxiliary)
                residuals.append(residual)
                result = run_flow(auxiliary, source, target, **kwargs)
                result.graph["callback_visits"] = result.graph.get("callback_visits", 0) + 1
                returned_residuals.append(result)
                return result

        kwargs = {"s": 0, "t": 4096} if local else {}
        result = getattr(module, name)(graph, flow_func=Solver(), **kwargs)
        assert calls
        assert all(auxiliary is auxiliaries[0] for auxiliary in auxiliaries)
        assert all(residual is residuals[0] for residual in residuals)
        outcomes.append((result, calls, [list(r.edges()) for r in returned_residuals]))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("name", ["local_node_connectivity", "local_edge_connectivity"])
@pytest.mark.parametrize("solver_name", ["preflow_push", "shortest_augmenting_path", "custom"])
def test_connectivity_callback_names_do_not_select_builtin_options(name, solver_name):
    from networkx.algorithms import connectivity as nx_conn
    from networkx.algorithms.flow import edmonds_karp

    outcomes = []
    for module, graph in zip((fnx_conn, nx_conn), _connectivity_pair("Graph")):
        calls = []

        def solver(auxiliary, source, target, **kwargs):
            calls.append(tuple((key, value) for key, value in kwargs.items() if key != "residual"))
            return edmonds_karp(auxiliary, source, target, **kwargs)

        solver.__name__ = solver_name
        value = getattr(module, name)(graph, 0, 4096, flow_func=solver, cutoff=Fraction(1, 2))
        outcomes.append((value, calls))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
def test_connectivity_edge_cut_keeps_auxiliary_snapshot_during_solver_mutation(monkeypatch, graph_type):
    from networkx.algorithms.flow import edmonds_karp
    from franken_networkx import backend as fnx_backend

    outcomes = []
    monkeypatch.setattr(fnx_backend, "_fnx_to_nx", _forbid_connectivity_delegation)
    for module in (fnx, nx):
        graph = getattr(module, graph_type)([(0, 1), (1, 2), (2, 3)])
        run_flow = fnx.flow.edmonds_karp if module is fnx else edmonds_karp

        def solver(auxiliary, source, target, **kwargs):
            graph.add_edge(0, 3, callback=True)
            return run_flow(auxiliary, source, target, **kwargs)

        result = module.minimum_edge_cut(graph, 0, 3, flow_func=solver)
        assert graph.has_edge(0, 3)
        assert (0, 3) not in result
        outcomes.append(result)
    assert outcomes[0] == outcomes[1]


def test_connectivity_cut_reads_residual_after_removal_hooks():
    """A callback-owned residual may change its topology when arcs are removed."""
    from networkx.algorithms import connectivity as nx_conn
    from networkx.algorithms.flow import edmonds_karp

    outcomes = []
    for module in (fnx_conn, nx_conn):
        events = []

        class Residual(nx.DiGraph):
            def remove_edges_from(self, edges):
                edges = list(edges)
                events.append(("remove", [(u, v) for u, v, _ in edges]))
                super().remove_edges_from(edges)
                # The newly inserted arc is saturated too. Reachability must
                # inspect the residual after this hook, not re-filter it.
                self.add_edge(0, 3, capacity=1, flow=1)

        def solver(auxiliary, source, target, **kwargs):
            return Residual(edmonds_karp(auxiliary, source, target, **kwargs))

        graph = nx.path_graph(4)
        cut = module.minimum_st_edge_cut(graph, 0, 3, flow_func=solver)
        outcomes.append((cut, events))
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == set()


@pytest.mark.parametrize("name", ["minimum_st_edge_cut", "minimum_st_node_cut"])
def test_connectivity_cut_requires_flow_value_after_restoring_residual(name):
    from networkx.algorithms import connectivity as nx_conn
    from networkx.algorithms.flow import edmonds_karp

    for module in (fnx_conn, nx_conn):
        returned = []

        def solver(auxiliary, source, target, **kwargs):
            residual = edmonds_karp(auxiliary, source, target, **kwargs)
            returned.append((residual, set(residual.edges())))
            del residual.graph["flow_value"]
            return residual

        with pytest.raises(KeyError, match="flow_value"):
            getattr(module, name)(nx.path_graph(3), 0, 2, flow_func=solver)
        residual, edges = returned[0]
        assert set(residual.edges()) == edges


@pytest.mark.parametrize("name", ["minimum_st_edge_cut", "minimum_st_node_cut"])
@pytest.mark.parametrize("empty", [False, True])
def test_connectivity_cut_residual_missing_sink_reports_reverse_source(name, empty):
    from networkx.algorithms import connectivity as nx_conn

    outcomes = []
    for module in (fnx_conn, nx_conn):
        residual = nx.DiGraph()
        if not empty:
            residual.add_edge(0, 1, capacity=1, flow=1)
        residual.graph["flow_value"] = 1

        def solver(*args, **kwargs):
            return residual

        try:
            getattr(module, name)(nx.path_graph(3), 0, 2, flow_func=solver)
        except Exception as exc:
            outcomes.append((type(exc).__name__, str(exc), list(residual.edges())))
        else:
            pytest.fail("residual without a sink was accepted")
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == "NodeNotFound"
    assert outcomes[0][1].startswith("Source ")


@pytest.mark.parametrize("name", ["edge_connectivity", "minimum_edge_cut", "minimum_node_cut"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph"])
@pytest.mark.parametrize(
    "nodes,edges,kwargs",
    [
        ([], [], {}),
        ([], [], {"s": 0}),
        ([], [], {"s": 0, "t": 1}),
        ([0], [], {"s": 0, "t": 0}),
        ([0, 1], [], {}),
        ([0, 1], [], {"s": 0, "t": 7}),
    ],
)
def test_connectivity_solver_validation_precedence(name, graph_type, nodes, edges, kwargs):
    from networkx.algorithms.flow import edmonds_karp

    outcomes = []
    for module in (fnx, nx):
        graph = getattr(module, graph_type)()
        graph.add_nodes_from(nodes)
        graph.add_edges_from(edges)
        try:
            result = getattr(module, name)(graph, flow_func=edmonds_karp, **kwargs)
        except Exception as exc:
            outcomes.append((type(exc).__name__, str(exc)))
        else:
            outcomes.append(("value", result))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize(
    "name", ["node_connectivity", "all_pairs_node_connectivity", "average_node_connectivity"]
)
def test_custom_node_connectivity_uses_original_public_graph(directed, name):
    graph_type = nx.DiGraph if directed else nx.Graph
    outcomes = []
    for module in (nx, fnx):
        class PublicGraph(graph_type):
            @property
            def nodes(self):
                raise AssertionError("node connectivity exported input node attributes")

        graph = PublicGraph()
        graph.add_edges_from([(0, 1), (1, 2), (2, 3), (3, 0), (0, 2)])
        if directed:
            graph.add_edges_from([(1, 0), (2, 1), (3, 2), (0, 3), (2, 0)])
        calls = []
        auxiliary_ids = set()
        residual_ids = set()

        def solver(auxiliary, source, target, **kwargs):
            auxiliary_ids.add(id(auxiliary))
            residual_ids.add(id(kwargs["residual"]))
            calls.append((source, target, kwargs.get("cutoff")))
            return nx.algorithms.flow.edmonds_karp(
                auxiliary, source, target, backend="networkx", **kwargs
            )

        options = {"backend": "networkx"} if module is nx else {}
        result = getattr(module, name)(graph, flow_func=solver, **options)
        assert len(auxiliary_ids) == 1
        assert len(residual_ids) == 1
        outcomes.append((result, calls))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("directed", [False, True])
def test_local_node_connectivity_uses_original_public_graph(directed):
    graph_type = nx.DiGraph if directed else nx.Graph

    class PublicGraph(graph_type):
        @property
        def nodes(self):
            raise AssertionError("local node connectivity exported input attributes")

    graph = PublicGraph([(0, 1), (1, 2), (0, 3), (3, 2)])
    expected = nx.node_connectivity(
        graph, 0, 2, flow_func=nx.algorithms.flow.edmonds_karp, backend="networkx"
    )
    actual = fnx.node_connectivity(graph, 0, 2, flow_func=fnx.flow.edmonds_karp)
    assert actual == expected == 2


_CONNECTIVITY_BACKEND_APIS = (
    "node_connectivity", "edge_connectivity", "minimum_node_cut", "minimum_edge_cut",
)


def _default_connectivity_call(name, graph, dispatch, **kwargs):
    if dispatch == "direct":
        return getattr(fnx, name)(graph, **kwargs)
    return getattr(nx, name)(graph, backend="franken_networkx", **kwargs)


@pytest.mark.parametrize("name", ["node_connectivity", "minimum_node_cut"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("dispatch", ["direct", "cold", "warm"])
def test_default_node_connectivity_keeps_original_node_reader(
    monkeypatch, name, graph_type, dispatch
):
    class PublicGraph(getattr(nx, graph_type)):
        @property
        def nodes(self):
            if getattr(self, "armed", False):
                raise AssertionError("node connectivity exported node attributes")
            return super().nodes

    graph = PublicGraph([(0, 1), (1, 2), (0, 3), (3, 2)])
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if dispatch == "warm":
        _warm_connectivity_backend_cache(graph)
    graph.armed = True
    expected = getattr(nx, name)(graph, 0, 2, backend="networkx")
    assert _default_connectivity_call(name, graph, dispatch, s=0, t=2) == expected


@pytest.mark.parametrize("name", _CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("dispatch", ["direct", "cold", "warm"])
@pytest.mark.parametrize("provider", ["subclass", "instance"])
def test_default_connectivity_degree_provider_mutates_original_graph(
    monkeypatch, name, graph_type, dispatch, provider
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    outcomes = []
    for reference in (True, False):
        events = []

        def observe(graph):
            if getattr(graph, "armed", False):
                graph.armed = False
                events.append("degree")
                graph.add_edge(1, 3)

        class PublicGraph(getattr(nx, graph_type)):
            @property
            def degree(self):
                observe(self)
                return super().degree

        cls = PublicGraph if provider == "subclass" else getattr(nx, graph_type)
        graph = cls([(0, 1), (1, 2), (2, 3), (3, 0)])
        if provider == "instance":
            degree_view = graph.degree

            def degree(*args, **kwargs):
                observe(graph)
                return degree_view(*args, **kwargs)

            graph.degree = degree
        if not reference and dispatch == "warm":
            _warm_connectivity_backend_cache(graph)
        graph.armed = True
        if reference:
            result = getattr(nx, name)(graph, backend="networkx")
        else:
            result = _default_connectivity_call(name, graph, dispatch)
        assert events == ["degree"]
        outcomes.append((result, list(graph), list(graph.edges())))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("name", ["edge_connectivity", "minimum_edge_cut"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("dispatch", ["direct", "cold", "warm"])
@pytest.mark.parametrize("local", [False, True])
def test_default_edge_connectivity_reads_live_node_provider_before_edges(
    monkeypatch, name, graph_type, dispatch, local
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    outcomes = []
    for reference in (True, False):
        events = []

        class PublicGraph(getattr(nx, graph_type)):
            @property
            def nodes(self):
                view = super().nodes

                def read(data=False, default=None):
                    if getattr(self, "armed", False):
                        self.armed = False
                        events.append(data)
                        if data is False:
                            self.add_edge(0, 2)
                    return view(data=data, default=default)

                return read

        graph = PublicGraph([(0, 1), (1, 2), (0, 3), (3, 2)])
        if not reference and dispatch == "warm":
            _warm_connectivity_backend_cache(graph)
        graph.armed = True
        options = {"s": 0, "t": 2} if local else {}
        if reference:
            result = getattr(nx, name)(graph, backend="networkx", **options)
        else:
            result = _default_connectivity_call(name, graph, dispatch, **options)
        assert events == [False]
        outcomes.append((result, list(graph), list(graph.edges())))
    assert outcomes[0] == outcomes[1]


def _warm_connectivity_backend_cache(graph):
    # NetworkX's auxiliary/residual builders may disable caching. Enable it
    # deliberately when exercising caller-owned shared graphs with warm caches.
    if graph.__networkx_cache__ is None:
        graph.__networkx_cache__ = {}
    nx.relabel_nodes(graph, {}, backend="franken_networkx")
    assert graph.__networkx_cache__["backends"]["franken_networkx"]


@pytest.mark.parametrize("name", _CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("dispatch", ["direct", "cold", "warm"])
@pytest.mark.parametrize("raises", [False, True])
def test_default_connectivity_endpoint_hash_keeps_original_graph(
    monkeypatch, name, graph_type, dispatch, raises
):
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    outcomes = []
    for reference in (True, False):
        graph = getattr(nx, graph_type)([(0, 1), (1, 2), (0, 3), (3, 2)])
        if not reference and dispatch == "warm":
            _warm_connectivity_backend_cache(graph)
        events = []
        failure = RuntimeError("endpoint changed the graph before refusing")

        class Source(int):
            def __hash__(self):
                if not events:
                    events.append("source")
                    graph.add_edge(0, 2)
                    if raises:
                        raise failure
                return int.__hash__(self)

        source = Source(0)
        try:
            if reference:
                result = getattr(nx, name)(graph, source, 2, backend="networkx")
            else:
                result = _default_connectivity_call(name, graph, dispatch, s=source, t=2)
        except RuntimeError as error:
            assert error is failure
            result = (type(error), error.args)
        else:
            assert not raises
        assert events == ["source"]
        outcomes.append((result, list(graph), list(graph.edges())))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("name", _CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_connectivity_backend_runs_owned_solver_on_original_input(
    monkeypatch, name, graph_type, local, cached
):
    from franken_networkx import backend as fnx_backend

    graph = _connectivity_pair(graph_type)[1]
    reference = _connectivity_pair(graph_type)[1]
    options = {"s": 0, "t": 4096} if local else {}
    expected = getattr(nx, name)(
        reference, flow_func=nx.algorithms.flow.edmonds_karp,
        backend="networkx", **options,
    )
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if cached:
        _warm_connectivity_backend_cache(graph)

    implementation = fnx_backend._SUPPORTED_ALGORITHMS[name]
    inputs, callbacks = [], []

    @wraps(implementation)
    def record_input(G, *args, **kwargs):
        inputs.append(G)
        return implementation(G, *args, **kwargs)

    def solver(auxiliary, source, target, **kwargs):
        callbacks.append((source, target))
        return fnx.flow.edmonds_karp(auxiliary, source, target, **kwargs)

    converter = fnx_backend._nx_to_fnx_for_dispatch

    def reject_input_snapshot(G, *args, **kwargs):
        assert G is not graph, "custom-solver dispatch copied its original input"
        return converter(G, *args, **kwargs)

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, name, record_input)
    monkeypatch.setattr(fnx_backend, "_nx_to_fnx_for_dispatch", reject_input_snapshot)
    actual = getattr(nx, name)(
        graph, flow_func=solver, backend="franken_networkx", **options
    )
    assert actual == expected
    assert type(actual) is type(expected)
    assert len(inputs) == 1 and inputs[0] is graph
    assert callbacks
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("name", _CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("positional", [False, True])
def test_connectivity_backend_priority_honors_falsey_solver(monkeypatch, name, positional):
    from franken_networkx import backend as fnx_backend

    graph = nx.Graph([(0, 1), (1, 2), (0, 3), (3, 2)])
    expected = getattr(nx, name)(
        graph, 0, 2, flow_func=nx.algorithms.flow.edmonds_karp, backend="networkx"
    )
    implementation = fnx_backend._SUPPORTED_ALGORITHMS[name]
    inputs, callbacks = [], []

    @wraps(implementation)
    def record_input(G, *args, **kwargs):
        inputs.append(G)
        return implementation(G, *args, **kwargs)

    class Solver:
        def __bool__(self):
            return False

        def __call__(self, auxiliary, source, target, **kwargs):
            callbacks.append((source, target))
            return fnx.flow.edmonds_karp(auxiliary, source, target, **kwargs)

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, name, record_input)
    monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
    if positional:
        actual = getattr(nx, name)(graph, 0, 2, Solver())
    else:
        actual = getattr(nx, name)(graph, 0, 2, flow_func=Solver())
    assert actual == expected
    assert len(inputs) == 1 and inputs[0] is graph
    assert callbacks


@pytest.mark.parametrize("cached", [False, True])
def test_connectivity_backend_cutoff_keeps_public_degree_provider(monkeypatch, cached):
    from franken_networkx import backend as fnx_backend

    class PublicGraph(nx.Graph):
        @property
        def degree(self):
            # A complete graph returns its degree bound without a flow call.
            # Native materialization would silently replace this provider.
            return lambda: [(node, Fraction(7, 2)) for node in self]

    graph = PublicGraph([(0, 1), (1, 2), (0, 2)])
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if cached:
        _warm_connectivity_backend_cache(graph)
    implementation = fnx_backend._SUPPORTED_ALGORITHMS["edge_connectivity"]
    inputs = []

    @wraps(implementation)
    def record_input(G, *args, **kwargs):
        inputs.append(G)
        return implementation(G, *args, **kwargs)

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, "edge_connectivity", record_input)
    expected = nx.edge_connectivity(graph, cutoff=4, backend="networkx")
    actual = nx.edge_connectivity(graph, cutoff=4, backend="franken_networkx")
    assert actual == expected == Fraction(7, 2)
    assert type(actual) is Fraction
    assert len(inputs) == 1 and inputs[0] is graph


@pytest.mark.parametrize("name", _CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("fails", [False, True])
def test_connectivity_backend_clears_reentrant_callback_conversions(monkeypatch, name, fails):
    graph = nx.Graph([(0, 1), (1, 2), (0, 3), (3, 2)])
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    _warm_connectivity_backend_cache(graph)
    failure = RuntimeError("solver stopped after changing graph attributes")
    callbacks = []

    def solver(auxiliary, source, target, **kwargs):
        graph.graph["callback"] = True
        _warm_connectivity_backend_cache(graph)
        graph.graph["after_conversion"] = True
        callbacks.append((source, target))
        if fails:
            raise failure
        return fnx.flow.edmonds_karp(auxiliary, source, target, **kwargs)

    if fails:
        with pytest.raises(RuntimeError) as error:
            getattr(nx, name)(graph, 0, 2, flow_func=solver, backend="franken_networkx")
        assert error.value is failure
    else:
        getattr(nx, name)(graph, 0, 2, flow_func=solver, backend="franken_networkx")
    assert callbacks
    assert graph.graph["after_conversion"] is True
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("local", [False, True])
def test_minimum_edge_cut_backend_supports_default_solver(graph_type, local):
    graph = _connectivity_pair(graph_type)[1]
    options = {"s": 0, "t": 4096} if local else {}
    assert nx.minimum_edge_cut(graph, backend="franken_networkx", **options) == (
        nx.minimum_edge_cut(graph, backend="networkx", **options)
    )


_CONNECTIVITY_BATCH_BACKEND_APIS = (
    "all_pairs_node_connectivity", "average_node_connectivity", "gomory_hu_tree",
)


def _batch_connectivity_answer(name, result):
    if name == "gomory_hu_tree":
        return list(result.nodes(data=True)), list(result.edges(data=True))
    return result


@pytest.mark.parametrize("name", _CONNECTIVITY_BATCH_BACKEND_APIS)
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("positional", [False, True])
@pytest.mark.parametrize("automatic", [False, True])
def test_batch_connectivity_backend_preserves_solver_inputs(
    monkeypatch, name, cached, positional, automatic
):
    from franken_networkx import backend as fnx_backend

    graph = _connectivity_pair("Graph")[1]
    expected = getattr(nx, name)(
        graph, flow_func=nx.algorithms.flow.edmonds_karp, backend="networkx"
    )
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if cached:
        _warm_connectivity_backend_cache(graph)
    implementation = fnx_backend._SUPPORTED_ALGORITHMS[name]
    inputs, callbacks, auxiliary_ids, residual_ids = [], [], set(), set()

    @wraps(implementation)
    def record_input(G, *args, **kwargs):
        inputs.append(G)
        return implementation(G, *args, **kwargs)

    class Solver:
        def __bool__(self):
            return False

        def __call__(self, auxiliary, source, target, **kwargs):
            if name == "gomory_hu_tree":
                assert auxiliary is graph
            auxiliary_ids.add(id(auxiliary))
            residual_ids.add(id(kwargs["residual"]))
            callbacks.append((source, target))
            return fnx.flow.edmonds_karp(auxiliary, source, target, **kwargs)

    converter = fnx_backend._nx_to_fnx_for_dispatch

    def reject_input_snapshot(G, *args, **kwargs):
        assert G is not graph, "batch connectivity copied its original input"
        return converter(G, *args, **kwargs)

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, name, record_input)
    monkeypatch.setattr(fnx_backend, "_nx_to_fnx_for_dispatch", reject_input_snapshot)
    if automatic:
        monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
        # NetworkX routes every graph-returning API through the generators
        # priority, including Gomory-Hu tree construction.
        monkeypatch.setattr(nx.config.backend_priority, "generators", ["franken_networkx"])
    options = {} if automatic else {"backend": "franken_networkx"}
    if positional:
        prefix = {"all_pairs_node_connectivity": (None,), "gomory_hu_tree": ("capacity",)}
        actual = getattr(nx, name)(graph, *prefix.get(name, ()), Solver(), **options)
    else:
        actual = getattr(nx, name)(graph, flow_func=Solver(), **options)
    assert _batch_connectivity_answer(name, actual) == _batch_connectivity_answer(name, expected)
    assert len(inputs) == 1 and inputs[0] is graph
    assert callbacks and len(auxiliary_ids) == len(residual_ids) == 1
    assert not graph.__networkx_cache__.get("backends")


@pytest.mark.parametrize("name", ["all_pairs_node_connectivity", "average_node_connectivity"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("cached", [False, True])
def test_batch_connectivity_backend_default_solver_matches_networkx(monkeypatch, name, graph_type, cached):
    graph = _connectivity_pair(graph_type)[1]
    expected = getattr(nx, name)(graph, backend="networkx")
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if cached:
        _warm_connectivity_backend_cache(graph)
    assert getattr(nx, name)(graph, backend="franken_networkx") == expected


@pytest.mark.parametrize("dispatch", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_all_pairs_connectivity_consumes_node_selection_before_graph_reads(monkeypatch, dispatch, cached):
    outcomes = []
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    for reference in (True, False):
        graph = nx.path_graph(4)
        if not reference and cached:
            _warm_connectivity_backend_cache(graph)

        def selected_nodes():
            graph.add_edge(0, 3)
            yield from (0, 2)

        if reference:
            result = nx.all_pairs_node_connectivity(graph, selected_nodes(), backend="networkx")
        elif dispatch:
            result = nx.all_pairs_node_connectivity(graph, selected_nodes(), backend="franken_networkx")
        else:
            result = fnx.all_pairs_node_connectivity(graph, selected_nodes())
        outcomes.append(result)
    assert outcomes[0] == outcomes[1] == {0: {2: 2}, 2: {0: 2}}


@pytest.mark.parametrize("dispatch", [False, True])
@pytest.mark.parametrize("directed", [False, True])
@pytest.mark.parametrize("mutation", ["add", "remove"])
def test_average_connectivity_reduces_the_pairs_before_solver_mutations(dispatch, directed, mutation):
    outcomes = []
    for reference in (True, False):
        graph = nx.cycle_graph(4, create_using=nx.DiGraph if directed else nx.Graph)
        if directed:
            graph.add_edges_from([(v, u) for u, v in list(graph.edges)])
        calls = []

        def solver(auxiliary, source, target, **kwargs):
            if not calls:
                if mutation == "add":
                    graph.add_node("added by solver")
                else:
                    graph.remove_node(3)
            calls.append((source, target))
            implementation = nx.algorithms.flow.edmonds_karp if reference else fnx.flow.edmonds_karp
            return implementation(auxiliary, source, target, **kwargs)

        if reference:
            result = nx.average_node_connectivity(graph, solver, backend="networkx")
        elif dispatch:
            result = nx.average_node_connectivity(graph, solver, backend="franken_networkx")
        else:
            result = fnx.average_node_connectivity(graph, solver)
        outcomes.append((result, calls, list(graph)))
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == 2.0


@pytest.mark.parametrize("name", ["all_pairs_node_connectivity", "average_node_connectivity"])
@pytest.mark.parametrize("dispatch", [False, True])
def test_default_batch_connectivity_keeps_public_graph_providers(name, dispatch):
    class PublicGraph(nx.Graph):
        @property
        def nodes(self):
            raise AssertionError("batch connectivity exported unrelated node attributes")

    graph = PublicGraph([(0, 1), (1, 2), (2, 0)])
    expected = getattr(nx, name)(graph, backend="networkx")
    if dispatch:
        actual = getattr(nx, name)(graph, backend="franken_networkx")
    else:
        actual = getattr(fnx, name)(graph)
    assert actual == expected


@pytest.mark.parametrize("name", ["all_pairs_node_connectivity", "average_node_connectivity"])
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("binding", ["instance", "class"])
@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_native_batch_connectivity_keeps_assigned_edge_readers(
    monkeypatch, name, graph_type, binding, warm, fails
):
    def run(module):
        graph = getattr(module, graph_type)([(0, 1), (1, 2), (2, 3)])
        if warm:
            list(graph.nodes)
            list(graph.edges)
        reads = []
        failure = RuntimeError("live connectivity edge reader")

        def edges():
            reads.append("edges")
            if fails:
                raise failure
            graph.add_edge(0, 3)
            return [(0, 1), (1, 2), (2, 3), (3, 0)]

        with monkeypatch.context() as patch:
            if binding == "instance":
                patch.setattr(graph, "edges", edges)
            else:
                patch.setattr(type(graph), "edges", property(lambda self: edges))
            if fails:
                with pytest.raises(RuntimeError) as error:
                    getattr(module, name)(graph)
                assert error.value is failure
                result = None
            else:
                result = getattr(module, name)(graph)
        return result, reads, graph.has_edge(0, 3)

    expected = run(nx)
    assert expected[1] == ["edges"]
    assert expected[2] == (not fails)
    assert run(fnx) == expected


@pytest.mark.parametrize("name", ["all_pairs_node_connectivity", "average_node_connectivity"])
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_native_batch_connectivity_keeps_reentrant_node_hashes(name, graph_type, warm, fails):
    def run(module):
        graph = getattr(module, graph_type)()
        armed = changed = False
        failure = RuntimeError("live connectivity node hash")

        class Label(str):
            def __hash__(self):
                nonlocal changed
                if armed and not changed:
                    changed = True
                    if fails:
                        raise failure
                    graph.add_edge(labels[0], labels[2])
                return str.__hash__(self)

        labels = [Label(str(node)) for node in range(4)]
        graph.add_edges_from(zip(labels, labels[1:] + labels[:1]))
        if warm:
            list(graph.nodes)
            list(graph.edges)
        armed = True
        if fails:
            with pytest.raises(RuntimeError) as error:
                getattr(module, name)(graph)
            assert error.value is failure
            result = None
        else:
            result = getattr(module, name)(graph)
        return result, changed, graph.has_edge(labels[0], labels[2])

    expected = run(nx)
    assert expected[1]
    assert expected[2] == (not fails)
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
def test_all_pairs_connectivity_rechecks_readers_after_node_selection(graph_type):
    def run(module):
        graph = getattr(module, graph_type)([(0, 1), (1, 2), (2, 3)])
        events = []

        def edges():
            events.append("edges")
            return [(0, 1), (1, 2), (2, 3), (3, 0)]

        def selected():
            events.append("selection")
            graph.edges = edges
            yield from (0, 2)

        return module.all_pairs_node_connectivity(graph, selected()), events

    expected = run(nx)
    assert expected == ({0: {2: 2}, 2: {0: 2}}, ["selection", "edges"])
    assert run(fnx) == expected


@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
def test_all_pairs_connectivity_reads_graph_kind_before_default_nodes(graph_type):
    def run(module):
        graph = getattr(module, graph_type)([(0, 1), (1, 2)])
        changed = False

        def is_directed():
            nonlocal changed
            if not changed:
                changed = True
                graph.add_edge(2, 3)
            return False

        graph.is_directed = is_directed
        return module.all_pairs_node_connectivity(graph)

    expected = run(nx)
    assert list(expected) == [0, 1, 2, 3]
    assert run(fnx) == expected


@pytest.mark.parametrize("name", ["all_pairs_node_connectivity", "average_node_connectivity"])
@pytest.mark.parametrize("graph_type", ["Graph", "MultiGraph"])
def test_passive_batch_connectivity_retains_native_solver(monkeypatch, name, graph_type):
    graph = getattr(fnx, graph_type)([(0, 1), (1, 2), (2, 3), (3, 0)])
    expected = getattr(nx, name)(getattr(nx, graph_type)(list(graph.edges())))
    owner, kernel = (
        (fnx, "_raw_average_node_connectivity")
        if name == "average_node_connectivity"
        else (fnx._fnx, "all_pairs_node_connectivity_rust")
    )
    native = getattr(owner, kernel)
    calls = []

    def recorded(*args, **kwargs):
        calls.append(args[0])
        return native(*args, **kwargs)

    monkeypatch.setattr(owner, kernel, recorded)
    assert getattr(fnx, name)(graph) == expected
    assert len(calls) == 1 and calls[0] is graph


@pytest.mark.parametrize("dispatch", [False, True])
def test_gomory_hu_custom_solver_owns_infinite_capacity_handling(dispatch):
    outcomes = []
    for reference in (True, False):
        graph = nx.path_graph(3)
        calls, residual_ids = [], set()

        def solver(original, source, target, **kwargs):
            assert original is graph
            calls.append((source, target))
            residual = kwargs["residual"]
            residual_ids.add(id(residual))
            for _, _, attrs in residual.edges(data=True):
                attrs["flow"] = attrs["capacity"] = 0
            residual.graph["flow_value"] = Fraction(17, 3)
            return residual

        if reference:
            tree = nx.gomory_hu_tree(graph, flow_func=solver, backend="networkx")
        elif dispatch:
            tree = nx.gomory_hu_tree(graph, flow_func=solver, backend="franken_networkx")
        else:
            tree = fnx.gomory_hu_tree(graph, flow_func=solver)
        assert len(residual_ids) == 1
        outcomes.append((list(tree.edges(data=True)), calls))
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("dispatch", [False, True])
def test_gomory_hu_uses_assigned_edge_capacity_provider(dispatch):
    outcomes = []
    for reference in (True, False):
        module = nx if reference else fnx
        graph = module.Graph()
        graph.add_edge(0, 1, capacity=2)
        graph.add_edge(1, 2, capacity=3)
        reads = []
        supplied = [(0, 1, {"capacity": 7}), (1, 2, {"capacity": 11})]

        def edges(nbunch=None, data=False, default=None):
            assert nbunch is None and data is True
            reads.append(data)
            return iter(supplied)

        graph.edges = edges
        if reference:
            tree = nx.gomory_hu_tree(graph, backend="networkx")
        elif dispatch:
            tree = nx.gomory_hu_tree(graph, backend="franken_networkx")
        else:
            tree = fnx.gomory_hu_tree(graph)
        outcomes.append((
            list(tree), list(tree.edges(data=True)), reads,
            [dict(graph.get_edge_data(0, 1)), dict(graph.get_edge_data(1, 2))],
        ))
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][1] == [(0, 1, {"weight": 7}), (1, 2, {"weight": 11})]
    assert outcomes[0][2] == [True]
    assert outcomes[0][3] == [{"capacity": 2}, {"capacity": 3}]


def test_gomory_hu_plain_integer_graph_keeps_native_cut_route(monkeypatch):
    graph = fnx.Graph()
    graph.add_edge(0, 1, capacity=2)
    graph.add_edge(1, 2, capacity=3)
    reference = nx.Graph([(0, 1, {"capacity": 2}), (1, 2, {"capacity": 3})])
    expected = nx.gomory_hu_tree(reference, backend="networkx")

    def unexpected(*args, **kwargs):
        pytest.fail("ordinary integer capacities unexpectedly left native cuts")

    monkeypatch.setattr(fnx, "_gomory_hu_prepare_fallback", unexpected)
    actual = fnx.gomory_hu_tree(graph)
    assert list(actual) == list(expected)
    assert list(actual.edges(data=True)) == list(expected.edges(data=True))


@pytest.mark.parametrize("dispatch", [False, True])
def test_gomory_hu_singleton_does_not_copy_graph_or_node_attributes(dispatch):
    graph = nx.Graph(marker="input metadata")
    graph.add_node("only node", color="red")
    graph.add_edge("only node", "only node")
    expected = nx.gomory_hu_tree(graph, backend="networkx")
    actual = (
        nx.gomory_hu_tree(graph, backend="franken_networkx")
        if dispatch else fnx.gomory_hu_tree(graph)
    )
    assert list(actual.nodes(data=True)) == list(expected.nodes(data=True))
    assert actual.graph == expected.graph == {}
    assert list(actual.edges) == []


@pytest.mark.parametrize("dispatch", [False, True])
def test_gomory_hu_solver_observes_each_residual_cut_transition(dispatch):
    outcomes = []
    for reference in (True, False):
        graph = _connectivity_pair("Graph")[1]
        calls, previous = [], {}

        def solver(original, source, target, **kwargs):
            assert original is graph
            residual = kwargs["residual"]
            rows = list(residual.edges(data=True))
            calls.append((
                source, target,
                [(u, v, previous.get((u, v)) is attrs) for u, v, attrs in rows],
            ))
            previous.clear()
            previous.update(((u, v), attrs) for u, v, attrs in rows)
            implementation = nx.algorithms.flow.edmonds_karp if reference else fnx.flow.edmonds_karp
            return implementation(original, source, target, **kwargs)

        if reference:
            tree = nx.gomory_hu_tree(graph, flow_func=solver, backend="networkx")
        elif dispatch:
            tree = nx.gomory_hu_tree(graph, flow_func=solver, backend="franken_networkx")
        else:
            tree = fnx.gomory_hu_tree(graph, flow_func=solver)
        outcomes.append((list(tree.edges(data=True)), calls))
    assert outcomes[0] == outcomes[1]
    assert len(outcomes[0][1]) == len(graph) - 1


@pytest.mark.parametrize("dispatch", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_gomory_hu_capacity_reads_do_not_extend_the_cut_schedule(monkeypatch, dispatch, cached):
    outcomes = []
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    for reference in (True, False):
        graph = nx.Graph([(0, 1, {"capacity": 2})])
        if not reference and cached:
            _warm_connectivity_backend_cache(graph)
        reads, calls = [], []

        class Capacity(dict):
            def get(self, key, default=None):
                reads.append(key)
                if len(reads) == 2:
                    # The residual already captured its node set and edge
                    # list. This new node must not become an extra cut.
                    graph.add_node("added by capacity")
                return super().get(key, default)

        attrs = Capacity(capacity=2)
        graph._adj[0][1] = graph._adj[1][0] = attrs

        def solver(original, source, target, **kwargs):
            assert original is graph
            calls.append((source, target))
            implementation = nx.algorithms.flow.edmonds_karp if reference else fnx.flow.edmonds_karp
            return implementation(original, source, target, **kwargs)

        if reference:
            tree = nx.gomory_hu_tree(graph, flow_func=solver, backend="networkx")
        elif dispatch:
            tree = nx.gomory_hu_tree(graph, flow_func=solver, backend="franken_networkx")
        else:
            tree = fnx.gomory_hu_tree(graph, flow_func=solver)
        outcomes.append((list(tree), list(tree.edges(data=True)), calls, reads))
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == [0, 1, "added by capacity"]
    assert outcomes[0][2] == [(1, 0)]


@pytest.mark.parametrize("name", _CONNECTIVITY_BATCH_BACKEND_APIS)
@pytest.mark.parametrize("fails", [False, True])
def test_batch_connectivity_clears_reentrant_solver_conversions(monkeypatch, name, fails):
    graph = _connectivity_pair("Graph")[1]
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    failure = RuntimeError("batch solver stopped")
    calls = []

    def solver(auxiliary, source, target, **kwargs):
        _warm_connectivity_backend_cache(graph)
        graph.graph["after_conversion"] = True
        calls.append((source, target))
        if fails:
            raise failure
        return fnx.flow.edmonds_karp(auxiliary, source, target, **kwargs)

    if fails:
        with pytest.raises(RuntimeError) as error:
            getattr(nx, name)(graph, flow_func=solver, backend="franken_networkx")
        assert error.value is failure
    else:
        getattr(nx, name)(graph, flow_func=solver, backend="franken_networkx")
    assert calls and graph.graph["after_conversion"] is True
    assert not graph.__networkx_cache__.get("backends")


_LOCAL_CONNECTIVITY_BACKEND_APIS = (
    "local_node_connectivity", "local_edge_connectivity",
    "minimum_st_node_cut", "minimum_st_edge_cut",
)


def _local_connectivity_graphs(name, graph_type):
    graph = getattr(nx, graph_type)(
        [(0, 1), (0, 2), (1, 3), (2, 3), (3, 4), (1, 4)]
    )
    if graph.is_multigraph():
        graph.add_edge(0, 1)
    builder = (
        nx.connectivity.build_auxiliary_node_connectivity
        if "node" in name else nx.connectivity.build_auxiliary_edge_connectivity
    )
    auxiliary = builder(graph, backend="networkx")
    residual = nx.algorithms.flow.build_residual_network(
        auxiliary, "capacity", backend="networkx"
    )
    return graph, auxiliary, residual


@pytest.mark.parametrize("name", _LOCAL_CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("positional", [False, True])
def test_local_connectivity_backend_preserves_each_graph_and_solver(
    monkeypatch, name, graph_type, cached, positional
):
    from franken_networkx import backend as fnx_backend

    reference, reference_auxiliary, reference_residual = _local_connectivity_graphs(
        name, graph_type
    )
    expected = getattr(nx.connectivity, name)(
        reference, 0, 3, auxiliary=reference_auxiliary,
        residual=reference_residual, backend="networkx",
    )
    graph, auxiliary, residual = _local_connectivity_graphs(name, graph_type)
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if cached:
        for original in (graph, auxiliary, residual):
            _warm_connectivity_backend_cache(original)

    implementation = fnx_backend._SUPPORTED_ALGORITHMS[name]
    inputs, callbacks = [], []

    @wraps(implementation)
    def record_inputs(*args, **kwargs):
        bound = inspect.signature(implementation).bind(*args, **kwargs)
        inputs.append(tuple(bound.arguments[key] for key in ("G", "auxiliary", "residual")))
        return implementation(*args, **kwargs)

    class Solver:
        # Neither false truth values nor a built-in's name select its options.
        __name__ = "preflow_push"

        def __bool__(self):
            return False

        def __call__(self, original, source, target, **kwargs):
            assert original is auxiliary
            assert kwargs["residual"] is residual
            callbacks.append((source, target))
            result = fnx.flow.edmonds_karp(original, source, target, **kwargs)
            assert result is residual
            return result

    converter = fnx_backend._nx_to_fnx_for_dispatch

    def reject_input_snapshot(original, *args, **kwargs):
        assert all(original is not value for value in (graph, auxiliary, residual))
        return converter(original, *args, **kwargs)

    monkeypatch.setitem(fnx_backend._SUPPORTED_ALGORITHMS, name, record_inputs)
    monkeypatch.setattr(fnx_backend, "_nx_to_fnx_for_dispatch", reject_input_snapshot)
    call = getattr(nx.connectivity, name)
    if positional:
        actual = call(graph, 0, 3, Solver(), auxiliary, residual, backend="franken_networkx")
    else:
        actual = call(
            graph, 0, 3, flow_func=Solver(), auxiliary=auxiliary,
            residual=residual, backend="franken_networkx",
        )
    assert actual == expected and type(actual) is type(expected)
    assert len(inputs) == 1 and all(
        observed is original
        for observed, original in zip(inputs[0], (graph, auxiliary, residual))
    )
    assert callbacks
    assert list(residual.edges(data=True)) == list(reference_residual.edges(data=True))
    assert all(not (original.__networkx_cache__ or {}).get("backends") for original in inputs[0])


@pytest.mark.parametrize("name", _LOCAL_CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("dispatch", [False, True])
def test_local_connectivity_reuses_supplied_residual_with_default_solver(
    monkeypatch, name, graph_type, dispatch
):
    outcomes = []
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    for reference in (True, False):
        graph, auxiliary, residual = _local_connectivity_graphs(name, graph_type)
        residual.graph["caller_marker"] = marker = object()
        results = []
        for target in (3, 4):
            if not reference and dispatch:
                for original in (graph, auxiliary, residual):
                    _warm_connectivity_backend_cache(original)
            module = nx.connectivity if reference or dispatch else fnx_conn
            options = (
                {"backend": "networkx" if reference else "franken_networkx"}
                if reference or dispatch else {}
            )
            result = getattr(module, name)(
                graph, 0, target, auxiliary=auxiliary, residual=residual, **options
            )
            assert residual.graph["caller_marker"] is marker
            results.append((
                result,
                [(u, v, dict(attrs)) for u, v, attrs in residual.edges(data=True)],
                residual.graph["flow_value"],
            ))
            if not reference and dispatch:
                assert all(
                    not (original.__networkx_cache__ or {}).get("backends")
                    for original in (graph, auxiliary, residual)
                )
        outcomes.append(results)
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("name", _LOCAL_CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("fails", [False, True])
def test_local_connectivity_clears_all_reentrant_callback_conversions(monkeypatch, name, fails):
    graph, auxiliary, residual = _local_connectivity_graphs(name, "Graph")
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    failure = RuntimeError("local solver stopped after changing shared state")
    calls = []

    def solver(original, source, target, **kwargs):
        assert original is auxiliary and kwargs["residual"] is residual
        calls.append((source, target))
        for value in (graph, auxiliary, residual):
            _warm_connectivity_backend_cache(value)
            value.graph["after_conversion"] = True
        if fails:
            raise failure
        return fnx.flow.edmonds_karp(original, source, target, **kwargs)

    options = dict(flow_func=solver, auxiliary=auxiliary, residual=residual, backend="franken_networkx")
    if fails:
        with pytest.raises(RuntimeError) as error:
            getattr(nx.connectivity, name)(graph, 0, 3, **options)
        assert error.value is failure
    else:
        getattr(nx.connectivity, name)(graph, 0, 3, **options)
    assert calls
    for original in (graph, auxiliary, residual):
        assert original.graph["after_conversion"] is True
        assert not (original.__networkx_cache__ or {}).get("backends")


@pytest.mark.parametrize("dispatch", [False, True])
def test_minimum_st_edge_cut_preserves_custom_auxiliary_providers(dispatch):
    class PublicAuxiliary(nx.DiGraph):
        @property
        def nodes(self):
            raise AssertionError("edge connectivity exported unrelated auxiliary node attributes")

    graph = nx.Graph([(0, 1), (1, 2), (0, 3), (3, 2)])
    source_auxiliary = nx.connectivity.build_auxiliary_edge_connectivity(graph, backend="networkx")
    auxiliary = PublicAuxiliary()
    auxiliary.add_nodes_from(source_auxiliary)
    auxiliary.add_edges_from(source_auxiliary.edges(data=True))
    expected = nx.connectivity.minimum_st_edge_cut(
        graph, 0, 2, auxiliary=auxiliary, backend="networkx"
    )
    actual = (
        nx.connectivity.minimum_st_edge_cut(
            graph, 0, 2, auxiliary=auxiliary, backend="franken_networkx"
        )
        if dispatch else fnx_conn.minimum_st_edge_cut(graph, 0, 2, auxiliary=auxiliary)
    )
    assert actual == expected


@pytest.mark.parametrize("route", ["native", "networkx", "backend"])
@pytest.mark.parametrize("endpoint", [0, 2])
def test_minimum_st_edge_cut_validates_endpoints_before_reading_capacities(route, endpoint):
    def solve(route):
        module = fnx if route == "native" else nx
        graph = module.DiGraph([(0, 1), (1, 2)])
        auxiliary = module.DiGraph()
        auxiliary.add_edge(0, 1, capacity=1)
        auxiliary.add_edge(1, 2, capacity=5)

        class Terminal(int):
            def __hash__(self):
                # The first membership test changes which edge is the cut.
                auxiliary[0][1]["capacity"] = 7
                return int.__hash__(self)

        source = Terminal(0) if endpoint == 0 else 0
        target = Terminal(2) if endpoint == 2 else 2
        if route in ("oracle", "backend"):
            return nx.connectivity.minimum_st_edge_cut(
                graph, source, target, auxiliary=auxiliary,
                backend="networkx" if route == "oracle" else "franken_networkx",
            )
        return fnx_conn.minimum_st_edge_cut(graph, source, target, auxiliary=auxiliary)

    assert solve(route) == solve("oracle") == {(1, 2)}


@pytest.mark.parametrize("route", ["native", "networkx", "backend"])
@pytest.mark.parametrize(
    "capacities",
    [
        (2**53, 2**53 + 1),
        (2**80, 2**80 + 1),
        (Fraction(2**53), Fraction(2**53 + 1)),
        (Decimal(2**53), Decimal(2**53 + 1)),
        (Fraction(1, 10**400), Fraction(2, 10**400)),
    ],
    ids=["float-boundary", "wide-int", "fraction", "decimal", "tiny-fraction"],
)
def test_minimum_st_edge_cut_keeps_exact_auxiliary_capacities(route, capacities):
    # Rounding these two capacities to a tie selects the sink-side edge,
    # even though the unique minimum cut is the source-side edge.
    graph = nx.DiGraph([(0, 1), (1, 2)])
    auxiliary = nx.DiGraph()
    auxiliary.add_edge(0, 1, capacity=capacities[0])
    auxiliary.add_edge(1, 2, capacity=capacities[1])
    expected = nx.connectivity.minimum_st_edge_cut(
        graph, 0, 2, auxiliary=auxiliary, backend="networkx"
    )
    assert expected == {(0, 1)}
    if route == "native":
        graph, auxiliary = fnx.DiGraph(graph), fnx.DiGraph(auxiliary)
    if route == "backend":
        actual = nx.connectivity.minimum_st_edge_cut(
            graph, 0, 2, auxiliary=auxiliary, backend="franken_networkx"
        )
    else:
        actual = fnx_conn.minimum_st_edge_cut(graph, 0, 2, auxiliary=auxiliary)
    assert actual == expected


def test_minimum_st_edge_cut_refreshes_admitted_native_auxiliary(monkeypatch):
    graph = fnx.DiGraph([(0, 1), (1, 2)])
    auxiliary = fnx.DiGraph()
    auxiliary.add_edge(0, 1, capacity=1)
    auxiliary.add_edge(1, 2, capacity=2)
    calls = []
    native_cut = fnx._minimum_cut_raw

    def record_native_cut(*args, **kwargs):
        calls.append(kwargs)
        return native_cut(*args, **kwargs)

    monkeypatch.setattr(fnx, "_minimum_cut_raw", record_native_cut)
    assert fnx_conn.minimum_st_edge_cut(graph, 0, 2, auxiliary=auxiliary) == {(0, 1)}
    # An escaped live dict can change without the native write watcher. The
    # next admitted cut must synchronize the capacities it just inspected.
    dict.__setitem__(auxiliary[0][1], "capacity", 3)
    expected_auxiliary = nx.DiGraph()
    expected_auxiliary.add_edge(0, 1, capacity=3)
    expected_auxiliary.add_edge(1, 2, capacity=2)
    expected = nx.connectivity.minimum_st_edge_cut(
        nx.DiGraph([(0, 1), (1, 2)]), 0, 2,
        auxiliary=expected_auxiliary, backend="networkx",
    )
    assert expected == {(1, 2)}
    assert fnx_conn.minimum_st_edge_cut(graph, 0, 2, auxiliary=auxiliary) == expected
    assert len(calls) == 2
    assert all(call["edmonds_karp"] for call in calls)


@pytest.mark.parametrize("name", _LOCAL_CONNECTIVITY_BACKEND_APIS)
@pytest.mark.parametrize("dispatch", ["direct", "explicit", "priority"])
def test_local_connectivity_keeps_solver_owned_residual_opaque(monkeypatch, name, dispatch):
    class SolverResidual:
        __slots__ = ()

        def __getattribute__(self, attribute):
            raise AssertionError(f"dispatch inspected solver residual: {attribute}")

    graph, auxiliary, _ = _local_connectivity_graphs(name, "DiGraph")
    residual = SolverResidual()
    expected = getattr(nx.connectivity, name)(graph, 0, 3, backend="networkx")
    calls = []

    def solver(original, source, target, **kwargs):
        assert original is auxiliary
        assert kwargs.pop("residual") is residual
        calls.append((source, target))
        return fnx.flow.edmonds_karp(original, source, target, **kwargs)

    options = dict(flow_func=solver, auxiliary=auxiliary, residual=residual)
    if dispatch == "direct":
        actual = getattr(fnx_conn, name)(graph, 0, 3, **options)
    else:
        if dispatch == "priority":
            monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
        else:
            options["backend"] = "franken_networkx"
        actual = getattr(nx.connectivity, name)(graph, 0, 3, **options)
    assert actual == expected
    assert len(calls) == 1


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
def test_average_connectivity_scalar_handles_loops_and_unreachable_pairs(monkeypatch, graph_type):
    def graph(module):
        g = getattr(module, graph_type)()
        g.add_nodes_from(range(6))
        g.add_edges_from([(0, 1), (1, 2), (2, 0), (2, 3), (0, 0), (0, 1)])
        return g

    def unexpected(*args, **kwargs):
        pytest.fail("passive average connectivity built or iterated a Python pair table")

    monkeypatch.setattr(fnx, "_node_connectivity_pair_values", unexpected)
    monkeypatch.setattr(fnx, "all_pairs_node_connectivity", unexpected)
    assert fnx.average_node_connectivity(graph(fnx)) == nx.average_node_connectivity(graph(nx))
