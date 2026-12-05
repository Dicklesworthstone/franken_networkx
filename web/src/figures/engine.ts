/**
 * FrankenNetworkX's own Rust crates, compiled to WebAssembly by `bun run wasm` (see web/wasm/src/lib.rs).
 *
 * The module targets wasm32-wasip1 because every graph mutation stamps a decision record with the wall clock, and
 * std's clock needs a host. The host here is the few WASI calls below: the clock, random bytes for std's hash
 * seeds, an empty environment, and stderr captured so that a Rust panic arrives with its message.
 *
 * The same module runs in the browser and in Bun, where the build checks its answers against NetworkX's.
 */

export interface Witness {
  n: number;
  m: number;
  term: string;
  observed: number;
  policy: string;
  seed: number | null;
  hash: string;
  bound: number | null;
  admitted: number | null;
  within: boolean | null;
}
export interface Answer<R> {
  result: R;
  witnesses: Witness[];
  build_us: number;
  algo_us: number;
  n: number;
  m: number;
  /** Wall time of the whole call in the page, JSON both ways included. */
  ms: number;
}
export interface GraphIn {
  nodes?: string[];
  edges: ([string, string] | [string, string, number])[];
}

const ENOSYS = 52;
const SUCCESS = 0;

class Exit extends Error {}

interface Exports {
  memory: WebAssembly.Memory;
  _initialize?: () => void;
  fnx_in: (len: number) => number;
  fnx_call: () => number;
  fnx_out_ptr: () => number;
  fnx_out_len: () => number;
}

function host(memory: () => WebAssembly.Memory, stderr: string[]) {
  const view = () => new DataView(memory().buffer);
  const decoder = new TextDecoder();
  return {
    clock_time_get(id: number, _precision: bigint, out: number) {
      // 0 realtime, 1 monotonic. Nanoseconds, as a u64.
      const ns = id === 0 ? BigInt(Date.now()) * 1_000_000n : BigInt(Math.round(performance.now() * 1e6));
      view().setBigUint64(out, ns, true);
      return SUCCESS;
    },
    random_get(ptr: number, len: number) {
      const bytes = new Uint8Array(memory().buffer, ptr, len);
      for (let i = 0; i < len; i += 65536) crypto.getRandomValues(bytes.subarray(i, Math.min(len, i + 65536)));
      return SUCCESS;
    },
    environ_sizes_get(count: number, size: number) {
      view().setUint32(count, 0, true);
      view().setUint32(size, 0, true);
      return SUCCESS;
    },
    environ_get() {
      return SUCCESS;
    },
    fd_write(fd: number, iovs: number, iovsLen: number, written: number) {
      const v = view();
      let total = 0;
      for (let i = 0; i < iovsLen; i++) {
        const ptr = v.getUint32(iovs + i * 8, true);
        const len = v.getUint32(iovs + i * 8 + 4, true);
        if (fd === 2 || fd === 1) stderr.push(decoder.decode(new Uint8Array(memory().buffer, ptr, len)));
        total += len;
      }
      v.setUint32(written, total, true);
      return SUCCESS;
    },
    proc_exit(code: number) {
      throw new Exit(`exited with ${code}`);
    },
    sched_yield() {
      return SUCCESS;
    },
  };
}

export class Engine {
  private exports!: Exports;
  private stderr: string[] = [];
  private broken = false;
  readonly encoder = new TextEncoder();
  readonly decoder = new TextDecoder();
  /** What the module says it is: its crate versions and the commit it was built from. */
  version: { engine: string; fnx: string; commit: string; crates: string[] } = { engine: "", fnx: "", commit: "", crates: [] };

  private constructor(private readonly module: WebAssembly.Module) {}

  static async load(source: string | ArrayBuffer | Uint8Array): Promise<Engine> {
    const module =
      typeof source === "string"
        ? await WebAssembly.compileStreaming(fetch(source)).catch(async () => WebAssembly.compile(await (await fetch(source)).arrayBuffer()))
        : await WebAssembly.compile(source as BufferSource);
    const engine = new Engine(module);
    await engine.start();
    engine.version = engine.call("version");
    return engine;
  }

  private async start() {
    this.stderr = [];
    let memory: WebAssembly.Memory | undefined;
    const wasi = host(() => memory!, this.stderr) as Record<string, (...a: never[]) => number>;
    const imports: Record<string, Record<string, WebAssembly.ImportValue>> = { wasi_snapshot_preview1: {} };
    for (const imp of WebAssembly.Module.imports(this.module)) {
      if (imp.kind !== "function") continue;
      imports[imp.module] ??= {};
      imports[imp.module]![imp.name] = wasi[imp.name] ?? (() => ENOSYS);
    }
    const instance = await WebAssembly.instantiate(this.module, imports);
    this.exports = instance.exports as unknown as Exports;
    memory = this.exports.memory;
    this.exports._initialize?.();
    this.broken = false;
  }

  /** One request to the Rust side. Throws with the crate's message when it refuses. */
  call<T = unknown>(op: string, request: Record<string, unknown> = {}): T {
    if (this.broken) throw Error("The engine is restarting after an error. Try again in a moment, or reload the page.");
    const bytes = this.encoder.encode(JSON.stringify({ op, ...request }));
    const e = this.exports;
    let status: number;
    // Only this call's output, so a panic message isn't prefixed by something an earlier call printed.
    this.stderr.length = 0;
    try {
      const ptr = e.fnx_in(bytes.length);
      new Uint8Array(e.memory.buffer, ptr, bytes.length).set(bytes);
      status = e.fnx_call();
    } catch (error) {
      // A Rust panic aborts the instance. Start a fresh one for the next call, and report what Rust printed.
      const said = this.stderr.join("").trim();
      this.broken = true;
      void this.start().catch(() => undefined);
      throw Error(said ? `The Rust code stopped: ${said.split("\n").slice(0, 3).join(" ")}` : String(error));
    }
    const out = new Uint8Array(e.memory.buffer, e.fnx_out_ptr(), e.fnx_out_len()).slice();
    const answer = JSON.parse(this.decoder.decode(out));
    if (status !== 0) throw Error(answer.error ?? "The engine refused the request.");
    return answer as T;
  }

  /** Runs one algorithm on a graph built from `graph`, nodes first and then edges, in the order given. */
  run<R>(algo: string, graph: GraphIn, args: Record<string, unknown> = {}): Answer<R> {
    const t = performance.now();
    const answer = this.call<Omit<Answer<R>, "ms">>("run", { algo, graph, args });
    return { ...answer, ms: performance.now() - t };
  }
}

let shared: Promise<Engine> | undefined;
/** The page's one engine, loaded on first use from the address the build wrote into a meta tag. */
export function engine(): Promise<Engine> {
  shared ??= (async () => {
    const url = document.querySelector<HTMLMetaElement>('meta[name="fnx-engine"]')?.content;
    if (!url) throw Error("This page has no engine address.");
    return Engine.load(url);
  })();
  shared.catch(() => (shared = undefined));
  return shared;
}
