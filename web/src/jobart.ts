/**
 * The pictures on the "What changes for you" cards: one small SVG per job, drawn when the page is built. Each is
 * decoration beside words that say the same thing, so it is hidden from assistive tech. They are drawn in their final
 * state; home.css starts them a step back and plays them forward once, when src/figures/jobs.ts marks a card lit.
 */
import { facts, kernels } from "./data";

const W = 300;
const H = 120;
const f = (v: number) => +v.toFixed(2);
const svg = (kind: string, body: string) =>
  `<svg class="jart j-${kind}" viewBox="0 0 ${W} ${H}" aria-hidden="true" focusable="false">${body}</svg>`;

/** One switch flipped, and a speedometer on the kernel chart's log scale, 1× to 250×, its needle on the fastest. */
function speed() {
  const cx = 116;
  const cy = 106;
  const r = 80;
  const at = (x: number) => Math.log10(x) / Math.log10(250);
  const pt = (t: number, rr: number) => [f(cx - rr * Math.cos(Math.PI * t)), f(cy - rr * Math.sin(Math.PI * t))] as const;
  const [x0, y0] = pt(0, r);
  const [x1, y1] = pt(1, r);
  const arc = `M${x0} ${y0}A${r} ${r} 0 0 1 ${x1} ${y1}`;
  const top = at(Math.max(...kernels.map((k) => k.x)));
  const ticks = [1, 2, 5, 10, 20, 50, 100, 200]
    .map((x) => {
      const [ax, ay] = pt(at(x), r - 18);
      const [bx, by] = pt(at(x), r - 11);
      return `<path class="d" d="M${ax} ${ay}L${bx} ${by}"/>`;
    })
    .join("");
  const labels = [1, 10, 100]
    .map((x) => {
      const [tx, ty] = pt(at(x), r - 30);
      return `<text x="${tx}" y="${f(ty + 3.5)}">${x}×</text>`;
    })
    .join("");
  return svg(
    "speed",
    `<path class="band" d="${arc}"/><path class="lit" d="${arc}" pathLength="1" style="--p:${f(top)}"/>${ticks}${labels}` +
      `<g class="needle" style="--a:${f(-90 + top * 180)}deg"><path d="M${cx - 3.2} ${cy}L${cx} ${cy - r + 20}L${cx + 3.2} ${cy}Z"/><circle cx="${cx}" cy="${cy}" r="6.5"/></g>` +
      `<g class="switch"><rect class="track" x="222" y="46" width="54" height="28" rx="14"/><circle class="knob" cx="236" cy="60" r="10"/></g><text x="249" y="96">1 line</text>`,
  );
}

/** Three runs of one analysis, the same route lit in each. */
function same() {
  const nodes: [number, number][] = [
    [12, 12],
    [50, 10],
    [28, 30],
    [54, 38],
    [12, 50],
    [42, 56],
  ];
  const edges: [number, number][] = [
    [0, 1],
    [0, 2],
    [1, 2],
    [1, 3],
    [2, 3],
    [2, 4],
    [3, 5],
    [4, 5],
    [2, 5],
  ];
  const route = [0, 2, 5];
  const card = (x: number, n: number, dx: number) => {
    const g = (p: [number, number]) => [f(x + 6 + p[0]), f(14 + p[1])] as const;
    return `<g class="snap" style="--dx:${dx}px"><rect class="paper" x="${x}" y="6" width="64" height="76" rx="9"/><path class="d" d="${edges
      .map(([a, b]) => `M${g(nodes[a]!).join(" ")}L${g(nodes[b]!).join(" ")}`)
      .join("")}"/><path class="route" d="${route.map((v, k) => `${k ? "L" : "M"}${g(nodes[v]!).join(" ")}`).join("")}"/>${nodes
      .map((p, k) => {
        const [px, py] = g(p);
        return `<circle class="${route.includes(k) ? "on" : "v"}" cx="${px}" cy="${py}" r="${route.includes(k) ? 3.8 : 2.7}"/>`;
      })
      .join("")}<text x="${x + 32}" y="102">run ${n}</text></g>`;
  };
  // The middle card is drawn last, so before the cards spread it sits on top of the stack.
  return svg("same", card(40, 1, 78) + card(196, 3, -78) + card(118, 2, 0));
}

