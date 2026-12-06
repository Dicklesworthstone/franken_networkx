/**
 * The guide: the repository README, split at its second-level headings into pages that can be read, linked and
 * searched one at a time. Nothing is rewritten except links, which point at the page that holds a heading, or at
 * GitHub for files in the repository.
 */
import MarkdownIt from "markdown-it";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { blob, repo } from "./layout";
import { escape, hljs, icon } from "./parts";

const root = resolve(import.meta.dir, "../..");
const source = readFileSync(join(root, "README.md"), "utf8");

/** GitHub's heading anchors: lower case, punctuation dropped, spaces to hyphens. */
export const anchor = (text: string) =>
  text
    .toLowerCase()
    .replace(/<[^>]+>/g, "")
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .trim()
    .replace(/\s/g, "-");
const slug = (text: string) => anchor(text).replace(/-+/g, "-").replace(/^-|-$/g, "");

const SHELVES: [name: string, blurb: string, titles: string[]][] = [
  [
    "Start here",
    "What it is, how to switch, and when it's the right tool.",
    ["TL;DR", "Why a Port, Not a Wrapper?", "Two Ways to Use It", "Quick Start", "Tutorial: A Complete Graph Analysis", "Migration From NetworkX: Patterns", "When to Use FrankenNetworkX (and When Not To)", "Cookbook", "FAQ"],
  ],
  [
    "How it works",
    "From the Python call to the Rust kernel and back.",
    [
      "Design Principles",
      "Graph Types",
      "Architecture",
      "Canonical Graph Semantics Engine (CGSE)",
      "How a Call Flows Through the System",
      "NetworkX Backend Protocol Primer",
      "Internals Walkthrough",
      "Memory Model and Data Layout",
      "Working With Attributes",
      "Algorithm Implementation Notes",
    ],
  ],
  [
    "Evidence",
    "How parity, speed and safety are checked, and what the checks cover.",
    ["Compatibility Doctrine", "The Audit-Ledger System", "Quality Gates", "Testing", "Performance", "Security Doctrine", "Threat Model", "Durability: RaptorQ Everywhere", "Observability"],
  ],
  [
    "In production",
    "Deploying it, debugging it, and writing code that runs on either library.",
    [
      "Production Deployment Notes",
      "Advanced Topics",
      "Reproducibility Recipe",
      "Environment Variables",
      "Troubleshooting",
      "Common Pitfalls",
      "Style Guide for Code That Uses fnx",
      "Real-World Use Cases",
      "Development",
    ],
  ],
  [
    "Reference",
    "Catalogues, the roadmap, the glossary and the reading list.",
    [
      "Algorithm Catalog",
      "Examples",
      "Documentation",
      "Limitations",
      "Roadmap",
      "Glossary",
      "Citations and Algorithm References",
      "References and Inspiration",
      "Project Layout",
      "About Contributions",
      "License",
    ],
  ],
];

export interface Page {
  title: string;
  slug: string;
  url: string;
  shelf: string;
  markdown: string;
  html: string;
  summary: string;
  words: number;
  heads: { id: string; text: string; level: number }[];
}

/* ---------- Split ---------- */
const lines = source.split("\n");
const parts: { title: string; body: string[] }[] = [];
/** What comes before the first section: the README's own introduction. */
const preamble: string[] = [];
let fenced = false;
for (const line of lines) {
  if (/^\s*```/.test(line)) fenced = !fenced;
  const h2 = !fenced && line.match(/^## (.+)$/);
  if (h2) parts.push({ title: h2[1]!.trim(), body: [] });
  else (parts.at(-1)?.body ?? preamble).push(line);
}
// The introduction opens the first page, without the title, the illustration, the badges and the closing rule.
const intro = preamble
  .join("\n")
  .replace(/^# .*$/m, "")
  .replace(/<div[^>]*>[\s\S]*?<\/div>/g, "")
  .replace(/\n---\s*$/, "")
  .trim();
if (intro && parts[0]) parts[0].body.unshift(intro, "");
const shelfOf = new Map(SHELVES.flatMap(([name, , titles]) => titles.map((t) => [t, name] as const)));
for (const p of parts) if (!shelfOf.has(p.title)) throw Error(`README section "${p.title}" has no shelf in src/guide.ts`);

/** Which page holds each heading anchor, so README links like #quality-gates can be followed. */
const home = new Map<string, string>();
for (const p of parts) {
  const url = `/guide/${slug(p.title)}/`;
  home.set(anchor(p.title), url);
  let inFence = false;
  for (const line of p.body) {
    if (/^\s*```/.test(line)) inFence = !inFence;
    const h = !inFence && line.match(/^#{3,5} (.+)$/);
    if (h) home.set(anchor(h[1]!), url + "#" + anchor(h[1]!));
  }
}

