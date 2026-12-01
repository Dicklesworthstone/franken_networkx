//! Directed, capacitated minimum-cost transshipment, including circulations.

use crate::network_simplex_int::{self, CAP_INF, NetworkSimplexStatus};
use crate::{DiGraph, MinCostFlowResult};
use std::collections::VecDeque;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MinCostFlowError {
    Infeasible,
    Unbounded,
    InvalidNumericInput,
}

/// Preserve the original optional-result API for callers interested only in an optimum.
pub fn min_cost_flow(
    graph: &DiGraph,
    demand: &str,
    capacity: &str,
    weight: &str,
) -> Option<MinCostFlowResult> {
    try_min_cost_flow(graph, demand, capacity, weight).ok()
}

/// Solve in the graph's f64 numeric domain. Missing demands and costs are zero;
/// a missing capacity is unbounded. A positive demand consumes incoming flow.
pub fn try_min_cost_flow(
    graph: &DiGraph,
    demand: &str,
    capacity: &str,
    weight: &str,
) -> Result<MinCostFlowResult, MinCostFlowError> {
    let nodes = graph.nodes_ordered();
    let demands: Vec<_> = nodes
        .iter()
        .map(|node| {
            graph
                .node_attrs(node)
                .and_then(|attrs| attrs.get(demand))
                .and_then(|value| value.as_f64())
                .unwrap_or(0.0)
        })
        .collect();
    if demands.iter().any(|x| !x.is_finite()) {
        return Err(MinCostFlowError::InvalidNumericInput);
    }
    let mut edges = Vec::new();
    let mut loops = Vec::new();
    for (u, v, attrs) in graph.edges_ordered_indices_borrowed() {
        let cap = attrs
            .get(capacity)
            .and_then(|x| x.as_f64())
            .unwrap_or(f64::INFINITY);
        let cost = attrs.get(weight).and_then(|x| x.as_f64()).unwrap_or(0.0);
        if cap.is_nan() || !cost.is_finite() {
            return Err(MinCostFlowError::InvalidNumericInput);
        }
        if cap < 0.0 {
            return Err(MinCostFlowError::Infeasible);
        }
        if cap == 0.0 {
            continue;
        }
        let edge = Edge {
            u,
            v,
            cap,
            cost,
            flow: 0.0,
        };
        if u != v {
            edges.push(edge);
        } else if cost < 0.0 {
            loops.push(Edge { flow: cap, ..edge });
        }
    }

    let base_cost = match solve_integral(&demands, &mut edges) {
        Some(status) => status?,
        None => {
            solve_fractional(&demands, &mut edges)?;
            edges
                .iter()
                .filter(|edge| edge.flow > 0.0)
                .map(|edge| edge.flow * edge.cost)
                .sum()
        }
    };
    // Report an infeasible demand before checking isolated unbounded self-loops.
    if loops.iter().any(|edge| edge.cap.is_infinite()) {
        return Err(MinCostFlowError::Unbounded);
    }
    let mut result = MinCostFlowResult {
        flow: Default::default(),
        cost: loops
            .iter()
            .fold(base_cost, |sum, edge| sum + edge.cost * edge.flow),
    };
    for edge in edges
        .into_iter()
        .chain(loops)
        .filter(|edge| edge.flow > 0.0)
    {
        result.flow.insert(
            (nodes[edge.u].to_owned(), nodes[edge.v].to_owned()),
            edge.flow,
        );
    }
    if !result.cost.is_finite() {
        return Err(MinCostFlowError::InvalidNumericInput);
    }
    Ok(result)
}

struct Edge {
    u: usize,
    v: usize,
    cap: f64,
    cost: f64,
    flow: f64,
}

/// The common integer problem uses the same exact simplex as the array API.
/// A wide cost or a noninteger input can still have a solution in the f64 API.
fn solve_integral(demands: &[f64], edges: &mut [Edge]) -> Option<Result<f64, MinCostFlowError>> {
    fn integer(x: f64) -> Option<i64> {
        (x >= i64::MIN as f64 && x < i64::MAX as f64 && x.fract() == 0.0).then_some(x as i64)
    }
    let d: Vec<_> = demands.iter().map(|&x| integer(x)).collect::<Option<_>>()?;
    let mut u = Vec::with_capacity(edges.len());
    let mut v = Vec::with_capacity(edges.len());
    let mut c = Vec::with_capacity(edges.len());
    let mut w = Vec::with_capacity(edges.len());
    for edge in edges.iter() {
        c.push(if edge.cap.is_infinite() {
            CAP_INF
        } else {
            integer(edge.cap)?
        });
        w.push(integer(edge.cost)?);
        u.push(edge.u);
        v.push(edge.v);
    }
    let sol = network_simplex_int::network_simplex_int(&d, &u, &v, &c, &w);
    Some(match sol.status {
        NetworkSimplexStatus::Optimal => {
            for (edge, flow) in edges.iter_mut().zip(sol.flows) {
                edge.flow = flow as f64;
            }
            Ok(sol.cost as f64)
        }
        NetworkSimplexStatus::Infeasible => Err(MinCostFlowError::Infeasible),
        NetworkSimplexStatus::Unbounded => Err(MinCostFlowError::Unbounded),
        NetworkSimplexStatus::Overflow => return None,
        NetworkSimplexStatus::InvalidInput => Err(MinCostFlowError::InvalidNumericInput),
    })
}

