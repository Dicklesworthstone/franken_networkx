//! Exact sums of unweighted distances in undirected forests.
use super::GraphView;

pub(super) struct ForestDistances {
    pub(super) sums: Vec<usize>,
    pub(super) reached: Vec<usize>,
    pub(super) edges_scanned: usize,
    pub(super) queue_peak: usize,
}

/// Accumulate descendant distances, then move the root across each tree edge.
/// Self-loops have no effect on unweighted paths. Cyclic graphs decline.
pub(super) fn distance_sums<G: GraphView>(graph: &G) -> Option<ForestDistances> {
    if graph.is_directed() {
        return None;
    }
    let n = graph.node_count();
    // Even allowing a loop at every vertex, a simple forest has fewer
    // than 2n edges. Dense inputs can retain the general kernel immediately.
    if n > 0 && graph.edge_count() >= n.saturating_mul(2) {
        return None;
    }
    let rows = (0..n)
        .map(|u| graph.in_neighbors_indices(u))
        .collect::<Option<Vec<_>>>()?;
    let mut parent = vec![usize::MAX; n];
    let mut size = vec![1usize; n];
    let mut below = vec![0usize; n];
    let mut sums = vec![0usize; n];
    let mut reached = vec![0usize; n];
    let mut order = Vec::with_capacity(n);
    let mut edges_scanned = 0;
    let mut queue_peak = 0;
    for root in 0..n {
        if parent[root] != usize::MAX {
            continue;
        }
        let start = order.len();
        parent[root] = root;
        order.push(root);
        queue_peak = queue_peak.max(1);
        let mut head = start;
        while head < order.len() {
            let u = order[head];
            head += 1;
            edges_scanned += rows[u].len();
            for &v in rows[u] {
                if v == u || v == parent[u] {
                    continue;
                }
                if parent[v] != usize::MAX {
                    return None;
                }
                parent[v] = u;
                order.push(v);
            }
            queue_peak = queue_peak.max(order.len() - head);
        }
        let count = order.len() - start;
        for &v in order[start + 1..].iter().rev() {
            let p = parent[v];
            size[p] += size[v];
            below[p] += below[v] + size[v];
        }
        sums[root] = below[root];
        reached[root] = count;
        for &v in &order[start + 1..] {
            // Moving the source from p to v shortens every route into v's
            // subtree by one and lengthens all other routes by one.
            sums[v] = sums[parent[v]] - size[v] + (count - size[v]);
            reached[v] = count;
        }
    }
    Some(ForestDistances { sums, reached, edges_scanned, queue_peak })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{BitparArm, closeness_centrality_generic_arm};
    use fnx_classes::Graph;

    #[test]
    fn forests_match_general_scores_with_both_normalizations() {
        for seed in 0usize..19 {
            let mut graph = Graph::strict();
            for v in 0..47 {
                let _ = graph.add_node(v.to_string());
                if v > 0 && (v + seed) % 7 != 0 {
                    let parent = (v * 17 + seed) % v;
                    graph.add_edge(v.to_string(), parent.to_string()).unwrap();
                }
                if (v + seed) % 5 == 0 {
                    graph.add_edge(v.to_string(), v.to_string()).unwrap();
                }
            }
            for improved in [false, true] {
                let actual = closeness_centrality_generic_arm(&graph, BitparArm::Auto, improved);
                let expected = closeness_centrality_generic_arm(&graph, BitparArm::PerSource, improved);
                assert_eq!(actual.scores, expected.scores);
                assert_eq!(actual.witness.complexity_claim, "O(|V| + |E|)");
            }
            graph.remove_node("3").unwrap();
            let actual = closeness_centrality_generic_arm(&graph, BitparArm::Auto, true);
            let expected = closeness_centrality_generic_arm(&graph, BitparArm::PerSource, true);
            assert_eq!(actual.scores, expected.scores);
        }
    }

    #[test]
    fn cyclic_component_declines_even_beside_a_tree() {
        let mut graph = Graph::strict();
        for (u, v) in [("x", "y"), ("a", "b"), ("b", "c"), ("c", "a")] {
            graph.add_edge(u, v).unwrap();
        }
        assert!(distance_sums(&graph).is_none());
    }

    #[test]
    fn path_sums_and_isolates() {
        let mut graph = Graph::strict();
        for i in 0..257 {
            let _ = graph.add_node(i.to_string());
            if i > 0 {
                graph.add_edge((i - 1).to_string(), i.to_string()).unwrap();
            }
        }
        let _ = graph.add_node("isolated");
        let result = distance_sums(&graph).unwrap();
        for i in 0..257 {
            assert_eq!(result.sums[i], i * (i + 1) / 2 + (256 - i) * (257 - i) / 2);
            assert_eq!(result.reached[i], 257);
        }
        assert_eq!(result.sums[257], 0);
        assert_eq!(result.reached[257], 1);
        assert_eq!(result.edges_scanned, 512);
    }
}
