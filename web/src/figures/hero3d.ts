/**
 * The hero in three dimensions: the network as a lit cloud in depth, turning slowly, and FrankenNetworkX's kernels run
 * on it in WebAssembly. Every highlight is an answer from the Rust crates (see `solve` in hero-net); this module only
 * draws them. Throws before it touches the console if WebGL can't be had, so the hero can fall back to the flat one.
 *
 * Drawing is four objects, each one draw call, all additive light on a transparent canvas over the hero's own
 * gradient: the nodes (points), the edges (line segments), ribbons for the route and the bridges, and rings for the
 * ends of a route, the picked node and the top-ranked one. A result is written once into per-vertex attributes; every
 * animation after that (Dijkstra's frontier, communities blooming, Kruskal's tree drawing on) is a uniform the shaders
 * read, so a frame costs the same few calls whatever the graph's size.
 */
import {
  AddEquation,
  BufferAttribute,
  BufferGeometry,
  CustomBlending,
  DynamicDrawUsage,
  InstancedBufferAttribute,
  InstancedBufferGeometry,
  LineSegments,
  Matrix4,
  Mesh,
  OneFactor,
  PerspectiveCamera,
  Points,
  Scene,
  ShaderMaterial,
  WebGLRenderer,
} from "three";
import { engine, type Engine, type GraphIn } from "./engine";
import { colourGroups, graphOf, makeCloud, receipt, solve, tally, type Algo, type Cloud, type Solved } from "./hero-net";
import { $, clamp, fmt, frame, loop, range, reduced, rng, seg, smooth } from "./lib";

type RGB = [number, number, number];
const hex = (h: number): RGB => [((h >> 16) & 255) / 255, ((h >> 8) & 255) / 255, (h & 255) / 255];
const mixRGB = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
// The site's palette: azure is the library you call, copper the Rust underneath.
const NODE = hex(0x8cbcff);
const EDGE = hex(0x6f9be0);
const AZURE = hex(0x5cc8ff);
const AZURE_2 = hex(0xa3dfff);
const COPPER = hex(0xff8f57);
const PEACH = hex(0xffd2b0);
const MINT = hex(0x4fe3c1);
const MINT_2 = hex(0xbff5e6);
const CORAL = hex(0xff7a8a);
const WHITE: RGB = [1, 1, 1];
const HUES = [0x5cc8ff, 0x4fe3c1, 0xff8f57, 0xf2c94c, 0xab9dff, 0xff7a8a, 0x9be36a, 0x7ea6ff, 0xff9bd2, 0x39d0d0, 0xe0b6ff, 0xffd48a].map(hex);

/** How long each picture takes to arrive, in seconds; none of them move once arrived. */
const SPAN: Record<Algo, number> = { path: 1.8, louvain: 1.6, pagerank: 1.5, betweenness: 1.5, mst: 2.6, cuts: 1.1 };
/** The route draws on in this long once the frontier reaches its far end. */
const DRAW = 0.6;
/** Degrees a second the camera turns by itself. */
const DRIFT = 2.4;
/**
 * The least time between frames, in ms, by what is going on. A hand on the scene (a drag, its glide, the lean toward
 * the mouse) gets every frame. A picture arriving by itself gets 30 a second. The drift alone moves the cloud under a
 * pixel a frame, so it gets 20 a second, or 12 on a phone, where the cloud is smaller and the battery matters more.
 */
const PACE = { arriving: 33, drifting: 50, driftingSmall: 83 } as const;

