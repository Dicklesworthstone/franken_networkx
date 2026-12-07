/** The home page's behaviour: entrances, tabs, and figures that load as they come near. */

const figures: Record<string, () => Promise<{ default: (root: HTMLElement) => void | Promise<void> }>> = {
  hero: () => import("../figures/hero"),
  jobs: () => import("../figures/jobs"),
  dispatch: () => import("../figures/dispatch"),
  city: () => import("../figures/city"),
  networks: () => import("../figures/networks"),
  race: () => import("../figures/race"),
  ties: () => import("../figures/ties"),
  battery: () => import("../figures/battery"),
  kernels: () => import("../figures/kernels"),
  witness: () => import("../figures/witness"),
  parse: () => import("../figures/parse"),
  gate: () => import("../figures/gate"),
  flow: () => import("../figures/flow"),
};

/** Figures already started, whichever way they were found near. */
const begun = new WeakSet<HTMLElement>();
async function mount(el: HTMLElement) {
  const load = figures[el.dataset.fig!];
  if (!load || begun.has(el)) return;
  begun.add(el);
  try {
    await (await load()).default(el);
    el.dataset.ready = "";
  } catch (error) {
    console.error(`Figure ${el.dataset.fig} did not start`, error);
    const note = document.createElement("p");
    note.className = "failed";
    note.textContent = `This figure didn't start: ${error instanceof Error ? error.message : String(error)}. Reloading the page usually brings it back.`;
    el.append(note);
  }
}

/* ---------- Euler's city ends on a whole pixel ---------- */
// The city section's height is a sum of fractional line heights and a map sized by its aspect ratio. Left fractional,
// it would put every section below it at another subpixel offset, where their text renders differently. A spacer at its
// foot (home.css) makes up the difference to the next whole pixel, in layout units (1/64 px), whenever it resizes.
const citySection = document.getElementById("city");
if (citySection) {
  let whole = 0;
  new ResizeObserver(() => {
    const own = citySection.getBoundingClientRect().height - whole;
    const next = Math.round((Math.ceil(own - 1 / 128) - own) * 64) / 64;
    if (Math.abs(next - whole) < 1 / 128) return;
    whole = next;
    citySection.style.setProperty("--whole", `${whole}px`);
  }).observe(citySection);
}

const near = new IntersectionObserver(
  (entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      near.unobserve(e.target);
      void mount(e.target as HTMLElement);
    }
  },
  { rootMargin: "900px 0px" },
);
for (const el of document.querySelectorAll<HTMLElement>("[data-fig]")) near.observe(el);
// The hero is the first thing on the page, and the 3D scene it starts (hero3d.ts, with three.js: 135 KB) is asked for
// only once the hero's own module has arrived and run. Left to the observer, that chain starts when the observer's
// first report arrives, in a task after the first frame; and on a slow phone a module that arrives then still waits to
// run behind the frames, the load event and the relayout that the last font to arrive brings. So on a load at the top
// of the page (no #fragment to jump to), the hero starts in the first frame, from the same test the observer makes
// (within 900px of the screen), and its scene is fetched alongside it, so both are here when the hero runs.
const hero = document.querySelector<HTMLElement>('[data-fig="hero"]');
if (hero && !location.hash)
  requestAnimationFrame(() => {
    const box = hero.getBoundingClientRect();
    if (box.bottom < -900 || box.top > innerHeight + 900 || box.right < 0 || box.left > innerWidth) return;
    near.unobserve(hero);
    void mount(hero);
    // The same test hero.ts makes before it asks for the scene. Its own import shares this one's result, so a scene that
    // fails to load still leaves the flat hero, as before.
    if (typeof WebGL2RenderingContext === "function") import("../figures/hero3d").catch(() => undefined);
  });

const shown = new IntersectionObserver(
  (entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      shown.unobserve(e.target);
      e.target.classList.add("seen");
    }
  },
  { rootMargin: "0px 0px -6% 0px", threshold: 0.02 },
);
const entering = [...document.querySelectorAll<HTMLElement>(".reveal, .fig")];
for (const el of entering) shown.observe(el);

