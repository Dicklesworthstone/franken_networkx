/**
 * The way a call goes through NetworkX's dispatcher, read from the dispatcher's own DEBUG log. Each line it logs moves
 * the call to the place in the dispatch figure's map where that line is written; the build draws the map and the
 * figure (dispatch.ts) walks the route a hop at a time. Pure, so the tests can hold the route to the recorded logs.
 */

/** The places on the map. */
export type Place = "call" | "dispatch" | "fork" | "convert" | "cache" | "rust" | "nx" | "result";
/** What a log line says happened. */
export type Kind = "asks" | "yes" | "converts" | "cached" | "rust" | "no" | "nx" | "silent";
/** The map's roads, each named from the end it is drawn from to the end it is drawn to. */
export const ROADS = [
  "call-dispatch",
  "dispatch-fork",
  "fork-convert",
  "convert-cache",
  "fork-cache",
  "cache-rust",
  "rust-result",
  "fork-nx",
  "nx-result",
  "dispatch-nx",
  "rust-nx",
] as const;
export type Road = (typeof ROADS)[number];
export type Hop = [from: Place, to: Place];
export interface Step {
  kind: Kind;
  line: string;
  /** The hops that bring the call to where this line was logged. */
  hops: Hop[];
}
export interface Route {
  steps: Step[];
  /** From the last line back to you. */
  back: Hop[];
}

/** The road between two places, and whether a hop from `a` to `b` runs along it as drawn. */
export function road(a: Place, b: Place): { road: Road; forward: boolean } | undefined {
  const there = `${a}-${b}`;
  const back = `${b}-${a}`;
  if ((ROADS as readonly string[]).includes(there)) return { road: there as Road, forward: true };
  if ((ROADS as readonly string[]).includes(back)) return { road: back as Road, forward: false };
  return undefined;
}

export function route(log: readonly string[]): Route {
  let at = "call" as Place;
  const go =(...to: Place[]) =>
    to.map((p): Hop => {
      if (!road(at, p)) throw Error(`The dispatch map has no road from ${at} to ${p}`);
      const hop: Hop = [at, p];
      at = p;
      return hop;
    });
  const steps: Step[] = [];
  for (const line of log) {
    const step = (kind: Kind, ...to: Place[]) => steps.push({ kind, line, hops: go(...to) });
    if (line.startsWith("Call to '")) step("asks", "dispatch");
    else if (/^Backend '[^']+' does not implement '/.test(line)) step("no", "fork");
    else if (line.startsWith("Trying next backend: 'networkx'")) step("nx", "nx");
    // The dispatcher converts a call's graphs only once it has picked franken_networkx for the call.
    else if (line.startsWith("Converting input graphs from 'networkx' backend to 'franken_networkx'")) step("yes", "fork");
    else if (line.startsWith("Caching converted graph")) step("converts", "convert", "cache");
    else if (line.startsWith("Using cached converted graph")) step("cached", "cache");
    else if (line.startsWith("Using backend 'franken_networkx'")) step("rust", "rust");
    else throw Error(`A dispatcher line the dispatch figure doesn't know: ${line}`);
  }
  // Nothing logged: NetworkX ran the call itself without asking a backend.
  if (!log.length) steps.push({ kind: "silent", line: "", hops: go("dispatch") });
  // Whoever took the call you made answers you. When NetworkX took it, a step it handed to Rust comes back to it.
  const networkxTookIt = !log.length || steps[1]?.kind === "no";
  const back = networkxTookIt ? (at === "nx" ? go("result") : go("nx", "result")) : go("result");
  return { steps, back };
}

/**
 * A line cut to what it says at its step, in its own words; `…` marks what was left out. The call's name is on the
 * step that asks for it, so the steps after it leave it out. The figure keeps every line whole as well.
 */
export function excerpt(kind: Kind, line: string) {
  const cut = (re: RegExp, join: (m: RegExpMatchArray) => string) => {
    const m = line.match(re);
    return m ? join(m) : line;
  };
  switch (kind) {
    case "asks":
      return cut(/^Call to ('[^']+') .* following order: (\[.*\])$/, (m) => `Call to ${m[1]} … ${m[2]}`);
    case "no":
      return cut(/^Backend '[^']+' (does not implement '[^']+')$/, (m) => `… ${m[1]}`);
    case "yes":
      return cut(/^(Converting input graphs) /, (m) => `${m[1]} …`);
    case "converts":
      return cut(/^(Caching converted graph) /, (m) => `${m[1]} …`);
    case "cached":
      return cut(/^(Using cached converted graph) /, (m) => `${m[1]} …`);
    case "rust":
      return cut(/^(Using backend 'franken_networkx') /, (m) => `${m[1]} …`);
    default:
      return line;
  }
}
