"""NetworkX backend dispatch interface.

When installed alongside NetworkX 3.0+, FrankenNetworkX can accelerate
supported algorithms transparently via the backend dispatch protocol.

Usage::

    import networkx as nx
    nx.config.backend_priority = ["franken_networkx"]
    # All supported algorithms now dispatch to Rust.
"""

import logging
import inspect
import weakref
from contextvars import ContextVar

from networkx import (
    DiGraph as _NetworkXDiGraph,
    Graph as _NetworkXGraph,
    MultiDiGraph as _NetworkXMultiDiGraph,
    MultiGraph as _NetworkXMultiGraph,
)
from networkx.classes import reportviews as _networkx_reportviews

import franken_networkx as fnx
from franken_networkx.drawing import nx_pydot as _fnx_pydot

# br-r37-c1-xykjs: bulk native adjacency+attrs dump for the _fnx_to_nx parity
# conversion — one PyO3 crossing instead of per-edge AtlasView access.
try:
    from franken_networkx._fnx import (
        fnx_to_nx_adjacency as _native_fnx_to_nx_adjacency,
    )
except ImportError:  # pragma: no cover — defensive for partial builds
    _native_fnx_to_nx_adjacency = None
try:
    from franken_networkx._fnx import (
        graph_has_any_attrs as _native_graph_has_any_attrs,
    )
except ImportError:  # pragma: no cover — defensive for partial builds
    _native_graph_has_any_attrs = None

from franken_networkx._fnx import (
    nx_adjacency_edge_batch as _native_nx_adjacency_edge_batch,
)

log = logging.getLogger("franken_networkx.backend")

# should_run's ski-rental thresholds (sfq4w.2): k = ceil(B / (r - w)), the calls
# on one unmutated graph after which converting it pays off, where B is one
# conversion, r networkx's time per call and w fnx's once converted. Measured
# 2026-09-24 on a 20k-node / 80k-edge Barabasi-Albert graph (weighted for
# dijkstra, an oriented copy for the directed kernels). None: fnx is not faster
# once converted, so these calls never pay for a conversion. Anything absent
# converts on first use (heavier kernels, where one call recovers the cost).
_CONVERT_AFTER_USES = {
    "bfs_edges": 13,
    "bfs_tree": 3,
    "dfs_edges": 6,
    "dfs_preorder_nodes": 5,
    "number_connected_components": 10,
    "is_connected": 11,
    "node_connected_component": 12,
    "single_source_shortest_path_length": 8,
    "single_source_shortest_path": 144,
    "has_path": None,
    "single_source_dijkstra_path_length": 5,
    "pagerank": 3,
    "degree_centrality": 50,
    "core_number": 2,
    "descendants": 8,
    # Also dispatched from inside networkx's own pagerank and other matrix
    # routines: without an entry, a declined pagerank converted anyway.
    "to_scipy_sparse_array": 4,
}
_RENT_KEY = "franken_networkx: conversion rent"

# Component iterators are part of the owned live-input surface below.
_COMPONENT_ITERATORS = frozenset(
    {
        "connected_components",
        "weakly_connected_components",
        "strongly_connected_components",
        "kosaraju_strongly_connected_components",
        "biconnected_components",
        "biconnected_component_edges",
        "articulation_points",
    }
)
_COMPONENT_SCALAR_ALGORITHMS = frozenset(
    {
        "is_connected", "number_connected_components",
        "is_strongly_connected", "number_strongly_connected_components",
        "is_weakly_connected", "number_weakly_connected_components",
    }
)
_COMPONENT_QUERY_ALGORITHMS = _COMPONENT_SCALAR_ALGORITHMS | frozenset(
    {"node_connected_component", "is_biconnected"}
)
_COMMUNITY_ITERATOR_ALGORITHMS = frozenset(
    {
        "asyn_lpa_communities",
        "fast_label_propagation_communities",
        "girvan_newman",
        "k_clique_communities",
        "leiden_partitions",
        "louvain_partitions",
    }
)
_BETWEENNESS_INPUT_ALGORITHMS = frozenset(
    {"betweenness_centrality", "edge_betweenness_centrality"}
)
_SUBSET_BETWEENNESS_INPUT_ALGORITHMS = frozenset(
    {"betweenness_centrality_subset", "edge_betweenness_centrality_subset"}
)
_CONNECTIVITY_BATCH_INPUT_ALGORITHMS = frozenset(
    {"all_pairs_node_connectivity", "average_node_connectivity", "gomory_hu_tree"}
)
_LOCAL_CONNECTIVITY_ALGORITHMS = frozenset(
    {
        "local_node_connectivity", "local_edge_connectivity",
        "minimum_st_node_cut", "minimum_st_edge_cut",
    }
)
_RESILIENCE_ALGORITHMS = frozenset(
    {
        "is_k_edge_connected", "k_edge_components", "k_edge_subgraphs",
        "k_edge_augmentation", "k_components", "all_node_cuts",
        "bridge_components", "is_locally_k_edge_connected",
        "build_auxiliary_node_connectivity", "build_auxiliary_edge_connectivity",
    }
)
_LEIDEN_ALGORITHMS = frozenset({"leiden_communities", "leiden_partitions"})
_LOAD_PERCOLATION_ALGORITHMS = frozenset(
    {"newman_betweenness_centrality", "edge_load_centrality", "percolation_centrality"}
)
_ASSORTATIVITY_INPUT_ALGORITHMS = frozenset(
    {
        "node_attribute_xy", "node_degree_xy",
        "attribute_mixing_dict", "attribute_mixing_matrix",
        "degree_mixing_dict", "degree_mixing_matrix",
        "attribute_assortativity_coefficient", "numeric_assortativity_coefficient",
        "degree_assortativity_coefficient", "degree_pearson_correlation_coefficient",
    }
)
_CLUSTERING_INPUT_ALGORITHMS = frozenset(
    {
        "clustering", "average_clustering", "triangles", "transitivity",
        "generalized_degree", "square_clustering",
    }
)
# Core decomposition graph restrictions are part of the algorithm contract.
_CORE_DECOMPOSITION_ALGORITHMS = frozenset(
    {"core_number", "k_core", "k_shell", "k_crust", "k_corona", "k_truss", "onion_layers"}
)
_RAMSEY_APPROXIMATION_ALGORITHMS = frozenset(
    {"ramsey_R2", "clique_removal", "maximum_independent_set", "max_clique"}
)
_APPROXIMATION_BACKEND_ALGORITHMS = _RAMSEY_APPROXIMATION_ALGORITHMS | {
    "treewidth_min_degree", "treewidth_min_fill_in", "steiner_tree", "metric_closure",
}
_D_SEPARATION_ALGORITHMS = frozenset(
    {"is_d_separator", "is_minimal_d_separator", "find_minimal_d_separator"}
)
_PLANARITY_CERTIFICATE_ALGORITHMS = frozenset(
    {"check_planarity", "check_planarity_recursive"}
)
_BIPARTITE_MATCHING_ALGORITHMS = frozenset(
    {
        "hopcroft_karp_matching", "eppstein_matching", "to_vertex_cover",
        "minimum_weight_full_matching",
    }
)
_MATCHING_PREDICATE_ALGORITHMS = frozenset(
    {"is_matching", "is_maximal_matching", "is_perfect_matching"}
)
_WEIGHTED_MATCHING_ALGORITHMS = frozenset(
    {"max_weight_matching", "min_weight_matching"}
)
_BIPARTITE_PROJECTION_ALGORITHMS = frozenset(
    {
        "projected_graph", "weighted_projected_graph",
        "collaboration_weighted_projected_graph", "generic_weighted_projected_graph",
        "overlap_weighted_projected_graph",
    }
)
_RESIDUAL_FLOW_ALGORITHMS = frozenset(
    {
        "edmonds_karp", "dinitz", "shortest_augmenting_path",
        "preflow_push", "boykov_kolmogorov",
    }
)
_DEGREE_CENTRALITY_ALGORITHMS = frozenset(
    {"degree_centrality", "in_degree_centrality", "out_degree_centrality"}
)
_EXTENDED_TRAVERSAL_ALGORITHMS = frozenset(
    {
        "generic_bfs_edges", "bfs_labeled_edges", "dfs_labeled_edges",
        "bfs_beam_edges", "chain_decomposition",
    }
)
_LINK_PREDICTION_ALGORITHMS = frozenset(
    {
        "jaccard_coefficient", "adamic_adar_index",
        "resource_allocation_index", "preferential_attachment",
        "cn_soundarajan_hopcroft", "ra_index_soundarajan_hopcroft",
        "within_inter_cluster", "common_neighbor_centrality",
    }
)
_LAPLACIAN_QUERY_ALGORITHMS = frozenset(
    {
        "algebraic_connectivity", "fiedler_vector", "spectral_ordering", "spectral_bisection",
        "effective_graph_resistance", "resistance_distance", "kemeny_constant",
    }
)
_LOWEST_COMMON_ANCESTOR_ALGORITHMS = frozenset(
    {
        "lowest_common_ancestor", "all_pairs_lowest_common_ancestor",
        "tree_all_pairs_lowest_common_ancestor",
    }
)
_BIPARTITE_ANALYSIS_ALGORITHMS = frozenset(
    {
        "color", "sets", "bipartite_sets", "degrees", "is_bipartite_node_set",
        "bipartite_degree_centrality", "bipartite_betweenness_centrality",
        "bipartite_closeness_centrality", "latapy_clustering",
        "bipartite_average_clustering", "robins_alexander_clustering",
        "node_redundancy", "bipartite_min_edge_cover", "biadjacency_matrix",
    }
)
_STRUCTURAL_ANALYSIS_ALGORITHMS = frozenset(
    {
        "eulerize", "is_chordal", "complete_to_chordal_graph",
        "weisfeiler_lehman_graph_hash", "weisfeiler_lehman_subgraph_hashes",
    }
)
_CUT_QUALITY_ALGORITHMS = frozenset(
    {
        "cut_size", "normalized_cut_size", "volume", "conductance",
        "edge_expansion", "node_expansion", "boundary_expansion", "mixing_expansion",
        "is_partition", "partition_quality", "intra_community_edges",
        "inter_community_edges", "inter_community_non_edges",
    }
)
_GRAPH_INGESTION_ALGORITHMS = frozenset(
    {
        "parse_edgelist", "read_edgelist", "read_weighted_edgelist",
        "parse_adjlist", "read_adjlist",
        "parse_multiline_adjlist", "read_multiline_adjlist",
        "parse_gml", "read_gml", "parse_graphml", "read_graphml", "read_gexf",
        "parse_pajek", "read_pajek", "parse_leda", "read_leda",
        "from_graph6_bytes", "read_graph6", "from_sparse6_bytes", "read_sparse6",
        "adjacency_graph", "cytoscape_graph", "node_link_graph", "tree_graph",
        "from_pydot", "pydot_read_dot",
        "from_pandas_adjacency", "from_biadjacency_matrix",
    }
)
_RANDOM_GRAPH_GENERATORS = frozenset(
    {
        "fast_gnp_random_graph", "gnm_random_graph", "dense_gnm_random_graph",
        "newman_watts_strogatz_graph", "connected_watts_strogatz_graph",
        "random_regular_graph", "configuration_model", "directed_configuration_model",
        "expected_degree_graph", "powerlaw_cluster_graph",
        "havel_hakimi_graph", "directed_havel_hakimi_graph", "degree_sequence_tree",
        "joint_degree_graph", "directed_joint_degree_graph",
        "dual_barabasi_albert_graph", "extended_barabasi_albert_graph", "scale_free_graph",
        "stochastic_block_model", "random_partition_graph", "planted_partition_graph",
        "gaussian_random_partition_graph",
    }
)
_CENTRALITY_ANALYSIS_ALGORITHMS = frozenset(
    {
        "eigenvector_centrality_numpy", "katz_centrality_numpy",
        "laplacian_centrality", "second_order_centrality",
        "subgraph_centrality", "subgraph_centrality_exp",
        "communicability_betweenness_centrality", "estrada_index",
        "trophic_levels", "trophic_differences", "trophic_incoherence_parameter",
        "dispersion", "prominent_group", "communicability", "communicability_exp",
        "google_matrix",
    }
)
_FLOW_UTILITY_ALGORITHMS = frozenset(
    {"build_residual_network", "detect_unboundedness", "build_flow_dict"}
)
_SPECTRAL_MATRIX_ALGORITHMS = frozenset(
    {
        "directed_laplacian_matrix", "directed_combinatorial_laplacian_matrix",
        "modularity_matrix", "directed_modularity_matrix", "bethe_hessian_matrix",
    }
)
_NODE_CLASSIFICATION_ALGORITHMS = frozenset(
    {"harmonic_function", "local_and_global_consistency"}
)
_COMMUNITY_PARTITION_ALGORITHMS = frozenset(
    {
        "edge_betweenness_partition", "edge_current_flow_betweenness_partition",
        "lukes_partitioning", "naive_greedy_modularity_communities",
    }
)
_DAG_STRUCTURE_ALGORITHMS = frozenset(
    {
        "has_cycle", "colliders", "v_structures", "root_to_leaf_paths",
        "dag_to_branching", "moral_graph", "junction_tree",
    }
)
_SIMILARITY_SCORE_ALGORITHMS = frozenset(
    {
        "simrank_similarity", "panther_similarity", "panther_vector_similarity",
        "generate_random_paths",
    }
)

# These iterators read the caller's graph as they advance. NetworkX's conversion
# cache is shared by algorithms, so this choice belongs at invocation time,
# including when an eager algorithm populated the cache first.
_LIVE_INPUT_ALGORITHMS = frozenset(
    {
        "all_topological_sorts",
        "current_flow_betweenness_centrality",
        "edge_current_flow_betweenness_centrality",
        "current_flow_closeness_centrality",
        "approximate_current_flow_betweenness_centrality",
        "current_flow_betweenness_centrality_subset",
        "edge_current_flow_betweenness_centrality_subset",
        "lexicographical_topological_sort",
        "topological_generations",
        "topological_sort",
        "bfs_edges",
        "bfs_predecessors",
        "bfs_successors",
        "bfs_layers",
        "dfs_edges",
        "dfs_preorder_nodes",
        "dfs_postorder_nodes",
        "edge_bfs",
        "edge_dfs",
        "eulerian_circuit",
        "eulerian_path",
        "all_pairs_shortest_path",
        "all_pairs_shortest_path_length",
        "all_pairs_dijkstra",
        "all_pairs_dijkstra_path",
        "all_pairs_dijkstra_path_length",
        "all_pairs_bellman_ford_path",
        "all_pairs_bellman_ford_path_length",
        "all_simple_paths",
        "all_simple_edge_paths",
        "shortest_simple_paths",
        "single_source_all_shortest_paths",
        "all_pairs_all_shortest_paths",
        "all_pairs_lowest_common_ancestor",
        "tree_all_pairs_lowest_common_ancestor",
        "minimum_spanning_edges",
        "maximum_spanning_edges",
        "find_cliques",
        "enumerate_all_cliques",
        "all_triangles",
        "simple_cycles",
        "chordless_cycles",
        "antichains",
        "bridges",
        "local_bridges",
        "bridge_components",
        "k_edge_components",
        "k_edge_subgraphs",
        "k_edge_augmentation",
        "all_node_cuts",
        # Transformations choose their own native snapshot and output constructor.
        # Preserve the current caller even if another algorithm warmed its cache.
        "line_graph",
        "inverse_line_graph",
        "power",
        "reverse",
        "stochastic_graph",
        # These eager wrappers choose their own native snapshot after validation.
        "gutman_index",
        "schultz_index",
        "hyper_wiener_index",
        "dominating_set",
        "is_dominating_set",
        "connected_dominating_set",
        "is_connected_dominating_set",
        "node_attribute_xy",
        "node_degree_xy",
        "to_pandas_adjacency",
    }
) | (
    _COMPONENT_ITERATORS | _COMMUNITY_ITERATOR_ALGORITHMS
    | _EXTENDED_TRAVERSAL_ALGORITHMS | _LINK_PREDICTION_ALGORITHMS
    | _STRUCTURAL_ANALYSIS_ALGORITHMS | _BIPARTITE_ANALYSIS_ALGORITHMS
    | _CUT_QUALITY_ALGORITHMS | _CENTRALITY_ANALYSIS_ALGORITHMS
    | _FLOW_UTILITY_ALGORITHMS | _SPECTRAL_MATRIX_ALGORITHMS
    | _NODE_CLASSIFICATION_ALGORITHMS
    | _COMMUNITY_PARTITION_ALGORITHMS
    | _DAG_STRUCTURE_ALGORITHMS
    | _SIMILARITY_SCORE_ALGORITHMS
)

