# Rune 0.2 — The Race, Embed, Judge

**Date:** 2026-12-31 · **Status:** design approved in conversation, awaiting spec review

Rune already chooses an algorithm and checks the choice against the literal
plan. This release makes that visible (The Race), makes Rune something other
code depends on (Embed), and lets it judge any implementation of an intent
(Judge). One sentence ties them together, and it is the launch post:

> Write the intent once. Rune picks the algorithm, proves it, and judges any
> implementation against it — from inside your Python.

## Hard constraints

- **No grammar change.** No keyword, no new step form, no change to what an
  existing program means. `docs/language/grammar/current.md` stays as is and
  every `.rn` under `docs/language/examples/` keeps parsing.
- **Honest numbers only.** Every time shown is measured by Python's
  `time.perf_counter` inside the run. The page animates; it never invents.
  Where a win is modest (Top-K, BFS vs Dijkstra) the page says so.
- **Not "the AI language"** (DECISIONS.md). Judge is framed as judging any
  implementation — yours, a classmate's, a model's — not as an AI feature.
- **TDD** for every Python module: failing test first.
- The core stays zero-dependency, standard library only.

## One idea underneath all three

The literal plan — the program run exactly as written, before any rewrite —
is an oracle that is obviously correct and usually slow. Rune already uses it
to check its own optimizer (`verify.py`). This release points the same oracle
at three things:

| Feature | Compares | Against the literal plan |
|---|---|---|
| The Race | Rune's chosen plan | timed, side by side, answers compared |
| Embed `prove=True` | Rune's chosen plan, on your data | raises if they differ |
| Judge `rune.check` | your function | on hundreds of generated inputs |

## Why Embed looks the way it does (the SQL comparison)

Rune is often described as "SQL for algorithms". It shares SQL's core idea —
declare what you want, an engine picks the plan — and differs where it matters:

| | SQL | Rune |
|---|---|---|
| Good at | filtering, joining, aggregating tables | top-k, shortest path, best subarray — what SQL does badly |
| Data lives | in a database server | in your program's lists and dicts; no server |
| Plan chosen from | statistics and estimates | program shape (compile time) + the real data (run time) |
| Escape hatches | open: any predicate, UDFs | closed on purpose: no predicates, so it can reason |
| Trust | the planner is trusted; wrong-result bugs exist | any plan can be checked against the literal plan |
| Stability | a standard, bent by every vendor | one frozen grammar |

The closest relative in practice is **regex, specifically RE2**: a tiny closed
language embedded as a string in any host, compiled once, run many times.
RE2 drops backreferences to guarantee linear time; Rune drops predicates to
keep its choices provable. So the API takes `compile` from regex, named
binding and EXPLAIN from SQL, and adds what neither has: a result that carries
its plan and, on request, its proof.

## Part 1 — Embed: `rune/api.py`

Re-exported from `rune/__init__.py` so `import rune` is enough. `__init__`
must stay light: it may import `api` and `judge`, never the backends (the
browser loads this package and has no C++ toolchain). The C++ backend is
imported lazily inside the `backend="cpp"` path.

### Surface

```python
import rune

prog = rune.compile(source)          # parse + compile-time rewrites, once
prog.source                          # the text given
prog.inputs                          # ('nums',) or () — names the program reads
prog.decisions                       # compile-time Decisions
prog.explain()                       # plan before data (str)

r = prog(nums=data)                  # or prog(data)
r.value                              # plain Python
r.plan                               # tuple[Decision, ...] — what actually ran
r.proof                              # Proof | None

prog(nums=data, prove=True)          # also run the literal plan; raise on mismatch
prog(nums=data, backend="cpp")       # same plan, compiled C++ (optional extra)
rune.run(source, nums=data)          # one-liner; compiled programs are cached
```

### Rules

- **`compile(source)`** raises `rune.RuneSyntaxError` (subclass of
  `ValueError`) carrying the parser's existing line/expected-form message.
- **`inputs`** is the source name of the first step, when it has one
  (`GROUP nums …`, `MAXIMIZE … nums`, `EXPLORE graph …`). Programs that start
  with `ORDER`, `TAKE` or `COUNT` name no input: `inputs == ()`.
