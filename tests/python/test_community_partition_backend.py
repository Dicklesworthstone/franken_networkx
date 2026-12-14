"""Live backend contracts for edge, tree, and modularity partition workflows."""

from functools import wraps
import random

import networkx as nx
import pytest

import franken_networkx as fnx


_ALGORITHMS = (
    "edge_betweenness_partition",
    "edge_current_flow_betweenness_partition",
    "lukes_partitioning",
    "naive_greedy_modularity_communities",
)
_ROUTES = ("direct", "native", "cold", "warm")


def _partition_graph(module, name, *, directed_tree=False):
    if name == "lukes_partitioning":
        graph = (module.DiGraph if directed_tree else module.Graph)()
        graph.add_weighted_edges_from(
            [(0, 1, 13), (1, 2, 3), (1, 3, 8), (3, 4, 21), (3, 5, 5)],
            weight="cost",
        )
    else:
        graph = module.Graph()
        graph.add_weighted_edges_from(
            [(0, 1, 3), (0, 2, 4), (1, 2, 2), (2, 3, 1),
             (3, 4, 6), (3, 5, 9), (4, 5, 5)],
            weight="cost",
        )
    for node in graph:
        graph.nodes[node]["load"] = 2 if node in (0, 3) else 1
    graph.graph["label"] = "partition input"
    return graph


def _partition_options(name, weighted=True):
    if name == "lukes_partitioning":
        return {
            "max_size": 4,
            "node_weight": "load" if weighted else None,
            "edge_weight": "cost" if weighted else None,
        }
    options = {"weight": "cost" if weighted else None}
    if name.startswith("edge_"):
        options["number_of_sets"] = 3
    else:
        options["resolution"] = 1.25
    return options


def _warm_partition_input(graph, route):
    if route == "warm":
        nx.convert_node_labels_to_integers(graph, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]


def _partition_call(name, graph, route, options):
    if name == "edge_current_flow_betweenness_partition":
        pytest.importorskip("scipy")
    state = random.getstate()
    random.seed(17)
    try:
        if route == "oracle":
            result = getattr(nx.community, name)(graph, backend="networkx", **options)
        elif route == "direct":
            result = getattr(fnx.community, name)(graph, **options)
        else:
            result = getattr(nx.community, name)(
                graph, backend="franken_networkx", **options
            )
        return result, random.getstate()
    finally:
        random.setstate(state)


def _partition_snapshot(graph):
    return (
        dict(graph.graph),
        [(node, dict(data)) for node, data in graph.nodes(data=True)],
        [(u, v, dict(data)) for u, v, data in graph.edges(data=True)],
    )


@pytest.mark.parametrize("name", _ALGORITHMS)
@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("weighted", [False, True])
def test_partition_backend_values_and_live_costs(name, route, weighted):
    module = fnx if route in ("direct", "native") else nx
    graph = _partition_graph(module, name)
    oracle = _partition_graph(nx, name)
    options = _partition_options(name, weighted)
    _warm_partition_input(graph, route)
    # Direct attribute edits deliberately retain an already populated backend
    # cache. The partitioner must read the caller's current edge/node costs.
    for owner in (graph, oracle):
        owner[1][2]["cost"] = 23
        owner.nodes[3]["load"] = 1
    before = _partition_snapshot(graph)
    assert _partition_call(name, graph, route, options) == _partition_call(
        name, oracle, "oracle", options
    )
    assert _partition_snapshot(graph) == before


@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("weighted", [False, True])
def test_partition_backend_directed_weighted_tree(route, weighted):
    module = fnx if route in ("direct", "native") else nx
    name = "lukes_partitioning"
    graph = _partition_graph(module, name, directed_tree=True)
    oracle = _partition_graph(nx, name, directed_tree=True)
    _warm_partition_input(graph, route)
    options = _partition_options(name, weighted)
    before = _partition_snapshot(graph)
    assert _partition_call(name, graph, route, options) == _partition_call(
        name, oracle, "oracle", options
    )
    assert _partition_snapshot(graph) == before


@pytest.mark.parametrize("name", _ALGORITHMS)
@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("error_type", [LookupError, nx.NetworkXNotImplemented])
def test_partition_backend_original_provider_errors(name, route, error_type):
    module = fnx if route in ("direct", "native") else nx
    graph = _partition_graph(module, name)
    _warm_partition_input(graph, route)
    provider = (
        "copy" if name.startswith("edge_")
        else "number_of_edges" if name == "lukes_partitioning"
        else "degree"
    )
    events = []
    marker = error_type(f"partition {provider} provider")

    def fail(*args, **kwargs):
        events.append(provider)
        raise marker

    setattr(graph, provider, fail)
    with pytest.raises(error_type) as caught:
        _partition_call(name, graph, route, _partition_options(name))
    assert caught.value is marker
    assert events == [provider]


