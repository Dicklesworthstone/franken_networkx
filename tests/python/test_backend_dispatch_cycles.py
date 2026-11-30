"""The documented drop-in backend mode must not dispatch into itself.

``nx.config.backend_priority = ["franken_networkx"]`` is the headline usage in
the README, and it turns every registered entry of
``backend._SUPPORTED_ALGORITHMS`` into a dispatch target. Two ways that becomes
an infinite loop, both of which shipped (br-r37-c1-egjfn):

* a registered fnx function whose networkx fallback is called WITHOUT
  ``backend="networkx"`` — nx routes the fallback straight back into fnx
  (``louvain_communities``);
* a registration whose "implementation" IS networkx's ``@_dispatchable`` of the
  same name, so the cycle contains no fnx frame at all
  (``max_clique``, ``maximum_independent_set``, ``clique_removal``).

The second kind requires owned implementations rather than upstream dispatcher
objects. The clique family now has those implementations; explicit and automatic
backend cases below retain the original recursion guard while checking that no
upstream approximation implementation is entered.
"""

from __future__ import annotations

import types

import networkx as nx
import pytest

import franken_networkx as fnx
from franken_networkx.backend import _SUPPORTED_ALGORITHMS

# The four names that recursed before br-r37-c1-egjfn. Kept explicit so a
# regression names its victim instead of failing somewhere in the sweep.
_PREVIOUSLY_RECURSING = [
    "louvain_communities",
    "max_clique",
    "maximum_independent_set",
    "clique_removal",
]

_NX_NAMESPACES = [
    nx,
    nx.algorithms.approximation,
    nx.algorithms.community,
]


def _set_backend_priority(names):
    """Set nx's algo dispatch order.

    ``nx.config.backend_priority`` accepts a plain list on assignment (the
    spelling the README documents) but reads back as a ``BackendPriorities``
    struct, so round-tripping it through ``list()`` yields its field names and
    fails on the way back in. ``.algos`` is the field the assignment writes.
    """
    nx.config.backend_priority.algos = list(names)


@pytest.fixture
def backend_priority():
    """Run the body with fnx installed as nx's preferred backend."""
    previous = list(nx.config.backend_priority.algos)
    _set_backend_priority(["franken_networkx"])
    try:
        yield
    finally:
        _set_backend_priority(previous)


def _networkx_twin(name):
    """Return networkx's own object of this name, if it has one."""
    for namespace in _NX_NAMESPACES:
        candidate = getattr(namespace, name, None)
        if candidate is not None:
            return candidate
    return None


def test_no_registration_is_the_networkx_dispatchable_itself():
    """A registration may not name nx's own dispatchable of the same algorithm.

    That is not an implementation, it is a cycle: nx dispatches the name to this
    backend, this backend calls nx's dispatchable, and nx dispatches it again.
    """
    cycles = []
    for name, implementation in sorted(_SUPPORTED_ALGORITHMS.items()):
        twin = _networkx_twin(name)
        if twin is not None and implementation is twin:
            cycles.append(name)
    assert cycles == [], (
        "these registrations dispatch to themselves via networkx and will "
        f"recurse under backend_priority: {cycles}"
    )


@pytest.mark.parametrize("name", _PREVIOUSLY_RECURSING)
def test_previously_recursing_algorithms_terminate(name, backend_priority):
    """Each of the four historical offenders returns instead of recursing."""
    graph = nx.path_graph(7)
    if name == "louvain_communities":
        result = fnx.community.louvain_communities(graph, seed=7)
    else:
        result = getattr(nx.algorithms.approximation, name)(graph)
    assert result is not None


@pytest.mark.parametrize("name", _PREVIOUSLY_RECURSING)
def test_previously_recursing_algorithms_match_networkx(name, backend_priority):
    """...and returns exactly what networkx alone returns, on both graph types."""
    nx_graph = nx.path_graph(7)
    fnx_graph = fnx.path_graph(7)

    previous = list(nx.config.backend_priority.algos)
    _set_backend_priority([])
    try:
        if name == "louvain_communities":
            expected = nx.community.louvain_communities(nx_graph, seed=7)
        else:
            expected = getattr(nx.algorithms.approximation, name)(nx_graph)
    finally:
        _set_backend_priority(previous)

    if name == "louvain_communities":
        assert fnx.community.louvain_communities(nx_graph, seed=7) == expected
        assert fnx.community.louvain_communities(fnx_graph, seed=7) == expected
    else:
        function = getattr(nx.algorithms.approximation, name)
        assert function(nx_graph) == expected
        assert function(fnx_graph) == expected