/* ---------- Summaries: a page's description, for search results, cards and link previews ---------- */
/** Pages that open with a diagram, a table or a list, described by hand. Each must still be a README section. */
const WRITTEN: Record<string, string> = {
  "TL;DR":
    "A Rust port of NetworkX: use it on its own with the API you know, or switch it on as NetworkX's backend, and get NetworkX's answers, order and errors from native kernels.",
  "Quick Start": "Install from PyPI, run an algorithm, switch NetworkX's backend on, and round-trip a graph through a file.",
  Architecture: "The layers from the Python package down to the twelve Rust crates in one diagram, then what each crate does.",
  "Advanced Topics":
    "Dispatching graphs other libraries hand you, converting back to NetworkX, witness ledger artifacts, the runtime policy in Rust, and thread safety.",
  Examples: "The example scripts in the repository and what each one shows.",
  Documentation: "The documentation pages in docs/ and who each one is for.",
  Glossary: "The project's terms defined: CGSE, complexity witnesses, strict and hardened modes, the conformance harness and more.",
  "References and Inspiration": "The libraries, papers and specifications the project builds on, from NetworkX and PyO3 to RaptorQ and VF2++.",
  "Project Layout": "Where everything lives in the repository: the workspace, the twelve crates, the Python package, the tests and the scripts.",
};
for (const title of Object.keys(WRITTEN)) if (!parts.some((p) => p.title === title)) throw Error(`src/guide.ts describes "${title}", which is no longer a README section`);

