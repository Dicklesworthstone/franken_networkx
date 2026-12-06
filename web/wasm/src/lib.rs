//! The franken-networkx.com figures' bridge to FrankenNetworkX's own Rust crates, compiled to `wasm32-wasip1`.
//!
//! Nothing here re-implements an algorithm. Each request builds an `fnx_classes::Graph` the way a caller would
//! (nodes first, then edges in the given order), calls the `fnx-algorithms`, `fnx-generators` or `fnx-readwrite`
//! function, and hands the crate's answer back. Reference algorithms run inside `fnx_cgse::collect_witnesses`, so
//! their complexity witnesses (policy, operation count, Blake3 decision-path hash) come back with the answer.
//!
//! **Why wasip1.** Every graph mutation writes a timestamped decision record (`fnx_runtime::unix_time_ms`), and
//! `SystemTime::now()` panics on `wasm32-unknown-unknown`. On `wasm32-wasip1` std reads the clock through
//! `clock_time_get`, which the page supplies in a few lines of JavaScript. No library crate is patched.
//!
//! **Calling convention.** No wasm-bindgen. Requests and answers are UTF-8 JSON in module-owned buffers:
//! 1. `fnx_in(len)` sizes the input buffer and returns its address; JS writes the request there.
//! 2. `fnx_call()` consumes it and returns 0, or -1 when the request was refused.
//! 3. `fnx_out_ptr()` / `fnx_out_len()` locate the answer (on -1, `{"error": "..."}`). JS copies it out at once,
//!    since a later call may grow memory and detach every view.

#![deny(unsafe_code)]

use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Instant;

use fnx_algorithms as alg;
use fnx_cgse::ComplexityWitness;
use fnx_classes::digraph::DiGraph;
use fnx_classes::{AttrMap, Graph};
use fnx_generators::{GraphGenerator, PythonRandom};
use fnx_readwrite::EdgeListEngine;
use fnx_runtime::{CgseValue, CompatibilityMode, DecisionAction, DecisionRecord};
use serde_json::{Value, json};

static IN: Mutex<Vec<u8>> = Mutex::new(Vec::new());
static OUT: Mutex<Vec<u8>> = Mutex::new(Vec::new());

/// The buffers are only touched from one thread; a poisoned lock (impossible with `panic = "abort"`) is used as is.
fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(PoisonError::into_inner)
}

fn input_buffer(len: usize) -> usize {
    let mut buf = lock(&IN);
    buf.clear();
    buf.resize(len, 0);
    buf.as_mut_ptr() as usize
}

fn call_buffered() -> i32 {
    let input = std::mem::take(&mut *lock(&IN));
    let (status, answer) = match std::str::from_utf8(&input)
        .map_err(|e| e.to_string())
        .and_then(call)
    {
        Ok(value) => (0, value),
        Err(message) => (-1, json!({ "error": message })),
    };
    *lock(&OUT) = serde_json::to_vec(&answer)
        .unwrap_or_else(|_| br#"{"error":"the answer did not serialize"}"#.to_vec());
    status
}

/// One request: `{"op": "version" | "run" | "generate" | "parse", ...}`.
pub fn call(input: &str) -> Result<Value, String> {
    let req: Value = serde_json::from_str(input).map_err(|e| format!("bad request: {e}"))?;
    match req["op"].as_str() {
        Some("version") => Ok(json!({
            "engine": "fnx-web-wasm",
            "fnx": option_env!("FNX_VERSION").unwrap_or("unknown"),
            "commit": option_env!("FNX_COMMIT").unwrap_or("unknown"),
            "crates": ["fnx-classes", "fnx-algorithms", "fnx-cgse", "fnx-generators", "fnx-readwrite", "fnx-runtime"],
        })),
        Some("run") => run(&req),
        Some("generate") => generate(&req),
        Some("parse") => parse(&req),
        other => Err(format!("unknown op {other:?}")),
    }
}

/* ---------- Graphs in ---------- */

fn str_at<'a>(v: &'a Value, what: &str) -> Result<&'a str, String> {
    v.as_str().ok_or_else(|| format!("{what} must be a string"))
}

/// Nodes in the order given, then edges in the order given: `[u, v]` or `[u, v, weight]`.
fn graph_from(v: &Value) -> Result<Graph, String> {
    let mut g = Graph::strict();
    for n in v["nodes"].as_array().map(Vec::as_slice).unwrap_or_default() {
        g.add_node(str_at(n, "a node")?);
    }
    for e in v["edges"]
        .as_array()
        .ok_or("graph.edges must be an array")?
    {
        let (u, w) = (str_at(&e[0], "an edge end")?, str_at(&e[1], "an edge end")?);
        match e.get(2).and_then(Value::as_f64) {
            Some(weight) => {
                let mut attrs = AttrMap::new();
                attrs.insert("weight".to_owned(), CgseValue::Float(weight));
                g.add_edge_with_attrs(u, w, attrs)
            }
            None => g.add_edge(u, w),
        }
        .map_err(|err| format!("{err:?}"))?;
    }
    Ok(g)
}