/* ---------- Sections far from the screen skip rendering ---------- */
// A section marked far skips layout and paint (content-visibility: auto) and holds the height the browser recorded for
// it when it was last laid out. The rule that does it is written below into a style element, only for the exact
// viewport width at which those heights were recorded. Four rules keep the page exactly as it was without it:
// - A section is far only while it is more than 1200px from the screen, and that is decided in the animation frame
//   of every scroll, before the frame is laid out, so a section that reaches the screen, even by a jump, is laid out
//   and painted in that same frame and is never contained while on screen. 1200px is more than the 900px at which a
//   figure loads, so a figure's section is always laid out by then and the figure's observer sees it where it is.
//   The decision compares the scroll position with where each section was last measured (see chart below), so a
//   scroll frame asks layout for nothing but the scroll position.
// - A far section's recorded height must be its height now; a stale one makes the page the wrong length and moves
//   what is on screen when the section is next laid out. So the rule is written only after the page has loaded with
//   its fonts, at the third frame in a row in which no section changed size.
// - At any other width the rule's media query stops matching in the browser's first layout at that width, before any
//   script runs, so a resized page is laid out whole, as before, and scroll anchoring sees the same layout. The rule is
//   cleared then, and when a font arrives, and written again for the new width once the page is still.
// - A far section whose content changes (a figure still filling in) is laid out again until it has been still for a
//   quarter of a second, so its height never falls behind its content.
const sections = [...document.querySelectorAll<HTMLElement>(".sec, .chapter > .opener")];
const NEAR = 1200;
const QUIET = 250;
const rule = document.head.appendChild(document.createElement("style"));
const changedAt = new Map<Element, number>();
let started = false;
let skipping = false;
let width = 0;
let pending = 0;
// Where each section starts and ends on the page, in CSS pixels from the top of the document. Reading every section's
// box in every scroll frame is work the frame does not need: the positions change only when something on the page
// changes size, and the observer below reports every such change after layout and before paint, where reading layout
// forces nothing. Then the sections are measured again, and a decision already taken in that frame from the old
// positions is taken again, so a frame is never painted from positions that are out of date.
const tops: number[] = [];
const bottoms: number[] = [];
const far: boolean[] = [];
let charted = false;
/** The frame (its timeline time) in which the sections were last placed. */
let placedIn: CSSNumberish | null = NaN;
/** Measures every section. Says whether any moved. */
function chart() {
  const y = scrollY;
  let moved = false;
  sections.forEach((s, i) => {
    const box = s.getBoundingClientRect();
    if (box.top + y !== tops[i] || box.bottom + y !== bottoms[i]) moved = true;
    tops[i] = box.top + y;
    bottoms[i] = box.bottom + y;
  });
  charted = true;
  return moved;
}
// The browser rounds a box to single precision, so a remembered position can be off by a hundredth of a pixel; a
// section within a pixel of either edge of the band is measured, so it is decided exactly as layout would.
const EDGE = 1;
function place() {
  if (!skipping) return;
  if (!charted) chart();
  placedIn = document.timeline.currentTime;
  const now = performance.now();
  const below = innerHeight + NEAR;
  // Everything is read before any class is written, so the frame's layout is not repeated.
  const y = scrollY;
  for (let i = 0; i < sections.length; i++) {
    let top = tops[i]! - y;
    let bottom = bottoms[i]! - y;
    if (Math.abs(bottom + NEAR) < EDGE || Math.abs(top - below) < EDGE) {
      const box = sections[i]!.getBoundingClientRect();
      top = box.top;
      bottom = box.bottom;
    }
    far[i] = (bottom < -NEAR || top > below) && now - (changedAt.get(sections[i]!) ?? -Infinity) >= QUIET;
  }
  let moved = false;
  sections.forEach((s, i) => {
    if (s.classList.contains("far") === far[i]) return;
    s.classList.toggle("far", far[i]);
    moved = true;
  });
  if (moved) watch();
}
// Everything that can move a section when it changes size: the section, the sections and blocks before it, and what
// holds them. Made before the observer below, so in a frame where both report, the positions are new by the time
// that one places the sections.
const geometry = new ResizeObserver(() => {
  if (chart() && skipping && placedIn === document.timeline.currentTime) place();
});
const moving = new Set<Element>();
for (const s of sections)
  for (let n: Element | null = s; n && n !== document.body; n = n.parentElement) {
    moving.add(n);
    for (let p = n.previousElementSibling; p; p = p.previousElementSibling) moving.add(p);
  }
