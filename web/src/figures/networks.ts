/**
 * The Lab: four real networks NetworkX ships, and the reader's own. Each question is answered by FrankenNetworkX's
 * Rust kernels in this tab; for the shipped networks, NetworkX 3.6.1's recorded answer is checked beside it.
 */
import data from "../data/networks.json";
import { engine, type Engine } from "./engine";
import { ask, QUESTIONS, same, type Answer, type Network, type Question } from "./lab";
import { $, clamp, dur, fit, frame, reduced, rng, seg } from "./lib";

const NETS = data.networks as unknown as Network[];
const PALETTE = ["#b5ec5c", "#5cc8ff", "#ff8f57", "#ab9dff", "#f2c94c", "#4fe3c1", "#ff7a8a", "#e7a8ff", "#9fe8ff", "#ffd29e"];
const LIME = "#b5ec5c";
const CORAL = "#ff7a8a";

interface Drawn extends Network {
  /** Nodes with no recorded NetworkX answer: the reader's own graph. */
  own?: boolean;
  weightMax: number;
  degree: Map<string, number>;
}

const prepare = (n: Network, own = false): Drawn => {
  const degree = new Map(n.nodes.map((v) => [v, 0]));
  let weightMax = 1;
  for (const e of n.edges) {
    degree.set(e[0], (degree.get(e[0]) ?? 0) + 1);
    degree.set(e[1], (degree.get(e[1]) ?? 0) + 1);
    if (e[2] !== undefined) weightMax = Math.max(weightMax, e[2]);
  }
  return { ...n, own, weightMax, degree };
};

/** A small spring layout for the reader's graph, seeded so the same text always draws the same picture. */
function layout(nodes: string[], edges: Network["edges"]): Record<string, [number, number]> {
  const n = nodes.length;
  const index = new Map(nodes.map((v, i) => [v, i]));
  const draw = rng(n * 7919 + edges.length);
  const x = nodes.map(() => draw());
  const y = nodes.map(() => draw());
  const links = edges.map((e) => [index.get(e[0])!, index.get(e[1])!] as const);
  const k = Math.sqrt(1 / Math.max(1, n));
  const rounds = n > 400 ? 60 : 160;
  for (let r = 0; r < rounds; r++) {
    const t = 0.1 * (1 - r / rounds) + 0.004;
    const dx = new Float64Array(n);
    const dy = new Float64Array(n);
    for (let i = 0; i < n; i++)
      for (let j = i + 1; j < n; j++) {
        const ex = x[i]! - x[j]!;
        const ey = y[i]! - y[j]!;
        const d2 = Math.max(1e-6, ex * ex + ey * ey);
        const f = (k * k) / d2;
        dx[i]! += ex * f;
        dy[i]! += ey * f;
        dx[j]! -= ex * f;
        dy[j]! -= ey * f;
      }
    for (const [a, b] of links) {
      const ex = x[a]! - x[b]!;
      const ey = y[a]! - y[b]!;
      const d = Math.max(1e-4, Math.hypot(ex, ey));
      const f = d / k;
      dx[a]! -= ex * f;
      dy[a]! -= ey * f;
      dx[b]! += ex * f;
      dy[b]! += ey * f;
    }
    for (let i = 0; i < n; i++) {
      // A gentle pull to the middle keeps separate pieces on the canvas.
      dx[i]! += (0.5 - x[i]!) * 0.05;
      dy[i]! += (0.5 - y[i]!) * 0.05;
      const d = Math.max(1e-9, Math.hypot(dx[i]!, dy[i]!));
      x[i]! += (dx[i]! / d) * Math.min(d, t);
      y[i]! += (dy[i]! / d) * Math.min(d, t);
    }
  }
  const lo = [Math.min(...x), Math.min(...y)];
  const span = Math.max(Math.max(...x) - lo[0]!, Math.max(...y) - lo[1]!, 1e-9);
  return Object.fromEntries(nodes.map((v, i) => [v, [(x[i]! - lo[0]!) / span, (y[i]! - lo[1]!) / span] as [number, number]]));
}

