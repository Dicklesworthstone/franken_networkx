//! Exact, unweighted edge connectivity on one reusable indexed residual.
//!
//! Edge attributes never enter this computation. Each non-loop adjacency arc
//! has unit capacity; multigraph callers first collapse parallel adjacency.

use crate::{FlowError, GraphView};

struct UnitEdgeFlow {
    adjacency: Vec<Vec<usize>>,
    targets: Vec<usize>,
    residual: Vec<u8>,
    predecessor: Vec<usize>,
    queue: Vec<usize>,
    out_degree: Vec<usize>,
    in_degree: Vec<usize>,
}

impl UnitEdgeFlow {
    fn new<G: GraphView>(graph: &G) -> Self {
        let n = graph.node_count();
        let mut flow = Self {
            adjacency: vec![Vec::new(); n],
            targets: Vec::new(),
            residual: Vec::new(),
            predecessor: vec![usize::MAX; n],
            queue: Vec::with_capacity(n),
            out_degree: vec![0; n],
            in_degree: vec![0; n],
        };
        for source in 0..n {
            if let Some(neighbors) = graph.neighbors_indices(source) {
                for &target in neighbors {
                    flow.add_neighbor(source, target);
                }
            } else if let Some(name) = graph.get_node_name(source)
                && let Some(neighbors) = graph.neighbors_iter(name)
            {
                for target in neighbors {
                    if let Some(target) = graph.get_node_index(target) {
                        flow.add_neighbor(source, target);
                    }
                }
            }
        }
        flow
    }

    fn add_neighbor(&mut self, source: usize, target: usize) {
        if source == target {
            return;
        }
        let edge = self.targets.len();
        self.adjacency[source].push(edge);
        self.targets.push(target);
        self.residual.push(1);
        self.adjacency[target].push(edge + 1);
        self.targets.push(source);
        self.residual.push(0);
        self.out_degree[source] += 1;
        self.in_degree[target] += 1;
    }

    fn local(&mut self, source: usize, target: usize, cutoff: usize) -> usize {
        if source == target {
            return 0;
        }
        let limit = cutoff
            .min(self.out_degree[source])
            .min(self.in_degree[target]);
        if limit == 0 {
            return 0;
        }
        // Each original arc owns a separate reverse arc, including when the
        // graph also contains the antiparallel original. Reset capacities,
        // keeping the topology and all traversal storage between terminals.
        for pair in self.residual.as_chunks_mut::<2>().0 {
            pair[0] = 1;
            pair[1] = 0;
        }
        let mut value = 0;
        while value < limit {
            self.predecessor.fill(usize::MAX);
            self.predecessor[source] = 0;
            self.queue.clear();
            self.queue.push(source);
            let mut head = 0;
            let mut found = false;
            'search: while head < self.queue.len() {
                let node = self.queue[head];
                head += 1;
                for &edge in &self.adjacency[node] {
                    let next = self.targets[edge];
                    if self.residual[edge] == 0 || self.predecessor[next] != usize::MAX {
                        continue;
                    }
                    self.predecessor[next] = edge;
                    if next == target {
                        found = true;
                        break 'search;
                    }
                    self.queue.push(next);
                }
            }
            if !found {
                break;
            }
            let mut node = target;
            while node != source {
                let edge = self.predecessor[node];
                self.residual[edge] = 0;
                self.residual[edge ^ 1] = 1;
                node = self.targets[edge ^ 1];
            }
            value += 1;
        }
        value
    }

    fn all_reachable(&mut self, reverse: bool) -> bool {
        self.predecessor.fill(usize::MAX);
        self.predecessor[0] = 0;
        self.queue.clear();
        self.queue.push(0);
        let mut head = 0;
        while head < self.queue.len() {
            let node = self.queue[head];
            head += 1;
            for &edge in &self.adjacency[node] {
                // Even arcs are original successors; odd arcs are original
                // predecessors. Reachability is independent of residual flow.
                if (edge & 1 != 0) != reverse {
                    continue;
                }
                let next = self.targets[edge];
                if self.predecessor[next] == usize::MAX {
                    self.predecessor[next] = edge;
                    self.queue.push(next);
                }
            }
        }
        self.queue.len() == self.adjacency.len()
    }

    fn global(&mut self, directed: bool, cutoff: usize) -> usize {
        let n = self.adjacency.len();
        if n < 2 || cutoff == 0 {
            return 0;
        }
        let mut value = self
            .out_degree
            .iter()
            .chain(&self.in_degree)
            .copied()
            .min()
            .unwrap_or(0)
            .min(cutoff);
        if value == 0 || value == n - 1 {
            return value;
        }
        if !self.all_reachable(false) || (directed && !self.all_reachable(true)) {
            return 0;
        }
        if value == 1 {
            return value;
        }

        if directed {
            // Every nontrivial directed cut has an outgoing pair in a cyclic
            // ordering of all vertices. Thus these n local cuts cover the
            // global minimum without testing all n*(n-1) ordered pairs.
            for source in 0..n {
                let target = (source + 1) % n;
                value = value.min(self.local(source, target, value));
                if value == 1 {
                    break;
                }
            }
        } else {
            // A dominating set meets both sides of any cut smaller than the
            // minimum degree: if one side has no dominator, each of its nodes
            // has an edge to the other side, while its internal degree is at
            // most |side|-1. The resulting cut has at least minimum degree.
            // Therefore one dominator-to-each-other sweep suffices.
            let first = (0..n).max_by_key(|&node| self.out_degree[node]).unwrap();
            let mut covered = vec![false; n];
            let mut dominating = Vec::new();
            for node in std::iter::once(first).chain(0..n) {
                if covered[node] {
                    continue;
                }
                dominating.push(node);
                covered[node] = true;
                for &edge in &self.adjacency[node] {
                    covered[self.targets[edge]] = true;
                }
            }
            for &target in &dominating[1..] {
                value = value.min(self.local(first, target, value));
                if value == 1 {
                    break;
                }
            }
        }
        value
    }
}

