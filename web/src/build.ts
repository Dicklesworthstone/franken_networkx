import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { cards } from "./cards";
import { dock, jumps, library, missing, ordered, pages, reader, search } from "./guide";
import { home, homeNav } from "./home";
import { origin, shell, type Shell } from "./layout";

const root = resolve(import.meta.dir, "..");
const out = resolve(root, process.env.OUT_DIR ?? "out");
// Pagefind leaves content-addressed shards from earlier runs in its output directory.
rmSync(out, { recursive: true, force: true });

function emit(path: string, data: string | Uint8Array) {
  const dest = join(out, path);
  mkdirSync(dirname(dest), { recursive: true });
  writeFileSync(dest, data);
}
const hash = (data: string | Uint8Array) => Bun.hash(data).toString(16).padStart(16, "0").slice(0, 10);
const versions = new Map<string, string>();
/** A static file's address, with its content hash, so that a deploy never mixes two versions. */
function asset(file: string) {
  if (!versions.has(file)) versions.set(file, `${file}?v=${hash(readFileSync(join(root, "static", file)))}`);
  return versions.get(file)!;
}

/* ---------- The engine: FrankenNetworkX's crates, built by `bun run wasm` ---------- */
const wasmFile = join(root, "wasm/pkg/engine.wasm");
if (!existsSync(wasmFile)) throw Error("The engine is not built: run `bun run wasm` first.");
const wasmBytes = readFileSync(wasmFile);
const engine = `/assets/engine-${hash(wasmBytes)}.wasm`;
emit(engine, wasmBytes);
const engineKb = `${Math.round(Bun.gzipSync(wasmBytes).length / 1024)} KB`;
/* Euler's city: Kaliningrad's streets, written by tools/city.py, fetched by its figure when it comes near. */
const cityBytes = readFileSync(join(root, "src/data/city.bin"));
const city = `/assets/city-${hash(cityBytes)}.bin`;
emit(city, cityBytes);

/* ---------- Scripts ---------- */
const bundle = await Bun.build({
  entrypoints: [join(root, "src/client/home.ts"), join(root, "src/client/nx-worker.ts"), join(root, "src/client/city-worker.ts")],
  target: "browser",
  format: "esm",
  splitting: true,
  minify: true,
  naming: { entry: "[name]-[hash].[ext]", chunk: "[name]-[hash].[ext]" },
});
if (!bundle.success) throw new AggregateError(bundle.logs, "The figures did not bundle");
let client = "";
let nxWorker = "";
let cityWorker = "";
for (const file of bundle.outputs) {
  const path = `/assets/${file.path.replace(/^\.?\//, "")}`;
  if (file.kind === "entry-point") {
    if (path.includes("nx-worker")) nxWorker = path;
    else if (path.includes("city-worker")) cityWorker = path;
    else client = path;
  }
  emit(path, new Uint8Array(await file.arrayBuffer()));
}

/* ---------- Pages ---------- */
/** Each page's link-preview card from `bun run stills`, fingerprinted; a page without one borrows the home page's. */
const cardFor = new Map(cards().map((c) => [c.path, c]));
function share(path: string): Shell["share"] {
  const file = (name: string) => {
    const at = `/media/share/${name}.jpg`;
    const disk = join(root, at);
    return existsSync(disk) ? `${at}?v=${hash(readFileSync(disk))}` : undefined;
  };
  const own = cardFor.get(path);
  const card = own && file(own.name) ? own : cardFor.get("/")!;
  return { src: file(card.name) ?? `/media/share/${card.name}.jpg`, wide: file(`${card.name}-wide`), alt: card.alt };
}
const page = (o: Omit<Shell, "version" | "share">) => emit(`${o.path}index.html`, shell({ ...o, share: share(o.path), version: asset }));
// Set before the first paint, so content waits for its entrance only where scripts run.
const js = `<script>document.documentElement.classList.add("js")</script>`;
// The engine (366 KB gzipped) is fetched from the start, but after what the first layout needs: at its default
// priority it shares the connection with the stylesheets, Inter and the scripts, and on a slow phone Inter then
// arrives after the first layout, so the whole page is laid out once in the fallback font and again in Inter. The hero
// asks for the engine well after all of those have arrived.
const enginePreload = `<link rel="preload" href="${engine}" as="fetch" type="application/wasm" crossorigin fetchpriority="low">`;

page({
  path: "/",
  title: "FrankenNetworkX · NetworkX, rebuilt in Rust",
  description:
    "NetworkX, rebuilt in Rust. Add one line and your NetworkX code runs on native kernels, with the same answers, order, exceptions and error messages.",
  body: home({ engineKb }),
  nav: homeNav,
  head: `${js}<meta name="fnx-engine" content="${engine}"><meta name="nx-worker" content="${nxWorker}"><meta name="city-worker" content="${cityWorker}"><meta name="fnx-city" content="${city}">${enginePreload}<link rel="stylesheet" href="${asset("/home.css")}"><link rel="modulepreload" href="${client}"><script type="module" src="${client}" onerror="document.documentElement.classList.remove('js')"></script>`,
});
page({ path: "/guide/", title: "The guide", body: library(), head: js, solid: true, description: "The FrankenNetworkX README, split into pages you can read, link and search." });
for (const p of pages)
  page({
    path: p.url,
    title: p.title,
    description: p.summary || undefined,
    body: reader(p),
    dock: dock(p),
    head: js,
    solid: true,
  });
page({ path: "/search/", title: "Search the guide", body: search, head: js, solid: true });
emit("404.html", shell({ path: "/404/", title: "Page not found", body: missing, head: js, solid: true, share: share("/404/"), version: asset }));

/* ---------- Files ---------- */
emit("jump.json", JSON.stringify(jumps));
cpSync(join(root, "static"), out, { recursive: true });
if (existsSync(join(root, "media"))) cpSync(join(root, "media"), join(out, "media"), { recursive: true });
for (const [font, pkg, file] of [
  ["inter-latin", "inter", "inter-latin-opsz-normal"],
  ["inter-greek", "inter", "inter-greek-opsz-normal"],
  ["mono-latin", "jetbrains-mono", "jetbrains-mono-latin-wght-normal"],
] as const) {
  const dir = join(root, "node_modules/@fontsource-variable", pkg);
  emit(`fonts/${font}.woff2`, readFileSync(join(dir, "files", `${file}.woff2`)));
  if (!existsSync(join(out, `fonts/${pkg}-license.txt`))) emit(`fonts/${pkg}-license.txt`, readFileSync(join(dir, "LICENSE")));
}
emit(
  "sitemap.xml",
  `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${["/", "/guide/", "/search/", ...ordered.map((p) => p.url)]
    .map((p) => `<url><loc>${origin}${p}</loc></url>`)
    .join("")}</urlset>`,
);
emit("robots.txt", `User-agent: *\nAllow: /\nSitemap: ${origin}/sitemap.xml\n`);
// Read by hosts that take a headers file; everything under these paths has a hash in its name.
emit(
  "_headers",
  "/assets/*\n  Cache-Control: public, max-age=31536000, immutable\n/assets/*.wasm\n  Content-Type: application/wasm\n/fonts/*\n  Cache-Control: public, max-age=31536000, immutable\n",
);
console.log(`Built ${pages.length} guide pages and the home page into ${out}. Engine ${engine} (${engineKb} gzipped).`);
