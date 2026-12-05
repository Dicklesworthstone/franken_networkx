/**
 * Link-preview cards: one designed card per page, rendered by `bun run stills` in Chrome at 1200 × 630 (Open Graph)
 * and 1200 × 600 (X). Every card says which page it previews; the home page's carries the headline and three of
 * the numbers the page proves. Each card's content is hashed into media/share/cards.json, so the build can tell
 * when a card no longer matches its page.
 */
import { facts } from "./data";
import { ordered, pages, shelves } from "./guide";
import { mark } from "./layout";
import { constellation, escape, n, seedOf } from "./parts";

export interface Card {
  /** File stem under media/share: `<name>.jpg` and `<name>-wide.jpg`. */
  name: string;
  /** The page the card previews. */
  path: string;
  kind: "home" | "library" | "page";
  title: string;
  colour: string;
  alt: string;
  kicker?: string;
  summary?: string;
  /** The large outlined numeral: the page's place in reading order. */
  numeral?: string;
}

export const SHELF_COLOUR: Record<string, string> = {
  "Start here": "#5cc8ff",
  "How it works": "#ab9dff",
  Evidence: "#4fe3c1",
  "In production": "#ff8f57",
  Reference: "#f2c94c",
};

/** The first sentence of a page's opening paragraph, cut at a word if it runs long. */
function firstSentence(text: string) {
  const sentence = text.match(/^(.{40,}?[.!?])(\s|$)/)?.[1] ?? text;
  if (sentence.length <= 170) return sentence;
  return `${sentence.slice(0, 168).replace(/\s+\S*$/, "")}…`;
}

export function cards(): Card[] {
  const home: Card = {
    name: "home",
    path: "/",
    kind: "home",
    title: "NetworkX, rebuilt in Rust, tie-breaks and all.",
    colour: "#5cc8ff",
    alt: `FrankenNetworkX: NetworkX, rebuilt in Rust, tie-breaks and all. A network with one route lit across it, and three numbers: ${n(facts.upstream.passed)} NetworkX tests pass, 400 of 400 tie-breaks match NetworkX, kernels 1.3 to 194 times faster.`,
  };
  const library: Card = {
    name: "guide",
    path: "/guide/",
    kind: "library",
    title: "The guide.",
    colour: "#5cc8ff",
    kicker: "Guide",
    summary: `The FrankenNetworkX README, split into ${pages.length} pages you can read, link and search.`,
    numeral: String(pages.length),
    alt: `The FrankenNetworkX guide: the README in ${pages.length} pages, on ${shelves.length} shelves.`,
  };
  const each = ordered.map((p, i): Card => {
    const summary = firstSentence(p.summary);
    return {
      name: `g-${p.slug}`,
      path: p.url,
      kind: "page",
      title: p.title,
      colour: SHELF_COLOUR[p.shelf] ?? "#5cc8ff",
      kicker: p.shelf,
      summary,
      numeral: String(i + 1).padStart(2, "0"),
      alt: `${p.title}, a page of the FrankenNetworkX guide (${p.shelf}). ${summary}`,
    };
  });
  return [home, library, ...each];
}

/** What a card is drawn from, for the manifest: the card's fields and this file's own source. */
export const cardKey = (c: Card, template: string) => Bun.hash(JSON.stringify(c) + template).toString(16);