# User callbacks must receive the original attribute dictionaries and observe
# their own mutations. The ordinary string-weight/eager calls keep using the
# cached native graph. Bind the signature so positional callbacks work too.
_CALLBACK_INPUT_ALGORITHMS = frozenset(
    {
        "bfs_tree",
        "dfs_tree",
        "dfs_predecessors",
        "dfs_successors",
        "shortest_path",
        "shortest_path_length",
        "bidirectional_shortest_path",
        "has_path",
        "find_cycle",
        "all_shortest_paths",
        "average_shortest_path_length",
        "single_source_shortest_path_length",
        "single_source_shortest_path",
        "single_target_shortest_path",
        "single_target_shortest_path_length",
        "predecessor",
        "average_degree_connectivity",
        "average_neighbor_degree",
        "common_neighbors",
        "minimum_cycle_basis",
        "min_edge_cover",
        "transitive_closure_dag",
        "number_of_spanning_trees",
        "quotient_graph",
        "greedy_modularity_communities",
        "louvain_communities",
        "label_propagation_communities",
        "modularity",
        "minimum_spanning_tree",
        "maximum_spanning_tree",
        "partition_spanning_tree",
        "greedy_color",
        "eccentricity",
        "diameter",
        "radius",
        "center",
        "periphery",
        "barycenter",
        "harmonic_diameter",
        "efficiency",
        "global_efficiency",
        "local_efficiency",
        "closeness_centrality",
        "harmonic_centrality",
        "group_betweenness_centrality",
        "group_closeness_centrality",
        "constraint",
        "local_constraint",
        "effective_size",
        "wiener_index",
        "closeness_vitality",
        "eigenvector_centrality",
        "katz_centrality",
        "betweenness_centrality",
        "edge_betweenness_centrality",
        "voterank",
        "pagerank",
        "is_directed_acyclic_graph",
        "maximum_flow",
        "maximum_flow_value",
        "minimum_cut",
        "minimum_cut_value",
        "stoer_wagner",
        "capacity_scaling",
        "cost_of_flow",
        "flow_hierarchy",
        "max_flow_min_cost",
        "min_cost_flow",
        "min_cost_flow_cost",
        "network_simplex",
        "node_connectivity",
        "edge_connectivity",
        "minimum_node_cut",
        "minimum_edge_cut",
        "all_pairs_node_connectivity",
        "average_node_connectivity",
        "gomory_hu_tree",
        "dijkstra_path",
        "dijkstra_path_length",
        "floyd_warshall",
        "floyd_warshall_predecessor_and_distance",
        "floyd_warshall_numpy",
        "to_numpy_array",
        "to_scipy_sparse_array",
        "adjacency_matrix",
        "laplacian_matrix",
        "normalized_laplacian_matrix",
        "incidence_matrix",
        "ego_graph",
        "k_truss",
        "bellman_ford_path",
        "bellman_ford_path_length",
        "bellman_ford_predecessor_and_distance",
        "goldberg_radzik",
        "johnson",
        "find_negative_cycle",
        "negative_edge_cycle",
        "single_source_dijkstra",
        "single_source_dijkstra_path",
        "single_source_dijkstra_path_length",
        "single_source_bellman_ford",
        "single_source_bellman_ford_path",
        "single_source_bellman_ford_path_length",
        "multi_source_dijkstra",
        "multi_source_dijkstra_path",
        "multi_source_dijkstra_path_length",
        "voronoi_cells",
        "dijkstra_predecessor_and_distance",
        "bidirectional_dijkstra",
        "astar_path",
        "astar_path_length",
    }
) | (
    _BIPARTITE_MATCHING_ALGORITHMS
    | _RAMSEY_APPROXIMATION_ALGORITHMS
    | _D_SEPARATION_ALGORITHMS
    | _PLANARITY_CERTIFICATE_ALGORITHMS
    | _COMPONENT_QUERY_ALGORITHMS
    | _MATCHING_PREDICATE_ALGORITHMS
    | _WEIGHTED_MATCHING_ALGORITHMS
    | _BIPARTITE_PROJECTION_ALGORITHMS
    | _SUBSET_BETWEENNESS_INPUT_ALGORITHMS
    | _RESIDUAL_FLOW_ALGORITHMS
    | _RESILIENCE_ALGORITHMS
    | _LEIDEN_ALGORITHMS
    | _LOAD_PERCOLATION_ALGORITHMS
    | _ASSORTATIVITY_INPUT_ALGORITHMS
    | _CLUSTERING_INPUT_ALGORITHMS
    | _DEGREE_CENTRALITY_ALGORITHMS
    | _LOWEST_COMMON_ANCESTOR_ALGORITHMS | _LAPLACIAN_QUERY_ALGORITHMS
)
_LIVE_CALLBACK_PARAMETERS = (
    "sort_neighbors", "weight", "distance", "heuristic", "key", "flow_func"
)
_SPECTRAL_INPUT_ALGORITHMS = frozenset({"eigenvector_centrality", "katz_centrality"})
_SPECTRAL_REFERENCE_READERS = {
    cls: {
        name: inspect.getattr_static(cls, name, None)
        for name in (
            "__len__", "__iter__", "__getitem__", "__getattribute__", "__dict__",
            "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
            "nodes", "edges", "adj", "succ", "pred",
        )
    }
    for cls in (_NetworkXGraph, _NetworkXDiGraph)
}
_LOUVAIN_REFERENCE_READERS = {
    cls: {
        name: inspect.getattr_static(cls, name, None)
        for name in (
            "__getattribute__", "__dict__", "__iter__", "__len__", "__getitem__",
            "__contains__", "__init__", "is_directed", "is_multigraph",
            "nodes", "edges", "adj", "succ", "pred", "degree", "in_degree", "out_degree",
            "size", "get_edge_data", "add_nodes_from", "add_weighted_edges_from", "add_edge",
            "graph_attr_dict_factory", "node_attr_dict_factory", "edge_attr_dict_factory",
            "adjlist_outer_dict_factory", "adjlist_inner_dict_factory", "edge_key_dict_factory",
        )
    }
    for cls in (_NetworkXGraph, _NetworkXDiGraph, _NetworkXMultiGraph, _NetworkXMultiDiGraph)
}
_LOUVAIN_DEGREE_TYPES = {
    cls: {
        name: getattr(_networkx_reportviews, view_type)
        for name, view_type in views.items()
    }
    for cls, views in (
        (_NetworkXGraph, {"degree": "DegreeView"}),
        (_NetworkXMultiGraph, {"degree": "MultiDegreeView"}),
        (_NetworkXDiGraph, {
            "degree": "DiDegreeView", "in_degree": "InDegreeView", "out_degree": "OutDegreeView",
        }),
        (_NetworkXMultiDiGraph, {
            "degree": "DiMultiDegreeView", "in_degree": "InMultiDegreeView",
            "out_degree": "OutMultiDegreeView",
        }),
    )
}
_FLOW_SOLVER_INPUT_ALGORITHMS = frozenset(
    {"maximum_flow", "maximum_flow_value", "minimum_cut", "minimum_cut_value"}
)
_MULTI_SOURCE_DIJKSTRA_ALGORITHMS = frozenset(
    {"multi_source_dijkstra", "multi_source_dijkstra_path", "multi_source_dijkstra_path_length"}
)
_DIJKSTRA_INPUT_ALGORITHMS = _MULTI_SOURCE_DIJKSTRA_ALGORITHMS | {
    "dijkstra_predecessor_and_distance", "bidirectional_dijkstra"
}
_WEIGHTED_PATH_INPUT_ALGORITHMS = _DIJKSTRA_INPUT_ALGORITHMS | {
    "dijkstra_path", "dijkstra_path_length",
    "single_source_dijkstra", "single_source_dijkstra_path", "single_source_dijkstra_path_length",
    "bellman_ford_path", "bellman_ford_path_length",
    "single_source_bellman_ford", "single_source_bellman_ford_path", "single_source_bellman_ford_path_length",
    "shortest_path", "shortest_path_length", "all_shortest_paths",
    "astar_path", "astar_path_length",
}
_CACHED_WEIGHT_PARAMETERS = dict.fromkeys(
    _WEIGHTED_PATH_INPUT_ALGORITHMS | _BETWEENNESS_INPUT_ALGORITHMS
    | _SPECTRAL_INPUT_ALGORITHMS | {
        "johnson", "average_shortest_path_length", "pagerank", "louvain_communities",
        "clustering", "average_clustering", "average_degree_connectivity",
        "average_neighbor_degree", "eccentricity", "diameter", "radius",
        "center", "periphery", "barycenter", "wiener_index", "closeness_vitality",
    },
    "weight",
)
_CACHED_WEIGHT_PARAMETERS.update({
    "closeness_centrality": "distance", "harmonic_centrality": "distance",
})
_FLOW_INPUT_ALGORITHMS = frozenset(
    {
        "capacity_scaling", "cost_of_flow", "flow_hierarchy", "max_flow_min_cost",
        "min_cost_flow", "min_cost_flow_cost", "network_simplex",
    }
)
_CONNECTIVITY_INPUT_ALGORITHMS = frozenset(
    {"node_connectivity", "edge_connectivity", "minimum_node_cut", "minimum_edge_cut"}
)
_STRUCTURAL_HOLES_INPUT_ALGORITHMS = frozenset(
    {"constraint", "local_constraint", "effective_size"}
)
_PROVIDER_INPUT_ALGORITHMS = (
    _LAPLACIAN_QUERY_ALGORITHMS | _SPECTRAL_INPUT_ALGORITHMS | _FLOW_INPUT_ALGORITHMS | _CONNECTIVITY_INPUT_ALGORITHMS
    | _RAMSEY_APPROXIMATION_ALGORITHMS
    | _D_SEPARATION_ALGORITHMS
    | _PLANARITY_CERTIFICATE_ALGORITHMS
    | _COMPONENT_QUERY_ALGORITHMS
    | _STRUCTURAL_HOLES_INPUT_ALGORITHMS
    | _FLOW_SOLVER_INPUT_ALGORITHMS
    | _RESIDUAL_FLOW_ALGORITHMS
    | _COMMUNITY_ITERATOR_ALGORITHMS
    | _WEIGHTED_PATH_INPUT_ALGORITHMS
    | _BETWEENNESS_INPUT_ALGORITHMS
    | _SUBSET_BETWEENNESS_INPUT_ALGORITHMS
    | _CONNECTIVITY_BATCH_INPUT_ALGORITHMS
    | _BIPARTITE_MATCHING_ALGORITHMS
    | _MATCHING_PREDICATE_ALGORITHMS
    | _WEIGHTED_MATCHING_ALGORITHMS
    | _BIPARTITE_PROJECTION_ALGORITHMS
    | _RESILIENCE_ALGORITHMS
    | _LEIDEN_ALGORITHMS
    | _LOAD_PERCOLATION_ALGORITHMS
    | _ASSORTATIVITY_INPUT_ALGORITHMS
    | _CLUSTERING_INPUT_ALGORITHMS
    | _DEGREE_CENTRALITY_ALGORITHMS
    | _EXTENDED_TRAVERSAL_ALGORITHMS
    | _LINK_PREDICTION_ALGORITHMS
    | _LOWEST_COMMON_ANCESTOR_ALGORITHMS
    | {
        "johnson", "quotient_graph", "pagerank", "greedy_modularity_communities",
        "label_propagation_communities", "modularity", "louvain_communities", "greedy_color",
        "floyd_warshall", "floyd_warshall_predecessor_and_distance", "floyd_warshall_numpy",
        "to_numpy_array", "to_scipy_sparse_array", "ego_graph", "k_truss",
        "adjacency_matrix", "laplacian_matrix", "normalized_laplacian_matrix",
        "incidence_matrix",
        "bellman_ford_predecessor_and_distance", "goldberg_radzik",
        "harmonic_centrality", "closeness_centrality", "average_shortest_path_length",
        "voterank",
        "eccentricity", "diameter", "radius", "center", "periphery",
        "barycenter", "wiener_index", "harmonic_diameter",
        "efficiency", "global_efficiency", "local_efficiency",
        "voronoi_cells",
        "single_source_shortest_path_length", "single_source_shortest_path",
        "single_target_shortest_path", "single_target_shortest_path_length",
        "predecessor", "bidirectional_shortest_path",
        "has_path", "find_cycle",
        "average_degree_connectivity", "average_neighbor_degree",
        "common_neighbors",
        "minimum_cycle_basis", "min_edge_cover",
        "group_betweenness_centrality", "group_closeness_centrality",
        "dominating_set", "is_dominating_set", "is_connected_dominating_set",
        "minimum_spanning_tree", "maximum_spanning_tree", "partition_spanning_tree",
        "stoer_wagner", "transitive_closure_dag", "number_of_spanning_trees",
        "is_directed_acyclic_graph",
    }
)
_PROVIDER_CALL_INPUTS = ContextVar("franken_networkx_provider_inputs", default=None)


def _primary_graph_parameter(name):
    """Use the public graph parameter when binding or restoring an input."""
    if name == "degrees" or name in _BIPARTITE_PROJECTION_ALGORITHMS:
        return "B"
    if name == "detect_unboundedness":
        return "R"
    return "flowG" if name in _FLOW_SOLVER_INPUT_ALGORITHMS else "G"


def _provider_dispatch_uses_original_graph(name, graph, arguments):
    """Preserve providers only on routes that read the caller's graph protocol."""
    if name in _SIMILARITY_SCORE_ALGORITHMS:
        # Scores use current weighted adjacency. Random paths normalize the
        # seed eagerly but defer their graph snapshot until iteration starts.
        return True
    if name in _DAG_STRUCTURE_ALGORITHMS:
        # Preserve the graph's live predecessor/degree readers and the owned
        # transformations' validation and copy boundaries. Lazy traversals
        # must recover the caller even when an eager query warmed its cache.
        return True
    if name in _COMMUNITY_PARTITION_ALGORITHMS:
        # Partitions read current node costs, edge weights and copy providers.
        # Each owned implementation chooses its own working graph after the
        # public validation boundary, including on a warm conversion cache.
        return True
    if name in _SPECTRAL_MATRIX_ALGORITHMS | _NODE_CLASSIFICATION_ALGORITHMS:
        # Matrix construction reads current edge weights, and classification
        # also reads seed labels after that snapshot. Retain the original
        # providers and their order even when a previous call cached a graph.
        return True
    if name == "biadjacency_matrix":
        # The exporter owns its row/column validation and native admission.
        # Preserve live edge readers and weights even after a cached query.
        return True
    if name == "stochastic_graph":
        # The owned transformation validates and reads weights in public order.
        # It also owns cache invalidation after successful in-place mutation.
        return True
    if name in _LAPLACIAN_QUERY_ALGORITHMS:
        # The spectral projection reads current weights, including on cached views.
        return True
    if name in _RAMSEY_APPROXIMATION_ALGORITHMS:
        # These owned row algorithms use the caller's node and neighbor order.
        # A cached conversion must not replace a changed induced subgraph.
        return True
    if name in _D_SEPARATION_ALGORITHMS:
        return fnx._connectivity_uses_live_python_rows(graph)
    if name in _PLANARITY_CERTIFICATE_ALGORITHMS:
        # Keep native conversion for ordinary inputs, but re-read views and
        # replaced logical storage even after another query cached a snapshot.
        return fnx._connectivity_uses_live_python_rows(graph)
    if name == "efficiency":
        # A point query must not convert unrelated rows or consume endpoint
        # callbacks before the shortest-path implementation validates them.
        return True
    if name in {"global_efficiency", "local_efficiency"}:
        return fnx._efficiency_uses_live_python_rows(graph)
    if name in {"dominating_set", "is_dominating_set", "is_connected_dominating_set"}:
        # Candidate iteration, membership and adjacency reads may mutate G.
        # Retain the caller on warm caches too, and invalidate conversions
        # after providers that write directly to an adjacency mapping.
        return True
    if name == "is_directed_acyclic_graph":
        # Degree, directedness and successor providers own the cycle decision;
        # a cached conversion must not replace the caller.
        return True
    if name in _COMPONENT_QUERY_ALGORITHMS:
        # Eager component queries still read live rows and node protocols.
        # Conversion can visit unrelated components or replace their state.
        if name in _COMPONENT_SCALAR_ALGORITHMS:
            return fnx._connectivity_uses_live_python_rows(graph)
        return True
    if name in _LOWEST_COMMON_ANCESTOR_ALGORITHMS:
        # Pair validation and traversal have distinct eager/lazy boundaries.
        # Keep original rows, root objects and node providers even when an
        # earlier algorithm populated NetworkX's shared conversion cache.
        return True
    if name == "voronoi_cells":
        # Center selection and weight providers can change the graph before
        # or during the search. Preserve the original even on a warm cache,
        # and invalidate conversions after direct attribute writes as well.
        return True
    if name == "common_neighbors":
        # This is a local row query even on a large graph. Conversion reads
        # unrelated providers and detaches row views before their callbacks
        # can affect the intersection; a warm conversion is stale too.
        return True
    if name in _LINK_PREDICTION_ALGORITHMS:
        # Pair validation is eager, but scores read adjacency and degree
        # providers at each next(). A conversion cached by another algorithm
        # must not detach those reads or the effects of a pair iterator.
        return True
    if name in _EXTENDED_TRAVERSAL_ALGORITHMS:
        # Neighbor/value/sort callbacks and source iterables run as the walk
        # advances. Keep their original graph even on a conversion-cache hit,
        # and discard conversions after each resume in case a provider wrote
        # attributes directly without calling a graph mutator.
        return True
    if name == "voterank":
        # Each election reads the caller's node and edge providers. A cached
        # conversion may retain nodes hidden since a view was first queried.
        return True
    if name in _DEGREE_CENTRALITY_ALGORITHMS:
        # Size and degree providers determine normalization, output order and
        # even the result's node domain. Keep the original input on cold and
        # warm conversions; the public function admits native storage itself.
        return True
    if name in _WEIGHTED_MATCHING_ALGORITHMS:
        # Edge readers and truth/numeric protocols belong to the caller.
        # Recover it even after another algorithm cached a conversion; the
        # matching entry point admits ordinary storage to native blossom.
        return True
    if name == "square_clustering":
        # Square counts use the original private rows and cache each row on
        # its first read. Conversion can both invoke unrelated public readers
        # and replace live selections or filtered rows with a stale snapshot.
        return fnx._square_clustering_uses_live_python_rows(
            graph, arguments.get("nodes")
        )
    if name in {"triangles", "transitivity", "generalized_degree"}:
        # A lazy selection or adjacency provider can change later counts.
        # Preserve its graph even when another algorithm cached a conversion.
        return fnx._triangles_uses_live_python_rows(graph, arguments.get("nodes"))
    if name in _CLUSTERING_INPUT_ALGORITHMS:
        # An undirected view can expose distinct reciprocal edge weights.
        # Selectors and attribute readers may also change later triangles;
        # retain their original graph even when a conversion is cached.
        return fnx._clustering_uses_live_python_rows(
            graph, arguments.get("weight"), arguments.get("nodes")
        )
    if name in _MATCHING_PREDICATE_ALGORITHMS:
        # Matching iterables, membership and has_edge providers own the read
        # order. Validation can finish before touching topology at all, and
        # consuming a candidate may change the graph before the next check.
        return True
    if name == "find_cycle":
        # Source enumeration and edge readers own the traversal's snapshot
        # boundary. The algorithm admits ordinary native storage itself.
        return True
    if name in {"has_path", "bidirectional_shortest_path"}:
        # A conversion can replace public adjacency and reorder reverse rows.
        # Point queries traverse the original input without scanning other edges.
        return True
    if name in {"eccentricity", "diameter", "radius", "center", "periphery", "barycenter", "wiener_index"}:
        # Precomputed distances need no topology. Attribute writes and
        # asymmetric adjacency must stay attached to the caller's graph.
        return (
            arguments.get("sp") is not None
            or arguments.get("e") is not None
            or arguments.get("attr") is not None
            or fnx._distance_measures_uses_live_python_rows(graph, arguments.get("weight"))
        )
    if name == "harmonic_diameter":
        # Supplied distances bypass topology entirely. Otherwise each source
        # search must see the original graph's live weights and node order,
        # including after another algorithm has cached a native conversion.
        return True
    if name in {
        "floyd_warshall_numpy", "to_numpy_array", "to_scipy_sparse_array",
        "adjacency_matrix", "laplacian_matrix", "normalized_laplacian_matrix",
        "incidence_matrix",
    }:
        # Node selection, subgraph and edge providers own matrix construction.
        # Recover the original graph and attribute records on cold and warm
        # calls; a cached native copy can detach mutations during these reads.
        return True
    if name == "ego_graph":
        # Search, undirected conversion, induced-subgraph and copy providers
        # operate on the caller, including after a prior cached conversion.
        return True
    if name == "k_truss":
        # Peeling starts from the caller's copy. Conversion can discard
        # asymmetric filtered rows or replace an observable copy provider,
        # including after another algorithm populated the conversion cache.
        return True
    if name in _ASSORTATIVITY_INPUT_ALGORITHMS:
        # Pair iterators read attributes/degrees between yields. Eager
        # measures also consume node selectors and observable providers in
        # their own order, even after another algorithm cached a conversion.
        return True
    if name in _LOAD_PERCOLATION_ALGORITHMS:
        # State mappings and public rows remain live between source searches.
        # Each owned algorithm admits its native snapshot after these reads.
        return True
    if name in _LEIDEN_ALGORITHMS:
        # Seed resolution belongs to the public call; graph and weight reads
        # belong to the owned iterator's first advancement. Recover G even
        # when an earlier eager algorithm cached a native conversion.
        return True
    if name in _RESILIENCE_ALGORITHMS:
        # Decompositions choose their own eager or lazy snapshot boundary.
        # Flow solvers and available-edge providers may also change G, so a
        # conversion cached by another algorithm must not replace the input.
        return True
    if name in _BIPARTITE_PROJECTION_ALGORITHMS:
        # Projection preserves graph and node metadata and can invoke a
        # weight function with B itself. Keep these providers intact even
        # when a previous query populated the conversion cache.
        return True
    if name in _RESIDUAL_FLOW_ALGORITHMS:
        # The owned solvers validate G before constructing a residual. A
        # supplied residual avoids input topology reads entirely; otherwise
        # the builder must observe G's original node and edge providers.
        return True
    if name == "transitive_closure_dag":
        # Ordering and copy providers own the closure's snapshot boundary.
        # A cached conversion loses copy hooks and changes later graph reads.
        return True
    if name == "number_of_spanning_trees":
        # Matrix construction reads the caller's edge providers and literal
        # attribute keys, including None. Conversion can discard that state.
        return True
    if name == "min_edge_cover":
        # The matcher receives the caller's graph and can change it before
        # uncovered nodes are selected. Preserve that boundary even when
        # another algorithm has already cached a native conversion.
        return arguments.get("matching_algorithm") is not None
    if name == "minimum_cycle_basis":
        # Component views retain live edge dictionaries and arbitrary weight
        # keys, including None. The owned solver chooses its exact-arithmetic
        # or native route after those reads; a cached conversion is too early.
        return True
    if name in {"group_betweenness_centrality", "group_closeness_centrality"}:
        # Resolving groups can mutate the graph before searches begin. The
        # owned entry points also retain live weights and admit their native
        # routes themselves. Keep these boundaries even after cached queries.
        return True
    if name == "partition_spanning_tree":
        # A conversion may hide edges or retain stale partition attributes.
        # The selector needs the caller's current keys and values.
        return True
    if name in {"minimum_spanning_tree", "maximum_spanning_tree"}:
        # Trees copy graph, node and selected-edge metadata as well as weights.
        # A weight-only fingerprint cannot validate a preserve-all conversion
        # after direct dictionary writes. The owned constructor admits the
        # current graph to its native selector after retaining these inputs.
        return True
    if name == "modularity":
        # Resolving the partition can change edges or weights before degrees
        # are read. Keep both that boundary and ordinary in-place weight edits
        # on the source, even after an unrelated query cached a conversion.
        return True
    if name == "stoer_wagner":
        # The algorithm snapshots weights once, then invokes the selected
        # heap. Conversion beforehand can consume a weight provider or read
        # stale cached attributes, changing both the cut and callback effects.
        return True
    if name in _BIPARTITE_MATCHING_ALGORITHMS:
        return _bipartite_matching_dispatch_uses_live_providers(name, graph, arguments)
    if name in {"average_degree_connectivity", "average_neighbor_degree"}:
        return _degree_connectivity_dispatch_uses_live_providers(graph, arguments)
    if name in {"bellman_ford_predecessor_and_distance", "goldberg_radzik"}:
        # Their owned relaxations read live edge dictionaries, and Bellman-Ford
        # evaluates the heuristic protocol during relaxation. Preserve those
        # inputs before conversion, including when another query cached one.
        return True
    if name == "closeness_centrality":
        return fnx._closeness_uses_live_python_rows(
            graph, arguments.get("distance"), arguments.get("wf_improved", True)
        )
    if name in {
        "single_source_shortest_path", "single_source_shortest_path_length",
        "single_target_shortest_path", "single_target_shortest_path_length",
        "predecessor",
    }:
        endpoint = "target" if name.startswith("single_target_") else "source"
        return (
            type(arguments.get("cutoff")) not in (type(None), int, float, bool)
            or type(arguments.get(endpoint)) not in (str, int, float, bool)
            or fnx._weighted_query_uses_live_python_rows(graph, None)
        )
    if name == "harmonic_centrality":
        # Resolving node selectors can mutate the graph. Inspect presence only;
        # the algorithm owns their truth, membership, and iteration protocols.
        return (
            arguments.get("nbunch") is not None
            or arguments.get("sources") is not None
            or fnx._harmonic_uses_live_python_rows(graph, arguments.get("distance"))
        )
    if name in _BETWEENNESS_INPUT_ALGORITHMS:
        return fnx._betweenness_uses_live_python_rows(
            graph, arguments.get("weight"), arguments.get("seed"), arguments.get("k"),
            normalized=arguments.get("normalized", True),
            endpoints=arguments.get("endpoints", False),
        )
    if name in _SUBSET_BETWEENNESS_INPUT_ALGORITHMS:
        return fnx._subset_betweenness_uses_live_python_rows(
            graph, arguments["sources"], arguments["targets"], arguments.get("weight")
        )
    if name in _CONNECTIVITY_BATCH_INPUT_ALGORITHMS:
        # Node iterables and capacity/flow providers can change later pairs
        # or cuts. The owned algorithms choose their native route themselves.
        return True
    if name in _FLOW_INPUT_ALGORITHMS or name in _FLOW_SOLVER_INPUT_ALGORITHMS:
        # A direct capacity write leaves NetworkX's conversion cache intact.
        # Endpoint validation can also change capacities before a residual is
        # built. Let the public solver admit the current graph to its native
        # kernel after preserving those reads, even on a warm cache.
        return True
    if name in _COMMUNITY_ITERATOR_ALGORITHMS:
        # Random sources, clique iterables and edge-selection callbacks can
        # mutate inputs when iteration advances. Keep those reads on the
        # caller and invalidate conversions around every resume and close.
        return True
    if name in _WEIGHTED_PATH_INPUT_ALGORITHMS:
        if (
            name in _MULTI_SOURCE_DIJKSTRA_ALGORITHMS
            and fnx._dijkstra_sources_use_live_graph(arguments["sources"])
        ):
            # Inspect only the source collection's admissible types here.
            # Truth testing or materializing a user iterable can mutate G.
            return True
        weight = arguments.get("weight", "weight")
        return (
            type(weight) is not str
            or not fnx._dijkstra_cutoff_uses_native_comparisons(arguments.get("cutoff"))
            or fnx._weighted_query_uses_live_python_rows(
                graph, weight, arguments.get("source"), arguments.get("target")
            )
        )
    if name == "johnson":
        return _johnson_dispatch_uses_live_providers(graph, arguments.get("weight"))
    if name == "quotient_graph":
        # Block attributes contain live induced views of the original graph.
        # Node and edge providers can also mutate later block computations.
        return True
    if name == "label_propagation_communities":
        # Coloring runs before label propagation and may change topology.
        # Keep the original degree and adjacency providers, including when
        # another algorithm already populated the conversion cache. The
        # public entry point admits an ordinary native snapshot itself.
        return True
    if name == "greedy_modularity_communities":
        # The owned merge iterator reads live weight and resolution providers;
        # conversion would detach those reads from the caller's graph.
        return True
    if name == "greedy_color":
        return _coloring_dispatch_uses_live_providers(graph, arguments)
    if name == "pagerank":
        return _pagerank_dispatch_uses_live_providers(graph, arguments)
    if name == "louvain_communities":
        return _louvain_dispatch_uses_live_providers(graph, arguments)
    if name in {"floyd_warshall", "floyd_warshall_predecessor_and_distance"}:
        # Owned dictionary and matrix routes already admit the original
        # graph. Conversion can discard edge readers and their live writes.
        return True
    if name == "average_shortest_path_length":
        # Floyd-Warshall already admits live edge readers. Explicit weighted
        # methods also accept non-string attribute keys, including None.
        method = arguments.get("method")
        weight = arguments.get("weight")
        return (
            method in ("floyd-warshall", "floyd-warshall-numpy")
            or (
                (method == "unweighted" or (method is None and weight is None))
                and fnx._weighted_query_uses_live_python_rows(graph, None)
            )
            or (
                method != "unweighted"
                and (weight is not None or method in ("dijkstra", "bellman-ford"))
                and (
                    any(name in vars(graph) for name in (
                        "is_directed", "is_multigraph", "__iter__", "__len__",
                        "number_of_nodes", "number_of_edges", "neighbors", "adjacency",
                    ))
                    or _johnson_dispatch_uses_live_providers(graph, weight)
                )
            )
        )
    if name in _STRUCTURAL_HOLES_INPUT_ALGORITHMS:
        # A requested-node iterator or edge-data provider can change later
        # ego networks. The owned scalar and sparse routes select their own
        # read boundary; dispatch must not replace it with a cached graph.
        return True
    if name in _CONNECTIVITY_INPUT_ALGORITHMS:
        # A solver can read or mutate the original graph while the algorithm
        # constructs its auxiliary or selects later source/target pairs.
        # Cutoff numeric protocols have the same observable boundary.
        return (
            arguments.get("flow_func") is not None
            or (name == "edge_connectivity" and arguments.get("cutoff") is not None)
            or fnx._connectivity_uses_live_python_rows(
                graph, arguments.get("s"), arguments.get("t")
            )
        )
    return name in _SPECTRAL_INPUT_ALGORITHMS and _spectral_dispatch_uses_live_providers(
        name, graph, arguments
    )


