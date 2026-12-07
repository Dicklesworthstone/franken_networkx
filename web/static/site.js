const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes))
    if (value !== undefined && value !== false) node.setAttribute(name, value === true ? "" : value);
  node.append(...children.filter((c) => c !== undefined));
  return node;
}
const SEARCH_ICON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/></svg>';

/* ---------- Header ---------- */
const bar = $(".progress i");
// The mark is a small graph. As the page scrolls, a breadth-first search walks it from the top node.
const order = [1, 0, 2, 4, 3];
const nodes = $$(".top .mark .v");
// The home page marks the chapter being read: the one whose box spans a line 42% of the way down the viewport, none
// when the line is above the first chapter or below the last.
const spies = $$("[data-spy]");
const chapters = $$("[data-chapter]");
let current = "";
// How far the page can scroll. It changes only when the page or the window changes size (figures change the page's
// height as they load), so it is measured then, not on every scroll frame. Says whether it changed.
let room = 0;
function measure() {
  const was = room;
  room = document.documentElement.scrollHeight - innerHeight;
  return room !== was;
}
// Where each chapter starts and ends on the page, in CSS pixels from the top of the document. They change only when
// something on the page changes size, which the observer below reports after layout and before paint, where reading
// layout forces nothing; so they are measured then, and at load, not on every scroll frame. Says whether any moved.
const tops = [];
const bottoms = [];
function chart() {
  if (!chapters.length) return false;
  const y = scrollY;
  let moved = false;
  chapters.forEach((c, i) => {
    const box = c.getBoundingClientRect();
    if (box.top + y !== tops[i] || box.bottom + y !== bottoms[i]) moved = true;
    tops[i] = box.top + y;
    bottoms[i] = box.bottom + y;
  });
  return moved;
}
// The browser rounds a box to single precision, so a remembered position can be off by a hundredth of a pixel; a
// chapter edge within a pixel of the line is measured, so the marker is decided exactly as layout would.
const EDGE = 1;
let queued = 0;
// The frame (its timeline time) of the last call, and what it last wrote, so a call that changes nothing writes nothing.
let ranIn = NaN;
let drawn;
let walked = NaN;
function scrolled() {
  queued = 0;
  ranIn = document.timeline.currentTime;
  // Everything taken from layout is read before anything is written. Asking for the scroll position brings style and
  // layout up to date, work the frame has to do anyway; a read after a write would make the browser do that work a
  // second time in the middle of the frame.
  const y = scrollY;
  const line = innerHeight * 0.42;
  let id = "";
  for (let i = 0; i < chapters.length; i++) {
    let top = tops[i] - y;
    let bottom = bottoms[i] - y;
    if (Math.abs(top - line) < EDGE || Math.abs(bottom - line) < EDGE) {
      const box = chapters[i].getBoundingClientRect();
      top = box.top;
      bottom = box.bottom;
    }
    if (top <= line && bottom > line) {
      id = chapters[i].dataset.chapter;
      break;
    }
  }
  if (id !== current) {
    current = id;
    for (const a of spies) {
      if (a.dataset.spy === id) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    }
  }
  document.body.classList.toggle("scrolled", y > 24);
  const progress = room > 0 ? Math.min(1, y / room) : 0;
  if (bar && progress !== drawn) bar.style.transform = `scaleX(${(drawn = progress)})`;
  if (calm || !nodes.length) return;
  const step = Math.floor(y / 140) % (order.length + 2);
  if (step === walked) return;
  walked = step;
  nodes.forEach((n) => n.classList.toggle("on", order.indexOf(Number(n.dataset.v)) < step));
}
addEventListener("scroll", () => (queued ||= requestAnimationFrame(scrolled)), { passive: true });
// A resize arrives before the frame's animation callbacks: it only measures, and the drawing waits for scrolled().
const resized = () => measure() && (queued ||= requestAnimationFrame(scrolled));
addEventListener("resize", resized);
visualViewport?.addEventListener("resize", resized);
// A change in the size of anything that can move a chapter (the chapter, the blocks before it, what holds them) is
// reported after layout and before paint: the chapters are measured again then, and a frame that already placed the
// marker from the old positions places it again, so a frame is never painted from positions that are out of date.
// Made before the observer below, so the positions are new by the time that one redraws.
const moving = new Set();
for (const c of chapters)
  for (let n = c; n && n !== document.body; n = n.parentElement) {
    moving.add(n);
    for (let p = n.previousElementSibling; p; p = p.previousElementSibling) moving.add(p);
  }