@pytest.mark.parametrize("name", _ALGORITHMS)
@pytest.mark.parametrize("route", _ROUTES)
def test_partition_backend_provider_mutations_stay_on_original(name, route):
    def run(module, selected_route):
        graph = _partition_graph(module, name)
        _warm_partition_input(graph, selected_route)
        provider = (
            "copy" if name.startswith("edge_")
            else "number_of_edges" if name == "lukes_partitioning"
            else "degree"
        )
        ordinary = getattr(graph, provider)
        events = []

        def change(*args, **kwargs):
            events.append(provider)
            graph.graph["observed"] = True
            graph[1][2]["cost"] = 23
            graph.nodes[3]["load"] = 1
            return ordinary(*args, **kwargs)

        setattr(graph, provider, change)
        result = _partition_call(
            name, graph, selected_route, _partition_options(name)
        )
        return result, events, _partition_snapshot(graph)

    module = fnx if route in ("direct", "native") else nx
    assert run(module, route) == run(nx, "oracle")


@pytest.mark.parametrize("name", _ALGORITHMS)
@pytest.mark.parametrize("route", _ROUTES)
def test_partition_backend_observes_changed_filters(name, route):
    def setup(module):
        parent = _partition_graph(module, name)
        selected = set(parent)
        graph = module.subgraph_view(parent, filter_node=selected.__contains__)
        return parent, selected, graph

    module = fnx if route in ("direct", "native") else nx
    parent, selected, graph = setup(module)
    oracle_parent, oracle_selected, oracle = setup(nx)
    _warm_partition_input(graph, route)
    for owner, selection in ((parent, selected), (oracle_parent, oracle_selected)):
        selection.remove(5)
        owner[1][2]["cost"] = 23
        owner.nodes[3]["load"] = 1
    options = _partition_options(name)
    assert _partition_call(name, graph, route, options) == _partition_call(
        name, oracle, "oracle", options
    )


@pytest.mark.parametrize("name", _ALGORITHMS[:2])
@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("count", [0, 1, 6, 7])
def test_partition_backend_count_validation_precedes_copy(name, route, count):
    module = fnx if route in ("direct", "native") else nx
    graph = _partition_graph(module, name)
    oracle = _partition_graph(nx, name)
    _warm_partition_input(graph, route)

    def fail_copy(*args, **kwargs):
        raise AssertionError("terminal partition count must not copy the graph")

    graph.copy = oracle.copy = fail_copy
    options = {"number_of_sets": count}
    if 1 <= count <= 6:
        assert _partition_call(name, graph, route, options) == _partition_call(
            name, oracle, "oracle", options
        )
    else:
        with pytest.raises(nx.NetworkXError) as expected:
            _partition_call(name, oracle, "oracle", options)
        with pytest.raises(type(expected.value)) as actual:
            _partition_call(name, graph, route, options)
        assert actual.value.args == expected.value.args


@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("class_name", ["DiGraph", "MultiGraph", "MultiDiGraph"])
def test_partition_backend_naive_graph_type_errors(route, class_name):
    module = fnx if route in ("direct", "native") else nx
    graph = getattr(module, class_name)([(0, 1), (1, 2)])
    oracle = getattr(nx, class_name)([(0, 1), (1, 2)])
    _warm_partition_input(graph, route)
    name = "naive_greedy_modularity_communities"
    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        _partition_call(name, oracle, "oracle", {})
    with pytest.raises(type(expected.value)) as actual:
        _partition_call(name, graph, route, {})
    assert actual.value.args == expected.value.args


@pytest.mark.parametrize("route", _ROUTES)
@pytest.mark.parametrize("problem", ["empty", "cycle", "missing_weight", "noninteger_weight"])
def test_partition_backend_lukes_validation(route, problem):
    name = "lukes_partitioning"

    def setup(module):
        graph = _partition_graph(module, name)
        if problem == "empty":
            graph.clear()
        elif problem == "cycle":
            graph.add_edge(0, 2, cost=1)
        elif problem == "missing_weight":
            del graph.nodes[2]["load"]
        else:
            graph.nodes[2]["load"] = 1.5
        return graph

    module = fnx if route in ("direct", "native") else nx
    graph, oracle = setup(module), setup(nx)
    _warm_partition_input(graph, route)
    options = _partition_options(name)
    with pytest.raises(Exception) as expected:
        _partition_call(name, oracle, "oracle", options)
    with pytest.raises(type(expected.value)) as actual:
        _partition_call(name, graph, route, options)
    assert actual.value.args == expected.value.args


@pytest.mark.parametrize("route", _ROUTES)
def test_partition_backend_naive_keeps_literal_none_edge_values(route):
    name = "naive_greedy_modularity_communities"
    module = fnx if route in ("direct", "native") else nx
    graph, oracle = module.path_graph(4), nx.path_graph(4)
    _warm_partition_input(graph, route)
    for owner in (graph, oracle):
        owner[1][2][None] = 7
    expected = _partition_call(name, oracle, "oracle", {"weight": None})
    assert expected[0] == [frozenset(range(4))]
    assert _partition_call(name, graph, route, {"weight": None}) == expected


