/** The parity battery, row by row: the kernel runs here, and its answer is set beside NetworkX's. */
import ref from "../data/reference.json";
import { engine } from "./engine";
import { $, dur, frame, seen } from "./lib";
import { battery, type Reference } from "./parity";

export default async function mount(root: HTMLElement) {
  const run = $<HTMLButtonElement>(root, "[data-run]");
  const sum = $(root, "[data-sum]");
  const reference = ref as unknown as Reference;
  const graph = { nodes: reference.karate.nodes, edges: reference.karate.edges };
  const answers = reference.karate.answers as Record<string, any>;
  let going = false;

  async function go() {
    if (going) return;
    going = true;
    run.disabled = true;
    sum.textContent = "Loading the engine…";
    const fnx = await engine();
    let ok = 0;
    let total = 0;
    for (const b of battery) {
      const row = $(root, `[data-row="${b.id}"]`);
      const cell = $(row, ".verdict");
      cell.innerHTML = `<span class="chip run">running</span>`;
      await frame();
      try {
        const got = fnx.run<any>(b.algo, graph, b.args);
        const [verdict, detail] = b.check(got.result, answers[b.id], answers);
        const pass = verdict !== "different";
        ok += +pass;
        total += got.algo_us;
        cell.innerHTML = `<span class="chip ${pass ? "same" : "diff"}">${verdict}</span>`;
        $(row, ".detail").textContent = detail;
        $(row, ".us").textContent = dur(got.algo_us);
      } catch (error) {
        cell.innerHTML = `<span class="chip diff">error</span>`;
        $(row, ".detail").textContent = String(error instanceof Error ? error.message : error);
      }
      row.classList.remove("done");
      void row.offsetWidth;
      row.classList.add("done");
      await new Promise((r) => setTimeout(r, 70));
    }
    sum.innerHTML = `<b>${ok} of ${battery.length}</b> match NetworkX ${reference.networkx}. The kernels took <b>${dur(total)}</b> in total, in WebAssembly, in this tab.`;
    run.disabled = false;
    run.lastChild!.textContent = "Run again";
    going = false;
  }
  run.addEventListener("click", () => void go());
  seen(root, () => void go());
}
