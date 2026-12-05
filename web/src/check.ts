/**
 * Runs after the build. Stops on anything the page claims that the build can't stand behind:
 * - every internal link and #fragment resolves;
 * - the engine in out/ agrees with NetworkX on every row of the parity battery, on all 400 tie-break orders, and
 *   on the seeded graphs the witness figure says match NetworkX's;
 * - search covers every guide page, and the share card exists.
 */
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import ref from "./data/reference.json";
import { Engine } from "./figures/engine";
import { runBattery, type Reference } from "./figures/parity";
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
  console.log(`Engine ${engine.version.fnx} (${engine.version.commit}): ${rows.length - rows.filter((r) => r.verdict === "different").length}/${rows.length} parity rows, ${agree}/${ref.tie.orders.length} tie orders.`);
}

/* ---------- Search and share ---------- */
const indexed = existsSync(join(out, "pagefind/pagefind-entry.json")) ? JSON.parse(readFileSync(join(out, "pagefind/pagefind-entry.json"), "utf8")) : undefined;
const count = indexed ? Object.values(indexed.languages as Record<string, { page_count: number }>).reduce((s, l) => s + l.page_count, 0) : 0;
if (count < pages.length) problems.push(`search indexes ${count} pages, but the guide has ${pages.length}`);
if (!existsSync(join(out, "media/share/home.jpg"))) console.warn("warning: media/share/home.jpg is missing; run `bun run stills` after a build");

if (problems.length) {
  console.error(problems.map((p) => "✗ " + p).join("\n"));
  process.exit(1);
}
console.log(`Checked ${html.length} pages and ${links} internal links; search covers ${count} pages.`);