def _bipartite_matching_dispatch_uses_live_providers(name, graph, arguments):
    """Keep partition and matching providers on the graph they can change.

    The owned Eppstein, vertex-cover and assignment routines already read the
    supplied graph directly. Hopcroft--Karp can convert plain storage for its
    native kernel, but admission must not consume a partition iterable or
    flatten an observable adjacency provider, even on a conversion-cache hit.
    """
    import networkx as nx

    if name != "hopcroft_karp_matching" or type(graph) is not nx.Graph:
        return True
    top_nodes = arguments.get("top_nodes")
    if top_nodes is not None and not fnx.bipartite._matching_plain_partition(top_nodes):
        return True
    storage = vars(graph)
    if "_graph" in storage or any(
        name in storage for name in (
            "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
            "nbunch_iter", "neighbors", "adjacency", "get_edge_data",
            "__iter__", "__getitem__", "__len__", "__contains__",
        )
    ):
        return True
    nodes = storage.get("_node")
    adjacency = storage.get("_adj")
    plain_keys = (str, int, float, bool)
    if type(nodes) is not dict or type(adjacency) is not dict:
        return True
    if any(type(node) not in plain_keys for node in nodes):
        return True
    if any(type(node) not in plain_keys for node in adjacency):
        return True
    if nodes.keys() != adjacency.keys():
        return True
    representatives = {node: node for node in nodes}
    same_label = fnx.bipartite._matching_same_node_representation
    if any(not same_label(representatives[node], node) for node in adjacency):
        return True
    if top_nodes is not None and any(
        node not in representatives or not same_label(representatives[node], node)
        for node in top_nodes
    ):
        return True
    for row in adjacency.values():
        if type(row) is not dict or any(
            type(neighbor) not in plain_keys or neighbor not in nodes or type(attrs) is not dict
            for neighbor, attrs in row.items()
        ):
            return True
        if any(not same_label(representatives[neighbor], neighbor) for neighbor in row):
            return True
    if any(
        adjacency[neighbor].get(node) is not attrs
        for node, row in adjacency.items() for neighbor, attrs in row.items()
    ):
        return True
    if "adj" in storage:
        view = storage["adj"]
        if type(view) is not nx.classes.coreviews.AdjacencyView or view._atlas is not adjacency:
            return True
    if "nodes" in storage:
        view = storage["nodes"]
        if type(view) is not nx.classes.reportviews.NodeView or view._nodes is not nodes:
            return True
    if "edges" in storage:
        view = storage["edges"]
        if (
            type(view) is not nx.classes.reportviews.EdgeView
            or view._graph is not graph
            or view._adjdict is not adjacency
        ):
            return True
    return False


def _coloring_dispatch_uses_live_providers(graph, arguments):
    """Keep coloring callbacks and observable graph providers on their source.

    Canonical deterministic strategies can reuse a plain native conversion.
    Callable strategies receive the original graph plus the result dictionary
    as each color is assigned. Random and interchange paths retain their own
    input boundary too. Admission must not consume any of these providers.
    """
    import networkx as nx

    strategy = arguments.get("strategy", "largest_first")
    strategies = fnx.coloring.STRATEGIES
    if (
        type(strategy) is not str
        or strategy == "random_sequential"
        or arguments.get("interchange", False) is not False
        or type(strategies) is not dict
        or any(type(key) is not str for key in strategies)
    ):
        return True
    strategy_name = "strategy_saturation_largest_first" if strategy == "DSATUR" else f"strategy_{strategy}"
    canonical = fnx.coloring._FNX_STRATEGY_OVERRIDES.get(strategy_name)
    if canonical is None or strategies.get(strategy) is not canonical:
        return True
    if any(
        getattr(fnx.coloring, name) is not function
        for name, function in fnx.coloring._FNX_STRATEGY_OVERRIDES.items()
        if name.startswith("strategy_")
    ):
        return True
    if type(graph) not in (nx.Graph, nx.DiGraph):
        return True
    storage = vars(graph)
    if "_graph" in storage or any(
        name in storage for name in (
            "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
            "nbunch_iter", "neighbors", "adjacency", "get_edge_data", "copy", "subgraph",
            "__iter__", "__getitem__", "__len__", "__contains__",
        )
    ):
        return True
    nodes = storage.get("_node")
    adjacency = storage.get("_adj")
    directed = type(graph) is nx.DiGraph
    predecessors = storage.get("_pred") if directed else adjacency
    if (
        type(nodes) is not dict
        or type(adjacency) is not dict
        or type(predecessors) is not dict
        or type(graph.graph) is not dict
        or (directed and storage.get("_succ") is not adjacency)
        or any(type(node) not in (str, int, float, bool) for node in nodes)
        or any(type(attrs) is not dict for attrs in nodes.values())
    ):
        return True
    for rows in (adjacency, predecessors):
        if any(type(node) not in (str, int, float, bool) for node in rows):
            return True
        if nodes.keys() != rows.keys():
            return True
        for row in rows.values():
            if type(row) is not dict or any(
                type(neighbor) not in (str, int, float, bool)
                or neighbor not in nodes
                or type(attrs) is not dict
                for neighbor, attrs in row.items()
            ):
                return True
    for node, row in adjacency.items():
        if any(predecessors[neighbor].get(node) is not attrs for neighbor, attrs in row.items()):
            return True
    if directed and any(
        adjacency[neighbor].get(node) is not attrs
        for node, row in predecessors.items()
        for neighbor, attrs in row.items()
    ):
        return True
    for name, rows in (("adj", adjacency), ("succ", adjacency), ("pred", predecessors)):
        if name in storage:
            view = storage[name]
            if type(view) is not nx.classes.coreviews.AdjacencyView or view._atlas is not rows:
                return True
    if "nodes" in storage:
        view = storage["nodes"]
        if type(view) is not nx.classes.reportviews.NodeView or view._nodes is not nodes:
            return True
    if "edges" in storage:
        view = storage["edges"]
        edge_type = nx.classes.reportviews.OutEdgeView if directed else nx.classes.reportviews.EdgeView
        if type(view) is not edge_type or view._graph is not graph or view._adjdict is not adjacency:
            return True
    if "degree" in storage:
        degree = storage["degree"]
        degree_type = nx.classes.reportviews.DiDegreeView if directed else nx.classes.reportviews.DegreeView
        if (
            type(degree) is not degree_type
            or degree._graph is not graph
            or degree._succ is not adjacency
            or degree._pred is not predecessors
            or degree._nodes is not adjacency
            or degree._weight is not None
        ):
            return True
    return False


def _pagerank_dispatch_uses_live_providers(graph, arguments):
    """Inspect plain inputs without consuming PageRank's edge/vector providers."""
    import networkx as nx

    if type(graph) not in (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph):
        return True
    storage = vars(graph)
    if (
        "_graph" in storage
        or any(name in storage for name in (
            "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
            "nbunch_iter", "subgraph",
        ))
        or type(graph._node) is not dict
        or type(graph._adj) is not dict
    ):
        return True
    if type(graph.graph) is not dict or any(
        type(attrs) is not dict for attrs in graph._node.values()
    ):
        # Matrix construction does not read graph or node metadata. Preserve
        # custom mappings here so conversion cannot copy or invoke them.
        return True
    if "edges" in storage:
        edge_view_type = {
            nx.Graph: nx.classes.reportviews.EdgeView,
            nx.DiGraph: nx.classes.reportviews.OutEdgeView,
            nx.MultiGraph: nx.classes.reportviews.MultiEdgeView,
            nx.MultiDiGraph: nx.classes.reportviews.OutMultiEdgeView,
        }[type(graph)]
        view = storage["edges"]
        if type(view) is not edge_view_type or view._graph is not graph:
            return True
    if "nodes" in storage:
        view = storage["nodes"]
        if type(view) is not nx.classes.reportviews.NodeView or view._nodes is not graph._node:
            return True
    weight = arguments.get("weight", "weight")
    if weight is not None and type(weight) is not str:
        return True
    if type(arguments.get("max_iter", 100)) not in (int, bool):
        return True
    for parameter in ("alpha", "tol"):
        if type(arguments[parameter]) not in (int, float, bool):
            return True
    plain_keys = (str, int, float, bool, type(None))
    if any(type(node) not in plain_keys for node in graph._node):
        return True
    for parameter in ("personalization", "nstart", "dangling"):
        vector = arguments.get(parameter)
        if vector is None:
            continue
        if type(vector) is not dict or any(
            type(node) not in plain_keys or type(value) not in (int, float, bool)
            for node, value in vector.items()
        ):
            return True
    multi = graph.is_multigraph()
    for row in graph._adj.values():
        if type(row) is not dict:
            return True
        for data in row.values():
            if type(data) is not dict:
                return True
            for attrs in data.values() if multi else (data,):
                if type(attrs) is not dict or any(type(key) not in plain_keys for key in attrs):
                    return True
                # A None conversion hint drops all edge attributes. The
                # sparse algorithm nevertheless reads a real None key.
                if weight is None and None in attrs:
                    return True
                if type(attrs.get(weight, 1)) not in (int, float, bool):
                    return True
    return False


def _degree_connectivity_dispatch_uses_live_providers(graph, arguments):
    """Keep observable degree, selector and weight providers on their owner.

    Ordinary Graph/DiGraph dictionaries and builtin selectors can retain the
    cached native conversion. Check types before consuming an iterable or
    reading a custom mapping: those actions belong to the algorithm itself.
    """
    import networkx as nx
    from networkx.classes import coreviews, reportviews

    plain_keys = (str, int, float, bool, bytes, type(None))
    nodes = arguments.get("nodes")
    if nodes is not None and type(nodes) not in plain_keys:
        if type(nodes) is range:
            pass
        elif type(nodes) in (list, tuple, set, frozenset):
            if any(type(node) not in plain_keys for node in nodes):
                return True
        else:
            return True
    if any(type(arguments.get(name, "in+out")) is not str for name in ("source", "target")):
        return True
    if type(graph) not in (nx.Graph, nx.DiGraph):
        return True
    storage = vars(graph)
    if "_graph" in storage or any(name in storage for name in (
        "is_directed", "is_multigraph", "neighbors", "predecessors", "successors",
        "nbunch_iter", "__iter__", "__getitem__", "__len__", "number_of_nodes",
    )):
        return True

    directed = type(graph) is nx.DiGraph
    degree_types = {
        "degree": reportviews.DiDegreeView if directed else reportviews.DegreeView,
    }
    if directed:
        degree_types.update(in_degree=reportviews.InDegreeView, out_degree=reportviews.OutDegreeView)
    for name, view_type in degree_types.items():
        if name in storage and (
            type(storage[name]) is not view_type or storage[name]._graph is not graph
        ):
            return True
    if "nodes" in storage and (
        type(storage["nodes"]) is not reportviews.NodeView
        or storage["nodes"]._nodes is not graph._node
    ):
        return True
    for name, rows in (("adj", graph._adj),) + (
        (("succ", graph._succ), ("pred", graph._pred)) if directed else ()
    ):
        if name in storage and (
            type(storage[name]) is not coreviews.AdjacencyView
            or storage[name]._atlas is not rows
        ):
            return True

    if type(graph._node) is not dict or type(graph._adj) is not dict:
        return True
    if any(type(node) not in plain_keys for node in graph._node):
        return True
    if any(type(node) not in plain_keys for node in graph._adj):
        return True
    if list(graph._adj) != list(graph._node):
        return True
    reverse = graph._pred if directed else graph._adj
    if type(reverse) is not dict or any(type(node) not in plain_keys for node in reverse):
        return True
    if list(reverse) != list(graph._node):
        return True
    if any(type(row) is not dict for row in reverse.values()):
        return True
    for node, row in graph._adj.items():
        if type(row) is not dict:
            return True
        for neighbor, attrs in row.items():
            if type(neighbor) not in plain_keys or type(attrs) is not dict:
                return True
            if neighbor not in reverse or reverse[neighbor].get(node) is not attrs:
                # Assigned asymmetric rows cannot be represented by a native
                # graph with one shared edge dictionary or coherent pred/succ.
                return True
    if directed and sum(map(len, reverse.values())) != sum(map(len, graph._adj.values())):
        return True

    weight = arguments.get("weight")
    return weight is not None and _johnson_dispatch_uses_live_providers(graph, weight)


