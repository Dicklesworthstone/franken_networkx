//! All vertex eccentricities across blocks separated by cut vertices.
//! The first pass measures descendant branches. The second supplies each
//! block with the farthest vertex outside it, excluding that same branch.
use super::{Graph, block_distance::diameter_two_distance_sum, visit_biconnected_blocks};
use std::collections::VecDeque;

pub(super) struct Eccentricities {
    pub(super) values: Vec<usize>,
    pub(super) edges_scanned: usize,
    pub(super) stack_peak: usize,
}

enum Shape {
    Clique,
    Cycle,
    Small(Vec<u64>),
}

struct Block {
    // The first vertex is the articulation through which DFS entered.
    vertices: Vec<usize>,
    shape: Shape,
    height: usize,
}

/// Return component-local maxima, matching the general Rust distance kernel.
/// The public Python binding checks connectedness before consuming the result.
pub(super) fn eccentricities(graph: &Graph) -> Option<Eccentricities> {
    let n = graph.node_count();
    if n < 2 {
        return Some(Eccentricities {
            values: vec![0; n],
            edges_scanned: 0,
            stack_peak: 0,
        });
    }
    if diameter_two_distance_sum(graph).is_some() {
        let values = (0..n)
            .map(|v| {
                let degree = graph.neighbor_count_by_index(v)
                    - usize::from(graph.has_edge_by_indices(v, v));
                if degree == n - 1 { 1 } else { 2 }
            })
            .collect();
        return Some(Eccentricities {
            values,
            edges_scanned: 0,
            stack_peak: 0,
        });
    }

    let mut down = vec![0; n];
    let mut second = vec![0; n];
    let mut local = vec![usize::MAX; n];
    let mut blocks = Vec::new();
    let mut supported = true;
    let mut block_edges_scanned = 0;
    let (edges_scanned, stack_peak) = visit_biconnected_blocks(
        graph,
        |edges| {
            if !supported {
                return;
            }
            let mut vertices = Vec::new();
            for &(u, v) in edges {
                for vertex in [u, v] {
                    if local[vertex] == usize::MAX {
                        local[vertex] = vertices.len();
                        vertices.push(vertex);
                    }
                }
            }
            let order = vertices.len();
            let shape = if edges.len() as u128 == order as u128 * (order - 1) as u128 / 2 {
                Shape::Clique
            } else if edges.len() == order {
                let mut neighbors = vec![[usize::MAX; 2]; order];
                for &(u, v) in edges {
                    let (u, v) = (local[u], local[v]);
                    for (a, b) in [(u, v), (v, u)] {
                        let slot = usize::from(neighbors[a][0] != usize::MAX);
                        neighbors[a][slot] = b;
                    }
                }
                let mut ordered = Vec::with_capacity(order);
                let (mut previous, mut current) = (usize::MAX, 0);
                for _ in 0..order {
                    ordered.push(vertices[current]);
                    let [a, b] = neighbors[current];
                    (previous, current) = (current, if a == previous { b } else { a });
                }
                vertices = ordered;
                Shape::Cycle
            } else if order < n && order <= u64::BITS as usize {
                let mut adjacency = vec![0_u64; order];
                for &(u, v) in edges {
                    let (u, v) = (local[u], local[v]);
                    adjacency[u] |= 1_u64 << v;
                    adjacency[v] |= 1_u64 << u;
                }
                Shape::Small(adjacency)
            } else {
                supported = false;
                return;
            };
            let entry = vertices[0];
            let height = match &shape {
                Shape::Small(adjacency) => {
                    let heights: Vec<_> = vertices.iter().map(|&v| down[v]).collect();
                    small_maximum(adjacency, &heights, 0, &mut block_edges_scanned)
                }
                _ => vertices
                    .iter()
                    .enumerate()
                    .skip(1)
                    .map(|(i, &v)| {
                        down[v] + if matches!(shape, Shape::Clique) { 1 } else { i.min(order - i) }
                    })
                    .max()
                    .unwrap_or(0),
            };
            if height >= down[entry] {
                second[entry] = down[entry];
                down[entry] = height;
            } else {
                second[entry] = second[entry].max(height);
            }
            for &v in &vertices {
                local[v] = usize::MAX;
            }
            blocks.push(Block { vertices, shape, height });
        },
        |_| {},
    );
    if !supported {
        return None;
    }

    let mut up = vec![0; n];
    for block in blocks.iter().rev() {
        let entry = block.vertices[0];
        let other_branch = if down[entry] == block.height {
            second[entry]
        } else {
            down[entry]
        };
        let mut heights: Vec<_> = block.vertices.iter().map(|&v| down[v]).collect();
        heights[0] = up[entry].max(other_branch);
        let outside = match &block.shape {
            Shape::Clique => clique_maxima(&heights),
            Shape::Cycle => cycle_maxima(&heights),
            Shape::Small(adjacency) => (0..heights.len())
                .map(|source| small_maximum(adjacency, &heights, source, &mut block_edges_scanned))
                .collect(),
        };
        for (&vertex, height) in block.vertices.iter().zip(outside).skip(1) {
            up[vertex] = height;
        }
    }
    Some(Eccentricities {
        values: down.into_iter().zip(up).map(|(a, b)| a.max(b)).collect(),
        edges_scanned: edges_scanned + block_edges_scanned,
        stack_peak,
    })
}