for (const n of moving) geometry.observe(n, { box: "border-box" });
const changes = new MutationObserver((records) => {
  const now = performance.now();
  for (const r of records) {
    const node = r.target instanceof Element ? r.target : r.target.parentElement;
    const section = node?.closest<HTMLElement>(".sec, .chapter > .opener");
    if (!section) continue;
    changedAt.set(section, now);
    if (section.classList.contains("far")) section.classList.remove("far");
  }
});
/** Watches the far sections, and only those, for changes to their content. */
function watch() {
  changes.disconnect();
  for (const s of sections)
    if (s.classList.contains("far")) changes.observe(s, { subtree: true, childList: true, attributes: true, characterData: true });
}
function settle() {
  cancelAnimationFrame(pending);
  let frames = 0;
  const count = () => {
    if (++frames < 3) return void (pending = requestAnimationFrame(count));
    rule.textContent = `@media (width: ${innerWidth}px) { .sec.far, .chapter > .opener.far { content-visibility: auto; } }`;
    skipping = true;
    place();
  };
  pending = requestAnimationFrame(count);
}
function layOutWhole() {
  rule.textContent = "";
  skipping = false;
  settle();
}
// Reported after layout, in the frame a section changed size: before the rule is written, the count starts again;
// after, the sections may have moved nearer or farther.
const sizes = new ResizeObserver(() => {
  if (!started) return;
  if (skipping) place();
  else settle();
});
for (const s of sections) sizes.observe(s);
function skipFarSections() {
  started = true;
  width = innerWidth;
  addEventListener("resize", () => {
    if (innerWidth === width) return;
    width = innerWidth;
    layOutWhole();
  });
  document.fonts.addEventListener("loadingdone", layOutWhole);
  layOutWhole();
}
const loaded = () => void document.fonts.ready.then(skipFarSections);
if (document.readyState === "complete") loaded();
else addEventListener("load", loaded, { once: true });

/* ---------- Entrances that keep up with a fast scroll ---------- */
// An entrance starts when the observer above sees its element 6% of the screen up from the bottom, a frame after it
// gets there, and its fade then takes 65 ms to pass a third of its opacity. At reading speed, up to about 600 px/s,
// the whole entrance plays out while the element is in the bottom third of the screen. Faster than that, the scroll
// carries the element far up the screen before it shows, and the screen sits empty where it will be. So:
// - While the page moves faster than READING, both since the last frame and on average over the last WINDOW, each
//   element starts its entrance in the first frame that finds it on the screen, part-way: where the same fade and
//   rise would be had they started `ahead` seconds before the element came on, so it shows already a third visible
//   and finishes on screen.
// - A jump, more than half a screen in one frame, shows at once, in the frame of the jump, everything it lands past
//   the observer's line, as it will be once settled. What it lands below the line waits for the observer.
// Slower than READING nothing here acts, and every entrance is the observer's, as before. Nothing acts before the page
// has loaded either (a load at /#id enters as before), nor when the visitor asks for less motion.
/** Scroll speed, in px/s, above which entrances are timed to the scroll: a third above reading speed, so that the
 * unevenness of frames never brings a scroll at reading speed over it. */
