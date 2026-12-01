//! Directed, capacitated minimum-cost transshipment, including circulations.

use crate::network_simplex_int::{self, NetworkSimplexStatus};
use crate::{CgseValue, DiGraph, MinCostFlowResult};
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

/// Integral inputs in the i64 domain are optimized exactly. The returned
/// objective and per-edge flows are rounded to f64 at the output boundary.
/// Other numeric domains use the f64 solver. A positive demand consumes flow;
/// absent demands and costs are zero, and absent capacities are unbounded.
pub fn try_min_cost_flow(
    graph: &DiGraph,
    demand: &str,
    capacity: &str,
    weight: &str,
) -> Result<MinCostFlowResult, MinCostFlowError> {
    let nodes = graph.nodes_ordered();
    if let Some(exact) = solve_integral(graph, &nodes, demand, capacity, weight) {
        return exact;
    }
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

    solve_fractional(&demands, &mut edges)?;
    let base_cost = edges
        .iter()
        .filter(|edge| edge.flow > 0.0)
        .map(|edge| edge.flow * edge.cost)
        .sum::<f64>();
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

#[derive(Clone, Copy)]
enum GraphNumber {
    Integer(i64),
    Other(f64),
}

impl GraphNumber {
    fn read(raw: Option<&CgseValue>, default: Self) -> Self {
        let Some(value) = raw else {
            return default;
        };
        match value {
            CgseValue::Int(i) => return Self::Integer(*i),
            CgseValue::String(s) => {
                if let Ok(i) = s.parse::<i64>() {
                    return Self::Integer(i);
                }
            }
            _ => {}
        }
        let Some(x) = value.as_f64() else {
            return default;
        };
        if x >= i64::MIN as f64 && x < i64::MAX as f64 && x.fract() == 0.0 {
            Self::Integer(x as i64)
        } else {
            Self::Other(x)
        }
    }
    fn integer(self) -> Option<i64> {
        match self {
            Self::Integer(i) => Some(i),
            Self::Other(_) => None,
        }
    }
}

/// Inspect the authoritative attribute variants before any conversion to f64.
/// An exact problem never falls back to optimizing rounded weights on overflow.
fn solve_integral(
    graph: &DiGraph,
    nodes: &[&str],
    demand: &str,
    capacity: &str,
    weight: &str,
) -> Option<Result<MinCostFlowResult, MinCostFlowError>> {
    let demands: Vec<_> = nodes
        .iter()
        .map(|n| {
            GraphNumber::read(
                graph.node_attrs(n).and_then(|attrs| attrs.get(demand)),
                GraphNumber::Integer(0),
            )
            .integer()
        })
        .collect::<Option<_>>()?;
    let mut sources = Vec::new();
    let mut targets = Vec::new();
    let mut caps = Vec::new();
    let mut costs = Vec::new();
    let mut loops = Vec::new();
    for (u, v, attrs) in graph.edges_ordered_indices_borrowed() {
        let cap = match GraphNumber::read(attrs.get(capacity), GraphNumber::Other(f64::INFINITY)) {
            GraphNumber::Integer(c) => Some(c),
            GraphNumber::Other(x) if x == f64::INFINITY => None,
            _ => return None,
        };
        let cost = GraphNumber::read(attrs.get(weight), GraphNumber::Integer(0)).integer()?;
        if cap.is_some_and(|c| c < 0) {
            return Some(Err(MinCostFlowError::Infeasible));
        }
        if cap == Some(0) {
            continue;
        }
        if u == v {
            if cost < 0 {
                loops.push((u, cap, cost));
            }
        } else {
            sources.push(u);
            targets.push(v);
            caps.push(cap);
            costs.push(cost);
        }
    }
    let flows = match network_simplex_int::graph_flows(&demands, &sources, &targets, &caps, &costs)
    {
        Ok(flows) => flows,
        Err(NetworkSimplexStatus::Infeasible) => return Some(Err(MinCostFlowError::Infeasible)),
        Err(NetworkSimplexStatus::Unbounded) => return Some(Err(MinCostFlowError::Unbounded)),
        Err(_) => return Some(Err(MinCostFlowError::InvalidNumericInput)),
    };
    let mut result = MinCostFlowResult {
        flow: Default::default(),
        cost: 0.0,
    };
    let mut total = IntegerObjective::default();
    for (i, f) in flows.into_iter().enumerate().filter(|&(_, f)| f > 0) {
        total.add(f, costs[i]);
        result.flow.insert(
            (nodes[sources[i]].to_owned(), nodes[targets[i]].to_owned()),
            f as f64,
        );
    }
    for (u, cap, cost) in loops {
        let Some(f) = cap else {
            return Some(Err(MinCostFlowError::Unbounded));
        };
        total.add(i128::from(f), cost);
        result
            .flow
            .insert((nodes[u].to_owned(), nodes[u].to_owned()), f as f64);
    }
    result.cost = total.to_f64();
    Some(Ok(result))
}

/// Signed base-2^32 accumulator. With at most usize::MAX (64-bit) terms,
/// nonnegative i128 flows and i64 prices, the absolute sum is below 2^254.
/// The limbs avoid overflow or premature rounding of canceling edge costs.
#[derive(Default)]
struct IntegerObjective([u32; 8]);

impl IntegerObjective {
    fn add(&mut self, mut flow: i128, cost: i64) {
        let mut carry = 0i128;
        for limb in &mut self.0 {
            let value =
                i128::from(*limb) + (flow & i128::from(u32::MAX)) * i128::from(cost) + carry;
            *limb = value as u32;
            carry = value >> 32;
            flow >>= 32;
            if flow == 0 && carry == 0 {
                break;
            }
        }
    }

    fn to_f64(&self) -> f64 {
        let mut limbs = self.0;
        let negative = limbs[7] >> 31 != 0;
        if negative {
            let mut carry = true;
            for limb in &mut limbs {
                (*limb, carry) = (!*limb).overflowing_add(u32::from(carry));
            }
        }
        let Some(top) = limbs.iter().rposition(|&v| v != 0) else {
            return 0.0;
        };
        let bits = 32 * top + (u32::BITS - limbs[top].leading_zeros()) as usize;
        let bit = |i: usize| (limbs[i / 32] >> (i % 32)) & 1;
        let shift = bits.saturating_sub(f64::MANTISSA_DIGITS as usize);
        let mut leading = (shift..bits)
            .rev()
            .fold(0u64, |v, i| 2 * v + u64::from(bit(i)));
        // Round the magnitude once, to nearest with ties to even.
        if shift != 0
            && bit(shift - 1) != 0
            && (leading % 2 == 1 || (0..shift - 1).any(|i| bit(i) != 0))
        {
            leading += 1;
        }
        let magnitude = leading as f64 * 2f64.powi(shift as i32);
        if negative { -magnitude } else { magnitude }
    }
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

    fn int_attrs<const N: usize>(items: [(&str, i64); N]) -> AttrMap {
        items
            .into_iter()
            .map(|(name, value)| (name.to_owned(), value.into()))
            .collect()
    }

    #[test]
    fn adjacent_wide_integer_costs_select_the_true_optimum() {
        let base = 1i64 << 53;
        for expensive in ["a", "b"] {
            let mut g = DiGraph::strict();
            g.add_node_with_attrs("s", int_attrs([("d", -1)]));
            g.add_node_with_attrs("t", int_attrs([("d", 1)]));
            for via in ["a", "b"] {
                g.add_edge_with_attrs(
                    "s",
                    via,
                    int_attrs([("w", base + i64::from(expensive == via))]),
                )
                .unwrap();
                g.add_edge_with_attrs(via, "t", int_attrs([])).unwrap();
            }
            let r = try_min_cost_flow(&g, "d", "c", "w").unwrap();
            assert_eq!(r.cost, base as f64);
            assert_eq!(r.flow.len(), 2);
            assert!(!r.flow.contains_key(&("s".into(), expensive.into())));
        }
    }

    #[test]
    fn capacity_and_balance_remain_exact_through_feasibility() {
        let base = 1i64 << 53;
        let mut g = DiGraph::strict();
        g.add_node_with_attrs("s", int_attrs([("d", -base - 1)]));
        g.add_node_with_attrs("t", int_attrs([("d", base)]));
        g.add_edge_with_attrs("s", "t", int_attrs([("c", base)]))
            .unwrap();
        assert_eq!(
            try_min_cost_flow(&g, "d", "c", "w").unwrap_err(),
            MinCostFlowError::Infeasible
        );
        g.add_node_with_attrs("t", int_attrs([("d", base + 1)]));
        assert_eq!(
            try_min_cost_flow(&g, "d", "c", "w").unwrap_err(),
            MinCostFlowError::Infeasible
        );
        g.add_edge_with_attrs("s", "t", int_attrs([("c", base + 1)]))
            .unwrap();
        let r = try_min_cost_flow(&g, "d", "c", "w").unwrap();
        assert_eq!(r.flow[&("s".into(), "t".into())], (base + 1) as f64);
    }

    #[test]
    fn finite_maximum_capacity_and_wide_integer_objectives() {
        // Each cycle is bounded even though its capacity equals the sentinel
        // used by the separate public array solver. Their total exceeds i128.
        let mut g = DiGraph::strict();
        for i in 0..4 {
            let u = format!("u{i}");
            let v = format!("v{i}");
            g.add_edge_with_attrs(
                u.as_str(),
                v.as_str(),
                int_attrs([("c", i64::MAX), ("w", i64::MIN)]),
            )
            .unwrap();
            g.add_edge_with_attrs(v.as_str(), u.as_str(), int_attrs([]))
                .unwrap();
        }
        let r = try_min_cost_flow(&g, "d", "c", "w").unwrap();
        assert_eq!(r.cost, -2f64.powi(128));
        assert_eq!(r.flow.len(), 8);
        assert!(r.flow.values().all(|&f| f == i64::MAX as f64));
        g.add_edge_with_attrs("u", "v", int_attrs([("w", -1)]))
            .unwrap();
        g.add_edge_with_attrs("v", "u", int_attrs([])).unwrap();
        assert_eq!(
            try_min_cost_flow(&g, "d", "c", "w").unwrap_err(),
            MinCostFlowError::Unbounded
        );
    }

    #[test]
    fn infinite_arc_can_carry_more_than_i64_max() {
        let mut g = DiGraph::strict();
        g.add_node_with_attrs("s", int_attrs([("d", i64::MIN)]));
        g.add_node_with_attrs("a", int_attrs([("d", i64::MAX)]));
        g.add_node_with_attrs("b", int_attrs([("d", 1)]));
        for (u, v) in [("s", "via"), ("via", "a"), ("via", "b")] {
            g.add_edge_with_attrs(u, v, int_attrs([("w", 1)])).unwrap();
        }
        let r = try_min_cost_flow(&g, "d", "c", "w").unwrap();
        assert_eq!(r.flow[&("s".into(), "via".into())], 2f64.powi(63));
        assert_eq!(r.cost, 2f64.powi(64));
        g.add_edge_with_attrs("s", "via", int_attrs([("c", i64::MAX)]))
            .unwrap();
        assert_eq!(
            try_min_cost_flow(&g, "d", "c", "w").unwrap_err(),
            MinCostFlowError::Infeasible
        );
    }

    #[test]
    fn integer_objective_rounds_only_after_cancellation() {
        for sign in [-1, 1] {
            let mut value = IntegerObjective::default();
            value.add(1i128 << 120, sign * (1i64 << 60));
            value.add(1i128 << 100, sign * (1i64 << 27));
            assert_eq!(value.to_f64(), sign as f64 * 2f64.powi(180));
            value.add(1, sign);
            assert_eq!(value.to_f64(), sign as f64 * 2f64.powi(180).next_up());
            value.add(1i128 << 120, -sign * (1i64 << 60));
            value.add(1i128 << 100, -sign * (1i64 << 27));
            assert_eq!(value.to_f64(), sign as f64);
        }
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
