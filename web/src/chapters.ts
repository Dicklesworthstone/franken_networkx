import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import city from "./data/city.json";
import contract from "./data/contract.json";
import dispatch from "./data/dispatch.json";
import networks from "./data/networks.json";
import race from "./data/race.json";
import reference from "./data/reference.json";
import { dispatchMap } from "./dispatchmap";
import { excerpt, route, type Kind } from "./figures/dispatch-path";
import { summary } from "./figures/battery";
import { Engine } from "./figures/engine";
import { costs } from "./figures/gate";
import { QUESTIONS } from "./figures/lab";
import { dur } from "./figures/lib";
import { battery, runBattery, type Reference } from "./figures/parity";
import { formatOf, view, type Parsed } from "./figures/parse";
import { byName, witnessLine } from "./figures/ties";
import { ALGO, fields, graphFor, logLine, seedLine } from "./figures/witness";
import {
  crates,
  facts,
  flow,
  jobSizes,
  jobs,
  kernelRange,
  kernels,
  policyMeaning,
  registry,
  useWhen,
  type Family,
  type Kernel,
} from "./data";
import { blob, pypi, repo } from "./layout";
import {
  type Chapter,
  chapterClose,
  chapterOpen,
  code,
  copy,
  escape,
  figure,
  icon,
  install,
  n,
  range,
  section,
  seg,
  title,
} from "./parts";

/**
 * The engine, run when the page is built, for what the live figures will first show: the battery's answers (the build
 * then checks the same run against NetworkX), the first file's reading, the first tie-break order's witness. A figure
 * holds what it will show, unseen, from its first layout (home.css, "Room held"), so it has the size it will have
 * once it has run in the browser, and nothing on the page moves when it does.
 */
const engine = await Engine.load(readFileSync(join(import.meta.dir, "../wasm/pkg/engine.wasm")));
const settled = new Map(runBattery(engine, reference as unknown as Reference).map((r) => [r.id, r]));
/** Laid out, never painted: replaced by what the figure writes. */
const unseen = (html: string) => `<span class="unseen" aria-hidden="true">${html}</span>`;
/** Widens its column to what will arrive, without adding height. */
const room = (html: string) => `<span class="room" aria-hidden="true">${html}</span>`;

const jobValues = jobs.flatMap((j) => j.x);
/** The whole-job speed-ups as a range, from the smallest to the largest shown. */
const jobRange = `${Math.min(...jobValues).toFixed(1)}–${Math.max(...jobValues).toFixed(1)}`;

/* ---------- 1. The lab ---------- */
export const labCh: Chapter = {
  id: "lab",
  label: "The lab",
  short: "Lab",
  icon: "graph",
  colour: "#b5ec5c",
  title: "Real Rust, *running in your browser*.",
  thesis: "Every figure here runs FrankenNetworkX's own crates, compiled to WebAssembly, beside NetworkX's answers.",
  stats: [
    [`${networks.networks.length * QUESTIONS.length}/${networks.networks.length * QUESTIONS.length}`, "real-network answers matched"],
    ["3", "algorithms to race NetworkX on"],
    ["0 bytes", "of your graph sent anywhere"],
  ],
  sections: [
    ["city", "Euler's city"],
    ["networks", "Real networks"],
    ["race", "The race"],
  ],
};

/** The sample in the "Your graph" box: Python packages and the packages they depend on. */
const SAMPLE = `# Python packages and what they depend on.
requests urllib3
requests idna
requests certifi
requests charset-normalizer
pandas numpy
pandas python-dateutil
pandas pytz
pandas tzdata
python-dateutil six
scipy numpy
scikit-learn numpy
scikit-learn scipy
scikit-learn joblib
scikit-learn threadpoolctl
matplotlib numpy
matplotlib pillow
matplotlib pyparsing
matplotlib kiwisolver
matplotlib cycler
matplotlib fonttools
matplotlib contourpy
matplotlib packaging
matplotlib python-dateutil
contourpy numpy
seaborn pandas
seaborn matplotlib
seaborn numpy
statsmodels numpy
statsmodels scipy
statsmodels pandas
statsmodels patsy
statsmodels packaging
patsy numpy`;

function renderLab() {
  const nets: [string, string][] = [...networks.networks.map((n) => [n.id, n.title] as [string, string]), ["yours", "Your graph"]];
  const gallery = `<div class="netlab">
<div class="netlab-controls"><div><p class="micro">Network</p>${seg("net", "Network", nets, "lesmis", "wrap")}</div><div><p class="micro">Ask it</p>${seg(
    "q",
    "Question",
    QUESTIONS.map((q) => [q.id, q.ask] as [string, string]),
    "betweenness",
    "wrap",
  )}</div></div>
<div class="netlab-yours" data-yours hidden><label class="editor"><span class="micro">Paste an edge list, GraphML or GML, or drop a file here</span><textarea spellcheck="false" autocomplete="off" aria-label="Your graph">${escape(SAMPLE)}</textarea></label><div class="netlab-yours-row"><button type="button" class="btn go sm" data-read>${icon("play")}Read it</button><label class="btn sm file">${icon("down")}Open a file<input type="file" accept=".txt,.csv,.tsv,.edgelist,.edges,.graphml,.gml,.xml"></label><p data-yours-status aria-live="polite">Read by fnx-readwrite, in this tab.</p></div></div>
<div class="netlab-body"><div class="netlab-stage"><canvas role="img" aria-label="The network, each node sized and coloured by the answer to the question picked above"></canvas><p class="tip" data-tip hidden></p><p class="netlab-hint" data-hint></p></div>
<div class="netlab-side"><p class="micro" data-call></p><p class="netlab-about" data-about></p><div class="netlab-answer"><p class="micro" data-asked></p><p class="lead" data-lead>…</p><p class="leadnote" data-leadnote></p></div><ol class="netlab-rank" data-rank></ol><p class="netlab-verdict" data-verdict aria-live="polite"></p></div></div></div>`;
  const raceBox = `<div class="race">
<div class="race-controls"><div><p class="micro">Algorithm</p>${seg(
    "ralgo",
    "Algorithm",
    [
      ["closeness", "Closeness"],
      ["betweenness", "Betweenness"],
      ["louvain", "Communities"],
    ],
    "closeness",
  )}</div><div><p class="micro">Graph</p>${seg(
    "rsize",
    "Graph size",
    race.workloads.map((w) => [String(w.n), `${w.n.toLocaleString("en-US")} nodes`] as [string, string]),
    "1000",
  )}</div><button type="button" class="btn go race-go" data-go>${icon("play")}Start the race</button></div>
<div class="lanes"><div class="lane fnx" data-state="idle"><p class="who"><b>FrankenNetworkX</b><small>Rust, compiled to WebAssembly</small></p><div class="track"><i data-bar="fnx"></i></div><p class="t" data-t="fnx">—</p></div><div class="lane nx" data-state="idle"><p class="who"><b>NetworkX ${race.networkx}</b><small>CPython, compiled to WebAssembly</small></p><div class="track"><i data-bar="nx"></i></div><p class="t" data-t="nx">—</p></div></div>
<div class="race-out"><div class="race-x"><b data-x>?×</b><span data-xnote>Press start to race.</span></div><ul class="race-checks"><li data-check="edges" data-state="idle">${icon("check")}<span>Same random graph</span></li><li data-check="answer" data-state="idle">${icon("check")}<span>Same answer</span></li><li data-check="gen" data-state="idle">${icon("bolt")}<span>Generators</span></li></ul></div>
<p class="race-status" data-status aria-live="polite">The first race fetches CPython 3.14 and NetworkX ${race.networkx} from jsDelivr: about 7 MB, once.</p><ol class="race-log" data-log aria-label="Races run so far"></ol></div>`;
  const cityBox = `<div class="city" data-mode="route">
<div class="city-bar"><div><p class="micro">Ask the city</p>${seg(
    "cmode",
    "Question",
    [
      ["route", "Route"],
      ["busy", "Busiest crossroads"],
      ["cuts", "Weak links"],
      ["districts", "Neighbourhoods"],
    ],
    "route",
    "wrap",
  )}</div></div>
<div class="city-view"><div class="city-stage" data-stage data-zoomed="false"><div class="city-layers" data-layers><canvas data-layer="base" aria-hidden="true"></canvas><canvas data-layer="over" aria-hidden="true"></canvas><canvas data-layer="fx" tabindex="0" role="img" aria-label="Map of Kaliningrad's streets. Click or tap two places to route between them. Arrow keys pan, plus and minus zoom, zero shows the whole city." aria-describedby="city-about"></canvas></div><p class="tip" data-tip hidden></p><button type="button" class="city-new" data-new>${icon("shuffle")}New route</button><div class="city-zoom" role="group" aria-label="Zoom the map"><button type="button" data-zoom="in" aria-label="Zoom in">+</button><button type="button" data-zoom="out" aria-label="Zoom out">−</button><button type="button" data-zoom="reset" aria-label="Show the whole city">${icon("redo")}</button></div><p class="city-credit">Map data © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors (ODbL)</p></div>
<p class="city-hint" data-hint>Click two places to route between them.</p>
<div class="city-card"><p class="micro" data-call>Dijkstra, by street length</p><p class="lead" data-lead aria-live="polite">Loading the city…</p><p class="leadnote" data-note></p><div class="city-progress" data-progress hidden><i></i></div><ol class="netlab-rank city-rank" data-rank></ol><p class="tally"><b data-ms>—</b><span>ms in Rust, in this tab</span></p><p class="netlab-verdict" data-verdict aria-live="polite"></p></div></div>
<p class="sr" id="city-about">Kaliningrad, once Königsberg: ${n(city.nodes)} junctions and ${n(city.edges)} streets from OpenStreetMap, with the Pregel river and Kant Island. The panel beside the map describes each answer.</p></div>`;
  return (
    chapterOpen(labCh, chapters.indexOf(labCh)) +
    section({
      id: "city",
      eyebrow: "Euler's city",
      title: "Euler's city, *live in Rust*.",
      kicker: `In 1736 Leonhard Euler proved no walk through Königsberg crosses each of its seven bridges exactly once, and graph theory began. Today it is Kaliningrad: ${n(city.nodes)} junctions and ${Math.round(city.km)} km of streets.`,
      body: figure({
        name: "city",
        todo: "Pick two places, or ask the city a question.",
        kind: "live",
        // No reserved height: the map's aspect ratio and the card's minimum height (home.css) size the figure
        // before it mounts exactly as after.
        body: cityBox,
        note: `Nodes are junctions and dead ends; edges are streets, weighted by length. Every build checks the engine against networkx ${city.networkx.version} ([web/tools/city.py](${blob("web/tools/city.py")})) and stops on any difference: the ${["no", "one", "two", "three", "four", "five", "six"][city.routes.length] ?? city.routes.length} fixed routes, bridges, articulation points, Louvain with seed 7, and the betweenness of all ${n(city.nodes)} junctions, sliced as this page slices it, to one part in 10¹².`,
      }),
    }) +
    section({
      id: "networks",
      eyebrow: "Real networks",
      title: "Ask a real network *a real question*.",
      kicker:
        "Four graphs NetworkX ships, from Victor Hugo's Paris to Renaissance Florence, or your own. Every answer is checked against NetworkX's.",
      body: figure({
        name: "networks",
        todo: "Pick a network and a question, or click two nodes.",
        kind: "live",
        body: gallery,
        height: [1180, 900, 760],
        note: `NetworkX's own \`karate_club_graph()\`, \`les_miserables_graph()\`, \`florentine_families_graph()\` and \`davis_southern_women_graph()\`. Every build re-asks the engine all ${networks.networks.length * QUESTIONS.length} questions and stops on any difference from networkx ${networks.networkx} ([web/tools/networks.py](${blob("web/tools/networks.py")})).`,
      }),
    }) +
    section({
      id: "race",
      eyebrow: "The race",
      title: "Race NetworkX, *in this tab*.",
      kicker:
        "NetworkX itself runs here too, on CPython compiled to WebAssembly. The answers must match before the clocks count.",
      body: figure({
        name: "race",
        todo: "Pick an algorithm and a size, then start the race.",
        kind: "live",
        body: raceBox,
        note: `NetworkX ${race.networkx} runs unmodified on Pyodide 314 (CPython 3.14), in a worker. Each library draws its own small-world graph from seed 11, and the edge lists' SHA-256 hashes and every answer value must match before a ratio shows. Each time covers the algorithm alone.`,
      }),
    }) +
    chapterClose
  );
}