const READING = 800;
/** The span, in ms, of the average speed: long enough that one notch of a mouse wheel (100px at once) stays under. */
const WINDOW = 200;
/** Seconds the entrance's fade (0.9 s, --ease) takes to pass a third of its opacity. */
const FADE = 0.065;
const calm = matchMedia("(prefers-reduced-motion: reduce)");
/** For each element waiting for its entrance, the section that holds it, or -1. */
const holder = entering.map((el) => sections.indexOf(el.closest<HTMLElement>(".sec, .chapter > .opener")!));
const waiting = new Set(entering.keys());
/** Recent scroll positions, as [time, y] pairs: the last one at or before the window's start, then every frame since. */
let trail: number[] = [];
let watching = false;
/** Elements given a timing of their own in this frame; it is taken back next frame, once their transitions exist. */
const timed: HTMLElement[] = [];
function untime() {
  for (const el of timed.splice(0)) {
    el.style.removeProperty("transition-delay");
    if (!el.style.length) el.removeAttribute("style");
  }
}
/** Starts an element's entrance `delay` seconds from now; a negative delay starts it that far through. */
function enter(el: HTMLElement, delay: number) {
  shown.unobserve(el);
  el.style.transitionDelay = `${Math.round(delay * 1000)}ms`;
  el.classList.add("seen");
  if (timed.push(el) === 1) requestAnimationFrame(untime);
}
/** The elements still waiting whose sections reach into the band of the page from `from` to `to`, with their boxes. */
function waitingIn(from: number, to: number) {
  if (!charted) chart();
  const found: [HTMLElement, DOMRect][] = [];
  for (const i of waiting) {
    const el = entering[i]!;
    if (el.classList.contains("seen")) {
      waiting.delete(i);
      continue;
    }
    const s = holder[i]!;
    if (s >= 0 && (bottoms[s]! < from || tops[s]! > to)) continue;
    const box = el.getBoundingClientRect();
    if (box.width || box.height) found.push([el, box]);
  }
  return found;
}
function hasten() {
  if (!watching) return;
  const t = document.timeline.currentTime as number;
  const y = scrollY;
  const n = trail.length;
  if (!n) return void trail.push(t, y);
  const dt = t - trail[n - 2]!;
  if (dt <= 0) return;
  const dy = y - trail[n - 1]!;
  trail.push(t, y);
  while (trail.length > 4 && trail[2]! <= t - WINDOW) trail.splice(0, 2);
  if (calm.matches || !waiting.size || !dy) return;
  const h = innerHeight;
  if (Math.abs(dy) > h / 2) {
    trail = [t, y];
    // The observer's test: at least 2% of the box inside the screen less its bottom 6%. Two pixels of margin keep a box
    // on the edge for the observer, so nothing is shown here that the observer would not show.
    const line = h * 0.94 - 2;
    for (const [el, box] of waitingIn(y, y + h)) {
      const inside = Math.max(0, Math.min(box.bottom, line) - Math.max(box.top, 2)) * Math.max(0, Math.min(box.right, innerWidth) - Math.max(box.left, 0));
      if (inside >= 0.02 * box.width * box.height && inside > 0) enter(el, -1);
    }
    return;
  }
  const v = Math.min(Math.abs(dy) / dt, Math.abs(y - trail[1]!) / WINDOW) * 1000;
  if (v < READING || Math.sign(dy) !== Math.sign(y - trail[1]!)) return;
  // An element is started only once this frame finds it on the screen. Started while it is still below the screen,
  // even by one frame of the scroll, each fade costs the screen its own scroll frames: Chrome drops two to four of
  // them as each such fade begins (68 of 1088 over the harness's desktop scroll). So it starts part-way instead, as if
  // its fade had begun `ahead` seconds before it came on: long enough to pass a third of its opacity, plus a frame by
  // which the screen's scroll can run ahead of this frame's and a frame since the last decision.
  const frame = Math.min(Math.max(dt, 8), 50) / 1000;
  const ahead = FADE + 2 * frame;
  const down = dy > 0;
  for (const [el, box] of waitingIn(y, y + h)) {
    // How far the element has come past the edge it enters by, as a negative distance.
    const d = down ? box.top - h : -box.bottom;
    if (d < 0 && (down ? box.bottom > 0 : box.top < h)) enter(el, d / v - ahead);
  }
}
// One frame callback for every scroll, in the capture phase so that it runs ahead of site.js's: it reads the scroll
// position first and site.js's read then shares the same layout; a class written here is style the frame needs anyway.
let queued = 0;
addEventListener(
  "scroll",
  () =>
    (queued ||= requestAnimationFrame(() => {
      queued = 0;
      place();
      hasten();
    })),
  { passive: true, capture: true },
);
// Positions are compared from the first frame after the page has loaded, where a load at /#id has already scrolled.
const follow = () =>
  requestAnimationFrame((t) => {
    trail = [t, scrollY];
    watching = true;
  });
if (document.readyState === "complete") follow();
else addEventListener("load", follow, { once: true });

/* ---------- Tabs: arrow keys move between them, as the ARIA pattern expects ---------- */
// A box marked data-stack keeps all its panels in one grid cell and shows one by class, so its height is the tallest
// panel's whatever is picked; the others hide their panels.
for (const box of document.querySelectorAll<HTMLElement>("[data-tabs]")) {
  const tabs = [...box.querySelectorAll<HTMLButtonElement>(":scope > [role=tablist] > [role=tab], :scope > * > [role=tablist] > [role=tab]")];
  const stacked = box.hasAttribute("data-stack");
  const pick = (tab: HTMLButtonElement, focus = false) => {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls")!);
      if (panel && stacked) panel.classList.toggle("on", on);
      else if (panel) panel.hidden = !on;
    }
    if (focus) tab.focus();
  };
  for (const t of tabs) {
    t.tabIndex = t.getAttribute("aria-selected") === "true" ? 0 : -1;
    t.addEventListener("click", () => pick(t));
    t.addEventListener("keydown", (e) => {
      const i = tabs.indexOf(t);
      const to =
        e.key === "ArrowRight" || e.key === "ArrowDown"
          ? tabs[(i + 1) % tabs.length]
          : e.key === "ArrowLeft" || e.key === "ArrowUp"
            ? tabs[(i - 1 + tabs.length) % tabs.length]
            : e.key === "Home"
              ? tabs[0]
              : e.key === "End"
                ? tabs.at(-1)
                : undefined;
      if (!to) return;
      e.preventDefault();
      pick(to, true);
    });
  }
}

// The chapter being read is marked in the header by site.js, with the rest of the header's scroll state, so that it
// measures the page in the same moment as the scroll position, before anything on the frame is written.