const geometry = new ResizeObserver(() => chart() && ranIn === document.timeline.currentTime && scrolled());
for (const n of moving) geometry.observe(n, { box: "border-box" });
// A change in the page's height is reported after layout and before paint, so the bar is redrawn against the new
// height within the same frame, as it was when the height was read on every frame.
new ResizeObserver(() => measure() && scrolled()).observe(document.documentElement);
measure();
chart();
scrolled();

const menu = $(".menu");
if (menu) {
  addEventListener("click", (event) => {
    if (menu.open && (!menu.contains(event.target) || event.target.closest("a"))) menu.open = false;
  });
  addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !menu.open) return;
    menu.open = false;
    $("summary", menu).focus();
  });
}

/* ---------- Copy buttons: install commands and code blocks ---------- */
async function copy(text, button, label) {
  const state = $(".state span", button) ?? button;
  // Remembered once, so a second click inside the pause doesn't make "Copied" the label to restore.
  state.dataset.label ??= state.textContent;
  clearTimeout(Number(state.dataset.timer));
  try {
    await navigator.clipboard.writeText(text);
    state.textContent = label ?? "Copied";
  } catch {
    state.textContent = "Select and copy";
  }
  state.dataset.timer = String(setTimeout(() => (state.textContent = state.dataset.label), 1600));
}
for (const button of $$("[data-copy]")) button.addEventListener("click", () => copy(button.dataset.copy, button));
for (const button of $$(".code .copy")) {
  button.hidden = false;
  button.addEventListener("click", () => copy($("code", button.parentElement).textContent, button));
}

/* ---------- Search engine ---------- */
let engine;
let attempts = 0;
// Some browsers remember a failed module fetch for the life of the page, so each retry asks for a new address.
function pagefind() {
  engine ??= import(`/pagefind/pagefind.js${attempts ? `?r=${attempts}` : ""}`).then(async (module) => {
    await module.options({ excerptLength: 24 });
    await module.init();
    return module;
  });
  return engine;
}
async function find(term) {
  try {
    const module = await pagefind();
    return (await module.search(term)).results;
  } catch (error) {
    engine = undefined;
    attempts++;
    throw error;
  }
}
async function load(results, from, to) {
  try {
    return await Promise.all(results.slice(from, to).map((r) => r.data()));
  } catch (error) {
    engine = undefined;
    attempts++;
    throw error;
  }
}
let headings;
const jumps = () =>
  (headings ??= fetch("/jump.json")
    .then((r) => (r.ok ? r.json() : Promise.reject(Error(r.statusText))))
    .catch(() => {
      headings = undefined;
      return [];
    }));
