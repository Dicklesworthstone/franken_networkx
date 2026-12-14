"""Read DOT and Pydot graphs into FrankenNetworkX graph storage.

Pydot supplies the DOT parser. Graph construction belongs to this module;
layout and export helpers retain their existing NetworkX implementations.
"""

from networkx.drawing.nx_pydot import (
    graphviz_layout,
    pydot_layout,
    to_pydot,
    write_dot,
)
from networkx.utils import open_file

__all__ = [
    "write_dot",
    "read_dot",
    "graphviz_layout",
    "pydot_layout",
    "to_pydot",
    "from_pydot",
]


def from_pydot(P, *, backend=None, **backend_kwargs):
    """Construct an owned graph from a Pydot graph.

    Directedness and strictness select the graph class. Pydot's strings,
    quoted attribute values, explicit edge keys, and default dictionaries
    retain the same interpretation as NetworkX's Pydot importer.
    """
    import franken_networkx as fnx

    fnx._validate_backend_dispatch_keywords("from_pydot", backend, backend_kwargs)
    try:
        strict = P.get_strict()
    except TypeError:
        # Pydot 3 requires this unused argument; Pydot 4 removed it.
        strict = P.get_strict(None)

    if P.get_type() == "graph":
        graph = fnx.Graph() if strict else fnx.MultiGraph()
    else:
        graph = fnx.DiGraph() if strict else fnx.MultiDiGraph()

    name = P.get_name().strip('"')
    if name:
        graph.name = name

    for node in P.get_node_list():
        label = node.get_name().strip('"')
        if label in ("node", "graph", "edge"):
            continue
        graph.add_node(label, **node.get_attributes())

    for edge in P.get_edge_list():
        source = edge.get_source()
        target = edge.get_destination()
        attributes = edge.get_attributes()
        if isinstance(source, str):
            sources = [source.strip('"')]
        else:
            sources = [node.strip('"') for node in source["nodes"]]
        if isinstance(target, str):
            targets = [target.strip('"')]
        else:
            targets = [node.strip('"') for node in target["nodes"]]
        for source_node in sources:
            for target_node in targets:
                # On multigraphs a DOT "key" attribute selects the parallel
                # edge key. On simple graphs it remains ordinary edge data.
                graph.add_edge(source_node, target_node, **attributes)

    attributes = P.get_attributes()
    if attributes:
        graph.graph["graph"] = attributes
    try:
        graph.graph["node"] = P.get_node_defaults()[0]
    except (IndexError, TypeError):
        pass
    try:
        graph.graph["edge"] = P.get_edge_defaults()[0]
    except (IndexError, TypeError):
        pass
    return graph


@open_file(0, mode="r")
def read_dot(path, *, backend=None, **backend_kwargs):
    """Read the first graph in a DOT text file or caller-owned text stream.

    Additional graphs in the same document are ignored, matching NetworkX.
    Pydot remains an optional dependency and is imported only when parsing.
    """
    import franken_networkx as fnx
    import pydot

    fnx._validate_backend_dispatch_keywords("read_dot", backend, backend_kwargs)
    graphs = pydot.graph_from_dot_data(path.read())
    return from_pydot(graphs[0])
