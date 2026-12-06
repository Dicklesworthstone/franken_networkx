/** The job cards' pictures play once each, when a card is at least half in view: on phones, when it is swiped in. */
export default function mount(root: HTMLElement) {
  const watch = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        if (!e.isIntersecting || e.intersectionRatio < 0.5) continue;
        watch.unobserve(e.target);
        e.target.classList.add("lit");
      }
    },
    { threshold: [0, 0.5, 1] },
  );
  for (const card of root.querySelectorAll(".jcard")) watch.observe(card);
}
