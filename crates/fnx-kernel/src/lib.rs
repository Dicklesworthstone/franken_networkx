//! Dependency-free, bounded directed graph snapshots and deterministic traversal.
//!
//! Callers assign dense node IDs in 0..node_count and retain their own names,
//! attributes, and edge evidence. Parallel input edges collapse to one adjacency
//! entry; self loops remain. Input order never affects traversal: each adjacency
//! row is ordered by ascending node ID, and breadth-first search chooses the
//! first parent encountered in that order.
//!
//! This narrow kernel uses the integer-index breadth-first traversal employed by
//! fnx-algorithms' directed BFS/ancestors/descendants, without importing its graph
//! attributes, serialization, runtime, parallelism, or Python integration.
//! Existing fnx-algorithms entry points and their insertion-order contracts are
//! unchanged.
//!
//! Limits apply before allocation, including duplicate input edges. All graph
//! and query allocations are fallible. Construction uses O(V + E) storage and
//! O(V + E + sum(degree * log(degree))) work; traversal and the selected strongly
//! connected component use O(V + E) work and O(V) temporary storage. Cancellation
//! is checked at every visited node and edge. During construction it is also
//! checked between adjacency-row sorts; one sort is bounded by the admitted
//! input edge count. Cancellation returns an error, never a partial result.

#![forbid(unsafe_code)]

use std::fmt;

/// Explicit admission limits for one immutable graph.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Limits {
    /// Maximum number of dense node IDs, including isolated nodes.
    pub max_nodes: usize,
    /// Maximum input edge count, before duplicate edges are collapsed.
    pub max_edges: usize,
}

/// Direction in which an edge is followed.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Direction {
    /// Follow each edge from its source to its target.
    Outgoing,
    /// Follow each edge from its target to its source.
    Incoming,
}

/// Rejected input, resource admission, or cancellation.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    /// A source, target, or starting node is outside 0..node_count.
    InvalidNode { node: usize, node_count: usize },
    /// The node count exceeds the caller's admission limit.
    NodeLimit { requested: usize, limit: usize },
    /// The input edge count exceeds the caller's admission limit.
    EdgeLimit { requested: usize, limit: usize },
    /// A required allocation or capacity calculation could not be satisfied.
    AllocationFailed,
    /// The cancellation callback returned true.
    Canceled,
}

impl fmt::Display for Error {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match *self {
            Self::InvalidNode { node, node_count } => {
                write!(formatter, "node {node} is outside graph node count {node_count}")
            }
            Self::NodeLimit { requested, limit } => {
                write!(formatter, "graph node count {requested} exceeds limit {limit}")
            }
            Self::EdgeLimit { requested, limit } => {
                write!(formatter, "graph input edge count {requested} exceeds limit {limit}")
            }
            Self::AllocationFailed => formatter.write_str("graph allocation could not be satisfied"),
            Self::Canceled => formatter.write_str("graph operation canceled"),
        }
    }
}

impl std::error::Error for Error {}

/// An immutable graph with checked outgoing and incoming CSR adjacency.
#[derive(Debug)]
pub struct DirectedGraph {
    outgoing: Adjacency,
    incoming: Adjacency,
}

#[derive(Debug)]
struct Adjacency {
    offsets: Vec<usize>,
    neighbors: Vec<usize>,
}

/// Complete shortest unweighted distances and deterministic parent witnesses.
///
/// The starting node has distance zero and no parent. Unreachable nodes have
/// neither a distance nor a parent. For incoming traversal, a parent is the next
/// node toward the start along the original edge direction.
#[derive(Debug, Eq, PartialEq)]
pub struct Reachability {
    distances: Vec<Option<usize>>,
    parents: Vec<Option<usize>>,
}

impl Reachability {
    /// Shortest distance from the start, or None for an unreachable/outside node.
    #[must_use]
    pub fn depth(&self, node: usize) -> Option<usize> {
        self.distances.get(node).copied().flatten()
    }

    /// Preceding node in the selected traversal's shortest-path witness.
    #[must_use]
    pub fn parent(&self, node: usize) -> Option<usize> {
        self.parents.get(node).copied().flatten()
    }

    /// Distances indexed by dense node ID, including the starting node.
    #[must_use]
    pub fn distances(&self) -> &[Option<usize>] {
        &self.distances
    }

