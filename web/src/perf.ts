/**
 * `bun run perf [runs] [label]`: measures the built site in Chrome. For each scenario it loads the home page cold,
 * records load metrics, then scrolls the whole page with a synthetic gesture and records every frame, long task
 * and layout shift, a Chrome trace of where main-thread time went, and the compositor's own count of dropped
 * frames. One extra run per scenario samples the JavaScript CPU profile, another how much of the viewport is
 * still waiting for its entrance fade while the page scrolls. Results go to perf-runs/<label>/; the summary is
 * printed and written as summary.json.
 *
 * Switches, all measurement only:
 * - PERF_PAGE=<path> measures another page the same way, e.g. /guide/performance/ or /guide/ (default /).
 * - PERF_OUT=<dir> serves another build, e.g. a snapshot of the starting build for a same-session A/B (default out/).
 * - PERF_SEARCH=<term>[,<term>…] after the scroll opens search as a reader would (the header's search, or the search
 *   page's box), types each term a key at a time, and records each interaction's input-to-paint time (Event Timing)
 *   and how long after the last key the results arrived. The first term pays for loading Pagefind; later ones don't.
 * - PERF_SCROLL=0 skips the scroll, for a load-only comparison (the scroll metrics are then empty).
 * Every run also digests the trace from navigation to the start of the scroll (busy, TBT, layouts), and reports
 * Chrome's accessibility work apart in every window: a program on the host can switch it on, and it is not the page's.
 *
 * Measurement only: nothing here changes the site.
 */
import { execSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { chromium, type Browser, type CDPSession, type Page } from "playwright-core";

const root = resolve(import.meta.dir, "..");
const out = process.env.PERF_OUT ? resolve(process.env.PERF_OUT) : join(root, "out");
if (!existsSync(join(out, "index.html"))) throw Error("Build the site first: bun run build");
const PAGE = process.env.PERF_PAGE ?? "/";
const SEARCH = (process.env.PERF_SEARCH ?? "").split(",").map((t) => t.trim()).filter(Boolean);
const SCROLL = process.env.PERF_SCROLL !== "0";
const RUNS = Number(process.argv[2] ?? 5);
const label = process.argv[3] ?? new Date().toISOString().replace(/[:.]/g, "-");
const dir = join(root, "perf-runs", label);
mkdirSync(dir, { recursive: true });

/* ---------- A server like production: compressed text, long-lived hashed assets ---------- */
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
const cache = new Map<string, { body: Uint8Array<ArrayBuffer>; gz: boolean }>();
const server = Bun.serve({
  port: 0,
  fetch(req) {
    let path = decodeURIComponent(new URL(req.url).pathname);
    if (path.endsWith("/")) path += "index.html";
    const file = join(out, path);
    if (!file.startsWith(out) || !existsSync(file)) return new Response("not found", { status: 404 });
    const type = TYPES[extname(file)] ?? "application/octet-stream";
    if (!cache.has(file)) {
      const raw = readFileSync(file);
      const gz = /text|javascript|json|wasm|svg/.test(type);
      cache.set(file, { body: new Uint8Array(gz ? Bun.gzipSync(raw, { level: 9 }) : raw), gz });
    }
    const { body, gz } = cache.get(file)!;
    return new Response(body, { headers: { "Content-Type": type, ...(gz ? { "Content-Encoding": "gzip" } : {}) } });
  },
});
const base = `http://localhost:${server.port}`;

/* ---------- Scenarios ---------- */
interface Scenario {
  name: string;
  width: number;
  height: number;
  dpr: number;
  mobile: boolean;
  cpu: number;
  /** Network: [latency ms, download bytes/s], or none. */
  net?: [number, number];
  speed: number;
}
const SCENARIOS: Scenario[] = (
  [
    { name: "desktop", width: 1440, height: 900, dpr: 1, mobile: false, cpu: 1, speed: 3000 },
    { name: "mobile-4x", width: 390, height: 844, dpr: 3, mobile: true, cpu: 4, net: [85, 1_125_000], speed: 2500 },
  ] as Scenario[]
).filter((s) => !process.env.PERF_SCENARIO || s.name === process.env.PERF_SCENARIO);

/**
 * PERF_ABLATE switches one suspect off, to attribute rendering cost by difference. Profiling only: these change
 * how the page looks and are never part of a build.
 */
const ABLATE: Record<string, string> = {
  noreveal: ".js .reveal,.js .reveal.seen{opacity:1!important;transform:none!important;transition:none!important}",
  noblur: "*,*::before,*::after{backdrop-filter:none!important;-webkit-backdrop-filter:none!important}",
  nofilter: "*{filter:none!important}",
  noshadow: "*,*::before,*::after{box-shadow:none!important;text-shadow:none!important}",
  nomask: "*{mask-image:none!important;-webkit-mask-image:none!important}",
  nohero: ".hero .field canvas{display:none!important}",
  nofixed: "body::after,.progress{display:none!important}",
  cv: ".sec,.chapter>.opener,.start{content-visibility:auto;contain-intrinsic-size:auto 1200px}",
};
const ablation = process.env.PERF_ABLATE ?? "";

/** Collects paint timings, long tasks and layout shifts from the first byte. */
const OBSERVE = `
window.__perf = { lcp: 0, fcp: 0, longtasks: [], shifts: [], frames: [] };
new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__perf.lcp = e.startTime; }).observe({ type: "largest-contentful-paint", buffered: true });
new PerformanceObserver((l) => { for (const e of l.getEntries()) if (e.name === "first-contentful-paint") window.__perf.fcp = e.startTime; }).observe({ type: "paint", buffered: true });
new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__perf.longtasks.push([e.startTime, e.duration]); }).observe({ type: "longtask", buffered: true });
new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__perf.shifts.push([e.startTime, e.value, (e.sources || []).map((s) => s.node && s.node.nodeName + (s.node.className ? "." + String(s.node.className).split(" ")[0] : "")).join(",")]); }).observe({ type: "layout-shift", buffered: true });
`;
/** With PERF_SEARCH: each interaction's Event Timing, each key's time, and each time results were put in the page. */
const OBSERVE_SEARCH = `
Object.assign(window.__perf, { events: [], keys: [], hits: [] });
new PerformanceObserver((l) => { for (const e of l.getEntries()) if (e.interactionId) window.__perf.events.push([e.name, e.startTime, e.duration, e.interactionId]); }).observe({ type: "event", durationThreshold: 16, buffered: true });
addEventListener("keydown", () => window.__perf.keys.push(performance.now()), true);
document.addEventListener("DOMContentLoaded", () => new MutationObserver((rs) => {
  if (rs.some((r) => [...r.addedNodes].some((n) => n.nodeType === 1 && (n.matches(".hit") || n.querySelector(".hit")))))
    window.__perf.hits.push([performance.now(), document.querySelectorAll(".hit p").length]);
}).observe(document.body, { childList: true, subtree: true }));
`;

const pct = (xs: number[], p: number) => {
  if (!xs.length) return 0;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor((p / 100) * s.length))]!;
};
const median = (xs: number[]) => pct(xs, 50);
const round = (v: number, d = 1) => Math.round(v * 10 ** d) / 10 ** d;

async function open(s: Scenario) {
  const browser = await chromium.launch({ executablePath: chrome });
  const context = await browser.newContext({
    viewport: { width: s.width, height: s.height },
    deviceScaleFactor: s.dpr,
    isMobile: s.mobile,
    hasTouch: s.mobile,
  });
  const page = await context.newPage();
  await page.addInitScript(OBSERVE);
  if (SEARCH.length) await page.addInitScript(OBSERVE_SEARCH);
  if (ABLATE[ablation])
    await page.addInitScript(`document.addEventListener("DOMContentLoaded", () => { const s = document.createElement("style"); s.textContent = ${JSON.stringify(ABLATE[ablation])}; document.head.append(s); });`);
  const cdp = await context.newCDPSession(page);
  if (ablation === "reduced") await cdp.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  if (s.cpu > 1) await cdp.send("Emulation.setCPUThrottlingRate", { rate: s.cpu });
  if (s.net) {
    await cdp.send("Network.enable");
    await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: s.net[0], downloadThroughput: s.net[1], uploadThroughput: 750_000 });
  }
  return { browser, page, cdp };
}