/* ---------- 2. Switch ---------- */
export const switchCh: Chapter = {
  id: "switch",
  label: "Switch",
  short: "Switch",
  icon: "switch",
  colour: "#5cc8ff",
  title: "Turn it on with *one line*.",
  thesis: "Install the wheel and tell NetworkX to prefer it. Covered calls run in Rust; the rest keep running in NetworkX, untouched.",
  stats: [
    ["1 line", "switches a whole app"],
    [n(facts.registered.release), `functions it takes over in ${facts.version}`],
    [`${n(facts.surface.present)}`, "NetworkX import paths, all present"],
  ],
  sections: [
    ["modes", "Two ways in"],
    ["dispatch", "What the dispatcher does"],
  ],
};

const modes: [id: string, label: string, src: string, note: string][] = [
  [
    "backend",
    "Backend, whole app",
    `import networkx as nx

nx.config.backend_priority = ["franken_networkx"]

G = nx.read_edgelist("collaborations.txt")
nx.pagerank(G)              # runs in FrankenNetworkX
nx.connected_components(G)  # so does this`,
    "Nothing else changes. NetworkX converts each graph once and caches it for repeat calls.",
  ],
  [
    "direct",
    "Direct import",
    `import franken_networkx as fnx

G = fnx.Graph()
G.add_weighted_edges_from([("a", "b", 3.0), ("b", "c", 1.5), ("a", "c", 10.0)])

fnx.shortest_path(G, "a", "c", weight="weight")  # ['a', 'b', 'c']
fnx.pagerank(G)`,
    `Graphs live in Rust from the start, so nothing converts. Every NetworkX ${facts.networkx} import path is here, same name.`,
  ],
  [
    "call",
    "One call",
    `import networkx as nx

G = nx.karate_club_graph()
nx.betweenness_centrality(G, backend="franken_networkx")`,
    "The quickest A/B test against plain NetworkX, on your own data.",
  ],
  [
    "tests",
    "Your test suite",
    `# tests/conftest.py
import networkx as nx
import franken_networkx  # registers the backend

nx.config.backend_priority = ["franken_networkx"]`,
    "Your existing tests run their NetworkX calls on the Rust kernels, unedited.",
  ],
];

/** The word on each step of a call's route, after what its log line says happened. */
const KIND_WORD: Record<Kind, string> = {
  asks: "asks",
  yes: "yes",
  converts: "caches",
  cached: "cached",
  rust: "Rust",
  no: "no",
  nx: "NetworkX",
  silent: "silent",
};

/**
 * Dispatch: pick a recorded call and its route through NetworkX's dispatcher lights up on the map, a hop for each line
 * the dispatcher logged, with each line beside the step it belongs to: cut to its gist, or whole once the reader opens
 * the full log. Every call's steps are in the page in one grid cell, so picking another call never changes the
 * figure's height.
 */
function dispatchFigure() {
  const calls = dispatch.rows.map((r) => ({ ...r, route: route(r.log) }));
  const hopsOf = (r: (typeof calls)[number]) => [...r.route.steps.flatMap((s, i) => s.hops.map(([a, b]) => [i, a, b])), ...r.route.back.map(([a, b]) => [-1, a, b])];
  const first = calls[0]!;
  const walked = [...first.route.steps.flatMap((s) => s.hops), ...first.route.back];
  const chips = `<div class="dcalls" role="tablist" aria-label="Recorded calls">${calls
    .map(
      (r, i) =>
        `<button type="button" role="tab" id="tab-d-${r.id}" aria-controls="panel-d-${r.id}" aria-selected="${i === 0}" data-call="${r.id}"><code>${escape(r.id)}</code></button>`,
    )
    .join("")}</div>`;
  const steps = `<div class="dstack dsteps">${calls
    .map(
      (r, i) =>
        `<div class="dpanel${i === 0 ? " on" : ""}" role="tabpanel" id="panel-d-${r.id}" aria-labelledby="tab-d-${r.id}" data-call="${r.id}" data-hops="${escape(JSON.stringify(hopsOf(r)))}"><p class="dcall"><code>${escape(r.code)}</code></p><ol>${r.route.steps
          .map(
            (s, k) =>
              `<li class="k-${s.kind}${i === 0 ? " on" : ""}" data-step="${k}"><span class="dtag">${KIND_WORD[s.kind]}</span><code class="ex">${escape(s.line ? excerpt(s.kind, s.line) : "(nothing logged)")}</code><code class="whole">${escape(s.line || "(nothing logged)")}</code></li>`,
          )
          .join("")}</ol></div>`,
    )
    .join("")}</div>`;
  // The full log is every step's line whole: opening it swaps the excerpts for the lines as NetworkX logged them.
  const meta = `<div class="dmeta"><div class="dstack dsays">${calls.map((r, i) => `<p class="dpanel${i === 0 ? " on" : ""}" data-call="${r.id}">${copy(r.says)}</p>`).join("")}</div><details class="dfull"><summary>Show the full log</summary></details></div>`;
  return `<div class="dflow">${chips}<div class="dmaps">${dispatchMap("wide", walked)}${dispatchMap("tall", walked)}</div>${meta}${steps}</div>`;
}