/// The word-sized adjacency bounds all work to this block. Attachment
/// heights account for vertices outside it, without searching those branches.
fn small_maximum(
    adjacency: &[u64],
    heights: &[usize],
    source: usize,
    edges_scanned: &mut usize,
) -> usize {
    let mut frontier = 1_u64 << source;
    let mut seen = frontier;
    let mut depth = 0;
    let mut farthest = 0;
    while frontier != 0 {
        let mut next = 0;
        while frontier != 0 {
            let v = frontier.trailing_zeros() as usize;
            frontier &= frontier - 1;
            next |= adjacency[v];
            *edges_scanned += adjacency[v].count_ones() as usize;
            if v != source {
                farthest = farthest.max(heights[v] + depth);
            }
        }
        frontier = next & !seen;
        seen |= frontier;
        depth += 1;
    }
    farthest
}

fn clique_maxima(heights: &[usize]) -> Vec<usize> {
    let (mut largest, mut second) = (0, 0);
    for &height in heights {
        if height >= largest {
            second = largest;
            largest = height;
        } else {
            second = second.max(height);
        }
    }
    heights
        .iter()
        .map(|&height| 1 + if height == largest { second } else { largest })
        .collect()
}

/// Maximize height[j] + distance(i,j) over j != i on an unweighted ring.
fn cycle_maxima(heights: &[usize]) -> Vec<usize> {
    let mut result = forward_cycle_maxima(heights);
    let reversed: Vec<_> = heights.iter().rev().copied().collect();
    for (answer, back) in result.iter_mut().zip(forward_cycle_maxima(&reversed).into_iter().rev()) {
        *answer = (*answer).max(back);
    }
    result
}

