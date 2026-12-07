# Performance

How franken-networkx.com is measured for smoothness, the budgets it is held to, where it stands after the performance loop of December 2026 (13 passes; the full record is `.skill-loop-progress.md` at the repository root), and what is left. Every number here comes from `src/perf.ts` driving headless Chrome on one shared machine. Read [Host caveats](#host-caveats) before comparing numbers taken in different sessions.

## What smooth means here

The harness loads a page cold, waits 3 s, then scrolls it from top to bottom with one synthetic gesture and records every frame. It runs two scenarios:

- **desktop**: 1440 × 900, DPR 1, no throttling, gesture at 3,000 px/s.
- **phone** (`mobile-4x`): 390 × 844, DPR 3, touch, CPU slowed 4×, network 85 ms / 9 Mbit/s, gesture at 2,500 px/s.

The budgets below describe smooth for this site. On desktop, a frame on every vsync. On the phone, the frame budgets are levels a 4×-slowed run reached in a quieter session during the loop: in pass 5, frame p95 was 16.8 ms and about 5% of frames were janky. FCP and TBT use web.dev's "good" thresholds (1.8 s and 200 ms). CLS uses a tenth of web.dev's 0.1, because the page is meant not to move at all. "Now" is the median of five interleaved runs of the home page at 2b1ee57f4, which still started the hero in the first frame (removed since; see [the first-frame hero start](#the-first-frame-hero-start-80c6a058d)):

| Metric (home page) | How it is measured | Desktop budget | Desktop now | Phone budget | Phone now |
| --- | --- | --- | --- | --- | --- |
| Frame interval p95 | `requestAnimationFrame` timestamps during the scroll | 16.8 ms | 16.8 ms, met | 33.4 ms | 50 ms, not met |
| Janky frames | frame intervals over 25 ms | ≤ 5 | 2, met | ≤ 10% of frames | ~206 of ~700 (29%), not met |
| Dropped frames | compositor `PipelineReporter` states in the trace | 0 | 0, met | ≤ 1% | 0.65%, met |
| Page-owned long tasks in the scroll | tasks over 50 ms once Chrome's accessibility work inside them is taken out | 0 | 0, met | 0 | 3 (50–66 ms), not met |
| Layout shift in the scroll (CLS) | `layout-shift` entries without recent input | ≤ 0.01 | 0, met | ≤ 0.01 | 0, met (0.025 in 1 of 5 runs) |
| Blank viewport, p95 | share of the screen still waiting for its entrance fade, sampled every 4th frame | ≤ 5% | 0.8–2.4%, met | ≤ 5% | 1.9–2.3%, met |
| FCP / LCP | paint timing | ≤ 300 ms | 220 ms, met | ≤ 1.8 s | 1.52 s, met |
| Load CLS | shifts before the scroll | ≤ 0.01 | 0.0013, met | ≤ 0.01 | 0, met |
| Total blocking time at load | from the trace, navigation to the start of the scroll, accessibility work taken out | ≤ 100 ms | 33 ms, met | ≤ 200 ms | 1.9 s, not met |

On the phone the page is still not smooth by these budgets. What holds it back is listed under [Remaining costs](#remaining-costs).

The guide pages (`/guide/…`) and the search page have the same budgets. Their scroll meets them on both scenarios, but their phone load TBT does not; see [Guide pages](#guide-pages).

## Running the harness

Run these in `web/` after `bun run build`. Results go to `perf-runs/<label>/`, which git ignores. Each label gets a `summary.json` with the medians, one JSON per run, the first run's Chrome trace, and a JavaScript CPU profile.

```sh
bun run perf                    # 5 runs of each scenario, home page; label is a timestamp
bun run perf 5 before-x         # same, labelled
PERF_SCENARIO=mobile-4x PERF_QUICK=1 bun run perf 3 quick     # one scenario, no CPU-profile or blank-viewport run
PERF_PAGE=/guide/performance/ PERF_SEARCH=backend,tie-break bun run perf 3 guide-perf
PERF_SCROLL=0 bun run perf 5 load-only                         # load metrics only
PERF_ABLATE=nohero bun run perf 3 ablate-nohero                # switch one suspect off (profiling only)
```

Switches (all measurement only; none changes the build):

- `PERF_SCENARIO=desktop|mobile-4x` runs one scenario.
- `PERF_QUICK=1` skips the extra CPU-profile run and the blank-viewport run.
- `PERF_PAGE=<path>` measures another page the same way, e.g. `/guide/`, `/guide/cookbook/` or `/search/`.
- `PERF_OUT=<dir>` serves another build instead of `out/`. Use it for an A/B against a copy of the previous build.
- `PERF_SEARCH=<term>,<term>` opens search after the scroll, as a reader would, and types each term at 150 ms a key. It records each interaction's input-to-paint time and how long after the last key the results arrived. The first term pays for loading Pagefind.
- `PERF_SCROLL=0` skips the scroll, for load-only comparisons.
- `PERF_ABLATE=<name>` injects a stylesheet that switches one suspect off, so rendering cost can be attributed by difference. The names are `noreveal`, `noblur`, `nofilter`, `noshadow`, `nomask`, `nohero`, `nofixed`, `cv` and `reduced` (reduced motion). These change how the page looks and are never part of a build.

What to read in a run's JSON:

- `janky`, `severe`, `frameP95`, `frameP99`: frame intervals during the scroll.
- `compositor`: presented, partial and dropped frames from the trace.
- `scrollBusyOnceMs`: main-thread time during the scroll, each task counted once. `mainBusyMs` counts most tasks twice (Chrome nests a `ThreadControllerImpl::RunTask` in a `RunTask`). It is kept only to compare with passes 1–11, so use `scrollBusyOnceMs` for anything new.
- `scrollAxMs`, `loadTrace.axMs`: Chrome's accessibility work, reported apart (see [Host caveats](#host-caveats)).
- `loadTrace.tbt` and `loadTrace.tbtNoAx`: total blocking time from the trace, with and without the accessibility work. The in-page `tbt` (from the Long Tasks API) reads lower than the trace and is kept for comparison with the baseline; prefer the trace.
- `clsLoad`, `clsScroll`, `shiftSources`: layout shifts and the elements that moved.
- `scrollForcedLayouts`, `scrollForcedStyles`: layouts and style recalculations forced by script during the scroll.

### Comparing two builds

On a shared machine, numbers from different sessions are not comparable. A change counts only when it wins an interleaved A/B against the build before it, measured in the same session:

```sh
cp -R out /some/scratch/out-before      # before you change anything
# make the change, then: bun run build
for n in 1 2 3 4 5; do
  PERF_OUT=/some/scratch/out-before PERF_SCENARIO=mobile-4x PERF_QUICK=1 bun run perf 1 ab-before-$n
  PERF_SCENARIO=mobile-4x PERF_QUICK=1 bun run perf 1 ab-after-$n
done
```

Then compare the medians across `perf-runs/ab-*/summary.json`, and swap which side runs first from round to round. Run one Chrome at a time.

### The visual gate

Performance work here must not change the look. `bun run visual check` photographs every section of the home page, settled, at desktop and phone sizes (62 shots). It compares them pixel by pixel with the golden set in `perf-runs/golden` and exits non-zero if any differ, writing a diff image for each. `bun run visual golden` re-captures the set. Use it only for a deliberate change to the look, after copying the old set to `perf-runs/golden-<sha>`. The golden set lives under the git-ignored `perf-runs/`, so it exists only on the machine that captured it.

## Baseline and final

The baseline is the loop's first profile: aebaff45e with the Lab polish, on 2026-12-04, recorded in `perf-runs/baseline/HOTSPOTS.md`. The pass-8 start (`out-p8-base`) is the oldest saved build of the current design. Pass 13 measured it and the final build (2b1ee57f4) in the same session, interleaved, five runs each. The page changed between the baseline and pass 8: content round 3 added the 3D hero, Euler's city and the job cards (3,120 → 3,676 elements, 578 → 852 KB). The baseline was also taken before Chrome's accessibility tree was switched on by the host. So the baseline column compares only loosely; the pass-8 and final columns compare directly.

Home page, medians of five runs per build (blank viewport: two runs per build, range shown). Pass 13 measured from 01:19 to 02:38 on 2026-12-07, at host load 85–215.

**Phone (`mobile-4x`)**

| Metric | Baseline | Pass-8 start | Final |
| --- | --- | --- | --- |
| Janky frames (> 25 ms) | 258 | 200 | 206 |
| Frames over 50 ms | 13 | 28 | 22 |
| Frame interval p95 / p99 | 33.4 / 66.7 ms | 50 / 83.4 ms | 50 / 66.8 ms |
| Compositor-dropped frames | 14 of 1,675 (0.8%) | 8 (0.5%) | 11 (0.65%) |
| Long tasks in the scroll | 13 (818 ms) | 22 (1,617 ms) | 16 (1,116 ms) |
| … page-owned (accessibility taken out) | not recorded | 5, longest 102 ms | 3, longest 61 ms |
| Main thread busy in the scroll, each task once | not recorded | 11.76 s | 11.41 s |
| … of which accessibility | ~0 | 1.76 s | 1.74 s |
| `mainBusyMs` (double-counted, the old metric) | 22.6 s | 23.2 s | 22.5 s |
| Scroll CLS | 0.16 | 0.29 | 0 |
| Blank viewport, mean / p95 | 12.6% / 42.2% | 0.4% / 2.2–2.5% | 0.2–0.4% / 1.9–2.3% |
| FCP / LCP | 2,204 ms | 2,132 ms | 1,524 ms |
| Load event | 1,542 ms | 2,407 ms | 1,926 ms |
| TBT at load, in-page | 1,581 ms | 2,801 ms | 2,104 ms |
| TBT at load, trace / without accessibility | not recorded | 2,927 / 2,339 ms | 2,473 / 1,906 ms |
| Load CLS | 0 | 0 | 0 |
| Hero idle: main-thread busy per 10 s at the top | not recorded | 1,242 ms | 1,277 ms |
| Scroll up from the bottom (pass 8's check): CLS, anchoring jumps | not recorded | 1.07, a −647 px jump (2 of 2 runs) | 0.011–0.012, none |
| Down, then back up: CLS down / up (6 runs) | not recorded | 0.20–0.33 / 0 | 0 in 5, 0.025 in 1 / 0 in 5, 0.468 in 1 (off screen; see the sweep) |
| Transfer / elements | 578 KB / 3,120 | 850 KB / 3,676 | 852 KB / 3,676 |

**Desktop**

| Metric | Baseline | Pass-8 start | Final |
| --- | --- | --- | --- |
| Janky frames (> 25 ms) | 2 | 3 | 2 |
| Frame interval p95 / p99 | 16.8 / 16.8 ms | 16.8 / 16.8 ms | 16.8 / 16.8 ms |
| Compositor-dropped frames | 0 of 1,088 | 0 | 0 |
| Long tasks in the scroll | 0 | 0 | 0 |
| Main thread busy in the scroll, each task once | not recorded | 1.72 s | 1.74 s |
| … of which accessibility | ~0 | 0.22 s | 0.21 s |
| `mainBusyMs` (double-counted) | 3.0 s | 3.38 s | 3.43 s |
| Scroll CLS | 0.054 | 0.0158 | 0 |
| Blank viewport, mean / p95 | 11.9% / 34.2% | 0.2% / 1.5–2.1% | 0.2–0.3% / 0.8–2.4% |
| FCP / LCP | 212 ms | 224 ms | 220 ms |
| TBT at load, trace / without accessibility | 0 (in-page) | 73 / 42 ms | 41 / 33 ms |
| Load CLS | 0.0013 | 0.0013 | 0.0013 |
| Hero idle: main-thread busy per 10 s at the top | not recorded | 273 ms | 265 ms |
| Scroll up from the bottom: CLS, anchoring jumps (2 runs) | not recorded | 0.13–0.34, a −355 px jump in one | 0, none |

From the pass-8 start to the final build, the phone gained the following: no shifts in the scroll and no anchoring jump on the way back up, about a quarter fewer long tasks in the scroll, fewer page-owned long tasks of shorter length, FCP 0.6 s sooner, and trace TBT 0.45 s lower. Janky frames, frame p95 and scroll busy time did not move beyond noise. Pass 12's starting build (`out-p12-base`) measured in the same session sits with the final build on every metric (phone janky 217, FCP 1,556 ms, trace TBT 2,472 ms). Pass 12 had seen phone janky go 210 → 239 against it, and pass 13 does not reproduce that. Pass 12's change cannot run on the home page anyway: it is inside `if (article)`, and the home page has no `.reading` element.

### The first-frame hero start (80c6a058d)

Measured against HEAD without it (`out-p12-new`, which differs only by that commit), with interleaved, traced load-only runs:

| | Phone, 10 rounds: without / with | Desktop, 8 rounds: without / with |
| --- | --- | --- |
| Hero live (`data-ready`) | 3,628 / 3,467 ms | 388 / 378 ms |
| FCP | 1,568 / 1,572 ms | 224 / 236 ms |
| Trace TBT / without accessibility | 2,479 / 1,902 → 2,418 / 1,802 ms | 46 / 44 → 50 / 47 ms |
| Long tasks at load / longest (mean) | 9 / 1,162 → 9 / 1,002 ms | 1 / 89 → 2 / 92 ms |
| Load CLS | 0 / 0 | 0.0013 / 0.0013 |

No harm was found.
- **Phone.** The hero is live about 160 ms sooner. FCP is unchanged: pooled over 17 runs per side, 1,564 → 1,548 ms. Trace TBT is unchanged or lower. The task at the first frame is the same first full layout in both builds, and the start adds no long task there.
- **Screenshots.** The first 4 s show the same sequence in both builds, on the phone and on desktop. The 3D scene fades in about 150–200 ms sooner on the phone, with no blank or flashing frame and no switch from the flat hero to the 3D one.
- **Desktop.** The hero is live at the same time. FCP pooled over 15 runs per side is 224 → 228 ms, which is noise. In 2 of 8 runs an extra 54–57 ms task appears about 0.2 s after navigation (unattributed work in the trace), and trace TBT goes 46 → 50 ms.
- **Bytes.** The start does fetch three.js and hero3d (141 KB) before the first paint.

It has one cost, on the phone scroll. The city figure's first size now arrives a little further into the scroll. In a 10-round probe, the stage's median top at that moment went from 923 to 869 px, so it was on screen in 2 of 10 runs instead of 0 of 10. On screen, the city has to draw at once (see [Remaining costs](#remaining-costs)). That puts one 54–66 ms frame into the scroll in 4 of 15 phone runs with the start, against 0 of 20 without. It still happens less often than at the pass-8 start, which drew in the scroll every time (5 of 5).

The start was removed after pass 13, at the owner's request, for that scroll cost. The hero starts from the near observer again, like every other figure, and a comment at that observer in `src/client/home.ts` explains why. The home and hero bundles are byte-identical to pass 10's measured build. The final columns above were measured with the start, so for the shipped build read the "without" column here for hero-live, FCP and TBT.

### Regression sweep

Every check above, against the pass-8 start in the same session. Nothing is worse beyond noise:

- **Phone janky** 200 → 206: ranges overlap (180–235, 196–216). Pass 12's starting build, measured alongside, reads 217.
- **Phone dropped frames** 8 → 11 of about 1,650: within the run-to-run range (2–19).
- **Desktop FCP** 224 → 220 ms in the home A/B and 224 → 236 ms in the load-only A/B: noise both ways.
- **The 0.468 up-leg shift.** One of six down-then-up phone runs of the final build reported it, and none of six at the pass-8 start. Chrome attributed it to the job cards (`ul.jcards`) at the moment `place()` un-skipped their section (`#uses`, page y 1,886–2,601). At that moment the whole section was 1,191 px above the screen. No section or figure changed size and the scroll position did not jump, so nothing visible moved. Chrome still counts it, so it would count in field CLS. Listed under remaining costs.
- **The 0.0249 `div.chapter` shift.** It shows up on the way down in about one phone scroll in six, in both builds (the pass-8 start's run 3 has the same 0.0249). It predates the later passes.
- **`/search/`.** One of nine phone runs (final build) counted CLS 0.23 when the first results arrived 984 ms after the last key instead of the usual ~390 ms: more than 500 ms after input, Chrome counts the footer moving down. Every build shares that code.
- **`/guide/performance/` search keys.** The slowest key took 120–136 ms in 2 of 3 phone runs against 48 ms at pass 12's start, but the pass-8 start has a 120 ms run too. With 150 ms between keys and a 130 ms debounce, a key can land on the frame that renders results; whether it does is timing.

### Guide pages

Medians of three interleaved runs, pass-8 start → final. The search columns type "backend", then "tie-break". "Results" is how long after the last key the results arrived.

| Page | Phone janky | Phone FCP | Phone trace TBT without accessibility | Phone long tasks / CLS in the scroll | Desktop janky / FCP | Desktop load CLS |
| --- | --- | --- | --- | --- | --- | --- |
| `/guide/` | 0 → 1 | 664 → 660 ms | 244 → 247 ms | 0 / 0 | 0 / 120 → 132 ms | 0.0134 in 3 of 3 → 2 of 3 runs |
| `/guide/cookbook/` | 1 → 1 | 668 → 644 ms | 274 → 251 ms | 0 / 0 | 0 / 116 → 116 ms | 0 |
| `/guide/canonical-graph-semantics-engine-cgse/` | 2 → 1 | 756 → 748 ms | 387 → 388 ms | 0 / 0 | 0 / 112 → 112 ms | 0 |
| `/guide/performance/` | 9 → 6 | 844 → 812 ms | 556 → 513 ms | 0 / 0 | 0 / 120 → 120 ms | 0.0055 |
| `/search/` | 0 → 0 | 492 → 480 ms | 96 → 97 ms | 0 / 0 | 0 / 84 → 96 ms | 0 |

| Search | Phone: open / slowest key / results (1st, 2nd term) | Desktop: open / slowest key / results |
| --- | --- | --- |
| from `/guide/performance/` | 168 → 160 ms / 48 → 120 ms / 364 → 266, 177 → 172 ms | 72 → 72 ms / 24 → 32 ms / 140 → 138, 139 → 140 ms |
| on `/search/` | 40 → 32 ms / 40 → 32 ms / 394 → 394, 186 → 382 ms | 48 → 40 ms / 32 → 32 ms / 270 → 272, 177 → 181 ms |

The guide pages' scroll meets the budgets on both scenarios. Phone load does not. Trace TBT without accessibility is 250–510 ms on the guide pages, against a 200 ms budget; only `/search/` (97 ms) meets it. Pass 12 traced most of that to three whole-page layouts: the forced fallback-font layout, then Inter, then the Mono and Greek swaps.

## What each pass changed

Each pass pulled one lever, proved the page looked the same (`bun run visual check`), and kept the lever only if it won an interleaved A/B against the build before it. The numbers are that pass's own A/B, from that pass's session.

| Pass | Commits | Change | Effect (its own A/B) |
| --- | --- | --- | --- |
| 1 | bf44cc634 | The chapter marker moved into `site.js`'s scroll handler. Every scroll frame reads layout before it writes styles, and `scrollHeight` is cached. | phone janky 99 → 60, p99 50 → 33 ms |
| 2 | bacfef9e1, 9b4411c51 | Sections more than 1,200 px from the screen get `content-visibility: auto`, applied once the page has settled. | phone janky 170 → 100, busy −14% |
| 3 | 94890df8c, 734b2369e | The flat (2D) hero skips frames identical to the last one and caches node positions. It is now the fallback under the 3D hero. | hero busy on phone 2.4 → 2.0 s per 15 s |
| 4 | 8bf4ef91d | Animation loops sleep once the picture is final; the hero's automatic route waits until scrolling stops. | idle busy −13–17%, no route started mid-gesture |
| 5 | 1df263acf | Scroll frames read no section or chapter boxes; positions are cached by a ResizeObserver. | phone janky 57 → 42.5, p95 33 → 17 ms |
| 6 | none | Animated drop-shadow filters ruled out: they never render on phones, and nothing cheaper looks identical on desktop. | none |
| 7 | cdcedfdf8 | On fast scrolls, an entrance starts part-way through in its first frame on screen. | blank p95 40% → 2.2% (phone), 34% → 2.4% (desktop) |
| between 7 and 8 | db09f9f6e … 8330fadc6 | Content round 3: 3D hero, Euler's city, job cards, dispatch figure, copy pass. Not a perf pass. | phone janky 39 → 72 against the build before it |
| 8 | 2b5e62307, 37fc24d5a | The build runs the engine and writes each figure's first answer into the page, laid out but unpainted, so figures don't change height when they start. | scroll CLS 0.27 → 0 (phone), 0.016 → 0 (desktop); the −647 px jump when scrolling up is gone |
| 9 | f09191c29, ea6996f9f | Off screen, the networks panel is written a part per frame, and the city's first draw and the witness's first run each get a task of their own. | page-owned scroll long tasks 1.5 → 0 per run |
| 10 | 8eeed3612, 60c27c34e | The engine preload is fetched at low priority, so Inter arrives before the first layout and the page is laid out once, not twice. | phone FCP 2.18 → 1.53 s, trace TBT 3.17 → 2.55 s |
| after 10 | 80c6a058d | Another agent restored starting the hero in the first frame, with hero3d fetched alongside. Pass 10 had rejected this as noise (−26 ms). | measured in pass 13 (above); removed again after pass 13 for its phone scroll cost |
| 11 | none | Found the per-frame repaint driver: the header mark's `fill` transition, which runs on the main thread. Putting it on its own layers changed edge pixels (up to 12 levels) with no janky gain, so it was rejected. | none |
| 12 | 2b1ee57f4 | On guide pages, the contents follower runs only while the rail is shown (wide screens). Added `PERF_PAGE`, `PERF_OUT`, `PERF_SEARCH`, `PERF_SCROLL` and the load-trace digest. | phone follower script per scroll 70–270 → 0 ms |
| 13 | none (this file) | Final re-profile, regression sweep, this document. | see the tables above |

## Host caveats

- **Shared, loaded machine.** All runs were on one Apple M5 Ultra (36 cores) that many other agents use at the same time, including for their own benchmarks. Load averages ran from 50 to over 500 during the loop, and 85–215 during pass 13. The same build's numbers move 10–30% between sessions. Phone frame p95 was 16.8 ms in pass 5's session and is 50 ms for every build today. Only same-session, interleaved comparisons are evidence. Absolute numbers on this page describe this machine on 2026-12-07, not a real phone.
- **Accessibility tree.** From pass 9 on, a program on the host used the macOS accessibility API, and Chrome built an accessibility tree for every page it rendered (`--disable-renderer-accessibility` does not stop it). On the phone that adds about 1.7 s of main-thread work per home-page scroll, about 0.74 s at load, and it puts long tasks into scroll frames. Before pass 9 the same work took 6–10 ms. The harness reports it apart (`scrollAxMs`, `loadTrace.axMs`, `loadTrace.tbtNoAx`). The baseline and passes 1–6 were measured without it, so their busy time, long-task and TBT numbers are not comparable with later ones. In the tables above, busy time, long tasks and TBT compare only between the pass-8 and final columns.
- **Double-counted busy time.** `mainBusyMs` counts nested tasks twice, and passes 1–11 reported it. Use `scrollBusyOnceMs` (and the trace TBT) for anything new.
- **The baseline table.** `perf-runs/baseline/HOTSPOTS.md` gives phone FCP 2,204 ms, TBT 1,581 ms, scroll CLS 0.16 and 13 scroll long tasks. The run files saved beside it, from the same build, give medians of 2,108 ms, 1,459 ms, 0.28 and 8. The table was written from an earlier run of the same build.
- **Synthetic conditions.** Headless Chrome 158, a synthetic scroll gesture at a constant speed, and CPU throttling on a fast desktop chip. The phone scenario shows relative cost. It does not predict a particular phone.

## Remaining costs

Known costs that no pass removed, largest first, each with the code that owns it. Each was measured on the phone scenario unless noted.

| Cost | Size | Owner | Lead |
| --- | --- | --- | --- |
| The header mark's `fill` transition runs on the main thread and forces a repaint in about 99% of phone scroll frames. It is the main reason the phone misses its frame budgets. | paint ~1.4 s and style ~1.7 s per phone scroll (pass 11) | `static/site.js`, `static/site.css` (header mark) | Animate it off the main thread with identical pixels. Compositor layers were tried in pass 11 and changed edge pixels by up to 12 levels. |
| `place()` in the shared scroll frame reads `scrollY`, which forces that frame's style work (entrance fades, header mark) to run early inside script. | ~1.6 s JS self time per phone scroll, both builds | `src/client/home.ts` | Decide `.far` and the chapter from IntersectionObservers, drive the progress bar from a CSS scroll timeline, and merge the two scroll rAFs. |
| Load is heavy on a 4× phone: the first full layout of about 3,700 elements, the hero's mount, and the engine's first solve. | first layout ~0.7–1.0 s, hero mount ~200 ms, first solve ~130 ms; trace TBT without accessibility 1.9 s | `src/home.ts`, `src/chapters.ts` (page size); `src/figures/hero3d.ts`; `src/figures/engine.ts` | Split the hero mount and the first solve across tasks. Render far chapters later. |
| The 3D hero keeps drawing while the page sits at the top. | ~1.25 s of main-thread work per 10 s on the phone (12.5%), ~0.27 s on desktop; no long tasks; unchanged since pass 8 | `src/figures/hero3d.ts` (`PACE`) | Slow or stop the drift once it has played, or draw it only while the reader is still. |
| On guide pages, `site.js` forces a layout in the fallback font so that Inter makes the first paint. | 110–140 ms of phone FCP (pass 12) | `static/site.js`, font files in `src/build.ts` | Subset Inter with identical outlines so the fallback layout can go. |
| Inter's Greek file arrives late on two guide pages and relays them out. | 81–119 ms | font loading in `src/build.ts` / `static/site.css` | Preload it on the pages that use it, or subset it into the Latin file. |
| The city map's first draw lands in a scroll frame whenever its first size arrives with the map already on screen, because then it must draw at once, or a cleared map would be painted. Anything that delays the observer's reports in the scroll can bring that back. | 0 of 20 phone scrolls in the shipped build. With the first-frame hero start (since removed), one 54–66 ms frame in 4 of 15. | `src/figures/city.ts`, the 900 px near margin in `src/client/home.ts` | Mount the city earlier (below the 1,200 px at which sections stop being skipped), so its first size always arrives off screen. |
| Un-skipping a `.far` section can make Chrome report a shift for content that is off screen. | 0.468 in 1 of 6 phone down-then-up runs (final build; 0 of 6 at the pass-8 start). Nothing visible moves, but field CLS would count it. | `src/client/home.ts` (`.far`), `static/home.css` (the job cards' horizontal scroller) | Find what Chrome compares at the un-skip. The reported element, `ul.jcards`, is a horizontal snap scroller. |
| A chapter wrapper (`div.chapter`) shifts on the way down. | 0.0249 in about 1 phone scroll in 6, in the pass-8 start and the final build alike | `src/client/home.ts`, `static/home.css` | Not yet attributed. |
| On `/search/`, results that arrive more than 500 ms after the last key move the footer, which counts as a layout shift. | 0.23 in 1 of 9 phone runs (results 984 ms after the key) | `static/site.js` (search), `static/site.css` | Hold the results area's height while a search is pending, if that can be done without changing the look. |
| The tie-break hash-map card grows 89 px when its random order matches NetworkX's (about 24% of views; pass 8). | none seen in pass 13's shift probes | `src/figures/ties.ts`, `static/home.css` | Reserving the space would change the look, so it was left as is. |
| `/guide/` desktop load CLS. | 0.0134 in 7 of 9 pass-13 runs, in all three builds measured | `src/guide.ts`, `static/site.css` | Not yet attributed. |
| The entrance IntersectionObserver. | ~412 ms per phone scroll | `src/client/home.ts` | — |
| City data decode. | 42–49 ms when the city mounts | `src/figures/city.ts` | Decode in the city worker. |
| Search palette, first open. | 68 ms building the dialog | `static/site.js` | Build it once the page is idle. |
| The hero console on desktop. | load CLS 0.0013 | `src/figures/hero.ts` | — |
| Chrome's accessibility work (host). | ~1.7 s per phone scroll, ~0.74 s at load | not the page's | Measure on a host where nothing drives the accessibility API. |
