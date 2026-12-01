//! Gomory-Hu cut trees for finite nonnegative integer capacities.
//!
//! One residual topology, level graph, traversal queue and path workspace serve
//! all n-1 cuts. The maximal source side of each minimum cut fixes the same
//! tree updates regardless of which maximum-flow augmentations were chosen.

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum CutTreeError {
    EndpointOutOfRange,
    CapacityOverflow,
}

struct Residual {
    adjacency: Vec<Vec<usize>>,
    targets: Vec<usize>,
    initial: Vec<u64>,
    capacity: Vec<u64>,
    level: Vec<usize>,
    cursor: Vec<usize>,
    queue: Vec<usize>,
    path: Vec<usize>,
    source_side: Vec<bool>,
}

impl Residual {
    fn new(n: usize, edges: &[(usize, usize, u64)]) -> Result<Self, CutTreeError> {
        let mut total = 0_u64;
        for &(source, target, capacity) in edges {
            if source >= n || target >= n {
                return Err(CutTreeError::EndpointOutOfRange);
            }
            if source != target {
                total = total.checked_add(capacity).ok_or(CutTreeError::CapacityOverflow)?;
            }
        }
        // Each undirected residual pair starts with capacity c in both
        // directions. A reverse residual can grow to 2c; every cut value is
        // at most the sum of all capacities. Bound both without saturation.
        if total > u64::MAX / 2 {
            return Err(CutTreeError::CapacityOverflow);
        }
        let mut residual = Self {
            adjacency: vec![Vec::new(); n],
            targets: Vec::new(),
            initial: Vec::new(),
            capacity: Vec::new(),
            level: vec![usize::MAX; n],
            cursor: vec![0; n],
            queue: Vec::with_capacity(n),
            path: Vec::with_capacity(n),
            source_side: vec![false; n],
        };
        for &(source, target, capacity) in edges {
            if source == target || capacity == 0 {
                continue;
            }
            let arc = residual.targets.len();
            residual.adjacency[source].push(arc);
            residual.targets.push(target);
            residual.initial.push(capacity);
            residual.adjacency[target].push(arc + 1);
            residual.targets.push(source);
            residual.initial.push(capacity);
        }
        residual.capacity = residual.initial.clone();
        Ok(residual)
    }

    fn build_levels(&mut self, source: usize, target: usize) -> bool {
        self.level.fill(usize::MAX);
        self.level[source] = 0;
        self.queue.clear();
        self.queue.push(source);
        let mut head = 0;
        while head < self.queue.len() {
            let node = self.queue[head];
            head += 1;
            for &arc in &self.adjacency[node] {
                let next = self.targets[arc];
                if self.capacity[arc] != 0 && self.level[next] == usize::MAX {
                    self.level[next] = self.level[node] + 1;
                    self.queue.push(next);
                }
            }
        }
        self.level[target] != usize::MAX
    }

    fn blocking_flow(&mut self, source: usize, target: usize) -> u64 {
        self.cursor.fill(0);
        self.path.clear();
        let mut node = source;
        let mut value = 0;
        loop {
            if node == target {
                let amount = self.path.iter().map(|&arc| self.capacity[arc]).min().unwrap();
                for &arc in &self.path {
                    self.capacity[arc] -= amount;
                    self.capacity[arc ^ 1] += amount;
                }
                value += amount;
                self.path.clear();
                node = source;
                continue;
            }

            while self.cursor[node] < self.adjacency[node].len() {
                let arc = self.adjacency[node][self.cursor[node]];
                let next = self.targets[arc];
                if self.capacity[arc] != 0 && self.level[next] == self.level[node] + 1 {
                    break;
                }
                self.cursor[node] += 1;
            }
            if self.cursor[node] < self.adjacency[node].len() {
                let arc = self.adjacency[node][self.cursor[node]];
                self.path.push(arc);
                node = self.targets[arc];
                continue;
            }

            // No admissible path through this vertex remains in this level
            // graph. Iterative backtracking also handles very long networks
            // without a recursive DFS consuming the native thread stack.
            self.level[node] = usize::MAX;
            if node == source {
                break;
            }
            let arc = self.path.pop().unwrap();
            node = self.targets[arc ^ 1];
            self.cursor[node] += 1;
        }
        value
    }

    fn cut(&mut self, source: usize, target: usize) -> u64 {
        self.capacity.copy_from_slice(&self.initial);
        let mut value = 0;
        while self.build_levels(source, target) {
            value += self.blocking_flow(source, target);
        }

        // NetworkX minimum_cut chooses the complement of all vertices that
        // can still reach t, including disconnected vertices on s's side.
        // Forward reachability from s can select a different minimum cut.
        self.source_side.fill(true);
        self.source_side[target] = false;
        self.queue.clear();
        self.queue.push(target);
        let mut head = 0;
        while head < self.queue.len() {
            let node = self.queue[head];
            head += 1;
            for &arc in &self.adjacency[node] {
                let previous = self.targets[arc];
                if self.capacity[arc ^ 1] != 0 && self.source_side[previous] {
                    self.source_side[previous] = false;
                    self.queue.push(previous);
                }
            }
        }
        value
    }
}

