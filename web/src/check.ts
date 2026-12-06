/**
 * Runs after the build. Stops on anything the page claims that the build can't stand behind:
 * - every internal link and #fragment resolves;
 * - the engine in out/ agrees with NetworkX on every row of the parity battery, on all 400 tie-break orders, and
 *   on the seeded graphs the witness figure says match NetworkX's;
 * - on Euler's city, the engine gives NetworkX's routes, bridges, articulation points, Louvain communities and
 *   weighted betweenness (to one part in 10^12, summed in the page's slices);
 * - search covers every guide page;
 * - every page's link preview exists, is a JPEG of the size its tags declare, has alt text and a fingerprint.
 * It warns when a page borrows the home page's card or its own card was drawn from older content.
 */
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import cityNx from "./data/city-networkx.json";
import networks from "./data/networks.json";
import race from "./data/race.json";
import ref from "./data/reference.json";
import { cityGraph, decodeCity, edgeList } from "./figures/city-data";
import { brandes, cuts, districts, normalise, ranked, route } from "./figures/city-solve";
import { Engine } from "./figures/engine";
import { ask, fingerprint, QUESTIONS, same, sets, sha256, type Network } from "./figures/lab";
import { runBattery, type Reference } from "./figures/parity";
import { cardKey, cards } from "./cards";
import { pages } from "./guide";

const root = resolve(import.meta.dir, "..");
const out = resolve(root, process.env.OUT_DIR ?? "out");
const problems: string[] = [];

/* ---------- Links ---------- */
function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}
const html = walk(out).filter((f) => f.endsWith(".html"));
const ids = new Map<string, Set<string>>();
const fileFor = (path: string) => {
  const clean = decodeURIComponent(path.split("?")[0]!);
  const p = join(out, clean);
  if (clean.endsWith("/")) return join(p, "index.html");
  return existsSync(p) ? p : join(p, "index.html");
};
const idsOf = (file: string) => {
  if (!ids.has(file)) ids.set(file, new Set([...readFileSync(file, "utf8").matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]!)));
  return ids.get(file)!;
};
let links = 0;
for (const file of html) {
  const text = readFileSync(file, "utf8");
  const here = "/" + file.slice(out.length + 1).replace(/index\.html$/, "");
  // An id used twice breaks its anchor, and any tab or label that points at it.
  const seenIds = new Set<string>();
  for (const m of text.matchAll(/\sid="([^"]+)"/g)) {
    if (seenIds.has(m[1]!)) problems.push(`${here}: id "${m[1]}" is used more than once`);
    seenIds.add(m[1]!);
  }
  for (const m of text.matchAll(/\s(?:href|src)="([^"]+)"/g)) {
    const href = m[1]!.replaceAll("&amp;", "&");
    if (/^(https?:|mailto:|data:)/.test(href)) continue;
    links++;
    const [path, frag] = href.split("#") as [string, string | undefined];
    const target = path ? fileFor(path.startsWith("/") ? path : here + path) : file;
    if (!existsSync(target)) {
      problems.push(`${here}: ${href} goes nowhere`);
      continue;
    }
    if (frag && target.endsWith(".html") && !idsOf(target).has(decodeURIComponent(frag))) problems.push(`${here}: ${href} names no element`);
  }
}