    /// Parent witnesses indexed by dense node ID.
    #[must_use]
    pub fn parents(&self) -> &[Option<usize>] {
        &self.parents
    }
}

impl DirectedGraph {
    /// Validate and build a graph within explicit input limits.
    ///
    /// Every edge endpoint is validated before any graph allocation. Limits
    /// reject the full input rather than silently truncating it.
    pub fn new(
        node_count: usize,
        edges: &[(usize, usize)],
        limits: Limits,
    ) -> Result<Self, Error> {
        Self::new_cancellable(node_count, edges, limits, &mut || false)
    }

    /// Build with cooperative cancellation during validation and CSR assembly.
    pub fn new_cancellable(
        node_count: usize,
        edges: &[(usize, usize)],
        limits: Limits,
        canceled: &mut impl FnMut() -> bool,
    ) -> Result<Self, Error> {
        poll(canceled)?;
        if node_count > limits.max_nodes {
            return Err(Error::NodeLimit {
                requested: node_count,
                limit: limits.max_nodes,
            });
        }
        if edges.len() > limits.max_edges {
            return Err(Error::EdgeLimit {
                requested: edges.len(),
                limit: limits.max_edges,
            });
        }
        for &(source, target) in edges {
            poll(canceled)?;
            validate_node(source, node_count)?;
            validate_node(target, node_count)?;
        }
        let outgoing = Adjacency::build(node_count, edges, Direction::Outgoing, canceled)?;
        let incoming = Adjacency::build(node_count, edges, Direction::Incoming, canceled)?;
        poll(canceled)?;
        Ok(Self { outgoing, incoming })
    }

    /// Number of dense node IDs, including isolated nodes.
    #[must_use]
    pub fn node_count(&self) -> usize {
        // Construction always supplies the terminal CSR offset.
        self.outgoing.offsets.len() - 1
    }

    /// Number of distinct directed edges, including self loops.
    #[must_use]
    pub fn edge_count(&self) -> usize {
        self.outgoing.neighbors.len()
    }

    /// Compute complete unweighted reachability and shortest-path witnesses.
    ///
    /// Neighbor order is ascending node ID. The start is included at depth zero,
    /// even if isolated. Invalid starts and cancellation are errors.
    pub fn reachable(
        &self,
        start: usize,
        direction: Direction,
        canceled: &mut impl FnMut() -> bool,
    ) -> Result<Reachability, Error> {
        poll(canceled)?;
        let node_count = self.node_count();
        validate_node(start, node_count)?;
        let mut distances = filled(node_count, None)?;
        let mut parents = filled(node_count, None)?;
        let mut queue = Vec::new();
        queue
            .try_reserve_exact(node_count)
            .map_err(|_| Error::AllocationFailed)?;
        let adjacency = match direction {
            Direction::Outgoing => &self.outgoing,
            Direction::Incoming => &self.incoming,
        };

        distances[start] = Some(0);
        queue.push((start, 0usize));
        let mut head = 0;
        while head < queue.len() {
            poll(canceled)?;
            let (node, depth) = queue[head];
            head += 1;
            for &neighbor in adjacency.row(node) {
                poll(canceled)?;
                if distances[neighbor].is_none() {
                    // Each node is enqueued only once, so a discovered distance
                    // is at most node_count - 1 and the reserved queue suffices.
                    let next_depth = depth.checked_add(1).ok_or(Error::AllocationFailed)?;
                    distances[neighbor] = Some(next_depth);
                    parents[neighbor] = Some(node);
                    queue.push((neighbor, next_depth));
                }
            }
        }
        poll(canceled)?;
        Ok(Reachability { distances, parents })
    }

    /// Membership of the strongly connected component containing start.
    ///
    /// A node belongs precisely when it is reachable both from and to start.
    /// The selected node is always included. A singleton component is a cycle
    /// only when its node has a self loop; callers must retain that distinction.
    pub fn strong_component(
        &self,
        start: usize,
        canceled: &mut impl FnMut() -> bool,
    ) -> Result<Vec<bool>, Error> {
        let forward = self.reachable(start, Direction::Outgoing, canceled)?;
        let reverse = self.reachable(start, Direction::Incoming, canceled)?;
        let mut members = filled(self.node_count(), false)?;
        for (node, member) in members.iter_mut().enumerate() {
            poll(canceled)?;
            *member = forward.depth(node).is_some() && reverse.depth(node).is_some();
        }
        poll(canceled)?;
        Ok(members)
    }
}