fn digraph_from(v: &Value) -> Result<DiGraph, String> {
    let mut g = DiGraph::strict();
    for n in v["nodes"].as_array().map(Vec::as_slice).unwrap_or_default() {
        g.add_node(str_at(n, "a node")?);
    }
    for e in v["edges"]
        .as_array()
        .ok_or("graph.edges must be an array")?
    {
        g.add_edge(str_at(&e[0], "an edge end")?, str_at(&e[1], "an edge end")?)
            .map_err(|err| format!("{err:?}"))?;
    }
    Ok(g)
}

fn has(g: &Graph, node: &str) -> Result<(), String> {
    if g.has_node(node) {
        Ok(())
    } else {
        Err(format!("node {node} is not in the graph"))
    }
}

/* ---------- Answers out ---------- */

fn witness_json(w: &ComplexityWitness) -> Value {
    let check = fnx_cgse::verify_complexity_bound(w);
    json!({
        "n": w.n,
        "m": w.m,
        "term": w.dominant_term,
        "observed": w.observed_count,
        "policy": w.policy.id(),
        "seed": w.seed,
        "hash": hex::encode(w.decision_path_blake3),
        "bound": fnx_cgse::analytic_upper_bound(&w.dominant_term, w.n, w.m),
        "admitted": check.as_ref().map(|c| c.upper_bound),
        "within": check.map(|c| c.within_bounds),
    })
}

fn finite(x: f64) -> Value {
    if x.is_finite() { json!(x) } else { Value::Null }
}

fn scores(list: &[alg::CentralityScore]) -> Value {
    Value::Array(
        list.iter()
            .map(|s| json!([s.node, finite(s.score)]))
            .collect(),
    )
}

fn mode_name(mode: CompatibilityMode) -> &'static str {
    match mode {
        CompatibilityMode::Strict => "strict",
        CompatibilityMode::Hardened => "hardened",
    }
}

fn record_json(r: &DecisionRecord) -> Value {
    json!({
        "operation": r.operation,
        "mode": mode_name(r.mode),
        "action": match r.action {
            DecisionAction::Allow => "allow",
            DecisionAction::FullValidate => "full_validate",
            DecisionAction::FailClosed => "fail_closed",
        },
        "p": finite(r.incompatibility_probability),
        "rationale": r.rationale,
        "evidence": r.evidence.iter().map(|t| json!([t.signal, t.observed_value, finite(t.log_likelihood_ratio)])).collect::<Vec<_>>(),
    })
}

/* ---------- run ---------- */

/// `{"op":"run","algo":..., "graph":{...}, "args":{...}}` → `{"result", "witnesses", "build_us", "algo_us"}`.
fn run(req: &Value) -> Result<Value, String> {
    let algo = str_at(&req["algo"], "algo")?;
    let args = &req["args"];
    let started = Instant::now();
    if algo == "topological_sort" {
        let g = digraph_from(&req["graph"])?;
        let built = started.elapsed();
        let ((order, us), witnesses) = fnx_cgse::collect_witnesses(|| {
            let t = Instant::now();
            let order = alg::topological_sort(&g).map(|r| r.order);
            (order, t.elapsed())
        });
        return Ok(json!({
            "result": { "order": order },
            "witnesses": witnesses.iter().map(witness_json).collect::<Vec<_>>(),
            "build_us": built.as_micros() as u64,
            "algo_us": us.as_micros() as u64,
            "n": g.node_count(),
            "m": g.edge_count(),
        }));
    }
    let g = graph_from(&req["graph"])?;
    let built = started.elapsed();
    let ((result, us), witnesses) = fnx_cgse::collect_witnesses(|| {
        let t = Instant::now();
        let result = algorithm(&g, algo, args);
        (result, t.elapsed())
    });
    Ok(json!({
        "result": result?,
        "witnesses": witnesses.iter().map(witness_json).collect::<Vec<_>>(),
        "build_us": built.as_micros() as u64,
        "algo_us": us.as_micros() as u64,
        "n": g.node_count(),
        "m": g.edge_count(),
    }))
}