def _johnson_dispatch_uses_live_providers(graph, weight):
    """Keep Johnson callbacks and exact numeric protocols on the source graph."""
    from math import isfinite
    import networkx as nx

    if type(weight) is not str:
        return True
    if type(graph) not in (nx.Graph, nx.DiGraph) or "_graph" in vars(graph):
        return True
    if type(graph._node) is not dict or type(graph._adj) is not dict:
        return True
    if any(type(node) not in (str, int, float, bool) for node in graph._node):
        return True
    for row in graph._adj.values():
        if type(row) is not dict:
            return True
        for attrs in row.values():
            if type(attrs) is not dict:
                return True
            if any(type(key) not in (str, int, float, bool, type(None)) for key in attrs):
                return True
            # Empty strings are literal selectors too. Inspect only plain
            # dictionaries so deciding whether to convert invokes no providers.
            value = attrs.get(weight, 1)
            if type(value) not in (int, float, bool):
                return True
            if type(value) is float and not isfinite(value):
                return True
    return False


def _louvain_dispatch_uses_live_providers(graph, arguments):
    """Admit ordinary eager Louvain inputs without consuming their protocols."""
    from math import isfinite

    source = fnx.community
    random_class = source._LOUVAIN_RANDOM_CLASS
    if source._random.Random is not random_class or any(
        inspect.getattr_static(random_class, name, None) is not reader
        for name, reader in source._LOUVAIN_RANDOM_PROTOCOL.items()
    ):
        return True
    seed = arguments.get("seed")
    if type(seed) is not int and (
        type(seed) is not random_class
        or any(name in vars(seed) for name in source._LOUVAIN_RANDOM_PROTOCOL)
    ):
        return True
    for name in ("resolution", "threshold"):
        value = arguments.get(name)
        if type(value) is int:
            if not -(2**53) <= value <= 2**53:
                return True
        elif type(value) is not float or not isfinite(value):
            return True
    level = arguments.get("max_level")
    if level is not None and (type(level) is not int or not 0 < level < 2**63):
        return True
    weight = arguments.get("weight", "weight")
    graph_type = type(graph)
    readers = _LOUVAIN_REFERENCE_READERS.get(graph_type)
    if readers is None or type(weight) is not str:
        return True
    if any(inspect.getattr_static(graph_type, name, None) is not reader
           for name, reader in readers.items()):
        return True
    storage = vars(graph)
    cached_views = {"nodes", "edges", "adj", "succ", "pred", "degree", "in_degree", "out_degree"}
    if any(name in storage for name in readers if name not in cached_views):
        return True
    if fnx._weighted_query_uses_live_python_rows(graph, weight):
        return True
    for name, expected_type in _LOUVAIN_DEGREE_TYPES[graph_type].items():
        if name not in storage:
            continue
        view = storage[name]
        if (
            type(view) is not expected_type or view._graph is not graph
            or view._weight is not None or view._nodes is not graph._adj
            or view._succ is not graph._adj
            or view._pred is not storage.get("_pred", graph._adj)
        ):
            return True
    return False


def _spectral_dispatch_uses_live_providers(name, graph, arguments):
    """Recover input providers that can affect an iterative ranking query.

    Ordinary NetworkX dictionaries and numeric vectors can reuse a cached
    native conversion. Custom vector, graph or numeric protocols must act on
    the original graph, even if another algorithm populated that cache first.
    Inspect types before reading a provider so admission has no side effects.
    """
    graph_type = type(graph)
    if graph_type is not _NetworkXGraph and graph_type is not _NetworkXDiGraph:
        return True
    # A class replacement is just as observable as an instance provider.
    # Resolve inherited descriptors statically: DiGraph inherits several
    # Graph readers, and checking only its namespace would miss those changes.
    if any(
        inspect.getattr_static(graph_type, name, None) is not reader
        for name, reader in _SPECTRAL_REFERENCE_READERS[graph_type].items()
    ):
        return True
    storage = vars(graph)
    if "_graph" in storage or any(
        name in storage for name in (
            "is_directed", "is_multigraph", "number_of_nodes", "number_of_edges",
            "nbunch_iter", "neighbors", "adjacency", "get_edge_data",
            "__iter__", "__getitem__", "__len__", "__contains__",
        )
    ):
        return True
    for parameter in ("max_iter", "tol", "alpha", "normalized"):
        if parameter in arguments and type(arguments[parameter]) not in (int, float, bool):
            return True
    for parameter in ("nstart", "beta"):
        value = arguments.get(parameter)
        if value is None or type(value) in (int, float, bool):
            continue
        if (
            type(value) is not dict
            or any(type(key) not in (str, int, float, bool) for key in value)
            or any(type(item) not in (int, float, bool) for item in value.values())
        ):
            return True
    weight = arguments.get("weight")
    if weight is not None and type(weight) is not str:
        return True
    # The shared admission checks node protocols, reciprocal storage and
    # cached reader identities without invoking user mappings. Spectral
    # iteration reads G[n], so an assigned adjacency reader must survive even
    # a cold conversion, as must a size callback that changes later rows.
    if fnx._weighted_query_uses_live_python_rows(graph, weight):
        return True
    if name == "katz_centrality" and weight is None:
        # NetworkX's weight=None conversion hint drops edge attrs, but
        # iterative Katz still looks up the literal None key.
        if any(None in attrs for row in graph._adj.values() for attrs in row.values()):
            return True
    return False

# These APIs have independently observable graph and auxiliary inputs.
# A converted graph may also be supplied explicitly as an auxiliary,
# so its weak source marker cannot identify every owner. NetworkX calls can_run with
# original arguments, then looks up the callable before converting anything.
# Capture that single invocation in the returned wrapper; nested conversions
# and other execution contexts cannot replace its original inputs.
_DISJOINT_ALGORITHMS = frozenset({"edge_disjoint_paths", "node_disjoint_paths"})
_AUXILIARY_GRAPH_ALGORITHMS = _DISJOINT_ALGORITHMS | _LOCAL_CONNECTIVITY_ALGORITHMS
_AUXILIARY_GRAPH_CALL_INPUTS = ContextVar("franken_networkx_auxiliary_graph_inputs", default=None)
_BINARY_GRAPH_OPERATORS = frozenset(
    {
        "union", "compose", "intersection", "difference", "symmetric_difference",
        "disjoint_union", "cartesian_product", "tensor_product",
        "lexicographic_product", "strong_product",
        "rooted_product", "modular_product", "corona_product", "full_join",
    }
)
_GRAPH_SEQUENCE_OPERATORS = frozenset(
    {"compose_all", "union_all", "intersection_all", "disjoint_union_all"}
)
_GRAPH_SEQUENCE_CALL_INPUTS = ContextVar("franken_networkx_graph_sequence_inputs", default=None)
_ISOMORPHISM_INPUT_ALGORITHMS = frozenset(
    {
        "is_isomorphic", "vf2pp_is_isomorphic",
        "vf2pp_isomorphism", "vf2pp_all_isomorphisms",
    }
)
_PAIRED_GRAPH_ALGORITHMS = frozenset(
    {
        "graph_edit_distance", "optimal_edit_paths",
        "optimize_edit_paths", "optimize_graph_edit_distance",
        "build_flow_dict",
    }
) | _BINARY_GRAPH_OPERATORS | _ISOMORPHISM_INPUT_ALGORITHMS
_PAIRED_GRAPH_CALL_INPUTS = ContextVar("franken_networkx_paired_inputs", default=None)


def _conversion_weights_match(converted, source, weight):
    """Check the selected weights after admission of ordinary Python rows.

    NetworkX invalidates its conversions on graph mutators, but assigning
    through G[u][v] bypasses those hooks. Compare immutable scalar references
    in adjacency order, including every parallel edge. Identity distinguishes
    e.g. 3 from 3.0 and signed zeros without invoking equality or losing bits.
    Conversions made for other algorithms may have no such record.
    """
    record = vars(converted).get("_fnx_conversion_weights")
    if record is None or record[0] != weight:
        return False
    expected = iter(record[1])
    multi = source.is_multigraph()
    for row in source._adj.values():
        for data in row.values():
            for attrs in data.values() if multi else (data,):
                if attrs.get(weight, 1) is not next(expected, None):
                    return False
    return next(expected, None) is None


def _refresh_dispatch_source(graph):
    """Associate cached conversions with the graph used for this invocation."""
    if isinstance(graph, (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph)):
        # An explicitly supplied native graph is an independent input, even if
        # it was originally produced by convert_from_nx and then modified.
        vars(graph).pop("_fnx_networkx_source", None)
        return
    cache = getattr(graph, "__networkx_cache__", None)
    if cache is None:
        return
    conversions = cache.get("backends", {}).get("franken_networkx", {})
    for converted in conversions.values():
        if isinstance(converted, (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph)):
            # Graph copying/pickling deliberately drops native private fields.
            # can_run receives the caller's graph even on conversion-cache hits.
            converted._fnx_networkx_source = weakref.ref(graph)


def _clear_callback_conversions(graph):
    cache = getattr(graph, "__networkx_cache__", None)
    if cache is not None:
        # A callback may change attributes in place, without a graph mutator
        # clearing conversions. Discard every backend's potentially stale copy.
        cache.pop("backends", None)


def _discard_component_passthrough(graph):
    """Do not let a live-input dispatch cache a foreign graph as native."""
    cache = getattr(graph, "__networkx_cache__", None)
    if cache is None:
        return
    conversions = cache.get("backends", {}).get("franken_networkx", {})
    for key, converted in tuple(conversions.items()):
        if converted is graph:
            del conversions[key]


def _iterate_callback_result(iterator, graph):
    """Invalidate conversions after each lazy callback-driven advancement."""
    try:
        while True:
            try:
                item = next(iterator)
            except StopIteration:
                return
            finally:
                _clear_callback_conversions(graph)
            yield item
    finally:
        try:
            iterator.close()
        finally:
            _clear_callback_conversions(graph)


def _call_with_original_inputs(
    fn, signature, inputs, args, kwargs, *, invalidate_conversions=False
):
    bound = signature.bind(*args, **kwargs)
    originals = []
    for parameter, source_ref in inputs:
        source = source_ref()
        if source is None or not _is_dispatch_conversion(
            bound.arguments.get(parameter), source
        ):
            # A standalone backend call may follow an unrelated can_run
            # probe. Never substitute that probe's graph into a new call.
            return fn(*args, **kwargs)
        originals.append((parameter, source))
    graphs = []
    for parameter, source in originals:
        bound.arguments[parameter] = source
        if not any(source is graph for graph in graphs):
            graphs.append(source)
        _discard_component_passthrough(source)
    # NetworkX converts G and auxiliary, but passes residual through unchanged.
    # Keep solver-owned tokens opaque while invalidating real residual graphs
    # that a solver may mutate or cache during a reentrant backend call.
    residual = bound.arguments.get("residual")
    if residual is not None:
        import networkx as nx

        if issubclass(
            type(residual), (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph, nx.Graph)
        ) and not any(residual is graph for graph in graphs):
            graphs.append(residual)
    if not invalidate_conversions and not callable(bound.arguments.get("flow_func")):
        return fn(*bound.args, **bound.kwargs)

    for graph in graphs:
        _clear_callback_conversions(graph)
    try:
        result = fn(*bound.args, **bound.kwargs)
    finally:
        for graph in graphs:
            _clear_callback_conversions(graph)
    if inspect.isgenerator(result):
        for graph in graphs:
            result = _iterate_callback_result(result, graph)
    return result


def _is_dispatch_conversion(graph, source):
    if graph is source:
        return True
    source_ref = getattr(graph, "__dict__", {}).get("_fnx_networkx_source")
    if isinstance(source_ref, weakref.ReferenceType) and source_ref() is source:
        return True
    cache = getattr(source, "__networkx_cache__", None)
    if cache is None:
        return False
    # Deepcopy and pickle discard private fields on native cached graphs.
    # Their source's cache still establishes the conversion's owner.
    conversions = cache.get("backends", {}).get("franken_networkx", {})
    return any(graph is converted for converted in conversions.values())


def _call_with_original_graph_sequence(fn, signature, inputs, args, kwargs):
    """Recover each graph's owner without consuming an unrelated iterable.

    NetworkX materializes graph-list arguments before consulting the backend.
    Its conversion cache is per graph, so a single invocation can mix original
    native graphs, fresh conversions, cached conversions, and repeated inputs.
    Validate the entire sequence before substituting any of those owners.
    """
    bound = signature.bind(*args, **kwargs)
    converted = bound.arguments.get("graphs")
    if type(converted) not in (list, tuple) or len(converted) != len(inputs):
        return fn(*args, **kwargs)
    originals = [source_ref() for source_ref in inputs]
    if any(
        source is None or not _is_dispatch_conversion(graph, source)
        for graph, source in zip(converted, originals)
    ):
        return fn(*args, **kwargs)

    bound.arguments["graphs"] = originals
    unique_graphs = {id(graph): graph for graph in originals}.values()
    for graph in unique_graphs:
        _clear_callback_conversions(graph)
    try:
        return fn(*bound.args, **bound.kwargs)
    finally:
        for graph in unique_graphs:
            _clear_callback_conversions(graph)

# ---------------------------------------------------------------------------
# Supported algorithm registry
# ---------------------------------------------------------------------------

def _complete_to_chordal_graph_backend_impl(G):
    """Retain the caller's copy and attributes, then normalize only the graph."""
    graph, ordering = fnx.complete_to_chordal_graph(G)
    if isinstance(graph, _NetworkXGraph):
        graph = _nx_to_fnx(graph)
    return graph, ordering


def _k_edge_augmentation_backend_impl(G, k, avail=None, weight=None, partial=False):
    """Defer the owned augmentation until NetworkX advances its iterator."""
    yield from fnx.k_edge_augmentation(
        G, k, avail=avail, weight=weight, partial=partial
    )


def _reverse_backend_impl(G, copy=True):
    """Keep live reverse views, and normalize a copied result to native storage."""
    graph = fnx.reverse(G, copy=copy)
    if copy and isinstance(graph, _NetworkXGraph):
        graph = _nx_to_fnx_for_dispatch(
            graph,
            edge_attrs=None,
            node_attrs=None,
            preserve_edge_attrs=True,
            preserve_node_attrs=True,
            preserve_graph_attrs=True,
        )
    return graph


def _trophic_levels_backend_impl(G, weight="weight"):
    """Use NetworkX's nonempty trophic contract on the dispatch route."""
    graph = fnx._coerce_arg_to_fnx_graph(G)
    if not graph.is_directed():
        raise fnx.NetworkXNotImplemented("not implemented for undirected type")
    # The standalone function intentionally returns {} for an empty graph.
    # Share the strict solver's no-basal-node error with the other trophic APIs.
    return fnx._trophic_levels_compute(graph, weight)


