/**
 * The dispatch figure's map: the places a call can go through NetworkX's dispatcher and the roads between them, drawn
 * when the page is built. Two layouts of the same map, wide for the side-by-side figure and tall for phones; the
 * figure lights the same places and roads in both, and CSS shows one. `lit` draws a route already walked, for a page
 * without scripts.
 */
import { ROADS, type Hop, type Place, type Road } from "./figures/dispatch-path";

interface Spot {
  x: number;
  y: number;
  w: number;
  h: number;
}
interface Layout {
  w: number;
  h: number;
  at: Record<Place, Spot>;
  roads: Record<Road, string>;
  /** Where the fork's question and its two answers are written. */
  ask: [x: number, y: number, anchor: "start" | "middle"];
  yes: [x: number, y: number];
  no: [x: number, y: number];
  sub: boolean;
}

const WIDE: Layout = {
  w: 760,
  h: 300,
  at: {
    call: { x: 54, y: 150, w: 92, h: 46 },
    dispatch: { x: 178, y: 150, w: 112, h: 46 },
    fork: { x: 296, y: 150, w: 48, h: 48 },
    convert: { x: 420, y: 62, w: 104, h: 46 },
    cache: { x: 542, y: 62, w: 96, h: 46 },
    rust: { x: 672, y: 62, w: 120, h: 46 },
    nx: { x: 542, y: 238, w: 150, h: 46 },
    result: { x: 700, y: 150, w: 104, h: 46 },
  },
  roads: {
    "call-dispatch": "M100 150H122",
    "dispatch-fork": "M234 150H272",
    "fork-convert": "M296 126V70Q296 62 304 62H368",
    "convert-cache": "M472 62H494",
    "fork-cache": "M296 126V24Q296 16 304 16H534Q542 16 542 24V39",
    "cache-rust": "M590 62H612",
    "rust-result": "M672 85V127",
    "fork-nx": "M296 174V230Q296 238 304 238H467",
    "nx-result": "M617 238H692Q700 238 700 230V173",
    "dispatch-nx": "M178 173V276Q178 284 186 284H534Q542 284 542 276V261",
    "rust-nx": "M636 85L600 215",
  },
  ask: [330, 147, "start"],
  yes: [304, 110],
  no: [304, 198],
  sub: true,
};

const TALL: Layout = {
  w: 340,
  h: 394,
  at: {
    call: { x: 170, y: 22, w: 124, h: 36 },
    dispatch: { x: 170, y: 78, w: 132, h: 36 },
    fork: { x: 170, y: 140, w: 40, h: 40 },
    convert: { x: 82, y: 200, w: 132, h: 36 },
    cache: { x: 82, y: 256, w: 132, h: 36 },
    rust: { x: 82, y: 312, w: 132, h: 36 },
    nx: { x: 262, y: 256, w: 120, h: 36 },
    result: { x: 170, y: 370, w: 132, h: 36 },
  },
  roads: {
    "call-dispatch": "M170 40V60",
    "dispatch-fork": "M170 96V120",
    "fork-convert": "M150 140H90Q82 140 82 148V182",
    "convert-cache": "M82 218V238",
    "fork-cache": "M150 140H14Q6 140 6 148V248Q6 256 14 256H16",
    "cache-rust": "M82 274V294",
    "rust-result": "M82 330V362Q82 370 90 370H104",
    "fork-nx": "M190 140H254Q262 140 262 148V238",
    "nx-result": "M262 274V362Q262 370 254 370H236",
    "dispatch-nx": "M236 78H326Q334 78 334 86V248Q334 256 326 256H322",
    "rust-nx": "M148 312H198Q206 312 206 304V274",
  },
  ask: [180, 112, "start"],
  yes: [124, 133],
  no: [200, 133],
  sub: false,
};