/// Residual arcs reference the original edge. Its reverse cancels only that
/// edge's flow, independently of any original edge in the opposite direction.
#[derive(Clone, Copy)]
struct Arc {
    edge: usize,
    forward: bool,
}

impl Arc {
    fn tail(self, edges: &[Edge]) -> usize {
        let e = &edges[self.edge];
        if self.forward { e.u } else { e.v }
    }
    fn head(self, edges: &[Edge]) -> usize {
        let e = &edges[self.edge];
        if self.forward { e.v } else { e.u }
    }
    fn residual(self, edges: &[Edge]) -> f64 {
        let e = &edges[self.edge];
        if self.forward { e.cap - e.flow } else { e.flow }
    }
    fn cost(self, edges: &[Edge]) -> f64 {
        if self.forward {
            edges[self.edge].cost
        } else {
            -edges[self.edge].cost
        }
    }
    fn push(self, edges: &mut [Edge], amount: f64) -> Result<(), MinCostFlowError> {
        let saturated = amount == self.residual(edges);
        let e = &mut edges[self.edge];
        let updated = match (self.forward, saturated) {
            (true, true) => e.cap,
            (false, true) => 0.0,
            (true, false) => e.flow + amount,
            (false, false) => e.flow - amount,
        };
        if !updated.is_finite() || updated == e.flow {
            // Losing an augmentation on one arc breaks flow conservation.
            return Err(MinCostFlowError::InvalidNumericInput);
        }
        e.flow = updated;
        Ok(())
    }
}