# Maps NetworkX function name -> FrankenNetworkX callable.
# Add new entries here as more algorithms are bound.
_SUPPORTED_ALGORITHMS = {
    # Shortest path
    "shortest_path": fnx.shortest_path,
    "shortest_path_length": fnx.shortest_path_length,
    "has_path": fnx.has_path,
    "average_shortest_path_length": fnx.average_shortest_path_length,
    "dijkstra_path": fnx.dijkstra_path,
    "bellman_ford_path": fnx.bellman_ford_path,
    "johnson": fnx.johnson,
    "floyd_warshall_numpy": fnx.floyd_warshall_numpy,
    # Graph transformations
    "quotient_graph": fnx.quotient_graph,
    "ego_graph": fnx.ego_graph,
    "line_graph": fnx.line_graph,
    "inverse_line_graph": fnx.inverse_line_graph,
    "power": fnx.power,
    "reverse": _reverse_backend_impl,
    "stochastic_graph": fnx.stochastic_graph,
    # Connectivity
    "is_connected": fnx.is_connected,
    "connected_components": fnx.connected_components,
    "number_connected_components": fnx.number_connected_components,
    "node_connectivity": fnx.node_connectivity,
    "minimum_node_cut": fnx.minimum_node_cut,
    "edge_connectivity": fnx.edge_connectivity,
    "minimum_edge_cut": fnx.minimum_edge_cut,
    "local_node_connectivity": fnx.connectivity.local_node_connectivity,
    "build_auxiliary_node_connectivity": fnx.connectivity.build_auxiliary_node_connectivity,
    "build_auxiliary_edge_connectivity": fnx.connectivity.build_auxiliary_edge_connectivity,
    "local_edge_connectivity": fnx.connectivity.local_edge_connectivity,
    "minimum_st_node_cut": fnx.connectivity.minimum_st_node_cut,
    "minimum_st_edge_cut": fnx.connectivity.minimum_st_edge_cut,
    "all_pairs_node_connectivity": fnx.all_pairs_node_connectivity,
    "average_node_connectivity": fnx.average_node_connectivity,
    "gomory_hu_tree": fnx.gomory_hu_tree,
    "edge_disjoint_paths": fnx.edge_disjoint_paths,
    "node_disjoint_paths": fnx.node_disjoint_paths,
    "is_k_edge_connected": fnx.is_k_edge_connected,
    "is_locally_k_edge_connected": fnx.connectivity.is_locally_k_edge_connected,
    "bridge_components": fnx.connectivity.bridge_components,
    "k_edge_components": fnx.k_edge_components,
    "k_edge_subgraphs": fnx.k_edge_subgraphs,
    "k_edge_augmentation": _k_edge_augmentation_backend_impl,
    "k_components": fnx.k_components,
    "all_node_cuts": fnx.all_node_cuts,
    "articulation_points": fnx.articulation_points,
    "bridges": fnx.bridges,
    "chain_decomposition": fnx.chain_decomposition,
    "local_bridges": fnx.local_bridges,
    # Centrality
    "degree_centrality": fnx.degree_centrality,
    "closeness_centrality": fnx.closeness_centrality,
    "harmonic_centrality": fnx.harmonic_centrality,
    # NetworkX's load_centrality alias uses the Newman dispatch name.
    "newman_betweenness_centrality": fnx.load_centrality,
    "edge_load_centrality": fnx.edge_load_centrality,
    "percolation_centrality": fnx.percolation_centrality,
    "constraint": fnx.constraint,
    "local_constraint": fnx.local_constraint,
    "effective_size": fnx.effective_size,
    "katz_centrality": fnx.katz_centrality,
    "betweenness_centrality": fnx.betweenness_centrality,
    "edge_betweenness_centrality": fnx.edge_betweenness_centrality,
    "betweenness_centrality_subset": fnx.betweenness_centrality_subset,
    "edge_betweenness_centrality_subset": fnx.edge_betweenness_centrality_subset,
    "current_flow_betweenness_centrality": fnx.current_flow_betweenness_centrality,
    "edge_current_flow_betweenness_centrality": fnx.edge_current_flow_betweenness_centrality,
    "current_flow_closeness_centrality": fnx.current_flow_closeness_centrality,
    "approximate_current_flow_betweenness_centrality": fnx.approximate_current_flow_betweenness_centrality,
    "current_flow_betweenness_centrality_subset": fnx.current_flow_betweenness_centrality_subset,
    "edge_current_flow_betweenness_centrality_subset": fnx.edge_current_flow_betweenness_centrality_subset,
    "effective_graph_resistance": fnx.effective_graph_resistance,
    "resistance_distance": fnx.resistance_distance,
    "kemeny_constant": fnx.kemeny_constant,
    "algebraic_connectivity": fnx.algebraic_connectivity,
    "fiedler_vector": fnx.fiedler_vector,
    "spectral_ordering": fnx.spectral_ordering,
    "spectral_bisection": fnx.spectral_bisection,
    "eigenvector_centrality": fnx.eigenvector_centrality,
    # These routines choose their own native snapshot and matrix attributes.
    # Preserve the caller even if a prior query cached a restricted conversion.
    "eigenvector_centrality_numpy": fnx.eigenvector_centrality_numpy,
    "katz_centrality_numpy": fnx.katz_centrality_numpy,
    "laplacian_centrality": fnx.laplacian_centrality,
    "second_order_centrality": fnx.second_order_centrality,
    "subgraph_centrality": fnx.subgraph_centrality,
    "subgraph_centrality_exp": fnx.subgraph_centrality_exp,
    "communicability_betweenness_centrality": fnx.communicability_betweenness_centrality,
    "estrada_index": fnx.estrada_index,
    "trophic_levels": _trophic_levels_backend_impl,
    "trophic_differences": fnx.trophic_differences,
    "trophic_incoherence_parameter": fnx.trophic_incoherence_parameter,
    "dispersion": fnx.dispersion,
    "prominent_group": fnx.prominent_group,
    "communicability": fnx.communicability,
    "communicability_exp": fnx.communicability_exp,
    "google_matrix": fnx.google_matrix,
    "simrank_similarity": fnx.simrank_similarity,
    "panther_similarity": fnx.panther_similarity,
    "panther_vector_similarity": fnx.panther_vector_similarity,
    "generate_random_paths": fnx.generate_random_paths,
    "directed_laplacian_matrix": fnx.directed_laplacian_matrix,
    "directed_combinatorial_laplacian_matrix": fnx.directed_combinatorial_laplacian_matrix,
    "modularity_matrix": fnx.modularity_matrix,
    "directed_modularity_matrix": fnx.directed_modularity_matrix,
    "bethe_hessian_matrix": fnx.bethe_hessian_matrix,
    # Semi-supervised classification consumes both edge weights and node labels.
    "harmonic_function": fnx.node_classification.harmonic_function,
    "local_and_global_consistency": fnx.node_classification.local_and_global_consistency,
    "pagerank": fnx.pagerank,
    "hits": fnx.hits,
    "voterank": fnx.voterank,
    "average_neighbor_degree": fnx.average_neighbor_degree,
    "degree_assortativity_coefficient": fnx.degree_assortativity_coefficient,
    "node_attribute_xy": fnx.node_attribute_xy,
    "node_degree_xy": fnx.node_degree_xy,
    "attribute_mixing_dict": fnx.attribute_mixing_dict,
    "attribute_mixing_matrix": fnx.attribute_mixing_matrix,
    "degree_mixing_dict": fnx.degree_mixing_dict,
    "degree_mixing_matrix": fnx.degree_mixing_matrix,
    "attribute_assortativity_coefficient": fnx.attribute_assortativity_coefficient,
    "numeric_assortativity_coefficient": fnx.numeric_assortativity_coefficient,
    "degree_pearson_correlation_coefficient": fnx.degree_pearson_correlation_coefficient,
    # Clustering
    "clustering": fnx.clustering,
    "average_clustering": fnx.average_clustering,
    "transitivity": fnx.transitivity,
    "generalized_degree": fnx.generalized_degree,
    "triangles": fnx.triangles,
    "square_clustering": fnx.square_clustering,
    # Cliques
    "find_cliques": fnx.find_cliques,
    # Matching
    "maximal_matching": fnx.maximal_matching,
    "max_weight_matching": fnx.max_weight_matching,
    "min_weight_matching": fnx.min_weight_matching,
    "min_edge_cover": fnx.min_edge_cover,
    # NetworkX's maximum_matching is an alias of hopcroft_karp_matching and
    # dispatches under that canonical name.
    "hopcroft_karp_matching": fnx.bipartite.hopcroft_karp_matching,
    "eppstein_matching": fnx.bipartite.eppstein_matching,
    "to_vertex_cover": fnx.bipartite.to_vertex_cover,
    "minimum_weight_full_matching": fnx.bipartite.minimum_weight_full_matching,
    # Bipartite partitions, live degrees, centralities and clustering
    "color": fnx.bipartite.color,
    "sets": fnx.bipartite.sets,
    "degrees": fnx.bipartite.degrees,
    "is_bipartite_node_set": fnx.bipartite.is_bipartite_node_set,
    "bipartite_degree_centrality": fnx.bipartite.degree_centrality,
    "bipartite_betweenness_centrality": fnx.bipartite.betweenness_centrality,
    "bipartite_closeness_centrality": fnx.bipartite.closeness_centrality,
    "latapy_clustering": fnx.bipartite.latapy_clustering,
    "bipartite_average_clustering": fnx.bipartite.average_clustering,
    "robins_alexander_clustering": fnx.bipartite.robins_alexander_clustering,
    "node_redundancy": fnx.bipartite.node_redundancy,
    "bipartite_min_edge_cover": fnx.bipartite.min_edge_cover,
    "biadjacency_matrix": fnx.bipartite.biadjacency_matrix,
    "from_biadjacency_matrix": fnx.bipartite.from_biadjacency_matrix,
    # Bipartite projections
    "projected_graph": fnx.bipartite.projected_graph,
    "weighted_projected_graph": fnx.bipartite.weighted_projected_graph,
    "collaboration_weighted_projected_graph": fnx.bipartite.collaboration_weighted_projected_graph,
    "generic_weighted_projected_graph": fnx.bipartite.generic_weighted_projected_graph,
    "overlap_weighted_projected_graph": fnx.bipartite.overlap_weighted_projected_graph,
    # Flow
    "build_residual_network": fnx.flow.build_residual_network,
    "detect_unboundedness": fnx.flow.detect_unboundedness,
    "build_flow_dict": fnx.flow.build_flow_dict,
    "edmonds_karp": fnx.flow.edmonds_karp,
    "dinitz": fnx.flow.dinitz,
    "shortest_augmenting_path": fnx.flow.shortest_augmenting_path,
    "preflow_push": fnx.flow.preflow_push,
    "boykov_kolmogorov": fnx.flow.boykov_kolmogorov,
    "maximum_flow": fnx.maximum_flow,
    "maximum_flow_value": fnx.maximum_flow_value,
    "capacity_scaling": fnx.capacity_scaling,
    "cost_of_flow": fnx._cost_of_flow_backend_impl,
    "flow_hierarchy": fnx.flow_hierarchy,
    "max_flow_min_cost": fnx.max_flow_min_cost,
    "min_cost_flow": fnx.min_cost_flow,
    "min_cost_flow_cost": fnx.min_cost_flow_cost,
    "network_simplex": fnx.network_simplex,
    "minimum_cut": fnx.minimum_cut,
    "minimum_cut_value": fnx.minimum_cut_value,
    "stoer_wagner": fnx.stoer_wagner,
    # Distance / measures
    "density": fnx.density,
    "eccentricity": fnx.eccentricity,
    "diameter": fnx.diameter,
    "radius": fnx.radius,
    "center": fnx.center,
    "periphery": fnx.periphery,
    "harmonic_diameter": fnx.harmonic_diameter,
    # Tree / forest / bipartite / coloring / core
    "is_tree": fnx.is_tree,
    "from_prufer_sequence": fnx.from_prufer_sequence,
    "to_prufer_sequence": fnx.to_prufer_sequence,
    "is_forest": fnx.is_forest,
    "is_bipartite": fnx.is_bipartite,
    # Retain the older backend alias; NetworkX 3.6 dispatches this as "sets".
    "bipartite_sets": fnx.bipartite.sets,
    "greedy_color": fnx.greedy_color,
    "core_number": fnx.core_number,
    "k_core": fnx.k_core,
    "k_shell": fnx.k_shell,
    "k_crust": fnx.k_crust,
    "k_corona": fnx.k_corona,
    "k_truss": fnx.k_truss,
    "onion_layers": fnx.onion_layers,
    "number_of_spanning_trees": fnx.number_of_spanning_trees,
    "partition_spanning_tree": fnx.partition_spanning_tree,
    "random_spanning_tree": fnx.random_spanning_tree,
    "maximum_branching": fnx.maximum_branching,
    "maximum_spanning_arborescence": fnx.maximum_spanning_arborescence,
    "minimum_spanning_edges": fnx.minimum_spanning_edges,
    "minimum_branching": fnx.minimum_branching,
    # br-r37-c1-0epvo: minimal_branching is registered using the private
    # backend-only implementation so ``fnx.algorithms.tree.branchings.minimal_branching`` stays
    # AttributeError (matching nx's namespace contract — see
    # test_branching_weight_minimal_branching_only_at_branchings_namespace).
    "minimal_branching": fnx._minimal_branching_backend_impl,
    "minimum_spanning_arborescence": fnx.minimum_spanning_arborescence,
    "minimum_spanning_tree": fnx.minimum_spanning_tree,
    # Euler
    "is_eulerian": fnx.is_eulerian,
    "has_eulerian_path": fnx.has_eulerian_path,
    "is_semieulerian": fnx.is_semieulerian,
    "eulerian_circuit": fnx.eulerian_circuit,
    "eulerian_path": fnx.eulerian_path,
    "eulerize": fnx.eulerize,
    # Paths / cycles
    "all_shortest_paths": fnx.all_shortest_paths,
    "all_simple_paths": fnx.all_simple_paths,
    "all_simple_edge_paths": fnx.all_simple_edge_paths,
    "cycle_basis": fnx.cycle_basis,
    # Operators
    "complement": fnx.complement,
    # Efficiency
    "efficiency": fnx.efficiency,
    "global_efficiency": fnx.global_efficiency,
    "local_efficiency": fnx.local_efficiency,
    # Broadcasting
    "tree_broadcast_center": fnx.tree_broadcast_center,
    "tree_broadcast_time": fnx.tree_broadcast_time,
    # Shortest path — additional
    "multi_source_dijkstra": fnx.multi_source_dijkstra,
    "voronoi_cells": fnx.voronoi_cells,
    # Traversal — BFS
    "bfs_edges": fnx.bfs_edges,
    "bfs_tree": fnx.bfs_tree,
    "bfs_predecessors": fnx.bfs_predecessors,
    "bfs_successors": fnx.bfs_successors,
    "bfs_layers": fnx.bfs_layers,
    "descendants_at_distance": fnx.descendants_at_distance,
    "generic_bfs_edges": fnx.generic_bfs_edges,
    "bfs_labeled_edges": fnx.bfs_labeled_edges,
    "bfs_beam_edges": fnx.bfs_beam_edges,
    # Traversal — DFS
    "dfs_edges": fnx.dfs_edges,
    "dfs_tree": fnx.dfs_tree,
    "dfs_predecessors": fnx.dfs_predecessors,
    "dfs_successors": fnx.dfs_successors,
    "dfs_preorder_nodes": fnx.dfs_preorder_nodes,
    "dfs_postorder_nodes": fnx.dfs_postorder_nodes,
    "dfs_labeled_edges": fnx.dfs_labeled_edges,
    # DAG
    "has_cycle": fnx.dag.has_cycle,
    "colliders": fnx.dag.colliders,
    "v_structures": fnx.dag.v_structures,
    "root_to_leaf_paths": fnx.dag.root_to_leaf_paths,
    "dag_to_branching": fnx.dag_to_branching,
    "moral_graph": fnx.moral_graph,
    "junction_tree": fnx.junction_tree,
    "all_topological_sorts": fnx.all_topological_sorts,
    "topological_sort": fnx.topological_sort,
    "topological_generations": fnx.topological_generations,
    "dag_longest_path": fnx.dag_longest_path,
    "dag_longest_path_length": fnx.dag_longest_path_length,
    # br-r37-c1-yrtsz: fnx.lexicographical_topological_sort was a typo
    # alias removed from top level (br-r37-c1-hoqqp). nx's canonical
    # name is ``lexicographical_topological_sort`` (with the trailing
    # "al"); use the correctly-spelled fnx wrapper.
    "lexicographical_topological_sort": fnx.lexicographical_topological_sort,
    "is_directed_acyclic_graph": fnx.is_directed_acyclic_graph,
    "ancestors": fnx.ancestors,
    "descendants": fnx.descendants,
    # Link prediction
    "common_neighbors": fnx.common_neighbors,
    "jaccard_coefficient": fnx.jaccard_coefficient,
    "adamic_adar_index": fnx.adamic_adar_index,
    "preferential_attachment": fnx.preferential_attachment,
    "resource_allocation_index": fnx.resource_allocation_index,
    "cn_soundarajan_hopcroft": fnx.cn_soundarajan_hopcroft,
    "ra_index_soundarajan_hopcroft": fnx.ra_index_soundarajan_hopcroft,
    "within_inter_cluster": fnx.within_inter_cluster,
    "common_neighbor_centrality": fnx.common_neighbor_centrality,
    # Reciprocity
    "overall_reciprocity": fnx.overall_reciprocity,
    "reciprocity": fnx.reciprocity,
    # Wiener index
    "wiener_index": fnx.wiener_index,
    "gutman_index": fnx.gutman_index,
    "schultz_index": fnx.schultz_index,
    "hyper_wiener_index": fnx.hyper_wiener_index,
    "closeness_vitality": fnx.closeness_vitality,
    # Graph metrics
    "average_degree_connectivity": fnx.average_degree_connectivity,
    "rich_club_coefficient": fnx.rich_club_coefficient,
    "s_metric": fnx.s_metric,
    # Graph isomorphism. Preserve both callers for attribute readers and
    # matching callbacks; all-mapping search retains its lazy input boundary.
    "is_isomorphic": fnx.is_isomorphic,
    "vf2pp_is_isomorphic": fnx.vf2pp_is_isomorphic,
    "vf2pp_isomorphism": fnx.vf2pp_isomorphism,
    "vf2pp_all_isomorphisms": fnx.vf2pp_all_isomorphisms,
    "could_be_isomorphic": fnx.could_be_isomorphic,
    "fast_could_be_isomorphic": fnx.fast_could_be_isomorphic,
    "faster_could_be_isomorphic": fnx.faster_could_be_isomorphic,
    "weisfeiler_lehman_graph_hash": fnx.weisfeiler_lehman_graph_hash,
    "weisfeiler_lehman_subgraph_hashes": fnx.weisfeiler_lehman_subgraph_hashes,
    # Exact graph edit distance and incremental edit scripts
    "graph_edit_distance": fnx.graph_edit_distance,
    "optimal_edit_paths": fnx.optimal_edit_paths,
    "optimize_edit_paths": fnx.optimize_edit_paths,
    "optimize_graph_edit_distance": fnx.optimize_graph_edit_distance,
    # Conditional independence and minimal separating sets on DAGs
    "is_d_separator": fnx.is_d_separator,
    "is_minimal_d_separator": fnx.is_minimal_d_separator,
    "find_minimal_d_separator": fnx.find_minimal_d_separator,
    # Planarity
    "is_planar": fnx.is_planar,
    "check_planarity": fnx.check_planarity,
    "check_planarity_recursive": fnx.planarity.check_planarity_recursive,
    # Barycenter
    "barycenter": fnx.barycenter,
    # A* shortest path
    "astar_path": fnx.astar_path,
    "astar_path_length": fnx.astar_path_length,
    "shortest_simple_paths": fnx.shortest_simple_paths,
    # Approximation algorithms
    "min_weighted_vertex_cover": fnx.approximation.min_weighted_vertex_cover,
    "maximal_independent_set": fnx.maximal_independent_set,
    # These namespace functions now have owned implementations. Register those
    # implementations, never the upstream dispatchable objects (br-r37-c1-egjfn).
    "ramsey_R2": fnx.approximation.ramsey_R2,
    "clique_removal": fnx.approximation.clique_removal,
    "maximum_independent_set": fnx.approximation.maximum_independent_set,
    "max_clique": fnx.approximation.max_clique,
    "treewidth_min_degree": fnx.approximation.treewidth_min_degree,
    "treewidth_min_fill_in": fnx.approximation.treewidth_min_fill_in,
    "steiner_tree": fnx.approximation.steiner_tree,
    "metric_closure": fnx.approximation.metric_closure,
    "large_clique_size": fnx.approximation.large_clique_size,
    "spanner": fnx.spanner,
    # Strongly connected components
    "strongly_connected_components": fnx.strongly_connected_components,
    "number_strongly_connected_components": fnx.number_strongly_connected_components,
    "is_strongly_connected": fnx.is_strongly_connected,
    # Weakly connected components
    "weakly_connected_components": fnx.weakly_connected_components,
    "number_weakly_connected_components": fnx.number_weakly_connected_components,
    "is_weakly_connected": fnx.is_weakly_connected,
    # Transitive closure/reduction
    "transitive_closure": fnx.transitive_closure,
    "transitive_closure_dag": fnx.transitive_closure_dag,
    "transitive_reduction": fnx.transitive_reduction,
    # Maximum spanning tree
    "maximum_spanning_edges": fnx.maximum_spanning_edges,
    "maximum_spanning_tree": fnx.maximum_spanning_tree,
    # Condensation
    "condensation": fnx.condensation,
    # All-pairs shortest paths
    "all_pairs_shortest_path": fnx.all_pairs_shortest_path,
    "all_pairs_shortest_path_length": fnx.all_pairs_shortest_path_length,
    # Graph predicates & utilities
    "is_empty": fnx.is_empty,
    "non_neighbors": fnx.non_neighbors,
    "number_of_cliques": fnx.number_of_cliques,
    "all_triangles": fnx.all_triangles,
    "node_clique_number": fnx.node_clique_number,
    "enumerate_all_cliques": fnx.enumerate_all_cliques,
    "find_cliques_recursive": fnx.find_cliques_recursive,
    "chordal_graph_cliques": fnx.chordal_graph_cliques,
    "chordal_graph_treewidth": fnx.chordal_graph_treewidth,
    "is_chordal": fnx.is_chordal,
    "complete_to_chordal_graph": _complete_to_chordal_graph_backend_impl,
    "make_max_clique_graph": fnx.make_max_clique_graph,
    "ring_of_cliques": fnx.ring_of_cliques,
    # Dispatchable I/O and conversion helpers. NetworkX does not dispatch
    # write_* helpers, node_link_data, or to_dict_of_dicts, so they are
    # intentionally absent from the backend registry.
    "parse_edgelist": fnx.parse_edgelist,
    "read_edgelist": fnx.read_edgelist,
    "read_weighted_edgelist": fnx.read_weighted_edgelist,
    "parse_adjlist": fnx.parse_adjlist,
    "read_adjlist": fnx.read_adjlist,
    "parse_multiline_adjlist": fnx.parse_multiline_adjlist,
    "read_multiline_adjlist": fnx.read_multiline_adjlist,
    "parse_gml": fnx.parse_gml,
    "read_gml": fnx.read_gml,
    "read_graphml": fnx.read_graphml,
    "parse_graphml": fnx.parse_graphml,
    "read_gexf": fnx.read_gexf,
    "parse_pajek": fnx.parse_pajek,
    "read_pajek": fnx.read_pajek,
    "parse_leda": fnx.parse_leda,
    "read_leda": fnx.read_leda,
    "from_graph6_bytes": fnx.from_graph6_bytes,
    "read_graph6": fnx.read_graph6,
    "from_sparse6_bytes": fnx.from_sparse6_bytes,
    "read_sparse6": fnx.read_sparse6,
    "adjacency_graph": fnx.adjacency_graph,
    "cytoscape_graph": fnx.cytoscape_graph,
    "node_link_graph": fnx.node_link_graph,
    "tree_graph": fnx.tree_graph,
    "from_pydot": _fnx_pydot.from_pydot,
    "pydot_read_dot": _fnx_pydot.read_dot,
    "to_numpy_array": fnx.to_numpy_array,
    "from_numpy_array": fnx.from_numpy_array,
    "to_scipy_sparse_array": fnx.to_scipy_sparse_array,
    "adjacency_matrix": fnx.adjacency_matrix,
    "laplacian_matrix": fnx.laplacian_matrix,
    "normalized_laplacian_matrix": fnx.normalized_laplacian_matrix,
    "incidence_matrix": fnx.incidence_matrix,
    "from_scipy_sparse_array": fnx.from_scipy_sparse_array,
    "from_dict_of_dicts": fnx.from_dict_of_dicts,
    "from_dict_of_lists": fnx.from_dict_of_lists,
    "to_dict_of_lists": fnx.to_dict_of_lists,
    "from_edgelist": fnx.from_edgelist,
    "to_edgelist": fnx.to_edgelist,
    "convert_node_labels_to_integers": fnx.convert_node_labels_to_integers,
    "from_pandas_edgelist": fnx.from_pandas_edgelist,
    "to_pandas_edgelist": fnx.to_pandas_edgelist,
    "from_pandas_adjacency": fnx.from_pandas_adjacency,
    "to_pandas_adjacency": fnx.to_pandas_adjacency,
    # Classic graph generators
    "path_graph": fnx.path_graph,
    "cycle_graph": fnx.cycle_graph,
    "star_graph": fnx.star_graph,
    "complete_graph": fnx.complete_graph,
    "empty_graph": fnx.empty_graph,
    "gnp_random_graph": fnx.gnp_random_graph,
    "watts_strogatz_graph": fnx.watts_strogatz_graph,
    "barabasi_albert_graph": fnx.barabasi_albert_graph,
    # These owned generators accept the original RNG and constructor arguments.
    # In particular, supplied graphs must reach the generator itself so that
    # create_using and scale_free_graph(initial_graph=...) preserve identity.
    "fast_gnp_random_graph": fnx.fast_gnp_random_graph,
    "gnm_random_graph": fnx.gnm_random_graph,
    "dense_gnm_random_graph": fnx.dense_gnm_random_graph,
    "newman_watts_strogatz_graph": fnx.newman_watts_strogatz_graph,
    "connected_watts_strogatz_graph": fnx.connected_watts_strogatz_graph,
    "random_regular_graph": fnx.random_regular_graph,
    "configuration_model": fnx.configuration_model,
    "directed_configuration_model": fnx.directed_configuration_model,
    "expected_degree_graph": fnx.expected_degree_graph,
    "havel_hakimi_graph": fnx.havel_hakimi_graph,
    "directed_havel_hakimi_graph": fnx.directed_havel_hakimi_graph,
    "degree_sequence_tree": fnx.degree_sequence_tree,
    "joint_degree_graph": fnx.joint_degree_graph,
    "directed_joint_degree_graph": fnx.directed_joint_degree_graph,
    "powerlaw_cluster_graph": fnx.powerlaw_cluster_graph,
    "dual_barabasi_albert_graph": fnx.dual_barabasi_albert_graph,
    "extended_barabasi_albert_graph": fnx.extended_barabasi_albert_graph,
    "scale_free_graph": fnx.scale_free_graph,
    "stochastic_block_model": fnx.stochastic_block_model,
    "random_partition_graph": fnx.random_partition_graph,
    "planted_partition_graph": fnx.planted_partition_graph,
    "gaussian_random_partition_graph": fnx.gaussian_random_partition_graph,
    "balanced_tree": fnx.balanced_tree,
    "barbell_graph": fnx.barbell_graph,
    "bull_graph": fnx.bull_graph,
    "chvatal_graph": fnx.chvatal_graph,
    "cubical_graph": fnx.cubical_graph,
    "desargues_graph": fnx.desargues_graph,
    "diamond_graph": fnx.diamond_graph,
    "dodecahedral_graph": fnx.dodecahedral_graph,
    "frucht_graph": fnx.frucht_graph,
    "heawood_graph": fnx.heawood_graph,
    "house_graph": fnx.house_graph,
    "house_x_graph": fnx.house_x_graph,
    "icosahedral_graph": fnx.icosahedral_graph,
    "krackhardt_kite_graph": fnx.krackhardt_kite_graph,
    "moebius_kantor_graph": fnx.moebius_kantor_graph,
    "octahedral_graph": fnx.octahedral_graph,
    "pappus_graph": fnx.pappus_graph,
    "petersen_graph": fnx.petersen_graph,
    "sedgewick_maze_graph": fnx.sedgewick_maze_graph,
    "tetrahedral_graph": fnx.tetrahedral_graph,
    "truncated_cube_graph": fnx.truncated_cube_graph,
    "truncated_tetrahedron_graph": fnx.truncated_tetrahedron_graph,
    "tutte_graph": fnx.tutte_graph,
    "hoffman_singleton_graph": fnx.hoffman_singleton_graph,
    "generalized_petersen_graph": fnx.generalized_petersen_graph,
    "wheel_graph": fnx.wheel_graph,
    "ladder_graph": fnx.ladder_graph,
    "circular_ladder_graph": fnx.circular_ladder_graph,
    "lollipop_graph": fnx.lollipop_graph,
    "tadpole_graph": fnx.tadpole_graph,
    "turan_graph": fnx.turan_graph,
    "windmill_graph": fnx.windmill_graph,
    "hypercube_graph": fnx.hypercube_graph,
    "complete_bipartite_graph": fnx.complete_bipartite_graph,
    "complete_multipartite_graph": fnx.complete_multipartite_graph,
    "grid_2d_graph": fnx.grid_2d_graph,
    "null_graph": fnx.null_graph,
    "trivial_graph": fnx.trivial_graph,
    "binomial_tree": fnx.binomial_tree,
    "full_rary_tree": fnx.full_rary_tree,
    "circulant_graph": fnx.circulant_graph,
    "kneser_graph": fnx.kneser_graph,
    "paley_graph": fnx.paley_graph,
    "chordal_cycle_graph": fnx.chordal_cycle_graph,
    # Single-source shortest paths
    "single_source_shortest_path": fnx.single_source_shortest_path,
    "single_source_shortest_path_length": fnx.single_source_shortest_path_length,
    # Dominating set
    "dominating_set": fnx.dominating_set,
    "is_dominating_set": fnx.is_dominating_set,
    "connected_dominating_set": fnx.connected_dominating_set,
    "is_connected_dominating_set": fnx.is_connected_dominating_set,
    # Community detection
    "louvain_communities": fnx.community.louvain_communities,
    # br-r37-c1-81vo1: the native levels; the fallback is pinned to networkx.
    "louvain_partitions": fnx.community.louvain_partitions,
    "leiden_communities": fnx.community.leiden_communities,
    "leiden_partitions": fnx.community.leiden_partitions,
    # br-r37-c1-epic-native-algorithms-1g0lj.3: networkx's CNM loop natively. Its
    # fallback calls networkx with backend="networkx", so this cannot ping-pong.
    "greedy_modularity_communities": fnx.community.greedy_modularity_communities,
    # br-r37-c1-ecua7: registered using the private backend-only impl
    # so ``fnx.community.modularity`` stays AttributeError (matching nx's namespace
    # — nx exposes modularity only at nx.community.modularity).
    "modularity": fnx._modularity_backend_impl,
    # Quality reports read the caller's partition and graph directly. The
    # edge-count helpers are owned implementations, not dispatch re-exports.
    "is_partition": fnx.community.is_partition,
    # NetworkX validates before dispatch. A second validation would consume
    # one-shot partition iterables again and change their error contract.
    "partition_quality": fnx.community._partition_quality,
    "intra_community_edges": fnx.community.intra_community_edges,
    "inter_community_edges": fnx.community.inter_community_edges,
    "inter_community_non_edges": fnx.community.inter_community_non_edges,
    # These exports now have owned implementations in community.py. Lazy
    # algorithms retain the caller's graph until their first advancement.
    "label_propagation_communities": fnx.community.label_propagation_communities,
    "asyn_lpa_communities": fnx.community.asyn_lpa_communities,
    "fast_label_propagation_communities": fnx.community.fast_label_propagation_communities,
    "girvan_newman": fnx.community.girvan_newman,
    "k_clique_communities": fnx.community.k_clique_communities,
    "kernighan_lin_bisection": fnx.community.kernighan_lin_bisection,
    "asyn_fluidc": fnx.community.asyn_fluidc,
    "edge_betweenness_partition": fnx.community.edge_betweenness_partition,
    "edge_current_flow_betweenness_partition": fnx.community.edge_current_flow_betweenness_partition,
    "lukes_partitioning": fnx.community.lukes_partitioning,
    "naive_greedy_modularity_communities": fnx.community.naive_greedy_modularity_communities,
    # Attribute setters / getters. br-r37-c1-l2j31: nx flags
    # ``set_*_attributes`` as mutation-preserving so the dispatcher
    # refuses to auto-convert fnx graphs to nx (the mutation would
    # land on a throwaway copy). Register fnx's wrappers so the
    # dispatcher routes the fnx graph in directly and the user's
    # in-place mutation reaches the underlying graph.
    "set_node_attributes": fnx.set_node_attributes,
    "set_edge_attributes": fnx.set_edge_attributes,
    "get_node_attributes": fnx.get_node_attributes,
    "get_edge_attributes": fnx.get_edge_attributes,
    # br-r37-c1-tq78w: same mutation-preserving dispatch family.
    # ``copy=False`` paths mutate the input graph; without these
    # entries the dispatcher raises NotImplementedError.
    "relabel_nodes": fnx.relabel_nodes,
    "contracted_nodes": fnx.contracted_nodes,
    "contracted_edge": fnx.contracted_edge,
    "identified_nodes": fnx.identified_nodes,
    # br-r37-c1-frbgb: edge-swap helpers mutate the input graph in
    # place; same dispatch-gap family as the entries above.
    "double_edge_swap": fnx.double_edge_swap,
    "connected_double_edge_swap": fnx.connected_double_edge_swap,
    # br-r37-c1-pq52x: more mutating dispatchables flagged by nx.
    "directed_edge_swap": fnx.directed_edge_swap,
    "incremental_closeness_centrality": fnx.incremental_closeness_centrality,
    "recursive_simple_cycles": fnx.recursive_simple_cycles,
    "remove_edge_attributes": fnx.remove_edge_attributes,
    "remove_node_attributes": fnx.remove_node_attributes,
    # Graph operators
    "union": fnx.union,
    "intersection": fnx.intersection,
    "compose": fnx.compose,
    "difference": fnx.difference,
    "symmetric_difference": fnx.symmetric_difference,
    "disjoint_union": fnx.disjoint_union,
    "compose_all": fnx.compose_all,
    "union_all": fnx.union_all,
    "intersection_all": fnx.intersection_all,
    "disjoint_union_all": fnx.disjoint_union_all,
    "cartesian_product": fnx.cartesian_product,
    "tensor_product": fnx.tensor_product,
    "lexicographic_product": fnx.lexicographic_product,
    "strong_product": fnx.strong_product,
    "rooted_product": fnx.rooted_product,
    "modular_product": fnx.modular_product,
    "corona_product": fnx.corona_product,
    "full_join": fnx.full_join,
    "degree_histogram": fnx.degree_histogram,
    # Tree recognition
    "is_arborescence": fnx.is_arborescence,
    "is_branching": fnx.is_branching,
    # Isolates
    "is_isolate": fnx.is_isolate,
    "isolates": fnx.isolates,
    "number_of_isolates": fnx.number_of_isolates,
    # Boundary
    "cut_size": fnx.cut_size,
    "edge_boundary": fnx.edge_boundary,
    "node_boundary": fnx.node_boundary,
    "normalized_cut_size": fnx.normalized_cut_size,
    "volume": fnx.volume,
    "conductance": fnx.conductance,
    "edge_expansion": fnx.edge_expansion,
    "node_expansion": fnx.node_expansion,
    "boundary_expansion": fnx.boundary_expansion,
    "mixing_expansion": fnx.mixing_expansion,
    # Path validation
    "is_simple_path": fnx.is_simple_path,
    # Matching validators
    "is_matching": fnx.is_matching,
    "is_maximal_matching": fnx.is_maximal_matching,
    "is_perfect_matching": fnx.is_perfect_matching,
    # Cycles
    "simple_cycles": fnx.simple_cycles,
    "chordless_cycles": fnx.chordless_cycles,
    "minimum_cycle_basis": fnx.minimum_cycle_basis,
    "find_cycle": fnx.find_cycle,
    "girth": fnx.girth,
    "find_negative_cycle": fnx.find_negative_cycle,
    # Graph predicates
    "is_graphical": fnx.is_graphical,
    "is_digraphical": fnx.is_digraphical,
    "is_multigraphical": fnx.is_multigraphical,
    "is_pseudographical": fnx.is_pseudographical,
    "is_regular": fnx.is_regular,
    "is_k_regular": fnx.is_k_regular,
    "is_tournament": fnx.is_tournament,
    "is_weighted": fnx.is_weighted,
    "is_negatively_weighted": fnx.is_negatively_weighted,
    "is_path": fnx.is_path,
    "is_distance_regular": fnx.is_distance_regular,
    # DAG algorithms — additional
    "is_aperiodic": fnx.is_aperiodic,
    # Traversal algorithms — additional
    "edge_bfs": fnx.edge_bfs,
    "edge_dfs": fnx.edge_dfs,
    # Matching algorithms — additional
    "is_edge_cover": fnx.is_edge_cover,
    "max_weight_clique": fnx.max_weight_clique,
    "antichains": fnx.antichains,
    "immediate_dominators": fnx.immediate_dominators,
    "dominance_frontiers": fnx.dominance_frontiers,
    "lowest_common_ancestor": fnx.lowest_common_ancestor,
    "all_pairs_lowest_common_ancestor": fnx.all_pairs_lowest_common_ancestor,
    "tree_all_pairs_lowest_common_ancestor": fnx.tree_all_pairs_lowest_common_ancestor,
    # Additional shortest path algorithms
    "dijkstra_path_length": fnx.dijkstra_path_length,
    "dijkstra_predecessor_and_distance": fnx.dijkstra_predecessor_and_distance,
    "bidirectional_dijkstra": fnx.bidirectional_dijkstra,
    "multi_source_dijkstra_path": fnx.multi_source_dijkstra_path,
    "multi_source_dijkstra_path_length": fnx.multi_source_dijkstra_path_length,
    "bellman_ford_path_length": fnx.bellman_ford_path_length,
    "bellman_ford_predecessor_and_distance": fnx.bellman_ford_predecessor_and_distance,
    "goldberg_radzik": fnx.goldberg_radzik,
    "single_source_dijkstra": fnx.single_source_dijkstra,
    "single_source_dijkstra_path": fnx.single_source_dijkstra_path,
    "single_source_dijkstra_path_length": fnx.single_source_dijkstra_path_length,
    "single_source_bellman_ford": fnx.single_source_bellman_ford,
    "single_source_bellman_ford_path": fnx.single_source_bellman_ford_path,
    "single_source_bellman_ford_path_length": fnx.single_source_bellman_ford_path_length,
    "single_target_shortest_path": fnx.single_target_shortest_path,
    "single_target_shortest_path_length": fnx.single_target_shortest_path_length,
    "all_pairs_dijkstra": fnx.all_pairs_dijkstra,
    "all_pairs_dijkstra_path": fnx.all_pairs_dijkstra_path,
    "all_pairs_dijkstra_path_length": fnx.all_pairs_dijkstra_path_length,
    "all_pairs_bellman_ford_path": fnx.all_pairs_bellman_ford_path,
    "all_pairs_bellman_ford_path_length": fnx.all_pairs_bellman_ford_path_length,
    "single_source_all_shortest_paths": fnx.single_source_all_shortest_paths,
    "all_pairs_all_shortest_paths": fnx.all_pairs_all_shortest_paths,
    "floyd_warshall": fnx.floyd_warshall,
    "floyd_warshall_predecessor_and_distance": fnx.floyd_warshall_predecessor_and_distance,
    "bidirectional_shortest_path": fnx.bidirectional_shortest_path,
    "negative_edge_cycle": fnx.negative_edge_cycle,
    "predecessor": fnx.predecessor,
    "path_weight": fnx.path_weight,
    # Additional centrality
    "in_degree_centrality": fnx.in_degree_centrality,
    "out_degree_centrality": fnx.out_degree_centrality,
    "local_reaching_centrality": fnx.local_reaching_centrality,
    "global_reaching_centrality": fnx.global_reaching_centrality,
    "group_degree_centrality": fnx.group_degree_centrality,
    "group_betweenness_centrality": fnx.group_betweenness_centrality,
    "group_closeness_centrality": fnx.group_closeness_centrality,
    "group_in_degree_centrality": fnx.group_in_degree_centrality,
    "group_out_degree_centrality": fnx.group_out_degree_centrality,
    # Component algorithms
    "node_connected_component": fnx.node_connected_component,
    "is_biconnected": fnx.is_biconnected,
    "biconnected_components": fnx.biconnected_components,
    "biconnected_component_edges": fnx.biconnected_component_edges,
    "is_semiconnected": fnx.is_semiconnected,
    "kosaraju_strongly_connected_components": fnx.kosaraju_strongly_connected_components,
    "attracting_components": fnx.attracting_components,
    "number_attracting_components": fnx.number_attracting_components,
    "is_attracting_component": fnx.is_attracting_component,
}