- **Calling** takes exactly one dataset: one positional argument, or one
  keyword equal to the input name. Anything else is a `TypeError` with a
  message that names the fix:
  - nothing given → `program reads 'nums'; call it as prog(nums=...)`
  - wrong keyword → `program reads 'nums', not 'num'`
  - both positional and keyword, or two keywords → `pass the data once`
  - keyword on a program with no named input → `this program names no input; pass the data positionally`
- **`value`** is plain Python: `CountedBucket` → `(key, count)`,
  `GroupedBucket` → `(key, [items])`, lists converted element-wise, dicts and
  numbers as they are. No Rune classes leak out.
- **`Decision`** (frozen dataclass): `rule`, `before`, `after`, `reason`,
  `when` ∈ {`"compile"`, `"run"`}. Compile-time decisions come from
  `optimize()`. Run-time decisions come from executing `Explore` through
  `explore_with_explanation`, so `r.plan` names BFS / Dijkstra / Bellman-Ford
  and why.
- **`explain()`** lists the compile-time decisions, and for an `EXPLORE` step
  says the strategy is decided at run time from the edge weights (BFS when
  all weights are 1, Dijkstra when non-negative, Bellman-Ford when any is
  negative). With no rewrite it says the program runs as written.
- **`prove`**: `None` (default) reads the `RUNE_PROVE` environment variable at
  call time (`"1"` → on). `True`/`False` override it. When on, the literal
  plan also runs; both are timed; plain values are compared. Equal → `r.proof
  = Proof(chosen_ms, literal_ms)`, whose `str` reads "chosen plan equal to the
  literal plan on this data (0.7 ms vs 1,214 ms)". Different →
  `rune.ProofError` (subclass of `AssertionError`) showing both values. Off by
  default because a proof costs the slow plan; README and `explain()` say so.
- **`backend`**: `"python"` (default) or `"cpp"`. `cpp` uses the existing
  `CppBackend`; if the plan shape is unsupported, or `ziglang` is missing,
  raise `rune.RuneRuntimeError` with the install hint
  (`pip install "rune-lang[backends]"`). No silent fallback.
- **Run failures** inside a step (bad data shape) become
  `rune.RuneRuntimeError` (subclass of `ValueError`) naming the step, e.g.
  `step 2 (COUNT EACH group) failed: …`. A negative cycle keeps its existing
  message.
- **`run(source, …)`** compiles through an LRU cache (128 programs), like
  `re`'s pattern cache.

### Deliberately not built

- **Host placeholders** (SQL's `$1`): in `EXPLORE graph FROM start`, `start`
  is a node name. Letting Python values replace it changes what existing
  programs mean, so it is logged as a capability candidate
  (`docs/language/primitives/candidates/host-parameter-binding.md`) with one
  source of pressure (embedding), marked `[reasoned]`, and left for the owner
  to decide.
- **Emitting drop-in C++ functions** (protobuf/sqlc-style codegen). Today's
  C++ backend writes whole programs; a header emitter is its own project.

## Part 2 — The Race: `rune/race.py`

```python
race(source, n=None, seed=42, data=None, on_lane=None) -> RaceReport
```

`RaceReport.to_dict()` is JSON-ready for the page. `on_lane(lane_dict)`, if
given, is called as each lane finishes (the browser worker uses it to stop a
stopwatch the moment Python reports). The chosen lane runs first, then the
literal lane. A parse error raises `RuneSyntaxError`.

**Timing.** Browsers round a worker's clock to about 1 ms, so a lane that
finishes in under 30 ms is run again until 30 ms have passed and its mean is
reported (capped at 100,000 runs); the page shows "mean of N runs". Memory is
measured in a separate, untimed run under `tracemalloc`, so tracing never
slows a timed run.

### What gets raced, by plan shape

| Plan contains | Kind | Data | Lanes | Caption (substance) |
|---|---|---|---|---|
| `KadaneScan` | `speed` | `n` seeded random ints in [-100, 100]; default n = 2,000 | literal O(n²) vs Kadane O(n) | The complexity class changed, so the gap grows with n. |
| `TopK` | `speed` | `n` seeded random ints, domain n/2; default n = 200,000 | literal ORDER+TAKE vs TOP_K, **that step only**, plus each lane's peak extra memory | The steps before it (e.g. GROUP+COUNT) cost the same either way and ran once ({ms} ms); only the rewritten step is raced. Leads with time if the step is ≥1.2× faster, otherwise says the time gap is small and leads with memory. |
| single `Explore` | `duel` | the user's graph (default: the page's weighted example) | the algorithm a person would reach for vs the one Rune chose (see below) | correctness, not speed |
| anything else | `none` | — | — | why there is nothing to race (e.g. "the only rewrite here, merging TAKEs, saves a pass") |