/// Return (child, parent, cut value) in original non-root vertex order.
///
/// Vertex zero is the initial root. Parallel entries are additive, self-loops
/// are ignored, and zero capacities do not connect vertices. Disconnected
/// inputs produce zero-weight links between their components. The total
/// non-loop capacity must be at most u64::MAX / 2.
pub fn integer_cut_tree(
    node_count: usize,
    edges: &[(usize, usize, u64)],
) -> Result<Vec<(usize, usize, u64)>, CutTreeError> {
    let mut residual = Residual::new(node_count, edges)?;
    if node_count < 2 {
        return Ok(Vec::new());
    }
    let mut parent = vec![0; node_count];
    let mut weight = vec![0; node_count];
    let mut labeled = vec![false; node_count];
    for source in 1..node_count {
        let target = parent[source];
        let value = residual.cut(source, target);
        weight[source] = value;
        labeled[source] = true;
        for node in 1..node_count {
            if node != source && residual.source_side[node] && parent[node] == target {
                parent[node] = source;
                // Preserve an already labeled edge when reattaching it.
                // Unvisited children inherit the current cut until their
                // own source iteration replaces that provisional label.
                if !labeled[node] {
                    weight[node] = value;
                    labeled[node] = true;
                }
            }
        }
        if target != 0 && residual.source_side[parent[target]] {
            parent[source] = parent[target];
            weight[source] = weight[target];
            parent[target] = source;
            weight[target] = value;
        }
    }
    Ok((1..node_count).map(|node| (node, parent[node], weight[node])).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn canonical_cut(n: usize, edges: &[(usize, usize, u64)], s: usize, t: usize) -> (u64, usize) {
        let mut value = u64::MAX;
        let mut maximal_side = 0;
        for side in 1..(1 << n) - 1 {
            if side & (1 << s) == 0 || side & (1 << t) != 0 {
                continue;
            }
            let capacity: u64 = edges.iter().filter(|&&(u, v, _)| {
                (side & (1 << u) != 0) != (side & (1 << v) != 0)
            }).map(|&(_, _, capacity)| capacity).sum();
            if capacity < value {
                value = capacity;
                maximal_side = side;
            } else if capacity == value {
                maximal_side |= side;
            }
        }
        (value, maximal_side)
    }

    fn tree_cut(n: usize, tree: &[(usize, usize, u64)], source: usize, target: usize) -> u64 {
        let mut seen = vec![false; n];
        let mut pending = vec![(source, u64::MAX)];
        while let Some((node, value)) = pending.pop() {
            if node == target {
                return value;
            }
            seen[node] = true;
            for &(u, v, capacity) in tree {
                let next = if u == node { v } else if v == node { u } else { continue };
                if !seen[next] {
                    pending.push((next, value.min(capacity)));
                }
            }
        }
        panic!("cut tree is disconnected");
    }

    #[test]
    fn all_four_node_ternary_networks_match_every_cut() {
        for mut code in 0..729 {
            let mut edges = Vec::new();
            for source in 0..4 {
                for target in source + 1..4 {
                    edges.push((source, target, code % 3));
                    code /= 3;
                }
            }
            let tree = integer_cut_tree(4, &edges).unwrap();
            let mut residual = Residual::new(4, &edges).unwrap();
            assert_eq!(tree.len(), 3);
            for source in 0..4 {
                for target in 0..4 {
                    if source == target { continue; }
                    let (value, side) = canonical_cut(4, &edges, source, target);
                    assert_eq!(residual.cut(source, target), value);
                    assert_eq!(
                        residual.source_side.iter().enumerate().fold(0, |mask, (v, &in_source)| {
                            mask | if in_source { 1 << v } else { 0 }
                        }),
                        side,
                    );
                    assert_eq!(tree_cut(4, &tree, source, target), value);
                }
            }
        }
    }

    #[test]
    fn loops_parallel_edges_and_disconnected_vertices() {
        let edges = [(0, 1, 3), (0, 1, 4), (0, 0, u64::MAX), (2, 3, 0)];
        let tree = integer_cut_tree(5, &edges).unwrap();
        assert_eq!(tree_cut(5, &tree, 0, 1), 7);
        for source in 0..5 {
            for target in 2..5 {
                if source != target {
                    assert_eq!(tree_cut(5, &tree, source, target), 0);
                }
            }
        }
    }

    #[test]
    fn empty_singleton_and_invalid_arrays() {
        assert_eq!(integer_cut_tree(0, &[]), Ok(Vec::new()));
        assert_eq!(integer_cut_tree(1, &[(0, 0, u64::MAX)]), Ok(Vec::new()));
        assert_eq!(integer_cut_tree(2, &[(0, 2, 1)]), Err(CutTreeError::EndpointOutOfRange));
        assert_eq!(integer_cut_tree(2, &[(0, 1, u64::MAX)]), Err(CutTreeError::CapacityOverflow));
        let capacity = u64::MAX / 2;
        assert_eq!(integer_cut_tree(2, &[(0, 1, capacity)]), Ok(vec![(1, 0, capacity)]));
    }

    #[test]
    fn long_path_has_no_recursive_search() {
        let n = 1024;
        let edges: Vec<_> = (1..n).map(|v| (v - 1, v, 7)).collect();
        let tree = integer_cut_tree(n, &edges).unwrap();
        assert_eq!(tree.len(), n - 1);
        assert!(tree.iter().all(|&(_, _, capacity)| capacity == 7));
        assert_eq!(tree_cut(n, &tree, 0, n - 1), 7);
    }
}