/** Guide pages and headings whose title the term names outright: "backend", "CGSE", "Quality Gates". */
async function direct(term, limit) {
  const list = await jumps();
  const clean = term.toLowerCase();
  if (clean.length < 2) return [];
  const scored = [];
  for (const [title, where, url] of list) {
    const t = title.toLowerCase();
    const score = t === clean ? 4 : t.startsWith(clean) ? 3 : t.includes(clean) ? 1 : 0;
    if (score) scored.push({ score: score + 1 / title.length, title, where, url });
  }
  return scored.sort((a, b) => b.score - a.score).slice(0, limit);
}
/** Pagefind escapes the source text and wraps matching words in mark elements. */
function excerpt(html) {
  const fragment = document.createDocumentFragment();
  const decoder = document.createElement("textarea");
  let parent = fragment;
  for (const part of html.split(/(<\/?mark>)/i)) {
    if (part === "<mark>") {
      parent = document.createElement("mark");
      fragment.append(parent);
    } else if (part === "</mark>") parent = fragment;
    else {
      decoder.innerHTML = part.replaceAll("<", "&lt;").replaceAll(">", "&gt;");
      parent.append(document.createTextNode(decoder.value));
    }
  }
  return fragment;
}
function hit(doc) {
  const best = doc.sub_results?.[0];
  const heading = best?.title && best.title !== doc.meta.title ? best.title : doc.meta.title;
  const text = el("p");
  text.append(excerpt(best?.excerpt || doc.excerpt));
  return el(
    "a",
    { class: "hit", href: best?.url || doc.url },
    el("span", { class: "where" }, el("b", {}, "Guide"), el("span", {}, doc.meta.title)),
    el("strong", {}, heading),
    text,
  );
}
const jump = (j) =>
  el("a", { class: "hit", href: j.url }, el("span", { class: "where" }, el("b", {}, j.where), el("span", {}, "Heading")), el("strong", {}, j.title));
function failure(retry) {
  const again = el("button", { type: "button", class: "btn sm go" }, "Try again");
  again.addEventListener("click", retry);
  const reload = el("button", { type: "button", class: "btn sm" }, "Reload the page");
  reload.addEventListener("click", () => location.reload());
  return el("div", { class: "note" }, el("p", {}, "The search index could not be fetched."), el("div", { class: "btnrow" }, again, reload));
}

/* ---------- Palette ---------- */
let palette;
function buildPalette() {
  const input = el("input", {
    type: "search",
    "aria-label": "Search the guide",
    role: "combobox",
    "aria-expanded": "true",
    "aria-controls": "palette-hits",
    "aria-autocomplete": "list",
    placeholder: "Search the guide: backend, tie-break, GraphML…",
    autocomplete: "off",
    spellcheck: "false",
    maxlength: "240",
  });
  const hits = el("div", { class: "hits", id: "palette-hits", role: "listbox", "aria-label": "Results" });
  const all = el("a", { href: "/search/" }, "All results");
  const q = el("div", { class: "q" });
  q.innerHTML = SEARCH_ICON;
  q.append(input);
  const close = el("button", { type: "button", class: "esc", "aria-label": "Close search" }, matchMedia("(hover: none)").matches ? "Close" : "Esc");
  q.append(close);
  const key = (k, what) => el("span", {}, el("kbd", {}, k), ` ${what}`);
  const dialog = el(
    "dialog",
    { class: "palette", "aria-label": "Search the guide" },
    q,
    hits,
    el("div", { class: "keys" }, key("↑ ↓", "choose"), key("↵", "open"), all),
  );
  document.body.append(dialog);
  let revision = 0;
  let timer = 0;
  let active = -1;
  const options = () => $$(".hit", hits);
  const choose = (i) => {
    const list = options();
    if (!list.length) return;
    active = (i + list.length) % list.length;
    list.forEach((o, j) => o.setAttribute("aria-selected", String(j === active)));
    input.setAttribute("aria-activedescendant", list[active].id);
    list[active].scrollIntoView({ block: "nearest" });
  };
  const show = (found) => {
    hits.replaceChildren(...found);
    options().forEach((o, i) => {
      o.id = `hit-${i}`;
      o.setAttribute("role", "option");
      o.setAttribute("aria-selected", "false");
      o.tabIndex = -1;
      o.addEventListener("pointermove", () => {
        if (active !== i) choose(i);
      });
    });
    active = -1;
    if (options().length) choose(0);
    else input.removeAttribute("aria-activedescendant");
  };
  const idle = () => {
    const row = el("div", { class: "suggest" });
    for (const term of ["backend_priority", "tie-break", "hardened", "witness", "GraphML", "memory", "thread", "pagerank"]) {
      const b = el("button", { type: "button" }, term);
      b.addEventListener("click", () => {
        input.value = term;
        input.focus();
        run();
      });
      row.append(b);
    }
    show([el("p", { class: "note" }, "Every section of the README, split into pages and searchable."), row]);
  };
  async function search(term, mine) {
    const quick = (await direct(term, 4)).map(jump);
    if (mine !== revision) return;
    show(quick.length ? quick : [el("p", { class: "note" }, "Searching…")]);
    try {
      const docs = await load(await find(term), 0, 10);
      if (mine !== revision) return;
      const found = [...quick, ...docs.map(hit)];
      show(found.length ? found : [el("p", { class: "note" }, "Nothing matches. Try a shorter phrase.")]);
    } catch {
      if (mine === revision) show([...quick, failure(run)]);
    }
  }
  function run() {
    const term = input.value.trim();
    const mine = ++revision;
    clearTimeout(timer);
    all.href = term ? `/search/?q=${encodeURIComponent(term)}` : "/search/";
    if (!term) return idle();
    timer = setTimeout(() => search(term, mine), 130);
  }
  input.addEventListener("input", run);
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      choose(active + (e.key === "ArrowDown" ? 1 : -1));
    } else if (e.key === "Escape") {
      e.preventDefault();
      dialog.close();
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = options()[active];
      if (target) target.click();
      else if (input.value.trim()) location.assign(all.href);
    }
  });
  hits.addEventListener("click", (e) => {
    if (e.target.closest(".hit")) dialog.close();
  });
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close();
  });
  idle();
  return { dialog, input };
}
function openPalette() {
  palette ??= buildPalette();
  if (palette.dialog.open) return;
  palette.dialog.showModal();
  palette.input.focus();
  palette.input.select();
  void jumps();
}
const query = $("#query");
for (const link of $$("[data-palette]"))
  link.addEventListener("click", (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    if (query) query.focus();
    else openPalette();
  });