/* ---------- The engine against NetworkX ---------- */
const wasm = readdirSync(join(out, "assets")).find((f) => /^engine-.*\.wasm$/.test(f));
if (!wasm) problems.push("no engine in out/assets");
else {
  const engine = await Engine.load(readFileSync(join(out, "assets", wasm)));
  const rows = runBattery(engine, ref as unknown as Reference);
  for (const r of rows) if (r.verdict === "different") problems.push(`parity: ${r.call}: ${r.detail}`);
  let agree = 0;
  for (const o of ref.tie.orders) {
    const got = engine.run<{ path: string[] }>("shortest_path", { nodes: ref.tie.nodes, edges: o.edges.map(([u, v]) => [u!, v!, 1.0] as [string, string, number]) }, { source: "a", target: "i" });
    agree += +(got.result.path.join("") === o.dijkstra);
  }
  if (agree !== ref.tie.orders.length) problems.push(`tie-breaks: ${agree} of ${ref.tie.orders.length} orders agree with NetworkX`);
  for (const g of ref.generated.filter((g) => g.kind !== "barabasi_albert")) {
    const got = engine.call<{ edges: string[][] }>("generate", g as unknown as Record<string, unknown>);
    const digest = new Bun.CryptoHasher("sha256").update(JSON.stringify(got.edges)).digest("hex");
    if (digest !== g.sha256) problems.push(`generator ${g.kind} n=${g.n} seed=${g.seed}: edges differ from NetworkX's`);
  }
  // The Lab: every question it asks of every real network, and every race workload, against NetworkX's answers.
  let labAgree = 0;
  let labAsked = 0;
  for (const net of networks.networks as unknown as Network[])
    for (const q of QUESTIONS) {
      labAsked++;
      if (same(q.id, ask(engine, q.id, net, net.route), net.answers)) labAgree++;
      else problems.push(`lab: ${net.title}, "${q.ask}" differs from NetworkX`);
    }
  let raced = 0;
  for (const w of race.workloads) {
    const g = engine.call<{ nodes: string[]; edges: [string, string][] }>("generate", w as unknown as Record<string, unknown>);
    if ((await sha256(JSON.stringify(g.edges))) !== w.sha256) problems.push(`race: the ${w.n}-node graph's edges differ from NetworkX's`);
    for (const [algo, want] of Object.entries(w.results)) {
      raced++;
      if (algo === "louvain") {
        const got = engine.run<{ communities: string[][] }>("louvain", g, { seed: 7 }).result.communities;
        if ((await sha256(JSON.stringify(sets(got)))) !== want) problems.push(`race: louvain on ${w.n} nodes differs from NetworkX`);
      } else {
        const r = engine.run<Record<string, [string, number][]>>(algo, g).result;
        const got = await fingerprint(r[algo === "core_number" ? "cores" : "scores"]!);
        if (JSON.stringify(got) !== JSON.stringify(want)) problems.push(`race: ${algo} on ${w.n} nodes differs from NetworkX`);
      }
    }
  }
  console.log(
    `Engine ${engine.version.fnx} (${engine.version.commit}): ${rows.length - rows.filter((r) => r.verdict === "different").length}/${rows.length} parity rows, ${agree}/${ref.tie.orders.length} tie orders, ${labAgree}/${labAsked} lab answers, ${raced} race results.`,
  );

  // Euler's city: every question the figure asks, asked the way its worker asks it, against NetworkX's answers on
  // the graph exactly as the page decodes it from the file the page fetches.
  const cityFile = readdirSync(join(out, "assets")).find((f) => /^city-.*\.bin$/.test(f));
  if (!cityFile) problems.push("no city map in out/assets");
  else {
    const c = decodeCity(new Uint8Array(readFileSync(join(out, "assets", cityFile))));
    const cg = cityGraph(c);
    if ((await sha256(JSON.stringify(edgeList(c)))) !== cityNx.edges) problems.push("city: the decoded streets are not the graph NetworkX was asked about");
    let routesOk = 0;
    for (const want of cityNx.routes) {
      const got = route(engine, cg, Number(want.source), Number(want.target));
      let dsum = 0;
      for (const d of got.dist) dsum += d;
      const same =
        got.nodes.length === want.settled &&
        (await sha256(JSON.stringify(Array.from(got.nodes, String)))) === want.order &&
        dsum === want.dsum &&
        got.length === want.length &&
        JSON.stringify(got.path.map(String)) === JSON.stringify(want.path);
      if (same) routesOk++;
      else problems.push(`city: the route ${want.source} → ${want.target} differs from NetworkX's`);
    }
    const k = cuts(engine, cg);
    const bridgesOk =
      k.bridges.length === cityNx.bridges.count && (await sha256(JSON.stringify(k.bridges.map(([u, v]) => [String(u), String(v)])))) === cityNx.bridges.order;
    const pointsOk =
      k.points.length === cityNx.articulation_points.count && (await sha256(JSON.stringify(k.points.map(String)))) === cityNx.articulation_points.order;
    if (!bridgesOk) problems.push("city: the bridges differ from NetworkX's, or come in another order");
    if (!pointsOk) problems.push("city: the articulation points differ from NetworkX's, or come in another order");
    const d = districts(engine, cityGraph(c, false));
    if ((await sha256(JSON.stringify(sets(d.raw)))) !== cityNx.louvain.sets) problems.push("city: Louvain (seed 7) differs from NetworkX's communities");
    let half: Float64Array = new Float64Array(c.n);
    let slices = 0;
    for (const step of brandes(engine, cg)) (half = step.half), slices++;
    const scores = normalise(half);
    let off = 0;
    let worst = 0;
    scores.forEach((v, i) => {
      const want = cityNx.betweenness[i]!;
      const rel = Math.abs(v - want) / Math.max(Math.abs(want), Number.MIN_VALUE);
      if (v !== want) worst = Math.max(worst, rel);
      if (Math.abs(v - want) > 1e-12 * Math.abs(want)) off++;
    });
    if (off) problems.push(`city: ${off} of ${c.n} betweenness scores differ from NetworkX's by more than one part in 10^12`);
    if (JSON.stringify(ranked(scores, 10).map(String)) !== JSON.stringify(cityNx.top)) problems.push("city: the ten busiest junctions differ from NetworkX's");
    console.log(
      `City (${c.n} junctions, ${c.m} streets): ${routesOk}/${cityNx.routes.length} routes, ${k.bridges.length} bridges and ${k.points.length} articulation points ${bridgesOk && pointsOk ? "in NetworkX's order" : "DIFFERENT"}, ${d.groups.length} Louvain communities, betweenness in ${slices} slices within ${worst.toExponential(1)} of NetworkX's.`,
    );
  }
}

