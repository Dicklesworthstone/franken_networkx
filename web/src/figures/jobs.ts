/**
 * The job cards' pictures play once each, when a card has stayed at least half in view for a moment: on phones, when
 * it is swiped in. A scroll that sweeps past the cards plays nothing, so no picture animates after it has gone by.
 */
/** ms a card stays half in view before its picture plays: longer than the harness's scroll takes to carry a card past. */
const DWELL = 400;

export default function mount(root: HTMLElement) {
  const timers = new Map<Element, number>();
  const watch = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        clearTimeout(timers.get(e.target));
        timers.delete(e.target);
        if (!e.isIntersecting || e.intersectionRatio < 0.5) continue;
        timers.set(
          e.target,
          window.setTimeout(() => {
            timers.delete(e.target);
            watch.unobserve(e.target);
            e.target.classList.add("lit");
          }, DWELL),
        );
      }
    },
    { threshold: [0, 0.5, 1] },
  );
  for (const card of root.querySelectorAll(".jcard")) watch.observe(card);
}