def get_backend_info():
    """Return NetworkX backend metadata for dispatch registration."""
    return {
        "short_summary": "Rust-backed graph algorithms and generators with NetworkX parity goals.",
        "functions": {name: {} for name in _SUPPORTED_ALGORITHMS},
    }


# ---------------------------------------------------------------------------
# Graph conversion helpers
# ---------------------------------------------------------------------------


def _nx_to_fnx(G):
    """Convert a NetworkX graph to the matching FrankenNetworkX graph type."""
    from franken_networkx.readwrite import _from_nx_graph

    return _from_nx_graph(G)


def _hinted_attrs(data, wanted, preserve):
    """networkx's dispatch conversion rule for one node or edge dict."""
    if preserve:
        return dict(data)
    if wanted:
        return {
            attr: data.get(attr, default)
            for attr, default in wanted.items()
            if default is not None or attr in data
        }
    return {}


def _restore_nx_row_order(source, result):
    """Keep every adjacency row when materializing the same graph shape.

    Edge insertion order alone cannot reproduce both successor and
    predecessor rows of a directed graph. Likewise, walking a multigraph's
    edge view changes its reverse adjacency rows. These orders determine
    traversal and shortest-path ties, so restore them before any destination
    row escapes to the caller. Parallel-edge dictionaries are moved intact.

    ``create_using`` may request a different graph kind or an upstream graph;
    those conversions retain their own construction semantics.
    """
    if (
        type(result) not in (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph)
        or source.is_directed() != result.is_directed()
        or source.is_multigraph() != result.is_multigraph()
    ):
        return
    nodes = list(result)
    if result.is_directed():
        rows = (
            [list(source.succ[node]) for node in nodes],
            [list(source.pred[node]) for node in nodes],
        )
    else:
        rows = ([list(source.adj[node]) for node in nodes],)
    if result.is_multigraph():
        rows = tuple(zip(nodes, side) for side in rows)
    if not result._fnx_set_row_orders(*rows):
        raise RuntimeError("Cannot preserve adjacency order during graph conversion")