@pytest.mark.parametrize("route", _ROUTES)
def test_partition_backend_naive_preserves_selected_edge_reads(route):
    name = "naive_greedy_modularity_communities"

    def run(module, selected_route):
        graph = module.path_graph(4)
        _warm_partition_input(graph, selected_route)
        ordinary = graph.edges
        events = []

        def edges(nbunch=None, data=False, default=None):
            events.append((None if nbunch is None else set(nbunch), data, default))
            return ordinary(nbunch, data=data, default=default)

        def unused_count(*args, **kwargs):
            raise AssertionError("modularity must derive its total from degrees")

        graph.edges = edges
        graph.number_of_edges = unused_count
        result = _partition_call(name, graph, selected_route, {"weight": None})
        return result, events

    module = fnx if route in ("direct", "native") else nx
    expected = run(nx, "oracle")
    assert expected[1]
    assert run(module, route) == expected


@pytest.mark.parametrize("name", _ALGORITHMS)
def test_partition_backend_automatic_dispatch(name, monkeypatch):
    from franken_networkx.backend import _SUPPORTED_ALGORITHMS

    graph = _partition_graph(nx, name)
    options = _partition_options(name)
    expected = _partition_call(name, graph, "oracle", options)
    ordinary = _SUPPORTED_ALGORITHMS[name]
    calls = []

    @wraps(ordinary)
    def observe(current, *args, **kwargs):
        calls.append(current)
        return ordinary(current, *args, **kwargs)

    monkeypatch.setitem(_SUPPORTED_ALGORITHMS, name, observe)
    state = random.getstate()
    random.seed(17)
    try:
        with nx.config.backend_priority(algos=["franken_networkx"]):
            result = getattr(nx.community, name)(graph, **options)
        assert (result, random.getstate()) == expected
    finally:
        random.setstate(state)
    assert calls == [graph]


def test_partition_backend_owned_edge_partition_keeps_native_graphs(monkeypatch):
    graph = _partition_graph(fnx, "edge_betweenness_partition")
    ordinary = fnx.edge_betweenness_centrality
    calls = []

    @wraps(ordinary)
    def observe(current, *args, **kwargs):
        calls.append(current)
        return ordinary(current, *args, **kwargs)

    monkeypatch.setattr(fnx, "edge_betweenness_centrality", observe)
    result = fnx.community.edge_betweenness_partition(graph, 3, weight="cost")
    expected = nx.community.edge_betweenness_partition(
        _partition_graph(nx, "edge_betweenness_partition"), 3, weight="cost"
    )
    assert result == expected
    assert calls and all(type(current) is fnx.Graph for current in calls)


@pytest.mark.parametrize("class_name", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("nbunch", [None, [2, 0, 2], [0, 1, 2, 3]])
@pytest.mark.parametrize("materialize", [False, True])
def test_partition_edge_data_none_reads_live_attributes(class_name, nbunch, materialize):
    def run(module):
        graph = getattr(module, class_name)()
        graph.add_nodes_from([2, 0, 1, 3])
        graph.add_edges_from([(0, 1), (1, 2), (2, 2), (2, 3)])
        if graph.is_multigraph():
            graph.add_edge(0, 1)
        for index, (_u, _v, data) in enumerate(graph.edges(data=True)):
            if index % 2:
                data[None] = index
        view = graph.edges(nbunch, data=None, default="missing")
        for _u, _v, data in graph.edges(data=True):
            if None in data:
                data[None] += 10
        if materialize:
            return list(view)
        return [entry for entry in view]

    expected = run(nx)
    assert any(entry[-1] != "missing" for entry in expected)
    assert run(fnx) == expected


@pytest.mark.parametrize("selector", [False, True, "cost", None])
def test_partition_edge_data_native_nbunch_keeps_selectors(selector, monkeypatch):
    calls = []
    ordinary = fnx._fnx.edges_nbunch_data

    def observe(graph, nbunch, data, *args):
        calls.append(data)
        return ordinary(graph, nbunch, data, *args)

    monkeypatch.setattr(fnx._fnx, "edges_nbunch_data", observe)
    graph, oracle = fnx.path_graph(180), nx.path_graph(180)
    for owner in (graph, oracle):
        owner[80][81][None] = 9
        owner[80][81]["cost"] = 11
    nodes = list(range(180))
    for current in (9, 13):
        graph[80][81][None] = oracle[80][81][None] = current
        actual = list(graph.edges(nodes, data=selector, default=1))
        expected = list(oracle.edges(nodes, data=selector, default=1))
        assert actual == expected
    # The ordinary selectors continue to use the genuine native kernel;
    # None asks it for live dictionaries before reading its attribute value.
    assert calls
    assert all(data is (True if selector is None else selector) for data in calls)