def test_louvain_networkx_fallback_pins_the_backend():
    """The fallback in ``community.louvain_communities`` must stay pinned.

    The native kernel declines Fraction weights (networkx keeps their exact
    arithmetic), so this call reaches the networkx fallback; unpinned it would
    re-enter fnx.
    """
    from fractions import Fraction

    import franken_networkx.community as fnx_community

    weighted = fnx.Graph()
    weighted.add_edge("a", "b", weight=Fraction(1))
    weighted.add_edge("b", "c", weight=Fraction(2))
    weighted.add_edge("c", "a", weight=Fraction(3, 2))

    reference = fnx_community._nx_community.louvain_communities
    fallbacks = []

    def counting(*args, **kwargs):
        fallbacks.append(kwargs.get("backend"))
        return reference(*args, **kwargs)

    previous = list(nx.config.backend_priority.algos)
    _set_backend_priority(["franken_networkx"])
    fnx_community._nx_community.louvain_communities = counting
    try:
        communities = fnx.community.louvain_communities(weighted, seed=7)
    finally:
        fnx_community._nx_community.louvain_communities = reference
        _set_backend_priority(previous)

    assert fallbacks == ["networkx"]
    assert {frozenset(community) for community in communities} == {
        frozenset({"a", "b", "c"})
    }


def _multi_argument_probes():
    """Concrete calls for registered algorithms the one-argument sweep skips.

    The sweep calls every entry with a single graph, so 271 of the 313
    registrations raise on arity and are skipped — a blind spot exactly where a
    louvain-shaped unpinned fallback could hide. These are the registered names
    that delegate into networkx WITHOUT ``backend="networkx"`` (found by walking
    the package AST), each given real arguments. All of them are expected to
    terminate: being unpinned is necessary for the louvain cycle but not
    sufficient, and nothing here should be "fixed" by adding pins on spec.
    """
    path = fnx.path_graph(6)
    dag = fnx.DiGraph([(0, 1), (1, 2), (2, 3)])
    dense = fnx.complete_graph(6)
    return [
        ("bfs_tree", lambda: fnx.traversal.bfs_tree(path, 0)),
        ("dfs_tree", lambda: fnx.traversal.dfs_tree(path, 0)),
        ("transitive_closure", lambda: fnx.dag.transitive_closure(dag)),
        ("transitive_reduction", lambda: fnx.dag.transitive_reduction(dag)),
        ("contracted_nodes", lambda: fnx.minors.contracted_nodes(path, 0, 1)),
        ("contracted_edge", lambda: fnx.minors.contracted_edge(path, (0, 1))),
        ("identified_nodes", lambda: fnx.minors.identified_nodes(path, 0, 1)),
        ("greedy_color", lambda: fnx.greedy_color(path)),
        ("intersection", lambda: fnx.intersection(path, fnx.path_graph(6))),
        ("union", lambda: fnx.union(fnx.Graph([(0, 1)]), fnx.Graph([(2, 3)]))),
        ("shortest_path", lambda: fnx.shortest_path(path, 0, 5)),
        ("maximum_spanning_tree", lambda: fnx.maximum_spanning_tree(path)),
        ("minimum_spanning_edges", lambda: list(fnx.minimum_spanning_edges(path))),
        ("chordal_graph_cliques", lambda: list(fnx.chordal_graph_cliques(dense))),
        (
            "complete_bipartite_graph",
            lambda: fnx.bipartite.complete_bipartite_graph(2, 3),
        ),
    ]


@pytest.mark.parametrize("name", [probe[0] for probe in _multi_argument_probes()])
def test_multi_argument_delegations_terminate(name, backend_priority):
    """The arity-skipped half of the table terminates too."""
    call = dict(_multi_argument_probes())[name]
    assert call() is not None