def _nx_to_fnx_for_dispatch(
    G, *, edge_attrs, node_attrs, preserve_edge_attrs, preserve_node_attrs, preserve_graph_attrs
):
    """Convert a networkx graph for a dispatched call, carrying only what it needs (sfq4w.2).

    networkx tells ``convert_from_nx`` which attributes the algorithm reads
    (``edge_attrs`` / ``node_attrs`` as {name: default}) or that it keeps them
    all (``preserve_*_attrs``); its own loopback backend converts exactly
    that. Copying every attribute dict regardless was most of the conversion
    toll. The edges of a simple graph come from ``nx_adjacency_edge_batch``,
    the native port of ``_topo_emit_edges_by_adj`` (same order, so every
    node's neighbor order is kept) that builds the ``add_edges_from`` tuples
    in the same pass. Anything but networkx's own four classes (a view, a
    subclass that reinterprets ``_adj`` such as the approximation module's
    ``_AntiGraph``) keeps the full ``_from_nx_graph`` conversion.
    """
    import networkx as nx

    adj = getattr(G, "_adj", None)
    if type(G) not in (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph) or type(adj) is not dict:
        return _nx_to_fnx(G)
    from franken_networkx.readwrite import _empty_like_nx_graph

    result = _empty_like_nx_graph(G)
    if preserve_graph_attrs:
        result.graph.update(G.graph)
    if preserve_node_attrs or node_attrs:
        result.add_nodes_from(
            (n, _hinted_attrs(d, node_attrs, preserve_node_attrs)) for n, d in G._node.items()
        )
    else:
        result.add_nodes_from(G._node)
    if G.is_multigraph():
        result.add_edges_from(
            (u, v, key, _hinted_attrs(d, edge_attrs, preserve_edge_attrs))
            for u, v, key, d in G.edges(keys=True, data=True)
        )
    else:
        result.add_edges_from(
            _native_nx_adjacency_edge_batch(
                adj, G.is_directed(), edge_attrs or None, bool(preserve_edge_attrs)
            )
        )
    _restore_nx_row_order(G, result)
    return result


def _convert_result_to_nx(value):
    """Recursively convert fnx graphs to nx graphs inside common containers.

    Returns non-graph values unchanged. Preserves container type for
    list / tuple / set. For dict, converts values only (keys are left
    alone since graph-typed keys are pathological).
    """
    if isinstance(value, (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph)):
        return _fnx_to_nx(value)
    # br-r37-c1-rc0923-epic-silent-wrong-answers-nro4w.7: rebuild only the
    # exact builtin containers, and only when a graph inside was converted.
    # Subclasses come back as the same object: scipy's dok_array IS a dict
    # and was flattened into a plain one (losing .todense()), namedtuples
    # are tuples. Sets are returned as-is (graphs are not hashable).
    kind = type(value)
    if kind is dict:
        converted = {k: _convert_result_to_nx(v) for k, v in value.items()}
        changed = any(converted[k] is not v for k, v in value.items())
        return converted if changed else value
    if kind is list or kind is tuple:
        converted = [_convert_result_to_nx(v) for v in value]
        if any(c is not v for c, v in zip(converted, value)):
            return kind(converted)
        return value
    return value


def _topo_emit_edges_by_adj(fg, adj=None):
    """Yield ``(u, v)`` pairs in an order consistent with each node's
    ``fg.adj[u]`` insertion order (br-r37-c1-sgnab).

    Used by :func:`_fnx_to_nx` so the converted nx graph's per-node
    adjacency order matches what nx would have built if the user had
    called the same sequence of ``add_edge`` calls. Without this,
    iterating ``fg.edges`` (which canonicalises endpoints) feeds nx
    edges in the wrong order and silently flips adj[u] orientation
    for any node whose first ``add_edge`` call had it as the second
    argument.

    The algorithm is a per-node-queue topological sort: an edge ``{u,
    v}`` is emitted when both ``queues[u][0] == v`` and
    ``queues[v][0] == u`` simultaneously — i.e. it's the next edge
    expected by both endpoints. For directed graphs the constraint is
    one-sided (``queues[u][0] == v`` only).
    """
    is_directed = fg.is_directed()
    # ``deque`` gives O(1) ``popleft``; ``list.pop(0)`` is O(N).  On a
    # 200-node 1000-edge graph the old list-pop emit ran in ~11ms
    # (dominated _fnx_to_nx); deque + a ready-queue (br-r37-c1-toposeq)
    # brings it under 1ms.
    from collections import deque as _deque
    # br-r37-c1-xykjs: ``adj`` (a ``{node: [neighbors]}`` dict in node-insertion
    # order, neighbors in adj-insertion order) lets the caller pre-fetch the
    # whole adjacency in one native crossing; the emit algorithm is unchanged so
    # the output order is identical to the per-node ``fg.adj[u]`` build.
    if adj is None:
        queues = {u: _deque(fg.adj[u]) for u in fg.nodes()}
        nodes_order = list(fg.nodes())
    else:
        queues = {u: _deque(nbrs) for u, nbrs in adj.items()}
        nodes_order = list(adj.keys())

    if is_directed:
        # Directed: emit each u's out-edges in adj order. No
        # cross-node constraint.
        for u in nodes_order:
            for v in queues[u]:
                yield (u, v)
        return

    # br-r37-c1-toposeq: the old algorithm did a full O(N) pass through
    # nodes_order for every edge emitted, giving O(N·E) worst case.
    # Replace with a "ready" queue: a node u is ready when (queues[u]
    # is a self-loop) OR (queues[v][0] == u where v = queues[u][0]).
    # Initial scan is O(N); after each emit we re-check at most two
    # nodes whose front-of-queue changed.  Total: O(N + E).
    def _is_ready(u):
        q = queues[u]
        if not q:
            return False
        v = q[0]
        if u == v:
            return True
        v_q = queues.get(v)
        return v_q is not None and bool(v_q) and v_q[0] == u

    ready = _deque(u for u in nodes_order if _is_ready(u))
    emitted = 0
    # Track an upper bound on emits to detect malformed inputs.
    # Total emitted edges ≤ sum(len(queues[u])) // 2 + (selfloop_count
    # bias is irrelevant since selfloops pop only their own queue once).
    edge_budget = sum(len(q) for q in queues.values())

    while ready:
        u = ready.popleft()
        # ``u`` may have been queued multiple times; check freshness.
        q_u = queues[u]
        if not q_u:
            continue
        v = q_u[0]
        if u == v:
            # Self-loop: pops once from u's queue.
            q_u.popleft()
            yield (u, v)
            emitted += 1
            if _is_ready(u):
                ready.append(u)
            continue
        v_q = queues.get(v)
        if v_q is None or not v_q or v_q[0] != u:
            # Stale entry — u's front no longer matches v.  Will be
            # re-queued when whoever pops v's front exposes u again.
            continue
        q_u.popleft()
        v_q.popleft()
        yield (u, v)
        emitted += 1
        if _is_ready(u):
            ready.append(u)
        if _is_ready(v):
            ready.append(v)
        if emitted > edge_budget:
            break

    # Drain any remainder if the ready-queue logic missed an edge
    # (shouldn't happen on valid undirected adj lists; defensive
    # fallback matching the old behavior for malformed inputs).
    drained_any = False
    for u in nodes_order:
        while queues[u]:
            v = queues[u].popleft()
            if v != u:
                v_q = queues.get(v)
                if v_q is not None:
                    try:
                        v_q.remove(u)
                    except ValueError:
                        pass
            yield (u, v)
            drained_any = True
    del drained_any  # silence linter if unused later


def _fnx_to_nx(fg):
    """Convert a FrankenNetworkX graph to the matching NetworkX graph type.

    Uses ``add_nodes_from`` / ``add_edges_from`` with attrs passed
    positionally in the tuple so attr names that collide with nx's
    positional parameters (``node_for_adding`` on nodes;
    ``u_of_edge`` / ``v_of_edge`` on edges) don't raise the
    ``multiple values for argument`` TypeError
    (franken_networkx-yr7kf, same class as -uphdr / -9x7r0).

    br-r37-c1-sgnab: emit edges in an order that preserves per-node
    adj insertion order so the converted graph's adj[u] matches what
    a directly-constructed nx graph would have. Critical for any
    delegated algorithm whose result depends on adj iteration
    (greedy_color BFS strategies, ego_graph, BFS/DFS variants).
    """
    import networkx as nx

    if fg.is_multigraph():
        if fg.is_directed():
            G = nx.MultiDiGraph()
        else:
            G = nx.MultiGraph()
    elif fg.is_directed():
        G = nx.DiGraph()
    else:
        G = nx.Graph()
    # Assigned _node/_adj/_succ/_pred mappings own the public graph, even
    # when its concrete class still has native bulk methods. Those methods
    # read the old Rust storage and can silently relabel nodes or drop edges.
    native_storage = (
        type(fg) in (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph)
        and not fnx._has_networkx_private_storage(fg)
    )
    node_view = getattr(fg, "nodes", None)
    if node_view is not None:
        G.add_nodes_from((node, dict(node_view[node])) for node in fg)
    else:
        G.add_nodes_from(fg)
    bulk_row_order = None
    if fg.is_multigraph():
        # br-r37-c1-i5cf1: the previous multigraph path walked AtlasViews per edge
        # (``_topo_emit_edges_by_adj`` + ``fg[u][v]``) and then ``_align_rows``
        # re-walked ``fg.adj`` / ``fg.pred`` per node — O(V*deg) Python-wrapper
        # round-trips that made a multigraph conversion pathologically slow (a
        # 500-node MultiDiGraph ~12s), so EVERY delegated multigraph algorithm was
        # many-x slower than nx (wcc 126x, scc 19x, connected_components 9.9x, ...).
        # Build from the fast NATIVE bulk edge view (``edges(keys=True, data=True)``
        # — node-major adj order, fresh Python-visible attrs) and realign rows from
        # cheap native bulk snapshots: succ/adj from ``adjacency()`` and (directed)
        # ``_pred`` from ``_native_predecessor_keys_bulk`` (fg.pred / edge-insertion
        # order — required so bidirectional-search tie-breaks aren't poisoned, see
        # test_fnx_to_nx_row_parity / br-r37-c1-w7nn3). Edge tuples, parallel-key
        # order, node/graph attrs and every row order stay byte-identical to the
        # old path.
        G.add_edges_from(
            (u, v, key, dict(attrs))
            for u, v, key, attrs in fg.edges(keys=True, data=True)
        )

        def _align_inline(nx_rows, source_rows):
            for x in fg:
                src = source_rows[x]
                row = nx_rows[x]
                if len(row) != len(src) or any(
                    a is not b for a, b in zip(row, src)
                ):
                    nx_rows[x] = {o: row[o] for o in src}

        pred_bulk = (
            getattr(fg, "_native_predecessor_keys_bulk", None)
            if native_storage else None
        )
        if not fg.is_directed() and native_storage:
            _align_inline(G._adj, {n: list(nbrs) for n, nbrs in fg.adjacency()})
            G.graph.update(dict(fg.graph))
            return G
        if pred_bulk is not None:
            _align_inline(G._succ, {n: list(nbrs) for n, nbrs in fg.adjacency()})
            _align_inline(G._pred, {n: preds for n, preds in pred_bulk()})
            G.graph.update(dict(fg.graph))
            return G
        # Private storage and views, or an unavailable native pred reader,
        # keep their logical rows through the generic alignment below.
    else:
        # Use 3-tuple attrs form so attr names that collide with nx's
        # positional ``u_of_edge`` / ``v_of_edge`` parameters don't
        # raise ``multiple values for argument`` (franken_networkx-yr7kf).
        # Directed graphs must key on the ordered (u, v) tuple — collapsing
        # (0,1) and (1,0) via frozenset would corrupt asymmetric edges
        # (mutual_weight, directed PageRank, etc.).  Undirected graphs key on
        # frozenset so the lookup is orientation-agnostic and safe across
        # non-comparable node types (nx allows mixing int / str / tuple nodes).
        directed = fg.is_directed()
        # br-r37-c1-xykjs: pull the whole (node, [(neighbor, attrs)]) structure
        # in one native crossing (reads the fresh edge_py_attrs) instead of two
        # per-edge AtlasView passes (attrs_by_pair + the topo queues build).
        #
        # The native helper reads Rust ``inner`` adjacency. Views, subclasses,
        # and assigned private storage must use their public rows instead.
        bulk = (
            _native_fnx_to_nx_adjacency(fg)
            if (
                _native_fnx_to_nx_adjacency is not None
                and native_storage
            )
            else None
        )
        if bulk is not None:
            # br-r37-c1-fnx2nx-lazyattr: a freshly batch-built (``add_edges_from``)
            # INT-node graph leaves ``edge_py_attrs`` UNMATERIALIZED while the inner
            # Rust AttrMaps hold the weights, and the bulk read above reads ONLY that
            # lazy mirror -> it SILENTLY DROPS every edge attr, so the converted graph
            # is unweighted and EVERY nx-delegated weighted algorithm (multi_source_
            # dijkstra ...) runs wrong. Detect it precisely: the inner reports edge
            # attrs (``graph_has_any_attrs``) yet the bulk came back with NONE. Only
            # then force the mirror to materialise from the inner (``edges(data=True)``
            # uses the display-key path get_edge_data/dijkstra read correctly) and
            # re-read. The ``any(attrs ...)`` probe EARLY-EXITS on the first non-empty
            # attr, so an already-materialised (normal) graph pays O(1) and the fast
            # path is untouched; attr-less graphs skip the gate entirely.
            if (
                _native_graph_has_any_attrs is not None
                and fg.number_of_edges()
                and _native_graph_has_any_attrs(fg)
                and not any(attrs for _n, _nbrs in bulk for _v, attrs in _nbrs)
            ):
                for _ in fg.edges(data=True):
                    pass
                bulk = _native_fnx_to_nx_adjacency(fg)
            # br-r37-c1-fnx2nx-lazykey: ``_native_fnx_to_nx_adjacency`` returns
            # the canonical (interned) node keys (e.g. the string "0"), which the
            # lazy display-key path (br-r37-c1-17ucl) can make DIVERGE from the
            # original Python node objects yielded by ``for node in fg`` (e.g.
            # the int 0). Adding nodes from one form and edges from the other
            # makes networkx treat them as DISTINCT nodes — duplicating the graph
            # (e.g. karate 34 -> 68 nodes, every original node left at degree 0),
            # silently breaking every nx-delegated algorithm that converts.
            # The bulk and ``list(fg)`` iterate nodes in the same order, so zip
            # them to map each canonical key back to its original object.
            display_nodes = list(fg)
            canon_to_obj = {
                canon: obj for (canon, _nbrs), obj in zip(bulk, display_nodes)
            }
            # br-r37-c1-fnx2nx-fastemit: emit edges in plain node-major (bulk)
            # order. The previous path rebuilt ``adj_neighbors`` via a per-node
            # ``fg[obj]`` AdjacencyView pass AND ran the ``_topo_emit_edges_by_adj``
            # topological walk solely to make the INITIAL nx adjacency-row order
            # match fg — but ``_align_rows`` below unconditionally reorders every
            # row into fg's exact order (reusing the datadicts via hash-equal
            # lookup), so the emission order is irrelevant. Dropping both (~14ms
            # of a ~30ms / 600-node conversion) makes check_planarity and every
            # cheap-nx-compute delegated function ~2.5x faster. Undirected edges
            # appear in both endpoints' bulk rows; ``seen`` emits each once.
            bulk_row_order = {
                canon_to_obj[node]: [canon_to_obj[nbr] for nbr, _attrs in nbrs]
                for node, nbrs in bulk
            }
            edges_in_order = []
            if directed:
                for node, nbrs in bulk:
                    onode = canon_to_obj[node]
                    for nbr, attrs in nbrs:
                        edges_in_order.append((onode, canon_to_obj[nbr], dict(attrs)))
            else:
                seen_undirected = set()
                for node, nbrs in bulk:
                    onode = canon_to_obj[node]
                    for nbr, attrs in nbrs:
                        onbr = canon_to_obj[nbr]
                        pair = frozenset((onode, onbr))
                        if pair in seen_undirected:
                            continue
                        seen_undirected.add(pair)
                        edges_in_order.append((onode, onbr, dict(attrs)))
        else:
            # Defensive fallback (e.g. native helper unavailable): the
            # per-node AtlasView path.
            attrs_by_pair = {}
            for u, nbrs in fg._adj.items():
                for v, attrs in nbrs.items():
                    attrs_by_pair[(u, v) if directed else frozenset((u, v))] = attrs
            edges_in_order = []
            for u, v in _topo_emit_edges_by_adj(fg):
                key = (u, v) if directed else frozenset((u, v))
                edges_in_order.append((u, v, dict(attrs_by_pair.get(key, {}))))
        G.add_edges_from(edges_in_order)
    # br-r37-c1-w7nn3: edge-sequence emission cannot reproduce every row
    # family of the source at once — the succ-major walk fills directed
    # PRED rows in walk order (an nx-native graph's pred rows follow edge
    # insertion; the mismatch made delegated bidirectional searches pick
    # the WRONG tie-break path), and reverse-direction cells take the
    # emitted endpoint object instead of the source's row display object
    # (z6uka overrides for mixed hash-equal keys). Rebuild every adjacency
    # inner dict in the source's row order with the source's row objects.
    # The inner datadicts are REUSED (hash-equal lookup), so nx's
    # _adj/_succ/_pred sharing invariant holds.
    def _align_rows(nx_rows, fg_rows, source_rows=None):
        for x in fg:
            if source_rows is None:
                src = list(fg_rows[x])
            else:
                src = source_rows.get(x)
                if src is None:
                    src = list(fg_rows[x])
            row = nx_rows[x]
            if len(row) != len(src) or any(
                a is not b for a, b in zip(row, src)
            ):
                nx_rows[x] = {o: row[o] for o in src}
        if not native_storage:
            # Assigning only _node can reorder node iteration without
            # reordering _adj/_succ/_pred. Edge iteration follows those
            # outer adjacency rows, independently of the node dictionary.
            order = list(fg_rows)
            if len(nx_rows) != len(order) or any(
                actual is not source for actual, source in zip(nx_rows, order)
            ):
                ordered_rows = [(node, nx_rows[node]) for node in order]
                nx_rows.clear()
                nx_rows.update(ordered_rows)

    if fg.is_directed():
        succ_source_rows = None
        has_succ_overrides = getattr(fg, "_native_has_succ_py_keys", None)
        if (
            bulk_row_order is not None
            and has_succ_overrides is not None
            and not has_succ_overrides()
        ):
            succ_source_rows = bulk_row_order
        _align_rows(G._succ, fg.adj, succ_source_rows)
        _align_rows(G._pred, fg.pred)
    else:
        adj_source_rows = None
        has_adj_overrides = getattr(fg, "_native_has_adj_py_keys", None)
        if (
            bulk_row_order is not None
            and has_adj_overrides is not None
            and not has_adj_overrides()
        ):
            adj_source_rows = bulk_row_order
        _align_rows(G._adj, fg.adj, adj_source_rows)
    G.graph.update(dict(fg.graph))
    return G