/* ---------- The home card's network: a random geometric graph with one shortest route lit ---------- */
function network(seed: number, W: number, H: number) {
  let a = seed >>> 0;
  const draw = () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const pts: [number, number][] = [];
  for (let k = 0; pts.length < 150 && k < 20000; k++) {
    const p: [number, number] = [10 + draw() * (W - 20), 10 + draw() * (H - 20)];
    if (pts.every(([x, y]) => Math.hypot(x - p[0], y - p[1]) > 40)) pts.push(p);
  }
  const R = 78;
  const adj: number[][] = pts.map(() => []);
  const edges: [number, number][] = [];
  pts.forEach((p, i) =>
    pts.forEach((q, j) => {
      if (j > i && Math.hypot(p[0] - q[0], p[1] - q[1]) < R) edges.push([i, j]), adj[i]!.push(j), adj[j]!.push(i);
    }),
  );
  const nearest = (x: number, y: number) => pts.reduce((b, p, i) => (Math.hypot(p[0] - x, p[1] - y) < Math.hypot(pts[b]![0] - x, pts[b]![1] - y) ? i : b), 0);
  const from = nearest(W * 0.4, H * 0.64);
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
  // The reachable node nearest the upper right, inside the frame and below the address.
  const goal = [W * 0.9, H * 0.2] as const;
  const to = pts.reduce(
    (b, p, i) => (dist[i]! < Infinity && Math.hypot(p[0] - goal[0], p[1] - goal[1]) < Math.hypot(pts[b]![0] - goal[0], pts[b]![1] - goal[1]) ? i : b),
    from,
  );
  const route: number[] = [];
  for (let v = to; v >= 0; v = prev[v]!) route.unshift(v);
  return { pts, edges, route };
}

function homeArt(W: number, H: number) {
  const { pts, edges, route } = network(seedOf("franken-networkx.com"), W, H);
  const on = new Set(route);
  const f = (v: number) => v.toFixed(1);
  const near = new Set(route.flatMap((v) => edges.filter(([i, j]) => i === v || j === v).flatMap(([i, j]) => [i, j])));
  return `<svg class="net" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}"><defs><linearGradient id="route" gradientUnits="userSpaceOnUse" x1="0" y1="${H}" x2="${W}" y2="0"><stop offset="0" stop-color="#78d3ff"/><stop offset="0.55" stop-color="#9d9cf0"/><stop offset="1" stop-color="#ff9a62"/></linearGradient></defs>
<path class="e" d="${edges.map(([i, j]) => `M${f(pts[i]![0])} ${f(pts[i]![1])}L${f(pts[j]![0])} ${f(pts[j]![1])}`).join("")}"/>
<path class="glow" d="${route.map((v, k) => `${k ? "L" : "M"}${f(pts[v]![0])} ${f(pts[v]![1])}`).join("")}"/>
<path class="route" d="${route.map((v, k) => `${k ? "L" : "M"}${f(pts[v]![0])} ${f(pts[v]![1])}`).join("")}"/>
${pts.map(([x, y], i) => `<circle class="${on.has(i) ? "v on" : near.has(i) ? "v near" : "v"}" cx="${f(x)}" cy="${f(y)}" r="${on.has(i) ? 5 : 3}"/>`).join("")}
<circle class="end" cx="${f(pts[route[0]!]![0])}" cy="${f(pts[route[0]!]![1])}" r="11"/><circle class="end far" cx="${f(pts[route.at(-1)!]![0])}" cy="${f(pts[route.at(-1)!]![1])}" r="11"/></svg>`;
}

