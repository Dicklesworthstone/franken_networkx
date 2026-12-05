/**
 * `bun run stills`: renders every page's link-preview card (src/cards.ts) in Chrome, at 1200 × 630 for Open Graph
 * and 1200 × 600 for X, into media/share/, and records what each was drawn from in media/share/cards.json. Run
 * `bun run build` first, so the fonts are in out/; the next build fingerprints the cards and points each page at
 * its own.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { chromium } from "playwright-core";
import { cardHtml, cardKey, cards } from "./cards";

const root = resolve(import.meta.dir, "..");
const out = join(root, "out");
if (!existsSync(join(out, "fonts/inter-latin.woff2"))) throw Error("Build the site first: bun run build");

const TYPES: Record<string, string> = { ".woff2": "font/woff2", ".css": "text/css", ".svg": "image/svg+xml" };
const all = cards();
const byName = new Map(all.map((c) => [c.name, c]));
const server = Bun.serve({
  port: 0,
  fetch(req) {
    const url = new URL(req.url);
    const card = url.pathname.match(/^\/__card\/([\w-]+)$/);
    if (card) {
      const c = byName.get(card[1]!);
      if (!c) return new Response("no such card", { status: 404 });
      return new Response(cardHtml(c, Number(url.searchParams.get("w")), Number(url.searchParams.get("h"))), {
        headers: { "Content-Type": "text/html; charset=utf-8" },
      });
    }
    const file = join(out, decodeURIComponent(url.pathname));
    if (!file.startsWith(out) || !existsSync(file)) return new Response("not found", { status: 404 });
    return new Response(readFileSync(file), { headers: { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" } });
  },
});

const chrome = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: chrome });
const dir = join(root, "media/share");
mkdirSync(dir, { recursive: true });
const template = readFileSync(join(root, "src/cards.ts"), "utf8");
// `bun run stills g-` renders only the cards whose names start with the argument and updates just their entries.
const only = process.argv[2];
const listed = join(dir, "cards.json");
const manifest: Record<string, { path: string; key: string }> = only && existsSync(listed) ? JSON.parse(readFileSync(listed, "utf8")) : {};
const page = await browser.newPage({ deviceScaleFactor: 1 });
for (const c of all) {
  if (only && !c.name.startsWith(only)) continue;
  manifest[c.name] = { path: c.path, key: cardKey(c, template) };
  for (const [suffix, h] of [
    ["", 630],
    ["-wide", 600],
  ] as const) {
    await page.setViewportSize({ width: 1200, height: h });
    await page.goto(`http://localhost:${server.port}/__card/${c.name}?w=1200&h=${h}`, { waitUntil: "load" });
    await page.waitForSelector("body[data-ready]", { timeout: 15000 });
    await page.screenshot({ path: join(dir, `${c.name}${suffix}.jpg`), type: "jpeg", quality: 88 });
  }
  console.log(`media/share/${c.name}.jpg  ${c.path}`);
}
writeFileSync(listed, `${JSON.stringify(manifest, null, 1)}\n`);
await browser.close();
server.stop();
console.log(only ? `Rendered the cards starting "${only}".` : `Rendered ${all.length} cards, two sizes each.`);