The Top-K shared prefix is everything before the rewritten `ORDER … + TAKE …`
pair; with no prefix the raw data feeds the step.

**Duel lanes.** Weighted, non-negative → "if it always used BFS" vs Rune's
Dijkstra; per-node distances, with every node where BFS is wrong listed.
Unweighted → Dijkstra vs Rune's BFS; they agree, and the caption says BFS
is the cheaper way to the same answer. Negative edges → Dijkstra vs Rune's
Bellman-Ford, mismatches listed (Dijkstra may happen to agree; the report says
whichever is true). A negative cycle reports its existing error instead of
lanes.

### Report fields

`kind`, `n`, `seed`, `lanes` (each: `role` ∈ {`baseline`, `rune`}, `name`,
`plan`, `complexity`, `ms` (mean per run), `preview` — a short string of the
value, `runs` — how many runs `ms` averages, `peak_kb` — peak extra memory of
one run, Top-K only, else null), `same` (bool), `speedup` (baseline ms / rune
ms, `speed` only), `memory_ratio` (baseline peak / rune peak, Top-K only),
`caption`, `rows`
and `mismatches` (duel only; each `node`, `baseline`, `rune` — `mismatches`
is the rows where they differ), `error` (negative cycle only).

`race_kind(source) -> "kadane" | "topk" | "duel" | "none"` names the
shape without running anything; the page uses it to offer sizes.

### Sizes on the page

Kadane offers 1K / 2K / 4K, plus 8K only if the literal lane finishes in
≤ 8 s in Pyodide on the dev laptop. Top-K offers sizes picked the same way
(target: the step-only race visibly separates without exhausting browser
memory). Both are measured during implementation and fixed in the page.

Measured 2026-12-31 in Pyodide on the dev laptop: Kadane 8K's literal lane
took 4.3 s, so Kadane offers 1K / 2K / 4K / 8K (default 4K). Top-K offers
50K / 200K / 500K (default 200K); the 500K race finishes in 1.8 s.

## Part 3 — Judge: `rune/judge.py`

The module is `judge.py`, not `check.py`: `rune/__init__.py` exports the
function as `rune.check`, which would shadow a submodule of the same name.

```python
check(fn, source, *, cases=300, seed=0, max_size=30) -> CheckReport
```

- `CheckReport` (fields: `passed`, `cases`, `shape`, `unit`, `failing_case`,
  `original_size`, `shrunk_input`, `expected`, `got`, `raised`) is truthy when every case passed, so `assert rune.check(...)`
  works in pytest. Its `repr`/`str` is the readable verdict, so a failed
  assert prints the counterexample.
- The **oracle is the literal plan**, not the optimized one, so the judge
  does not depend on the optimizer being right. Inputs are small, so the
  literal plan is cheap.
- Hand-picked edge cases run first, then seeded random cases. Same seed,
  same cases: reproducible in CI.
- An unsupported program shape raises `rune.UnsupportedShape` (subclass of
  `ValueError`) naming the three supported shapes. It never passes by default.
- If `fn` raises, that case fails as "your function raised ZeroDivisionError
  on …" and is shrunk like any other failure.
- No in-process timeout (Python cannot stop a running function). Documented:
  use `pytest-timeout`; in the browser, Stop kills the worker.

### Supported shapes

1. **Best contiguous sum** — a single `MAXIMIZE|MINIMIZE SUM OVER CONTIGUOUS`
   step. `fn(nums) -> number`. Inputs: non-empty int lists, length 1..max_size,
   values in [-50, 50]. Edge cases: one element (positive, negative, zero),
   all negative, all positive, all zeros, alternating signs. Compared with `==`.