function renderSwitch() {
  const tabs = `<div class="tabs" data-tabs><div class="tablist" role="tablist" aria-label="Ways to switch">${modes
    .map(([id, label], i) => `<button type="button" role="tab" id="tab-${id}" aria-controls="panel-${id}" aria-selected="${i === 0}">${label}</button>`)
    .join("")}</div>${modes
    .map(
      ([id, , src, note], i) =>
        `<div class="tabpanel" role="tabpanel" id="panel-${id}" aria-labelledby="tab-${id}"${i ? " hidden" : ""}>${code(src)}<p class="panel-note">${copy(note)}</p></div>`,
    )
    .join("")}</div>`;
  return (
    chapterOpen(switchCh, chapters.indexOf(switchCh)) +
    section({
      id: "modes",
      eyebrow: "Two ways in",
      title: "As a backend, *or as the module itself*.",
      kicker: "Behind NetworkX's dispatcher, or in NetworkX's place with your graphs in Rust from the start.",
      more: ["Backend protocol guide", "/guide/networkx-backend-protocol-primer/"],
      layout: "split",
      body: figure({ name: "modes", todo: "Pick how you want to switch.", kind: "example", body: tabs }),
    }) +
    section({
      id: "dispatch",
      eyebrow: "Dispatch",
      title: "What NetworkX does *with each call*.",
      kicker: `In ${facts.version} the dispatcher hands ${n(facts.registered.release)} functions to Rust (${n(facts.registered.main)} on main) and runs the rest as before.`,
      body: figure({
        name: "dispatch",
        todo: "Pick a call; watch its route.",
        kind: "recorded",
        body: dispatchFigure(),
        note: `NetworkX's DEBUG log, recorded with networkx ${dispatch.networkx} and franken-networkx ${dispatch.fnx}. Yours: \`logging.getLogger("networkx").setLevel(logging.DEBUG)\`.`,
      }),
    }) +
    chapterClose
  );
}

/* ---------- 3. Same answers ---------- */
export const answersCh: Chapter = {
  id: "answers",
  label: "Same answers",
  short: "Answers",
  icon: "equal",
  colour: "#4fe3c1",
  title: "NetworkX's answer, *in NetworkX's order*.",
  thesis:
    "When answers tie, NetworkX picks by build order, and your code comes to rely on it. FrankenNetworkX picks the same.",
  stats: [
    [n(facts.upstream.passed), "NetworkX tests pass, none fail"],
    [n(facts.parity.passed), "parity checks, none fail"],
    [`${reference.tie.orders.length}/${reference.tie.orders.length}`, "tie-break orders matched"],
  ],
  sections: [
    ["ties", "Tie-breaks"],
    ["battery", "Parity, live"],
    ["contract", "The contract"],
    ["suite", "The evidence"],
  ],
};

/** What the contract figure compares for every recorded case. */
export const ASPECTS = ["Type", "Value", "Message", "Order"] as const;
type Aspect = (typeof ASPECTS)[number];
/** What each recorded case puts to the test. Whether the two libraries agreed on it is read from what they printed. */
const CASE_TESTS: Record<string, Aspect[]> = {
  nopath: ["Type", "Message"],
  missing: ["Type", "Message"],
  cycle: ["Type", "Message"],
  generator: ["Type", "Value", "Order"],
  order: ["Value", "Order"],
  components: ["Value", "Order"],
  tie: ["Value", "Order"],
  identity: ["Value"],
  keys: ["Value"],
};
interface Printed {
  kind: string;
  text: string;
  module?: string;
}
/**
 * Whether two recorded outputs agree on one aspect. An exception's type is its class and the module it comes from,
 * and its message the words after the class; a value's repr carries its type, its value and its order at once.
 */
export function agrees(aspect: Aspect, a: Printed, b: Printed) {
  if (a.kind !== b.kind) return false;
  if (a.kind !== "error") return a.text === b.text;
  const split = (t: string) => [t.slice(0, t.indexOf(": ")), t.slice(t.indexOf(": ") + 2)];
  const [classA, wordsA] = split(a.text);
  const [classB, wordsB] = split(b.text);
  if (aspect === "Type") return classA === classB && a.module === b.module;
  if (aspect === "Message") return wordsA === wordsB;
  return a.text === b.text;
}
/** One row per recorded case: true where the outputs agree, false where they differ, null where it isn't tested. */
export const contractMatrix = () =>
  contract.rows.map((r) => {
    const tests = CASE_TESTS[r.id];
    if (!tests) throw Error(`The contract figure doesn't know what the case "${r.id}" tests`);
    return { id: r.id, title: r.title, cells: ASPECTS.map((a) => (tests.includes(a) ? agrees(a, r.networkx, r.fnx) : null)) };
  });

const gridSvg = () => {
  // A 3 x 3 grid: a b c / d e f / g h i. Every edge has weight 1.
  const at = (i: number) => [60 + (i % 3) * 120, 50 + Math.floor(i / 3) * 120] as const;
  const names = "abcdefghi";
  const edges = reference.tie.edges as [string, string][];
  const ends = ([u, v]: [string, string]) => [...at(names.indexOf(u)), ...at(names.indexOf(v))] as const;
  const line = (e: [string, string]) => {
    const [x1, y1, x2, y2] = ends(e);
    return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
  };
  // The order badges sit above the routes, so the numbers stay readable where a route covers its edge.
  const badge = (e: [string, string]) => {
    const [x1, y1, x2, y2] = ends(e);
    return `<g class="edge" data-e="${e[0]}${e[1]}"><circle class="badge" cx="${(x1 + x2) / 2}" cy="${(y1 + y2) / 2}" r="11"/><text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2}">·</text></g>`;
  };
  const node = (c: string, i: number) => {
    const [x, y] = at(i);
    return `<g class="node${c === "a" ? " src" : c === "i" ? " dst" : ""}" data-n="${c}"><circle cx="${x}" cy="${y}" r="17"/><text x="${x}" y="${y}">${c}</text></g>`;
  };
  return `<svg class="grid" viewBox="0 0 360 340" role="img" aria-label="A three by three grid of nodes a to i. Each edge is labelled with the position it was added in."><g class="lines">${edges.map(line).join("")}</g><path class="route nx" d=""/><path class="route fnx" d=""/><g class="badges">${edges.map(badge).join("")}</g><g class="nodes">${[...names].map(node).join("")}</g></svg>`;
};

