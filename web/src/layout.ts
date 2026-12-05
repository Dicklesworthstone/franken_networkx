import { facts } from "./data";
import { escape, icon } from "./parts";

export const origin = "https://franken-networkx.com";
/** Where this build is served. Link previews are fetched from here; the canonical address is always `origin`. */
export const host = process.env.SITE_ORIGIN?.replace(/\/$/, "") || origin;
export const repo = "https://github.com/Dicklesworthstone/franken_networkx";
export const pypi = "https://pypi.org/project/franken-networkx/";
export const cratesIo = "https://crates.io/crates/fnx-algorithms";
export const blob = (path: string) => `${repo}/blob/main/${path}`;

/**
 * The mark: a five-node graph with one edge stitched together, in copper. site.js lights the nodes in breadth-first
 * order from the top one as the page scrolls; without scripts it rests unlit.
 */
export const mark = `<svg class="mark" viewBox="0 0 34 30" aria-hidden="true"><path class="e" d="M13 5 5 21M13 5l14 2M5 21l11 5M27 7l3 16M16 26l14-3"/><path class="e stitch" d="M13 5l3 21"/><path class="ticks" d="M11.7 11.6l4.4-.6M12.3 15.8l4.4-.6M12.9 20l4.4-.6"/><circle class="v" data-v="0" cx="5" cy="21" r="2.6"/><circle class="v" data-v="1" cx="13" cy="5" r="2.6"/><circle class="v" data-v="2" cx="27" cy="7" r="2.6"/><circle class="v" data-v="3" cx="30" cy="23" r="2.6"/><circle class="v" data-v="4" cx="16" cy="26" r="2.6"/></svg>`;

export interface Shell {
  title: string;
  path: string;
  body: string;
  description?: string;
  /** The middle of the header: the chapters of the home page, or the site's sections. */
  nav?: string;
  dock?: string;
  head?: string;
  solid?: boolean;
  share: { src: string; wide?: string; alt: string };
  version: (file: string) => string;
}

const DESCRIPTION =
  "NetworkX rebuilt in Rust. Switch it on with one line and your NetworkX calls run on native kernels, with the same answers in the same order, the same exceptions and the same error messages.";

const site = (path: string) =>
  [
    ["/", "Overview"],
    ["/guide/", "Guide"],
    ["/search/", "Search"],
  ]
    .map(
      ([to, label]) =>
        `<a href="${to}"${path === to || (to === "/guide/" && path.startsWith("/guide/")) ? ' aria-current="page"' : ""}><span class="joint" aria-hidden="true"></span>${label}</a>`,
    )
    .join("");

export function shell(o: Shell) {
  const description = o.description ?? DESCRIPTION;
  const full = o.path === "/" ? o.title : `${o.title} · FrankenNetworkX`;
  const meta = [
    `<meta charset="utf-8">`,
    `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">`,
    `<meta name="theme-color" content="#04070d">`,
    `<title>${escape(full)}</title>`,
    `<meta name="description" content="${escape(description)}">`,
    `<link rel="canonical" href="${origin + o.path}">`,
    `<meta property="og:type" content="website">`,
    `<meta property="og:site_name" content="FrankenNetworkX">`,
    `<meta property="og:title" content="${escape(full)}">`,
    `<meta property="og:description" content="${escape(description)}">`,
    `<meta property="og:url" content="${host + o.path}">`,
    `<meta property="og:image" content="${host + o.share.src}">`,
    `<meta property="og:image:type" content="image/jpeg">`,
    `<meta property="og:image:width" content="1200">`,
    `<meta property="og:image:height" content="630">`,
    `<meta property="og:image:alt" content="${escape(o.share.alt)}">`,
    `<meta name="twitter:card" content="summary_large_image">`,
    `<meta name="twitter:title" content="${escape(full)}">`,
    `<meta name="twitter:description" content="${escape(description)}">`,
    `<meta name="twitter:image" content="${host + (o.share.wide ?? o.share.src)}">`,
    `<meta name="twitter:image:alt" content="${escape(o.share.alt)}">`,
    `<link rel="icon" href="/icon.svg" type="image/svg+xml">`,
    `<link rel="preload" href="/fonts/inter-latin.woff2" as="font" type="font/woff2" crossorigin>`,
    `<link rel="stylesheet" href="${o.version("/site.css")}">`,
  ].join("");
  const github = `<a class="btn go sm" href="${repo}">GitHub${icon("out")}</a>`;
  const header = `<header class="top"><div class="bar"><a href="/" class="brand" aria-label="FrankenNetworkX home">${mark}FrankenNetworkX</a><nav class="chapters" aria-label="${o.nav ? "Chapters" : "Site"}">${o.nav ?? site(o.path)}</nav><div class="tools"><a class="find" href="/search/" data-palette aria-label="Search the guide">${icon("search")}<span>Search</span><kbd>/</kbd></a>${o.nav ? `<a class="btn sm guide" href="/guide/">Guide</a>` : ""}${github}<details class="menu"><summary aria-label="Menu">${icon("menu")}</summary><nav aria-label="Menu">${o.nav ? o.nav + site("") : site(o.path)}${github}</nav></details></div></div><span class="progress" aria-hidden="true"><i></i></span></header>`;
  const footer = `<footer class="end"><div class="wrap"><a href="/" class="brand">${mark}FrankenNetworkX</a><span>Version ${facts.version} on PyPI. MIT license with an <a href="${blob("LICENSE")}">OpenAI/Anthropic rider</a>.</span><a href="/guide/">Guide</a><a href="${pypi}">PyPI</a><a href="${cratesIo}">crates.io</a><a href="${repo}">GitHub</a></div></footer>`;
  const classes = [o.solid && "solid", o.dock && "docked"].filter(Boolean).join(" ");
  return `<!doctype html><html lang="en"><head>${meta}${o.head ?? ""}<script type="module" src="${o.version("/site.js")}"></script></head>
<body${classes ? ` class="${classes}"` : ""}><a class="skip" href="#main">Skip to content</a>${header}
<main id="main">${o.body}</main>${footer}${o.dock ? `<nav class="dock" aria-label="Quick navigation"><ul>${o.dock}</ul></nav>` : ""}</body></html>`;
}
