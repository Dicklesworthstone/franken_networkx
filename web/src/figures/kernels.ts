/** The kernel chart is drawn when the page is built; this adds the family filter, the losses, and tap-to-explain. */
import { $, $$, seg, toggle } from "./lib";

export default function mount(root: HTMLElement) {
  const chart = $(root, ".kchart");
  const rows = $$<HTMLLIElement>(chart, ".bars li");
  let family = "all";
  const apply = () => {
    for (const li of rows) {
      if (li.classList.contains("loss")) continue;
      li.hidden = family !== "all" && li.dataset.family !== family;
    }
  };
  seg(root, "family", (v) => {
    family = v;
    apply();
  });
  toggle(root, "losses", (on) => chart.classList.toggle("losses", on));
  for (const li of rows) {
    li.tabIndex = 0;
    const open = () => {
      for (const other of rows) if (other !== li) other.classList.remove("open");
      li.classList.toggle("open");
    };
    li.addEventListener("click", open);
    li.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open();
      }
    });
  }
}
