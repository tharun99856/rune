<p align="center">
  <a href="https://tharun99856.github.io/rune/">
    <img src="https://raw.githubusercontent.com/tharun99856/rune/main/assets/og.png" alt="Rune — the compiler chooses your algorithm, and proves it" width="720">
  </a>
</p>

<p align="center">
  <a href="https://github.com/tharun99856/rune/actions/workflows/ci.yml"><img src="https://github.com/tharun99856/rune/actions/workflows/ci.yml/badge.svg" alt="tests"></a>
</p>

> I first started building Rune to learn DSA the way it should be learned —
> through the logic of the algorithm, not the boilerplate of writing it.
> It grew from there.

**▶ Try it in your browser: https://tharun99856.github.io/rune/** — benchmark
the literal plan against the optimized plan, or verify your own implementation
against a Rune spec. The real optimizer, running in CPython on WebAssembly
(Pyodide), no install.

**You describe the algorithm. The compiler chooses the implementation — and
proves it correct.**

Rune is a small language whose keywords are *intents* (group, order, take,
explore, maximize), not implementation details. You never pick a heap vs. a
sort, or BFS vs. Dijkstra. You state what you want; the optimizer recognizes
the shape of the problem and selects the algorithm, then verifies its choice
against the naive baseline.

```rune
GROUP nums BY value
COUNT EACH group
ORDER BY count DESC
TAKE 10
```

## Run it locally

```
git clone https://github.com/tharun99856/rune.git
cd rune
pip install -e .
```

The core language has zero dependencies beyond the standard library. The
compiled backends (native C++ via zig, LLVM-JIT via Numba) are optional:
`pip install -e ".[backends]"`.

Save a program and some JSON data, then run one against the other:

```
# topk.rn
GROUP nums BY value
COUNT EACH group
ORDER BY count DESC
TAKE 2

# data.json
[1, 1, 1, 2, 2, 3, 4, 4, 4, 4]
```

```
$ rune run topk.rn --data data.json
4: 4
1: 3

$ rune run topk.rn --data data.json --explain
Rewrote: ORDER BY count DESC + TAKE 2  ->  TOP_K(count, 2)
4: 4
1: 3
```

Graphs are JSON objects (`{"a": [["b", 1]], ...}`); `EXPLORE` picks BFS,
Dijkstra, or Bellman-Ford from the data it finds. What each step consumes and
produces is specified in `docs/language/DATA_MODEL.md`.

## Use it from Python

Rune embeds the way regex does: a small language in a string, compiled once,
run many times. Inputs bind by name, like SQL parameters, and every result
carries the plan that produced it.

```python
import rune

top = rune.compile("""
GROUP nums BY value
COUNT EACH group
ORDER BY count DESC
TAKE 2
""")
top.inputs          # ('nums',)
print(top.explain())
# compile time: ORDER BY count DESC + TAKE 2  ->  TOP_K(count, 2)
#   why: ORDER immediately followed by TAKE recognized as top-k selection; ...

r = top(nums=[1, 1, 1, 2, 2, 3, 4, 4, 4, 4])
r.value             # [(4, 4), (1, 3)]  -- plain Python
r.plan              # each decision: what was chosen, when, and why

top(nums=data, prove=True)     # also runs the literal plan; raises rune.ProofError if they differ
rune.run("MAXIMIZE SUM OVER CONTIGUOUS nums", nums=prices).value   # one-liner, cached
```

Proof is off by default, because a proof runs the slow literal plan you were
avoiding. Turn it on per call with `prove=True`, or for a whole test run with
`RUNE_PROVE=1`. With the optional backends installed, `backend="cpp"` runs the
same plan as compiled C++.

Install it from PyPI: `pip install rune-lang`. For the compiled backends,
`pip install "rune-lang[backends]"`.

## Verify any implementation

Write the specification once, in Rune. `rune.check` runs any implementation of
it (yours, a classmate's, a model's) on hundreds of generated inputs, compares
each output with the literal plan's, and shrinks the first failure to a minimal
counterexample:

```python
def max_subarray(nums):
    best = cur = 0                   # the classic bug
    for x in nums:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best

print(rune.check(max_subarray, "MAXIMIZE SUM OVER CONTIGUOUS nums"))
# ✗ counterexample [-1]: expected -1, got 0 (case 2)
```

`assert rune.check(...)` works in pytest. Three shapes are supported: best
contiguous sum, frequency ranking (top-k; any valid tie order passes), and
shortest distances. Anything else raises `rune.UnsupportedShape`, never a
silent pass. The playground's **Verify** tab does this in your browser.

## The one thing that makes Rune Rune

