# franken-networkx.com

The project's website: a home page that shows what FrankenNetworkX does, with figures that run its Rust crates in the browser, and a guide at `/guide/` that splits the repository README into pages you can read and search.

Every number on the home page comes from the README, a file in `artifacts/`, or a recording made with the released packages, and each figure says which. The live figures run FrankenNetworkX's own crates (`fnx-classes`, `fnx-algorithms`, `fnx-cgse`, `fnx-generators`, `fnx-readwrite`) compiled to WebAssembly.

## Build and preview

Run these in `web/` with Bun installed.

```sh
bun install --frozen-lockfile
bun run wasm      # only when the crates or web/wasm change; writes wasm/pkg/engine.wasm
bun run build     # pages to out/, the Pagefind index, then the checks
bun run dev       # build, then serve through the Worker with wrangler
```

`bun run build` stops if anything the page claims fails:

- every internal link and `#fragment` resolves, and no page uses an id twice;
- the engine agrees with NetworkX 3.6.1 on all 16 rows of the parity battery, on all 400 recorded tie-break orders, on the seeded graphs the witness figure says match NetworkX's, on every question the Lab asks of its four real networks, and on every race workload;
- on Euler's city (Kaliningrad's streets), the engine gives NetworkX's answers to the figure's fixed routes (settle order, distances and paths), its bridges and articulation points in NetworkX's order, its Louvain communities, and the weighted betweenness of every junction, summed slice by slice as the page sums it, to one part in 10¹²;
- search covers every guide page;
- every page's link preview exists at the declared size, with alt text and a fingerprint.

`bun run test` type-checks the sources and runs `src/figures.test.ts`, `src/city.test.ts` and `src/site.test.ts`, which check what the figures assume (`city.test.ts`: that the map file decodes to the graph NetworkX was given, and the city figure's routing, cuts, colouring and sliced betweenness): the decision rule's thresholds, the contrast ports in the tie-break figure, the hero network's determinism, the routes the dispatch figure reads from NetworkX's recorded log, the contract figure's match matrix, and the engine's answers. `bun run stills`, after a build, renders a link-preview card for every page (`src/cards.ts`) in Chrome: 1200 × 630 for Open Graph and 1200 × 600 for X, into `media/share/`, with what each card was drawn from in `media/share/cards.json`. The build points each page at its own card, fingerprinted, and checks that every page's preview exists, is a JPEG of the size its tags declare, and has alt text; it warns when a card is missing or older than its page. `bun run stills g-` re-renders only the cards whose names start with `g-`.

[PERF.md](PERF.md) covers how the site's smoothness is measured (`bun run perf`, the A/B method, `bun run visual check`), the budgets, the results of the performance loop, and the costs that remain.

## The engine

`wasm/` is a small crate with its own workspace that depends on the library crates by path and exposes one JSON-in, JSON-out call. It targets `wasm32-wasip1` because every graph mutation stamps a decision record with the wall clock, and `SystemTime::now()` panics on `wasm32-unknown-unknown`; the page supplies the few WASI calls std needs (`src/figures/engine.ts`). No library crate is patched for the web. `bun run wasm` builds it through RCH when RCH is installed, shrinks it with `wasm-opt -Oz`, and refuses a module that imports anything the page doesn't supply. If RCH sends the build to a worker without the `wasm32-wasip1` target, it fails with `can't find crate for core`; the worker needs `rustup target add wasm32-wasip1` for the pinned nightly, or the build has to run when RCH falls back to this machine. The engine records the commit it was built from, with `-dirty` if the crates or the bridge had uncommitted changes. The built `wasm/pkg/engine.wasm` is committed so that a deploy doesn't need a Rust toolchain.

The build runs the engine too. `src/chapters.ts` loads `wasm/pkg/engine.wasm` and makes the same first calls the battery, tie-break, witness and parse figures make in the browser, then writes those first answers into the page, laid out but not painted, under the placeholder each figure shows until its own answer arrives. Each figure therefore has its final height from the first paint, and nothing below it moves when it starts. A stale `engine.wasm` gives stale held text, so rebuild the engine before the page when the crates change.

## The race

The Lab's race (`src/figures/race.ts`) loads NetworkX into the page on the first click: `src/client/nx-worker.ts` is a module worker that imports Pyodide 314.0.8 (CPython 3.14) from jsDelivr and installs the NetworkX 3.6.1 wheel Pyodide ships, without its optional NumPy and Matplotlib, about 7 MB in all. Both libraries draw the same seeded Watts–Strogatz graph; the page compares SHA-256 hashes of the two edge lists, runs the algorithm in both, and compares every value of the two answers before it shows a ratio. Each time is the algorithm alone, measured inside its own runtime. The rest of the site makes no third-party requests.

## Recorded data

The files in `src/data/` come from scripts in `tools/`, run with `networkx==3.6.1` and `franken-networkx==0.4.1` installed:

| File | Script | Holds |
| --- | --- | --- |
| `reference.json` | `tools/reference.py` | NetworkX's answers for the karate club battery, 400 shuffled tie-break orders, and edge hashes of seeded graphs |
| `contract.json` | `tools/contract.py` | What both libraries print for the same snippets |
| `dispatch.json` | `tools/dispatch.py` | NetworkX's own dispatcher log for a handful of calls |
| `networks.json`, `race.json` | `tools/networks.py` | The four graphs NetworkX ships, a layout for each and NetworkX's answers to the Lab's questions; NetworkX's edges and result fingerprints for each race workload |
| `city.bin`, `city.json`, `city-networkx.json` | `tools/city.py` | Euler's city: Kaliningrad's streets, water and bridges from OpenStreetMap (© OpenStreetMap contributors, ODbL), packed for the page; the page's labels and fixed routes; NetworkX's answers about the street graph exactly as the page decodes it |

`tools/city.py --raw DIR` reads the Overpass API extracts in `DIR` (`--fetch DIR` downloads them first, with the queries in the script and the project's User-Agent). The build serves `city.bin` from `/assets/` under a content hash; the figure fetches it only when its section comes near.

Facts quoted from the README (benchmark ratios, test counts, the policy registry) live in `src/data.ts`, each with the date and workload it was measured on.

## Layout

| Path | Holds |
| --- | --- |
| `src/home.ts`, `src/chapters.ts` | The home page, rendered to HTML at build time |
| `src/jobart.ts`, `src/dispatchmap.ts` | The job cards' pictures and the dispatch figure's map, drawn at build time |
| `src/guide.ts` | The README split into guide pages, the library and search pages |
| `src/cards.ts`, `src/stills.ts` | The link-preview cards and the script that renders them |
| `src/figures/` | One module per live figure, plus the engine loader and the parity battery |
| `src/client/home.ts` | Loads a figure when it nears the screen |
| `src/client/nx-worker.ts` | NetworkX on Pyodide, for the race |
| `src/client/city-worker.ts` | The engine off the main thread, for Euler's city: routes, betweenness in slices, bridges, Louvain |
| `static/` | Stylesheets, the script every page shares, and the icon |
| `worker.js`, `wrangler.jsonc` | The Cloudflare Worker that serves `out/` |

## Publish

`bun run deploy` rebuilds the site and publishes it to the Worker in `wrangler.jsonc`, which serves franken-networkx.com and redirects www to it.