/** NetworkX's exception, raised and caught by the except clause written for NetworkX. */
function caught() {
  return svg(
    "catch",
    `<path class="trail" d="M150 4V60"/><text class="raise" x="158" y="14">raise</text>` +
      `<path class="mitt" d="M86 58V84Q86 100 102 100H198Q214 100 214 84V58"/><text x="150" y="115">except</text>` +
      `<g class="drop"><rect x="98" y="64" width="104" height="26" rx="13"/><text x="150" y="80.5">NetworkXNoPath</text></g>` +
      `<g class="tick"><circle cx="232" cy="64" r="11"/><path d="m226.5 64 4 4 7-7.5"/></g>`,
  );
}

/** Four threads. Dashed: taking turns for the GIL. Solid: each running its kernel at the same time. */
function threads() {
  const lanes = [22, 46, 70, 94];
  const x0 = 58;
  const w = 46;
  const gap = 6;
  return svg(
    "threads",
    lanes
      .map(
        (y, i) =>
          `<text class="tn" x="46" y="${y + 3.5}">T${i + 1}</text><path class="d" d="M${x0} ${y}H266"/>` +
          `<rect class="ghost" x="${x0 + i * (w + gap)}" y="${y - 6.5}" width="${w}" height="13" rx="3.5"/>` +
          `<rect class="work" x="${x0}" y="${y - 6.5}" width="${w}" height="13" rx="3.5"/>`,
      )
      .join("") +
      `<path class="done" d="M${x0 + w + 3} 6V110"/><path class="serial" d="M${x0 + 4 * w + 3 * gap + 3} 6V110"/>`,
  );
}

/** Two runs, two receipts: the same decisions, the same Blake3 fingerprint. */
function receipt() {
  const prints = [1, 0.45, 0.8, 0.3, 0.95, 0.6];
  const one = (x: number, k: number) => {
    const y = 8;
    const w = 60;
    const h = 96;
    let teeth = "";
    for (let t = 0; t < 6; t++) teeth += `L${f(x + w - (t + 0.5) * (w / 6))} ${y + h - 5}L${f(x + w - (t + 1) * (w / 6))} ${y + h}`;
    const rows = [0, 1, 2, 3]
      .map((r) => `<path class="d" d="M${x + 9} ${y + 15 + r * 11}H${x + w - 19}"/><circle class="on" cx="${x + w - 11}" cy="${y + 15 + r * 11}" r="2.4"/>`)
      .join("");
    const marks = prints.map((o, i) => `<rect x="${x + 9 + i * 7.4}" y="${y + 62}" width="5.8" height="5.8" rx="1.2" style="opacity:${o}"/>`).join("");
    return `<g class="slip" style="--k:${k}"><path class="paper" d="M${x} ${y}H${x + w}V${y + h}${teeth}Z"/>${rows}<g class="print">${marks}</g><text x="${x + 9}" y="${y + 82}">blake3</text></g>`;
  };
  return svg("receipt", one(78, 0) + `<path class="eq" d="M145 53H155M145 59H155"/>` + one(162, 1));
}

/** One box per crate on crates.io, stacked. */
function crates() {
  const s = 24;
  const d = 8;
  const rows: number[] = [];
  for (let left = facts.crates, w = 5; left > 0; left -= w, w = Math.max(1, w - 1)) rows.push(Math.min(w, left));
  let k = 0;
  const boxes = rows
    .map((count, r) => {
      const y = 108 - r * s;
      const left = W / 2 - (count * s + d) / 2;
      return Array.from({ length: count }, (_, c) => {
        const x = left + c * s;
        const t = y - s;
        return `<g class="cube" style="--i:${k++}"><path class="side" d="M${x + s} ${t}L${x + s + d} ${t - d}V${y - d}L${x + s} ${y}Z"/><path class="lid" d="M${x} ${t}L${x + d} ${t - d}H${x + s + d}L${x + s} ${t}Z"/><rect class="face" x="${x}" y="${t}" width="${s}" height="${s}"/></g>`;
      }).join("");
    })
    .join("");
  return svg("crates", boxes);
}

export const jobArt = (kind: "speed" | "same" | "catch" | "threads" | "receipt" | "crates") =>
  ({ speed, same, catch: caught, threads, receipt, crates })[kind]();