function renderAnswers() {
  // The figure answers the first order as soon as it starts. Held unseen under the dashes that show until then: each
  // card's route as it will read (FrankenNetworkX's is NetworkX's, as the build checks for all 400 orders; the hash-map
  // port's changes with its seed, so the card holds one as long, without the tick it gets one time in four), and the
  // witness line under FrankenNetworkX's.
  const o = reference.tie.orders[0]!;
  const graph = { nodes: reference.tie.nodes, edges: o.edges.map(([u, v]) => [u!, v!, 1.0] as [string, string, number]) };
  const first = engine.run<{ path: string[] }>("shortest_path", graph, { source: "a", target: "i" });
  const route = (path: string, tick: boolean) => `<span class="until">—</span>${unseen([...path].join(" → ") + (tick ? " ✓" : ""))}`;
  const lex = byName(o.edges);
  const ties = `<div class="ties"><div class="ties-stage">${gridSvg()}<div class="ties-controls"><button type="button" class="btn go sm" data-shuffle>${icon("shuffle")}Shuffle the edge order</button><button type="button" class="btn sm" data-all>${icon("play")}Run all 400 orders</button></div><p class="ties-order"><span class="micro">Edge order</span><span data-order>${reference.tie.orders[0]!.edges
    .slice(0, 5)
    .map(([u, v]) => `${u}–${v}`)
    .concat("…")
    .join(", ")}</span></p></div>
<div class="ties-answers">
<div class="answer nx"><p class="who"><span class="dot"></span>NetworkX ${reference.networkx}<small>recorded in CPython ${reference.python}</small></p><p class="said" data-path="nx">${route(o.dijkstra, false)}</p></div>
<div class="answer fnx"><p class="who"><span class="dot"></span>FrankenNetworkX<small>Rust kernel, running here</small></p><p class="said" data-path="fnx">${route(first.result.path.join(""), first.result.path.join("") === o.dijkstra)}</p><p class="wline" data-hash><span class="until">Loading the engine…</span>${unseen(witnessLine(first.witnesses[0]!))}</p></div>
<div class="answer lex"><p class="who"><span class="dot"></span>A port that breaks ties by name<small>for contrast, in JavaScript</small></p><p class="said" data-path="lex">${route(lex, lex === o.dijkstra)}</p></div>
<div class="answer hashmap"><p class="who"><span class="dot"></span>A port that iterates a hash map<small>for contrast, fresh hash seed per run</small></p><p class="said" data-path="hashed">${route(lex, false)}</p></div>
<div class="tally-row"><p><b data-agree="fnx">0</b> of <b data-tried>0</b> orders: FrankenNetworkX agrees</p><p><b data-agree="lex">0</b> of <b data-tried>0</b>: the by-name port agrees</p><p><b data-agree="hashed">0</b> of <b data-tried>0</b>: the hash-map port agrees</p></div>
</div></div>`;
  // The table is laid out from the start as it will be once every row has run (home.css, "Room held"): each answer
  // cell holds its answer, unseen, under the dash that shows until the row runs, and each verdict and time cell holds
  // the widest verdict and the widest time, unseen and of no height, so that no column changes width as the rows fill
  // in. The line above the table holds its result the same way. Each is replaced by what the browser's run writes.
  const widest = [...settled.values()].reduce((w, r) => (r.verdict.length > w.length ? r.verdict : w), "");
  const rows = battery
    .map(
      (b) =>
        `<tr data-row="${b.id}"><td><code>${escape(b.call)}</code></td><td class="rule">${escape(b.rule)}</td><td class="verdict"><span class="chip wait">waiting</span>${room(`<span class="chip same">${widest}</span>`)}</td><td class="detail"><span class="until">—</span>${unseen(escape(settled.get(b.id)!.detail))}</td><td class="us num">—${room(escape(dur(0)))}</td></tr>`,
    )
    .join("");
  const table = `<div class="battery"><div class="battery-top"><button type="button" class="btn go sm" data-run>${icon("play")}Run all ${battery.length}</button><p class="battery-sum" data-sum><span class="until">${battery.length} kernels, ready to run.</span>${unseen(summary(battery.length, 1000))}</p></div><div class="tablescroll" tabindex="0"><table class="data"><thead><tr><th>NetworkX call</th><th>Compared on</th><th>Verdict</th><th>What came back</th><th>Kernel</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
  const matrix = contractMatrix();
  const whole = matrix.filter((m) => m.cells.every((c) => c !== false)).length;
  const checked = matrix.flatMap((m) => m.cells).filter((c) => c !== null);
  const said = (m: (typeof matrix)[number]) => {
    const on = ASPECTS.filter((_, k) => m.cells[k] !== null).map((a) => a.toLowerCase());
    const all = m.cells.every((c) => c !== false);
    return `${m.title}: ${on.length > 1 ? `${on.slice(0, -1).join(", ")} and ${on.at(-1)}` : on[0]} ${all ? "identical" : "differ"}`;
  };
  const contractBox = `<div class="cbox" data-tabs data-stack><div class="cside"><p class="csum"><b>${whole}/${matrix.length}</b><span>cases identical</span><span class="chip ${checked.every(Boolean) ? "same" : "diff"}">${icon(checked.every(Boolean) ? "check" : "cross")}${checked.filter(Boolean).length} of ${checked.length} checks</span></p><div class="cmx" role="tablist" aria-label="Recorded cases"><p class="cmx-head" aria-hidden="true"><span>Case</span>${ASPECTS.map((a) => `<span>${a}</span>`).join("")}</p>${matrix
    .map(
      (m, i) =>
        `<button type="button" role="tab" id="tab-c-${m.id}" aria-controls="panel-c-${m.id}" aria-selected="${i === 0}" aria-label="${escape(said(m))}"><span class="cn">${escape(m.title)}</span>${m.cells
          .map((c) => (c === null ? `<i class="na"></i>` : `<i class="${c ? "ok" : "bad"}">${icon(c ? "check" : "cross")}</i>`))
          .join("")}</button>`,
    )
    .join("")}</div></div><div class="cstack">${contract.rows
    .map(
      (r, i) => `<div class="cpanel${i === 0 ? " on" : ""}" role="tabpanel" id="panel-c-${r.id}" aria-labelledby="tab-c-${r.id}">${code(r.code)}
<div class="twin"><div class="side"><p class="micro"><span class="dot nx"></span>networkx</p><pre class="out ${r.networkx.kind}">${escape(r.networkx.text)}</pre></div><div class="side"><p class="micro"><span class="dot fnx"></span>franken_networkx</p><pre class="out ${r.fnx.kind}">${escape(r.fnx.text)}</pre></div></div>
<p class="panel-note">${escape(r.note)}</p></div>`,
    )
    .join("")}</div></div>`;
  const tested = facts.upstream.passed + facts.upstream.skipped;
  const fuzzDots = Array.from({ length: facts.fuzzTargets }, () => "<i></i>").join("");
  const evidence: [viz: string, big: string, label: string, text: string, href: string, src: string][] = [
    [
      `<div class="ev-bar" role="img" aria-label="${n(facts.upstream.passed)} passed, ${facts.upstream.skipped} skipped, none failed"><i class="pass" style="flex:${facts.upstream.passed}"></i><i class="skipd" style="flex:${facts.upstream.skipped}"></i></div><p class="ev-key" aria-hidden="true"><span class="pass">${n(facts.upstream.passed)} pass</span><span class="skipd">${facts.upstream.skipped} skipped</span><span class="fail">${facts.upstream.failed} fail</span></p>`,
      n(facts.upstream.passed),
      "of NetworkX's own tests pass",
      `NetworkX ${facts.networkx}'s suite on FrankenNetworkX (${facts.upstream.date}). Plain NetworkX: ${n(facts.upstream.plainPassed)} pass, ${facts.upstream.plainSkipped} skipped, of the same ${n(tested)}.`,
      blob("artifacts/upstream_suite/ratchet_v1.json"),
      "ratchet_v1.json",
    ],
    [
      `<div class="ev-ring"><svg viewBox="0 0 44 44" aria-hidden="true"><circle class="bg" cx="22" cy="22" r="18"/><circle class="fg" cx="22" cy="22" r="18" pathLength="100"/></svg><span>100%</span></div>`,
      `${n(facts.surface.present)}/${n(facts.surface.applicable)}`,
      "public paths present",
      `Every import and signature in NetworkX ${facts.networkx}: ${facts.surface.partial} partial, ${facts.surface.missing} missing, ${facts.surface.excluded} test modules and namespace containers counted apart. Drift fails the run.`,
      blob("docs/coverage.md"),
      "docs/coverage.md",
    ],
    [
      `<div class="ev-bar" role="img" aria-label="${n(facts.parity.passed)} passed, none failed"><i class="pass" style="flex:1"></i></div><p class="ev-key" aria-hidden="true"><span class="pass">${n(facts.parity.files)} test files</span><span class="fail">${facts.parity.failed} fail</span></p>`,
      n(facts.parity.passed),
      "parity checks pass",
      `Call-by-call against NetworkX (${facts.parity.date}): values, iteration order, exception classes and wording.`,
      blob("scripts/run_python_parity_suite.py"),
      "run_python_parity_suite.py",
    ],
    [
      `<div class="ev-dots" role="img" aria-label="${facts.fuzzTargets} fuzz targets">${fuzzDots}</div>`,
      `${facts.fuzzTargets}`,
      "fuzz targets",
      `Parsers and algorithm families, fuzzed on every quality run: ${facts.fuzzExecutions} executions on ${facts.upstream.date}, no failures.`,
      `${repo}/tree/main/fuzz/fuzz_targets`,
      "fuzz/fuzz_targets",
    ],
  ];
  const cards = `<ul class="evidence">${evidence
    .map(
      ([viz, big, label, text, href, src]) =>
        `<li class="reveal"><div class="ev-viz">${viz}</div><p class="ev-big"><b>${big}</b><strong>${label}</strong></p><p>${escape(text)}</p><a class="src" href="${href}">${icon("out")}${escape(src)}</a></li>`,
    )
    .join("")}</ul>`;
  return (
    chapterOpen(answersCh, chapters.indexOf(answersCh)) +
    section({
      id: "ties",
      eyebrow: "Tie-breaks",
      title: "Six equal routes. *NetworkX's pick* every time.",
      kicker:
        "Every corner-to-corner route on this grid takes four steps, so Dijkstra's pick follows the edge order. Shuffle it: the Rust kernel still picks NetworkX's route.",
      body: figure({
        name: "ties",
        todo: `Shuffle the edge order, or run all ${reference.tie.orders.length}.`,
        kind: "live",
        body: ties,
        note: `Recorded from ${reference.tie.orders.length} seeded shuffles in CPython ${reference.python} with networkx ${reference.networkx} ([web/tools/reference.py](${blob("web/tools/reference.py")})), and replayed through the engine on every build, which stops on any disagreement. Across them, NetworkX returns all six routes.`,
      }),
    }) +
    section({
      id: "battery",
      eyebrow: "Parity, live",
      title: `${battery.length} answers, *checked in your browser*.`,
      kicker:
        "Zachary's karate club: 34 people, 78 weighted friendships. One Rust kernel per row, checked against NetworkX, order included.",
      body: figure({
        name: "battery",
        todo: "Run it and read each verdict.",
        kind: "live",
        body: table,
        note: "PageRank agrees to about 10⁻¹⁷, far inside both solvers' 10⁻⁶ tolerance. Times cover the kernel alone, in WebAssembly.",
      }),
    }) +
    section({
      id: "contract",
      eyebrow: "The contract",
      title: "Same types, same errors, *same words*.",
      kicker: "Your except clauses, log matchers and lazy generators keep working, untouched.",
      body: figure({
        name: "contract",
        todo: "Pick a case; compare the outputs.",
        kind: "recorded",
        body: contractBox,
        note: `Recorded with networkx ${contract.networkx} and franken-networkx ${contract.fnx} on Python ${contract.python}: the same lines, \`nx\` bound to each.`,
      }),
    }) +
    section({
      id: "suite",
      eyebrow: "The evidence",
      title: "NetworkX's own tests, *run against it*.",
      kicker: "NetworkX's own suite runs on every quality pass. One new failure fails the run.",
      more: ["The audit ledgers", "/guide/the-audit-ledger-system/"],
      body: cards,
    }) +
    chapterClose
  );
}