2. **Frequency ranking** — `GROUP <src> BY value`, `COUNT EACH <noun>`,
   `ORDER BY count [ASC|DESC]`, optional `TAKE k`. `fn(nums) -> list`.
   Inputs: int lists from the domain [0, 9], length 1..max_size, with at
   least k distinct values when `TAKE k` is present. `fn` may return keys
   (LeetCode style) or `(key, count)` pairs. **Any valid tie order passes**:
   accepted iff the length matches, keys are distinct, each key's count is
   its true frequency, and the sequence of counts equals the oracle's.
3. **Shortest distances** — a single `EXPLORE <src> FROM s [TO t]` step.
   `fn(graph, s) -> dict` or `fn(graph, s, t) -> number`. Graph format is
   Rune's: `{node: [(neighbor, weight), …]}`. Inputs: directed graphs of
   1–8 nodes, always including the program's own start and target names
   (e.g. `a` in `EXPLORE graph FROM a`), the rest lettered; non-negative
   integer weights 1–9 (about a third of cases all weight 1). Unreachable:
   `None` or `math.inf` accepted for `TO`; in a dict, entries equal to
   `math.inf` are ignored. Negative weights are not generated (documented).

### Shrinking

On the first failure, shrink while the input still fails, up to 2,000
attempts: lists — drop halves, then single elements, then move values
toward 0 (`0`, then `int(x / 2)`); graphs — drop nodes other than `s`/`t`,
drop edges, set weights to 1. The report gives the case number, the
original size, the shrunk input, the oracle's answer and the function's.
Example target: the classic `best = cur = 0` Kadane fails and shrinks to
`[-1]`.

## Part 4 — The playground (`index.html` + `worker.js`)

### Worker

Pyodide moves from the page into `worker.js` (same origin, plain script, no
build step). It fetches the repo's own Python files — `RUNE_FILES` grows to
include `api.py`, `race.py`, `judge.py` — so the browser runs the exact code
the tests cover.

Messages (each request carries an `id`):

- page → worker: `boot`, `analyze {src, data}`, `race {src, n, data}`,
  `check {src, code}`
- worker → page: `ready`, `lane {lane}` (race progress), `result {payload}`,
  `error {message}`

**Stop** terminates the worker, starts a fresh one and boots it again, with
the status line saying so. The Stop button shows only while a race or judge
run is in flight.

### Page

- Keep the carved-runestone identity: Cinzel / Spectral / JetBrains Mono, the
  basalt / ember / patina / blood palette, slab panels. New panels reuse the
  slab styles.
- **Mode switch** under the hero: *Compile & race* (default) and *Judge my
  solution*.
- **Compile & race:** the existing editors and Compile (analysis unchanged).
  After a valid compile, a Race slab appears: size chips (speed kind), a
  Start button, two lanes with stopwatches (JS ticks while waiting, then the
  Python-measured number replaces it), bars drawn to linear scale against the
  slower lane (min 2 px), and the seal: "✓ same answer · 1,752× faster"
(Top-K: "✓ same answer · 2,852× less memory", adding "· N× faster" only when
the step is at least 1.2× faster). The
  duel shows a per-node table, wrong cells in blood red. `none` shows the
  caption.
- **Judge my solution:** an intent editor (prefilled
  `MAXIMIZE SUM OVER CONTIGUOUS nums`), a Python editor (prefilled with the
  `best = cur = 0` bug), Judge. Verdict: "✓ passed 300 cases" or
  "✗ fails on [-1] — you returned 0, the intent says -1 (case 4, shrunk from
  23 items)". The user's code runs only in the worker; it defines one
  function, and the page uses the last top-level `def` in the code.
- **Share link:** a "Copy link" button writes
  `#m=<mode>&p=<program>&d=<data>&c=<code>` (base64url, UTF-8). Loading a
  hash restores the state but does not auto-run. Over 8,000 characters, the
  button says the link is too long to share.
- **"Use it from Python"** block above the footer: the four-line `import
  rune` example. The install line reads
  `pip install git+https://github.com/tharun99856/rune` until the PyPI
  release exists, then `pip install rune-lang`.