/** Scrolls from the top to the bottom with one synthetic gesture, recording a timestamp every frame. */
async function scrollThrough(page: Page, cdp: CDPSession, s: Scenario) {
  const height = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
  await page.evaluate(() => {
    const p = (window as unknown as { __perf: { frames: number[]; recording: boolean } }).__perf;
    p.frames = [];
    p.recording = true;
    const tick = (t: number) => {
      if (!p.recording) return;
      p.frames.push(t);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
  const t0 = await page.evaluate(() => (performance.mark("perf-scroll-start"), performance.now()));
  if (SCROLL)
    await cdp.send("Input.synthesizeScrollGesture", {
      x: Math.round(s.width / 2),
      y: Math.round(s.height * 0.6),
      yDistance: -height,
      speed: s.speed,
      gestureSourceType: s.mobile ? "touch" : "mouse",
      preventFling: true,
    });
  const t1 = await page.evaluate(() => (performance.mark("perf-scroll-end"), performance.now()));
  await page.evaluate(() => ((window as unknown as { __perf: { recording: boolean } }).__perf.recording = false));
  return { t0, t1, height };
}

/**
 * Opens search the way a reader does (a tap or click on the header's search, which on the search page focuses its
 * box) and types each term at 150 ms a key, clearing the box between terms. For each term: how long after its last
 * key the last batch of page results was put in the page, waiting until results have been still for a second.
 */
async function searchThrough(page: Page, s: Scenario) {
  type P = { __perf: { keys: number[]; hits: [number, number][] } };
  const t0 = await page.evaluate(() => (performance.mark("perf-search-start"), performance.now()));
  const opener = (await page.$("#query")) ? "#query" : ".top .find";
  if (s.mobile) await page.tap(opener);
  else await page.click(opener);
  await page.waitForTimeout(800);
  const shown: number[] = [];
  for (const [i, term] of SEARCH.entries()) {
    if (i) {
      await page.keyboard.press("ControlOrMeta+A");
      await page.keyboard.press("Backspace");
      await page.waitForTimeout(800);
    }
    await page.keyboard.type(term, { delay: 150 });
    const last = await page.evaluate(() => (window as unknown as P).__perf.keys.at(-1)!);
    // Page results put in the page after the last key; done once there are some and none came for a second.
    const batches = () => page.evaluate((l) => (window as unknown as P).__perf.hits.filter(([t, d]) => t > l && d > 0).map(([t]) => t), last);
    let count = 0;
    let still = 0;
    for (let waited = 0; waited < 20000 && !(count && still >= 1000); waited += 250) {
      await page.waitForTimeout(250);
      const n = (await batches()).length;
      still = n === count ? still + 250 : 0;
      count = n;
    }
    shown.push(round(((await batches()).at(-1) ?? NaN) - last));
  }
  const t1 = await page.evaluate(() => (performance.mark("perf-search-end"), performance.now()));
  return { t0, t1, shown };
}

/** Main-thread time inside the window, by trace event, and the compositor's dropped frames. */
function digestTrace(events: TraceEvent[], from: number, to: number) {
  const main = new Set<string>();
  for (const e of events) if (e.name === "thread_name" && e.args?.name === "CrRendererMain") main.add(`${e.pid}:${e.tid}`);
  const byName = new Map<string, number>();
  let runTask = 0;
  let longest = 0;
  // Trace timestamps are microseconds on the trace clock; the window comes from the navigation-relative clock,
  // so the window is applied by matching the trace's own first and last scroll-gesture events instead.
  const inWindow = (e: TraceEvent) => e.ts >= from && e.ts <= to;
  // Tasks, script calls, Chrome's accessibility work and layouts on the main thread, to split each task's time and
  // to tell a layout forced by script from one the frame does on its own.
  const tasks: TraceEvent[] = [];
  const scripts: [number, number][] = [];
  const ax: TraceEvent[] = [];
  const layouts: TraceEvent[] = [];
  const styles: TraceEvent[] = [];
  for (const e of events) {
    if (e.ph !== "X" || !e.dur || !main.has(`${e.pid}:${e.tid}`) || !inWindow(e)) continue;
    const ms = e.dur / 1000;
    if (e.name === "RunTask" || e.name === "ThreadControllerImpl::RunTask") {
      runTask += ms;
      longest = Math.max(longest, ms);
      tasks.push(e);
      continue;
    }
    byName.set(e.name, (byName.get(e.name) ?? 0) + ms);
    if (SCRIPT.has(e.name)) scripts.push([e.ts, e.ts + e.dur]);
    else if (e.name === "LocalFrameView::RunAccessibilitySteps") ax.push(e);
    else if (e.name === "Layout") layouts.push(e);
    else if (e.name === "UpdateLayoutTree") styles.push(e);
  }
  const inside = (spans: [number, number][], ts: number) => spans.some(([a, b]) => a <= ts && ts < b);
  // Chrome reports most tasks twice, a ThreadControllerImpl::RunTask inside a RunTask, so mainBusyMs counts them
  // twice (kept as it was, to compare with earlier runs). Below, each task is counted once.
  tasks.sort((a, b) => a.ts - b.ts || b.dur! - a.dur!);
  const once: TraceEvent[] = [];
  for (const t of tasks) if (!once.length || t.ts >= once.at(-1)!.ts + once.at(-1)!.dur!) once.push(t);
  // Each long task's blocking time with and without the accessibility work inside it.
  let tbt = 0;
  let tbtNoAx = 0;
  let longTasks = 0;
  for (const t of once) {
    const ms = t.dur! / 1000;
    if (ms <= 50) continue;
    longTasks++;
    const own = ax.filter((a) => a.ts >= t.ts && a.ts < t.ts + t.dur!).reduce((s, a) => s + a.dur! / 1000, 0);
    tbt += ms - 50;
    tbtNoAx += Math.max(0, ms - own - 50);
  }
  const forced = layouts.filter((l) => inside(scripts, l.ts));
  const forcedStyles = styles.filter((l) => inside(scripts, l.ts));
  let presented = 0;
  let dropped = 0;
  let partial = 0;
  for (const e of events) {
    if (e.name !== "PipelineReporter" || e.ph !== "b" || !inWindow(e)) continue;
    const state = ((e.args?.frame_reporter ?? e.args?.chrome_frame_reporter) as { state?: string } | undefined)?.state;
    if (state === "STATE_DROPPED") dropped++;
    else if (state === "STATE_PRESENTED_PARTIAL") partial++;
    else if (state === "STATE_PRESENTED_ALL") presented++;
  }
  const top = [...byName.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([n, v]) => [n, round(v)] as [string, number]);
  return {
    mainBusyMs: round(runTask),
    busyOnceMs: round(once.reduce((s, t) => s + t.dur! / 1000, 0)),
    longestTaskMs: round(longest),
    longTasks,
    tbt: round(tbt),
    tbtNoAx: round(tbtNoAx),
    axMs: round(ax.reduce((s, a) => s + a.dur! / 1000, 0)),
    layouts: layouts.length,
    layoutMs: round(layouts.reduce((s, l) => s + l.dur! / 1000, 0)),
    forcedLayouts: forced.length,
    forcedLayoutMs: round(forced.reduce((s, l) => s + l.dur! / 1000, 0)),
    forcedStyles: forcedStyles.length,
    forcedStyleMs: round(forcedStyles.reduce((s, l) => s + l.dur! / 1000, 0)),
    top,
    frames: { presented, partial, dropped },
  };
}
/** Trace events that run page script; a layout inside one was forced by it. */
const SCRIPT = new Set(["FunctionCall", "EvaluateScript", "v8.evaluateModule", "FireAnimationFrame", "TimerFire", "EventDispatch", "v8.callFunction"]);
interface TraceEvent {
  name: string;
  ph: string;
  ts: number;
  dur?: number;
  pid: number;
  tid: number;
  args?: Record<string, unknown>;
}

async function trace(browser: Browser, page: Page, during: () => Promise<void>): Promise<TraceEvent[]> {
  await browser.startTracing(page, {
    categories: ["blink.user_timing", "devtools.timeline", "disabled-by-default-devtools.timeline", "disabled-by-default-devtools.timeline.frame", "benchmark", "cc", "viz", "toplevel", "input", "latencyInfo"],
  });
  await during();
  const buffer = await browser.stopTracing();
  const parsed = JSON.parse(buffer.toString()) as { traceEvents: TraceEvent[] } | TraceEvent[];
  return Array.isArray(parsed) ? parsed : parsed.traceEvents;
}

const chrome = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome"].find(existsSync);
const results: Record<string, unknown> = {};
for (const s of SCENARIOS) {
  const runs: Record<string, unknown>[] = [];
  for (let r = 0; r < RUNS; r++) {
    const { browser, page, cdp } = await open(s);
    let scroll = { t0: 0, t1: 0, height: 0 };
    let traceWindow: [number, number] = [0, 0];
    let search = { t0: 0, t1: 0, shown: [] as number[] };
    const events = await trace(browser, page, async () => {
      await page.goto(base + PAGE, { waitUntil: "load" });
      await page.waitForTimeout(3000);
      scroll = await scrollThrough(page, cdp, s);
      await page.waitForTimeout(400);
      if (SEARCH.length) search = await searchThrough(page, s);
    });
    // The page's own marks bound the scroll on the trace clock.
    const mark = (name: string) => events.find((e) => e.name === name)?.ts;
    traceWindow = [mark("perf-scroll-start") ?? 0, mark("perf-scroll-end") ?? Infinity];
    // The load window: from this page's navigation to the start of the scroll.
    const navigated = events.find((e) => e.name === "navigationStart" && String((e.args?.data as { documentLoaderURL?: string } | undefined)?.documentLoaderURL ?? "").startsWith("http"))?.ts ?? 0;
    const loadDigest = digestTrace(events, navigated, traceWindow[0]);
    const searchDigest = SEARCH.length ? digestTrace(events, mark("perf-search-start") ?? 0, mark("perf-search-end") ?? Infinity) : undefined;
    if (r === 0) writeFileSync(join(dir, `${s.name}-trace.json`), JSON.stringify(events));
    const m = await page.evaluate(() => {
      const p = (window as unknown as { __perf: { lcp: number; fcp: number; longtasks: [number, number][]; shifts: [number, number, string][]; frames: number[]; events?: [string, number, number, number][] } }).__perf;
      const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
      const res = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
      const fonts = res.filter((e) => e.name.includes("/fonts/")).map((e) => [e.name.split("/").pop(), Math.round(e.responseEnd)]);
      return {
        fcp: p.fcp,
        lcp: p.lcp,
        dcl: nav.domContentLoadedEventEnd,
        load: nav.loadEventEnd,
        transferKB: Math.round((nav.transferSize + res.reduce((t, e) => t + e.transferSize, 0)) / 1024),
        domNodes: document.getElementsByTagName("*").length,
        heapMB: Math.round(((performance as unknown as { memory?: { usedJSHeapSize: number } }).memory?.usedJSHeapSize ?? 0) / 1e5) / 10,
        longtasks: p.longtasks,
        shifts: p.shifts,
        frames: p.frames,
        fonts,
        events: p.events ?? [],
      };
    });
    await browser.close();
    // Search: the longest Event Timing entry of each interaction (input to the next paint), the opening one first.
    const interactions = new Map<number, number>();
    for (const [, start, duration, id] of m.events)
      if (start >= search.t0 && start <= search.t1) interactions.set(id, Math.max(interactions.get(id) ?? 0, duration));
    const [openMs = 0, ...keyMs] = [...interactions.values()];
    const fi = m.frames.slice(1).map((t, i) => t - m.frames[i]!);
    const loadTasks = m.longtasks.filter(([t]) => t < scroll.t0);
    const scrollTasks = m.longtasks.filter(([t]) => t >= scroll.t0 && t <= scroll.t1);
    const digest = digestTrace(events, traceWindow[0], traceWindow[1]);
    runs.push({
      fcp: round(m.fcp),
      lcp: round(m.lcp),
      load: round(m.load),
      tbt: round(loadTasks.reduce((t, [, d]) => t + Math.max(0, d - 50), 0)),
      clsLoad: round(m.shifts.filter(([t]) => t < scroll.t0).reduce((t, [, v]) => t + v, 0), 4),
      clsScroll: round(m.shifts.filter(([t]) => t >= scroll.t0).reduce((t, [, v]) => t + v, 0), 4),
      shiftSources: [...new Set(m.shifts.map(([, , src]) => src))].slice(0, 6),
      transferKB: m.transferKB,
      domNodes: m.domNodes,
      heapMB: m.heapMB,
      fonts: m.fonts,
      scrollMs: round(scroll.t1 - scroll.t0),
      frames: fi.length,
      frameP50: round(median(fi)),
      frameP95: round(pct(fi, 95)),
      frameP99: round(pct(fi, 99)),
      frameMax: round(Math.max(0, ...fi)),
      janky: fi.filter((d) => d > 25).length,
      severe: fi.filter((d) => d > 50).length,
      scrollLongTasks: scrollTasks.length,
      scrollLongTaskMs: round(scrollTasks.reduce((t, [, d]) => t + d, 0)),
      compositor: digest.frames,
      mainBusyMs: digest.mainBusyMs,
      scrollBusyOnceMs: digest.busyOnceMs,
      longestTaskMs: digest.longestTaskMs,
      scrollAxMs: digest.axMs,
      scrollLayouts: digest.layouts,
      scrollForcedLayouts: digest.forcedLayouts,
      scrollForcedLayoutMs: digest.forcedLayoutMs,
      scrollForcedStyles: digest.forcedStyles,
      scrollForcedStyleMs: digest.forcedStyleMs,
      top: digest.top,
      loadTrace: { busyMs: loadDigest.busyOnceMs, tbt: loadDigest.tbt, tbtNoAx: loadDigest.tbtNoAx, longTasks: loadDigest.longTasks, longestTaskMs: loadDigest.longestTaskMs, axMs: loadDigest.axMs, layouts: loadDigest.layouts, layoutMs: loadDigest.layoutMs, forcedLayouts: loadDigest.forcedLayouts, top: loadDigest.top },
      ...(searchDigest && {
        search: {
          shownMs: search.shown,
          openMs,
          keyMaxMs: Math.max(0, ...keyMs),
          keyP50Ms: median(keyMs),
          slowKeys: keyMs.length,
          busyMs: searchDigest.busyOnceMs,
          longTasks: searchDigest.longTasks,
          longestTaskMs: searchDigest.longestTaskMs,
          axMs: searchDigest.axMs,
          top: searchDigest.top,
        },
      }),
    });
    writeFileSync(join(dir, `${s.name}-run${r + 1}.json`), JSON.stringify(runs.at(-1), null, 1));
    console.log(
      `${s.name} run ${r + 1}: p95 ${runs.at(-1)!.frameP95} ms, janky ${runs.at(-1)!.janky}, dropped ${digest.frames.dropped}/${digest.frames.presented + digest.frames.partial + digest.frames.dropped}, busy ${digest.mainBusyMs} ms (each task once ${digest.busyOnceMs}, ax ${digest.axMs}), forced layouts ${digest.forcedLayouts} styles ${digest.forcedStyles}; load: fcp ${round(m.fcp)} lcp ${round(m.lcp)} cls ${round(m.shifts.filter(([t]) => t < scroll.t0).reduce((t, [, v]) => t + v, 0), 4)} trace tbt ${loadDigest.tbt} (no ax ${loadDigest.tbtNoAx}) layouts ${loadDigest.layouts}` +
        (searchDigest ? `; search: shown ${search.shown.join("/")} ms, open ${openMs} ms, keys max ${Math.max(0, ...keyMs)} ms` : ""),
    );
  }

  // One run with the JavaScript sampler on, for attribution; it is not part of the timing summary.
  if (!process.env.PERF_QUICK) {
    const { browser, page, cdp } = await open(s);
    await page.goto(base + PAGE, { waitUntil: "load" });
    await cdp.send("Profiler.enable");
    await cdp.send("Profiler.setSamplingInterval", { interval: 200 });
    await cdp.send("Profiler.start");
    await page.waitForTimeout(2500);
    await scrollThrough(page, cdp, s);
    const { profile } = (await cdp.send("Profiler.stop")) as unknown as { profile: CpuProfile };
    writeFileSync(join(dir, `${s.name}.cpuprofile`), JSON.stringify(profile));
    results[`${s.name}:js`] = selfTime(profile);
    await browser.close();
  }
  // One run measuring how much of the viewport is still blank, waiting for its entrance, as the page scrolls.
  if (!process.env.PERF_QUICK) {
    const { browser, page, cdp } = await open(s);
    await page.goto(base + PAGE, { waitUntil: "load" });
    await page.waitForTimeout(2500);
    await page.evaluate(() => {
      const p = window as unknown as { __gap: number[]; __gapOn: boolean };
      p.__gap = [];
      p.__gapOn = true;
      let n = 0;
      const tick = () => {
        if (!p.__gapOn) return;
        if (n++ % 4 === 0) {
          let blank = 0;
          for (const el of document.querySelectorAll<HTMLElement>(".reveal, .fig")) {
            const b = el.getBoundingClientRect();
            if (b.bottom < 0 || b.top > innerHeight || b.width === 0) continue;
            if (Number(getComputedStyle(el).opacity) < 0.35) blank += (Math.min(innerHeight, b.bottom) - Math.max(0, b.top)) * Math.min(innerWidth, b.width);
          }
          p.__gap.push(Math.min(1, blank / (innerWidth * innerHeight)));
        }
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    await scrollThrough(page, cdp, s);
    const gap = await page.evaluate(() => {
      const p = window as unknown as { __gap: number[]; __gapOn: boolean };
      p.__gapOn = false;
      return p.__gap;
    });
    results[`${s.name}:blank`] = { meanPct: round((gap.reduce((a, b) => a + b, 0) / Math.max(1, gap.length)) * 100), p95Pct: round(pct(gap, 95) * 100), framesOver25Pct: gap.filter((g) => g > 0.25).length, samples: gap.length };
    await browser.close();
  }

  const num = (k: string) => runs.map((r) => r[k] as number);
  results[s.name] = {
    runs: runs.length,
    fcp: median(num("fcp")),
    lcp: median(num("lcp")),
    load: median(num("load")),
    tbt: median(num("tbt")),
    clsLoad: median(num("clsLoad")),
    clsScroll: median(num("clsScroll")),
    transferKB: median(num("transferKB")),
    domNodes: median(num("domNodes")),
    heapMB: median(num("heapMB")),
    frameP50: median(num("frameP50")),
    frameP95: median(num("frameP95")),
    frameP99: median(num("frameP99")),
    frameMax: median(num("frameMax")),
    janky: median(num("janky")),
    severe: median(num("severe")),
    droppedPct: median(runs.map((r) => {
      const c = r.compositor as { presented: number; partial: number; dropped: number };
      return round((100 * c.dropped) / Math.max(1, c.presented + c.partial + c.dropped));
    })),
    scrollLongTasks: median(num("scrollLongTasks")),
    scrollLongTaskMs: median(num("scrollLongTaskMs")),
    mainBusyMs: median(num("mainBusyMs")),
    scrollBusyOnceMs: median(num("scrollBusyOnceMs")),
    longestTaskMs: median(num("longestTaskMs")),
    scrollAxMs: median(num("scrollAxMs")),
    scrollForcedLayouts: median(num("scrollForcedLayouts")),
    scrollForcedLayoutMs: median(num("scrollForcedLayoutMs")),
    scrollForcedStyles: median(num("scrollForcedStyles")),
    scrollForcedStyleMs: median(num("scrollForcedStyleMs")),
    loadTrace: Object.fromEntries(
      (["busyMs", "tbt", "tbtNoAx", "longTasks", "longestTaskMs", "axMs", "layouts", "layoutMs", "forcedLayouts"] as const).map((k) => [
        k,
        median(runs.map((r) => (r.loadTrace as Record<string, number>)[k]!)),
      ]),
    ),
    ...(SEARCH.length && {
      search: Object.fromEntries(
        (["openMs", "keyMaxMs", "keyP50Ms", "busyMs", "longTasks", "longestTaskMs", "axMs"] as const).map((k) => [
          k,
          median(runs.map((r) => (r.search as Record<string, number>)[k]!)),
        ]),
      ),
      searchShownMs: SEARCH.map((_, i) => median(runs.map((r) => (r.search as { shownMs: number[] }).shownMs[i]!))),
    }),
    top: runs[Math.floor(runs.length / 2)]!.top,
    shiftSources: runs[0]!.shiftSources,
    fonts: runs[0]!.fonts,
  };
}
server.stop();

interface CpuProfile {
  nodes: { id: number; callFrame: { functionName: string; url: string; lineNumber: number }; children?: number[] }[];
  samples: number[];
  timeDeltas: number[];
}
function selfTime(p: CpuProfile) {
  const byId = new Map(p.nodes.map((n) => [n.id, n]));
  const self = new Map<string, number>();
  p.samples.forEach((id, i) => {
    const n = byId.get(id)!;
    const f = n.callFrame;
    const key = `${f.functionName || "(anonymous)"} ${f.url.split("/").pop()}:${f.lineNumber + 1}`;
    self.set(key, (self.get(key) ?? 0) + (p.timeDeltas[i] ?? 0) / 1000);
  });
  return [...self.entries()]
    .filter(([k]) => !/^\((idle|program|garbage collector)\)/.test(k))
    .sort((a, b) => b[1] - a[1])
    .slice(0, 15)
    .map(([k, v]) => [k, round(v)]);
}

const fingerprint = {
  label,
  page: PAGE,
  build: out,
  ...(SEARCH.length && { search: SEARCH }),
  sha: execSync("git rev-parse --short HEAD", { cwd: root }).toString().trim(),
  dirty: execSync("git status --porcelain -- src static", { cwd: root }).toString().trim().length > 0,
  when: new Date().toISOString(),
  cpu: execSync("sysctl -n machdep.cpu.brand_string 2>/dev/null || cat /proc/cpuinfo | grep 'model name' | head -1").toString().trim(),
  cores: execSync("sysctl -n hw.ncpu 2>/dev/null || nproc").toString().trim(),
  os: execSync("uname -sr").toString().trim(),
  chrome: execSync(`"${chrome}" --version`).toString().trim(),
  bun: Bun.version,
  headless: true,
};
writeFileSync(join(dir, "summary.json"), JSON.stringify({ fingerprint, results }, null, 1));
console.log(JSON.stringify({ fingerprint, results }, null, 1));
