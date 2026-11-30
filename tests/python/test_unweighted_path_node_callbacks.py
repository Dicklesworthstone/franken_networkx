"""Live node protocols and native admission for unweighted path queries."""

import networkx as nx
import pytest

import franken_networkx as fnx


_APIS = [
    "single_source_shortest_path",
    "single_target_shortest_path",
    "single_target_shortest_path_length",
]
_GRAPHS = [
    ("Graph", False),
    ("DiGraph", False),
    ("MultiGraph", False),
    ("MultiDiGraph", False),
    ("DiGraph", True),
    ("MultiDiGraph", True),
]


def _edge(graph, api, reverse, u, v):
    """Express fixtures in traversal order, including predecessor searches."""
    target_query = api.startswith("single_target_")
    if graph.is_directed() and target_query != reverse:
        return v, u
    return u, v


def _ordered_result(result, api, number):
    if api.endswith("_length"):
        return [(number(node), value) for node, value in result.items()]
    return [
        (number(node), tuple(number(item) for item in path))
        for node, path in result.items()
    ]


def _callback_outcome(module, graph_type, reverse, api, shape, trigger, action, warm, route):
    owner = module if route == "native" else nx
    graph = getattr(owner, graph_type)()
    armed = fired = False
    calls = []

    def callback(value):
        nonlocal fired
        if not armed or fired:
            return
        fired = True
        calls.append(value)
        if action == "raise":
            raise LookupError("unweighted path node callback")
        if action == "add":
            graph.add_edge(*_edge(graph, api, reverse, labels[1], labels[3]))
        else:
            graph.remove_edge(*_edge(graph, api, reverse, labels[1], labels[2]))

    class IntKey(int):
        def __hash__(self):
            callback(int(self))
            return int.__hash__(self)

    class ObjectKey:
        def __init__(self, value):
            self.value = value

        def __hash__(self):
            callback(self.value)
            return hash(self.value)

        def __eq__(self, other):
            return isinstance(other, ObjectKey) and self.value == other.value

    def number(node):
        return node.value if isinstance(node, ObjectKey) else int(node)

    labels = list(range(5))
    labels[trigger] = ObjectKey(trigger) if shape == "object" else IntKey(trigger)
    graph.add_nodes_from(labels)
    for u, v in zip(labels[:3], labels[1:4]):
        graph.add_edge(*_edge(graph, api, reverse, u, v))
    graph.add_edge(labels[2], labels[2])
    if graph.is_multigraph():
        graph.add_edge(*_edge(graph, api, reverse, labels[2], labels[3]))
    query = graph.reverse(copy=False) if reverse else graph
    if warm:
        if route == "backend" and module is fnx:
            nx.is_regular(query, backend="franken_networkx")
            assert query.__networkx_cache__["backends"]["franken_networkx"]
        else:
            list(query)
            list(query.nodes)
            list(query.adj)
    armed = True
    try:
        if route == "backend":
            result = getattr(nx, api)(
                query, labels[0],
                backend="networkx" if module is nx else "franken_networkx",
            )
        else:
            result = getattr(module, api)(query, labels[0])
        observed = ("values", _ordered_result(result, api, number))
    except Exception as exc:
        observed = ("error", type(exc).__name__, exc.args)
    finally:
        armed = False
    topology = [(number(u), number(v)) for u, v in graph.edges()]
    return observed, calls, topology


@pytest.mark.parametrize("graph_type,reverse", _GRAPHS)
@pytest.mark.parametrize("api", _APIS)
@pytest.mark.parametrize("shape", ["int-subclass", "object"])
@pytest.mark.parametrize("trigger", [0, 1], ids=["endpoint", "discovered"])
@pytest.mark.parametrize("action", ["add", "remove", "raise"])
@pytest.mark.parametrize("warm", [False, True])
def test_unweighted_paths_observe_native_node_callbacks(
    graph_type, reverse, api, shape, trigger, action, warm
):
    args = (graph_type, reverse, api, shape, trigger, action, warm, "native")
    expected = _callback_outcome(nx, *args)
    assert expected[1] == [trigger]
    assert _callback_outcome(fnx, *args) == expected


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("api", _APIS)
@pytest.mark.parametrize("route", ["foreign", "backend"])
@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("action", ["add", "raise"])
def test_unweighted_paths_keep_callback_graph_through_dispatch(
    graph_type, api, route, warm, action
):
    args = (graph_type, False, api, "object", 1, action, warm, route)
    expected = _callback_outcome(nx, *args)
    assert expected[1] == [1]
    assert _callback_outcome(fnx, *args) == expected


