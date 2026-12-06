/** Small shared pieces for the figures: a frame loop that sleeps off screen, canvases that fit, and controls. */

// The figures are also imported by tests, where there is no window.
export const reduced = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

export const $ = <T extends Element = HTMLElement>(root: ParentNode, selector: string): T => {
  const el = root.querySelector<T>(selector);
  if (!el) throw Error("Missing " + selector);
  return el;
};
export const $$ = <T extends Element = HTMLElement>(root: ParentNode, selector: string): T[] => [...root.querySelectorAll<T>(selector)];
export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
export const mix = (a: number, b: number, t: number) => a + (b - a) * t;
export const smooth = (t: number) => {
  const c = clamp(t, 0, 1);
  return c * c * (3 - 2 * c);
};
/** Grouping and a real minus sign, the way the text around the figures sets numbers. */
export const fmt = (v: number, digits = 0) =>
  v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace("-", "−");
/**
 * A duration in microseconds, in the unit that reads best. Browsers that aren't cross-origin isolated round their
 * clock to 0.1 ms, so anything quicker reads as zero; it says so rather than claiming 0 µs.
 */
export const dur = (us: number) =>
  us < 100 ? "< 0.1 ms" : us < 1000 ? `${fmt(us / 1000, 1)} ms` : `${fmt(us / 1000, us < 10_000 ? 2 : 1)} ms`;

/** mulberry32: figures that draw lots repeat from their seed. */
export function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
/** Fisher–Yates with a seeded draw. */
export function shuffled<T>(list: readonly T[], draw: () => number): T[] {
  const out = list.slice();
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(draw() * (i + 1));
    [out[i], out[j]] = [out[j]!, out[i]!];
  }
  return out;
}

/** Runs `fn` the first time half of `el`, or half a screen of it, is in view. */
export function seen(el: Element, fn: () => void) {
  const watch = new IntersectionObserver(
    (list) => {
      const e = list.at(-1)!;
      if (!e.isIntersecting || (e.intersectionRatio < 0.5 && e.intersectionRect.height < innerHeight * 0.5)) return;
      watch.disconnect();
      fn();
    },
    { threshold: [0, 0.25, 0.5, 0.75, 1] },
  );
  watch.observe(el);
}

export interface Loop {
  running: boolean;
  /** While running, the least time from one frame to the next, in ms; 0 (the default) is every frame. A poke is never
   * held back by it. */
  every: number;
  /** Draws one frame soon, whether or not the loop is running. */
  poke(): void;
}
/** Calls draw on every frame while `root` is on screen and the page is visible. */
export function loop(root: Element, draw: (dt: number, now: number) => void, running = !reduced): Loop {
  let raf = 0;
  let last = 0;
  let shown = false;
  let once = false;
  let every = 0;
  // A paced loop waits out the time to its next frame on a timer, not frame by frame, so the frames between cost the
  // page nothing at all. It times that from when the last frame ran: a frame's own timestamp is when the frame began,
  // a few ms earlier, and timing from it would ask for the next frame too soon.
  let timer = 0;
  let ran = 0;
  const tick = (now: number) => {
    raf = 0;
    once = false;
    ran = performance.now();
    const dt = Math.min(0.05, Math.max(0, (now - last) / 1000));
    last = now;
    draw(dt, now);
    if (running) wake();
  };
  const wake = () => {
    if (raf || document.hidden || !shown || !(running || once)) return;
    if (!last || performance.now() - last > 100) last = performance.now() - 16;
    // Asked for half a frame before the frame is due, so the frame it gets is the one at that time.
    const wait = once ? 0 : every - (performance.now() - ran) - 8;
    // (A timer can fire a hair early by this clock; within 2 ms is close enough to ask for the frame.)
    if (wait > 2) {
      timer ||= window.setTimeout(() => {
        timer = 0;
        wake();
      }, wait);
      return;
    }
    if (timer) clearTimeout(timer), (timer = 0);
    raf = requestAnimationFrame(tick);
  };
  new IntersectionObserver(
    ([entry]) => {
      shown = entry!.isIntersecting;
      if (!shown && raf) {
        cancelAnimationFrame(raf);
        raf = 0;
      }
      wake();
    },
    { rootMargin: "60px" },
  ).observe(root);
  document.addEventListener("visibilitychange", wake);
  return {
    get running() {
      return running;
    },
    set running(v) {
      running = v;
      wake();
    },
    get every() {
      return every;
    },
    set every(v) {
      every = v;
    },
    poke() {
      once = true;
      wake();
    },
  };
}

/** Keeps a canvas at its displayed size. Calls back with CSS pixels after every change. */
export function fit(canvas: HTMLCanvasElement, onSize: (w: number, h: number, ratio: number) => void, maxRatio = 2) {
  const apply = () => {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    const ratio = Math.min(maxRatio, devicePixelRatio || 1);
    const pw = Math.round(w * ratio);
    const ph = Math.round(h * ratio);
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    onSize(w, h, ratio);
  };
  new ResizeObserver(apply).observe(canvas);
  apply();
}

export interface Slider {
  value: number;
  set(v: number): void;
}
/** Binds a range control: keeps its fill and its readout in step with its value. */
export function range(root: ParentNode, name: string, shown: (v: number) => string, onInput: (v: number) => void, onChange?: (v: number) => void): Slider {
  const label = $(root, `[data-range="${name}"]`);
  const input = $<HTMLInputElement>(label, "input");
  const output = $<HTMLOutputElement>(label, "output");
  const paint = () => {
    const lo = Number(input.min);
    const hi = Number(input.max);
    const v = Number(input.value);
    input.style.setProperty("--p", `${((v - lo) / (hi - lo)) * 100}%`);
    const text = shown(slider.value);
    output.textContent = text;
    input.setAttribute("aria-valuetext", text);
  };
  const slider: Slider = {
    value: Number(input.value),
    set(v) {
      slider.value = v;
      input.value = String(v);
      paint();
    },
  };
  input.addEventListener("input", () => {
    slider.value = Number(input.value);
    paint();
    onInput(slider.value);
  });
  if (onChange) input.addEventListener("change", () => onChange(slider.value));
  paint();
  return slider;
}

export function seg(root: ParentNode, name: string, onPick: (v: string) => void) {
  const group = $(root, `[data-seg="${name}"]`);
  const buttons = $$<HTMLButtonElement>(group, "button");
  const state = {
    value: buttons.find((b) => b.getAttribute("aria-pressed") === "true")?.dataset.v ?? "",
    set(v: string) {
      state.value = v;
      for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.v === v));
    },
  };
  group.addEventListener("click", (event) => {
    const button = (event.target as Element).closest<HTMLButtonElement>("button");
    if (!button || button.dataset.v === state.value) return;
    state.set(button.dataset.v!);
    onPick(state.value);
  });
  return state;
}

export function toggle(root: ParentNode, name: string, onChange: (on: boolean) => void) {
  const button = $(root, `[data-toggle="${name}"]`);
  const state = { on: button.getAttribute("aria-pressed") === "true" };
  button.addEventListener("click", () => {
    state.on = !state.on;
    button.setAttribute("aria-pressed", String(state.on));
    onChange(state.on);
  });
  return state;
}

/** Waits for the next frame, so a status line can paint before a long synchronous call. */
export const frame = () => new Promise<void>((r) => requestAnimationFrame(() => setTimeout(r, 0)));