/* ---------- 4. Speed ---------- */
export const speedCh: Chapter = {
  id: "speed",
  label: "Speed",
  short: "Speed",
  icon: "bolt",
  colour: "#ff8f57",
  title: "Native kernels, *timed against NetworkX*.",
  thesis:
    "Every ratio comes from a gated benchmark: both libraries in one process, identical outputs before any clock starts.",
  stats: [
    [`${Math.max(...kernels.map((k) => k.x)).toFixed(0)}×`, "fastest kernel: closeness centrality"],
    [String(kernels.length), "kernels past the timing gate"],
    [`${jobRange}×`, "faster on whole jobs"],
  ],
  sections: [
    ["kernels", "Kernels"],
    ["jobs", "Whole jobs"],
    ["method", "Method"],
  ],
};

const FAMILIES: Family[] = ["Centrality", "Paths", "Structure", "Traversal", "Build & I/O"];
/** Bars on a log scale from 1× to 250×. */
const LO = 0;
const HI = Math.log10(250);
const pos = (x: number) => ((Math.log10(x) - LO) / (HI - LO)) * 100;
const fmtX = (x: number) => (x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1) : x.toFixed(2));

function renderSpeed() {
  const one = pos(1);
  // Each bar grows right from 1×.
  const bar = (k: Kernel) => {
    const b = pos(k.x);
    const label = k.lo ? `${fmtX(k.lo)}–${fmtX(k.x)}×` : `${fmtX(k.x)}×`;
    // A label that would run off the right edge sits inside the end of its bar instead.
    const inside = b > 84 ? " inside" : "";
    const note = [k.note && escape(k.note), k.again && `<span class="again">↻ 2026-07-31</span>`].filter(Boolean).join(" ");
    return `<li class="win${inside}" data-family="${k.family}"><span class="name"><code>${escape(k.name)}</code></span><span class="track"><i style="left:${one.toFixed(2)}%;width:${(b - one).toFixed(2)}%"></i><b style="left:${b.toFixed(2)}%">${label}</b></span>${note ? `<span class="note">${note}</span>` : ""}</li>`;
  };
  const ticks = [1, 2, 5, 10, 20, 50, 100, 200]
    .map((t) => `<span style="left:${pos(t).toFixed(2)}%"${t === 1 ? ' class="one"' : ""}>${t}×</span>`)
    .join("");
  const speeds = kernels.map((k) => k.x).sort((a, b) => a - b);
  const median = speeds[Math.floor(speeds.length / 2)]!;
  const fastest = kernels.reduce((a, b) => (b.x > a.x ? b : a));
  const tenfold = kernels.filter((k) => k.x >= 10).length;
  // The scoreboard: the fastest kernel as a needle on the chart's own scale, the share at 10× or more as one mark per
  // kernel, and the median as a tick on the same scale.
  const scale = (at: number, cls: string) =>
    `<span class="ks-scale ${cls}" aria-hidden="true"><i style="width:${pos(at).toFixed(2)}%"></i>${[1, 10, 100].map((t) => `<em style="left:${pos(t).toFixed(2)}%">${t}×</em>`).join("")}</span>`;
  const score = `<div class="kscore"><div class="ks lead"><b>${fmtX(fastest.x)}×</b><span>fastest, <code>${escape(fastest.name)}</code></span>${scale(fastest.x, "fast")}</div><div class="ks"><b>${tenfold}<small>/${kernels.length}</small></b><span>kernels at 10× or more</span><span class="ks-dots" aria-hidden="true">${speeds
    .slice()
    .reverse()
    .map((x) => `<i${x >= 10 ? ' class="on"' : ""}></i>`)
    .join("")}</span></div><div class="ks"><b>${fmtX(median)}×</b><span>the median kernel</span>${scale(median, "median")}</div></div>`;
  const chart = `${score}<div class="kchart" style="--one:${one.toFixed(2)}%"><div class="kchart-top">${seg("family", "Family", [["all", "All"], ...FAMILIES.map((f) => [f, f] as [string, string])], "all")}</div>
<div class="axis" aria-hidden="true"><span class="lab win">faster than NetworkX</span>${ticks}</div>
<ol class="bars">${kernels.map(bar).join("")}</ol></div>`;
  const heat = (x: number) => {
    const t = Math.min(1, (x - 1) / 1.3);
    return `<td class="cell" style="--t:${t.toFixed(3)}"><b>${x.toFixed(2)}×</b><span>${((1 - 1 / x) * 100).toFixed(0)}% less time</span></td>`;
  };
  const jobTable = `<div class="tablescroll" tabindex="0"><table class="jobs"><colgroup><col class="job"><col><col><col></colgroup><thead><tr><th>Job</th>${jobSizes
    .map((s) => `<th><span class="num">${s.n}</span> nodes<small>${s.m} edges</small></th>`)
    .join("")}</tr></thead><tbody>${jobs
    .map((j) => `<tr><th scope="row"><strong>${escape(j.name)}</strong><small>${escape(j.steps)}</small></th>${j.x.map(heat).join("")}</tr>`)
    .join("")}</tbody></table></div>`;
  const gates: [big: string, head: string, text: string, fail: string][] = [
    ["21+", "Alternating rounds", `NetworkX ${facts.networkx} and FrankenNetworkX take turns in one Python process.`, ""],
    ["≡", "Outputs first", "Complete outputs match byte for byte before anything is timed.", "Outputs differ: not timed"],
    ["±2%", "A/A nulls", "Each library is timed against itself too; the null must stay near 1.0.", "Null drifts: run discarded"],
    ["2×", "Confidence", "A bootstrap interval on the median ratio, with a 2× margin in log space.", "Undecided: not published"],
    ["<20%", "A quiet machine", "Every CPU under 20% busy, before and during timing.", "Busy machine: no number"],
  ];
  const method = `<ol class="gates">${gates
    .map(
      ([big, head, text, fail], i) =>
        `<li class="reveal" style="--i:${i}"><span class="gn">${String(i + 1).padStart(2, "0")}</span><b class="gb">${big}</b><strong>${head}</strong><p>${text}</p>${fail ? `<p class="gf">${icon("cross")}${fail}</p>` : `<p class="gf none">${icon("check")}Every row</p>`}</li>`,
    )
    .join("")}<li class="gout reveal"><span class="gn">${icon("check")}</span><b class="gb">${kernelRange}</b><strong>Published</strong><p>Every ratio in this chapter cleared all five.</p></li></ol>`;
  return (
    chapterOpen(speedCh, chapters.indexOf(speedCh)) +
    section({
      id: "kernels",
      eyebrow: "Kernels",
      title: "Faster where *the work is*.",
      kicker: "Native Rust against live NetworkX on the same call and graph.",
      more: ["Performance guide", "/guide/performance/"],
      body: figure({
        name: "kernels",
        todo: "Filter by family; tap a bar for its workload.",
        kind: "measured",
        body: chart,
        note: "The README's per-family table: NetworkX 3.6.1 on Linux, 2026-07-25; ↻ re-measured 2026-07-31.",
      }),
    }) +
    section({
      id: "jobs",
      eyebrow: "Whole jobs",
      title: `File to result, *up to ${jobRange.split("–")[1]}× sooner*.`,
      kicker: `${["Zero", "One", "Two", "Three", "Four", "Five", "Six"][jobs.length]} jobs on SNAP's Astro Physics co-authorship graph, timed end to end.`,
      body: figure({
        name: "jobs",
        todo: "Read across to see each job scale.",
        kind: "measured",
        body: jobTable,
        note: "NetworkX's wall time over FrankenNetworkX's, 21 alternating rounds in one process, outputs byte-identical (2026-07-29). Reproduce with `PYTHONHASHSEED=0 python3 scripts/perf_harness.py realistic-workloads`.",
      }),
    }) +
    section({
      id: "method",
      eyebrow: "Method",
      title: "How a number *gets on this page*.",
      kicker: "Five gates stand between a benchmark run and a published ratio.",
      body: method,
    }) +
    chapterClose
  );
}