const plain = (s: string) =>
  s
    .replace(/^>\s?/gm, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[`*]/g, "")
    .replace(/\s+/g, " ")
    .trim();
/** Lowercases a plain capitalised first word, and leaves names like RuntimePolicy or Strict/Hardened alone. */
const lower = (s: string) => (/^[A-Z][a-z]+[\s-]/.test(s) ? s[0]!.toLowerCase() + s.slice(1) : s);
/**
 * The first paragraph of prose. A paragraph that only introduces a list ("The project defends against:") is
 * finished from the list, by its bold labels where it has them; one that introduces code or a table ends at its
 * last full sentence. A page with no prose at all is described in WRITTEN, or by its headings.
 */
function summarise(title: string, markdown: string, heads: { text: string; level: number }[]) {
  if (WRITTEN[title]) return WRITTEN[title];
  // Fenced code can hold blank lines, so it goes before the text is cut into blocks.
  const blocks = markdown
    .replace(/```[\s\S]*?```/g, "\n\n```\n\n")
    .replace(/<!--[\s\S]*?-->/g, "")
    .split(/\n\s*\n/)
    .map((b) => b.trim())
    .filter(Boolean);
  const at = blocks.findIndex((b) => !/^(```|\||<|#|-|\d+\.|!\[)/.test(b));
  let text = at < 0 ? "" : plain(blocks[at]!);
  if (text.endsWith(":")) {
    const earlier = text.slice(0, -1).match(/^(.*[.!?])\s/);
    const next = blocks[at + 1] ?? "";
    const items = /^(-|\d+\.)\s/.test(next) ? next.split("\n").filter((l) => /^\s*(-|\d+\.)\s/.test(l)) : [];
    if (earlier) text = earlier[1]!;
    else if (items.length) {
      const labels = items.map((l) => l.match(/^\s*(?:-|\d+\.)\s+\*\*(.+?)\*\*/)?.[1]).filter((l): l is string => !!l);
      // Bold labels that read as prose finish the sentence; a short lead-in ("Use it when:") takes the first item.
      text =
        labels.length >= 2 && labels.every((l) => /\s/.test(plain(l)))
          ? `${text} ${labels.slice(0, 3).map((l) => lower(plain(l).replace(/[.:]$/, ""))).join("; ")}.`
          : text.length <= 30
            ? `${text.slice(0, -1)} ${lower(plain(items[0]!.replace(/^\s*(-|\d+\.)\s+/, "")))}`
            : `${text.slice(0, -1)}.`;
    } else text = `${text.slice(0, -1)}.`;
  }
  const sections = heads.filter((h) => h.level === 3);
  if (!text && sections.length) text = `${sections.slice(0, 4).map((h, i) => (i ? lower(h.text) : h.text)).join(", ")}.`;
  return text.length <= 240 ? text : `${text.slice(0, 238).replace(/\s+\S*$/, "")}…`;
}

/* ---------- Render ---------- */
const md = new MarkdownIt({
  html: true,
  linkify: false,
  typographer: false,
  highlight(code, info) {
    const lang = info.split(/\s+/)[0]?.toLowerCase() || "";
    const known = lang === "toml" ? "toml" : lang === "sh" || lang === "shell" ? "bash" : lang;
    const body = hljs.getLanguage(known) ? hljs.highlight(code, { language: known }).value : escape(code);
    return `<pre tabindex="0"><code class="lang-${escape(lang || "text")}">${body}</code></pre>`;
  },
});
md.renderer.rules.fence = ((fence) => (tokens, idx, options, env, self) => {
  const html = fence!(tokens, idx, options, env, self);
  return `<div class="code">${html}<button type="button" class="copy" hidden>Copy</button></div>`;
})(md.renderer.rules.fence);
md.renderer.rules.table_open = () => `<div class="tablewrap"><div class="tablescroll" tabindex="0"><table>`;
md.renderer.rules.table_close = () => `</table></div></div>`;
md.renderer.rules.html_block = (tokens, idx) => tokens[idx]!.content.replace(/<!--[\s\S]*?-->/g, "");

/** Where a README link goes on this site. */
function relink(href: string, here: string): string {
  if (/^(https?:|mailto:)/.test(href)) return href;
  if (href.startsWith("#")) {
    const id = href.slice(1);
    const target = home.get(id) ?? home.get(id.replace(/-+/g, "-")) ?? [...home].find(([k]) => k.replace(/-+/g, "-") === id.replace(/-+/g, "-"))?.[1];
    if (!target) throw Error(`README link ${href} names no heading`);
    return target.startsWith(here) ? target.slice(here.length) || "#" : target;
  }
  const clean = href.replace(/^\.\//, "");
  return clean.endsWith("/") ? `${repo}/tree/main/${clean}` : blob(clean);
}

function render(p: (typeof parts)[number]): Page {
  const url = `/guide/${slug(p.title)}/`;
  const markdown = p.body.join("\n").trim();
  const tokens = md.parse(markdown, {});
  const heads: Page["heads"] = [];
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i]!;
    if (t.type === "heading_open") {
      const text = tokens[i + 1]!.content;
      const id = anchor(text);
      t.attrSet("id", id);
      heads.push({ id, text: text.replace(/`/g, ""), level: Number(t.tag.slice(1)) });
    }
    if (t.type === "inline")
      for (const c of t.children ?? []) if (c.type === "link_open") c.attrSet("href", relink(String(c.attrGet("href") ?? ""), url));
  }
  // Second-level headings inside a page are the README's third level.
  let html = md.renderer.render(tokens, md.options, {});
  html = html.replace(/<h([3-5]) id="([^"]+)">/g, (_, l, id) => `<h${Number(l) - 1} id="${id}"><a class="anchor" href="#${id}" aria-label="Link to this heading"></a>`);
  html = html.replace(/<\/h([3-5])>/g, (_, l) => `</h${Number(l) - 1}>`);
  const text = markdown.replace(/```[\s\S]*?```/g, "").replace(/[#*`|>[\]()_-]/g, " ");
  return {
    title: p.title,
    slug: slug(p.title),
    url,
    shelf: shelfOf.get(p.title)!,
    markdown,
    html,
    summary: summarise(p.title, markdown, heads),
    words: text.split(/\s+/).filter(Boolean).length,
    heads: heads.filter((h) => h.level === 3),
  };
}

export const pages: Page[] = parts.map(render);
export const shelves = SHELVES.map(([name, blurb]) => ({ name, blurb, pages: pages.filter((p) => p.shelf === name) }));
/** Reading order: shelf by shelf. */
export const ordered = shelves.flatMap((s) => s.pages);

/* ---------- Pages ---------- */
const minutes = (w: number) => Math.max(1, Math.round(w / 230));

export function reader(p: Page) {
  const i = ordered.indexOf(p);
  const prev = ordered[i - 1];
  const next = ordered[i + 1];
  const shelf = shelves.find((s) => s.name === p.shelf)!;
  const toc = p.heads.map((h) => `<a href="#${h.id}">${escape(h.text)}</a>`).join("");
  const part = `<aside class="rail part" aria-label="Other pages in ${escape(shelf.name)}"><p class="micro">${escape(shelf.name)}</p><nav aria-label="${escape(shelf.name)}">${shelf.pages
    .map((q) => `<a href="${q.url}"${q === p ? ' aria-current="page"' : ""}>${escape(q.title)}</a>`)
    .join("")}</nav></aside>`;
  const pager = `<nav class="pager" aria-label="Pages">${prev ? `<a class="prev" href="${prev.url}"><small>Previous</small><strong>${escape(prev.title)}</strong></a>` : "<span></span>"}${
    next ? `<a class="next" href="${next.url}"><small>Next</small><strong>${escape(next.title)}</strong></a>` : ""
  }</nav>`;
  return `<div class="reader">${part}<article class="reading" data-pagefind-body><header><p class="crumbs"><a href="/guide/">Guide</a><span>/</span><span>${escape(shelf.name)}</span></p><h1 data-pagefind-meta="title">${escape(p.title)}</h1><p class="facts"><span><b>${minutes(p.words)} min</b> read</span><span>From the <a href="${blob("README.md")}#${anchor(p.title)}">README</a></span></p></header>${
    toc ? `<details class="inline-toc"><summary>On this page <small>${p.heads.length}</small></summary><div>${toc}</div></details>` : ""
  }<div class="prose">${p.html}</div>${pager}</article>${toc ? `<aside class="rail toc" aria-label="Headings on this page"><p class="micro">On this page</p><nav aria-label="On this page">${toc}</nav></aside>` : ""}</div>`;
}

export function dock(p: Page) {
  const i = ordered.indexOf(p);
  const prev = ordered[i - 1];
  const next = ordered[i + 1];
  const item = (href: string | undefined, label: string, ic: Parameters<typeof icon>[0], extra = "") =>
    `<li><a href="${href ?? "#"}"${href ? "" : ' aria-disabled="true"'}${extra}>${icon(ic)}${label}</a></li>`;
  return [
    item("/guide/", "Guide", "book"),
    `<li><button type="button" data-sheet>${icon("list")}Contents</button></li>`,
    item(prev?.url, "Previous", "left"),
    item(next?.url, "Next", "right"),
  ].join("");
}

export function library() {
  const total = pages.reduce((s, p) => s + p.words, 0);
  return `<section class="lib-head"><div class="lattice" aria-hidden="true"></div><div class="wrap"><p class="kick"><span class="joint on" aria-hidden="true"></span>${pages.length} pages · about ${(Math.round(total / 1000) * 1000).toLocaleString("en-US")} words</p><h1 class="d2">The <em class="g">guide</em>.</h1><p class="lede">The project's README, split into pages you can read, link and search one at a time: installing and switching, how a call reaches Rust, how parity and speed are checked, running it in production, and the full reference.</p><div class="cta"><a class="btn go" href="${ordered[0]!.url}">Start with the TL;DR${icon("right")}</a><a class="btn" href="/search/" data-palette>${icon("search")}Search it</a></div></div></section>
<div class="wrap"><label class="filter" data-filter hidden>${icon("search")}<input type="search" placeholder="Filter the pages" aria-label="Filter the pages"><output>${pages.length}</output></label>${shelves
    .map(
      (s) =>
        `<section class="shelf" aria-labelledby="shelf-${slug(s.name)}"><header><h2 id="shelf-${slug(s.name)}">${escape(s.name)}</h2><span>${escape(s.blurb)}</span></header><div class="cards">${s.pages
          .map(
            (p) =>
              `<a class="card" href="${p.url}"><span class="row"><b>${escape(s.name)}</b><span>${minutes(p.words)} min</span></span><strong>${escape(p.title)}</strong><p>${escape(p.summary)}</p></a>`,
          )
          .join("")}</div></section>`,
    )
    .join("")}</div><div class="wrap" style="height:5rem"></div>`;
}

export const search = `<div class="wrap searchpage"><p class="kick"><span class="joint on" aria-hidden="true"></span>Search</p><h1 class="d2">Search <em class="g">the guide</em>.</h1><form role="search"><label class="q">${icon("search")}<input id="query" type="search" placeholder="backend_priority, tie-break, GraphML…" aria-label="Search the guide" autocomplete="off" spellcheck="false"></label><small>Every page of the README. Press / anywhere on the site to search.</small></form><p id="status" role="status"></p><div id="results"></div></div>`;

export const missing = `<section class="missing"><div class="lattice" aria-hidden="true"></div><div class="wrap"><p class="kick"><span class="joint on" aria-hidden="true"></span>404</p><h1 class="d2">No node <em class="g">at that address</em>.</h1><p class="lede">There's no path from here to the page you asked for. The guide or a search will get you closer.</p><div class="cta"><a class="btn go" href="/">${icon("home")}Overview</a><a class="btn" href="/guide/">${icon("book")}The guide</a><a class="btn" href="/search/" data-palette>${icon("search")}Search</a></div></div></section>`;

/** What the search palette can jump to without reading the index: every page and heading. */
export const jumps = pages.flatMap((p) => [[p.title, p.shelf, p.url], ...p.heads.map((h) => [h.text, p.title, `${p.url}#${h.id}`])]);