/// Number of edge-disjoint paths from source to sink, limited by cutoff.
///
/// The graph must have distinct adjacency entries and dense native indices.
/// Self-loops and all edge attributes are ignored. The caller decides its
/// public same-terminal convention; this kernel returns zero for that case.
pub fn edge_connectivity_unit<G: GraphView>(
    graph: &G,
    source: &str,
    sink: &str,
    cutoff: Option<usize>,
) -> Result<usize, FlowError> {
    let source = graph
        .get_node_index(source)
        .ok_or_else(|| FlowError::NodeNotFound(source.to_owned()))?;
    let sink = graph
        .get_node_index(sink)
        .ok_or_else(|| FlowError::NodeNotFound(sink.to_owned()))?;
    Ok(UnitEdgeFlow::new(graph).local(source, sink, cutoff.unwrap_or(usize::MAX)))
}

/// Minimum unit-capacity edge cut, reusing one residual for all terminal pairs.
///
/// Disconnected undirected graphs, non-strongly-connected directed graphs and
/// graphs with fewer than two vertices return zero. Self-loops are ignored.
#[must_use]
pub fn global_edge_connectivity_unit<G: GraphView>(graph: &G, cutoff: Option<usize>) -> usize {
    UnitEdgeFlow::new(graph).global(graph.is_directed(), cutoff.unwrap_or(usize::MAX))
}

#[cfg(test)]
mod tests {
    use super::*;
    use fnx_classes::Graph;
    use fnx_classes::digraph::DiGraph;

    fn cut_size<G: GraphView>(graph: &G, side: usize) -> usize {
        let nodes = graph.nodes_ordered();
        let mut count = 0;
        for (source, source_name) in nodes.iter().enumerate() {
            if side & (1 << source) == 0 {
                continue;
            }
            for (target, target_name) in nodes.iter().enumerate() {
                if side & (1 << target) == 0 && graph.has_edge(source_name, target_name) {
                    count += 1;
                }
            }
        }
        count
    }

    fn assert_all_cuts<G: GraphView>(graph: &G) {
        let nodes = graph.nodes_ordered();
        let full = (1 << nodes.len()) - 1;
        let cuts: Vec<_> = (1..full).map(|side| (side, cut_size(graph, side))).collect();
        let expected_global = cuts.iter().map(|(_, count)| *count).min().unwrap_or(0);
        let mut flow = UnitEdgeFlow::new(graph);
        assert_eq!(flow.global(graph.is_directed(), usize::MAX), expected_global);
        assert_eq!(flow.global(graph.is_directed(), 1), expected_global.min(1));
        for source in 0..nodes.len() {
            for target in 0..nodes.len() {
                if source == target {
                    continue;
                }
                let expected = cuts
                    .iter()
                    .filter(|&&(side, _)| side & (1 << source) != 0 && side & (1 << target) == 0)
                    .map(|(_, count)| *count)
                    .min()
                    .unwrap();
                assert_eq!(flow.local(source, target, usize::MAX), expected);
                assert_eq!(flow.local(source, target, 1), expected.min(1));
                assert_eq!(flow.local(source, target, 0), 0);
            }
        }
    }

    #[test]
    fn every_three_node_digraph_including_loops_matches_partition_cuts() {
        for mask in 0..512 {
            let mut graph = DiGraph::strict();
            for node in 0..3 {
                graph.add_node(node.to_string());
            }
            for source in 0..3 {
                for target in 0..3 {
                    if mask & (1 << (source * 3 + target)) != 0 {
                        graph.add_edge(source.to_string(), target.to_string()).unwrap();
                    }
                }
            }
            assert_all_cuts(&graph);
        }
    }

    #[test]
    fn every_four_node_graph_including_loops_matches_partition_cuts() {
        for mask in 0..1024 {
            let mut graph = Graph::strict();
            for node in 0..4 {
                graph.add_node(node.to_string());
            }
            let mut bit = 0;
            for source in 0..4 {
                for target in source..4 {
                    if mask & (1 << bit) != 0 {
                        graph.add_edge(source.to_string(), target.to_string()).unwrap();
                    }
                    bit += 1;
                }
            }
            assert_all_cuts(&graph);
        }
    }

    #[test]
    fn missing_and_equal_terminals_and_empty_graphs() {
        let mut graph = Graph::strict();
        assert_eq!(global_edge_connectivity_unit(&graph, None), 0);
        graph.add_node("only");
        assert_eq!(global_edge_connectivity_unit(&graph, None), 0);
        assert_eq!(edge_connectivity_unit(&graph, "only", "only", None).unwrap(), 0);
        assert!(matches!(
            edge_connectivity_unit(&graph, "only", "missing", None),
            Err(FlowError::NodeNotFound(_))
        ));
    }
}
