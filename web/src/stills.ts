/**
 * `bun run stills`: photographs the home page's hero in Chrome for the link previews, media/share/home.jpg
 * (1200 × 630) and home-wide.jpg (1200 × 600). Run `bun run build` first; the next build picks the cards up and
 * fingerprints them. The network and its route are the site's own, drawn from the engine's real answer.
 */
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { chromium } from "playwright-core";

const root = resolve(import.meta.dir, "..");
const out = join(root, "out");
if (!existsSync(join(out, "index.html"))) throw Error("Build the site first: bun run build");

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css",
  ".js": "text/javascript",
  ".wasm": "application/wasm",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".json": "application/json",
};
const server = Bun.serve({
  port: 0,
  fetch(req) {
    let path = decodeURIComponent(new URL(req.url).pathname);
    if (path.endsWith("/")) path += "index.html";
    const file = join(out, path);
    if (!file.startsWith(out) || !existsSync(file)) return new Response("not found", { status: 404 });
    return new Response(readFileSync(file), { headers: { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" } });
  },
});

const chrome = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: chrome });
// The card keeps the headline and the network; the console, buttons and lede belong to the page, not the preview.
const css = `
.console-wrap,.cta,.lede,.tools,.chapters,.stats,.skip{display:none!important}
.hero{min-height:100vh!important}
.hero-copy{justify-content:center!important;padding-block:4.5rem 3rem!important}
.hero .d1{font-size:92px!important}
.pill{font-size:12px!important}
body::after{display:none}
.field::after{background:linear-gradient(90deg,#04070d 0%,rgb(4 7 13/.92) 30%,rgb(4 7 13/.35) 46%,transparent 58%),linear-gradient(to bottom,rgb(4 7 13/.7),transparent 18%),linear-gradient(to top,rgb(4 7 13/.85),transparent 22%)!important}
.top{background:none!important;border:0!important}
.stamp-url{position:fixed;left:48px;bottom:40px;z-index:9;font:600 20px/1 Inter,sans-serif;letter-spacing:-.01em;color:#a3dfff}
.stamp-url b{color:#fff}`;
mkdirSync(join(root, "media/share"), { recursive: true });
for (const [name, h] of [
  ["home", 630],
  ["home-wide", 600],
] as const) {
  const page = await browser.newPage({ viewport: { width: 1200, height: h }, deviceScaleFactor: 1 });
  await page.goto(`http://localhost:${server.port}/`, { waitUntil: "networkidle" });
  await page.addStyleTag({ content: css });
  await page.evaluate(() => {
    const p = document.createElement("p");
    p.className = "stamp-url";
    p.innerHTML = "<b>franken-networkx.com</b> &nbsp;·&nbsp; pip install franken-networkx";
    document.body.append(p);
    // Freeze the demo on its first route.
    document.querySelector<HTMLButtonElement>("[data-pause]")?.click();
  });
  await page.waitForTimeout(3600);
  await page.screenshot({ path: join(root, `media/share/${name}.jpg`), type: "jpeg", quality: 86 });
  await page.close();
  console.log(`media/share/${name}.jpg`);
}
await browser.close();
server.stop();
