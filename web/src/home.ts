import { chapters, renderChapters } from "./chapters";
import { facts, uses } from "./data";
import { repo } from "./layout";
import { code, copy, escape, icon, install, n, range, seg, title } from "./parts";

export const homeNav = chapters
  .map(
    (c) =>
      `<a href="#${c.id}" data-spy="${c.id}" style="--chapter:${c.colour}"><span class="joint" aria-hidden="true"></span>${c.short}</a>`,
  )
  .join("");

/** Each stat opens the part of the page that shows where it comes from. */
const stats: [big: string, label: string, note: string, to: string][] = [
  [n(facts.upstream.passed), "NetworkX tests pass", `NetworkX ${facts.networkx}'s own suite with FrankenNetworkX as the backend. None fail.`, "#suite"],
  [`${n(facts.surface.present)}/${n(facts.surface.applicable)}`, "public paths present", `Every import and signature in NetworkX ${facts.networkx}, with the same shape.`, "#suite"],
  ["1.3–194×", "faster kernels", "Timed against NetworkX in one process. Race it yourself, live.", "#race"],
  ["400/400", "tie-breaks matched", "Shuffled edge orders, same route as NetworkX. Try it here.", "#ties"],
  [`${facts.witnessAlgorithms}`, "algorithms with receipts", "Each hashes its tie-break decisions into a Blake3 fingerprint.", "#witness"],
];

const hero = (engineKb: string) => `
<section class="hero" aria-labelledby="hero-title" id="fig-hero" data-fig="hero">
<div class="field"><canvas aria-label="A network of about a thousand nodes scattered in space, each linked to its near neighbours. Algorithms chosen below light it up: routes, communities, rankings."></canvas><p class="tip" data-tip hidden></p></div>
<div class="wrap hero-copy"><p class="pill"><span class="joint on" aria-hidden="true"></span>Python graph library<i></i>Rust core<i></i>${facts.version} on PyPI</p>
<h1 class="d1" id="hero-title"><span>NetworkX,</span> <span><em class="g">rebuilt in Rust</em>,</span> <span>tie-breaks and all.</span></h1>
<p class="lede">Install from PyPI, add one line, and the NetworkX calls you already make run on Rust kernels. Same values, same order, same exceptions, same error messages.</p>
<div class="cta">${install()}<a class="btn race-cta" href="#race">${icon("bolt")}Race NetworkX live</a><a class="btn" href="${repo}">${icon("star")}Star on GitHub</a></div></div>
<div class="wrap console-wrap"><div class="console">
<div class="console-algo"><p class="micro">Run it on this graph</p>${seg(
  "algo",
  "Algorithm",
  [
    ["path", "Shortest path"],
    ["louvain", "Communities"],
    ["pagerank", "PageRank"],
    ["betweenness", "Betweenness"],
    ["mst", "Spanning tree"],
    ["cuts", "Cut points"],
  ],
  "path",
)}</div>
<div class="console-dials">${range("nodes", "Nodes", 200, 3000, 100, 1200, "1,200")}<button type="button" class="btn sm" data-new>${icon("redo")}New graph</button></div>
<div class="console-out" aria-live="off"><p class="tally"><b data-out="ms">—</b><span>ms in Rust, in this tab</span></p><p class="console-what" data-out="what">Loading FrankenNetworkX…</p><p class="console-receipt" data-out="receipt"></p></div>
<button type="button" class="console-pause" data-pause aria-label="Pause the animation" aria-pressed="false"><span class="on">${icon("pause")}</span><span class="off">${icon("play")}</span></button></div>
<p class="console-note">Click or tap two nodes to route between them. Every answer comes from FrankenNetworkX's own Rust crates, compiled to WebAssembly (${engineKb} compressed); the Python wheels are built from the same crates.</p></div></section>
<div class="wrap"><ul class="stats">${stats
  .map(([big, label, note, to]) => `<li><a href="${to}"><b>${big}</b><strong>${label}</strong><span>${note}</span></a></li>`)
  .join("")}</ul></div>`;

/** "What changes for you": a job on the left, how it goes today and with FrankenNetworkX on the right. */
const jobsFor = () => {
  const id = (i: number) => `use-${i + 1}`;
  const list = uses
    .map(
      (u, i) =>
        `<button type="button" role="tab" id="tab-${id(i)}" aria-controls="panel-${id(i)}" aria-selected="${i === 0}"><span class="num">${String(i + 1).padStart(2, "0")}</span><span>${escape(u.title)}</span></button>`,
    )
    .join("");
  const panels = uses
    .map(
      (u, i) => `<div class="tabpanel use" role="tabpanel" id="panel-${id(i)}" aria-labelledby="tab-${id(i)}"${i ? " hidden" : ""}>
<h3>${escape(u.title)}</h3><div class="then"><p class="micro">Today</p><p>${copy(u.today)}</p></div>
<div class="now"><p class="micro">With FrankenNetworkX</p><p>${copy(u.now)}</p>${u.code ? code(u.code[0], u.code[1]) : ""}</div>
<p class="proof"><b>${escape(u.big)}</b><span>${escape(u.label)}</span><a href="${u.to[1]}">${escape(u.to[0])}${icon("right")}</a></p></div>`,
    )
    .join("");
  return `<section class="sec uses" id="uses" aria-labelledby="uses-title"><div class="wrap"><div class="sec-head wide reveal"><div><p class="kick small"><span class="joint on" aria-hidden="true"></span>What changes for you</p><h2 class="d3" id="uses-title">${title(`${["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"][uses.length]} jobs it's *built for*.`)}</h2><p class="kicker">Everyday graph work in Python: how it goes today, and how it goes with FrankenNetworkX. Each claim links to the part of this page that shows it.</p></div></div>
<div class="usebox reveal"><div class="useside" data-tabs><div class="tablist uselist" role="tablist" aria-label="Jobs" aria-orientation="vertical">${list}</div><p class="usenote">Every job here runs on one <code>pip install</code>.<br><a href="#lab">See it run live${icon("right")}</a></p></div><div class="usepanels">${panels}</div></div></div></section>`;
};

export const home = (o: { engineKb: string }) => hero(o.engineKb) + jobsFor() + renderChapters();