fn solve_fractional(demands: &[f64], edges: &mut [Edge]) -> Result<(), MinCostFlowError> {
    let n = demands.len();
    let mut rows = vec![Vec::new(); n];
    for (i, e) in edges.iter().enumerate() {
        rows[e.u].push(Arc {
            edge: i,
            forward: true,
        });
        rows[e.v].push(Arc {
            edge: i,
            forward: false,
        });
    }
    let mut balance = demands.to_vec();
    // Feasibility is a multi-source augmenting search over residual capacities.
    // Starting from all supplies lets us satisfy *any* reachable demand.
    loop {
        let mut queue = VecDeque::new();
        let mut visited = vec![false; n];
        for (u, &d) in balance.iter().enumerate() {
            if d < 0.0 {
                visited[u] = true;
                queue.push_back(u);
            }
        }
        if queue.is_empty() {
            if balance.iter().any(|&d| d != 0.0) {
                return Err(MinCostFlowError::Infeasible);
            }
            break;
        }
        let mut pred = vec![None; n];
        let sink = 'search: loop {
            let u = queue.pop_front().ok_or(MinCostFlowError::Infeasible)?;
            for &arc in &rows[u] {
                let v = arc.head(edges);
                if !visited[v] && arc.residual(edges) > 0.0 {
                    visited[v] = true;
                    pred[v] = Some(arc);
                    if balance[v] > 0.0 {
                        break 'search v;
                    }
                    queue.push_back(v);
                }
            }
        };
        let mut u = sink;
        let mut amount = balance[sink];
        while let Some(arc) = pred[u] {
            amount = amount.min(arc.residual(edges));
            u = arc.tail(edges);
        }
        amount = amount.min(-balance[u]);
        let source_left = balance[u] + amount;
        let sink_left = balance[sink] - amount;
        if source_left == balance[u] || sink_left == balance[sink] {
            return Err(MinCostFlowError::InvalidNumericInput);
        }
        balance[u] = source_left;
        balance[sink] = sink_left;
        let mut u = sink;
        while let Some(arc) = pred[u] {
            arc.push(edges, amount)?;
            u = arc.tail(edges);
        }
    }

    // A feasible flow is minimum-cost exactly when its residual contains no
    // negative-cost cycle. Seed all vertices, including disconnected ones.
    loop {
        let mut dist = vec![0.0; n];
        let mut pred = vec![None; n];
        let mut last = None;
        for _ in 0..n {
            last = None;
            for (u, arcs) in rows.iter().enumerate() {
                for &arc in arcs {
                    let v = arc.head(edges);
                    let proposed = dist[u] + arc.cost(edges);
                    if arc.residual(edges) > 0.0 && proposed < dist[v] {
                        if !proposed.is_finite() {
                            return Err(MinCostFlowError::InvalidNumericInput);
                        }
                        dist[v] = proposed;
                        pred[v] = Some(arc);
                        last = Some(v);
                    }
                }
            }
            if last.is_none() {
                break;
            }
        }
        let Some(mut v) = last else {
            return Ok(());
        };
        // n predecessor steps place v on the cycle rather than downstream of it.
        for _ in 0..n {
            v = pred[v]
                .ok_or(MinCostFlowError::InvalidNumericInput)?
                .tail(edges);
        }
        let start = v;
        let mut cycle = Vec::new();
        let mut amount = f64::INFINITY;
        loop {
            let arc = pred[v].ok_or(MinCostFlowError::InvalidNumericInput)?;
            amount = amount.min(arc.residual(edges));
            cycle.push(arc);
            v = arc.tail(edges);
            if v == start {
                break;
            }
        }
        if cycle.iter().map(|&arc| arc.cost(edges)).sum::<f64>() >= 0.0 {
            // A rounded comparison cannot certify an improving cycle.
            return Err(MinCostFlowError::InvalidNumericInput);
        }
        if !amount.is_finite() {
            return Err(MinCostFlowError::Unbounded);
        }
        for arc in cycle {
            arc.push(edges, amount)?;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::AttrMap;

    fn attrs<const N: usize>(pairs: [(&str, f64); N]) -> AttrMap {
        pairs
            .into_iter()
            .map(|(key, val)| (key.to_owned(), val.into()))
            .collect()
    }

    #[test]
    fn feasible_crossed_demands_and_unbounded_circulations() {
        for unit in [1.0, 0.25, 2.0f64.powi(-45)] {
            let mut g = DiGraph::strict();
            for (node, d) in [("A", -unit), ("X", unit), ("B", -unit), ("Y", unit)] {
                g.add_node_with_attrs(node, attrs([("d", d)]));
            }
            // Pairing A with X is infeasible. The other pairing is forced.
            g.add_edge_with_attrs("A", "Y", attrs([("w", 3.0)]))
                .unwrap();
            g.add_edge_with_attrs("B", "X", attrs([("w", 2.0)]))
                .unwrap();
            g.add_edge_with_attrs("X", "X", attrs([("w", -1.0), ("c", unit)]))
                .unwrap();
            let result = try_min_cost_flow(&g, "d", "c", "w").unwrap();
            assert_eq!(result.cost, 4.0 * unit);
            assert_eq!(result.flow.len(), 3);
            assert!(result.flow.values().all(|&value| value == unit));
            g.add_edge_with_attrs("p", "q", attrs([("w", -2.0)]))
                .unwrap();
            g.add_edge_with_attrs("q", "p", attrs([("w", 1.0)]))
                .unwrap();
            assert_eq!(
                try_min_cost_flow(&g, "d", "c", "w").unwrap_err(),
                MinCostFlowError::Unbounded
            );
        }
    }

    #[test]
    fn small_signed_networks_match_exhaustive_feasible_flows() {
        let arcs = [(0, 1), (1, 0), (0, 2), (2, 0), (1, 2), (2, 1)];
        let names = ["x", "y", "z"];
        let mut state = 17u32;
        let mut next = || {
            state = state.wrapping_mul(1664525).wrapping_add(1013904223);
            state
        };
        for _ in 0..120 {
            let caps = arcs.map(|_| (next() % 3) as i32);
            let costs = arcs.map(|_| (next() % 11) as i32 - 5);
            let dx = (next() % 5) as i32 - 2;
            let dy = (next() % 5) as i32 - 2;
            let demands = [dx, dy, -dx - dy];
            let mut expected: Option<i32> = None;
            for mut code in 0..729 {
                let mut balance = [0; 3];
                let mut price = 0;
                let mut feasible = true;
                for (i, &(u, v)) in arcs.iter().enumerate() {
                    let f = code % 3;
                    code /= 3;
                    if f > caps[i] {
                        feasible = false;
                        break;
                    }
                    balance[u] -= f;
                    balance[v] += f;
                    price += f * costs[i];
                }
                if feasible && balance == demands {
                    expected = Some(expected.map_or(price, |p| p.min(price)));
                }
            }
            for (unit, price_scale) in [(1.0, 1.0), (0.25, 0.5)] {
                let mut g = DiGraph::strict();
                for (i, d) in demands.iter().enumerate() {
                    g.add_node_with_attrs(names[i], attrs([("d", f64::from(*d) * unit)]));
                }
                for (i, &(u, v)) in arcs.iter().enumerate() {
                    g.add_edge_with_attrs(
                        names[u],
                        names[v],
                        attrs([
                            ("c", f64::from(caps[i]) * unit),
                            ("w", f64::from(costs[i]) * price_scale),
                        ]),
                    )
                    .unwrap();
                }
                let actual = try_min_cost_flow(&g, "d", "c", "w");
                if let Some(optimal) = expected {
                    let result = actual.unwrap();
                    assert_eq!(result.cost, f64::from(optimal) * unit * price_scale);
                    let mut balance = [0.0; 3];
                    for (i, &(u, v)) in arcs.iter().enumerate() {
                        let flow = result
                            .flow
                            .get(&(names[u].into(), names[v].into()))
                            .copied()
                            .unwrap_or(0.0);
                        assert!((0.0..=f64::from(caps[i]) * unit).contains(&flow));
                        balance[u] -= flow;
                        balance[v] += flow;
                    }
                    assert_eq!(balance, demands.map(|d| f64::from(d) * unit));
                } else {
                    assert_eq!(actual.unwrap_err(), MinCostFlowError::Infeasible);
                }
            }
        }
    }
}
