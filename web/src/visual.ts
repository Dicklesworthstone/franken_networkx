/**
 * `bun run visual golden|check [dir]`: the look, as a test. Photographs every section of the home page, settled,
 * at desktop and phone sizes. `golden` saves the set; `check` takes it again and compares pixel by pixel in Chrome,
 * writing a diff image for any section that moved, and exits non-zero if one did.
 *
 * What legitimately changes between runs is held still or masked: Math.random is seeded, and live timings, the
 * animated hero canvas and the race's status line are hidden.
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { chromium, type Page } from "playwright-core";

const root = resolve(import.meta.dir, "..");
const out = join(root, "out");
const mode = process.argv[2];
if (mode !== "golden" && mode !== "check") throw Error("usage: bun src/visual.ts golden|check [dir]");
const dir = resolve(root, process.argv[3] ?? "perf-runs/golden");
mkdirSync(dir, { recursive: true });

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css",
  ".js": "text/javascript",
  ".wasm": "application/wasm",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".json": "application/json",
  ".jpg": "image/jpeg",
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

/** Seeded randomness, so the tie-break figure's hash-map port and any random choice repeat. */
const SEED = `(() => { let a = 42; Math.random = () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; })();`;
/** What may differ from run to run: timings, the moving hero, the race's live status. */
const MASK = `
.hero .field canvas, .hero .pins, [data-out],.netlab-verdict .t, td.us, .runlog, .race-status, [data-w="status"], .stamp, [data-hash], .lane .t, [data-sum] { visibility: hidden !important; }
.progress { visibility: hidden !important; }
.city [data-ms], .city-progress { visibility: hidden !important; }
`;

const chrome = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: chrome });
const SIZES = [
  { name: "desktop", width: 1440, height: 900, mobile: false },
  { name: "phone", width: 390, height: 844, mobile: true },
];

async function settle(page: Page) {
  // Every entrance in view has started, then its longest transition (the motif route, 2.75 s) has finished.
  await page.waitForTimeout(500);
  await page.waitForFunction(() =>
    [...document.querySelectorAll(".reveal")].every((el) => {
      const b = el.getBoundingClientRect();
      // Hidden boxes never enter, and the bottom tenth of the screen is outside the reveal observer's margin.
      if (b.width === 0 && b.height === 0) return true;
      return b.bottom < 0 || b.top > innerHeight * 0.9 || el.classList.contains("seen");
    }),
  );
  await page.waitForTimeout(3000);
}

const shots: string[] = [];
for (const size of SIZES) {
  const page = await browser.newPage({ viewport: { width: size.width, height: size.height }, deviceScaleFactor: 1, isMobile: size.mobile, hasTouch: size.mobile });
  await page.addInitScript(SEED);
  await page.goto(`http://localhost:${server.port}/`, { waitUntil: "networkidle" });
  await page.addStyleTag({ content: MASK });
  const ids = await page.evaluate(() => ["top", ...[...document.querySelectorAll("main [id]")].filter((el) => el.matches("section[id], .opener .wrap[id]")).map((el) => el.id)]);
  for (const id of ids) {
    await page.evaluate((target) => {
      if (target === "top") return scrollTo(0, 0);
      const el = document.getElementById(target)!;
      scrollTo(0, el.getBoundingClientRect().top + scrollY - 72);
    }, id);
    await settle(page);
    const name = `${size.name}-${id}.png`;
    shots.push(name);
    writeFileSync(join(dir, mode === "golden" ? name : `now-${name}`), await page.screenshot({ type: "png" }));
  }
  await page.close();
}

if (mode === "golden") {
  writeFileSync(join(dir, "shots.json"), JSON.stringify(shots));
  console.log(`Saved ${shots.length} golden screenshots to ${dir}`);
} else {
  const golden: string[] = JSON.parse(readFileSync(join(dir, "shots.json"), "utf8"));
  const missing = golden.filter((g) => !shots.includes(g));
  const page = await browser.newPage();
  const failures: string[] = [];
  for (const name of shots) {
    if (!golden.includes(name)) {
      failures.push(`${name}: new section, no golden`);
      continue;
    }
    const a = `data:image/png;base64,${readFileSync(join(dir, name)).toString("base64")}`;
    const b = `data:image/png;base64,${readFileSync(join(dir, `now-${name}`)).toString("base64")}`;
    const result = await page.evaluate(
      async ([a, b]) => {
        const load = (src: string) =>
          new Promise<HTMLImageElement>((r) => {
            const img = new Image();
            img.onload = () => r(img);
            img.src = src;
          });
        const [ia, ib] = await Promise.all([load(a!), load(b!)]);
        if (ia.width !== ib.width || ia.height !== ib.height) return { differ: -1, total: 0, diff: "" };
        const w = ia.width;
        const h = ia.height;
        const ctx = (img: HTMLImageElement) => {
          const c = document.createElement("canvas");
          c.width = w;
          c.height = h;
          const x = c.getContext("2d")!;
          x.drawImage(img, 0, 0);
          return x;
        };
        const da = ctx(ia).getImageData(0, 0, w, h).data;
        const db = ctx(ib).getImageData(0, 0, w, h).data;
        const out = document.createElement("canvas");
        out.width = w;
        out.height = h;
        const ox = out.getContext("2d")!;
        const od = ox.createImageData(w, h);
        let differ = 0;
        for (let i = 0; i < da.length; i += 4) {
          const d = Math.max(Math.abs(da[i]! - db[i]!), Math.abs(da[i + 1]! - db[i + 1]!), Math.abs(da[i + 2]! - db[i + 2]!));
          const hit = d > 24;
          if (hit) differ++;
          od.data[i] = hit ? 255 : da[i]! / 4;
          od.data[i + 1] = hit ? 40 : da[i + 1]! / 4;
          od.data[i + 2] = hit ? 80 : da[i + 2]! / 4;
          od.data[i + 3] = 255;
        }
        ox.putImageData(od, 0, 0);
        return { differ, total: w * h, diff: differ ? out.toDataURL("image/png") : "" };
      },
      [a, b],
    );
    const share = result.total ? result.differ / result.total : 1;
    if (result.differ === -1 || share > 0.0005) {
      failures.push(`${name}: ${result.differ === -1 ? "size changed" : `${(share * 100).toFixed(3)}% of pixels differ`}`);
      if (result.diff) writeFileSync(join(dir, `diff-${name}`), Buffer.from(result.diff.split(",")[1]!, "base64"));
    }
  }
  for (const m of missing) failures.push(`${m}: section missing now`);
  if (failures.length) {
    console.error(`Visual check: ${failures.length} of ${golden.length} differ\n${failures.map((f) => "  ✗ " + f).join("\n")}\nDiffs in ${dir}`);
    process.exitCode = 1;
  } else console.log(`Visual check: all ${golden.length} sections match the golden set.`);
  for (const f of readdirSync(dir)) void f;
}
await browser.close();
server.stop();
