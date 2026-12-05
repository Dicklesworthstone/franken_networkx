/** FrankenNetworkX's GraphML and GML readers in strict and hardened mode, with the decision records each writes. */
import { engine } from "./engine";
import { $, seg } from "./lib";

interface Preset {
  id: string;
  label: string;
  format: string;
  text: string;
}
interface Parsed {
  ok: boolean;
  mode: string;
  error?: string;
  nodes?: string[];
  edges?: [string, string, Record<string, unknown>][];
  warnings?: string[];
  decisions: { action: string; p: number; rationale: string; operation: string }[];
  recorded: number;
}

const esc = (s: string) => s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
const formatOf = (text: string) => (text.trimStart().startsWith("<") ? "graphml" : "gml");
const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

export default async function mount(root: HTMLElement) {
  const box = $(root, ".parse");
  const presets: Preset[] = JSON.parse(box.dataset.presets!);
  const text = $<HTMLTextAreaElement>(root, "[data-text]");
  const format = $(root, "[data-format]");
  const outcome = $(root, "[data-outcome]");
  const records = $(root, "[data-records]");
  const recorded = $(root, "[data-recorded]");
  let mode = "strict";
  const fnx = await engine();

  function read() {
    const fmt = formatOf(text.value);
    format.textContent = fmt === "graphml" ? "GraphML" : "GML";
    let r: Parsed;
    try {
      r = fnx.call<Parsed>("parse", { format: fmt, mode, text: text.value });
    } catch (error) {
      outcome.className = "outcome refused";
      outcome.innerHTML = `<p class="micro">Result</p><p class="big">${esc(String(error instanceof Error ? error.message : error))}</p>`;
      return;
    }
    const edgeList = (r.edges ?? [])
      .slice(0, 12)
      .map(([u, v, a]) => `<span>${esc(u)} – ${esc(v)}${a && Object.keys(a).length ? ` ${esc(JSON.stringify(a))}` : ""}</span>`)
      .join("");
    if (!r.ok) {
      outcome.className = "outcome refused";
      outcome.innerHTML = `<p class="micro">Result: refused, nothing returned</p><p class="big">${esc(r.error ?? "")}</p>`;
    } else if (r.warnings?.length) {
      outcome.className = "outcome recovered";
      outcome.innerHTML = `<p class="micro">Result: read, with ${count(r.warnings.length, "repair")}</p><p class="big">${count(r.nodes!.length, "node")} and ${count(r.edges!.length, "edge")}. Each repair is in the records.</p><div class="edges">${edgeList}</div>`;
    } else {
      outcome.className = "outcome clean";
      outcome.innerHTML = `<p class="micro">Result: read cleanly</p><p class="big">${count(r.nodes!.length, "node")} and ${count(r.edges!.length, "edge")}, nothing to repair.</p><div class="edges">${edgeList}</div>`;
    }
    recorded.textContent = `· ${r.recorded} written`;
    records.innerHTML = r.decisions
      .map(
        (d) =>
          `<li><span class="act ${d.action}">${d.action.replace("_", " ")}</span><small>${esc(d.operation)} · p = ${d.p}</small><p>${esc(d.rationale)}</p></li>`,
      )
      .join("");
  }

  seg(root, "preset", (v) => {
    text.value = presets.find((p) => p.id === v)!.text;
    read();
  });
  seg(root, "mode", (v) => {
    mode = v;
    read();
  });
  let timer = 0;
  text.addEventListener("input", () => {
    clearTimeout(timer);
    timer = window.setTimeout(read, 220);
  });
  read();
}