@pytest.mark.slow
def test_no_dispatchable_algorithm_recurses(backend_priority):
    """Sweep every registered algorithm; none may exhaust the stack.

    Arity and semantics vary wildly across the table, so a call that raises for
    any other reason is not evidence of anything and is skipped. What is being
    asserted is narrow and exact: no registered name blows the stack.
    """
    probes = (nx.path_graph(5), nx.DiGraph([(0, 1), (1, 2)]))
    recursed = []
    exercised = 0

    for name, function in sorted(_SUPPORTED_ALGORITHMS.items()):
        for graph in probes:
            try:
                result = function(graph)
                if isinstance(result, types.GeneratorType):
                    list(result)
            except RecursionError:
                recursed.append(name)
                break
            except Exception:  # noqa: BLE001 - wrong arity/semantics, not a cycle
                continue
            else:
                exercised += 1
                break

    assert recursed == [], f"dispatch cycles under backend_priority: {recursed}"
    # Guard the guard: if the table stopped being callable this way the sweep
    # would pass while proving nothing.
    assert exercised >= 150, f"only {exercised} algorithms actually ran"


_OWNED_APPROXIMATION_NAMES = (
    "ramsey_R2", "clique_removal", "maximum_independent_set", "max_clique",
    "treewidth_min_degree", "treewidth_min_fill_in", "steiner_tree", "metric_closure",
)
_RAMSEY_NAMES = _OWNED_APPROXIMATION_NAMES[:4]
_APPROXIMATION_SHAPES = ("empty", "single", "path", "cycle", "disconnected")


def _approximation_graph(shape):
    graph = nx.Graph()
    if shape == "empty":
        return graph
    graph.add_nodes_from(range(1 if shape == "single" else 7))
    if shape == "path":
        graph.add_edges_from((node, node + 1) for node in range(6))
    elif shape == "cycle":
        graph.add_edges_from((node, (node + 1) % 7) for node in range(7))
    elif shape == "disconnected":
        graph.add_edges_from([(0, 1), (1, 2), (2, 0), (3, 4)])
    return graph


def _approximation_input(graph, route, monkeypatch):
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    if route == "warm":
        nx.relabel_nodes(graph, {}, backend="franken_networkx")
        assert graph.__networkx_cache__["backends"]["franken_networkx"]
    if route == "native":
        return getattr(fnx, type(graph).__name__)(graph)
    return graph


def _approximation_graph_signature(graph):
    edges = (
        graph.edges(keys=True, data=True)
        if graph.is_multigraph() else graph.edges(data=True)
    )
    return (
        graph.is_directed(), graph.is_multigraph(),
        list(graph.nodes(data=True)), list(edges), dict(graph.graph),
    )


def _approximation_result_signature(result):
    if hasattr(result, "is_multigraph"):
        return _approximation_graph_signature(result)
    if isinstance(result, tuple) and len(result) == 2 and hasattr(result[1], "is_multigraph"):
        return result[0], _approximation_graph_signature(result[1])
    return result


def _assert_ramsey_witnesses(name, result, graph):
    from itertools import combinations

    cliques, independent_sets = [], []
    if name == "ramsey_R2":
        cliques, independent_sets = [result[0]], [result[1]]
    elif name == "clique_removal":
        independent_sets, cliques = [result[0]], result[1]
        assert set().union(*cliques) == set(graph)
        assert sum(map(len, cliques)) == len(graph)
    elif name == "max_clique":
        cliques = [result]
    else:
        independent_sets = [result]
    for clique in cliques:
        assert clique <= set(graph)
        assert all(graph.has_edge(u, v) for u, v in combinations(clique, 2))
    for independent in independent_sets:
        assert independent <= set(graph)
        assert all(not graph.has_edge(u, v) for u, v in combinations(independent, 2))


def _assert_tree_decomposition(graph, width, tree):
    bags = list(tree)
    assert tree.__networkx_backend__ == "franken_networkx"
    assert tree.number_of_edges() == len(bags) - 1
    assert set().union(*bags) == set(graph)
    assert width == max(map(len, bags)) - 1
    assert all(any(u in bag and v in bag for bag in bags) for u, v in graph.edges())
    for node in graph:
        containing = {bag for bag in bags if node in bag}
        reached = {next(iter(containing))}
        pending = list(reached)
        while pending:
            bag = pending.pop()
            for neighbor in tree[bag]:
                if neighbor in containing and neighbor not in reached:
                    reached.add(neighbor)
                    pending.append(neighbor)
        assert reached == containing