addEventListener("keydown", (e) => {
  const slash = e.key === "/" && !e.altKey && !e.metaKey && !e.ctrlKey && !e.shiftKey;
  const k = e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey;
  if (!slash && !k) return;
  if (slash && e.target.closest?.("input, textarea, select, [contenteditable]")) return;
  e.preventDefault();
  if (query) query.focus();
  else openPalette();
});

/* ---------- Search page ---------- */
if (query) {
  const results = $("#results");
  const status = $("#status");
  let revision = 0;
  let timer = 0;
  async function search(term, mine) {
    if (!term) return;
    try {
      const quick = (await direct(term, 3)).map(jump);
      const list = await find(term);
      if (mine !== revision) return;
      results.replaceChildren(...quick);
      let offset = 0;
      const more = async () => {
        const docs = await load(list, offset, offset + 12);
        if (mine !== revision) return;
        results.append(...docs.map(hit));
        offset += docs.length;
        status.textContent = list.length
          ? `${offset} of ${list.length} matching pages`
          : "No matching pages. Try a shorter phrase, or browse the guide.";
        if (offset < list.length) {
          const button = el("button", { type: "button", class: "btn" }, "Show more");
          button.addEventListener("click", () => {
            button.remove();
            more().catch(() => fail(mine));
          });
          results.append(button);
        }
      };
      await more();
    } catch {
      fail(mine);
    }
  }
  function fail(mine) {
    if (mine !== revision) return;
    status.textContent = "";
    results.replaceChildren(failure(() => update(true)));
  }
  function update(now = false) {
    const term = query.value.trim();
    const mine = ++revision;
    clearTimeout(timer);
    if (!term) results.replaceChildren();
    status.textContent = term ? "Searching…" : "";
    if (now) void search(term, mine);
    else timer = setTimeout(() => search(term, mine), 160);
  }
  function remember() {
    const url = new URL(location.href);
    if (query.value.trim()) url.searchParams.set("q", query.value.trim());
    else url.searchParams.delete("q");
    history.replaceState(null, "", url);
  }
  query.addEventListener("input", () => {
    remember();
    update();
  });
  query.form.addEventListener("submit", (e) => {
    e.preventDefault();
    remember();
    update(true);
  });
  const restore = () => {
    query.value = new URL(location.href).searchParams.get("q") ?? "";
    update(true);
  };
  addEventListener("popstate", restore);
  restore();
}