/* ---------- 5. Receipts ---------- */
export const receiptsCh: Chapter = {
  id: "receipts",
  label: "Receipts",
  short: "Receipts",
  icon: "receipt",
  colour: "#f2c94c",
  title: "Every tie-break, *on the record*.",
  thesis:
    "Twelve reference algorithms hash every tie-break into a Blake3 fingerprint and count their operations against a closed-form bound.",
  stats: [
    [String(facts.witnessAlgorithms), "algorithms that hash their tie-breaks"],
    [String(facts.policies), "tie-break policies defined"],
    ["2×", "allowance over each closed-form bound"],
  ],
  sections: [
    ["witness", "Witness, live"],
    ["registry", "The registry"],
  ],
};

const POLICY_COLOUR: Record<string, string> = {
  weight_then_insertion_order: "var(--gold)",
  insertion_order: "var(--life)",
  weight_then_lex: "var(--mint)",
  lex_min: "var(--lav)",
};

function renderReceipts() {
  const presets = (reference.generated as { kind: string; n: number; seed: number; m?: number; k?: number; p?: number; m_edges: number; sha256: string }[]).filter(
    (g) => g.kind !== "barabasi_albert",
  );
  const graphs: [string, string][] = presets.map((g) => [
    `${g.kind}:${g.n}:${g.seed}`,
    g.kind === "gnp" ? `G(n, p), ${g.n} nodes, seed ${g.seed}` : `Watts–Strogatz, ${g.n} nodes, seed ${g.seed}`,
  ]);
  // The figure's first run, Dijkstra on the first graph, as the engine gives it: held unseen under the dashes that show
  // until the figure has run it here.
  const g0 = engine.call<{ nodes: string[]; edges: string[][] }>("generate", { kind: presets[0]!.kind, n: presets[0]!.n, seed: presets[0]!.seed, m: presets[0]!.m, k: presets[0]!.k, p: presets[0]!.p });
  const run0 = graphFor("dijkstra", g0.nodes, g0.edges);
  const wit0 = engine.run<unknown>(ALGO.dijkstra!.op, run0, ALGO.dijkstra!.args?.(run0)).witnesses[0]!;
  const f0 = fields(wit0);
  const held = (html: string) => `<span class="until">—</span>${unseen(html)}`;
  const witness = `<div class="witness" data-presets="${escape(JSON.stringify(presets))}">
<div class="witness-controls"><div><p class="micro">Algorithm</p>${seg(
    "algo",
    "Algorithm",
    [
      ["dijkstra", "Dijkstra"],
      ["bfs", "BFS"],
      ["components", "Components"],
      ["kruskal", "Kruskal"],
      ["matching", "Matching"],
      ["topo", "Topological sort"],
    ],
    "dijkstra",
  )}</div><div><p class="micro">Graph</p>${seg("graph", "Graph", graphs, graphs[0]![0])}</div></div>
<div class="witness-body"><div class="receipt">
<p class="receipt-head"><span class="micro">ComplexityWitness</span><span class="stamp" data-w="status">—</span></p>
<dl><div><dt>policy</dt><dd data-w="policy">${held(f0.policy)}</dd></div><div><dt>dominant term</dt><dd data-w="term">${held(f0.term)}</dd></div><div><dt>n, m</dt><dd data-w="nm">${held(f0.nm)}</dd></div><div><dt>operations</dt><dd data-w="observed">${held(f0.observed)}</dd></div></dl>
<div class="boundbar"><i data-w="bar"></i><span data-w="bound">bound —</span></div>
<p class="hashline"><span class="micro">decision_path_blake3</span><code data-w="hash">${held(wit0.hash)}</code></p>
<p class="seedline" data-w="seed">${unseen(seedLine(presets[0]!, createHash("sha256").update(JSON.stringify(g0.edges)).digest("hex"), g0.edges.length))}</p></div>
<div class="runs"><div class="btnrow"><button type="button" class="btn go sm" data-again>${icon("redo")}Run again</button><button type="button" class="btn sm" data-shuffle>${icon("shuffle")}Shuffle edge order</button><button type="button" class="btn sm" data-restore>Restore order</button></div><p class="verdictline" data-w="verdict" aria-live="polite">${unseen("first run")}</p><ol class="runlog" data-log><li class="unseen" aria-hidden="true">${logLine(1, wit0.hash, "original order")}</li></ol></div></div></div>`;
  const used = [...new Set(registry.map(([, , p]) => p))];
  const reg = `<div class="reg"><ul class="polkey">${used
    .map(
      (p) =>
        `<li style="--pc:${POLICY_COLOUR[p]}"><code>${p}</code><span>${escape(policyMeaning[p] ?? "")}</span><b>${registry.filter((r) => r[2] === p).length}<small>using it</small></b></li>`,
    )
    .join("")}</ul><ol class="regrid">${registry
    .map(
      ([a, f, p, t]) =>
        `<li style="--pc:${POLICY_COLOUR[p]}"><span class="fam">${f}</span><code class="alg">${a}</code><span class="pol">${p}</span><span class="o">O(${t})</span></li>`,
    )
    .join("")}</ol></div>`;
  return (
    chapterOpen(receiptsCh, chapters.indexOf(receiptsCh)) +
    section({
      id: "witness",
      eyebrow: "Witness, live",
      title: "Run it twice. *Same hash.*",
      kicker: "FrankenNetworkX's generator draws the seeded graph NetworkX draws. Run again: the fingerprint repeats. Shuffle the edge order: it changes.",
      more: ["CGSE guide", "/guide/canonical-graph-semantics-engine-cgse/"],
      body: figure({
        name: "witness",
        todo: "Run it again, then shuffle the edge order.",
        kind: "live",
        body: witness,
        note: "The bound is the registry's closed form for the dominant term, doubled for constant factors. Matching's hash survives a shuffle: its choices here don't depend on edge order.",
      }),
    }) +
    section({
      id: "registry",
      eyebrow: "The registry",
      title: "Twelve algorithms, *each with a pinned policy*.",
      kicker: "Each reference kernel breaks ties by a pinned policy. Dijkstra's is NetworkX's own.",
      body: figure({
        name: "registry",
        todo: "Each algorithm, coloured by its tie-break policy.",
        body: reg,
      }),
    }) +
    chapterClose
  );
}