fn algorithm(g: &Graph, algo: &str, args: &Value) -> Result<Value, String> {
    let source = || -> Result<&str, String> {
        let s = str_at(&args["source"], "args.source")?;
        has(g, s)?;
        Ok(s)
    };
    let target = || -> Result<&str, String> {
        let t = str_at(&args["target"], "args.target")?;
        has(g, t)?;
        Ok(t)
    };
    Ok(match algo {
        "shortest_path" => {
            let (s, t) = (source()?, target()?);
            let weighted = args["weighted"].as_bool().unwrap_or(true);
            let r = if weighted {
                alg::shortest_path_weighted(g, s, t, "weight")
            } else {
                alg::shortest_path_unweighted(g, s, t)
            };
            json!({ "path": r.path })
        }
        "dijkstra" => {
            // Every node in the order Dijkstra settles it (networkx's heap-pop order), with its distance and the
            // node it was reached from.
            let (order, paths) = alg::single_source_dijkstra_full(g, source()?, "weight");
            let pred: std::collections::HashMap<&str, &str> = paths
                .iter()
                .filter(|(_, p)| p.len() > 1)
                .map(|(n, p)| (n.as_str(), p[p.len() - 2].as_str()))
                .collect();
            json!({ "order": order.iter().map(|(n, d)| json!([n, finite(*d), pred.get(n.as_str())])).collect::<Vec<_>>() })
        }
        "settle" => {
            // networkx's `single_source_dijkstra(G, source, target, weight="weight")`: every node in the order
            // Dijkstra settles it, with its distance and the node it was reached from, stopping once the target
            // settles (or when the source's piece runs out). Nodes are given by position in the order they were
            // added, -1 for none; the search touches only what it reaches.
            let s = source()?;
            let t = match args["target"].as_str() {
                Some(t) => {
                    has(g, t)?;
                    g.get_node_index(t)
                }
                None => None,
            };
            let start = g.get_node_index(s).ok_or("the source has no index")?;
            let settled = alg::multi_source_dijkstra_indexed(g, &[start], t, "weight", None);
            json!({
                "nodes": settled.iter().map(|e| e.0).collect::<Vec<_>>(),
                "dist": settled.iter().map(|e| finite(e.1)).collect::<Vec<_>>(),
                "pred": settled.iter().map(|e| if e.3 == u32::MAX { -1 } else { i64::from(e.3) }).collect::<Vec<_>>(),
            })
        }
        "bfs_layers" => json!({ "layers": alg::bfs_layers(g, source()?) }),
        "bfs_edges" => json!({ "edges": alg::bfs_edges(g, source()?, None) }),
        "components" => json!({ "components": alg::connected_components(g).components }),
        "pagerank" => {
            let r = alg::pagerank(g);
            json!({ "scores": scores(&r.scores), "converged": r.converged })
        }
        "betweenness" => match args["sources"].as_array() {
            // With `sources`: weighted Brandes (each edge's "weight") from those sources only, toward every node,
            // unnormalised (halved, as networkx halves an undirected sum). It is one share of the sum, so a page can
            // run the sources in slices and show progress; the shares over every source add up to
            // `betweenness_centrality(G, normalized=False, weight="weight")`. Values come back in node order.
            Some(list) => {
                let sources = list
                    .iter()
                    .map(|s| {
                        let s = str_at(s, "a source")?;
                        has(g, s)?;
                        Ok(s)
                    })
                    .collect::<Result<Vec<_>, String>>()?;
                let targets = g.nodes_ordered();
                let r = alg::betweenness_centrality_subset_weighted(g, &sources, &targets, Some("weight"), false);
                json!({ "values": r.scores.iter().map(|s| finite(s.score)).collect::<Vec<_>>() })
            }
            None => json!({ "scores": scores(&alg::betweenness_centrality(g).scores) }),
        },
        "closeness" => json!({ "scores": scores(&alg::closeness_centrality(g).scores) }),
        "clustering" => {
            let r = alg::clustering_coefficient(g);
            json!({ "scores": scores(&r.scores), "average": finite(r.average_clustering), "transitivity": finite(r.transitivity) })
        }
        "triangles" => json!({
            "counts": alg::triangles(g).triangles.iter().map(|t| json!([t.node, t.count])).collect::<Vec<_>>()
        }),
        "core_number" => json!({
            "cores": alg::core_number(g).core_numbers.iter().map(|c| json!([c.node, c.core])).collect::<Vec<_>>()
        }),
        "label_propagation" => json!({ "communities": alg::label_propagation_communities(g) }),
        "greedy_modularity" => {
            json!({ "communities": alg::greedy_modularity_communities(g, 1.0, "weight") })
        }
        "louvain" => {
            let seed = args["seed"].as_u64();
            let c = alg::louvain_communities(
                g,
                1.0,
                "weight",
                1e-7,
                None,
                seed,
                alg::PythonSum::CompensatedFloats,
            );
            json!({ "communities": c })
        }
        "mst" => {
            let r = alg::minimum_spanning_tree(g, "weight");
            json!({
                "edges": r.edges.iter().map(|e| json!([e.left, e.right, finite(e.weight)])).collect::<Vec<_>>(),
                "total": finite(r.total_weight),
            })
        }
        "articulation_points" => json!({ "nodes": alg::articulation_points(g).nodes }),
        "bridges" => json!({ "edges": alg::bridges(g).edges }),
        "max_weight_matching" => {
            let r = alg::max_weight_matching(g, false, "weight");
            json!({ "pairs": r.matching, "total": finite(r.total_weight) })
        }
        other => return Err(format!("unknown algorithm {other}")),
    })
}