/* ---------- Guide library ---------- */
const filter = $("[data-filter]");
if (filter) {
  filter.hidden = false;
  const input = $("input", filter);
  const output = $("output", filter);
  const cards = $$(".card").map((card) => ({ card, text: card.textContent.toLowerCase() }));
  input.addEventListener("input", () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const { card, text } of cards) {
      const on = words.every((w) => text.includes(w));
      card.hidden = !on;
      if (on) shown++;
    }
    for (const shelf of $$(".shelf")) shelf.hidden = !$(".card:not([hidden])", shelf);
    output.textContent = words.length ? `${shown} of ${cards.length}` : `${cards.length}`;
  });
}

/* ---------- Reader ---------- */
const article = $(".reading");
if (article) {
  const rail = $(".rail.toc");
  const links = rail ? $$("a", rail) : [];
  const marks = links.map((a) => document.getElementById(decodeURIComponent(a.hash.slice(1))));
  let now = -1;
  let waiting = 0;
  const keep = (box, link) => {
    const b = box.getBoundingClientRect();
    const l = link.getBoundingClientRect();
    if (l.top < b.top + 40 || l.bottom > b.bottom - 60) box.scrollTop += l.top - b.top - b.height * 0.35;
  };
  const follow = () => {
    waiting = 0;
    let i = -1;
    for (let j = 0; j < marks.length; j++) {
      if (!marks[j] || marks[j].getBoundingClientRect().top > 150) break;
      i = j;
    }
    if (i === now) return;
    links[now]?.removeAttribute("aria-current");
    links[i]?.setAttribute("aria-current", "true");
    now = i;
    if (i >= 0) keep(rail, links[i]);
  };
  if (links.length) {
    // The rail is shown only on wide screens. Hidden, nobody can see which heading it marks, so it isn't followed: on
    // a phone that saves measuring the headings, and the style recalculation the measuring forces, on every scroll
    // frame. The observer reports the rail's size after layout and before paint, when it first appears and whenever
    // it appears again, so it is marked before it is painted.
    let shown = false;
    addEventListener("scroll", () => shown && (waiting ||= requestAnimationFrame(follow)), { passive: true });
    new ResizeObserver(([entry]) => {
      const was = shown;
      shown = entry.contentRect.width > 0;
      if (!shown || was) return;
      links[now]?.removeAttribute("aria-current");
      now = -1;
      follow();
    }).observe(rail);
  }
  const part = $(".rail.part");
  const here = part && $("[aria-current]", part);
  if (here) keep(part, here);

  // Phones: the contents in a sheet above the dock.
  let sheet;
  for (const opener of $$("[data-sheet]"))
    opener.addEventListener("click", (e) => {
      e.preventDefault();
      if (!sheet) {
        const nav = el("nav", { "aria-label": "Contents" });
        for (const [title, from] of [
          ["On this page", ".inline-toc > div"],
          ["The guide", ".rail.part nav"],
        ]) {
          const source = $(from);
          if (!source) continue;
          nav.append(el("p", { class: "micro" }, title), ...$$("a", source).map((a) => a.cloneNode(true)));
        }
        const close = el("button", { type: "button", class: "btn sm" }, "Close");
        sheet = el("dialog", { class: "sheet", "aria-label": "Contents" }, el("header", {}, "Contents", close), nav);
        close.addEventListener("click", () => sheet.close());
        sheet.addEventListener("click", (event) => {
          if (event.target === sheet || event.target.closest("a")) sheet.close();
        });
        document.body.append(sheet);
      }
      sheet.showModal();
    });
}
