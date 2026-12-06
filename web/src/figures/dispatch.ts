/**
 * The dispatch figure: pick a recorded call and a token walks its route through NetworkX's dispatcher, a hop for each
 * line the dispatcher logged, lighting each place, each road and each log line as it reaches them. The routes are
 * worked out from the logs when the page is built (dispatch-path.ts) and written on each call's panel.
 *
 * It moves only on screen: the first walk starts once the figure has stayed half in view for a moment, and a walk
 * that leaves the screen finishes at once. With reduced motion every route is shown whole, without the token's walk.
 */
import { $, $$, reduced } from "./lib";
import { road, type Place } from "./dispatch-path";

/** A hop: the index of the log line it reaches (-1 for the way back to you), and the two places. */
type Hop = [step: number, from: Place, to: Place];
const PACE = 0.5; // px per ms along a road
const PAUSE = 110; // ms at each place
const DWELL = 600; // ms the figure stays half in view before its first walk: longer than a quick scroll takes past it

export default function mount(root: HTMLElement) {
  const tabs = $$<HTMLButtonElement>(root, '.dcalls [role="tab"]');
  const maps = $$<SVGSVGElement>(root, "svg.dmap");
  const hopsOf = (call: string): Hop[] => JSON.parse($(root, `.dsteps [data-call="${call}"]`).dataset.hops!);
  let call = tabs.find((t) => t.getAttribute("aria-selected") === "true")?.dataset.call ?? tabs[0]!.dataset.call!;
  let walk = 0;
  let shown = false;
  let started = false;
  let raf = 0;

  /** Lights a hop's road and where it ends, in both maps, and the log line it reaches. */
  const light = ([step, from, to]: Hop) => {
    const r = road(from, to)!;
    for (const m of maps) {
      const lit = m.querySelector<SVGPathElement>(`.lit[data-e="${r.road}"]`)!;
      lit.style.removeProperty("stroke-dashoffset");
      lit.classList.add("on");
      for (const p of m.querySelectorAll(".place.now")) p.classList.remove("now");
      m.querySelector(`[data-n="${to}"]`)!.classList.add("on", "now");
      if (from === "call") m.querySelector('[data-n="call"]')!.classList.add("on");
      if (from === "fork") m.querySelector(`.yn.${to === "nx" ? "no" : "yes"}`)!.classList.add("on");
    }
    if (step >= 0) $(root, `.dsteps [data-call="${call}"] [data-step="${step}"]`).classList.add("on");
  };
  const clear = () => {
    for (const el of $$(root, ".dmap .on, .dmap .now, .dsteps li.on")) el.classList.remove("on", "now");
    for (const el of $$<SVGPathElement>(root, ".dmap .lit")) el.style.removeProperty("stroke-dashoffset");
  };
  /** Puts the token on a place, in both maps. */
  const park = (place: Place) => {
    for (const m of maps) {
      const at = m.querySelector<SVGGElement>(`[data-n="${place}"]`)!.dataset;
      m.querySelector(".tok")!.setAttribute("transform", `translate(${at.x} ${at.y})`);
    }
  };
  /** Shows a route whole, at once. */
  const whole = (hops: Hop[]) => {
    for (const h of hops) light(h);
    const end = hops.at(-1);
    if (end) park(end[2]);
  };

  /** Moves the token along one road in the map on screen, drawing the road behind it. */
  const travel = ([, from, to]: Hop, id: number) =>
    new Promise<void>((done) => {
      const map = maps.find((m) => m.getBoundingClientRect().width > 0);
      if (!map) return done();
      const r = road(from, to)!;
      const lit = map.querySelector<SVGPathElement>(`.lit[data-e="${r.road}"]`)!;
      const tok = map.querySelector(".tok")!;
      const length = lit.getTotalLength();
      const time = Math.min(560, Math.max(200, length / PACE));
      const t0 = performance.now();
      const step = (now: number) => {
        raf = 0;
        if (id !== walk) return done();
        const t = Math.min(1, (now - t0) / time);
        const e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
        const p = lit.getPointAtLength((r.forward ? e : 1 - e) * length);
        tok.setAttribute("transform", `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`);
        // The road draws from the end the token left.
        lit.style.strokeDashoffset = String((r.forward ? 1 : -1) * (1 - e));
        if (t < 1) raf = requestAnimationFrame(step);
        else done();
      };
      raf = requestAnimationFrame(step);
    });

  async function play(hops: Hop[]) {
    const id = ++walk;
    cancelAnimationFrame(raf);
    clear();
    if (reduced || !shown) return whole(hops);
    park("call");
    for (let i = 0; i < hops.length; i++) {
      if (id !== walk) return;
      // Off screen, the rest of the walk is shown at once rather than played to nobody.
      if (!shown) return whole(hops.slice(i));
      await travel(hops[i]!, id);
      if (id !== walk) return;
      light(hops[i]!);
      await new Promise((r) => setTimeout(r, PAUSE));
    }
  }

  const pick = (tab: HTMLButtonElement, focus = false) => {
    call = tab.dataset.call!;
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
    }
    for (const p of $$(root, ".dpanel")) p.classList.toggle("on", p.dataset.call === call);
    if (focus) tab.focus();
    void play(hopsOf(call));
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

  // The page draws the first call's route whole, for readers without scripts. With motion, it is walked instead, once
  // the figure has stayed half in view for a moment: a scroll that sweeps past it starts nothing.
  let dwell = 0;
  new IntersectionObserver(
    ([entry]) => {
      const e = entry!;
      shown = e.isIntersecting;
      const half = shown && (e.intersectionRatio >= 0.5 || e.intersectionRect.height >= innerHeight * 0.5);
      if (reduced || started) return;
      clearTimeout(dwell);
      if (half)
        dwell = window.setTimeout(() => {
          started = true;
          void play(hopsOf(call));
        }, DWELL);
    },
    { threshold: [0, 0.25, 0.5, 0.75, 1] },
  ).observe(root);
  if (reduced) return;
  clear();
  park("call");
  for (const t of tabs) t.addEventListener("click", () => ((started = true), clearTimeout(dwell)), { once: true });
}