const CSS = `
@font-face{font-family:Inter;src:url(/fonts/inter-latin.woff2) format("woff2");font-weight:100 900;font-display:block}
@font-face{font-family:"JetBrains Mono";src:url(/fonts/mono-latin.woff2) format("woff2");font-weight:100 800;font-display:block}
*{margin:0;padding:0;box-sizing:border-box}
html,body{background:#04070d}
body{position:relative;overflow:hidden;color:#e8eef7;font-family:Inter,sans-serif;-webkit-font-smoothing:antialiased;text-rendering:geometricPrecision}
.bg{position:absolute;inset:0;background:radial-gradient(760px 460px at 80% 26%,color-mix(in srgb,var(--c) 15%,transparent),transparent 70%),radial-gradient(620px 420px at -4% 108%,rgb(255 143 87/.09),transparent 70%),linear-gradient(180deg,#050a14,#04070d)}
.lattice{position:absolute;inset:0;background-image:linear-gradient(rgb(180 210 255/.04) 1px,transparent 1px),linear-gradient(90deg,rgb(180 210 255/.04) 1px,transparent 1px);background-size:44px 44px;background-position:-1px -1px;-webkit-mask-image:radial-gradient(820px 520px at 72% 42%,#000,transparent 78%)}
.frame{position:absolute;inset:22px;border:1px solid rgb(180 210 255/.12);border-radius:28px}
.frame i{position:absolute;width:16px;height:16px;border-color:var(--c);border-style:solid;opacity:.75}
.frame i:nth-child(1){left:14px;top:14px;border-width:2px 0 0 2px}
.frame i:nth-child(2){right:14px;top:14px;border-width:2px 2px 0 0}
.frame i:nth-child(3){left:14px;bottom:14px;border-width:0 0 2px 2px}
.frame i:nth-child(4){right:14px;bottom:14px;border-width:0 2px 2px 0}
.top{position:absolute;left:70px;right:70px;top:58px;display:flex;align-items:center;justify-content:space-between;z-index:3}
.brand{display:flex;align-items:center;gap:14px;font-size:27px;font-weight:800;letter-spacing:-.025em;color:#fff}
.brand svg{width:42px;height:37px}
.brand .sep{font-weight:400;color:rgb(180 210 255/.32)}
.brand .sub{font-weight:600;color:#97a5ba}
.url{padding:10px 14px;border-radius:12px;background:rgb(4 7 13/.82);box-shadow:0 0 0 1px rgb(180 210 255/.1);font:500 19px/1 "JetBrains Mono",monospace;color:#a3dfff;letter-spacing:-.01em}
.mark .e{fill:none;stroke:rgb(92 200 255/.6);stroke-width:1.7;stroke-linecap:round}
.mark .stitch{stroke:#ff8f57}
.mark .ticks{fill:none;stroke:#ff8f57;stroke-width:1.5;stroke-linecap:round}
.mark .v{fill:#5cc8ff;stroke:#5cc8ff;stroke-width:1.8}
.copy{position:absolute;left:70px;top:138px;z-index:3;display:flex;flex-direction:column}
.pill{align-self:flex-start;display:inline-flex;align-items:center;gap:12px;padding:9px 17px 9px 13px;border:1px solid rgb(180 210 255/.2);border-radius:99px;background:rgb(6 11 20/.7);font:500 15px/1 "JetBrains Mono",monospace;letter-spacing:.16em;text-transform:uppercase;color:#c3cddb}
.pill i{width:12px;height:12px;border-radius:50%;border:2px solid var(--c);box-shadow:0 0 14px var(--c)}
.pill b{font-weight:500;color:color-mix(in srgb,var(--c) 55%,#fff)}
h1{font-weight:800;letter-spacing:-.052em;color:#fff;text-wrap:balance}
h1 em{font-style:normal;background:linear-gradient(96deg,#c9f1ff 0%,#78d3ff 22%,#57b9ff 44%,#9d9cf0 57%,#ff9a62 67%,#ffbe7a 100%);-webkit-background-clip:text;background-clip:text;color:transparent}
/* Home */
.home .copy{width:700px}
.home h1{margin-top:24px;font-size:84px;line-height:.94}
.home h1 span{display:block}
.home .art{position:absolute;right:0;top:0;width:760px;height:100%;z-index:1;-webkit-mask-image:linear-gradient(90deg,transparent 0,#000 34%,#000 100%)}
.net{position:absolute;right:-10px;top:20px}
.net .e{fill:none;stroke:rgb(140 190 255/.2);stroke-width:1}
.net .v{fill:#6f8fb8;opacity:.55}
.net .v.near{fill:#9fd8ff;opacity:.8}
.net .v.on{fill:#fff;opacity:1}
.net .glow{fill:none;stroke:url(#route);stroke-width:12;stroke-linecap:round;stroke-linejoin:round;opacity:.28;filter:blur(6px)}
.net .route{fill:none;stroke:url(#route);stroke-width:4;stroke-linecap:round;stroke-linejoin:round}
.net .end{fill:none;stroke:#78d3ff;stroke-width:2.5}
.net .end.far{stroke:#ff9a62}
.bottom{position:absolute;left:70px;right:70px;bottom:58px;z-index:3;display:flex;align-items:flex-end;justify-content:space-between;gap:28px}
.stats{display:flex;border:1px solid rgb(180 210 255/.16);border-radius:20px;background:rgb(5 9 17/.86);overflow:hidden}
.stats div{padding:16px 24px 17px}
.stats div+div{border-left:1px solid rgb(180 210 255/.12)}
.stats b{display:block;font-size:38px;font-weight:800;line-height:1;letter-spacing:-.045em;color:#fff;font-variant-numeric:tabular-nums}
.stats div:first-child b{color:#9be0ff}
.stats span{display:block;margin-top:7px;font-size:16px;font-weight:500;color:#97a5ba}
.pip{display:flex;align-items:center;gap:12px;padding:15px 20px;border:1px solid rgb(92 200 255/.42);border-radius:16px;background:rgb(92 200 255/.08);box-shadow:0 0 40px rgb(92 200 255/.12);font:500 19px/1 "JetBrains Mono",monospace;color:#e8f6ff;white-space:nowrap}
.pip span{color:#5cc8ff}
.wide.home .top{top:52px}
.wide.home .copy{top:126px}
.wide.home h1{margin-top:20px;font-size:80px}
.wide.home .bottom{bottom:52px}
/* Guide pages */
.page .copy,.library .copy{top:150px;width:610px}
.kick{display:flex;align-items:center;gap:13px;font:500 16px/1 "JetBrains Mono",monospace;letter-spacing:.16em;text-transform:uppercase;color:#c3cddb}
.kick i{width:13px;height:13px;border-radius:50%;border:2px solid var(--c);box-shadow:0 0 14px var(--c)}
.kick b{font-weight:600;color:var(--c)}
.kick s{width:26px;height:1px;background:color-mix(in srgb,var(--c) 55%,transparent);text-decoration:none}
.page h1,.library h1{margin-top:26px;font-size:86px;line-height:.98}
.page h1 em,.library h1 em{background:none;color:var(--c)}
.sum{margin-top:26px;font-size:25px;line-height:1.45;font-weight:450;color:#c3cddb;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;text-wrap:pretty}
.numeral{position:absolute;right:40px;top:110px;width:480px;height:400px;z-index:1}
.numeral svg{position:absolute;inset:0;width:100%;height:100%}
.numeral .motif .e{fill:none;stroke:color-mix(in srgb,var(--c) 26%,rgb(180 210 255/.35));stroke-width:1;opacity:.6}
.numeral .motif .v{fill:color-mix(in srgb,var(--c) 30%,#8fa4c4);opacity:.7}
.numeral .motif .v.on{fill:var(--c);opacity:1}
.numeral .motif .route{fill:none;stroke:var(--c);stroke-width:2.6;stroke-linecap:round;stroke-linejoin:round;filter:drop-shadow(0 0 7px var(--c))}
.numeral span{position:absolute;inset:0;display:grid;place-items:center;font-size:270px;font-weight:800;line-height:1;letter-spacing:-.06em;font-variant-numeric:tabular-nums;color:transparent;background:linear-gradient(180deg,color-mix(in srgb,var(--c) 24%,transparent),transparent 74%);-webkit-background-clip:text;background-clip:text;-webkit-text-stroke:2px color-mix(in srgb,var(--c) 58%,transparent)}
.foot{position:absolute;left:70px;right:70px;bottom:58px;z-index:3;display:flex;align-items:center;justify-content:space-between;gap:20px;font:500 18px/1 "JetBrains Mono",monospace;color:#a3dfff}
.foot span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.foot small{flex:none;font:500 16px/1 Inter,sans-serif;color:#7b8aa0}
.shelves{position:absolute;left:70px;bottom:118px;z-index:3;display:flex;flex-wrap:wrap;gap:10px;max-width:760px}
.shelves span{display:inline-flex;align-items:center;gap:9px;padding:9px 14px;border:1px solid color-mix(in srgb,var(--s) 40%,transparent);border-radius:12px;background:color-mix(in srgb,var(--s) 9%,rgb(5 9 17/.9));font-size:17px;font-weight:600;color:#fff}
.shelves b{font:600 15px/1 "JetBrains Mono",monospace;color:var(--s)}
.wide .copy{top:136px}
.wide.page .foot,.wide.library .foot{bottom:52px}
.wide .numeral{top:96px}
`;