/* ---------- 6. Safety ---------- */
export const safetyCh: Chapter = {
  id: "safety",
  label: "Safety",
  short: "Safety",
  icon: "shield",
  colour: "#ff7a8a",
  title: "Bad input *fails closed*.",
  thesis:
    "Strict mode refuses malformed input and says why. Hardened mode repairs within fixed limits and records every repair. Neither guesses.",
  stats: [
    [String(facts.fuzzTargets), "fuzz targets, every quality pass"],
    [facts.fuzzExecutions.replace(" million", "M"), `fuzz executions on ${facts.upstream.date}, no failures`],
    ["2 modes", "strict refuses, hardened repairs and records"],
  ],
  sections: [
    ["parse", "Two policies"],
    ["gate", "The decision rule"],
    ["hardening", "Hardening"],
  ],
};

const GRAPHML = (body: string) => `<?xml version="1.0" encoding="UTF-8"?>
<graphml xmlns="http://graphml.graphdrawing.org/xmlns">
${body}
</graphml>`;
export const parsePresets: { id: string; label: string; format: string; text: string }[] = [
  {
    id: "double",
    label: "Weight isn't a number",
    format: "graphml",
    text: GRAPHML(`  <key id="w" for="edge" attr.name="weight" attr.type="double"/>
  <graph edgedefault="undirected">
    <node id="dock"/><node id="depot"/><node id="store"/>
    <edge source="dock" target="depot"><data key="w">3.5</data></edge>
    <edge source="depot" target="store"><data key="w">heavy</data></edge>
  </graph>`),
  },
  {
    id: "type",
    label: "Unknown attribute type",
    format: "graphml",
    text: GRAPHML(`  <key id="w" for="edge" attr.name="weight" attr.type="complex"/>
  <graph edgedefault="undirected">
    <node id="a"/><node id="b"/>
    <edge source="a" target="b"><data key="w">3</data></edge>
  </graph>`),
  },
  {
    id: "bool",
    label: "Boolean that says “maybe”",
    format: "graphml",
    text: GRAPHML(`  <key id="on" for="node" attr.name="active" attr.type="boolean"/>
  <graph edgedefault="undirected">
    <node id="a"><data key="on">maybe</data></node><node id="b"/>
    <edge source="a" target="b"/>
  </graph>`),
  },
  {
    id: "key",
    label: "Undeclared data key",
    format: "graphml",
    text: GRAPHML(`  <graph edgedefault="undirected">
    <node id="a"/><node id="b"/>
    <edge source="a" target="b"><data key="d9">3</data></edge>
  </graph>`),
  },
  {
    id: "dangling",
    label: "GML edge to a missing node",
    format: "gml",
    text: `graph [
  node [ id 0 label "a" ]
  node [ id 1 label "b" ]
  edge [ source 0 target 1 weight 2.5 ]
  edge [ source 0 target 7 ]
]`,
  },
  {
    id: "clean",
    label: "Well-formed",
    format: "graphml",
    text: GRAPHML(`  <key id="w" for="edge" attr.name="weight" attr.type="double"/>
  <graph edgedefault="undirected">
    <node id="a"/><node id="b"/><node id="c"/>
    <edge source="a" target="b"><data key="w">1.5</data></edge>
    <edge source="b" target="c"><data key="w">2.0</data></edge>
  </graph>`),
  },
];

function renderSafety() {
  // The figure reads the first file in strict mode as soon as it starts; its result and records are held, unseen,
  // under the line that shows until then.
  const firstText = parsePresets[0]!.text;
  const first = view(engine.call<Parsed>("parse", { format: formatOf(firstText), mode: "strict", text: firstText }));
  const parse = `<div class="parse" data-presets="${escape(JSON.stringify(parsePresets))}"><div class="parse-controls"><div><p class="micro">A file</p>${seg(
    "preset",
    "File",
    parsePresets.map((p) => [p.id, p.label] as [string, string]),
    "double",
    "wrap",
  )}</div><div><p class="micro">Mode</p>${seg("mode", "Mode", [["strict", "Strict"], ["hardened", "Hardened"]], "strict")}</div></div>
<div class="parse-body"><label class="editor"><span class="micro" data-format>GraphML</span><textarea spellcheck="false" autocomplete="off" data-text aria-label="The file to read">${escape(parsePresets[0]!.text)}</textarea></label>
<div class="verdict-panel"><div class="outcome" data-outcome aria-live="polite"><div class="until"><p class="micro">Result</p><p class="big">Loading the reader…</p></div><div class="unseen" aria-hidden="true">${first.outcome}</div></div><div class="records"><p class="micro">Decision records <span data-recorded>${unseen(first.recorded)}</span></p><ol data-records>${first.records.replaceAll("<li>", '<li class="unseen" aria-hidden="true">')}</ol></div></div></div></div>`;
  const gate = `<div class="gate"><div class="gate-controls">${seg("gmode", "Mode", [["strict", "Strict"], ["hardened", "Hardened"]], "strict")}${range("p", "Chance it's incompatible", 0, 1, 0.01, 0.08, "p = 0.08")}</div>
<div class="gate-chart"><svg viewBox="0 0 640 300" role="img" aria-label="Expected loss of allowing, validating and refusing, as the probability of incompatibility rises." data-chart></svg></div>
<div class="gate-out"><p class="micro">Lowest expected loss</p><p class="action" data-action>allow</p><p data-why>${costs(0.08, "strict")}</p></div></div>`;
  const hard: [chip: string, head: string, text: string][] = [
    ["#![forbid(unsafe_code)]", "A memory-safe core", "The compiler rejects unsafe code in every crate that parses, stores or computes on a graph."],
    [`${facts.fuzzTargets} targets · 10 s each`, "Fuzzed on every run", "Every quality run replays the saved corpora, then fuzzes new input. No failures."],
    ["closed type set", "Typed attributes", "GraphML booleans accept only the forms the format allows, so `0`/`1` never turns into an integer downstream."],
    ["NaN · ±inf", "Non-finite weights", "Take NetworkX-exact paths in every mode, so NaN behaves exactly as in NetworkX."],
    ["≤ 100,000 nodes", "Bounded generators", "Hardened mode clamps generator sizes (20,000 for G(n, p)) and warns. Strict mode builds every size NetworkX builds."],
    ["no deep recursion", "Long paths", "DFS, planarity and transitive closure avoid unbounded recursion, so long paths can't overflow the stack."],
  ];
  return (
    chapterOpen(safetyCh, chapters.indexOf(safetyCh)) +
    section({
      id: "parse",
      eyebrow: "Two policies",
      title: "The same file, *two answers*.",
      kicker: "FrankenNetworkX's own GraphML and GML readers, compiled to WebAssembly. Edit any file to try your own.",
      more: ["Security guide", "/guide/security-doctrine/"],
      body: figure({ name: "parse", todo: "Pick a damaged file, then switch modes.", kind: "live", body: parse }),
    }) +
    section({
      id: "gate",
      eyebrow: "The decision rule",
      title: "Allow, validate or refuse, *by expected loss*.",
      kicker:
        "fnx-runtime weighs the chance p that an operation is incompatible and takes the cheapest action. A plain add_edge enters at p = 0.08, a self-loop at 0.22.",
      layout: "split",
      body: figure({
        name: "gate",
        todo: "Slide p and watch the cheapest action change.",
        kind: "live",
        body: gate,
        note: "Mirrors `RuntimePolicy::action_for` in crates/fnx-runtime: strict prices a wrong allow at 100, validation at 25 and a wrong refusal at 60; hardened at 120, 30 and 70. An unknown incompatible feature or a non-numeric p refuses outright.",
      }),
    }) +
    section({
      id: "hardening",
      eyebrow: "Hardening",
      title: "Built for input *you didn't write*.",
      kicker: "What stands between a malformed or hostile graph and the process reading it.",
      body: `<ul class="hardlist">${hard
        .map(([chip, h, t]) => `<li class="reveal"><code class="proof">${escape(chip)}</code><strong>${escape(h)}</strong><p>${copy(t)}</p></li>`)
        .join("")}</ul>`,
    }) +
    chapterClose
  );
}

/* ---------- 7. Inside ---------- */
export const insideCh: Chapter = {
  id: "inside",
  label: "Inside",
  short: "Inside",
  icon: "layers",
  colour: "#ab9dff",
  title: "Twelve crates, *one contract*.",
  thesis:
    "A call crosses into Rust through PyO3, releases the GIL and comes back as NetworkX's own type.",
  stats: [
    [String(facts.crates), "crates on crates.io"],
    [n(facts.gilSites), "call sites release the GIL"],
    [n(facts.algorithmFns), "public functions in fnx-algorithms"],
  ],
  sections: [
    ["flow", "One call"],
    ["layout", "Storage"],
    ["crates", "The crates"],
  ],
};