@pytest.mark.parametrize("name", _OWNED_APPROXIMATION_NAMES)
def test_owned_approximation_metadata_advertises_backend_implementation(name):
    from fnx_backend_info import get_backend_info as package_info
    from franken_networkx.backend import get_backend_info, backend_interface

    assert name in package_info()["functions"]
    assert name in get_backend_info()["functions"]
    assert _SUPPORTED_ALGORITHMS[name] is not getattr(nx.approximation, name)
    arguments = (nx.path_graph(3), [0, 2]) if name == "steiner_tree" else (nx.path_graph(3),)
    assert backend_interface.can_run(name, arguments, {})
    assert not backend_interface.can_run(name, (), {})


@pytest.mark.parametrize("name", _RAMSEY_NAMES)
@pytest.mark.parametrize("shape", _APPROXIMATION_SHAPES)
@pytest.mark.parametrize("route", ["cold", "warm", "native"])
def test_owned_ramsey_backend_matches_reference_and_valid_witnesses(name, shape, route, monkeypatch):
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    source = _approximation_graph(shape)
    algorithm = getattr(nx.approximation, name)
    expected = algorithm(source, backend="networkx")
    graph = _approximation_input(source, route, monkeypatch)
    before = _approximation_graph_signature(graph)
    result = algorithm(graph, backend="franken_networkx")
    assert result == expected
    _assert_ramsey_witnesses(name, result, graph)
    assert _approximation_graph_signature(graph) == before


@pytest.mark.parametrize("name", ["treewidth_min_degree", "treewidth_min_fill_in"])
@pytest.mark.parametrize("shape", _APPROXIMATION_SHAPES)
@pytest.mark.parametrize("route", ["cold", "warm", "native"])
def test_owned_treewidth_backend_preserves_decomposition(name, shape, route, monkeypatch):
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    source = _approximation_graph(shape)
    algorithm = getattr(nx.approximation, name)
    expected = algorithm(source, backend="networkx")
    graph = _approximation_input(source, route, monkeypatch)
    before = _approximation_graph_signature(graph)
    width, tree = algorithm(graph, backend="franken_networkx")
    assert _approximation_result_signature((width, tree)) == _approximation_result_signature(expected)
    _assert_tree_decomposition(graph, width, tree)
    assert _approximation_graph_signature(graph) == before


def _weighted_approximation_graph(kind):
    graph = getattr(nx, kind)()
    graph.graph["payload"] = []
    graph.add_nodes_from((node, {"payload": []}) for node in range(5))
    for u, v, cost in [(0, 1, 2), (1, 2, 3), (2, 3, 5), (3, 4, 7), (0, 4, 31), (1, 4, 19)]:
        graph.add_edge(u, v, cost=cost, payload=[])
        if graph.is_multigraph():
            graph.add_edge(u, v, key="expensive", cost=cost + 50, payload=[])
    return graph


@pytest.mark.parametrize("method", ["kou", "mehlhorn"])
@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", ["cold", "warm", "native"])
def test_owned_steiner_backend_keeps_selected_weights_and_metadata(method, kind, route, monkeypatch):
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    source = _weighted_approximation_graph(kind)
    terminals = [0, 2, 4]
    expected = nx.approximation.steiner_tree(
        source, terminals, weight="cost", method=method, backend="networkx"
    )
    graph = _approximation_input(source, route, monkeypatch)
    before = _approximation_graph_signature(graph)
    result = nx.approximation.steiner_tree(
        graph, terminals, weight="cost", method=method, backend="franken_networkx"
    )
    assert result.__networkx_backend__ == "franken_networkx"
    assert _approximation_graph_signature(result) == _approximation_graph_signature(expected)
    assert set(terminals) <= set(result)
    assert result.graph["payload"] is graph.graph["payload"]
    for node in result:
        assert result.nodes[node]["payload"] is graph.nodes[node]["payload"]
    assert _approximation_graph_signature(graph) == before