It makes three *structurally different kinds* of optimization decision across
three unrelated algorithm families — and that's the whole point. Not one
clever rewrite; a repeatable principle.

```
python -m rune.cli proofs
```

```
1. TOP_K   -- decision made at COMPILE TIME, from the syntax pattern
   intent:   GROUP...COUNT...ORDER BY count DESC / TAKE 3
   decision: TOP_K(count, 3) -- a heap of size k, not a full sort
   verified: True

2. BFS vs Dijkstra -- decision made at RUNTIME, from the actual data
   intent:   EXPLORE graph FROM a   (same source both times)
   unweighted data -> BFS   weighted data -> Dijkstra
   verified: True

3. Kadane  -- decision made from the OBJECTIVE's structure
   intent:   MAXIMIZE SUM OVER CONTIGUOUS nums
   decision: KADANE(maximize) -- O(n) single pass, not O(n^2)
   verified: True
```

Every line is produced by the real optimizer and self-checked against the
naive baseline before printing — a `MISMATCH` shows instead of a
plausible-looking wrong number if anything ever disagrees. At scale the
Kadane rewrite is ~1090x (O(n²)→O(n)); `python -m rune.cli complexity` shows
real measured time and space. All three plans also compile to **native C++**
(`rune/backends/cpp_backend.py`, via a pip-installed `zig` toolchain — no
system compiler needed), each verified equal to the interpreter.

## AI proposes, Rune proves

This is where the closed-and-provable design pays off. An LLM can emit a Rune
program — confidently, and sometimes wrong. Rune is the deterministic source
of truth that certifies it or rejects it with a precise reason, no model
involved (`python -m rune.cli verify`):

```
[VERIFIED] a correct proposal
   proposed: MAXIMIZE SUM OVER CONTIGUOUS nums
   result:   6
   chose:    KADANE(maximize) -- O(n) single pass

[REJECTED] a hallucinated proposal (keyword that doesn't exist)
   rejected at [parse]: does not parse: line 1: unrecognized step 'FILTER'
   -- every step starts with one of COUNT, EXPLORE, GROUP, MAXIMIZE,
   MINIMIZE, ORDER, TAKE

[REJECTED] a plausible proposal with a WRONG claimed answer
   rejected at [expected]: produced 6, expected 99
```

An LLM wrapper *generates* code and hopes. Rune *proves* it — catches
hallucinated syntax and wrong claimed outputs deterministically. The AI is
just a proposer; the compiler is the judge. (The English→Rune LLM front-end is
a thin layer you add with your own API key; the verification engine here needs
neither.)

## What Rune deliberately is NOT

Rune is **closed and provable, not general.** It expresses a specific slice of
algorithmic work extremely well; it does **not** try to solve every DSA
problem. Optimization over a *predicate-defined* space (much of classic DP —
Coin Change, Edit Distance, "subsets summing to X") is a documented, permanent
ceiling: expressing it needs arbitrary predicates, which would destroy the
exact property that lets the optimizer reason at all. That trade — narrow but
provable, over broad but redundant — is the founding decision
(`docs/language/decisions/DECISIONS.md`). A language that does everything
already exists; a language that proves your algorithm choice does not.

## Status

Six concepts, frozen and evidence-driven (`GROUP`, `COUNT`, `ORDER`, `TAKE`,
`EXPLORE`, `MAXIMIZE`/`MINIMIZE`) — each earned by testing against 100 real
problems, not decreed. Three optimizer proofs, and **all three now compile to
native C++** — the optimized plan is generated as C++, compiled with a real
clang toolchain (`zig`, no system compiler needed), run, and verified equal to
the reference interpreter. Backends sit behind a common interface (Python
interpreter, LLVM-JIT via Numba, native C++). Measured ~5x native over
interpreted on Kadane at 5M elements, same answer. 173 tests, including ones
that compile and run real C++ on every run. See `docs/language/V0.1_FREEZE.md`
for how the vocabulary was frozen and what got promoted since.

## Documentation

- `docs/language/grammar/current.md` — exactly what the parser accepts today.
- `docs/language/philosophy/style-laws.md` — the design laws, each derived
  from testing against real examples, not decreed up front.
- `docs/language/atlas/algorithm-atlas.md` — problems tested against the
  frozen grammar, and what each one reveals (or doesn't) about what's missing.
- `docs/language/primitives/` — why each existing concept/keyword exists;
  `docs/language/primitives/candidates/` — open capability questions, named
  after the capability, never a presumed keyword spelling.
- `docs/language/decisions/DECISIONS.md` — why things are the way they are.

## Running the tests

```
python -m pytest
```
