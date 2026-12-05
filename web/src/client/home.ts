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
// Under html.cv, home.css lets a section far from the screen skip layout and paint, holding the height the browser
// recorded for it when it was last laid out. That height has to be its height now: a stale one makes the page the
// wrong length, and the frame the class goes on, it can make scroll anchoring move the page by the difference. So the
// class goes on only after the page has loaded and its fonts are in, and only at the third frame in a row in which no
// section has changed size (figures that load near the screen change theirs). It comes off again whenever the width
// changes or a font arrives: the whole page is then laid out again, as every frame was before, until it is still.
const root = document.documentElement;
let started = false;
let width = 0;
let pending = 0;
function settle() {
  cancelAnimationFrame(pending);
  let frames = 0;
  const count = () => {
    if (++frames < 3) pending = requestAnimationFrame(count);
    else root.classList.add("cv");
  };
  pending = requestAnimationFrame(count);
}
function layOutWhole() {
  root.classList.remove("cv");
  settle();
}
// Reported after layout, in the frame a section changed size; only counts while the class is off.
const sizes = new ResizeObserver(() => {
  if (started && !root.classList.contains("cv")) settle();
});
for (const el of document.querySelectorAll(".sec, .chapter > .opener")) sizes.observe(el);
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