@pytest.mark.parametrize("graph_type,reverse", _GRAPHS)
@pytest.mark.parametrize("api", _APIS)
@pytest.mark.parametrize(
    "mutation", ["grow-row", "replace-neighbor", "remove-owner", "replace-owner"]
)
def test_unweighted_path_callbacks_retain_the_selected_row(
    graph_type, reverse, api, mutation
):
    def outcome(module):
        graph = getattr(module, graph_type)()
        armed = fired = False
        calls = []

        def add(neighbor):
            graph.add_edge(*_edge(graph, api, reverse, 0, neighbor))

        def remove(neighbor):
            graph.remove_edge(*_edge(graph, api, reverse, 0, neighbor))

        class Key(int):
            def __hash__(self):
                nonlocal fired
                if armed and not fired:
                    fired = True
                    calls.append(int(self))
                    if mutation == "grow-row":
                        add(4)
                    elif mutation == "replace-neighbor":
                        remove(2)
                        add(4)
                    else:
                        graph.remove_node(0)
                        if mutation == "replace-owner":
                            add(4)
                return int.__hash__(self)

        custom = Key(1)
        graph.add_nodes_from([0, custom, 2, 3, 4])
        for neighbor in (custom, 2, 3):
            add(neighbor)
        query = graph.reverse(copy=False) if reverse else graph
        armed = True
        try:
            result = getattr(module, api)(query, 0)
            observed = ("values", _ordered_result(result, api, int))
        except Exception as exc:
            observed = ("error", type(exc).__name__, exc.args)
        finally:
            armed = False
        return observed, calls, [(int(u), int(v)) for u, v in graph.edges()]

    expected = outcome(nx)
    assert expected[1] == [1]
    if mutation == "grow-row":
        assert expected[0] == (
            "error", "RuntimeError", ("dictionary changed size during iteration",)
        )
    assert outcome(fnx) == expected


@pytest.mark.parametrize("graph_type", ["DiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("api", _APIS)
def test_unweighted_paths_keep_already_seen_row_alias_callbacks(graph_type, reverse, api):
    def outcome(module):
        graph = getattr(module, graph_type)()
        armed = fired = False
        calls = []

        class Alias(int):
            def __hash__(self):
                nonlocal fired
                if armed and not fired:
                    fired = True
                    calls.append(int(self))
                    graph.add_edge(*_edge(graph, api, reverse, 2, 3))
                return int.__hash__(self)

        graph.add_nodes_from(range(4))
        for u, v in [(0, 1), (1, Alias(0)), (1, 2)]:
            graph.add_edge(*_edge(graph, api, reverse, u, v))
        query = graph.reverse(copy=False) if reverse else graph
        armed = True
        try:
            result = getattr(module, api)(query, 0)
        finally:
            armed = False
        return _ordered_result(result, api, int), calls

    expected = outcome(nx)
    assert expected[1] == [0]
    assert outcome(fnx) == expected


@pytest.mark.parametrize("graph_type", ["Graph", "DiGraph", "MultiGraph", "MultiDiGraph"])
@pytest.mark.parametrize("api", _APIS)
@pytest.mark.parametrize("trigger", [0, 1], ids=["endpoint", "discovered"])
def test_native_path_admission_declines_before_hashing(graph_type, api, trigger):
    graph = getattr(fnx, graph_type)()
    armed = False
    calls = []

    class Key(int):
        def __hash__(self):
            if armed:
                calls.append(int(self))
                raise AssertionError("native admission must not invoke node hashing")
            return int.__hash__(self)

    labels = list(range(3))
    labels[trigger] = Key(trigger)
    graph.add_nodes_from(labels)
    for u, v in zip(labels, labels[1:]):
        graph.add_edge(*_edge(graph, api, False, u, v))
    armed = True
    try:
        assert getattr(fnx._fnx, api)(
            graph, labels[0], cutoff=1, callback_safe=True
        ) is None
    finally:
        armed = False
    assert calls == []


@pytest.mark.parametrize("graph_type,reverse", _GRAPHS)
@pytest.mark.parametrize("api", _APIS)
@pytest.mark.parametrize("unreached", ["none", "isolated", "beyond-cutoff"])
def test_unweighted_path_admission_only_checks_reached_labels(
    graph_type, reverse, api, unreached, monkeypatch
):
    class Key(int):
        pass

    graph = getattr(fnx, graph_type)()
    labels = [0, 1, 2, Key(3) if unreached == "beyond-cutoff" else 3]
    graph.add_nodes_from(labels)
    for u, v in zip(labels, labels[1:]):
        graph.add_edge(*_edge(graph, api, reverse, u, v))
    if unreached == "isolated":
        graph.add_node(Key(4))
    query = graph.reverse(copy=False) if reverse else graph
    raw_name = "_raw_" + api
    if reverse:
        raw_name = "_bfs_edges_raw"
    elif api == "single_target_shortest_path_length" and not graph.is_directed():
        raw_name = "_raw_single_source_shortest_path_length"
    namespace = getattr(fnx, api).__globals__
    original = namespace[raw_name]
    admissions = []

    def native(*args, **kwargs):
        result = original(*args, **kwargs)
        admissions.append((kwargs.get("callback_safe"), result is not None))
        return result

    monkeypatch.setitem(namespace, raw_name, native)
    result = getattr(fnx, api)(query, 0, cutoff=1)
    expected = (
        {0: 0, 1: 1} if api.endswith("_length")
        else {0: [0], 1: [1, 0]} if api.startswith("single_target_")
        else {0: [0], 1: [0, 1]}
    )
    assert result == expected
    assert admissions == [(True, True)]


@pytest.mark.parametrize("graph_type,reverse", _GRAPHS)
@pytest.mark.parametrize("api", _APIS)
def test_unweighted_paths_preserve_the_callers_numeric_endpoint(graph_type, reverse, api):
    for module in (nx, fnx):
        graph = getattr(module, graph_type)()
        graph.add_nodes_from([1, 2, 3])
        for u, v in [(1, 2), (2, 3)]:
            graph.add_edge(*_edge(graph, api, reverse, u, v))
        query = graph.reverse(copy=False) if reverse else graph
        endpoint = float("1.0")
        result = getattr(module, api)(query, endpoint)
        assert next(iter(result)) is endpoint
        if not api.endswith("_length"):
            index = -1 if api.startswith("single_target_") else 0
            assert all(path[index] is endpoint for path in result.values())