/** Shrinks a title until it fits its lines, then tells the camera the card is ready. */
const FIT = `document.fonts.ready.then(()=>{const t=document.querySelector("h1[data-lines]");if(t){const lines=+t.dataset.lines;let s=parseFloat(getComputedStyle(t).fontSize);const lh=()=>parseFloat(getComputedStyle(t).lineHeight);while(t.getBoundingClientRect().height>lines*lh()+2&&s>40){s-=2;t.style.fontSize=s+"px"}}document.body.dataset.ready="1"})`;

const frame = `<div class="bg"></div><div class="lattice"></div><div class="frame"><i></i><i></i><i></i><i></i></div>`;

export function cardHtml(c: Card, w: number, h: number) {
  const wide = h < 620;
  const brand = (sub?: string) =>
    `<div class="brand">${mark}FrankenNetworkX${sub ? `<span class="sep">/</span><span class="sub">${escape(sub)}</span>` : ""}</div>`;
  let body: string;
  if (c.kind === "home") {
    body = `${frame}<div class="art">${homeArt(760, h - 40)}</div>
<div class="top">${brand()}<span class="url">franken-networkx.com</span></div>
<div class="copy"><p class="pill"><i></i>Python graph library · Rust core · <b>${facts.version} on PyPI</b></p><h1><span>NetworkX,</span><span><em>rebuilt in Rust</em>,</span><span>tie-breaks and all.</span></h1></div>
<div class="bottom"><div class="stats"><div><b>${n(facts.upstream.passed)}</b><span>NetworkX tests pass</span></div><div><b>400/400</b><span>tie-breaks matched</span></div><div><b>1.3–194×</b><span>faster kernels</span></div></div><p class="pip"><span>$</span>pip install franken-networkx</p></div>`;
  } else {
    // Kicker, title and summary share about 380 px between the brand row and the footer.
    const lines = c.kind === "library" ? 1 : c.summary ? 2 : 3;
    const title = c.kind === "library" ? `The <em>guide</em>.` : escape(c.title);
    const kick = c.kind === "library" ? `<p class="kick"><i></i><b>${n(pages.length)} pages</b><s></s>from the README</p>` : `<p class="kick"><i></i><b>${escape(c.kicker ?? "")}</b><s></s>Page ${c.numeral} of ${pages.length}</p>`;
    const shelfRow =
      c.kind === "library"
        ? `<div class="shelves">${shelves.map((s) => `<span style="--s:${SHELF_COLOUR[s.name]}"><b>${s.pages.length}</b>${escape(s.name)}</span>`).join("")}</div>`
        : "";
    body = `${frame}<div class="numeral">${constellation(seedOf(c.path))}<span>${c.numeral ?? ""}</span></div>
<div class="top">${brand("Guide")}</div>
<div class="copy">${kick}<h1 data-lines="${lines}">${title}</h1>${c.summary ? `<p class="sum">${escape(c.summary)}</p>` : ""}</div>${shelfRow}
<div class="foot"><span>franken-networkx.com${escape(c.path)}</span><small>Read it, link it, search it</small></div>`;
  }
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>${CSS}</style></head><body class="${c.kind}${wide ? " wide" : ""}" style="--c:${c.colour};width:${w}px;height:${h}px">${body}<script>${FIT}</script></body></html>`;
}