- Race and judge verdicts sit in `aria-live="polite"` regions; ticking
  stopwatches are `aria-hidden`. `prefers-reduced-motion` drops bar and
  stopwatch animation and shows final numbers only.
- Works at 375 px wide: lanes stack, chips wrap, no horizontal scroll.

## Part 5 — Packaging, docs, launch

- **Version** 0.1.0 → 0.2.0 in `pyproject.toml`.
- **PyPI:** `rune-lang` is free on PyPI (checked 2026-12-31). Add
  `.github/workflows/publish.yml`: on a published GitHub release, build sdist
  + wheel and publish through PyPI trusted publishing (`id-token: write`,
  environment `pypi`). The owner does the one-time PyPI step (add a pending
  publisher for `rune-lang` → `tharun99856/rune`, workflow `publish.yml`,
  environment `pypi`) and creates the `v0.2.0` release. Claude does not touch
  the owner's PyPI account.
- **README:** new sections "Use it from Python", "Rune judges your code",
  The Race on the playground; updated test count.
- **DECISIONS.md:** three ADRs — the embed API's shape (regex compile + SQL
  binding/EXPLAIN; `prove` off by default and why); Judge's oracle is the
  literal plan; race timings come from Python, and Top-K is raced step-only.
- **Candidate page:** `host-parameter-binding.md` (see Part 1).
- **Preview card:** a new `assets/og.png` (1200×630) showing a race seal, made
  from `assets/og.html` with headless Edge so it can be regenerated. The
  existing og meta tags keep pointing at `assets/og.png`.
- **LinkedIn kit:** the post text in chat, led by product thinking (an
  evidence-frozen language, a feature set chosen by what makes people depend
  on it) over research jargon; plus screenshots of The Race and a Judge
  counterexample, saved outside the repo with the paths given in chat. The
  owner posts it. Claude does not post.

## Testing

New test files, written before the code:

- `tests/test_api.py` — compile errors carry line info; `inputs` for each
  step kind and for no-input programs; every binding error message; plain
  values (no `CountedBucket` leaks); compile- and run-time decisions in
  `plan`; `explain()` for EXPLORE mentions run-time choice; `prove=True`
  passes and fills `proof`; a forced mismatch raises `ProofError`;
  `RUNE_PROVE=1` turns proving on; `backend="cpp"` matches python (skipped
  when `ziglang` is missing); unsupported cpp shape raises; `run()` caches.
- `tests/test_race.py` — Kadane race: `same`, chosen faster than literal at
  n = 2,000, `on_lane` called twice with the chosen lane first; Top-K race is
  step-only and reports the prefix time; duel on the weighted example lists
  the nodes BFS gets wrong; unweighted duel agrees; negative-edge duel;
  negative cycle → `error`; no-rewrite and TAKE-merge-only → `none`;
  `to_dict()` is JSON-serializable.
- `tests/test_judge.py` — correct Kadane passes; `best = cur = 0` fails and
  shrinks to `[-1]`; a raising function fails with the exception named;
  top-k accepts keys and pairs and any tie order, rejects a wrong count;
  shortest-path accepts `inf`/`None` for unreachable and rejects a BFS
  solution on weighted graphs; unsupported shape raises; same seed → same
  report; `bool(report)` and `str(report)`.
- All 115 existing tests stay green; every example `.rn` still parses.
- **Browser** (built-in browser, local `python -m http.server`), at desktop
  and 375 px: Kadane race at each size; Top-K race; weighted and unweighted
  duels; rejected program; judge pass and judge counterexample; Stop during
  the largest race and during an infinite-loop judge (`while True: pass`);
  share link round trip for both modes; no console errors.

## Out of scope

New keywords or optimizer rules; the growth-curve chart; a C++ code view or
emitter; LLM features; host placeholders; any visual redesign beyond the new
panels.

## Done means

All tests pass; the browser checks above pass; README, DECISIONS and the
candidate page are written; the new og card is in place; the post draft and
screenshots are delivered. Pushing to `main` (which deploys GitHub Pages)
happens only after the owner's OK.
