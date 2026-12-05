import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import python from "highlight.js/lib/languages/python";
import rust from "highlight.js/lib/languages/rust";
import toml from "highlight.js/lib/languages/ini";
import xml from "highlight.js/lib/languages/xml";

hljs.registerLanguage("python", python);
hljs.registerLanguage("rust", rust);
hljs.registerLanguage("bash", bash);
hljs.registerLanguage("toml", toml);
hljs.registerLanguage("xml", xml);
export { hljs };

export const escape = (s: string) =>
  s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

/** The small tag on a figure. */
export type Kind = "live" | "example" | "recorded" | "measured";
const KIND: Record<Kind, string> = {
  live: "Interactive",
  example: "Worked example",
  recorded: "Recorded output",
  measured: "Measured",
};

export const icon = (name: keyof typeof ICONS) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/>',
  down: '<path d="M12 5v14M6 13l6 6 6-6"/>',
  right: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  left: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  out: '<path d="M8 6h10v10M18 6 6 18"/>',
  star: '<path d="m12 3.6 2.6 5.3 5.8.8-4.2 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  cross: '<path d="M6 6l12 12M18 6 6 18"/>',
  menu: '<path d="M4 8h16M4 16h16"/>',
  home: '<path d="m4 11 8-7 8 7v9H4zM10 20v-6h4v6"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v15H6a2 2 0 0 0-2 2zM4 19a2 2 0 0 0 2 2h13v-3"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
  play: '<path d="M8 5.5v13l10.5-6.5z"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  redo: '<path d="M4 12a8 8 0 1 0 2.6-5.9M4 4v5h5"/>',
  shuffle: '<path d="M16 4h4v4M4 20 20 4M20 16v4h-4M15 15l5 5M4 4l5 5"/>',
  graph: '<circle cx="6" cy="6" r="2.4"/><circle cx="18" cy="8" r="2.4"/><circle cx="9" cy="18" r="2.4"/><path d="M8.2 7.1 15.7 7.6M7 8.3l1.4 7.3M16.6 10l-6 6.3"/>',
  switch: '<path d="M4 8h13l-3-3M20 16H7l3 3"/>',
  equal: '<path d="M5 9h14M5 15h14"/>',
  bolt: '<path d="m13 2-7 11h5l-1 9 8-12h-5.5z"/>',
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6"/>',
  shield: '<path d="M12 3 5 6v6c0 4.4 3 7.6 7 9 4-1.4 7-4.6 7-9V6z"/><path d="m9 12 2 2 4-4"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
  python: '<path d="M12 3c-4 0-4 1.6-4 3v2h4v1H6c-2 0-3 1.4-3 4s1 4 3 4h2v-2.5c0-1.6 1.3-2.5 3-2.5h4c1.4 0 2.5-1 2.5-2.4V6c0-1.6-1.6-3-5.5-3z"/><path d="M12 21c4 0 4-1.6 4-3v-2h-4v-1h6c2 0 3-1.4 3-4s-1-4-3-4h-2"/>',
  terminal: '<path d="m5 8 4 4-4 4M12 17h7"/>',
} as const;

/** A heading with one phrase picked out: `Same answers, *same order*.` */
export const title = (s: string) => escape(s).replace(/\*(.+?)\*/g, '<em class="g">$1</em>');

