import city from "./data/city.json";
import contract from "./data/contract.json";
import dispatch from "./data/dispatch.json";
import networks from "./data/networks.json";
import race from "./data/race.json";
import reference from "./data/reference.json";
import { dispatchMap } from "./dispatchmap";
import { excerpt, route, type Kind } from "./figures/dispatch-path";
import { QUESTIONS } from "./figures/lab";
import { battery } from "./figures/parity";
import {
  crates,
  facts,
  flow,
  jobSizes,
  jobs,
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
  title: "Real networks. *Real Rust.* Live.",
  thesis:
    "Everything in this chapter runs FrankenNetworkX's own crates, compiled to WebAssembly, in this tab: real networks with NetworkX's answers beside them, and a race against NetworkX itself.",
  stats: [
    [`${networks.networks.length * QUESTIONS.length}/${networks.networks.length * QUESTIONS.length}`, "answers on real networks identical to NetworkX's"],
    ["3", "algorithms to race NetworkX on, in this tab"],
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
# Edit it, paste your own edge list, GraphML or GML, or drop a file.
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
<div class="netlab-yours" data-yours hidden><label class="editor"><span class="micro">Paste an edge list (one link per line, an optional weight after it), GraphML or GML, or drop a file on this box</span><textarea spellcheck="false" autocomplete="off" aria-label="Your graph">${escape(SAMPLE)}</textarea></label><div class="netlab-yours-row"><button type="button" class="btn go sm" data-read>${icon("play")}Read it</button><label class="btn sm file">${icon("down")}Open a file<input type="file" accept=".txt,.csv,.tsv,.edgelist,.edges,.graphml,.gml,.xml"></label><p data-yours-status aria-live="polite">Read by fnx-readwrite, in this tab.</p></div></div>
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
<div class="race-out"><div class="race-x"><b data-x>?×</b><span data-xnote>Press start. Both libraries run the same algorithm on the same seeded graph.</span></div><ul class="race-checks"><li data-check="edges" data-state="idle">${icon("check")}<span>Same random graph</span></li><li data-check="answer" data-state="idle">${icon("check")}<span>Same answer</span></li><li data-check="gen" data-state="idle">${icon("bolt")}<span>Generators</span></li></ul></div>
<p class="race-status" data-status aria-live="polite">The first race loads NetworkX into this tab: CPython 3.14 and NetworkX ${race.networkx} from jsDelivr, about 7 MB, once.</p><ol class="race-log" data-log aria-label="Races run so far"></ol></div>`;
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
<p class="sr" id="city-about">Kaliningrad, once Königsberg: ${n(city.nodes)} junctions and ${n(city.edges)} streets from OpenStreetMap, with the Pregel river and Kant Island. Each answer is described in the panel beside the map.</p></div>`;
  return (
    chapterOpen(labCh, chapters.indexOf(labCh)) +
    section({
      id: "city",
      eyebrow: "Euler's city",
      title: "Euler's city, *live in Rust*.",
      kicker: `In 1736 Leonhard Euler proved that no walk through Königsberg crosses each of its seven bridges exactly once, and graph theory began. This is the same city today, Kaliningrad: ${n(city.nodes)} junctions and ${Math.round(city.km)} km of streets from OpenStreetMap. Route across it, then find its busiest crossroads, its weak links and its neighbourhoods. FrankenNetworkX's Rust answers each one in this tab.`,
      body: figure({
        name: "city",
        todo: "Pick two places to route between them, or ask the city a question.",
        kind: "live",
        // No reserved height: the map's aspect ratio and the card's minimum height (home.css) size the figure
        // before it mounts exactly as after.
        body: cityBox,
        note: `Map data © OpenStreetMap contributors (ODbL). Junctions and dead ends are the nodes; each street is an edge weighted by its length. NetworkX's answers were recorded with networkx ${city.networkx.version} ([web/tools/city.py](${blob("web/tools/city.py")})). Every build asks the engine for the ${["no", "one", "two", "three", "four", "five", "six"][city.routes.length] ?? city.routes.length} fixed routes, the bridges and articulation points, Louvain with seed 7 and the betweenness of all ${n(city.nodes)} junctions, slice by slice as this page runs it, and stops on any difference (for betweenness, any above one part in 10¹²).`,
      }),
    }) +
    section({
      id: "networks",
      eyebrow: "Real networks",
      title: "Ask a real network *a real question*.",
      kicker:
        "Four graphs NetworkX ships, from Victor Hugo's Paris to Renaissance Florence. Pick a question: Rust answers it in this tab, and NetworkX's own answer is checked beside it.",
      body: figure({
        name: "networks",
        todo: "Pick a network, ask it something, then click any two nodes.",
        kind: "live",
        body: gallery,
        height: [1180, 900, 760],
        note: `The graphs are NetworkX's own \`karate_club_graph()\`, \`les_miserables_graph()\`, \`florentine_families_graph()\` and \`davis_southern_women_graph()\`. NetworkX's answers were recorded with networkx ${networks.networkx} ([web/tools/networks.py](${blob("web/tools/networks.py")})), and every build re-asks all ${networks.networks.length * QUESTIONS.length} questions of the engine and stops on any difference.`,
      }),
    }) +
    section({
      id: "race",
      eyebrow: "The race",
      title: "Race NetworkX, *in this tab*.",
      kicker:
        "NetworkX itself loads into this page, on CPython compiled to WebAssembly, next to FrankenNetworkX's Rust. Same seeded graph, same algorithm, same answer, checked live. Different clock.",
      body: figure({
        name: "race",
        todo: "Pick an algorithm and a size, then start the race.",
        kind: "live",
        body: raceBox,
        height: [760, 640, 560],
        note: `NetworkX ${race.networkx} runs unmodified on Pyodide 314 (CPython 3.14) in a worker; FrankenNetworkX runs the crates this page is built from. Each library draws its own small-world graph from seed 11, and the page compares SHA-256 hashes of the two edge lists, then every value of the two answers, before it shows a ratio. Each time is the algorithm alone, measured inside its own runtime.`,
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
  thesis:
    "Install the wheel and tell NetworkX to prefer it. Supported calls run in Rust; everything else falls through to NetworkX unchanged.",
  stats: [
    ["1 line", "switches a whole app"],
    [n(facts.registered.release), "functions it takes over in 0.4.1"],
    [`${n(facts.surface.present)}`, "NetworkX import paths, every one present"],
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
    "Nothing else in your code changes. NetworkX converts your graph once and keeps the copy in its cache, so repeated calls on the same graph skip the conversion.",
  ],
  [
    "direct",
    "Direct import",
    `import franken_networkx as fnx

G = fnx.Graph()
G.add_weighted_edges_from([("a", "b", 3.0), ("b", "c", 1.5), ("a", "c", 10.0)])

fnx.shortest_path(G, "a", "c", weight="weight")  # ['a', 'b', 'c']
fnx.pagerank(G)`,
    "The graph lives in Rust from the start, so no call pays for a conversion. Every NetworkX 3.6.1 import path exists under the same name.",
  ],
  [
    "call",
    "One call",
    `import networkx as nx

G = nx.karate_club_graph()
nx.betweenness_centrality(G, backend="franken_networkx")`,
    "One call at a time: the quickest A/B check of FrankenNetworkX against plain NetworkX on your own data.",
  ],
  [
    "tests",
    "Your test suite",
    `# tests/conftest.py
import networkx as nx
import franken_networkx  # registers the backend

nx.config.backend_priority = ["franken_networkx"]`,
    "Your existing test suite runs its NetworkX calls on the Rust kernels, without changing a line of the tests.",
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
      kicker:
        "As a backend, NetworkX's dispatcher hands supported calls over and converts the results back. Imported directly, your graphs are Rust from the start.",
      more: ["Backend protocol, in the guide", "/guide/networkx-backend-protocol-primer/"],
      layout: "split",
      body: figure({ name: "modes", todo: "Pick how you want to switch.", kind: "example", body: tabs }),
    }) +
    section({
      id: "dispatch",
      eyebrow: "Dispatch",
      title: "What NetworkX does *with each call*.",
      kicker: `In ${facts.version}, NetworkX's dispatcher hands ${n(facts.registered.release)} functions to Rust (${n(facts.registered.main)} on main) and runs everything else itself.`,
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
    "Where several answers are equally right, NetworkX picks one by the order you built the graph in, and code downstream comes to rely on it. FrankenNetworkX makes the same pick.",
  stats: [
    [n(facts.upstream.passed), "NetworkX tests pass, none fail"],
    [n(facts.parity.passed), "parity checks, none fail"],
    ["400/400", "tie-break orders matched"],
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
  const ties = `<div class="ties"><div class="ties-stage">${gridSvg()}<div class="ties-controls"><button type="button" class="btn go sm" data-shuffle>${icon("shuffle")}Shuffle the edge order</button><button type="button" class="btn sm" data-all>${icon("play")}Run all 400 orders</button></div><p class="ties-order"><span class="micro">Edge order</span><span data-order>${reference.tie.orders[0]!.edges
    .slice(0, 5)
    .map(([u, v]) => `${u}–${v}`)
    .concat("…")
    .join(", ")}</span></p></div>
<div class="ties-answers">
<div class="answer nx"><p class="who"><span class="dot"></span>NetworkX ${reference.networkx}<small>recorded in CPython ${reference.python}</small></p><p class="said" data-path="nx">—</p></div>
<div class="answer fnx"><p class="who"><span class="dot"></span>FrankenNetworkX<small>Rust kernel, running here</small></p><p class="said" data-path="fnx">—</p><p class="wline" data-hash>Loading the engine…</p></div>
<div class="answer lex"><p class="who"><span class="dot"></span>A port that breaks ties by name<small>for contrast, computed in JavaScript</small></p><p class="said" data-path="lex">—</p></div>
<div class="answer hashmap"><p class="who"><span class="dot"></span>A port that iterates a hash map<small>for contrast, a fresh hash seed each run</small></p><p class="said" data-path="hashed">—</p></div>
<div class="tally-row"><p><b data-agree="fnx">0</b> of <b data-tried>0</b> orders: FrankenNetworkX agrees</p><p><b data-agree="lex">0</b> of <b data-tried>0</b>: the by-name port agrees</p><p><b data-agree="hashed">0</b> of <b data-tried>0</b>: the hash-map port agrees</p></div>
</div></div>`;
  const rows = battery
    .map(
      (b) =>
        `<tr data-row="${b.id}"><td><code>${escape(b.call)}</code></td><td class="rule">${escape(b.rule)}</td><td class="verdict"><span class="chip wait">waiting</span></td><td class="detail">—</td><td class="us num">—</td></tr>`,
    )
    .join("");
  const table = `<div class="battery"><div class="battery-top"><button type="button" class="btn go sm" data-run>${icon("play")}Run all ${battery.length}</button><p class="battery-sum" data-sum>Each row builds the karate graph in Rust, runs one kernel and compares the answer with NetworkX's.</p></div><div class="tablescroll" tabindex="0"><table class="data"><thead><tr><th>NetworkX call</th><th>Compared on</th><th>Verdict</th><th>What came back</th><th>Kernel</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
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
      `NetworkX ${facts.networkx}'s suite with FrankenNetworkX as the backend (${facts.upstream.date}). Plain NetworkX passes ${n(facts.upstream.plainPassed)} and skips ${facts.upstream.plainSkipped} of the same ${n(tested)}.`,
      blob("artifacts/upstream_suite/ratchet_v1.json"),
      "ratchet_v1.json",
    ],
    [
      `<div class="ev-ring"><svg viewBox="0 0 44 44" aria-hidden="true"><circle class="bg" cx="22" cy="22" r="18"/><circle class="fg" cx="22" cy="22" r="18" pathLength="100"/></svg><span>100%</span></div>`,
      `${n(facts.surface.present)}/${n(facts.surface.applicable)}`,
      "public paths present",
      `Every import and signature in NetworkX ${facts.networkx}, same shape: ${facts.surface.partial} partial, ${facts.surface.missing} missing, ${facts.surface.excluded} excluded with a stated reason. Drift fails the run.`,
      blob("docs/coverage.md"),
      "docs/coverage.md",
    ],
    [
      `<div class="ev-bar" role="img" aria-label="${n(facts.parity.passed)} passed, none failed"><i class="pass" style="flex:1"></i></div><p class="ev-key" aria-hidden="true"><span class="pass">${n(facts.parity.files)} test files</span><span class="fail">${facts.parity.failed} fail</span></p>`,
      n(facts.parity.passed),
      "parity checks pass",
      `Call-by-call comparisons with NetworkX (${facts.parity.date}): values, iteration order, exception classes and message wording.`,
      blob("scripts/run_python_parity_suite.py"),
      "run_python_parity_suite.py",
    ],
    [
      `<div class="ev-dots" role="img" aria-label="${facts.fuzzTargets} fuzz targets">${fuzzDots}</div>`,
      `${facts.fuzzTargets}`,
      "fuzz targets",
      `Parsers and algorithm families. Each quality run replays the saved corpora and fuzzes every target for 10 seconds: ${facts.fuzzExecutions} executions on ${facts.upstream.date}, no failures.`,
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
        "Every corner-to-corner route on this grid takes four steps, so Dijkstra's pick depends on the order the edges went in. Shuffle it: the Rust kernel in this page picks what NetworkX picked.",
      body: figure({
        name: "ties",
        todo: "Shuffle the order the twelve edges are added in.",
        kind: "live",
        body: ties,
        height: [900, 720, 520],
        note: `NetworkX's answers come from 400 seeded shuffles run in CPython ${reference.python} with networkx ${reference.networkx} ([web/tools/reference.py](${blob("web/tools/reference.py")})). Building this page re-runs all 400 through the engine and stops on any disagreement. NetworkX's heap pops equal distances first in, first out, and over those orders it returns each of the six routes.`,
      }),
    }) +
    section({
      id: "battery",
      eyebrow: "Parity, live",
      title: `${battery.length} answers, *checked in your browser*.`,
      kicker:
        "Zachary's karate club: 34 people, 78 weighted friendships. Each row runs one Rust kernel here and compares its answer with NetworkX's, in order wherever NetworkX's has one.",
      body: figure({
        name: "battery",
        todo: "Run the battery and read each verdict.",
        kind: "live",
        body: table,
        height: [1400, 980, 860],
        note: "PageRank agrees to about 10⁻¹⁷, far inside the 10⁻⁶ tolerance both solvers iterate to. Sets are compared as sets where NetworkX returns sets. Times are for the kernel alone, in WebAssembly, in this tab.",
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
      kicker:
        "The strictest check is the one NetworkX wrote for itself, run on every quality pass under a ratchet that fails on any new failure.",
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
    "Every ratio comes from a gated benchmark run in one process, with both outputs checked identical before a clock starts.",
  stats: [
    ["194×", "fastest kernel: closeness centrality"],
    [String(kernels.length), "kernels past the timing gate"],
    [`${jobRange}×`, "sooner, whole jobs from file to result"],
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
    ["21+", "Alternating rounds", "NetworkX 3.6.1 and FrankenNetworkX in one Python process, taking turns.", ""],
    ["≡", "Outputs first", "The complete outputs are compared byte for byte before anything is timed.", "Outputs differ: not timed"],
    ["±2%", "A/A nulls", "Each library is also timed against itself, and the null must stay near 1.0.", "Null drifts: run discarded"],
    ["2×", "Confidence", "A bootstrap interval on the median ratio, with a 2× margin in log space.", "Can't clear it: not published"],
    ["<20%", "A quiet machine", "Every CPU under 20% busy, before and during timing.", "Can't prove it: no number"],
  ];
  const method = `<ol class="gates">${gates
    .map(
      ([big, head, text, fail], i) =>
        `<li class="reveal" style="--i:${i}"><span class="gn">${String(i + 1).padStart(2, "0")}</span><b class="gb">${big}</b><strong>${head}</strong><p>${text}</p>${fail ? `<p class="gf">${icon("cross")}${fail}</p>` : `<p class="gf none">${icon("check")}Every row</p>`}</li>`,
    )
    .join("")}<li class="gout reveal"><span class="gn">${icon("check")}</span><b class="gb">1.3–194×</b><strong>Published</strong><p>Only a row that clears all five gets a number on this page.</p></li></ol>`;
  return (
    chapterOpen(speedCh, chapters.indexOf(speedCh)) +
    section({
      id: "kernels",
      eyebrow: "Kernels",
      title: "Faster where *the work is*.",
      kicker: "Native Rust against live NetworkX: same call, same graph, identical output, then the clock.",
      more: ["Performance, in the guide", "/guide/performance/"],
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
      kicker: `${["Zero", "One", "Two", "Three", "Four", "Five", "Six"][jobs.length]} jobs on slices of SNAP's Astro Physics co-authorship graph: load, clean, analyse, write. Parsing, conversion and output all count.`,
      body: figure({
        name: "jobs",
        todo: "Read across a row to see how each job scales.",
        kind: "measured",
        body: jobTable,
        note: "NetworkX's wall time over FrankenNetworkX's, 21 alternating rounds in one process, outputs byte-identical (2026-07-29). Reproduce with `PYTHONHASHSEED=0 python3 scripts/perf_harness.py realistic-workloads`.",
      }),
    }) +
    section({
      id: "method",
      eyebrow: "Method",
      title: "How a number *gets on this page*.",
      kicker:
        "Every ratio in this chapter cleared all five checks before it was published. A run that can't clear one doesn't get a number.",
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
    "Twelve reference algorithms hash every tie-break they make into a Blake3 fingerprint and count their operations against a closed-form bound. Same graph, same order, same fingerprint.",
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
<dl><div><dt>policy</dt><dd data-w="policy">—</dd></div><div><dt>dominant term</dt><dd data-w="term">—</dd></div><div><dt>n, m</dt><dd data-w="nm">—</dd></div><div><dt>operations</dt><dd data-w="observed">—</dd></div></dl>
<div class="boundbar"><i data-w="bar"></i><span data-w="bound">bound —</span></div>
<p class="hashline"><span class="micro">decision_path_blake3</span><code data-w="hash">—</code></p>
<p class="seedline" data-w="seed"></p></div>
<div class="runs"><div class="btnrow"><button type="button" class="btn go sm" data-again>${icon("redo")}Run again</button><button type="button" class="btn sm" data-shuffle>${icon("shuffle")}Shuffle edge order</button><button type="button" class="btn sm" data-restore>Restore order</button></div><p class="verdictline" data-w="verdict" aria-live="polite"></p><ol class="runlog" data-log></ol></div></div></div>`;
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
      kicker:
        "A seeded graph from FrankenNetworkX's generator, which draws the edges NetworkX draws. Run again: the fingerprint repeats. Shuffle the edge order: it changes.",
      more: ["CGSE, in the guide", "/guide/canonical-graph-semantics-engine-cgse/"],
      body: figure({
        name: "witness",
        todo: "Run it again, then shuffle the edge order.",
        kind: "live",
        body: witness,
        height: [980, 700, 520],
        note: "Matching's fingerprint survives a shuffle: its choices here don't depend on edge order. The bound is the registry's closed form for the algorithm's dominant term; the gate allows twice it for constant factors. A passing bound and a matching hash show the run was deterministic and within its complexity class.",
      }),
    }) +
    section({
      id: "registry",
      eyebrow: "The registry",
      title: "Twelve algorithms, *each with a pinned policy*.",
      kicker:
        "When choices are equally good, each reference kernel follows a pinned policy. Dijkstra's is NetworkX's own: equal distances pop in the order they were pushed.",
      body: figure({
        name: "registry",
        todo: "Each algorithm, coloured by the policy that breaks its ties.",
        body: reg,
        note: "NetworkX's heap carries a push counter as its second key, which is where Dijkstra's policy comes from.",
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
    "Strict mode refuses malformed input and says what was wrong. Hardened mode repairs what it can within fixed limits and writes a record of each repair. Neither guesses silently.",
  stats: [
    [String(facts.fuzzTargets), "fuzz targets, run on every quality pass"],
    ["4.76M", "fuzz executions on 2026-09-24, no failures"],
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
  const parse = `<div class="parse" data-presets="${escape(JSON.stringify(parsePresets))}"><div class="parse-controls"><div><p class="micro">A file</p>${seg(
    "preset",
    "File",
    parsePresets.map((p) => [p.id, p.label] as [string, string]),
    "double",
    "wrap",
  )}</div><div><p class="micro">Mode</p>${seg("mode", "Mode", [["strict", "Strict"], ["hardened", "Hardened"]], "strict")}</div></div>
<div class="parse-body"><label class="editor"><span class="micro" data-format>GraphML</span><textarea spellcheck="false" autocomplete="off" data-text aria-label="The file to read">${escape(parsePresets[0]!.text)}</textarea></label>
<div class="verdict-panel"><div class="outcome" data-outcome aria-live="polite"><p class="micro">Result</p><p class="big">Loading the reader…</p></div><div class="records"><p class="micro">Decision records <span data-recorded></span></p><ol data-records></ol></div></div></div></div>`;
  const gate = `<div class="gate"><div class="gate-controls">${seg("gmode", "Mode", [["strict", "Strict"], ["hardened", "Hardened"]], "strict")}${range("p", "Chance it's incompatible", 0, 1, 0.01, 0.08, "p = 0.08")}</div>
<div class="gate-chart"><svg viewBox="0 0 640 300" role="img" aria-label="Expected loss of allowing, validating and refusing, as the probability of incompatibility rises." data-chart></svg></div>
<div class="gate-out"><p class="micro">Lowest expected loss</p><p class="action" data-action>allow</p><p data-why>Allowing costs p × 100 = 8. Validating costs 25. Refusing costs (1 − p) × 60 = 55.2.</p></div></div>`;
  const hard: [chip: string, head: string, text: string][] = [
    ["#![forbid(unsafe_code)]", "A memory-safe core", "The compiler rejects unsafe code in every crate that parses, stores or computes on a graph."],
    [`${facts.fuzzTargets} targets · 10 s each`, "Fuzzed on every run", `Saved corpora replayed and fresh fuzzing on every quality run: ${facts.fuzzExecutions} executions on ${facts.upstream.date}, without a failure.`],
    ["closed type set", "Typed attributes", "GraphML booleans accept only the forms the format allows, so `0`/`1` never turns into an integer downstream."],
    ["NaN · ±inf", "Non-finite weights", "Go down NetworkX-exact paths in every mode, so NaN behaves as it does in NetworkX."],
    ["≤ 100,000 nodes", "Bounded generators", "Hardened mode clamps generator sizes (20,000 for G(n, p)) and warns. Strict mode builds every size NetworkX builds."],
    ["no deep recursion", "Long paths", "DFS, planarity and transitive closure avoid unbounded recursion, so a very long path can't overflow the stack."],
  ];
  return (
    chapterOpen(safetyCh, chapters.indexOf(safetyCh)) +
    section({
      id: "parse",
      eyebrow: "Two policies",
      title: "The same file, *two answers*.",
      kicker: "FrankenNetworkX's GraphML and GML readers, compiled to WebAssembly. Pick a damaged file and switch modes, or edit the text.",
      more: ["Security doctrine, in the guide", "/guide/security-doctrine/"],
      body: figure({ name: "parse", todo: "Pick a damaged file, then switch modes.", kind: "live", body: parse, height: [1100, 760, 560] }),
    }) +
    section({
      id: "gate",
      eyebrow: "The decision rule",
      title: "Allow, validate or refuse, *by expected loss*.",
      kicker:
        "Given a probability p that an operation is incompatible, fnx-runtime takes the action with the lowest expected loss. A plain add_edge enters at p = 0.08, a self-loop at 0.22.",
      layout: "split",
      body: figure({
        name: "gate",
        todo: "Slide p and watch the cheapest action change.",
        kind: "live",
        body: gate,
        note: "The same arithmetic as `RuntimePolicy::action_for` in crates/fnx-runtime: strict prices a wrong allow at 100, validation at 25 and a wrong refusal at 60; hardened at 120, 30 and 70. An unknown incompatible feature, or a p that isn't a number, refuses outright.",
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
    "A call crosses into Rust through PyO3 with the GIL released, runs on an insertion-ordered graph, and comes back as the type NetworkX would have returned.",
  stats: [
    [String(facts.crates), "crates on crates.io"],
    [n(facts.gilSites), "places the GIL is released"],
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
<dl class="tiles mem"><div><dt>of NetworkX's memory for the same graph, without attributes</dt><dd>0.63×</dd></div><div><dt>copies when a kernel reads your graph: it borrows the Rust graph in place</dt><dd>0</dd></div><div><dt>sort steps to give NetworkX's iteration order</dt><dd>0</dd></div></dl>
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
      kicker: `Six steps from your call to a Python set. The GIL is released at ${facts.gilSites} call sites, so other threads keep running while a kernel works.`,
      more: ["Internals walkthrough", "/guide/internals-walkthrough/"],
      body: figure({ name: "flow", todo: "Step through one call.", kind: "example", body: stepper }),
    }) +
    section({
      id: "layout",
      eyebrow: "Storage",
      title: "Insertion order *is the index*.",
      kicker:
        "Matching NetworkX's iteration order costs nothing: nodes get slots in the order they arrive, and every neighbour row is appended in order.",
      more: ["Memory model, in the guide", "/guide/memory-model-and-data-layout/"],
      body: store,
    }) +
    section({
      id: "crates",
      eyebrow: "The crates",
      title: "Twelve crates, *each with one job*.",
      kicker: "All twelve are on crates.io at 0.4.1, so Rust code can use the graph classes and kernels without Python.",
      body: grid,
    }) +
    chapterClose
  );
}

/* ---------- Close ---------- */
function renderStart() {
  const steps: [string, string, string][] = [
    ["Install", "Prebuilt wheels for Linux (x86_64, aarch64, musl), macOS (Intel and Apple silicon) and Windows. No Rust toolchain.", "pip install franken-networkx\n# with SciPy, for pagerank\npip install 'franken-networkx[all]'"],
    ["Switch on the backend", "Once, at startup. Supported calls go to Rust; the rest stay in NetworkX.", 'import networkx as nx\nnx.config.backend_priority = ["franken_networkx"]'],
    ["Or import it directly", "No conversion on any call. The same names as NetworkX.", "import franken_networkx as fnx\nG = fnx.karate_club_graph()\nfnx.betweenness_centrality(G)"],
  ];
  return `<section class="start" id="start" aria-labelledby="start-title"><div class="lattice" aria-hidden="true"></div><div class="wrap">
<div class="reveal start-head"><p class="kick"><span class="joint on" aria-hidden="true"></span>Version ${facts.version}, Python ${facts.pythonFloor} and up</p><h2 class="d2" id="start-title">${title("Get *started*.")}</h2><p class="lede">Three lines from here to your existing code running on Rust kernels. Parity with NetworkX is the contract, checked on every quality run.</p><div class="cta">${install()}<a class="btn" href="/guide/">${icon("book")}Read the guide</a><a class="btn" href="${repo}">${icon("star")}Star on GitHub</a></div></div>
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
