//! Exact unweighted distance sums for graphs joined at cut vertices.
//! Each pair contributes the distance it crosses in each block on its route.
//! A vertex's mass in a block counts all original vertices entering there.
use super::{Graph, visit_biconnected_blocks};

pub(super) struct DistanceSum {
    /// None when a pair of vertices is unreachable.
    pub(super) unordered: Option<u128>,
    pub(super) nodes_touched: usize,
    pub(super) edges_scanned: usize,
    pub(super) stack_peak: usize,
}

/// Sum over unordered pairs, declining blocks that require a general search.
pub(super) fn distance_sum(graph: &Graph) -> Option<DistanceSum> {
    let n = graph.node_count();
    if n < 2 || graph.edge_count() < n - 1 {
        return Some(DistanceSum {
            unordered: (n < 2).then_some(0),
            nodes_touched: 0,
            edges_scanned: 0,
            stack_peak: 0,
        });
    }
    let mut mass = vec![1usize; n];
    let mut local = vec![usize::MAX; n];
    let mut vertices = Vec::new();
    let mut components = 0;
    let mut sum = Some(0_u128);
    let (edges_scanned, stack_peak) = visit_biconnected_blocks(
        graph,
        |edges| {
            let Some(total) = sum.as_mut() else { return };
            // The first DFS tree edge enters this block from its parent.
            // When the block closes, all descendant masses are final.
            let entry = edges[0].0;
            if edges.len() == 1 {
                let below = mass[edges[0].1];
                *total += below as u128 * (n - below) as u128;
                mass[entry] += below;
                return;
            }
            for &(u, v) in edges {
                for x in [u, v] {
                    if local[x] == usize::MAX {
                        local[x] = vertices.len();
                        vertices.push(x);
                    }
                }
            }
            let order = vertices.len();
            let below: usize = vertices
                .iter()
                .filter(|&&v| v != entry)
                .map(|&v| mass[v])
                .sum();
            let weight = |v: usize| (if v == entry { n - below } else { mass[v] }) as u128;
            if edges.len() as u128 == order as u128 * (order - 1) as u128 / 2 {
                let mut seen = 0;
                for &v in &vertices {
                    let w = weight(v);
                    *total += seen * w;
                    seen += w;
                }
            } else if edges.len() == order {
                // A biconnected simple block with as many edges as vertices
                // is a cycle. Walk it in cyclic order before sliding the sum.
                let mut neighbors = vec![[usize::MAX; 2]; order];
                for &(u, v) in edges {
                    let (u, v) = (local[u], local[v]);
                    for (a, b) in [(u, v), (v, u)] {
                        let slot = usize::from(neighbors[a][0] != usize::MAX);
                        neighbors[a][slot] = b;
                    }
                }
                let mut weights = Vec::with_capacity(order);
                let (mut prev, mut cur) = (usize::MAX, 0);
                for _ in 0..order {
                    weights.push(weight(vertices[cur]));
                    let [a, b] = neighbors[cur];
                    (prev, cur) = (cur, if a == prev { b } else { a });
                }
                *total += cycle_distance_sum(&weights);
            } else {
                sum = None;
                return;
            }
            mass[entry] += below;
            for v in vertices.drain(..) {
                local[v] = usize::MAX;
            }
        },
        |_| components += 1,
    );
    if sum.is_none() && components == 1 {
        return None;
    }
    Some(DistanceSum {
        unordered: if components == 1 { sum } else { None },
        nodes_touched: n,
        edges_scanned,
        stack_peak,
    })
}

fn cycle_distance_sum(weight: &[u128]) -> u128 {
    let n = weight.len();
    let half = (n - 1) / 2;
    // Count each non-antipodal pair once in the shorter forward direction.
    let mut forward: u128 = weight[1..=half].iter().sum();
    let mut distance: u128 = (1..=half).map(|d| d as u128 * weight[d]).sum();
    let mut total = 0;
    for i in 0..n {
        total += weight[i] * distance;
        if n.is_multiple_of(2) && i < n / 2 {
            total += weight[i] * weight[i + n / 2] * (n / 2) as u128;
        }
        let incoming = weight[(i + half + 1) % n];
        distance = distance - forward + half as u128 * incoming;
        forward = forward - weight[(i + 1) % n] + incoming;
    }
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn joined_blocks_count_pairs_crossing_articulations() {
        let mut g = Graph::strict();
        // Odd and even rings meet at vertex 2. The bridge and tail clique
        // give their shared vertices unequal masses in both rings.
        for (a, b) in [
            ("0", "1"), ("1", "2"), ("2", "3"), ("3", "4"), ("4", "0"),
            ("2", "5"), ("5", "6"), ("6", "7"), ("7", "2"), ("7", "8"),
            ("8", "9"), ("8", "A"), ("8", "B"), ("9", "A"), ("9", "B"), ("A", "B"),
            ("4", "4"),
        ] {
            g.add_edge(a, b).unwrap();
        }
        assert_eq!(distance_sum(&g).unwrap().unordered, Some(175));
        assert_eq!(super::super::wiener_index(&g), 175.0);
        assert_eq!(
            super::super::average_shortest_path_length(&g).average_shortest_path_length,
            175.0 / 66.0
        );
        let _ = g.add_node("isolate");
        assert!(super::super::wiener_index(&g).is_infinite());
    }

    #[test]
    fn chorded_nonclique_uses_general_distances() {
        let mut g = Graph::strict();
        for (a, b) in [("a", "b"), ("b", "c"), ("c", "d"), ("d", "a"), ("a", "c")] {
            g.add_edge(a, b).unwrap();
        }
        assert!(distance_sum(&g).is_none());
        assert_eq!(super::super::wiener_index(&g), 7.0);
    }
}
