/** The home page's behaviour: entrances, tabs, the chapter marker, and figures that load as they come near. */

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

/* ---------- The chapter being read, marked in the header ---------- */
const spies = [...document.querySelectorAll<HTMLElement>("[data-spy]")];
const chapters = [...document.querySelectorAll<HTMLElement>("[data-chapter]")];
let current = "";
let queued = 0;
const spy = () => {
  queued = 0;
  const line = innerHeight * 0.42;
  const hit = chapters.find((c) => {
    const box = c.getBoundingClientRect();
    return box.top <= line && box.bottom > line;
  });
  const id = hit?.dataset.chapter ?? "";
  if (id === current) return;
  current = id;
  for (const a of spies) {
    if (a.dataset.spy === id) a.setAttribute("aria-current", "true");
    else a.removeAttribute("aria-current");
  }
};
addEventListener("scroll", () => (queued ||= requestAnimationFrame(spy)), { passive: true });
spy();
