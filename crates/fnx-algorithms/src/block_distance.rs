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
    if let Some(total) = diameter_two_distance_sum(graph) {
        return Some(DistanceSum {
            unordered: Some(total),
            nodes_touched: n,
            // Degrees and self-loop membership are indexed. No walk or
            // edge-stack allocation is required to certify the sum.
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
            } else if order < n && order <= u64::BITS as usize {
                // A word holds every vertex in this block. Local BFS then
                // scans one adjacency mask per reached vertex, irrespective
                // of the number of edges or vertices in the rest of the graph.
                let mut adjacency = vec![0_u64; order];
                for &(u, v) in edges {
                    let (u, v) = (local[u], local[v]);
                    adjacency[u] |= 1_u64 << v;
                    adjacency[v] |= 1_u64 << u;
                }
                let weights: Vec<_> = vertices.iter().map(|&v| weight(v)).collect();
                *total += small_block_distance_sum(&adjacency, &weights);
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

/// A universal vertex, or degrees summing to at least n - 1 for every
/// pair, guarantees diameter at most two. Two non-neighbors can draw
/// from only n - 2 possible neighbors, so their neighborhoods intersect.
pub(super) fn diameter_two_distance_sum(graph: &Graph) -> Option<u128> {
    let n = graph.node_count();
    let mut least = usize::MAX;
    let mut second = usize::MAX;
    let mut greatest = 0;
    let mut nonloop_edges = graph.edge_count();
    for v in 0..n {
        let has_loop = usize::from(graph.has_edge_by_indices(v, v));
        let degree = graph.neighbor_count_by_index(v) - has_loop;
        nonloop_edges -= has_loop;
        if degree < least {
            second = least;
            least = degree;
        } else {
            second = second.min(degree);
        }
        greatest = greatest.max(degree);
    }
    if greatest == n - 1 || least >= n - 1 - second {
        // Every distinct pair costs two, with a discount for each edge.
        Some(n as u128 * (n - 1) as u128 - nonloop_edges as u128)
    } else {
        None
    }
}

fn small_block_distance_sum(adjacency: &[u64], weight: &[u128]) -> u128 {
    let mut total = 0;
    for source in 0..adjacency.len() {
        let mut frontier = 1_u64 << source;
        let mut seen = frontier;
        let mut depth = 0_u128;
        while frontier != 0 {
            let mut next = 0;
            let mut layer_mass = 0;
            while frontier != 0 {
                let v = frontier.trailing_zeros() as usize;
                frontier &= frontier - 1;
                next |= adjacency[v];
                if v > source {
                    layer_mass += weight[v];
                }
            }
            total += weight[source] * depth * layer_mass;
            frontier = next & !seen;
            seen |= frontier;
            depth += 1;
        }
    }
    total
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
    fn chorded_block_uses_attachment_masses() {
        let mut g = Graph::strict();
        for (a, b) in [("a", "b"), ("b", "c"), ("c", "d"), ("d", "a"), ("a", "c")] {
            g.add_edge(a, b).unwrap();
        }
        assert_eq!(distance_sum(&g).unwrap().unordered, Some(7));
        assert_eq!(super::super::wiener_index(&g), 7.0);
        // With a pendant vertex, count all cross-block pairs using the
        // attachment mass at b. The chord in the diamond is significant.
        g.add_edge("b", "e").unwrap();
        assert_eq!(distance_sum(&g).unwrap().unordered, Some(15));
        assert_eq!(super::super::wiener_index(&g), 15.0);
    }
    #[test]
    fn diameter_two_in_hubs_and_dense_graphs_ignores_loops() {
        let mut star = Graph::strict();
        for leaf in ["0", "1", "2", "3", "4", "5"] {
            star.add_edge("hub", leaf).unwrap();
            star.add_edge(leaf, leaf).unwrap();
        }
        assert_eq!(diameter_two_distance_sum(&star), Some(36));
        assert_eq!(distance_sum(&star).unwrap().stack_peak, 0);

        // K(3,3) has no universal vertex. The six within-part pairs
        // have distance two. Self-loops leave their distances unchanged.
        let mut dense = Graph::strict();
        for a in ["a", "b", "c"] {
            for b in ["x", "y", "z"] {
                dense.add_edge(a, b).unwrap();
            }
        }
        dense.add_edge("a", "a").unwrap();
        assert_eq!(diameter_two_distance_sum(&dense), Some(21));
        assert_eq!(super::super::wiener_index(&dense), 21.0);

        // Loops at the ends of a four-node path must not certify
        // diameter two. Its three-edge end-to-end pair contributes three.
        let mut path = Graph::strict();
        for (a, b) in [("0", "1"), ("1", "2"), ("2", "3"), ("0", "0"), ("3", "3")] {
            path.add_edge(a, b).unwrap();
        }
        assert_eq!(diameter_two_distance_sum(&path), None);
        assert_eq!(super::super::wiener_index(&path), 10.0);
    }

    #[test]
    fn chorded_ring_crosses_the_word_boundary() {
        for (order, expected) in [(64, 33329_u128), (65, 34914)] {
            let mut g = Graph::strict();
            let labels: Vec<_> = (0..order).map(|v| v.to_string()).collect();
            for i in 0..order {
                g.add_edge(&labels[i], &labels[(i + 1) % order]).unwrap();
            }
            g.add_edge(&labels[0], &labels[2]).unwrap();
            g.add_edge(&labels[0], "leaf").unwrap();
            if order == 64 {
                assert_eq!(distance_sum(&g).unwrap().unordered, Some(expected));
            } else {
                assert!(distance_sum(&g).is_none());
            }
            assert_eq!(super::super::wiener_index(&g), expected as f64);
        }
    }

}