/** Inline copy: `code`, **bold** and [links](url). The text is ours, and is escaped all the same. */
export const copy = (s: string) =>
  escape(s)
    .replace(/`(.+?)`/g, "<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\[(.+?)\]\((.+?)\)/g, (_, text, to) => `<a class="txt" href="${to}">${text}</a>`);

export interface Chapter {
  id: string;
  label: string;
  short: string;
  icon: keyof typeof ICONS;
  colour: string;
  title: string;
  thesis: string;
  /** Three numbers the chapter stands on, shown under its thesis: the figure, then what it counts. */
  stats: [big: string, label: string][];
  sections: [id: string, label: string][];
}

/**
 * Each chapter opener's motif: a small random geometric graph, drawn when the page is built, with the shortest route
 * between its two farthest-apart nodes lit in the chapter's colour. Decoration, so it is hidden from assistive tech.
 */
export function constellation(seed: number) {
  let a = seed >>> 0;
  const draw = () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const W = 520;
  const H = 360;
  const pts: [number, number][] = [];
  for (let k = 0; pts.length < 40 && k < 4000; k++) {
    const p: [number, number] = [20 + draw() * (W - 40), 20 + draw() * (H - 40)];
    if (pts.every(([x, y]) => Math.hypot(x - p[0], y - p[1]) > 44)) pts.push(p);
  }
  const R = 96;
  const adj: number[][] = pts.map(() => []);
  const edges: [number, number][] = [];
  pts.forEach((p, i) =>
    pts.forEach((q, j) => {
      if (j > i && Math.hypot(p[0] - q[0], p[1] - q[1]) < R) edges.push([i, j]), adj[i]!.push(j), adj[j]!.push(i);
    }),
  );
  // Dijkstra by length from the leftmost node, then the route to the rightmost node it can reach.
  const from = pts.reduce((b, p, i) => (p[0] < pts[b]![0] ? i : b), 0);
  const dist = pts.map(() => Infinity);
  const prev = pts.map(() => -1);
  const done = new Set<number>();
  dist[from] = 0;
  while (done.size < pts.length) {
    let u = -1;
    for (let i = 0; i < pts.length; i++) if (!done.has(i) && (u < 0 || dist[i]! < dist[u]!)) u = i;
    if (u < 0 || dist[u] === Infinity) break;
    done.add(u);
    for (const v of adj[u]!) {
      const d = dist[u]! + Math.hypot(pts[u]![0] - pts[v]![0], pts[u]![1] - pts[v]![1]);
      if (d < dist[v]!) (dist[v] = d), (prev[v] = u);
    }
  }
  const to = pts.reduce((b, p, i) => (dist[i]! < Infinity && p[0] > pts[b]![0] ? i : b), from);
  const route: number[] = [];
  for (let v = to; v >= 0; v = prev[v]!) route.unshift(v);
  const on = new Set(route);
  const f = (n: number) => n.toFixed(1);
  return `<svg class="motif reveal" viewBox="0 0 ${W} ${H}" aria-hidden="true" focusable="false"><path class="e" d="${edges
    .map(([i, j]) => `M${f(pts[i]![0])} ${f(pts[i]![1])}L${f(pts[j]![0])} ${f(pts[j]![1])}`)
    .join("")}"/>${
    route.length > 1 && route[0] === from
      ? `<path class="route" pathLength="1" d="${route.map((v, k) => `${k ? "L" : "M"}${f(pts[v]![0])} ${f(pts[v]![1])}`).join("")}"/>`
      : ""
  }${pts.map(([x, y], i) => `<circle class="${on.has(i) ? "v on" : "v"}" cx="${f(x)}" cy="${f(y)}" r="${on.has(i) ? 3.6 : 2.3}"/>`).join("")}</svg>`;
}

/** A stable seed from the chapter's id, so each motif is the same on every build. */
export const seedOf = (id: string) => [...id].reduce((h, ch) => Math.imul(h ^ ch.charCodeAt(0), 16777619) >>> 0, 2166136261);
/** A chapter's opening: its number as a large outline over its motif, the thesis, and the numbers it stands on. */
export const chapterOpen = (c: Chapter, index: number) => {
  const num = String(index + 1).padStart(2, "0");
  return `
<div class="chapter" data-chapter="${c.id}" style="--chapter:${c.colour}">
<section class="opener" aria-labelledby="${c.id}-title"><div class="wrap" id="${c.id}"><div class="numeral" aria-hidden="true">${constellation(seedOf(c.id))}<span>${num}</span></div><div class="opener-copy reveal">
<p class="kick"><span class="joint on" aria-hidden="true"></span><span class="kn">${num}</span>${escape(c.label)}</p>
<h2 class="d2" id="${c.id}-title">${title(c.title)}</h2><p class="lede">${copy(c.thesis)}</p>
<dl class="opener-stats">${c.stats.map(([big, label]) => `<div><dt>${escape(label)}</dt><dd>${escape(big)}</dd></div>`).join("")}</dl>
<ul class="opener-index">${c.sections.map(([id, label]) => `<li><a href="#${id}">${escape(label)}</a></li>`).join("")}</ul></div></div></section>`;
};
export const chapterClose = "</div>";

export function section(o: {
  id: string;
  eyebrow: string;
  title: string;
  kicker?: string;
  /** A link onward: what it says and where it goes. */
  more?: [text: string, href: string];
  body: string;
  layout?: "wide" | "split";
}) {
  const head = `<p class="kick small"><span class="joint on" aria-hidden="true"></span>${escape(o.eyebrow)}</p><h3 class="d3" id="${o.id}-title">${title(o.title)}</h3>`;
  const more = o.more ? `<a class="more" href="${o.more[1]}">${escape(o.more[0])}${icon("right")}</a>` : "";
  const kicker = o.kicker ? `<p class="kicker">${copy(o.kicker)}</p>` : "";
  return o.layout === "split"
    ? `<section class="sec split" id="${o.id}" aria-labelledby="${o.id}-title"><div class="wrap split-grid"><div class="sec-head reveal">${head}${kicker}${more}</div><div class="sec-body">${o.body}</div></div></section>`
    : `<section class="sec" id="${o.id}" aria-labelledby="${o.id}-title"><div class="wrap"><div class="sec-head wide reveal"><div>${head}${kicker}</div>${more}</div><div class="sec-body">${o.body}</div></div></section>`;
}

/** A figure: one line that says what to do with it, the thing itself, and a footnote where one helps. */
export function figure(o: { name: string; todo: string; kind?: Kind; note?: string; body: string; className?: string; height?: [number, number, number] }) {
  const room = o.height ? ` style="--hp:${o.height[0]}px;--ht:${o.height[1]}px;--hd:${o.height[2]}px"` : "";
  return `<figure class="fig reveal ${o.className ?? ""}" id="fig-${o.name}" data-fig="${o.name}">
<header class="fig-head"><p class="todo">${escape(o.todo)}</p>${o.kind ? `<span class="tagged ${o.kind}">${KIND[o.kind]}</span>` : ""}</header>
<div class="fig-body"${room}>${o.body}</div>${o.note ? `<figcaption class="fig-foot">${copy(o.note)}</figcaption>` : ""}</figure>`;
}

export const seg = (name: string, label: string, options: [value: string, text: string][], on: string, className = "") =>
  `<div class="seg ${className}" role="group" aria-label="${escape(label)}" data-seg="${name}">${options
    .map(([v, text]) => `<button type="button" data-v="${v}" aria-pressed="${v === on}">${escape(text)}</button>`)
    .join("")}</div>`;

export const range = (name: string, label: string, min: number, max: number, step: number, value: number, shown: string) =>
  `<label class="range" data-range="${name}"><span><b>${escape(label)}</b><output aria-live="off">${escape(shown)}</output></span><input type="range" aria-label="${escape(label)}" min="${min}" max="${max}" step="${step}" value="${value}" style="--p:${((value - min) / (max - min)) * 100}%"></label>`;

/** Code, highlighted when the page is built, with a copy button that site.js reveals. */
export function code(source: string, lang = "python", className = "") {
  const html = hljs.highlight(source, { language: lang }).value;
  // tabindex: a block wider than its box scrolls, and keyboard users need to be able to scroll it.
  return `<div class="code ${className}"><pre class="block" tabindex="0"><code class="lang-${lang}">${html}</code></pre><button type="button" class="copy" hidden>Copy</button></div>`;
}

export const install = (cmd = "pip install franken-networkx") =>
  `<button type="button" class="install" data-copy="${escape(cmd)}" aria-label="Copy the install command: ${escape(cmd)}"><span class="dollar" aria-hidden="true">$</span><span>${escape(cmd)}</span><span class="state">${icon("copy")}<span>Copy</span></span></button>`;

/** A number with thousands separators, as the README writes them. */
export const n = (v: number) => v.toLocaleString("en-US");
