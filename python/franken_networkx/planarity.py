"""FrankenNetworkX planarity submodule.

Re-exports the upstream ``networkx.algorithms.planarity`` surface so
existing ``franken_networkx.planarity.*`` call sites keep working, but
overrides specific functions with fnx-native implementations that return
fnx graph types instead of NetworkX graphs.

Current native overrides:
- ``is_planar`` — fnx-native predicate
- ``check_planarity`` — fnx-native predicate/certificate wrapper
- ``check_planarity_recursive`` — native certificates with NetworkX result types
- ``get_counterexample`` — returns fnx.Graph
- ``get_counterexample_recursive`` — returns fnx.Graph
"""

from __future__ import annotations

from networkx.algorithms.planarity import *  # noqa: F401,F403
import networkx.algorithms.planarity as _nx_planarity

import franken_networkx as _fnx
from franken_networkx import _fnx as _native_fnx
from franken_networkx.readwrite import _from_nx_graph

# NetworkX exposes the recursive variant only in this namespace, outside
# __all__. Keep that surface while routing its certificate through the same
# owned implementation as the iterative entry point.

__all__ = list(
    getattr(
        _nx_planarity,
        "__all__",
        ("check_planarity", "is_planar", "PlanarEmbedding"),
    )
)


def is_planar(G, *, backend=None, **backend_kwargs):
    """Returns True if and only if graph ``G`` is planar."""
    _fnx._validate_backend_dispatch_keywords("is_planar", backend, backend_kwargs)
    return _fnx.is_planar(G)


def check_planarity(G, counterexample=False, *, backend=None, **backend_kwargs):
    """Check if a graph is planar and return a certificate."""
    _fnx._validate_backend_dispatch_keywords(
        "check_planarity",
        backend,
        backend_kwargs,
    )
    return _fnx.check_planarity(G, counterexample=counterexample)


def check_planarity_recursive(
    G, counterexample=False, *, backend=None, **backend_kwargs
):
    """Check planarity through the native certificate implementation.

    The recursive namespace entry retains its existing NetworkX certificate
    types. Planar embeddings pass through unchanged; only a nonplanar native
    counterexample needs conversion.
    """
    _fnx._validate_backend_dispatch_keywords(
        "check_planarity_recursive", backend, backend_kwargs
    )
    planar, certificate = _fnx._check_planarity_certificate(
        G, counterexample=counterexample, recursive=True
    )
    if not planar and certificate is not None:
        from franken_networkx.backend import _fnx_to_nx

        certificate = _fnx_to_nx(certificate)
    return planar, certificate


def get_counterexample(G, *, backend=None, **backend_kwargs):
    """Obtains a Kuratowski subgraph.

    Uses native Kuratowski subgraph extraction when G is an fnx Graph,
    falling back to networkx for other types.
    """
    _fnx._validate_backend_dispatch_keywords("get_counterexample", backend, backend_kwargs)
    if isinstance(G, (_fnx.Graph, _fnx.DiGraph, _fnx.MultiGraph, _fnx.MultiDiGraph)):
        cex = _native_fnx.kuratowski_subgraph(G)
        if cex is None:
            raise _fnx.NetworkXException("G is planar - no counter example.")
        return cex
    nx_result = _nx_planarity.get_counterexample(G)
    return _from_nx_graph(nx_result)


def get_counterexample_recursive(G, *, backend=None, **backend_kwargs):
    """Recursive version of get_counterexample.

    Uses native Kuratowski subgraph extraction when G is an fnx Graph,
    falling back to networkx for other types.
    """
    _fnx._validate_backend_dispatch_keywords("get_counterexample_recursive", backend, backend_kwargs)
    if isinstance(G, (_fnx.Graph, _fnx.DiGraph, _fnx.MultiGraph, _fnx.MultiDiGraph)):
        cex = _native_fnx.kuratowski_subgraph(G)
        if cex is None:
            raise _fnx.NetworkXException("G is planar - no counter example.")
        return cex
    nx_result = _nx_planarity.get_counterexample_recursive(G)
    return _from_nx_graph(nx_result)
