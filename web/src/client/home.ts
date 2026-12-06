/** The home page's behaviour: entrances, tabs, and figures that load as they come near. */

const figures: Record<string, () => Promise<{ default: (root: HTMLElement) => void | Promise<void> }>> = {
  hero: () => import("../figures/hero"),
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

async function mount(el: HTMLElement) {
  const load = figures[el.dataset.fig!];
  if (!load) return;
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
for (const el of document.querySelectorAll(".reveal, .fig")) shown.observe(el);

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
  // Listening in the capture phase puts this frame callback ahead of site.js's, so this one reads the scroll position
  // first and site.js's read then shares the same layout; a class written here (rarely) is layout the frame needs
  // anyway.
  let queued = 0;
  const placeSoon = () =>
    (queued ||= requestAnimationFrame(() => {
      queued = 0;
      place();
    }));
  addEventListener("scroll", placeSoon, { passive: true, capture: true });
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

/* ---------- Tabs: arrow keys move between them, as the ARIA pattern expects ---------- */
for (const box of document.querySelectorAll<HTMLElement>("[data-tabs]")) {
  const tabs = [...box.querySelectorAll<HTMLButtonElement>(":scope > .tablist > [role=tab]")];
  const pick = (tab: HTMLButtonElement, focus = false) => {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls")!);
      if (panel) panel.hidden = !on;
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