/** What each place is called on the map, and the line under it. */
const NAMES: Record<Place, [name: string, sub: string]> = {
  call: ["Your call", "your code"],
  dispatch: ["Dispatcher", "networkx"],
  fork: ["?", ""],
  convert: ["Convert", "first call only"],
  cache: ["Cache", "kept on G"],
  rust: ["Rust kernel", "franken_networkx"],
  nx: ["NetworkX", "runs it itself"],
  result: ["Result", "back to you"],
};
/** Each place's colour: azure is you, slate is NetworkX, copper is Rust. */
const COLOUR: Record<Place, string> = {
  call: "#5cc8ff",
  dispatch: "#8f9db3",
  fork: "#e8eef7",
  convert: "#f2c94c",
  cache: "#4fe3c1",
  rust: "#ff8f57",
  nx: "#8f9db3",
  result: "#5cc8ff",
};
/** A road takes the colour of the side it serves. */
const ROAD_COLOUR: Record<Road, string> = {
  "call-dispatch": "#5cc8ff",
  "dispatch-fork": "#5cc8ff",
  "fork-convert": "#ff8f57",
  "convert-cache": "#ff8f57",
  "fork-cache": "#4fe3c1",
  "cache-rust": "#ff8f57",
  "rust-result": "#ff8f57",
  "fork-nx": "#b8c4d6",
  "nx-result": "#b8c4d6",
  "dispatch-nx": "#b8c4d6",
  "rust-nx": "#ff8f57",
};

function place(p: Place, s: Spot, sub: boolean, cls: string) {
  const [name, line] = NAMES[p];
  const head = `<g class="place${cls}${p === "fork" ? " fork" : ""}" data-n="${p}" data-x="${s.x}" data-y="${s.y}" style="--k:${COLOUR[p]}">`;
  if (p === "fork")
    return `${head}<path class="ring" d="M${s.x} ${s.y - s.h / 2 - 5}L${s.x + s.w / 2 + 5} ${s.y}L${s.x} ${s.y + s.h / 2 + 5}L${s.x - s.w / 2 - 5} ${s.y}Z"/><path class="box" d="M${s.x} ${s.y - s.h / 2}L${s.x + s.w / 2} ${s.y}L${s.x} ${s.y + s.h / 2}L${s.x - s.w / 2} ${s.y}Z"/><text class="name" x="${s.x}" y="${s.y + 5}">?</text></g>`;
  const x = s.x - s.w / 2;
  const y = s.y - s.h / 2;
  return `${head}<rect class="ring" x="${x - 4}" y="${y - 4}" width="${s.w + 8}" height="${s.h + 8}" rx="15"/><rect class="box" x="${x}" y="${y}" width="${s.w}" height="${s.h}" rx="11"/><text class="name" x="${s.x}" y="${sub ? s.y - 1 : s.y + 4.5}">${name}</text>${
    sub ? `<text class="sub" x="${s.x}" y="${s.y + 13}">${line}</text>` : ""
  }</g>`;
}

export function dispatchMap(kind: "wide" | "tall", lit: Hop[]) {
  const L = kind === "wide" ? WIDE : TALL;
  const visited = new Set<string>(lit.flatMap(([a, b]) => [a, b]));
  const walked = new Set(lit.map(([a, b]) => [`${a}-${b}`, `${b}-${a}`]).flat());
  const roads = ROADS.map((r) => `<path class="road" d="${L.roads[r]}"/>`).join("");
  const lights = ROADS.map(
    (r) => `<path class="lit${walked.has(r) ? " on" : ""}" data-e="${r}" d="${L.roads[r]}" pathLength="1" style="--k:${ROAD_COLOUR[r]}"/>`,
  ).join("");
  const end = lit.at(-1)?.[1];
  const places = (Object.keys(L.at) as Place[]).map((p) => place(p, L.at[p], L.sub, visited.has(p) ? (p === end ? " on now" : " on") : "")).join("");
  const tok = end ? L.at[end] : L.at.call;
  const answered = (yes: boolean) => lit.some(([a, b]) => a === "fork" && (b === "nx") !== yes);
  return `<svg class="dmap ${kind}" viewBox="0 0 ${L.w} ${L.h}" role="img" aria-label="NetworkX's dispatcher: your call reaches the dispatcher, which asks whether franken_networkx implements the function. If it does, the graph is converted once and cached, and the Rust kernel answers. If not, NetworkX runs the call itself. The result comes back to you.">${roads}${lights}${places}<text class="ask" x="${L.ask[0]}" y="${L.ask[1]}" text-anchor="${L.ask[2]}">Implements it?</text>${
    L.sub ? `<text class="ask sub" x="${L.ask[0]}" y="${L.ask[1] + 13}" text-anchor="${L.ask[2]}">franken_networkx</text>` : ""
  }<text class="yn yes${answered(true) ? " on" : ""}" x="${L.yes[0]}" y="${L.yes[1]}">yes</text><text class="yn no${answered(false) ? " on" : ""}" x="${L.no[0]}" y="${L.no[1]}">no</text><g class="tok" transform="translate(${tok.x} ${tok.y})"><circle class="halo" r="11"/><circle r="5"/></g></svg>`;
}
