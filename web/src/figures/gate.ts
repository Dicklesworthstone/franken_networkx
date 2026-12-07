/**
 * The decision rule in fnx-runtime (`RuntimePolicy::action_for`): the action with the lowest expected loss, given p.
 * Allow costs p·A, validating costs V, refusing costs (1 − p)·R; ties go to the earlier action, as in the Rust.
 */
import { $, range, seg } from "./lib";

export const MATRIX = {
  strict: { A: 100, V: 25, R: 60 },
  hardened: { A: 120, V: 30, R: 70 },
} as const;
export type Mode = keyof typeof MATRIX;

export function action(p: number, m: Mode) {
  const { A, V, R } = MATRIX[m];
  const allow = p * A;
  const validate = V;
  const refuse = (1 - p) * R;
  const pick = allow <= validate && allow <= refuse ? "allow" : validate <= refuse ? "full_validate" : "fail_closed";
  return { allow, validate, refuse, pick };
}
/** Where the cheapest action changes: allow → validate at V/A, validate → refuse at 1 − V/R. */
export const edges = (m: Mode): [number, number] => [MATRIX[m].V / MATRIX[m].A, 1 - MATRIX[m].V / MATRIX[m].R];

const NAMES: Record<string, string> = { allow: "allow", full_validate: "validate", fail_closed: "refuse" };
/** The sum under the chart: what each action costs at p. The page is built with it for the starting p. */
export function costs(p: number, m: Mode) {
  const { A, V, R } = MATRIX[m];
  const r = action(p, m);
  return `Allow: ${p.toFixed(2)} × ${A} = ${r.allow.toFixed(1)}. Validate: ${V}. Refuse: (1 − ${p.toFixed(2)}) × ${R} = ${r.refuse.toFixed(1)}.`;
}

export default function mount(root: HTMLElement) {
  const svg = $<SVGSVGElement>(root, "[data-chart]");
  const out = $(root, "[data-action]");
  const why = $(root, "[data-why]");
  let mode: Mode = "strict";
  let p = 0.08;
  // Drawn at the width it's shown at, so its labels stay at 11px on a phone instead of shrinking with the chart.
  let W = 640;
  const X0 = 40;
  const Y0 = 250;
  const Y1 = 18;
  const max = 130;
  const x = (v: number) => X0 + v * (W - 14 - X0);
  const y = (v: number) => Y0 - (v / max) * (Y0 - Y1);

  function draw() {
    svg.setAttribute("viewBox", `0 0 ${W} 300`);
    const X1 = W - 14;
    const { A, V, R } = MATRIX[mode];
    const [a, b] = edges(mode);
    const r = action(p, mode);
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => `<text x="${x(t)}" y="${Y0 + 22}" text-anchor="middle">${t}</text>`).join("");
    const yt = [0, 50, 100].map((t) => `<text x="${X0 - 10}" y="${y(t) + 4}" text-anchor="end">${t}</text><line class="axis" x1="${X0}" x2="${X1}" y1="${y(t)}" y2="${y(t)}" opacity=".35"/>`).join("");
    const marks = [
      [0.08, "add_edge"],
      [0.22, "self-loop"],
    ]
      .map(([v, t]) => `<circle class="mark" cx="${x(v as number)}" cy="${Y0}" r="4"/><text x="${x(v as number)}" y="${Y0 - 10}" text-anchor="middle">${t}</text>`)
      .join("");
    svg.innerHTML = `
<rect class="zone" x="${x(0)}" y="${Y1}" width="${x(a) - x(0)}" height="${Y0 - Y1}" fill="#4fe3c1"/>
<rect class="zone" x="${x(a)}" y="${Y1}" width="${x(b) - x(a)}" height="${Y0 - Y1}" fill="#f2c94c"/>
<rect class="zone" x="${x(b)}" y="${Y1}" width="${x(1) - x(b)}" height="${Y0 - Y1}" fill="#ff7a8a"/>
${yt}<line class="axis" x1="${X0}" x2="${X1}" y1="${Y0}" y2="${Y0}"/>${ticks}
<text x="${X1}" y="${Y0 + 40}" text-anchor="end">p, chance of incompatibility</text>
<line class="ln l-allow" x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(A)}"/>
<line class="ln l-validate" x1="${x(0)}" y1="${y(V)}" x2="${x(1)}" y2="${y(V)}"/>
<line class="ln l-refuse" x1="${x(0)}" y1="${y(R)}" x2="${x(1)}" y2="${y(0)}"/>
<text x="${x(1) - 6}" y="${y(A) - 10}" text-anchor="end" style="fill:#4fe3c1">allow</text>
<text x="${x(1) - 6}" y="${y(V) - 10}" text-anchor="end" style="fill:#f2c94c">validate</text>
<text x="${x(0) + 6}" y="${y(R) - 8}" style="fill:#ff7a8a">refuse</text>
<text x="${x(a)}" y="${Y1 + 14}" text-anchor="middle">${a.toFixed(2)}</text><text x="${x(b)}" y="${Y1 + 14}" text-anchor="middle">${b.toFixed(3)}</text>
${marks}<line class="cursor" x1="${x(p)}" x2="${x(p)}" y1="${Y1}" y2="${Y0}"/>`;
    out.className = `action ${r.pick}`;
    out.textContent = NAMES[r.pick]!;
    why.textContent = costs(p, mode);
  }
  seg(root, "gmode", (v) => {
    mode = v as Mode;
    draw();
  });
  range(
    root,
    "p",
    (v) => `p = ${v.toFixed(2)}`,
    (v) => {
      p = v;
      draw();
    },
  );
  // Measured on the chart's box rather than the <svg>, whose clientWidth some browsers report as 0.
  const holder = svg.parentElement!;
  const fit = () => Math.max(300, Math.round(holder.clientWidth));
  new ResizeObserver(() => {
    const w = fit();
    if (w === W) return;
    W = w;
    draw();
  }).observe(holder);
  // The first drawing is at the width the chart is shown at. Drawn 640 wide and corrected only when the observer
  // reports, it can be painted for a frame at the wrong height, moving everything below it.
  W = fit();
  draw();
}