# ---------------------------------------------------------------------------
# BackendInterface
# ---------------------------------------------------------------------------


class BackendInterface:
    """NetworkX backend interface for FrankenNetworkX.

    This class implements the dispatch protocol so that NetworkX can
    transparently delegate supported algorithm calls to FrankenNetworkX's
    Rust backend.
    """

    @staticmethod
    def convert_from_nx(
        G,
        edge_attrs=None,
        node_attrs=None,
        preserve_edge_attrs=False,
        preserve_node_attrs=False,
        preserve_graph_attrs=False,
        preserve_all_attrs=False,
        name=None,
        graph_name=None,
    ):
        """Convert a NetworkX graph to a FrankenNetworkX graph.

        Normally cache a native graph: NetworkX keys conversions by attribute
        hints, not algorithm name. Remember the source weakly so lazy and
        callback-driven algorithms can recover it even from a conversion
        cached by another algorithm. A strong reference would create a cycle
        through the source's conversion cache and retain both graphs.

        Live-input iterators pass through without traversing the source. Their
        wrapper removes this temporary cache entry before invoking the owned
        traversal, so unrelated algorithms still receive native conversions.
        """
        pending_provider = _PROVIDER_CALL_INPUTS.get()
        if name in (
            _LIVE_INPUT_ALGORITHMS | _PAIRED_GRAPH_ALGORITHMS
            | _GRAPH_SEQUENCE_OPERATORS | _LOCAL_CONNECTIVITY_ALGORITHMS
        ) or (
            pending_provider is not None
            and pending_provider[0] == name
            and pending_provider[1]() is G
        ):
            return G
        converted = _nx_to_fnx_for_dispatch(
            G,
            edge_attrs=edge_attrs,
            node_attrs=node_attrs,
            preserve_edge_attrs=preserve_edge_attrs or preserve_all_attrs,
            preserve_node_attrs=preserve_node_attrs or preserve_all_attrs,
            preserve_graph_attrs=preserve_graph_attrs or preserve_all_attrs,
        )
        if name is not None:
            converted._fnx_networkx_source = weakref.ref(G)
        if (
            name in _CACHED_WEIGHT_PARAMETERS
            and type(edge_attrs) is dict and len(edge_attrs) == 1
            and type(weight := next(iter(edge_attrs))) is str
        ):
            # Retain only builtin numbers, never live attribute dictionaries
            # or graph owners. Conversion can also be invoked outside can_run.
            values = []
            if not fnx._weighted_query_uses_live_python_rows(
                G, weight, capture_weights=values
            ):
                converted._fnx_conversion_weights = (weight, values)
        return converted

    @staticmethod
    def convert_to_nx(result, *, name=None):
        """Convert a FrankenNetworkX result back to NetworkX types.

        br-convnest: previously only unwrapped a top-level fnx graph.
        If a dispatched algorithm returned a dict/list/tuple/set
        containing fnx graphs (e.g. a dict of subgraphs), the inner
        values stayed as fnx types — ``isinstance(g, nx.DiGraph)``
        returned False on those results, breaking callers that rely
        on the dispatcher's convert_to_nx contract. Recurse into
        common containers so nested fnx graphs are converted too.
        """
        return _convert_result_to_nx(result)

    @staticmethod
    def can_run(name, args, kwargs):
        """Return True if this backend can run the named algorithm."""
        fn = _SUPPORTED_ALGORITHMS.get(name)
        if fn is None:
            return False
        try:
            bound = inspect.signature(fn).bind(*args, **kwargs)
        except TypeError:
            if name in _AUXILIARY_GRAPH_ALGORITHMS:
                _AUXILIARY_GRAPH_CALL_INPUTS.set(None)
            if name in _PAIRED_GRAPH_ALGORITHMS:
                _PAIRED_GRAPH_CALL_INPUTS.set(None)
            if name in _GRAPH_SEQUENCE_OPERATORS:
                _GRAPH_SEQUENCE_CALL_INPUTS.set(None)
            return False
        if name in _AUXILIARY_GRAPH_ALGORITHMS:
            try:
                inputs = tuple(
                    (parameter, weakref.ref(bound.arguments[parameter]))
                    for parameter in ("G", "auxiliary")
                    if bound.arguments.get(parameter) is not None
                )
            except TypeError:
                _AUXILIARY_GRAPH_CALL_INPUTS.set(None)
                return False
            _AUXILIARY_GRAPH_CALL_INPUTS.set((name, inputs))
        elif name in _PAIRED_GRAPH_ALGORITHMS:
            if name == "build_flow_dict":
                parameters = ("G", "R")
            else:
                parameters = ("G", "H") if name in _BINARY_GRAPH_OPERATORS else ("G1", "G2")
            try:
                inputs = tuple(
                    (parameter, weakref.ref(bound.arguments[parameter]))
                    for parameter in parameters
                )
            except TypeError:
                _PAIRED_GRAPH_CALL_INPUTS.set(None)
                return False
            for _, source_ref in inputs:
                _refresh_dispatch_source(source_ref())
            _PAIRED_GRAPH_CALL_INPUTS.set((name, inputs))
        elif name in _GRAPH_SEQUENCE_OPERATORS:
            _GRAPH_SEQUENCE_CALL_INPUTS.set(None)
            graphs = bound.arguments["graphs"]
            # A direct can_run probe must not advance a caller's generator.
            # Actual NetworkX dispatch has already materialized this argument.
            if type(graphs) in (list, tuple):
                try:
                    inputs = tuple(weakref.ref(graph) for graph in graphs)
                except TypeError:
                    return False
                for graph in graphs:
                    _refresh_dispatch_source(graph)
                _GRAPH_SEQUENCE_CALL_INPUTS.set((name, inputs))
        elif name in _LIVE_INPUT_ALGORITHMS or name in _CALLBACK_INPUT_ALGORITHMS:
            graph_parameter = _primary_graph_parameter(name)
            _refresh_dispatch_source(bound.arguments.get(graph_parameter))
            if name in _PROVIDER_INPUT_ALGORITHMS:
                bound.apply_defaults()
                graph = bound.arguments.get(graph_parameter)
                if _provider_dispatch_uses_original_graph(name, graph, bound.arguments):
                    _PROVIDER_CALL_INPUTS.set((name, weakref.ref(graph)))
                else:
                    _PROVIDER_CALL_INPUTS.set(None)
        return True

    @staticmethod
    def should_run(name, args, kwargs):
        """Whether converting a networkx graph for this call pays off (sfq4w.2).

        networkx asks only when the call needs a conversion; declining makes
        networkx run the call itself. For the kernels in
        ``_CONVERT_AFTER_USES`` one conversion costs more than networkx
        running the kernel, so this is ski rental: each declined call adds
        1/k of a conversion's cost to the graph's running total, and the call
        that brings it to one converts. The conversion is then cached on the
        graph (networkx clears that cache, and this total, on every
        mutation), so later calls run at fnx's speed. A cold call is never
        slower than networkx, and total cost stays within twice the best
        choice made in hindsight. Other algorithms convert at once, as does
        any call once a conversion is already cached.
        """
        can_run = BackendInterface.can_run(name, args, kwargs)
        if can_run is not True or name not in _CONVERT_AFTER_USES:
            return can_run
        if name in _COMPONENT_SCALAR_ALGORITHMS:
            pending = _PROVIDER_CALL_INPUTS.get()
            if pending is not None and pending[0] == name:
                # The owned traversal consumes the original graph directly;
                # no conversion cost needs to be amortized on this route.
                return True
        graph = args[0] if args else kwargs.get(_primary_graph_parameter(name))
        if not hasattr(graph, "__networkx_cache__"):
            return True
        import networkx as nx

        cache = graph.__networkx_cache__
        if cache is None or not nx.config.cache_converted_graphs:
            reason = f"conversion costs more than networkx running {name}, and caching is off"
            log.debug("declining %s: %s", name, reason)
            return reason
        if cache.get("backends", {}).get("franken_networkx"):
            return True
        uses = _CONVERT_AFTER_USES[name]
        rent = cache.get(_RENT_KEY, 0.0) + (1.0 / uses if uses else 0.0)
        if rent >= 1.0:
            log.debug("converting for %s: accumulated rent %.2f", name, rent)
            return True
        cache[_RENT_KEY] = rent
        reason = (
            f"one conversion costs more than networkx running {name}; converting once "
            f"this graph's calls have paid for it ({rent:.2f} of 1.0)"
        )
        log.debug("declining %s: %s", name, reason)
        return reason

    # Make algorithm functions available as attributes for dispatch
    def __getattr__(self, name):
        if name in _SUPPORTED_ALGORITHMS:
            import franken_networkx as fnx
            import functools

            fn = _SUPPORTED_ALGORITHMS[name]
            graph_parameter = _primary_graph_parameter(name)
            live_input = name in _LIVE_INPUT_ALGORITHMS
            callback_signature = (
                inspect.signature(fn)
                if live_input or name in _CALLBACK_INPUT_ALGORITHMS else None
            )
            auxiliary_inputs = None
            if name in _AUXILIARY_GRAPH_ALGORITHMS:
                pending = _AUXILIARY_GRAPH_CALL_INPUTS.get()
                if pending is not None and pending[0] == name:
                    auxiliary_inputs = pending[1]
                    auxiliary_signature = inspect.signature(fn)
            paired_inputs = None
            if name in _PAIRED_GRAPH_ALGORITHMS:
                paired_pending = _PAIRED_GRAPH_CALL_INPUTS.get()
                if paired_pending is not None and paired_pending[0] == name:
                    paired_inputs = paired_pending[1]
                    paired_signature = inspect.signature(fn)
            sequence_inputs = None
            if name in _GRAPH_SEQUENCE_OPERATORS:
                sequence_pending = _GRAPH_SEQUENCE_CALL_INPUTS.get()
                if sequence_pending is not None and sequence_pending[0] == name:
                    sequence_inputs = sequence_pending[1]
                    sequence_signature = inspect.signature(fn)

            @functools.wraps(fn)
            def wrapper(*args, **kwargs):
                try:
                    if live_input or name in _PROVIDER_INPUT_ALGORITHMS:
                        graph = args[0] if args else kwargs.get(graph_parameter)
                        _discard_component_passthrough(graph)
                    if name in _PROVIDER_INPUT_ALGORITHMS:
                        pending_provider = _PROVIDER_CALL_INPUTS.get()
                        if pending_provider is not None and pending_provider[0] == name:
                            _PROVIDER_CALL_INPUTS.set(None)
                    if paired_inputs is not None:
                        # Capture both owners before conversion. A warm cache
                        # can supply the same native object for two arguments,
                        # including one explicitly passed by the caller.
                        if _PAIRED_GRAPH_CALL_INPUTS.get() is paired_pending:
                            _PAIRED_GRAPH_CALL_INPUTS.set(None)
                        return _call_with_original_inputs(
                            fn, paired_signature, paired_inputs, args, kwargs,
                            invalidate_conversions=True,
                        )
                    if sequence_inputs is not None:
                        if _GRAPH_SEQUENCE_CALL_INPUTS.get() is sequence_pending:
                            _GRAPH_SEQUENCE_CALL_INPUTS.set(None)
                        return _call_with_original_graph_sequence(
                            fn, sequence_signature, sequence_inputs, args, kwargs
                        )
                    if auxiliary_inputs is not None:
                        # hasattr probes may look up and discard wrappers.
                        # Capture before conversion, but consume only on call.
                        # A nested conversion may already have installed and
                        # consumed another record in this execution context.
                        if _AUXILIARY_GRAPH_CALL_INPUTS.get() is pending:
                            _AUXILIARY_GRAPH_CALL_INPUTS.set(None)
                        return _call_with_original_inputs(
                            fn, auxiliary_signature, auxiliary_inputs, args, kwargs,
                            invalidate_conversions=name in _LOCAL_CONNECTIVITY_ALGORITHMS,
                        )
                    source = None
                    has_callbacks = False
                    reads_lazily = live_input
                    if callback_signature is not None:
                        graph = args[0] if args else kwargs.get(graph_parameter)
                        source_ref = getattr(graph, "__dict__", {}).get("_fnx_networkx_source")
                        source = (
                            source_ref() if isinstance(source_ref, weakref.ReferenceType) else None
                        )
                        if (live_input or name in _PROVIDER_INPUT_ALGORITHMS) and not isinstance(
                            graph, (fnx.Graph, fnx.DiGraph, fnx.MultiGraph, fnx.MultiDiGraph)
                        ):
                            source = graph
                        if source is not None:
                            bound = callback_signature.bind(*args, **kwargs)
                            bound.apply_defaults()
                            has_callbacks = any(
                                callable(bound.arguments.get(parameter))
                                for parameter in _LIVE_CALLBACK_PARAMETERS
                            )
                            if name == "bipartite_min_edge_cover":
                                has_callbacks = has_callbacks or callable(
                                    bound.arguments.get("matching_algorithm")
                                )
                            if name in {"inter_community_edges", "inter_community_non_edges"}:
                                has_callbacks = has_callbacks or callable(
                                    bound.arguments.get("partition")
                                )
                            uses_live_provider = _provider_dispatch_uses_original_graph(
                                name, source, bound.arguments
                            )
                            # Once the owned algorithm retains its provider,
                            # an extra weighted-route probe is unnecessary.
                            # It may call is_directed before the algorithm's
                            # edge snapshot and move a user's live mutation.
                            uses_live_weight = not (
                                has_callbacks or uses_live_provider
                                or name in _WEIGHTED_PATH_INPUT_ALGORITHMS
                                or name == "louvain_communities"
                            ) and any(
                                parameter in bound.arguments
                                and fnx._weighted_query_uses_live_python_rows(
                                    source, bound.arguments[parameter]
                                )
                                for parameter in ("weight", "distance")
                            )
                            has_callbacks = has_callbacks or uses_live_provider or uses_live_weight
                            if (
                                not has_callbacks and graph is not source
                                and name in _CACHED_WEIGHT_PARAMETERS
                                and type(weight := bound.arguments.get(
                                    _CACHED_WEIGHT_PARAMETERS[name]
                                )) is str
                            ):
                                # Only compare after both provider and weight
                                # admission have ruled out observable readers.
                                has_callbacks = not _conversion_weights_match(graph, source, weight)
                            reads_supplied_distances = (
                                name == "eccentricity"
                                and bound.arguments.get("sp") is not None
                            )
                            reads_lazily = live_input or (
                                name in {"shortest_path", "shortest_path_length"}
                                and bound.arguments.get("source") is None
                                and bound.arguments.get("target") is None
                            )
                            if (
                                reads_lazily or has_callbacks or uses_live_weight
                                or reads_supplied_distances
                            ):
                                if args:
                                    args = (source, *args[1:])
                                else:
                                    kwargs = {**kwargs, graph_parameter: source}
                    if name == "stochastic_graph":
                        # A failing normalization may have partially written
                        # weights. Preserve its own successful-completion cache
                        # boundary instead of clearing before or after errors.
                        return fn(*args, **kwargs)
                    if not has_callbacks and name != "k_truss":
                        return fn(*args, **kwargs)
                    _clear_callback_conversions(source)
                    try:
                        result = fn(*args, **kwargs)
                        if name == "k_truss" and isinstance(result, _NetworkXGraph):
                            # Preserve the caller's copy boundary, then return
                            # the backend graph type with all shallow metadata.
                            result = _nx_to_fnx_for_dispatch(
                                result,
                                edge_attrs=None,
                                node_attrs=None,
                                preserve_edge_attrs=True,
                                preserve_node_attrs=True,
                                preserve_graph_attrs=True,
                            )
                    finally:
                        _clear_callback_conversions(source)
                    if reads_lazily and inspect.isgenerator(result):
                        return _iterate_callback_result(result, source)
                    return result
                except fnx.NetworkXNotImplemented as e:
                    if (
                        name in (
                            _CORE_DECOMPOSITION_ALGORITHMS | _RESILIENCE_ALGORITHMS
                            | _D_SEPARATION_ALGORITHMS
                            | _PLANARITY_CERTIFICATE_ALGORITHMS
                            | _LAPLACIAN_QUERY_ALGORITHMS
                            | _APPROXIMATION_BACKEND_ALGORITHMS
                            | _COMPONENT_QUERY_ALGORITHMS
                            | _CONNECTIVITY_BATCH_INPUT_ALGORITHMS
                            | _CLUSTERING_INPUT_ALGORITHMS
                            | _ISOMORPHISM_INPUT_ALGORITHMS
                            | _MATCHING_PREDICATE_ALGORITHMS
                            | _WEIGHTED_MATCHING_ALGORITHMS
                            | _DEGREE_CENTRALITY_ALGORITHMS
                            | _LINK_PREDICTION_ALGORITHMS
                            | _LOWEST_COMMON_ANCESTOR_ALGORITHMS
                            | _STRUCTURAL_ANALYSIS_ALGORITHMS
                            | _BIPARTITE_ANALYSIS_ALGORITHMS
                            | _CUT_QUALITY_ALGORITHMS
                            | _GRAPH_INGESTION_ALGORITHMS
                            | _RANDOM_GRAPH_GENERATORS
                            | _CENTRALITY_ANALYSIS_ALGORITHMS
                            | _FLOW_UTILITY_ALGORITHMS
                            | _SPECTRAL_MATRIX_ALGORITHMS
                            | _NODE_CLASSIFICATION_ALGORITHMS
                            | _COMMUNITY_PARTITION_ALGORITHMS
                            | _DAG_STRUCTURE_ALGORITHMS
                            | _SIMILARITY_SCORE_ALGORITHMS
                        )
                        or name in {
                            "stoer_wagner", "minimum_spanning_tree", "maximum_spanning_tree",
                            "partition_spanning_tree",
                            "number_of_spanning_trees",
                            "minimum_cycle_basis", "min_edge_cover",
                            "is_directed_acyclic_graph",
                            "voterank", "common_neighbors", "label_propagation_communities",
                            "efficiency", "global_efficiency", "local_efficiency",
                            "chain_decomposition", "voronoi_cells",
                            "dominating_set", "is_dominating_set", "is_connected_dominating_set",
                            "ego_graph",
                            "line_graph", "inverse_line_graph", "power",
                            "reverse", "stochastic_graph",
                            "rooted_product", "modular_product", "corona_product", "full_join",
                            "adjacency_matrix", "laplacian_matrix",
                            "normalized_laplacian_matrix", "incidence_matrix",
                            "to_numpy_array", "to_scipy_sparse_array", "to_pandas_adjacency",
                            "graph_edit_distance", "optimal_edit_paths",
                            "optimize_graph_edit_distance", "optimize_edit_paths",
                        }
                    ):
                        # Preserve graph-contract errors and user callback
                        # exceptions instead of requesting backend fallback.
                        raise
                    # NetworkX's dispatcher strictly requires the builtin NotImplementedError
                    # to correctly trigger its fallback sequence.
                    raise NotImplementedError(str(e)) from e

            return wrapper
        raise AttributeError(f"BackendInterface has no attribute '{name}'")


backend_interface = BackendInterface()
__all__ = ["BackendInterface", "backend_interface", "get_backend_info"]