/* ---------- generate ---------- */

/// NetworkX's seeded generators: `PythonRandom` replays CPython's `random.Random(seed)`, so a seed gives the edges
/// networkx draws for it.
fn generate(req: &Value) -> Result<Value, String> {
    let n = req["n"].as_u64().ok_or("n must be a whole number")? as usize;
    if n > 20_000 {
        return Err("n is capped at 20,000 on this page".into());
    }
    let seed = req["seed"].as_u64().unwrap_or(0);
    let mut rng = PythonRandom::new(seed);
    let mut generator = GraphGenerator::strict();
    let report = match req["kind"].as_str() {
        Some("barabasi_albert") => {
            generator.barabasi_albert_graph(n, req["m"].as_u64().unwrap_or(2) as usize, &mut rng)
        }
        Some("watts_strogatz") => generator.watts_strogatz_graph(
            n,
            req["k"].as_u64().unwrap_or(4) as usize,
            req["p"].as_f64().unwrap_or(0.1),
            &mut rng,
        ),
        Some("gnp") => generator.gnp_random_graph(n, req["p"].as_f64().unwrap_or(0.05), &mut rng),
        other => return Err(format!("unknown generator {other:?}")),
    }
    .map_err(|e| e.to_string())?;
    let g = report.graph;
    Ok(json!({
        "nodes": g.nodes_ordered(),
        "edges": g.edges_ordered().iter().map(|e| json!([e.left, e.right])).collect::<Vec<_>>(),
        "warnings": report.warnings,
    }))
}

/* ---------- parse ---------- */

/// `{"op":"parse","format":"edgelist"|"graphml"|"gml"|"json","mode":"strict"|"hardened","text":...}`.
fn parse(req: &Value) -> Result<Value, String> {
    let mode = match req["mode"].as_str() {
        Some("hardened") => CompatibilityMode::Hardened,
        _ => CompatibilityMode::Strict,
    };
    let text = str_at(&req["text"], "text")?;
    if text.len() > 200_000 {
        return Err("the text is capped at 200 kB on this page".into());
    }
    let mut engine = EdgeListEngine::new(mode);
    let outcome = match req["format"].as_str() {
        Some("edgelist") => engine.read_edgelist(text),
        Some("graphml") => engine.read_graphml(text),
        Some("gml") => engine.read_gml(text),
        Some("json") => engine.read_json_graph(text),
        other => return Err(format!("unknown format {other:?}")),
    };
    let ledger = engine.evidence_ledger();
    let decisions: Vec<Value> = ledger
        .records()
        .iter()
        .rev()
        .take(40)
        .rev()
        .map(record_json)
        .collect();
    Ok(match outcome {
        Ok(report) => {
            let g = report.graph;
            json!({
                "ok": true,
                "mode": mode_name(mode),
                "nodes": g.nodes_ordered(),
                "edges": g.edges_ordered().iter().map(|e| json!([e.left, e.right, serde_json::to_value(&e.attrs).unwrap_or(Value::Null)])).collect::<Vec<_>>(),
                "warnings": report.warnings,
                "decisions": decisions,
                "recorded": ledger.total_recorded(),
            })
        }
        Err(err) => json!({
            "ok": false,
            "mode": mode_name(mode),
            "error": err.to_string(),
            "decisions": decisions,
            "recorded": ledger.total_recorded(),
        }),
    })
}

/// The thin, named entry points. Rust counts `#[unsafe(no_mangle)]` as unsafe code; there is no `unsafe` block here.
#[allow(unsafe_code)]
mod exports {
    #[unsafe(no_mangle)]
    pub extern "C" fn fnx_in(len: u32) -> u32 {
        super::input_buffer(len as usize) as u32
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn fnx_call() -> i32 {
        super::call_buffered()
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn fnx_out_ptr() -> u32 {
        super::lock(&super::OUT).as_ptr() as usize as u32
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn fnx_out_len() -> u32 {
        super::lock(&super::OUT).len() as u32
    }
}