fn forward_cycle_maxima(heights: &[usize]) -> Vec<usize> {
    let n = heights.len();
    let half = n / 2;
    let mut candidates: VecDeque<usize> = VecDeque::with_capacity(half + 1);
    let mut result = vec![0; n];
    // Each window contains only the forward half of the ring, so its
    // offsets are shortest distances. Excluding offset zero is essential:
    // a vertex's own descendant branch must not be returned as its parent.
    for right in 1..n + half {
        let left = right.saturating_sub(half);
        while candidates.front().is_some_and(|&j| j <= left) {
            candidates.pop_front();
        }
        let score = heights[right % n] + right;
        while candidates.back().is_some_and(|&j| heights[j % n] + j <= score) {
            candidates.pop_back();
        }
        candidates.push_back(right);
        if right >= half {
            let best = candidates[0];
            result[left] = heights[best % n] + best - left;
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{BitparArm, distance_measures, distance_measures_arm};

    fn compare(graph: &Graph) {
        let actual = distance_measures(graph);
        let expected = distance_measures_arm(graph, BitparArm::PerSource);
        assert_eq!(actual.eccentricity, expected.eccentricity);
        assert_eq!(actual.diameter, expected.diameter);
        assert_eq!(actual.radius, expected.radius);
        assert_eq!(actual.center, expected.center);
        assert_eq!(actual.periphery, expected.periphery);
    }

    #[test]
    fn rings_with_unequal_branches_and_cliques() {
        let mut graph = Graph::strict();
        for (u, v) in [
            ("0", "1"), ("1", "2"), ("2", "3"), ("3", "4"), ("4", "0"),
            ("2", "5"), ("5", "6"), ("6", "7"), ("7", "2"),
            ("0", "8"), ("8", "9"), ("7", "A"), ("A", "B"),
            ("B", "C"), ("C", "D"), ("D", "E"), ("E", "C"),
            ("E", "F"), ("C", "F"), ("D", "F"), ("4", "4"),
        ] {
            graph.add_edge(u, v).unwrap();
        }
        assert!(eccentricities(&graph).is_some());
        compare(&graph);
    }

    #[test]
    fn disconnected_components_and_removed_node_slots() {
        let mut graph = Graph::strict();
        for (u, v) in [("a", "b"), ("b", "c"), ("x", "y"), ("z", "z")] {
            graph.add_edge(u, v).unwrap();
        }
        let _ = graph.add_node("isolated");
        compare(&graph);
        graph.remove_node("b").unwrap();
        compare(&graph);
        graph.add_edge("a", "c").unwrap();
        compare(&graph);
    }

    #[test]
    fn irregular_blocks_are_bounded_at_the_word_size() {
        for order in [64, 65] {
            let mut graph = Graph::strict();
            for v in 0..order {
                graph.add_edge(&v.to_string(), &((v + 1) % order).to_string()).unwrap();
            }
            graph.add_edge("0", "2").unwrap();
            graph.add_edge("3", "leaf").unwrap();
            assert_eq!(eccentricities(&graph).is_some(), order == 64);
            compare(&graph);
        }
    }

    #[test]
    fn irregular_blocks_with_multiple_articulations() {
        let mut graph = Graph::strict();
        for (u, v) in [
            ("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "a"), ("a", "c"),
            ("b", "x"), ("x", "y"), ("e", "p"), ("p", "q"), ("q", "r"),
            ("d", "s"), ("s", "t"), ("t", "u"), ("u", "v"), ("v", "s"), ("s", "u"),
        ] {
            graph.add_edge(u, v).unwrap();
        }
        assert!(eccentricities(&graph).is_some());
        compare(&graph);
    }

    #[test]
    fn ring_maxima_exclude_own_branch_for_odd_and_even_orders() {
        for order in 3..=35 {
            for seed in 0..17 {
                let heights: Vec<_> = (0..order).map(|i| (i * 13 + seed * 7) % 23).collect();
                let actual = cycle_maxima(&heights);
                for i in 0..order {
                    let expected = (0..order)
                        .filter(|&j| j != i)
                        .map(|j| heights[j] + i.abs_diff(j).min(order - i.abs_diff(j)))
                        .max()
                        .unwrap();
                    assert_eq!(actual[i], expected);
                }
            }
        }
    }

    #[test]
    fn long_path_and_cycle_use_structural_kernel() {
        let mut graph = Graph::strict();
        let n = 513;
        for v in 1..n {
            graph.add_edge(&(v - 1).to_string(), &v.to_string()).unwrap();
        }
        let answer = distance_measures(&graph);
        assert_eq!(answer.diameter, n - 1);
        assert_eq!(answer.radius, n / 2);
        assert_eq!(answer.witness.algorithm, "block_distance_measures");
        graph.add_edge("0", &(n - 1).to_string()).unwrap();
        let answer = distance_measures(&graph);
        assert!(answer.eccentricity.iter().all(|e| e.value == n / 2));
        compare(&graph);
    }
}