@pytest.mark.parametrize("kind", ["Graph", "MultiGraph"])
@pytest.mark.parametrize("route", ["cold", "warm", "native"])
@pytest.mark.filterwarnings("ignore:metric_closure is deprecated:DeprecationWarning")
def test_owned_metric_closure_backend_keeps_distances_and_path_witnesses(kind, route, monkeypatch):
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    source = _weighted_approximation_graph(kind)
    expected = nx.approximation.metric_closure(source, weight="cost", backend="networkx")
    graph = _approximation_input(source, route, monkeypatch)
    result = nx.approximation.metric_closure(graph, weight="cost", backend="franken_networkx")
    assert result.__networkx_backend__ == "franken_networkx"
    assert _approximation_graph_signature(result) == _approximation_graph_signature(expected)
    for u, v, attrs in result.edges(data=True):
        assert attrs["path"][0] == u and attrs["path"][-1] == v
        assert attrs["distance"] == nx.dijkstra_path_length(
            source, u, v, weight="cost", backend="networkx"
        )


@pytest.mark.parametrize("name", _OWNED_APPROXIMATION_NAMES)
@pytest.mark.filterwarnings("ignore:metric_closure is deprecated:DeprecationWarning")
def test_automatic_approximation_dispatch_never_calls_upstream_implementations(name, monkeypatch):
    from functools import wraps
    from importlib import import_module

    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    graph = _weighted_approximation_graph("Graph")
    arguments = (graph, [0, 4]) if name == "steiner_tree" else (graph,)
    keywords = {"weight": "cost"} if name in ("steiner_tree", "metric_closure") else {}
    public_call = getattr(nx.approximation, name)
    expected = public_call(*arguments, **keywords, backend="networkx")
    owned = _SUPPORTED_ALGORITHMS[name]
    received = []

    @wraps(owned)
    def observe(*args, **kwargs):
        received.append(args[0])
        return owned(*args, **kwargs)

    def upstream_forbidden(*args, **kwargs):
        pytest.fail("Owned approximation backend re-entered an upstream implementation")

    monkeypatch.setitem(_SUPPORTED_ALGORITHMS, name, observe)
    for module_name in ("clique", "ramsey", "treewidth", "steinertree"):
        module = import_module("networkx.algorithms.approximation." + module_name)
        for blocked in _OWNED_APPROXIMATION_NAMES:
            if hasattr(module, blocked):
                monkeypatch.setattr(module, blocked, upstream_forbidden)
    for blocked in _OWNED_APPROXIMATION_NAMES:
        monkeypatch.setattr(nx.approximation, blocked, upstream_forbidden)
    monkeypatch.setattr(nx.config.backend_priority, "algos", ["franken_networkx"])
    monkeypatch.setattr(nx.config, "fallback_to_nx", False)
    result = public_call(*arguments, **keywords)
    assert len(received) == 1
    assert _approximation_result_signature(result) == _approximation_result_signature(expected)


@pytest.mark.parametrize("name,kind", [
    (name, kind)
    for name in _OWNED_APPROXIMATION_NAMES
    for kind in (("DiGraph",) if name in ("steiner_tree", "metric_closure") else ("DiGraph", "MultiGraph"))
])
def test_owned_approximation_backend_keeps_graph_contract_errors(name, kind):
    from franken_networkx.backend import backend_interface

    source = getattr(nx, kind)([(0, 1)])
    arguments = ([0, 1],) if name == "steiner_tree" else ()
    with pytest.raises(nx.NetworkXNotImplemented) as expected:
        getattr(nx.approximation, name)(source, *arguments, backend="networkx")
    graph = getattr(fnx, kind)([(0, 1)])
    with pytest.raises(nx.NetworkXNotImplemented) as actual:
        getattr(backend_interface, name)(graph, *arguments)
    assert actual.value.args == expected.value.args


@pytest.mark.parametrize("name", _RAMSEY_NAMES)
def test_ramsey_backend_keeps_changed_view_after_conversion_cache(name, monkeypatch):
    monkeypatch.setattr(nx.config.backend_priority, "algos", [])
    monkeypatch.setattr(nx.config, "cache_converted_graphs", True)
    graph = nx.Graph([(0, 1), (1, 2), (2, 3), (3, 4), (4, 0)])
    hidden = set()
    view = nx.subgraph_view(graph, filter_node=lambda node: node not in hidden)
    nx.relabel_nodes(view, {}, backend="franken_networkx")
    assert view.__networkx_cache__["backends"]["franken_networkx"]
    hidden.update((1, 3))
    algorithm = getattr(nx.approximation, name)
    expected = algorithm(view, backend="networkx")
    actual = algorithm(view, backend="franken_networkx")
    assert actual == expected
    _assert_ramsey_witnesses(name, actual, view)
    assert not view.__networkx_cache__.get("backends")