/* ---------- Shaders ---------- */
// Light adds: each fragment writes its colour already multiplied by its strength, and as its alpha the strongest of
// its channels, so the sums stay valid premultiplied colour and the canvas lays over the hero's gradient as light.
const ADD = {
  blending: CustomBlending,
  blendEquation: AddEquation,
  blendSrc: OneFactor,
  blendDst: OneFactor,
  blendSrcAlpha: OneFactor,
  blendDstAlpha: OneFactor,
  transparent: true,
  depthTest: false,
  depthWrite: false,
} as const;
/** At most this many lines of the hero's words lie over the scene (the headline's and the lede's, on a desktop). */
const COPY_RECTS = 8;
// Every fragment's light goes out through here. Over the hero's words (each line's box, in device pixels from the
// canvas's bottom-left, feathered by uFeather) it fades almost to nothing, so the headline and the lede read crisply
// however the cloud turns.
const LIGHT = /* glsl */ `
uniform vec4 uCopy[${COPY_RECTS}];
uniform float uFeather, uLines;
float clearOfCopy() {
  float k = 1.0;
  for (int i = 0; i < ${COPY_RECTS}; i++) {
    if (float(i) >= uLines) break;
    vec2 d = max(uCopy[i].xy - gl_FragCoord.xy, gl_FragCoord.xy - uCopy[i].zw);
    k = min(k, smoothstep(0.0, uFeather, length(max(d, 0.0))));
  }
  return k;
}
vec4 light(vec3 c) { c *= mix(0.05, 1.0, clearOfCopy()); return vec4(c, max(c.r, max(c.g, c.b))); }`;
// Shared by all: haze with depth and the entrance from the centre outward.
const COMMON = /* glsl */ `
uniform float uNear, uFar, uIntro, uRadius;
float haze(float depth) { return 1.0 - 0.84 * smoothstep(uNear, uFar, depth); }
float intro(vec3 p) { float r = length(p) / uRadius; return smoothstep(r * 0.75, r * 0.75 + 0.25, uIntro); }
`;
const NODE_VS = /* glsl */ `
attribute vec3 aColor;
attribute vec4 aMeta; // size (px), brightness, when it lights (share of the animation; <0 always, >1 never), ring
uniform float uSpread, uTime, uFocus, uPx, uBaseSize, uBaseBright;
uniform vec3 uBase;
varying vec3 vColor;
varying float vAlpha, vRing, vSoft;
${COMMON}
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  float depth = -mv.z;
  float t = aMeta.z;
  float on = t < 0.0 ? 1.0 : step(t, uSpread);
  float flash = t < 0.0 ? 0.0 : on * (1.0 - smoothstep(0.0, 0.07, uSpread - t));
  float blur = smoothstep(0.3, 1.25, abs(depth - uFocus) / uRadius);
  float twinkle = 0.88 + 0.12 * sin(uTime * 1.4 + dot(position, vec3(17.0, 11.0, 23.0)));
  float size = mix(uBaseSize, aMeta.x, on) * (1.0 + 0.9 * flash) * (1.0 + 0.6 * blur);
  vColor = mix(mix(uBase, aColor, on), vec3(1.0), 0.6 * flash);
  vAlpha = (mix(uBaseBright, aMeta.y, on) + 1.2 * flash) * haze(depth) * intro(position) * twinkle / (1.0 + 1.3 * blur);
  vRing = aMeta.w * on * intro(position) * (0.35 + 0.65 * haze(depth));
  vSoft = blur;
  gl_PointSize = clamp(size * uPx * uFocus / depth, 1.0, 160.0);
  gl_Position = projectionMatrix * mv;
}`;
const NODE_FS = /* glsl */ `
${LIGHT}
varying vec3 vColor;
varying float vAlpha, vRing, vSoft;
void main() {
  vec2 p = gl_PointCoord * 2.0 - 1.0;
  float r2 = dot(p, p);
  if (r2 > 1.0) discard;
  float r = sqrt(r2);
  // A hot core in a wide soft halo; out of focus, the core spreads into a disc.
  float core = 1.0 - smoothstep(0.06 + 0.3 * vSoft, 0.19 + 0.34 * vSoft, r);
  float halo = exp(-r2 * 4.6) * 0.4;
  float ring = vRing * (1.0 - smoothstep(0.0, 0.06, abs(r - 0.6))) * 0.85;
  gl_FragColor = light(vColor * ((core + halo) * vAlpha + ring));
}`;
const EDGE_VS = /* glsl */ `
attribute vec3 aColor;
attribute vec2 aMeta; // brightness, when it lights
varying vec3 vColor;
varying float vBright, vT, vFade;
${COMMON}
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vColor = aColor;
  vBright = aMeta.x;
  vT = aMeta.y;
  vFade = haze(-mv.z) * intro(position);
  gl_Position = projectionMatrix * mv;
}`;
const EDGE_FS = /* glsl */ `
${LIGHT}
uniform float uSpread, uBaseBright;
uniform vec3 uBase;
varying vec3 vColor;
varying float vBright, vT, vFade;
void main() {
  // Read per fragment, so an edge whose ends light at different moments grows from one to the other.
  float on = vT < 0.0 ? 1.0 : step(vT, uSpread);
  float flash = vT < 0.0 ? 0.0 : on * (1.0 - smoothstep(0.0, 0.05, uSpread - vT));
  vec3 c = mix(mix(uBase, vColor, on), vec3(1.0), 0.5 * flash);
  gl_FragColor = light(c * (mix(uBaseBright, vBright, on) + 0.8 * flash) * vFade);
}`;
// A ribbon: one screen-facing quad per segment, its width in pixels whatever the depth.
const RIBBON_VS = /* glsl */ `
attribute vec3 iA, iB;
attribute vec2 iU; // where the segment starts and ends along the whole, 0 to 1
uniform vec2 uRes;
uniform float uWidth;
varying float vU, vSide, vFade;
${COMMON}
void main() {
  vec4 a = projectionMatrix * modelViewMatrix * vec4(iA, 1.0);
  vec4 b = projectionMatrix * modelViewMatrix * vec4(iB, 1.0);
  vec2 sa = a.xy / a.w * uRes;
  vec2 sb = b.xy / b.w * uRes;
  vec2 dir = normalize(sb - sa + vec2(1e-5, 0.0));
  vec2 side = vec2(-dir.y, dir.x);
  vec4 c = mix(a, b, position.x);
  vec2 off = side * position.y * uWidth + dir * (position.x * 2.0 - 1.0) * uWidth * 0.5;
  c.xy += off / uRes * c.w;
  vU = mix(iU.x, iU.y, position.x);
  vSide = position.y;
  vec3 mid = mix(iA, iB, position.x);
  vFade = haze(-(modelViewMatrix * vec4(mid, 1.0)).z) * intro(mid);
  gl_Position = c;
}`;
const RIBBON_FS = /* glsl */ `
${LIGHT}
uniform vec3 uColor;
uniform float uDraw, uPulse, uBright;
varying float vU, vSide, vFade;
void main() {
  if (vU > uDraw) discard;
  float s2 = vSide * vSide;
  float core = exp(-s2 * 14.0);
  float glow = exp(-s2 * 3.0) * 0.45;
  float head = uDraw < 1.0 ? smoothstep(uDraw - 0.1, uDraw, vU) : 0.0;
  float pulse = exp(-pow((vU - uPulse) * 12.0, 2.0));
  float a = (core + glow) * (1.0 + 1.4 * head + 1.3 * pulse) * vFade * uBright;
  gl_FragColor = light(mix(uColor, vec3(1.0), core * 0.3 + pulse * 0.35) * a);
}`;
const RING_VS = /* glsl */ `
attribute vec3 aColor;
attribute float aSize;
uniform float uPx, uFocus, uTime;
varying vec3 vColor;
varying float vBeat;
${COMMON}
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vColor = aColor * intro(position);
  vBeat = 0.5 + 0.5 * sin(uTime * 3.2);
  gl_PointSize = aSize * uPx * mix(1.0, uFocus / -mv.z, 0.5);
  gl_Position = projectionMatrix * mv;
}`;
const RING_FS = /* glsl */ `
${LIGHT}
varying vec3 vColor;
varying float vBeat;
void main() {
  vec2 p = gl_PointCoord * 2.0 - 1.0;
  float r = length(p);
  if (r > 1.0) discard;
  float ring = 1.0 - smoothstep(0.0, 0.09, abs(r - 0.62));
  float glow = exp(-pow((r - 0.62) * 5.0, 2.0)) * (0.25 + 0.2 * vBeat);
  gl_FragColor = light(vColor * (ring * 0.95 + glow));
}`;

