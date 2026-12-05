/** One call, step by step: each step lights the layer it runs in. Every step's text is in the page without scripts. */
import { $, $$ } from "./lib";

export default function mount(root: HTMLElement) {
  const box = $(root, ".flow");
  const steps = $$<HTMLLIElement>(root, "[data-steps] > li");
  const layers = $$(root, ".layer");
  box.dataset.live = "";
  const pick = (i: number) => {
    steps.forEach((s, j) => (j === i ? s.setAttribute("aria-current", "step") : s.removeAttribute("aria-current")));
    const layer = Number(steps[i]!.dataset.layer);
    layers.forEach((l, j) => l.classList.toggle("on", j === layer));
  };
  steps.forEach((s, i) => $(s, "button").addEventListener("click", () => pick(i)));
  pick(0);
}