function renderInside() {
  const layers = ["Your code", "franken_networkx (Python)", "fnx-python (PyO3)", "fnx-algorithms · fnx-classes (Rust)"];
  const stepper = `<div class="flow"><div class="stack" aria-hidden="true">${layers
    .map((l, i) => `<div class="layer" data-layer="${i}"><span>${escape(l)}</span>${i === 2 ? '<i class="gil">GIL released</i>' : ""}</div>`)
    .join("")}</div>
<ol class="steps" data-steps>${flow
    .map(
      (s, i) =>
        `<li data-layer="${s.layer}"${i === 0 ? ' aria-current="step"' : ""}><button type="button"><span class="num">${i + 1}</span><span><strong>${escape(s.title)}</strong><code>${escape(s.where)}</code></span></button><p>${escape(s.text)}</p></li>`,
    )
    .join("")}</ol></div>`;
  const built: [step: string, slot: string, row: string, edge: string][] = [
    ['G.add_edge("b", "a", weight=2)', "b", "1", "(0, 1) → weight 2"],
    ['G.add_edge("a", "c", weight=1)', "a", "0 · 2", "(1, 2) → weight 1"],
    ['G.add_edge("c", "d", weight=4)', "c", "1 · 3", "(2, 3) → weight 4"],
    ["", "d", "2", ""],
  ];
  const col = (head: string, sub: string, cells: string[], cls: string) =>
    `<div class="slots ${cls}"><p class="micro">${head}<small>${sub}</small></p><ol>${cells.map((c) => `<li>${c}</li>`).join("")}</ol></div>`;
  const store = `<div class="store"><div class="slotmap">${col(
    "You build",
    "Python",
    built.filter((b) => b[0]).map(([step], i) => `<span class="k">${i + 1}</span><code>${escape(step)}</code>`),
    "built",
  )}${col(
    "NodeOrder",
    "slot → name",
    built.map(([, name], i) => `<span class="k">${i}</span><code>"${name}"</code>`),
    "names",
  )}${col(
    "SlotRows",
    "slot → neighbour slots",
    built.map(([, , row], i) => `<span class="k">${i}</span><code>[${row.replaceAll(" · ", ", ")}]</code>`),
    "rows",
  )}${col(
    "edges",
    "(min, max) slot pair → attributes",
    built.filter((b) => b[3]).map(([, , , e]) => `<code>${escape(e)}</code>`),
    "pairs",
  )}</div>
<div class="slotout"><p><span class="micro">list(G)</span><code>['b', 'a', 'c', 'd']</code><span>arrival order, no sort step</span></p><p><span class="micro">G.remove_node("a")</span><code>slot 1 → None</code><span>a tombstone; no slot is renumbered</span></p><p><span class="micro">G["b"]["a"]["weight"] = 9</span><code>SlotRows untouched</code><span>attributes live apart from adjacency</span></p></div>
<dl class="tiles mem"><div><dt>of NetworkX's memory, same graph, no attributes</dt><dd>0.63×</dd></div><div><dt>copies when a kernel reads your graph: it borrows it in place</dt><dd>0</dd></div><div><dt>sort steps to match NetworkX's order</dt><dd>0</dd></div></dl>
<details class="struct"><summary>The struct, abbreviated</summary>${code(
    `// crates/fnx-classes
pub struct Graph {
    node_order:  NodeOrder,      // nodes get slots in the order they arrive
    node_attrs:  Vec<AttrMap>,   // slot → node attributes
    adj_indices: SlotRows,       // slot → neighbour slots, each row appended in order
    edges:       FxIndexMap<(usize, usize), AttrMap>,  // (min, max) slot pair → attributes
    // also: the mode, a revision counter, caches and the runtime policy
}
struct NodeOrder {
    slots: FxHashMap<String, usize>,  // name → slot
    names: Vec<Option<String>>,       // slot → name; None once removed
    // also: the live count and the ranks used after removals
}`,
    "rust",
  )}</details></div>`;
  const tiers: [name: string, what: string, members: string[]][] = [
    ["Boundary", "what Python touches", ["fnx-python", "fnx-dispatch", "fnx-convert"]],
    ["Graphs", "storage and views", ["fnx-classes", "fnx-views"]],
    ["Work", "algorithms, generators, files", ["fnx-algorithms", "fnx-generators", "fnx-readwrite"]],
    ["Guarantees", "determinism, policy, evidence", ["fnx-cgse", "fnx-runtime", "fnx-conformance", "fnx-durability"]],
  ];
  const crate = new Map(crates.map((c) => [c[0], c]));
  const grid = `<ol class="arch">${tiers
    .map(
      ([name, what, members], i) =>
        `<li class="reveal" style="--i:${i}"><p class="arch-name"><b>${name}</b><span>${what}</span></p><ul>${members
          .map((m) => {
            const [, job, detail] = crate.get(m)!;
            return `<li><a href="${repo}/tree/main/crates/${m}"><code>${m}</code><strong>${escape(job)}</strong><p>${escape(detail)}</p></a></li>`;
          })
          .join("")}</ul></li>`,
    )
    .join("")}</ol>`;
  return (
    chapterOpen(insideCh, chapters.indexOf(insideCh)) +
    section({
      id: "flow",
      eyebrow: "One call",
      title: "connected_components, *down and back*.",
      kicker: "Six steps from your call to a Python set.",
      more: ["Internals walkthrough", "/guide/internals-walkthrough/"],
      body: figure({ name: "flow", todo: "Step through one call.", kind: "example", body: stepper }),
    }) +
    section({
      id: "layout",
      eyebrow: "Storage",
      title: "Insertion order *is the index*.",
      kicker: "Nodes take slots as they arrive and neighbour rows grow in order, so matching NetworkX's order costs nothing.",
      more: ["Memory model guide", "/guide/memory-model-and-data-layout/"],
      body: store,
    }) +
    section({
      id: "crates",
      eyebrow: "The crates",
      title: "Twelve crates, *each with one job*.",
      kicker: `All twelve are on crates.io at ${facts.version}, ready for Rust code with no Python.`,
      body: grid,
    }) +
    chapterClose
  );
}

/* ---------- Close ---------- */
function renderStart() {
  const steps: [string, string, string][] = [
    ["Install", "Prebuilt wheels for Linux (x86_64, aarch64, musl), macOS (Intel and Apple silicon) and Windows. No Rust toolchain.", "pip install franken-networkx\n# with SciPy, for pagerank\npip install 'franken-networkx[all]'"],
    ["Switch on the backend", "Once, at startup. No other code changes.", 'import networkx as nx\nnx.config.backend_priority = ["franken_networkx"]'],
    ["Or import it directly", "NetworkX's names, and no conversions.", "import franken_networkx as fnx\nG = fnx.karate_club_graph()\nfnx.betweenness_centrality(G)"],
  ];
  return `<section class="start" id="start" aria-labelledby="start-title"><div class="lattice" aria-hidden="true"></div><div class="wrap">
<div class="reveal start-head"><p class="kick"><span class="joint on" aria-hidden="true"></span>Version ${facts.version}, Python ${facts.pythonFloor} and up</p><h2 class="d2" id="start-title">${title("Get *started*.")}</h2><p class="lede">Three lines from here to your code running on Rust kernels.</p><div class="cta">${install()}<a class="btn" href="/guide/">${icon("book")}Read the guide</a><a class="btn" href="${repo}">${icon("star")}Star on GitHub</a></div></div>
<ol class="startsteps">${steps
    .map(([h, t, src], i) => `<li class="reveal"><p class="micro">${i < 2 ? `Step ${i + 1}` : "Or, instead of step 2"}</p><h3>${escape(h)}</h3><p>${escape(t)}</p>${code(src, src.startsWith("pip") ? "bash" : "python")}</li>`)
    .join("")}</ol>
<div class="fit reveal" id="fit"><h3>${icon("check")}Built for</h3><ul>${useWhen.map((u) => `<li>${escape(u)}</li>`).join("")}</ul></div>
<p class="links reveal"><a href="${pypi}">${icon("python")}PyPI</a><a href="/guide/">${icon("book")}Guide</a><a href="${repo}">${icon("out")}Source on GitHub</a><a href="${blob("CHANGELOG.md")}">${icon("list")}Changelog</a></p>
</div></section>`;
}

export const chapters = [labCh, switchCh, answersCh, speedCh, receiptsCh, safetyCh, insideCh];
export const renderChapters = () =>
  renderLab() +
  renderSwitch() + renderAnswers() + renderSpeed() + renderReceipts() + renderSafety() + renderInside() + renderStart();