impl Adjacency {
    fn build(
        node_count: usize,
        edges: &[(usize, usize)],
        direction: Direction,
        canceled: &mut impl FnMut() -> bool,
    ) -> Result<Self, Error> {
        let offset_count = node_count.checked_add(1).ok_or(Error::AllocationFailed)?;
        let mut offsets = filled(offset_count, 0usize)?;
        for &edge in edges {
            poll(canceled)?;
            let (source, _) = orient(edge, direction);
            // Endpoints were validated; every count is bounded by edges.len().
            offsets[source + 1] += 1;
        }
        for node in 0..node_count {
            poll(canceled)?;
            offsets[node + 1] = offsets[node + 1]
                .checked_add(offsets[node])
                .ok_or(Error::AllocationFailed)?;
        }
        let mut cursor = Vec::new();
        cursor
            .try_reserve_exact(node_count)
            .map_err(|_| Error::AllocationFailed)?;
        cursor.extend_from_slice(&offsets[..node_count]);
        let mut neighbors = filled(edges.len(), 0usize)?;
        for &edge in edges {
            poll(canceled)?;
            let (source, target) = orient(edge, direction);
            neighbors[cursor[source]] = target;
            cursor[source] += 1;
        }

        // Compact duplicate entries in place. A row's old end is read before
        // replacing its start; writes never pass the currently read entry.
        let mut written = 0;
        for node in 0..node_count {
            poll(canceled)?;
            let start = offsets[node];
            let end = offsets[node + 1];
            neighbors[start..end].sort_unstable();
            offsets[node] = written;
            let mut previous = None;
            for read in start..end {
                poll(canceled)?;
                let neighbor = neighbors[read];
                if previous != Some(neighbor) {
                    neighbors[written] = neighbor;
                    previous = Some(neighbor);
                    written += 1;
                }
            }
        }
        offsets[node_count] = written;
        neighbors.truncate(written);
        poll(canceled)?;
        Ok(Self { offsets, neighbors })
    }

    fn row(&self, node: usize) -> &[usize] {
        &self.neighbors[self.offsets[node]..self.offsets[node + 1]]
    }
}

fn orient((source, target): (usize, usize), direction: Direction) -> (usize, usize) {
    match direction {
        Direction::Outgoing => (source, target),
        Direction::Incoming => (target, source),
    }
}

fn validate_node(node: usize, node_count: usize) -> Result<(), Error> {
    if node < node_count {
        Ok(())
    } else {
        Err(Error::InvalidNode { node, node_count })
    }
}

fn filled<T: Clone>(length: usize, value: T) -> Result<Vec<T>, Error> {
    let mut values = Vec::new();
    values
        .try_reserve_exact(length)
        .map_err(|_| Error::AllocationFailed)?;
    values.resize(length, value);
    Ok(values)
}