/* ---------- Search and share ---------- */
const indexed = existsSync(join(out, "pagefind/pagefind-entry.json")) ? JSON.parse(readFileSync(join(out, "pagefind/pagefind-entry.json"), "utf8")) : undefined;
const count = indexed ? Object.values(indexed.languages as Record<string, { page_count: number }>).reduce((s, l) => s + l.page_count, 0) : 0;
if (count < pages.length) problems.push(`search indexes ${count} pages, but the guide has ${pages.length}`);

/** Width and height from a JPEG's frame header. */
function jpegSize(bytes: Uint8Array): [number, number] | undefined {
  if (bytes[0] !== 0xff || bytes[1] !== 0xd8) return undefined;
  for (let i = 2; i + 9 < bytes.length; ) {
    if (bytes[i] !== 0xff) return undefined;
    const marker = bytes[i + 1]!;
    const length = (bytes[i + 2]! << 8) | bytes[i + 3]!;
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc)
      return [(bytes[i + 7]! << 8) | bytes[i + 8]!, (bytes[i + 5]! << 8) | bytes[i + 6]!];
    i += 2 + length;
  }
  return undefined;
}
const meta = (text: string, key: string) => text.match(new RegExp(`<meta (?:property|name)="${key}" content="([^"]*)"`))?.[1];
let borrowed = 0;
for (const file of html) {
  const text = readFileSync(file, "utf8");
  const here = "/" + file.slice(out.length + 1).replace(/index\.html$/, "");
  for (const [key, want] of [
    ["og:image", [1200, 630]],
    ["twitter:image", [1200, 600]],
  ] as const) {
    const url = meta(text, key);
    if (!url) {
      problems.push(`${here}: no ${key}`);
      continue;
    }
    if (!/\?v=[0-9a-f]+$/.test(url)) problems.push(`${here}: ${key} ${url} has no fingerprint, so a changed card would stay cached`);
    const local = join(out, url.replace(/^https?:\/\/[^/]+/, "").split("?")[0]!);
    if (!existsSync(local) || statSync(local).size === 0) {
      problems.push(`${here}: ${key} ${url} is missing or empty`);
      continue;
    }
    const size = jpegSize(readFileSync(local));
    if (!size || size[0] !== want[0] || size[1] !== want[1]) problems.push(`${here}: ${key} is ${size?.join(" × ") ?? "not a JPEG"}, not ${want.join(" × ")}`);
    if (key === "og:image" && url.includes("/media/share/home.jpg") && !["/", "/404.html", "/search/"].includes(here)) borrowed++;
  }
  if (meta(text, "og:image:width") !== "1200" || meta(text, "og:image:height") !== "630") problems.push(`${here}: og:image dimensions are not declared as 1200 × 630`);
  if (!meta(text, "og:image:alt") || !meta(text, "twitter:image:alt")) problems.push(`${here}: a preview image has no alt text`);
}
const listed = join(root, "media/share/cards.json");
const drawn: Record<string, { key: string }> = existsSync(listed) ? JSON.parse(readFileSync(listed, "utf8")) : {};
const template = readFileSync(join(root, "src/cards.ts"), "utf8");
const stale = cards().filter((c) => drawn[c.name]?.key !== cardKey(c, template));
if (borrowed) console.warn(`warning: ${borrowed} pages borrow the home page's preview card; run \`bun run stills\` after a build`);
if (stale.length) console.warn(`warning: ${stale.length} preview cards are missing or older than their pages (${stale.slice(0, 4).map((c) => c.name).join(", ")}${stale.length > 4 ? ", …" : ""}); run \`bun run stills\``);

if (problems.length) {
  console.error(problems.map((p) => "✗ " + p).join("\n"));
  process.exit(1);
}
console.log(`Checked ${html.length} pages and ${links} internal links; search covers ${count} pages; ${borrowed ? `${borrowed} pages borrow the home page's preview` : "every page has the right preview card"}.`);