/** `u v` and `u v 2.5` lines become the reader's `u v weight=2.5`; anything else is passed on as written. */
const normaliseEdgeList = (text: string) =>
  text
    .split("\n")
    .map((line) => {
      const bare = line.replace(/#.*/, "").trim();
      if (!bare) return "";
      const parts = bare.split(/[\s,]+/);
      if (parts.length === 2) return `${parts[0]} ${parts[1]}`;
      if (parts.length === 3 && Number.isFinite(Number(parts[2]))) return `${parts[0]} ${parts[1]} weight=${parts[2]}`;
      return bare;
    })
    .filter(Boolean)
    .join("\n");
const formatOf = (text: string) => (/^\s*</.test(text) ? "graphml" : /^\s*(graph|Creator|creator)\b[\s\S]*\[/.test(text) ? "gml" : "edgelist");

export default async function mount(root: HTMLElement) {
  const canvas = $<HTMLCanvasElement>(root, "canvas");
  const ctx = canvas.getContext("2d")!;
  const tip = $(root, "[data-tip]");
  const out = {
    call: $(root, "[data-call]"),
    about: $(root, "[data-about]"),
    asked: $(root, "[data-asked]"),
    lead: $(root, "[data-lead]"),
    leadNote: $(root, "[data-leadnote]"),
    rank: $(root, "[data-rank]"),
    verdict: $(root, "[data-verdict]"),
    hint: $(root, "[data-hint]"),
  };
  const yours = $(root, "[data-yours]");
  const text = $<HTMLTextAreaElement>(yours, "textarea");
  const status = $(yours, "[data-yours-status]");
  let fnx: Engine;
  let net = prepare(NETS.find((n) => n.id === "lesmis") ?? NETS[0]!);
  let own: Drawn | undefined;
  let question: Question = "betweenness";
  let answer: Answer | undefined;
  let route: [string, string] = net.route;
  let picking: string | undefined;
  let hover: string | undefined;
  let W = 0;
  let H = 0;
  let ratio = 1;
  // Per node: where it is drawn, its size and colour now, and where they are heading.
  let look = new Map<string, { r: number; tr: number; c: string; on: boolean; label: boolean }>();
  let started = 0;

  // The layout's bounding box fills the stage, stretched at most 1.3 times along either axis.
  let frameOf: Drawn | undefined;
  let box = { x0: 0, y0: 0, w: 1, h: 1 };
  const place = (v: string) => {
    if (frameOf !== net) {
      frameOf = net;
      const ps = Object.values(net.pos);
      const xs = ps.map((p) => p[0]);
      const ys = ps.map((p) => p[1]);
      const x0 = Math.min(...xs);
      const y0 = Math.min(...ys);
      box = { x0, y0, w: Math.max(1e-6, Math.max(...xs) - x0), h: Math.max(1e-6, Math.max(...ys) - y0) };
    }
    const p = net.pos[v] ?? [0.5, 0.5];
    const pad = Math.min(W, H) * 0.08;
    const sx = (W - 2 * pad) / box.w;
    const sy = (H - 2 * pad - 14) / box.h;
    const s = Math.min(sx, sy);
    const kx = Math.min(sx, s * 1.3);
    const ky = Math.min(sy, s * 1.3);
    const ox = (W - box.w * kx) / 2;
    const oy = (H - 14 - box.h * ky) / 2 + 4;
    return [ox + (p[0] - box.x0) * kx, oy + (p[1] - box.y0) * ky] as const;
  };

  /* ---------- What each answer looks like ---------- */
  function restyle() {
    const n = net.nodes.length;
    const base = clamp(260 / Math.sqrt(n + 4) / 4, 2.2, 7);
    const next = new Map<string, { r: number; tr: number; c: string; on: boolean; label: boolean }>();
    const scores = new Map(answer?.scores ?? []);
    const max = Math.max(1e-12, ...(answer?.scores ?? []).map(([, v]) => v));
    const top = new Set([...(answer?.scores ?? [])].sort((a, b) => b[1] - a[1]).slice(0, W < 520 ? 4 : n > 40 ? 7 : 5).map(([v]) => v));
    const community = new Map<string, number>();
    (answer?.communities ? [...answer.communities].sort((a, b) => b.length - a.length) : []).forEach((c, i) => c.forEach((v) => community.set(v, i)));
    const cut = new Set(answer?.cutNodes ?? []);
    const onPath = new Set(answer?.path ?? []);
    for (const v of net.nodes) {
      const prev = look.get(v);
      let tr = base;
      let c = "#56657c";
      let on = false;
      let label = false;
      if (answer?.scores) {
        const t = (scores.get(v) ?? 0) / max;
        tr = base * (0.75 + 2.6 * Math.sqrt(t));
        c = t > 0.02 ? mixHex("#3b4a60", LIME, Math.sqrt(t)) : "#3b4a60";
        on = top.has(v);
        label = on;
      } else if (answer?.communities) {
        const i = community.get(v) ?? 0;
        c = PALETTE[i % PALETTE.length]!;
        tr = base * (1 + 0.12 * Math.sqrt(net.degree.get(v) ?? 0));
        label = n <= 40 || (net.degree.get(v) ?? 0) >= sortedDegree(net)[Math.min(6, n - 1)]!;
      } else if (answer?.cutNodes) {
        on = cut.has(v);
        c = on ? CORAL : "#4a5970";
        tr = on ? base * 2 : base;
        label = on;
      } else if (answer?.path) {
        on = onPath.has(v);
        c = on ? LIME : "#3b4a60";
        tr = on ? base * 1.9 : base * 0.9;
        label = on;
      }
      if (v === route[0] || v === route[1]) label = label || question === "route";
      next.set(v, { r: prev?.r ?? tr, tr, c, on, label });
    }
    look = next;
    started = performance.now();
    kick();
  }
  const sortedDegree = (d: Drawn) => [...d.degree.values()].sort((a, b) => b - a);

  /* ---------- Drawing ---------- */
  let raf = 0;
  const kick = () => {
    if (!raf) raf = requestAnimationFrame(paint);
  };
  function paint(now: number) {
    raf = 0;
    const t = reduced ? 1 : clamp((now - started) / 420, 0, 1);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const cutEdges = new Set((answer?.bridges ?? []).map(([a, b]) => `${a}\u0000${b}`));
    const path = answer?.path ?? [];
    const pathEdges = new Set(path.slice(1).map((v, i) => [path[i], v].sort().join("\u0000")));
    // Edges first, thin, then the ones the answer is about.
    ctx.lineCap = "round";
    for (const e of net.edges) {
      const [x1, y1] = place(e[0]);
      const [x2, y2] = place(e[1]);
      const w = e[2] !== undefined ? 0.6 + 2.2 * Math.sqrt(e[2] / net.weightMax) : 1;
      const cut = cutEdges.has(`${e[0]}\u0000${e[1]}`) || cutEdges.has(`${e[1]}\u0000${e[0]}`);
      const onPath = pathEdges.has([e[0], e[1]].sort().join("\u0000"));
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      if (cut) {
        ctx.setLineDash([5, 4]);
        ctx.strokeStyle = CORAL;
        ctx.lineWidth = 2.4;
      } else if (onPath) {
        ctx.setLineDash([]);
        ctx.strokeStyle = LIME;
        ctx.lineWidth = 3.2;
        ctx.shadowColor = LIME;
        ctx.shadowBlur = 10;
      } else {
        ctx.setLineDash([]);
        const hot = hover && (e[0] === hover || e[1] === hover);
        ctx.strokeStyle = hot ? "rgba(181,236,92,.55)" : "rgba(150,180,220,.16)";
        ctx.lineWidth = hot ? Math.max(1.4, w) : w;
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
    }
    ctx.setLineDash([]);
    // Nodes.
    const labels: [string, number, number, number][] = [];
    let moving = false;
    for (const v of net.nodes) {
      const s = look.get(v);
      if (!s) continue;
      s.r = s.r + (s.tr - s.r) * (reduced ? 1 : Math.min(1, t * 1.4));
      if (s.r !== s.tr) moving = true;
      const [x, y] = place(v);
      const square = net.groups[v] === "event";
      ctx.beginPath();
      if (square) ctx.roundRect(x - s.r, y - s.r, s.r * 2, s.r * 2, s.r * 0.35);
      else ctx.arc(x, y, s.r, 0, Math.PI * 2);
      ctx.fillStyle = s.c;
      if (s.on) {
        ctx.shadowColor = s.c;
        ctx.shadowBlur = 14;
      }
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.lineWidth = v === hover || v === picking ? 2.2 : 1;
      ctx.strokeStyle = v === hover || v === picking ? "#fff" : "rgba(4,7,13,.85)";
      ctx.stroke();
      if (s.label || v === hover) labels.push([v, x, y, s.r]);
    }
    // Labels last, with a dark halo, so they read over edges.
    ctx.font = `600 ${W < 520 ? 11 : 12.5}px Inter, system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "bottom";
    for (const [v, x, y, r] of labels) {
      const name = net.labels[v] ?? v;
      ctx.lineWidth = 3.5;
      ctx.strokeStyle = "rgba(4,7,13,.9)";
      ctx.strokeText(name, x, y - r - 3);
      ctx.fillStyle = "#fff";
      ctx.fillText(name, x, y - r - 3);
    }
    // Every node at its size is the picture the animation ends on: each later frame would draw it again, unchanged,
    // so they are not asked for. (A new network, or the first answer, starts every node at its size.) Anything else
    // that changes the picture asks for its own frame.
    if (t < 1 && moving) kick();
  }

  fit(canvas, (w, h, r) => {
    // The canvas's observer reports its first size again after it is first measured; at an unchanged size the canvas
    // keeps its picture, so nothing is drawn again.
    if (w === W && h === H && r === ratio) return;
    W = w;
    H = h;
    ratio = r;
    kick();
  });

  /* ---------- The side panel ---------- */
  const value = (q: Question, v: number) =>
    q === "core_number" ? String(v) : q === "pagerank" ? v.toFixed(4) : q === "betweenness" ? v.toFixed(3) : v.toFixed(2);
  /** Writes the side panel. Given `later`, it collects the writes instead, in four groups (the lines above the
   * ranking, each half of the ranking, the verdict), for solve() to write one group a frame. */
  function explain(later?: (() => void)[][]) {
    const put = (group: number, write: () => void) => void (later ? (later[group] ??= []).push(write) : write());
    const q = QUESTIONS.find((x) => x.id === question)!;
    const call = net.own ? "your graph" : `networkx.${net.call}`;
    const about = net.about;
    const touch = matchMedia("(hover: none)").matches;
    const hint =
      question === "route"
        ? picking
          ? `From ${net.labels[picking] ?? picking}: now pick where to go.`
          : `${touch ? "Tap" : "Click"} any two nodes to route between them.`
        : touch
          ? "Tap two nodes to route between them."
          : "Hover a node to see its answer. Click two nodes to route between them.";
    put(0, () => {
      out.asked.textContent = q.call;
      out.call.textContent = call;
      out.about.textContent = about;
      out.hint.textContent = hint;
    });
    if (!answer) return;
    let lead: string | undefined;
    let note: string | undefined;
    const recorded = !net.own;
    const ok = recorded && same(question, answer, net.answers);
    const routeIsRecorded = question !== "route" || (route[0] === net.route[0] && route[1] === net.route[1]);
    const name = (v: string) => net.labels[v] ?? v;
    let rows = "";
    if (answer.scores) {
      const ranked = [...answer.scores].sort((a, b) => b[1] - a[1]);
      const max = Math.max(1e-12, ranked[0]?.[1] ?? 0);
      const theirs = recorded ? new Map((net.answers as unknown as Record<string, [string, number][]>)[question]!) : undefined;
      lead = name(ranked[0]![0]);
      note = leadNote(question, ranked[0]![1], net.nodes.length);
      rows = ranked
        .slice(0, 8)
        .map(([v, s], i) => {
          const match = theirs && Math.abs((theirs.get(v) ?? NaN) - s) <= (question === "pagerank" ? 1e-6 : 1e-12 * Math.max(1, Math.abs(s)));
          return `<li><span class="n">${i + 1}</span><span class="who">${escapeHtml(name(v))}</span><span class="meter"><i style="width:${((s / max) * 100).toFixed(1)}%"></i></span><span class="v">${value(question, s)}</span>${theirs ? `<span class="ok ${match ? "yes" : "no"}" title="${match ? "NetworkX gives the same" : "NetworkX differs"}">${match ? "✓" : "≠"}</span>` : ""}</li>`;
        })
        .join("");
    } else if (answer.communities) {
      const groups = [...answer.communities].sort((a, b) => b.length - a.length);
      lead = `${groups.length} communities`;
      note = `Louvain, seed 7. The largest has ${groups[0]?.length ?? 0} members.`;
      rows = groups
        .slice(0, 8)
        .map((g, i) => {
          const named = [...g].sort((a, b) => (net.degree.get(b) ?? 0) - (net.degree.get(a) ?? 0)).slice(0, 3).map(name);
          return `<li class="grp"><span class="sw" style="background:${PALETTE[i % PALETTE.length]}"></span><span class="who">${escapeHtml(named.join(", "))}${g.length > 3 ? "…" : ""}</span><span class="v">${g.length}</span></li>`;
        })
        .join("");
    } else if (answer.cutNodes) {
      const nCut = answer.cutNodes.length;
      const nBridge = answer.bridges?.length ?? 0;
      lead = nCut || nBridge ? `${nCut} cut ${nCut === 1 ? "node" : "nodes"}, ${nBridge} ${nBridge === 1 ? "bridge" : "bridges"}` : "No weak spot";
      note = nCut || nBridge ? "Remove any one of these and the network falls into pieces." : "Remove any single node or link and it stays in one piece.";
      rows =
        answer.cutNodes
          .slice(0, 6)
          .map((v) => `<li class="grp"><span class="sw cut"></span><span class="who">${escapeHtml(name(v))}</span><span class="v">node</span></li>`)
          .join("") +
        (answer.bridges ?? [])
          .slice(0, 4)
          .map(([a, b]) => `<li class="grp"><span class="sw bridge"></span><span class="who">${escapeHtml(name(a))} – ${escapeHtml(name(b))}</span><span class="v">link</span></li>`)
          .join("");
    } else if (answer.path) {
      lead = `${answer.path.length - 1} hops`;
      note = `${name(route[0])} to ${name(route[1])}, by the fewest links.`;
      rows = answer.path.map((v, i) => `<li class="grp"><span class="n">${i}</span><span class="who">${escapeHtml(name(v))}</span></li>`).join("");
    }
    put(0, () => {
      if (lead !== undefined) out.lead.textContent = lead;
      if (note !== undefined) out.leadNote.textContent = note;
    });
    // In two halves, so that a spread answer lays out four rows a frame; written at once, the list is the same.
    // Every row ends with </li>; split without a lookbehind, which Safari before 16.4 can't parse.
    const items = rows.split("</li>").slice(0, -1).map((li) => li + "</li>");
    put(1, () => (out.rank.innerHTML = items.slice(0, 4).join("")));
    put(2, () => out.rank.insertAdjacentHTML("beforeend", items.slice(4).join("")));
    const timing = `${dur(answer.us)} in Rust`;
    let verdict: string;
    if (net.own) verdict = `<b>${timing}</b>, in this tab. Your graph never left it.`;
    else if (question === "route" && !routeIsRecorded) verdict = `<b>${timing}</b>. A route you picked, computed live.`;
    else {
      const what =
        answer.scores ? `${answer.scores.length} scores, same values in the same order` : answer.communities ? "the same communities" : answer.cutNodes ? "the same cut nodes and bridges, in the same order" : "the same route";
      verdict = ok
        ? `<span class="tick">✓</span><span><b>NetworkX ${data.networkx} agrees:</b> ${what}. <span class="t">${timing}.</span></span>`
        : `<span class="tick no">≠</span><span>NetworkX ${data.networkx} recorded a different answer. <span class="t">${timing}.</span></span>`;
    }
    put(3, () => (out.verdict.innerHTML = verdict));
  }
  const leadNote = (q: Question, v: number, n: number) =>
    q === "betweenness"
      ? `lies on ${(v * 100).toFixed(0)}% of the shortest paths between other pairs.`
      : q === "pagerank"
        ? `holds ${(v * 100).toFixed(1)}% of the PageRank, ${(v * n).toFixed(1)}× an even share.`
        : q === "core_number"
          ? `sits in the ${v}-core: every member has at least ${v} links inside it.`
          : `${(v * 100).toFixed(0)}% of its neighbours are linked to each other.`;

  let solving = 0;
  /**
   * Answers the question and shows the answer. `spread` writes the side panel a group a frame and draws the network
   * in the frame after, so that no one frame lays out, paints and draws all of it: for the first answer, given while
   * the figure is still below the screen. A newer answer asked for meanwhile stops it.
   */
  async function solve(spread = false) {
    if (!fnx) return;
    const id = ++solving;
    try {
      answer = ask(fnx, question, net, route);
      if (question === "route" && !answer.path?.length) throw Error("Those two aren't connected.");
    } catch (error) {
      answer = undefined;
      out.lead.textContent = "No answer";
      out.leadNote.textContent = error instanceof Error ? error.message : String(error);
      out.rank.innerHTML = "";
      out.verdict.textContent = "";
    }
    if (!spread || !answer) {
      restyle();
      explain();
      return;
    }
    const groups: (() => void)[][] = [];
    explain(groups);
    for (const group of groups) {
      for (const write of group) write();
      await frame();
      if (id !== solving) return;
    }
    restyle();
  }

  /* ---------- Controls ---------- */
  const nets = seg(root, "net", (id) => {
    yours.hidden = id !== "yours";
    if (id === "yours") {
      if (own) show(own);
      else void readYours();
      return;
    }
    show(prepare(NETS.find((n) => n.id === id)!));
  });
  const questions = seg(root, "q", (q) => {
    question = q as Question;
    picking = undefined;
    solve();
  });
  function show(next: Drawn) {
    net = next;
    route = net.route;
    picking = undefined;
    look = new Map();
    solve();
  }

  async function readYours() {
    const raw = text.value;
    const format = formatOf(raw);
    status.textContent = "Reading…";
    try {
      const r = fnx.call<{ ok: boolean; nodes?: string[]; edges?: [string, string, Record<string, unknown>][]; error?: string }>("parse", {
        format,
        mode: "hardened",
        text: format === "edgelist" ? normaliseEdgeList(raw) : raw,
      });
      if (!r.ok || !r.nodes?.length) throw Error(r.error ?? "No nodes in that text.");
      const nodes = r.nodes;
      const edges = (r.edges ?? []).map(([a, b, attrs]) => {
        const w = Number(attrs?.weight);
        return Number.isFinite(w) && attrs?.weight !== undefined ? ([a, b, w] as [string, string, number]) : ([a, b] as [string, string]);
      });
      const big = nodes.length > 900;
      const pos = big ? Object.fromEntries(nodes.map((v, i) => [v, [((i * 0.618034) % 1) as number, (i / nodes.length) as number] as [number, number]])) : layout(nodes, edges);
      own = prepare(
        {
          id: "yours",
          title: "Your graph",
          about: `${nodes.length.toLocaleString("en-US")} nodes and ${edges.length.toLocaleString("en-US")} edges, read by FrankenNetworkX's ${format === "edgelist" ? "edge list" : format === "gml" ? "GML" : "GraphML"} reader${big ? ", scattered for a quick draw; every answer is computed in full" : ""}.`,
          call: "",
          nodes,
          edges,
          labels: Object.fromEntries(nodes.map((v) => [v, v])),
          groups: {},
          pos,
          // The default route spans the largest connected piece, so it always has an answer.
          route: (() => {
            const parts = fnx.run<{ components: string[][] }>("components", { nodes, edges }).result.components;
            const biggest = parts.reduce((a, b) => (b.length > a.length ? b : a), parts[0] ?? nodes);
            return [biggest[0]!, biggest.at(-1)!] as [string, string];
          })(),
          answers: undefined as unknown as Network["answers"],
        },
        true,
      );
      status.textContent = `Read ${nodes.length.toLocaleString("en-US")} nodes and ${edges.length.toLocaleString("en-US")} edges.`;
      if (nets.value === "yours") show(own);
    } catch (error) {
      status.textContent = error instanceof Error ? error.message : String(error);
    }
  }
  $(yours, "[data-read]").addEventListener("click", () => void readYours());
  $<HTMLInputElement>(yours, "input[type=file]").addEventListener("change", async (event) => {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file) return;
    if (file.size > 200_000) {
      status.textContent = "That file is over 200 kB; this page reads files up to 200 kB.";
      return;
    }
    text.value = await file.text();
    void readYours();
  });
  for (const type of ["dragover", "drop"] as const)
    yours.addEventListener(type, async (event) => {
      event.preventDefault();
      if (type !== "drop") return;
      const file = event.dataTransfer?.files?.[0];
      if (file && file.size <= 200_000) {
        text.value = await file.text();
        void readYours();
      }
    });

  /* ---------- Pointer: hover for a value, click two nodes for a route ---------- */
  const nearest = (event: PointerEvent) => {
    const box = canvas.getBoundingClientRect();
    const px = event.clientX - box.left;
    const py = event.clientY - box.top;
    let best: string | undefined;
    let bestD = Infinity;
    for (const v of net.nodes) {
      const [x, y] = place(v);
      const d = Math.hypot(x - px, y - py);
      const r = (look.get(v)?.r ?? 4) + 9;
      if (d < r && d < bestD) (best = v), (bestD = d);
    }
    return { v: best, px, py };
  };
  canvas.addEventListener("pointermove", (event) => {
    const { v, px, py } = nearest(event);
    if (v === hover) return;
    hover = v;
    canvas.style.cursor = v ? "pointer" : "default";
    if (v) {
      const s = answer?.scores?.find(([n]) => n === v)?.[1];
      tip.textContent = `${net.labels[v] ?? v}${s !== undefined ? `: ${value(question, s)}` : ""} · ${net.degree.get(v)} links`;
      tip.style.left = `${px}px`;
      tip.style.top = `${py}px`;
      tip.hidden = false;
    } else tip.hidden = true;
    kick();
  });
  canvas.addEventListener("pointerleave", () => {
    hover = undefined;
    tip.hidden = true;
    kick();
  });
  canvas.addEventListener("click", (event) => {
    const { v } = nearest(event as PointerEvent);
    if (!v) return;
    if (!picking || picking === v) {
      picking = v;
      explain();
      kick();
      return;
    }
    route = [picking, v];
    picking = undefined;
    question = "route";
    questions.set("route");
    solve();
  });

  /* ---------- Start ---------- */
  // The figure starts up to 900px below the screen, usually while the page is still scrolling toward it. Its first
  // answer brings some sixty new elements into the side panel, and laying them out and painting them in the same frame
  // as the network's first drawing held that frame for over 100 ms on a phone. Below the screen, the first answer is
  // spread over a few frames (solve); the reader arrives to the same figure. On the screen it shows at once, as before.
  out.verdict.textContent = "Loading FrankenNetworkX…";
  fnx = await engine();
  // Read once the engine is here, which may be a while after the figure started. (Reading it lays out what this figure
  // has written so far: work the next frame would do anyway.)
  const shown = root.getBoundingClientRect();
  await solve(shown.top >= innerHeight || shown.bottom <= 0);
}

function mixHex(a: string, b: string, t: number) {
  const pa = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return `rgb(${pa.map((v, i) => Math.round(v + (pb[i]! - v) * t)).join(",")})`;
}
const escapeHtml = (s: string) => s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