/** A ribbon: segments drawn as quads, instanced, with room for `cap` of them. */
function ribbon(colour: RGB, width: number, shared: Record<string, { value: unknown }>) {
  const geometry = new InstancedBufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(new Float32Array([0, -1, 0, 1, -1, 0, 0, 1, 0, 1, 1, 0]), 3));
  geometry.setIndex([0, 1, 2, 2, 1, 3]);
  const material = new ShaderMaterial({
    ...ADD,
    vertexShader: RIBBON_VS,
    fragmentShader: RIBBON_FS,
    uniforms: { ...shared, uColor: { value: colour }, uWidth: { value: width }, uDraw: { value: 0 }, uPulse: { value: -1 }, uBright: { value: 1 } },
  });
  const mesh = new Mesh(geometry, material);
  mesh.frustumCulled = false;
  let cap = 0;
  let a = new Float32Array(0);
  let b = new Float32Array(0);
  let u = new Float32Array(0);
  return {
    mesh,
    material,
    /** Segments between consecutive points of each line, each line's own share from 0 to 1. */
    set(pos: Float32Array, lines: number[][]) {
      const count = lines.reduce((t, l) => t + Math.max(0, l.length - 1), 0);
      if (count > cap) {
        cap = Math.max(64, count * 2);
        a = new Float32Array(cap * 3);
        b = new Float32Array(cap * 3);
        u = new Float32Array(cap * 2);
        for (const [name, array, size] of [["iA", a, 3], ["iB", b, 3], ["iU", u, 2]] as const)
          geometry.setAttribute(name, new InstancedBufferAttribute(array, size).setUsage(DynamicDrawUsage));
      }
      let k = 0;
      for (const line of lines) {
        let total = 0;
        for (let i = 1; i < line.length; i++) total += dist(pos, line[i - 1]!, line[i]!);
        let along = 0;
        for (let i = 1; i < line.length; i++) {
          const p = line[i - 1]!;
          const q = line[i]!;
          a.set(pos.subarray(p * 3, p * 3 + 3), k * 3);
          b.set(pos.subarray(q * 3, q * 3 + 3), k * 3);
          const d = dist(pos, p, q);
          u[k * 2] = total ? along / total : 0;
          u[k * 2 + 1] = total ? (along + d) / total : 1;
          along += d;
          k++;
        }
      }
      geometry.instanceCount = count;
      mesh.visible = count > 0;
      for (const name of ["iA", "iB", "iU"]) if (geometry.getAttribute(name)) geometry.getAttribute(name).needsUpdate = true;
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
const dist = (pos: Float32Array, p: number, q: number) =>
  Math.hypot(pos[p * 3]! - pos[q * 3]!, pos[p * 3 + 1]! - pos[q * 3 + 1]!, pos[p * 3 + 2]! - pos[q * 3 + 2]!);

/** Builds the scene on a new canvas in the hero's field and returns it, or throws if WebGL can't draw it. */
async function stage(field: HTMLElement) {
  const canvas = document.createElement("canvas");
  canvas.className = "gl";
  field.prepend(canvas);
  let renderer: WebGLRenderer | undefined;
  try {
    const options = {
      antialias: true,
      alpha: true,
      premultipliedAlpha: true,
      powerPreference: "high-performance",
      // Software rendering would make the scene a slideshow; the flat hero is better there.
      failIfMajorPerformanceCaveat: true,
    } as const;
    // The context is asked for here, not by three, so a browser without one falls back without logging errors.
    const context = canvas.getContext("webgl2", { ...options, depth: true, stencil: false, preserveDrawingBuffer: false });
    if (!context) throw Error("no WebGL 2 context here");
    renderer = new WebGLRenderer({ canvas, context, ...options });
    renderer.setClearColor(0x000000, 0);
    let broken = false;
    renderer.debug.onShaderError = () => (broken = true);
    const scene = new Scene();
    const camera = new PerspectiveCamera(38, 1, 0.05, 40);
    const shared = {
      uNear: { value: 3 },
      uFar: { value: 6 },
      uIntro: { value: 0 },
      uRadius: { value: 1.5 },
      uSpread: { value: 0 },
      uTime: { value: 0 },
      uFocus: { value: 4 },
      uPx: { value: 1 },
      uRes: { value: [1, 1] },
      uCopy: { value: new Float32Array(COPY_RECTS * 4).fill(-1e6) },
      uFeather: { value: 60 },
      uLines: { value: 0 },
    };
    const nodes = new Points(
      new BufferGeometry(),
      new ShaderMaterial({
        ...ADD,
        vertexShader: NODE_VS,
        fragmentShader: NODE_FS,
        uniforms: { ...shared, uBase: { value: NODE }, uBaseSize: { value: 8 }, uBaseBright: { value: 0.5 } },
      }),
    );
    const edges = new LineSegments(
      new BufferGeometry(),
      new ShaderMaterial({ ...ADD, vertexShader: EDGE_VS, fragmentShader: EDGE_FS, uniforms: { ...shared, uBase: { value: EDGE }, uBaseBright: { value: 0.12 } } }),
    );
    const route = ribbon(COPPER, 5, shared);
    const bridges = ribbon(CORAL, 4, shared);
    const rings = new Points(new BufferGeometry(), new ShaderMaterial({ ...ADD, vertexShader: RING_VS, fragmentShader: RING_FS, uniforms: { ...shared } }));
    const ringPos = new Float32Array(6 * 3);
    const ringColour = new Float32Array(6 * 3);
    const ringSize = new Float32Array(6);
    rings.geometry.setAttribute("position", new BufferAttribute(ringPos, 3).setUsage(DynamicDrawUsage));
    rings.geometry.setAttribute("aColor", new BufferAttribute(ringColour, 3).setUsage(DynamicDrawUsage));
    rings.geometry.setAttribute("aSize", new BufferAttribute(ringSize, 1).setUsage(DynamicDrawUsage));
    rings.geometry.setDrawRange(0, 0);
    for (const o of [nodes, edges, rings]) o.frustumCulled = false;
    edges.renderOrder = 0;
    nodes.renderOrder = 1;
    bridges.mesh.renderOrder = 2;
    route.mesh.renderOrder = 3;
    rings.renderOrder = 4;
    route.mesh.visible = bridges.mesh.visible = false;
    scene.add(edges, nodes, bridges.mesh, route.mesh, rings);
    // A token graph, so every program compiles now, off the main thread where the browser can.
    const token = new Float32Array([0, 0, 0, 0.1, 0, 0]);
    nodes.geometry.setAttribute("position", new BufferAttribute(token, 3));
    nodes.geometry.setAttribute("aColor", new BufferAttribute(new Float32Array(6), 3));
    nodes.geometry.setAttribute("aMeta", new BufferAttribute(new Float32Array(8), 4));
    edges.geometry.setAttribute("position", new BufferAttribute(token, 3));
    edges.geometry.setAttribute("aColor", new BufferAttribute(new Float32Array(6), 3));
    edges.geometry.setAttribute("aMeta", new BufferAttribute(new Float32Array(4), 2));
    route.set(token, [[0, 1]]);
    bridges.set(token, [[0, 1]]);
    await renderer.compileAsync(scene, camera);
    renderer.render(scene, camera);
    route.set(token, []);
    bridges.set(token, []);
    if (broken) throw Error("a shader did not compile");
    return { canvas, renderer, scene, camera, shared, nodes, edges, route, bridges, rings, ringPos, ringColour, ringSize };
  } catch (error) {
    renderer?.dispose();
    renderer?.forceContextLoss();
    canvas.remove();
    throw error;
  }
}

/**
 * Starts the 3D hero. Resolves false, having touched nothing, when WebGL can't draw it, so the flat hero can start
 * instead; otherwise once the engine's first answer is drawn.
 */
export default async function mount(root: HTMLElement): Promise<boolean> {
  const field = $(root, ".field");
  const flat = $<HTMLCanvasElement>(field, "canvas");
  let st: Awaited<ReturnType<typeof stage>>;
  try {
    st = await stage(field);
  } catch (error) {
    console.warn("The 3D hero could not start, so the flat one runs instead:", error);
    return false;
  }
  const { canvas, renderer, scene, camera, shared, nodes, edges, route, bridges, rings } = st;
  // The flat canvas stays for the fallback; the live one takes its place and its name.
  canvas.setAttribute("role", "img");
  flat.hidden = true;
  const tip = $(root, "[data-tip]");
  // Placed by a translation each frame it follows a node, so it moves without a layout.
  tip.style.left = tip.style.top = "0px";
  const out = { ms: $(root, '[data-out="ms"]'), what: $(root, '[data-out="what"]'), receipt: $(root, '[data-out="receipt"]') };
  const pins = document.createElement("div");
  pins.className = "pins";
  pins.setAttribute("aria-hidden", "true");
  field.append(pins);
  /** A label over the scene, with what it last showed, so a frame touches the page only for what has changed. */
  interface Pin {
    el: HTMLElement;
    html: string;
    w: number;
    /** Which side of its node it hangs: 0 right, 1 left, 2 above. */
    side: number;
    x: number;
    y: number;
    on: boolean;
  }
  const pinOf = (): Pin => {
    const el = document.createElement("p");
    el.className = "pin";
    el.hidden = true;
    pins.append(el);
    return { el, html: "", w: 0, side: 0, x: NaN, y: NaN, on: false };
  };
  const pinA = pinOf();
  const pinB = pinOf();

  // Read once and on a resize: reading innerWidth in a frame, after a pin has moved, would force a style pass.
  let isWide = innerWidth >= 1000;
  const wide = () => isWide;
  let seed = 7;
  let size = wide() ? 1200 : 600;
  let algo: Algo = "path";
  let fnx: Engine | undefined;
  let busy = false;
  let paused = reduced;
  let touched = false;
  let cloud: Cloud;
  let graph: GraphIn;
  let edgeAt = new Map<number, number>();
  let solved: Solved | undefined;
  let ends: [number, number] = [0, 0];
  let picked: number | undefined;
  let hover = -1;
  // When the current picture started arriving, and (for a route) when its far end was reached.
  let started = 0;
  let reachAt = 1;
  let introAt = -1;
  /** When the page last scrolled while the hero was near; the hero holds still through a scroll. */
  let scrolledAt = -Infinity;
  const QUIET = 250;
  /** The canvas was cleared (resized, or its context restored) and needs a frame, scroll or no scroll. */
  let mustDraw = false;

  /* ---------- The graph, into buffers ---------- */
  let nColour = new Float32Array(0);
  let nMeta = new Float32Array(0);
  let eColour = new Float32Array(0);
  let eMeta = new Float32Array(0);
  let baseSize = 8;
  let body = 1;
  function build() {
    cloud = makeCloud(size, seed);
    graph = graphOf(cloud);
    const { n, pos, edges: list } = cloud;
    canvas.setAttribute(
      "aria-label",
      `A 3D network of ${fmt(n)} nodes, each linked to its near neighbours${reduced ? "" : ", turning slowly"}. The algorithms below light it up: routes, communities, rankings, spanning trees and cut points.`,
    );
    nodes.geometry.dispose();
    edges.geometry.dispose();
    nodes.geometry = new BufferGeometry();
    edges.geometry = new BufferGeometry();
    nColour = new Float32Array(n * 3);
    nMeta = new Float32Array(n * 4);
    nodes.geometry.setAttribute("position", new BufferAttribute(pos, 3));
    nodes.geometry.setAttribute("aColor", new BufferAttribute(nColour, 3).setUsage(DynamicDrawUsage));
    nodes.geometry.setAttribute("aMeta", new BufferAttribute(nMeta, 4).setUsage(DynamicDrawUsage));
    const m = list.length;
    const ePos = new Float32Array(m * 6);
    eColour = new Float32Array(m * 6);
    eMeta = new Float32Array(m * 4);
    edgeAt = new Map();
    list.forEach(([a, b], i) => {
      ePos.set(pos.subarray(a * 3, a * 3 + 3), i * 6);
      ePos.set(pos.subarray(b * 3, b * 3 + 3), i * 6 + 3);
      edgeAt.set(a * n + b, i);
    });
    edges.geometry.setAttribute("position", new BufferAttribute(ePos, 3));
    edges.geometry.setAttribute("aColor", new BufferAttribute(eColour, 3).setUsage(DynamicDrawUsage));
    edges.geometry.setAttribute("aMeta", new BufferAttribute(eMeta, 2).setUsage(DynamicDrawUsage));
    shared.uRadius.value = cloud.radius;
    // The body's size without the strands: nine nodes in ten lie within it.
    const far = Float32Array.from({ length: n }, (_, i) => Math.hypot(pos[i * 3]!, pos[i * 3 + 1]!, pos[i * 3 + 2]!)).sort();
    body = far[Math.floor(n * 0.9)] ?? cloud.radius;
    // Fewer nodes, bigger ones, so a small graph still reads.
    baseSize = 13 * clamp(Math.cbrt(1200 / n), 0.78, 1.45);
    solved = undefined;
    picked = undefined;
    hover = -1;
    paint();
    place();
  }
  const edgeOf = (a: number, b: number) => edgeAt.get(a < b ? a * cloud.n + b : b * cloud.n + a);

  /** Writes the current answer (or none) into the buffers and the shaders' settings. */
  function paint() {
    const { n, edges: list } = cloud;
    const nu = nodes.material.uniforms;
    const eu = edges.material.uniforms;
    const s = solved;
    const a = s?.algo;
    // Unlit: everything waits at its plain look until its moment (2: never).
    nMeta.fill(0);
    for (let i = 0; i < n; i++) {
      nMeta[i * 4] = baseSize;
      nMeta[i * 4 + 2] = 2;
    }
    for (let i = 0; i < list.length; i++) (eMeta[i * 4 + 1] = 2), (eMeta[i * 4 + 3] = 2);
    nu.uBaseSize!.value = baseSize;
    nu.uBaseBright!.value = !s ? 0.58 : a === "path" ? 0.4 : a === "mst" || a === "cuts" ? 0.36 : 0.28;
    eu.uBaseBright!.value = !s ? 0.13 : a === "path" ? 0.085 : a === "cuts" ? 0.075 : 0.05;
    const node = (i: number, c: RGB, sz: number, bright: number, t: number, ring = 0) => {
      nColour.set(c, i * 3);
      nMeta[i * 4] = sz;
      nMeta[i * 4 + 1] = bright;
      nMeta[i * 4 + 2] = t;
      nMeta[i * 4 + 3] = ring;
    };
    const edge = (i: number, c: RGB, bright: number, ta: number, tb = ta, cb: RGB = c) => {
      eColour.set(c, i * 6);
      eColour.set(cb, i * 6 + 3);
      eMeta[i * 4] = bright;
      eMeta[i * 4 + 1] = ta;
      eMeta[i * 4 + 2] = bright;
      eMeta[i * 4 + 3] = tb;
    };
    let lines: number[][] = [];
    let cuts: number[][] = [];
    if (s?.algo === "path" && s.order.length) {
      const at = new Float32Array(n).fill(2);
      for (const o of s.order) at[o.node] = (o.d / s.maxD) * 0.985;
      for (const o of s.order) {
        node(o.node, AZURE_2, baseSize * 1.1, 0.95, at[o.node]!);
        if (o.pred < 0) continue;
        const i = edgeOf(o.pred, o.node);
        if (i === undefined) continue;
        const [x] = list[i]!;
        // The edge lights from the end that settled first.
        edge(i, AZURE, 0.5, at[x]!, at[x === o.node ? o.pred : o.node]!);
      }
      reachAt = s.route.length ? at[s.route.at(-1)!]! : 1;
      lines = s.route.length > 1 ? [s.route] : [];
    } else if (s?.algo === "louvain" && s.groups.length) {
      const hue = colourGroups(s.groups, list, n, HUES.length);
      const at = new Float32Array(n).fill(2);
      // Largest first; each community from its middle outward.
      const order = s.groups.map((_, i) => i).sort((p, q) => s.groups[q]!.length - s.groups[p]!.length);
      order.forEach((g, k) => {
        const members = s.groups[g]!;
        let cx = 0;
        let cy = 0;
        let cz = 0;
        for (const v of members) (cx += cloud.pos[v * 3]!), (cy += cloud.pos[v * 3 + 1]!), (cz += cloud.pos[v * 3 + 2]!);
        cx /= members.length;
        cy /= members.length;
        cz /= members.length;
        let far = 1e-6;
        const d = members.map((v) => Math.hypot(cloud.pos[v * 3]! - cx, cloud.pos[v * 3 + 1]! - cy, cloud.pos[v * 3 + 2]! - cz));
        for (const x of d) far = Math.max(far, x);
        members.forEach((v, j) => (at[v] = (k / order.length) * 0.55 + (d[j]! / far) * 0.38));
      });
      for (let i = 0; i < n; i++) if (hue[i]! >= 0) node(i, HUES[hue[i]!]!, baseSize * 1.15, 0.95, at[i]!);
      list.forEach(([x, y], i) => {
        const same = hue[x] === hue[y] && hue[x]! >= 0;
        if (same) edge(i, HUES[hue[x]!]!, 0.36, at[x]!, at[y]!);
        else edge(i, EDGE, 0.04, Math.max(at[x]!, at[y]!));
      });
    } else if ((s?.algo === "pagerank" || s?.algo === "betweenness") && s.weight.length) {
      const rank = s.algo === "pagerank";
      // Each score as a share of the way from the lowest to the top. PageRank on a graph like this is fairly even, so
      // its share is squared to let the leaders stand out; betweenness is already steep and gets a square root.
      let lo = Infinity;
      for (let i = 0; i < n; i++) lo = Math.min(lo, s.weight[i]!);
      const share = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        const f = clamp((s.weight[i]! - lo) / Math.max(1e-9, 1 - lo), 0, 1);
        share[i] = rank ? f * f : Math.sqrt(f);
      }
      const at = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        const v = share[i]!;
        at[i] = 0.04 + (1 - v) * 0.8;
        const c = rank ? mixRGB(AZURE, WHITE, v * v * 0.7) : mixRGB(COPPER, PEACH, v * v);
        node(i, c, baseSize * (0.8 + v * (rank ? 3.4 : 3.8)), 0.3 + v * 1.15, at[i]!, i === s.top ? 1 : 0);
      }
      list.forEach(([x, y], i) => {
        const v = Math.min(share[x]!, share[y]!);
        edge(i, rank ? AZURE : COPPER, 0.04 + v * 0.55, Math.max(at[x]!, at[y]!));
      });
    } else if (s?.algo === "mst" && s.tree.length) {
      const at = new Float32Array(n).fill(2);
      s.tree.forEach(([x, y], k) => {
        const t = (k / s.tree.length) * 0.94;
        at[x] = Math.min(at[x]!, t);
        at[y] = Math.min(at[y]!, t);
        const i = edgeOf(x, y);
        if (i !== undefined) edge(i, MINT, 0.62, t);
      });
      for (let i = 0; i < n; i++) if (at[i]! <= 1) node(i, MINT_2, baseSize, 0.62, at[i]!);
    } else if (s?.algo === "cuts") {
      const draw = rng(seed * 17 + 3);
      for (const v of s.cutNodes) node(v, CORAL, baseSize * 2.7, 1.25, 0.05 + draw() * 0.35, 1);
      for (const [x, y] of s.cutEdges) {
        const i = edgeOf(x, y);
        if (i !== undefined) edge(i, CORAL, 0.8, 0.3);
      }
      cuts = s.cutEdges.map(([x, y]) => [x, y]);
    }
    for (const g of [nodes.geometry, edges.geometry]) for (const name of ["aColor", "aMeta"]) g.getAttribute(name).needsUpdate = true;
    route.set(cloud.pos, lines);
    bridges.set(cloud.pos, cuts);
    route.material.uniforms.uDraw!.value = 0;
    bridges.material.uniforms.uDraw!.value = 0;
    marks();
  }

  /** The rings: the route's ends, the node picked first, the top-ranked node, and the one under the pointer. */
  function marks() {
    const list: [number, RGB, number][] = [];
    const s = solved;
    if (algo === "path" && s?.algo === "path" && s.order.length) list.push([s.ends[0], WHITE, 22], [s.ends[1], COPPER, 26]);
    if (picked !== undefined) list.push([picked, WHITE, 30]);
    if (hover >= 0) list.push([hover, AZURE_2, 20]);
    list.slice(0, 6).forEach(([i, c, sz], k) => {
      st.ringPos.set(cloud.pos.subarray(i * 3, i * 3 + 3), k * 3);
      st.ringColour.set(c, k * 3);
      st.ringSize[k] = sz;
    });
    rings.geometry.setDrawRange(0, Math.min(6, list.length));
    for (const name of ["position", "aColor", "aSize"]) rings.geometry.getAttribute(name).needsUpdate = true;
  }

  /* ---------- Camera ---------- */
  let W = 1;
  let H = 1;
  let ratio = 1;
  const view = { az: 0.6, el: 0.2, dist: 4, spin: 0, px: 0, py: 0, wantX: 0, wantY: 0 };
  /**
   * Fits the camera to the cloud and the layout: beside the headline on a wide screen, filling the box on a phone. A
   * wide lens close in, so the near side of the cloud is big and bright and the far side small in the haze.
   */
  function place() {
    if (!cloud) return;
    const R = cloud.radius;
    const big = wide();
    camera.fov = big ? 44 : 50;
    camera.aspect = W / H;
    // How much of the view the body's width takes, at its middle; the near side runs wider, off the edge, and the
    // strands out to the satellites further still.
    const across = big ? Math.min(W * 0.6, H * 1.3) : W * 1.06;
    const perPx = (2 * body) / across;
    view.dist = (perPx * H) / (2 * Math.tan((camera.fov * Math.PI) / 360));
    view.el = big ? 0.22 : 0.42;
    camera.near = Math.max(0.05, view.dist - R * 2.5);
    camera.far = view.dist + R * 3;
    // A lens shift: the cloud's centre sits right of the headline and above the console (where the CSS glow is); on a
    // phone, high in its box, so it shows on the first screen under the buttons.
    camera.setViewOffset(W, H, big ? -W * 0.16 : 0, H * (big ? 0.05 : 0.07), W, H);
    camera.updateProjectionMatrix();
    shared.uFocus.value = view.dist;
    shared.uNear.value = view.dist - R * 0.5;
    shared.uFar.value = view.dist + R * 1.1;
  }
  function aim(now: number, dt: number) {
    if (!reduced && !paused && !dragging && now - dragEnd > 2600) view.az += ((DRIFT * Math.PI) / 180) * dt;
    view.az += view.spin * dt;
    view.spin *= Math.exp(-dt * 2.6);
    if (Math.abs(view.spin) < 1e-3) view.spin = 0;
    const k = 1 - Math.exp(-dt * 2.4);
    view.px += (view.wantX - view.px) * k;
    view.py += (view.wantY - view.py) * k;
    const bob = reduced ? 0 : Math.sin(now / 9000) * 0.05;
    const az = view.az + view.px * 0.1;
    const el = clamp(view.el + view.py * 0.06 + bob, -0.3, 1.1);
    camera.position.set(view.dist * Math.cos(el) * Math.sin(az), view.dist * Math.sin(el), view.dist * Math.cos(el) * Math.cos(az));
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
  }

  /* ---------- Screen positions ---------- */
  const vp = new Matrix4();
  const spot = new Float64Array(3);
  /**
   * Each node's position on the canvas (CSS px) and depth, for picking and placing. It is written into the same three
   * numbers every time (picking calls it for every node, every frame the mouse rests on a turning cloud), so read them
   * before the next call.
   */
  function project(i: number) {
    const e = vp.elements;
    const x = cloud.pos[i * 3]!;
    const y = cloud.pos[i * 3 + 1]!;
    const z = cloud.pos[i * 3 + 2]!;
    const w = e[3]! * x + e[7]! * y + e[11]! * z + e[15]!;
    spot[0] = ((e[0]! * x + e[4]! * y + e[8]! * z + e[12]!) / w * 0.5 + 0.5) * W;
    spot[1] = (0.5 - ((e[1]! * x + e[5]! * y + e[9]! * z + e[13]!) / w) * 0.5) * H;
    spot[2] = w;
    return spot;
  }
  const syncVP = () => vp.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  /** The node nearest a point on the canvas within `reach` px, the nearer of two close ones winning. */
  function nearest(mx: number, my: number, reach: number) {
    syncVP();
    let best = -1;
    let score = Infinity;
    for (let i = 0; i < cloud.n; i++) {
      const p = project(i);
      const d = (p[0]! - mx) ** 2 + (p[1]! - my) ** 2;
      if (d > reach * reach || underWords(p[0]!, p[1]!)) continue;
      const s = d + (p[2]! - view.dist) * 60;
      if (s < score) (score = s), (best = i);
    }
    return best;
  }
  /** Two far-apart nodes of the main piece, both in the open part of the view and on the near side. */
  const pickEnds = (): [number, number] => {
    syncVP();
    const [x0, y0, x1, y1] = wide() ? [0.5, 0.14, 0.95, 0.7] : [0.08, 0.16, 0.92, 0.84];
    const open = cloud.giant.filter((i) => {
      const [x, y, w] = project(i);
      return x! > x0 * W && x! < x1 * W && y! > y0 * H && y! < y1 * H && w! < view.dist + cloud.radius * 0.15;
    });
    const g = open.length > 10 ? open : cloud.giant;
    const draw = rng(seed * 31 + Math.floor(performance.now()));
    let best: [number, number] = [g[0]!, g[0]!];
    let far = -1;
    for (let k = 0; k < 24; k++) {
      const a = g[Math.floor(draw() * g.length)]!;
      const b = g[Math.floor(draw() * g.length)]!;
      const d = dist(cloud.pos, a, b);
      if (d > far) (far = d), (best = [a, b]);
    }
    return best;
  };

  /* ---------- Runs ---------- */
  let again = false;
  async function run() {
    if (!fnx) return;
    if (busy) {
      again = true;
      return;
    }
    busy = true;
    if ((algo === "betweenness" || algo === "louvain") && cloud.n > 1500) out.what.textContent = "Running…";
    await frame();
    try {
      solved = solve(fnx, graph, cloud.n, algo, ends);
      started = performance.now();
      paint();
      show(solved);
      if (solved.algo !== "path" && solved.top >= 0) picked = undefined;
    } catch (error) {
      out.what.textContent = String(error instanceof Error ? error.message : error);
    } finally {
      busy = false;
      wake();
      if (again) {
        again = false;
        void run();
      }
    }
  }
  function show(s: Solved) {
    out.ms.textContent = tally(s.answer);
    out.what.textContent = s.text;
    out.receipt.innerHTML = receipt(s.answer);
  }

  /* ---------- Frames ---------- */
  /** How far the current picture has got, 0 to 1, and whether anything is still on its way (one object, reused). */
  const arrival = { spread: 1, drawn: 1, moving: false };
  const progress = (now: number) => {
    const s = solved;
    const t = (now - started) / 1000;
    const span = s ? SPAN[s.algo] : 1;
    const done = !s || reduced;
    arrival.spread = done ? 1 : s.algo === "path" ? Math.min(1, t / span) : smooth(t / span);
    arrival.drawn = done ? 1 : s.algo === "path" ? clamp((t - reachAt * span) / DRAW, 0, 1) : s.algo === "cuts" ? smooth((t - 0.25) / 0.8) : 1;
    arrival.moving = arrival.spread < 1 || arrival.drawn < 1;
    return arrival;
  };
  let dragging = false;
  let dragEnd = -Infinity;
  /** Where the mouse rests over the canvas (CSS px from its corner), and whether it has moved since the last frame. */
  let hovering = false;
  let hoverX = 0;
  let hoverY = 0;
  let hoverMoved = false;
  let lastDrawn = 0;
  let tipW = 0;
  let tipH = 0;
  let tipX = NaN;
  let tipY = NaN;
  const turning = () => !reduced && !paused;
  const draw = loop(
    root,
    (_, now) => {
      if (!cloud) return;
      // Holding still through a scroll (unless the canvas was just cleared by a resize and must be drawn again).
      if (!dragging && !mustDraw && now - scrolledAt < QUIET) {
        if (draw.running) draw.running = false;
        return;
      }
      mustDraw = false;
      if (introAt < 0) introAt = now;
      const intro = reduced ? 1 : clamp((now - introAt) / 1500, 0, 1);
      const { spread, drawn, moving } = progress(now);
      const easing = Math.abs(view.wantX - view.px) + Math.abs(view.wantY - view.py) > 0.002 || view.spin !== 0;
      const hands = dragging || easing || hoverMoved;
      const active = intro < 1 || moving || hands;
      aim(now, Math.min(0.1, lastDrawn ? (now - lastDrawn) / 1000 : 0));
      lastDrawn = now;
      shared.uIntro.value = smooth(intro) * 1.02;
      shared.uSpread.value = spread;
      shared.uTime.value = reduced ? 0 : now / 1000;
      route.material.uniforms.uDraw!.value = drawn;
      bridges.material.uniforms.uDraw!.value = drawn;
      // A spark runs along a finished route every few seconds.
      const since = (now - started) / 1000 - reachAt * SPAN.path - DRAW;
      route.material.uniforms.uPulse!.value = reduced || since < 0 ? -1 : ((since % 3.2) / 3.2) * 1.5 - 0.2;
      syncVP();
      // The node under the mouse changes when the mouse moves, or when the cloud turns under it.
      if (hovering && (hoverMoved || turning() || easing)) {
        const h = nearest(hoverX, hoverY, 18);
        if (h !== hover) {
          hover = h;
          marks();
          tipFor(h);
          tipW = tip.offsetWidth;
          tipH = tip.offsetHeight;
        }
      }
      hoverMoved = false;
      renderer.render(scene, camera);
      pin();
      if (hover >= 0) {
        const p = project(hover);
        const x = Math.round(Math.min(p[0]! + 14, W - tipW - 8));
        const y = Math.round(Math.max(8, p[1]! - tipH - 10));
        if (x !== tipX || y !== tipY) (tipX = x), (tipY = y), (tip.style.translate = `${x}px ${y}px`);
      }
      const keep = turning() || active;
      draw.every = hands ? 0 : active ? PACE.arriving : wide() ? PACE.drifting : PACE.driftingSmall;
      if (draw.running !== keep) draw.running = keep;
    },
    !reduced,
  );
  /** Asks for frames: the loop runs until the picture has arrived (at once, with reduced motion). */
  const wake = () => {
    if (reduced) return draw.poke();
    draw.every = 0;
    draw.running = true;
  };

  // What the pins say, written once for each answer rather than every frame.
  let labelled: Solved | undefined;
  const label = { a: -1, aHtml: "", aKind: "", b: -1, bHtml: "", bKind: "" };
  function relabel(s: Solved | undefined) {
    labelled = s;
    label.a = label.b = -1;
    if (s?.algo === "path" && s.route.length > 1) {
      [label.a, label.aHtml, label.aKind] = [s.ends[0], `from <b>${s.ends[0]}</b>`, "from"];
      [label.b, label.bHtml, label.bKind] = [s.ends[1], `<b>${s.route.length - 1}</b> hops to <b>${s.ends[1]}</b>`, "to"];
    } else if ((s?.algo === "pagerank" || s?.algo === "betweenness") && s.top >= 0) {
      label.a = s.top;
      label.aHtml = s.algo === "pagerank" ? `rank <b>#1</b> · node ${s.top}` : `node ${s.top} · on <b>${(s.best * 100).toFixed(1)}%</b> of routes`;
      label.aKind = s.algo;
    }
  }
  /** Puts a pin on node i, or takes it away (i < 0, or the node is out of the open part of the view). */
  function put(p: Pin, i: number, html: string, kind: string) {
    let ok = i >= 0 && shared.uIntro.value >= 1;
    let x = 0;
    let y = 0;
    if (ok) {
      const q = project(i);
      x = Math.round(q[0]!);
      y = Math.round(q[1]!);
      const left = wide() ? 0.47 * W : 0.04 * W;
      ok = x > left && x < W - 40 && y > 0.08 * H && y < (wide() ? 0.74 : 0.9) * H && q[2]! < view.dist + cloud.radius * 0.6;
    }
    if (p.on !== ok) (p.on = ok), (p.el.hidden = !ok);
    if (!ok) return;
    if (p.html !== html) {
      p.html = html;
      p.el.innerHTML = html;
      p.el.className = `pin ${kind}`;
      p.side = 0;
      p.w = p.el.offsetWidth;
    }
    // Near the right edge, the label hangs to the left of its node; where it fits neither side (a long label on a
    // phone), it sits above.
    const side = x + 24 + p.w <= W ? 0 : x - 24 - p.w >= 0 ? 1 : 2;
    if (p.side !== side) {
      p.side = side;
      p.el.classList.toggle("flip", side === 1);
      p.el.classList.toggle("mid", side === 2);
    }
    if (p.x !== x || p.y !== y) (p.x = x), (p.y = y), (p.el.style.translate = `${x}px ${y}px`);
  }
  /** Labels over the scene: a route's two ends, or the node a ranking puts first. */
  function pin() {
    const s = solved;
    if (s !== labelled) relabel(s);
    const { spread, drawn } = progress(performance.now());
    const on = s !== undefined && s.algo === algo && (s.algo === "path" ? drawn > 0 : spread > 0.2);
    put(pinA, on ? label.a : -1, label.aHtml, label.aKind);
    put(pinB, on ? label.b : -1, label.bHtml, label.bKind);
  }

  /* ---------- Size ---------- */
  const resize = () => {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h) return;
    const was = isWide;
    isWide = innerWidth >= 1000;
    // Soft light needs few pixels: a phone's third device pixel buys nothing here.
    const r = Math.min(devicePixelRatio || 1, wide() ? 1.75 : 1.5);
    if (Math.abs(w - W) < 2 && Math.abs(h - H) < 2 && r === ratio && was === isWide) return;
    W = w;
    H = h;
    ratio = r;
    renderer.setPixelRatio(r);
    renderer.setSize(w, h, false);
    shared.uPx.value = r * clamp(Math.sqrt(H / 860), 0.72, 1.1);
    shared.uRes.value = [(w * r) / 2, (h * r) / 2];
    route.material.uniforms.uWidth!.value = 5.5 * r;
    bridges.material.uniforms.uWidth!.value = 4.5 * r;
    place();
    measureCopy();
    mustDraw = true;
    draw.poke();
  };
  /* ---------- The words over the scene ---------- */
  // On a desktop the scene fills the hero behind its words. Each line of the headline and the lede is measured, so the
  // shaders fade the light under it (see LIGHT) and picking skips what is faded there; the cloud keeps its size.
  const FEATHER = 56;
  const words = [$(root, "#hero-title"), $(root, ".lede")];
  /** The lines' boxes, CSS px from the canvas's top-left (x0, y0, x1, y1), as many as `lines`. */
  const lineBox = new Float32Array(COPY_RECTS * 4);
  let lines = 0;
  function measureCopy() {
    const gl = shared.uCopy.value;
    gl.fill(-1e6);
    lines = 0;
    shared.uLines.value = 0;
    shared.uFeather.value = FEATHER * ratio;
    if (!wide()) return;
    const box = canvas.getBoundingClientRect();
    const range = document.createRange();
    const found: [number, number, number, number][] = [];
    for (const el of words) {
      range.selectNodeContents(el);
      for (const r of range.getClientRects()) {
        if (r.width < 1 || r.height < 1) continue;
        const x0 = r.left - box.left;
        const y0 = r.top - box.top;
        const x1 = r.right - box.left;
        const y1 = r.bottom - box.top;
        // Pieces of one line (a span, an em, a text node) are joined into the line's box.
        const same = found.find((f) => Math.min(f[3], y1) - Math.max(f[1], y0) > 0.5 * Math.min(f[3] - f[1], y1 - y0));
        if (same) (same[0] = Math.min(same[0], x0)), (same[1] = Math.min(same[1], y0)), (same[2] = Math.max(same[2], x1)), (same[3] = Math.max(same[3], y1));
        else found.push([x0, y0, x1, y1]);
      }
    }
    for (const [x0, y0, x1, y1] of found.slice(0, COPY_RECTS)) {
      lineBox.set([x0 - 8, y0 - 4, x1 + 8, y1 + 4], lines * 4);
      // In device pixels from the bottom-left, as gl_FragCoord counts.
      gl.set([(x0 - 8) * ratio, (H - y1 - 4) * ratio, (x1 + 8) * ratio, (H - y0 + 4) * ratio], lines * 4);
      lines++;
    }
    shared.uLines.value = lines;
    draw.poke();
  }
  /** Whether a point on the canvas (CSS px) is where the light fades under the words. */
  function underWords(x: number, y: number) {
    for (let i = 0; i < lines; i++) {
      const k = i * 4;
      if (x > lineBox[k]! - FEATHER / 2 && x < lineBox[k + 2]! + FEATHER / 2 && y > lineBox[k + 1]! - FEATHER / 2 && y < lineBox[k + 3]! + FEATHER / 2) return true;
    }
    return false;
  }
  // A web font arriving reflows the words without resizing the canvas.
  void document.fonts?.ready.then(measureCopy);
  document.fonts?.addEventListener("loadingdone", measureCopy);
  new ResizeObserver(resize).observe(canvas);
  addEventListener("resize", resize, { passive: true });
  canvas.addEventListener("webglcontextrestored", () => {
    mustDraw = true;
    draw.poke();
  });

  /* ---------- Pointer ---------- */
  // Hover shows a node; a click or tap picks it; a sideways drag turns the cloud (a vertical swipe still scrolls).
  let downAt: { x: number; y: number; t: number; id: number } | null = null;
  let lastX = 0;
  let lastT = 0;
  canvas.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    downAt = { x: e.clientX, y: e.clientY, t: performance.now(), id: e.pointerId };
    lastX = e.clientX;
    lastT = performance.now();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (e.pointerType === "mouse") {
      hovering = !dragging;
      hoverX = e.offsetX;
      hoverY = e.offsetY;
      hoverMoved = true;
      draw.poke();
    }
    if (!downAt || downAt.id !== e.pointerId) return;
    if (!dragging && Math.abs(e.clientX - downAt.x) > 6) {
      dragging = true;
      canvas.setPointerCapture(e.pointerId);
      canvas.classList.add("turning");
      hide();
    }
    if (!dragging) return;
    const now = performance.now();
    const dx = e.clientX - lastX;
    view.az -= dx * 0.0055;
    view.spin = (-dx * 0.0055) / Math.max(0.008, (now - lastT) / 1000);
    if (e.pointerType === "mouse") view.el = clamp(view.el + e.movementY * 0.004, -0.2, 0.95);
    lastX = e.clientX;
    lastT = now;
    if (reduced) view.spin = 0;
    wake();
  });
  const release = (e: PointerEvent) => {
    if (!downAt || downAt.id !== e.pointerId) return;
    const tap = !dragging && performance.now() - downAt.t < 700;
    if (dragging) {
      dragging = false;
      dragEnd = performance.now();
      canvas.classList.remove("turning");
      if (performance.now() - lastT > 80) view.spin = 0;
    }
    downAt = null;
    if (tap && e.type === "pointerup") {
      const box = canvas.getBoundingClientRect();
      const best = nearest(e.clientX - box.left, e.clientY - box.top, e.pointerType === "mouse" ? 18 : 28);
      if (best >= 0) choose(best);
    }
    wake();
  };
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  const hide = () => {
    hovering = false;
    if (hover >= 0) (hover = -1), marks();
    tip.hidden = true;
  };
  canvas.addEventListener("pointerleave", () => {
    hide();
    draw.poke();
  });
  // The cloud leans a little toward the mouse anywhere over the hero.
  root.addEventListener(
    "pointermove",
    (e) => {
      if (e.pointerType !== "mouse" || reduced) return;
      view.wantX = (e.clientX / innerWidth) * 2 - 1;
      view.wantY = (e.clientY / innerHeight) * 2 - 1;
      draw.poke();
    },
    { passive: true },
  );
  function tipFor(i: number) {
    if (i < 0) return void (tip.hidden = true);
    const s = solved;
    let extra = `<span>Click to route ${picked === undefined ? "from" : "to"} here</span>`;
    if ((s?.algo === "pagerank" || s?.algo === "betweenness") && s.weight[i]! > 0)
      extra = `<span>${s.algo === "pagerank" ? "rank" : "betweenness"}, relative to the top: ${(s.weight[i]! * 100).toFixed(1)}%</span>`;
    else if (s?.algo === "louvain") {
      const g = s.groups.findIndex((c) => c.includes(i));
      if (g >= 0) extra = `<span>in a community of ${fmt(s.groups[g]!.length)} nodes</span>`;
    } else if (s?.algo === "cuts" && s.cutNodes.includes(i)) extra = "<span>a cut vertex: removing it splits the network</span>";
    else if (s?.algo === "path" && algo === "path" && picked === undefined) {
      const o = s.order.find((x) => x.node === i);
      if (o) extra = `<span>${o.d.toFixed(3)} from node ${s.ends[0]}</span>${extra}`;
    }
    tip.innerHTML = `<b>node ${i}</b><span>${cloud.adj[i]!.length} neighbours</span>${extra}`;
    tip.hidden = false;
  }

  /* ---------- Console ---------- */
  const liveOut = $(root, ".console-out");
  const engage = () => liveOut.setAttribute("aria-live", "polite");
  function choose(best: number) {
    touched = true;
    engage();
    if (algo !== "path" || picked === undefined) {
      picked = best;
      if (algo !== "path") algoSeg.set("path");
      algo = "path";
      ends = [best, ends[1]];
      out.what.textContent = `From node ${best}. Now pick where to go.`;
      marks();
      pin();
      draw.poke();
      return;
    }
    ends = [picked, best];
    picked = undefined;
    marks();
    void run();
  }
  const algoSeg = seg(root, "algo", (v) => {
    engage();
    algo = v as Algo;
    picked = undefined;
    void run();
  });
  const rebuild = () => {
    build();
    // The camera has refitted to the new cloud; the ends are picked from where it now looks.
    aim(performance.now(), 0);
    ends = pickEnds();
    void run();
  };
  range(
    root,
    "nodes",
    (v) => fmt(v),
    () => undefined,
    (v) => {
      engage();
      size = v;
      rebuild();
    },
  ).set(size);
  $(root, "[data-new]").addEventListener("click", () => {
    engage();
    seed += 1;
    rebuild();
  });
  const pause = $(root, "[data-pause]");
  const setPaused = (p: boolean) => {
    paused = p;
    pause.setAttribute("aria-pressed", String(p));
    pause.setAttribute("aria-label", "Pause the animation");
    wake();
  };
  setPaused(paused);
  pause.addEventListener("click", () => setPaused(!paused));

  // A new route every few seconds, until someone picks their own, as on the flat hero: never in the middle of a scroll,
  // and not at all while the hero is off the screen. Scrolling is listened for only while the hero is near. (A little
  // less often than the flat hero's 5.2 s: each route here has the cloud turning under it for a while once it's drawn.)
  // Through a scroll the cloud also holds still, so the page's own frames come first; this wakes it once the scroll
  // has been quiet for QUIET ms.
  let settling = 0;
  const settle = () => {
    const still = performance.now() - scrolledAt;
    settling = still < QUIET ? window.setTimeout(settle, QUIET - still) : 0;
    if (!settling) wake();
  };
  const scrolling = () => {
    scrolledAt = performance.now();
    settling ||= window.setTimeout(settle, QUIET);
  };
  let listening = true;
  let leftAt = NaN;
  addEventListener("scroll", scrolling, { passive: true });
  new IntersectionObserver(
    ([entry]) => {
      if (entry!.isIntersecting === listening) return;
      listening = entry!.isIntersecting;
      if (listening) {
        addEventListener("scroll", scrolling, { passive: true });
        if (entry!.boundingClientRect.top !== leftAt) scrolledAt = performance.now();
      } else {
        removeEventListener("scroll", scrolling);
        leftAt = entry!.boundingClientRect.top;
      }
    },
    { rootMargin: "100% 0px" },
  ).observe(root);
  let deferred = 0;
  const autoRoute = () => {
    deferred = 0;
    if (paused || touched || busy || algo !== "path" || document.hidden) return;
    const box = root.getBoundingClientRect();
    if (box.bottom < 0 || box.top > innerHeight) return;
    const still = listening ? performance.now() - scrolledAt : 0;
    if (still < QUIET) return void (deferred = window.setTimeout(autoRoute, QUIET - still));
    ends = pickEnds();
    void run();
  };
  setInterval(() => deferred || autoRoute(), 6000);

  // The network goes up at once, unlit; the engine's first answer lights it.
  resize();
  build();
  aim(performance.now(), 0);
  ends = pickEnds();
  root.dataset.live = "";
  draw.poke();
  out.what.textContent = "Loading FrankenNetworkX…";
  try {
    fnx = await engine();
    out.receipt.textContent = `fnx-web-wasm · fnx ${fnx.version.fnx} · built from ${fnx.version.commit}`;
    await run();
  } catch (error) {
    out.what.textContent = `The engine didn't load (${error instanceof Error ? error.message : error}). Reloading the page usually fixes it.`;
  }
  return true;
}