fn poll(canceled: &mut impl FnMut() -> bool) -> Result<(), Error> {
    if canceled() {
        Err(Error::Canceled)
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::{DirectedGraph, Direction, Error, Limits};

    fn graph(nodes: usize, edges: &[(usize, usize)]) -> DirectedGraph {
        DirectedGraph::new(
            nodes,
            edges,
            Limits { max_nodes: nodes, max_edges: edges.len() },
        )
        .expect("valid fixture")
    }

    #[test]
    fn validates_limits_endpoints_and_capacity_without_truncation() {
        let limits = Limits { max_nodes: 3, max_edges: 2 };
        assert_eq!(
            DirectedGraph::new(4, &[], limits).unwrap_err(),
            Error::NodeLimit { requested: 4, limit: 3 },
        );
        assert_eq!(
            DirectedGraph::new(2, &[(0, 1); 3], limits).unwrap_err(),
            Error::EdgeLimit { requested: 3, limit: 2 },
        );
        for edge in [(3, 0), (0, 3), (usize::MAX, 0)] {
            let invalid = if edge.0 >= 3 { edge.0 } else { edge.1 };
            assert_eq!(
                DirectedGraph::new(3, &[edge], limits).unwrap_err(),
                Error::InvalidNode { node: invalid, node_count: 3 },
            );
        }
        assert_eq!(
            DirectedGraph::new(
                usize::MAX,
                &[],
                Limits { max_nodes: usize::MAX, max_edges: 0 },
            )
            .unwrap_err(),
            Error::AllocationFailed,
        );
        let empty = graph(0, &[]);
        assert_eq!(empty.node_count(), 0);
        assert_eq!(empty.edge_count(), 0);
        assert_eq!(
            empty.reachable(0, Direction::Outgoing, &mut || false).unwrap_err(),
            Error::InvalidNode { node: 0, node_count: 0 },
        );
        assert_eq!(
            empty.strong_component(0, &mut || false).unwrap_err(),
            Error::InvalidNode { node: 0, node_count: 0 },
        );
    }

    #[test]
    fn duplicates_collapse_but_self_loops_remain() {
        let graph = graph(3, &[(0, 1), (0, 1), (1, 1), (0, 0), (1, 2)]);
        assert_eq!(graph.node_count(), 3);
        assert_eq!(graph.edge_count(), 4);
        assert_eq!(graph.outgoing.row(0), &[0, 1]);
        assert_eq!(graph.incoming.row(1), &[0, 1]);
        let paths = graph.reachable(0, Direction::Outgoing, &mut || false).unwrap();
        assert_eq!(paths.distances(), &[Some(0), Some(1), Some(2)]);
        assert_eq!(paths.parents(), &[None, Some(0), Some(1)]);
    }

    #[test]
    fn shortest_parent_witnesses_are_deterministic_in_both_directions() {
        let edges = [(0, 2), (2, 3), (0, 1), (1, 3), (3, 4), (2, 4), (0, 1)];
        let first = graph(6, &edges);
        let mut reversed = edges;
        reversed.reverse();
        let second = graph(6, &reversed);
        let forward = first.reachable(0, Direction::Outgoing, &mut || false).unwrap();
        assert_eq!(
            forward.distances(),
            &[Some(0), Some(1), Some(1), Some(2), Some(2), None],
        );
        assert_eq!(forward.parents(), &[None, Some(0), Some(0), Some(1), Some(2), None]);
        assert_eq!(
            forward,
            second.reachable(0, Direction::Outgoing, &mut || false).unwrap(),
        );
        let reverse = first.reachable(4, Direction::Incoming, &mut || false).unwrap();
        assert_eq!(
            reverse.distances(),
            &[Some(2), Some(2), Some(1), Some(1), Some(0), None],
        );
        assert_eq!(reverse.parents(), &[Some(2), Some(3), Some(4), Some(4), None, None]);
        assert_eq!(
            reverse,
            second.reachable(4, Direction::Incoming, &mut || false).unwrap(),
        );
        assert_eq!(reverse.depth(usize::MAX), None);
        assert_eq!(reverse.parent(usize::MAX), None);
    }

    #[test]
    fn components_separate_cycles_from_one_way_connections_and_isolates() {
        let graph = graph(8, &[(0, 1), (1, 2), (2, 0), (2, 3), (3, 4), (4, 3), (6, 6), (7, 0)]);
        assert_eq!(
            graph.strong_component(1, &mut || false).unwrap(),
            [true, true, true, false, false, false, false, false],
        );
        assert_eq!(
            graph.strong_component(3, &mut || false).unwrap(),
            [false, false, false, true, true, false, false, false],
        );
        for start in [5, 6, 7] {
            let component = graph.strong_component(start, &mut || false).unwrap();
            assert_eq!(component.iter().filter(|&&member| member).count(), 1);
            assert!(component[start]);
        }
        let isolated = graph.reachable(5, Direction::Outgoing, &mut || false).unwrap();
        assert_eq!(isolated.depth(5), Some(0));
        assert_eq!(isolated.parent(5), None);
    }

    #[test]
    fn cancellation_never_publishes_partial_graphs_or_queries() {
        let edges: Vec<_> = (1..100).map(|target| (0, target)).collect();
        let limits = Limits { max_nodes: 100, max_edges: edges.len() };
        assert_eq!(
            DirectedGraph::new_cancellable(100, &edges, limits, &mut || true).unwrap_err(),
            Error::Canceled,
        );
        // Admit the input, then cancel while assembling the first CSR row.
        let mut construction_checks = 0;
        assert_eq!(
            DirectedGraph::new_cancellable(100, &edges, limits, &mut || {
                construction_checks += 1;
                construction_checks > edges.len() + 10
            })
            .unwrap_err(),
            Error::Canceled,
        );

        let graph = graph(100, &edges);
        assert_eq!(
            graph.reachable(0, Direction::Outgoing, &mut || true).unwrap_err(),
            Error::Canceled,
        );
        let mut query_checks = 0;
        assert_eq!(
            graph.reachable(0, Direction::Outgoing, &mut || {
                query_checks += 1;
                query_checks == 10
            })
            .unwrap_err(),
            Error::Canceled,
        );
        assert_eq!(query_checks, 10);
        // Cancel after the complete outgoing walk, during the reverse walk.
        let mut component_checks = 0;
        let _ = graph.reachable(0, Direction::Outgoing, &mut || {
            component_checks += 1;
            false
        }).unwrap();
        let forward_checks = component_checks;
        component_checks = 0;
        assert_eq!(
            graph.strong_component(0, &mut || {
                component_checks += 1;
                component_checks > forward_checks
            })
            .unwrap_err(),
            Error::Canceled,
        );
        // A canceled query never changes the immutable accepted graph.
        assert_eq!(
            graph.reachable(0, Direction::Outgoing, &mut || false).unwrap().depth(99),
            Some(1),
        );
    }

    #[test]
    fn long_chain_uses_iterative_traversal_and_exact_distance() {
        let nodes = 10_000;
        let edges: Vec<_> = (1..nodes).map(|node| (node - 1, node)).collect();
        let graph = graph(nodes, &edges);
        let forward = graph.reachable(0, Direction::Outgoing, &mut || false).unwrap();
        assert_eq!(forward.depth(nodes - 1), Some(nodes - 1));
        assert_eq!(forward.parent(nodes - 1), Some(nodes - 2));
        let backward = graph.reachable(nodes - 1, Direction::Incoming, &mut || false).unwrap();
        assert_eq!(backward.depth(0), Some(nodes - 1));
        assert_eq!(backward.parent(0), Some(1));
    }

    #[test]
    fn all_three_node_graphs_match_independent_all_pairs_oracle() {
        // Exhaust every directed topology, including loops. The independent
        // Floyd-Warshall oracle checks shortest distance, not just membership.
        const N: usize = 3;
        for mask in 0..(1usize << (N * N)) {
            let mut edges = Vec::new();
            let mut expected = [[None; N]; N];
            for (node, row) in expected.iter_mut().enumerate() {
                row[node] = Some(0usize);
            }
            for (source, row) in expected.iter_mut().enumerate() {
                for (target, distance) in row.iter_mut().enumerate() {
                    if mask & (1 << (source * N + target)) != 0 {
                        edges.push((source, target));
                        if source != target {
                            *distance = Some(1);
                        }
                    }
                }
            }
            for via in 0..N {
                for source in 0..N {
                    for target in 0..N {
                        if let (Some(left), Some(right)) = (expected[source][via], expected[via][target]) {
                            let candidate = left + right;
                            if expected[source][target].is_none_or(|old| candidate < old) {
                                expected[source][target] = Some(candidate);
                            }
                        }
                    }
                }
            }
            let graph = graph(N, &edges);
            for start in 0..N {
                let component = graph.strong_component(start, &mut || false).unwrap();
                for direction in [Direction::Outgoing, Direction::Incoming] {
                    let result = graph.reachable(start, direction, &mut || false).unwrap();
                    for node in 0..N {
                        let distance = match direction {
                            Direction::Outgoing => expected[start][node],
                            Direction::Incoming => expected[node][start],
                        };
                        assert_eq!(result.depth(node), distance, "mask={mask} start={start} node={node}");
                        if let Some(parent) = result.parent(node) {
                            let edge = match direction {
                                Direction::Outgoing => (parent, node),
                                Direction::Incoming => (node, parent),
                            };
                            assert!(edges.contains(&edge));
                            assert_eq!(result.depth(parent).map(|depth| depth + 1), distance);
                        } else {
                            assert!(node == start || distance.is_none());
                        }
                        assert_eq!(
                            component[node],
                            expected[start][node].is_some() && expected[node][start].is_some(),
                        );
                    }
                }
            }
        }
    }
}
