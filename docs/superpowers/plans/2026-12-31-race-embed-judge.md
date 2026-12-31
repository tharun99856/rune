# Rune 0.2 — The Race, Embed, Judge — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Rune visible (a live race between the literal plan and Rune's plan), embeddable (`import rune`), and a judge of any implementation (`rune.check`), with a playground that shows all three.

**Architecture:** Three focused Python modules on top of the existing parser/optimizer/runner: `rune/api.py` (compile, bind, run, prove), `rune/race.py` (timed lanes and duels), `rune/judge.py` (generated inputs, oracle = literal plan, shrinking). The playground moves Pyodide into `worker.js` so long runs don't freeze the page and Stop can kill them; the page only displays what Python measured.

**Tech Stack:** Python 3.10+ standard library only; pytest; Pyodide 0.26.4 in a classic Web Worker; plain HTML/CSS/JS (no build step); GitHub Actions; headless Edge for the preview card.

**Spec:** `docs/superpowers/specs/2026-12-31-race-embed-judge-design.md`

## Global Constraints

- No grammar change: no keyword, no new step form, no change to what an existing program means. Every `.rn` under `docs/language/examples/` keeps parsing (`tests/test_examples.py`).
- Honest numbers only: every time shown is measured by `time.perf_counter` in Python. The page animates; it never invents a number.
- Not "the AI language" (DECISIONS.md): Judge is framed as judging any implementation — yours, a classmate's, a model's.
- TDD: failing test first, minimal code, green, commit.
- Core stays zero-dependency (standard library only). `rune/__init__.py` must never import a backend.
- Keep the carved-runestone identity: Cinzel / Spectral / JetBrains Mono; basalt `#16120d`, ember `#d1592f`, patina `#9aa76c`, blood `#c1442f`.
- Commits go to local `main`. Never push without the owner's explicit OK in the conversation. The owner also pushes from another machine: `git fetch` and check `git status -sb` before committing.
- Commit messages end with: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
- Run everything from `C:\Users\tharu\rune` (Git Bash: `cd /c/Users/tharu/rune`).

## File map

| File | Status | Responsibility |
|---|---|---|
| `rune/api.py` | create | `compile`, `Program`, `Result`, `Decision`, `Proof`, errors, `to_plain`, `describe_step`, `describe_plan`, `run` |
| `rune/race.py` | create | `race`, `race_kind`, `RaceReport`, `Lane`, `Row`, `DEFAULT_GRAPH` |
| `rune/judge.py` | create | `check`, `CheckReport`, `UnsupportedShape`, the three input shapes, shrinking |
| `rune/__init__.py` | modify (empty today) | public surface + `__version__` |
| `tests/test_api.py`, `tests/test_race.py`, `tests/test_judge.py` | create | tests, written first |
| `worker.js` | create | Pyodide boot + Python bridge + message protocol |
| `index.html` | rewrite | modes, race panel, judge panel, share links, Python block |
| `pyproject.toml` | modify | version 0.2.0, setuptools floor |
| `.github/workflows/publish.yml` | create | PyPI trusted publishing on release |
| `README.md` | modify | Use it from Python, Rune judges your code, playground line, test count, absolute hero URL |
| `docs/language/decisions/DECISIONS.md` | modify | three ADRs |
| `docs/language/primitives/candidates/host-parameter-binding.md` | create | logged, not built |
| `assets/og.html`, `assets/og.png` | create / replace | the preview card and its source |

---

### Task 1: Embed API (`rune/api.py`)

**Files:**
- Create: `rune/api.py`
- Modify: `rune/__init__.py` (currently empty)
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `rune.parser.parse_program(str) -> TransformationGraph` (raises `ValueError` with "line N: …"); `rune.optimizer.optimize(steps) -> (steps, [RewriteExplanation(rule, before, after, reason)])`; `rune.runner.run_step(step, current)`, `explore_with_explanation(step, graph) -> (result, StrategyExplanation(rule, strategy, reason))`, `_select_shortest_path_strategy(graph) -> (fn, StrategyExplanation)`, `CountedBucket(key, count)`, `GroupedBucket(key, items)`; `rune.backends.cpp_backend.CppBackend` (`supports(steps)`, `run(steps, data)`).
- Produces (later tasks rely on these exact names):
  - `rune.api.compile(source: str) -> Program` (cached; raises `RuneSyntaxError`)
  - `Program.source: str`, `Program.steps: tuple` (literal), `Program.plan_steps: tuple` (optimized), `Program.decisions: tuple[Decision, ...]` (compile-time), `Program.inputs: tuple[str, ...]`, `Program.explain() -> str`, `Program.__call__(*args, prove=None, backend="python", **bindings) -> Result`
  - `Result(value, plan: tuple[Decision, ...], proof: Proof | None)`
  - `Decision(rule, before, after, reason, when)` with `when` in `{"compile", "run"}`
  - `Proof(chosen_ms: float, literal_ms: float)`
  - `RuneSyntaxError(ValueError)`, `RuneRuntimeError(ValueError)`, `ProofError(AssertionError)`
  - `to_plain(value)`, `describe_step(step) -> str`, `describe_plan(steps) -> str` (joined with `" → "`)
  - `rune.api.run(source, *args, prove=None, backend="python", **bindings) -> Result`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_api.py`:

```python
import importlib.util

import pytest

import rune
import rune.api
from rune.optimizer import KadaneScan

TOPK = "GROUP nums BY value\nCOUNT EACH group\nORDER BY count DESC\nTAKE 2"
KADANE = "MAXIMIZE SUM OVER CONTIGUOUS nums"
EXPLORE = "EXPLORE graph FROM a"
WEIGHTED = {"a": [("b", 5), ("c", 1)], "b": [("d", 1)], "c": [("b", 1), ("d", 10)], "d": []}


def test_compile_error_is_a_rune_syntax_error_with_the_line():
    with pytest.raises(rune.RuneSyntaxError) as info:
        rune.compile("GROUP nums BY value\nFILTER nums WHERE x")
    assert "line 2" in str(info.value)
    assert isinstance(info.value, ValueError)


@pytest.mark.parametrize(
    "source, expected",
    [
        (TOPK, ("nums",)),
        (KADANE, ("nums",)),
        (EXPLORE, ("graph",)),
        ("ORDER BY value DESC\nTAKE 3", ()),
    ],
)
def test_inputs_name_what_the_program_reads(source, expected):
    assert rune.compile(source).inputs == expected


def test_value_is_plain_python():
    r = rune.compile(TOPK)(nums=[1, 1, 1, 2, 2, 3])
    assert r.value == [(1, 3), (2, 2)]
    assert all(type(item) is tuple for item in r.value)


def test_positional_data_works_too():
    assert rune.compile(KADANE)([-2, 1, -3, 4, -1, 2, 1, -5, 4]).value == 6


def test_program_without_a_named_input_runs_positionally():
    assert rune.compile("ORDER BY value DESC\nTAKE 2")([3, 9, 1]).value == [9, 3]


def test_missing_data_names_the_input():
    with pytest.raises(TypeError, match=r"program reads 'nums'; call it as prog\(nums=\.\.\.\)"):
        rune.compile(KADANE)()


def test_wrong_keyword_names_the_right_one():
    with pytest.raises(TypeError, match="program reads 'nums', not 'num'"):
        rune.compile(KADANE)(num=[1])


def test_data_passed_twice_is_refused():
    with pytest.raises(TypeError, match="pass the data once"):
        rune.compile(KADANE)([1], nums=[1])


def test_keyword_on_a_program_with_no_named_input_is_refused():
    with pytest.raises(TypeError, match="names no input"):
        rune.compile("ORDER BY value DESC\nTAKE 2")(nums=[1])


def test_plan_carries_compile_time_decisions():
    r = rune.compile(KADANE)([1, -2, 3])
    assert [d.when for d in r.plan] == ["compile"]
    assert "KADANE" in r.plan[0].after
    assert rune.compile(KADANE).decisions == r.plan


def test_plan_carries_the_run_time_strategy_for_explore():
    r = rune.compile(EXPLORE)(graph=WEIGHTED)
    assert r.value == {"a": 0, "c": 1, "b": 2, "d": 3}
    (decision,) = r.plan
    assert decision.when == "run"
    assert decision.after == "Dijkstra"


def test_explain_before_any_data():
    assert "TOP_K(count, 2)" in rune.compile(TOPK).explain()
    text = rune.compile(EXPLORE).explain()
    assert "run time" in text and "Bellman-Ford" in text
    assert "runs as written" in rune.compile("GROUP nums BY value").explain()


def test_prove_true_fills_the_proof():
    r = rune.compile(KADANE)(nums=[-2, 1, -3, 4, -1, 2, 1, -5, 4], prove=True)
    assert r.value == 6
    assert r.proof is not None and r.proof.literal_ms >= 0
    assert "equal to the literal plan" in str(r.proof)


def test_proof_is_off_by_default(monkeypatch):
    monkeypatch.delenv("RUNE_PROVE", raising=False)
    assert rune.compile(KADANE)([1, 2]).proof is None


def test_rune_prove_env_turns_proving_on(monkeypatch):
    monkeypatch.setenv("RUNE_PROVE", "1")
    assert rune.compile(KADANE)([1, 2]).proof is not None


def test_a_disagreeing_plan_raises_proof_error(monkeypatch):
    real = rune.api.run_step

    def broken(step, current):
        if isinstance(step, KadaneScan):
            return 999
        return real(step, current)

    monkeypatch.setattr(rune.api, "run_step", broken)
    with pytest.raises(rune.ProofError, match="999"):
        rune.compile(KADANE)([1, 2], prove=True)


def test_bad_data_becomes_a_runtime_error_naming_the_step():
    with pytest.raises(rune.RuneRuntimeError, match=r"step 1 \(KADANE\(maximize\)\)"):
        rune.compile(KADANE)(["x", 1])


def test_negative_cycle_keeps_its_message():
    cycle = {"a": [("b", 1)], "b": [("a", -3)]}
    with pytest.raises(rune.RuneRuntimeError, match="negative cycle"):
        rune.compile(EXPLORE)(graph=cycle)


def test_unknown_backend_is_refused():
    with pytest.raises(ValueError, match="unknown backend"):
        rune.compile(KADANE)([1], backend="gpu")


def test_cpp_refuses_an_unsupported_plan_shape():
    with pytest.raises(rune.RuneRuntimeError, match="cpp backend doesn't support"):
        rune.compile("ORDER BY value DESC\nTAKE 2")([3, 1], backend="cpp")


@pytest.mark.skipif(importlib.util.find_spec("ziglang") is None, reason="needs ziglang")
def test_cpp_backend_matches_python():
    data = [-2, 1, -3, 4, -1, 2, 1, -5, 4]
    assert rune.compile(KADANE)(data, backend="cpp").value == rune.compile(KADANE)(data).value


def test_run_is_a_cached_one_liner():
    assert rune.run(KADANE, nums=[2, -1, 3]).value == 4
    assert rune.compile(KADANE) is rune.compile(KADANE)


def test_describe_plan_writes_rune():
    prog = rune.compile(TOPK)
    assert rune.api.describe_plan(prog.plan_steps) == (
        "GROUP nums BY value → COUNT EACH group → TOP_K(count, 2)"
    )
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_api.py -q`
Expected: collection error / FAIL with `AttributeError: module 'rune' has no attribute 'compile'` (or `ModuleNotFoundError: rune.api`).

- [ ] **Step 3: Write `rune/api.py`**

```python
"""Embed Rune in Python: compile once, bind the input by name, and get back a
result that carries its plan -- and, on request, its proof.

The shape is borrowed on purpose: `compile` and the pattern cache from regex,
named inputs and EXPLAIN from SQL. The proof is Rune's own: neither regex nor
SQL checks its plan against the literal one. See DECISIONS.md, "The embed API
borrows from regex and SQL; proof is opt-in".
"""

import functools
import importlib.util
import os
import time
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from rune.model import Count, Explore, Group, Objective, Order, Take
from rune.optimizer import KadaneScan, TopK, optimize
from rune.parser import parse_program
from rune.runner import (
    CountedBucket,
    GroupedBucket,
    _select_shortest_path_strategy,
    explore_with_explanation,
    run_step,
)


class RuneSyntaxError(ValueError):
    """The source is not a valid Rune program."""


class RuneRuntimeError(ValueError):
    """A valid program failed on the data it was given."""


class ProofError(AssertionError):
    """The chosen plan and the literal plan disagreed on this data."""


@dataclass(frozen=True)
class Decision:
    rule: str
    before: str
    after: str
    reason: str
    when: str  # "compile" | "run"


@dataclass(frozen=True)
class Proof:
    chosen_ms: float
    literal_ms: float

    def __str__(self):
        return (
            "chosen plan equal to the literal plan on this data "
            f"({self.chosen_ms:,.1f} ms vs {self.literal_ms:,.1f} ms)"
        )


@dataclass(frozen=True)
class Result:
    value: Any
    plan: Tuple[Decision, ...]
    proof: Optional[Proof] = None


def to_plain(value):
    """Rune's internal buckets as plain Python, recursively through lists."""
    if isinstance(value, CountedBucket):
        return (value.key, value.count)
    if isinstance(value, GroupedBucket):
        return (value.key, list(value.items))
    if isinstance(value, list):
        return [to_plain(v) for v in value]
    return value


def describe_step(step) -> str:
    """One step, written the way Rune writes it (rewritten nodes included)."""
    if isinstance(step, Group):
        return f"GROUP {step.source} BY {step.key}"
    if isinstance(step, Count):
        return f"COUNT EACH {step.noun}"
    if isinstance(step, Order):
        return f"ORDER BY {step.key} {'DESC' if step.descending else 'ASC'}"
    if isinstance(step, Take):
        return f"TAKE {step.count}"
    if isinstance(step, Explore):
        tail = f" TO {step.target}" if step.target is not None else ""
        return f"EXPLORE {step.source} FROM {step.start}{tail}"
    if isinstance(step, Objective):
        return f"{step.direction.upper()} SUM OVER CONTIGUOUS {step.source}"
    if isinstance(step, TopK):
        return f"TOP_K({step.key}, {step.count})"
    if isinstance(step, KadaneScan):
        return f"KADANE({step.direction})"
    return repr(step)


def describe_plan(steps) -> str:
    return " → ".join(describe_step(s) for s in steps)


def _input_names(steps):
    if steps and isinstance(steps[0], (Group, Objective, Explore)):
        return (steps[0].source,)
    return ()


def _explore_decision(step, explanation):
    return Decision(
        explanation.rule, describe_step(step), explanation.strategy, explanation.reason, "run"
    )


def _execute(steps, data):
    """Run steps one by one; returns (raw value, run-time decisions)."""
    current = data
    decisions = []
    for index, step in enumerate(steps, start=1):
        try:
            if isinstance(step, Explore):
                current, explanation = explore_with_explanation(step, current)
                decisions.append(_explore_decision(step, explanation))
            else:
                current = run_step(step, current)
        except Exception as e:
            if "negative cycle" in str(e):
                raise RuneRuntimeError(str(e)) from e
            raise RuneRuntimeError(f"step {index} ({describe_step(step)}) failed: {e}") from e
    return current, decisions


class Program:
    """A compiled Rune program. Call it with the data to run it."""

    def __init__(self, source: str):
        try:
            graph = parse_program(source)
        except ValueError as e:
            raise RuneSyntaxError(str(e)) from None
        self.source = source
        self.steps = tuple(graph.steps)
        plan, explanations = optimize(list(graph.steps))
        self.plan_steps = tuple(plan)
        self.decisions = tuple(
            Decision(e.rule, e.before, e.after, e.reason, "compile") for e in explanations
        )
        self.inputs = _input_names(self.steps)

    def __repr__(self):
        return f"rune.compile({self.source!r})"

    def explain(self) -> str:
        lines = []
        for d in self.decisions:
            lines.append(f"compile time: {d.before}  ->  {d.after}")
            lines.append(f"  why: {d.reason}")
        for step in self.plan_steps:
            if isinstance(step, Explore):
                lines.append(
                    f"run time: {describe_step(step)} -- strategy decided from the edge weights:"
                )
                lines.append(
                    "  BFS when every weight is 1, Dijkstra when weights are non-negative, "
                    "Bellman-Ford when any weight is negative."
                )
        if not lines:
            lines.append("No rewrite: the program runs as written.")
        lines.append(
            "Proof is off by default (it also runs the slow literal plan); "
            "pass prove=True or set RUNE_PROVE=1."
        )
        return "\n".join(lines)

    def __call__(self, *args, prove=None, backend="python", **bindings):
        data = self._bind(args, bindings)
        if prove is None:
            prove = os.environ.get("RUNE_PROVE") == "1"
        t0 = time.perf_counter()
        if backend == "python":
            raw, run_decisions = _execute(self.plan_steps, data)
        elif backend == "cpp":
            raw, run_decisions = self._run_cpp(data)
        else:
            raise ValueError(f"unknown backend {backend!r}; use 'python' or 'cpp'")
        chosen_ms = (time.perf_counter() - t0) * 1000
        value = to_plain(raw)
        proof = None
        if prove:
            t0 = time.perf_counter()
            literal_raw, _ = _execute(self.steps, data)
            literal_ms = (time.perf_counter() - t0) * 1000
            literal = to_plain(literal_raw)
            if literal != value:
                raise ProofError(
                    f"chosen plan gave {value!r} but the literal plan gave {literal!r}"
                )
            proof = Proof(chosen_ms=chosen_ms, literal_ms=literal_ms)
        return Result(value=value, plan=self.decisions + tuple(run_decisions), proof=proof)

    def _bind(self, args, bindings):
        given = len(args) + len(bindings)
        if given == 0:
            if self.inputs:
                name = self.inputs[0]
                raise TypeError(f"program reads {name!r}; call it as prog({name}=...)")
            raise TypeError("pass the data to run the program on")
        if given > 1:
            raise TypeError("pass the data once")
        if args:
            return args[0]
        ((name, data),) = bindings.items()
        if not self.inputs:
            raise TypeError("this program names no input; pass the data positionally")
        if name != self.inputs[0]:
            raise TypeError(f"program reads {self.inputs[0]!r}, not {name!r}")
        return data

    def _run_cpp(self, data):
        # Imported here, never at module level: the browser loads this module
        # and has no C++ toolchain.
        from rune.backends.cpp_backend import CppBackend

        steps = list(self.plan_steps)
        backend = CppBackend()
        if not backend.supports(steps):
            raise RuneRuntimeError(
                f"the cpp backend doesn't support this plan shape ({describe_plan(steps)}); "
                "use backend='python'"
            )
        if importlib.util.find_spec("ziglang") is None:
            raise RuneRuntimeError(
                'the cpp backend needs a C++ toolchain: pip install "rune-lang[backends]"'
            )
        try:
            raw = backend.run(steps, data)
        except Exception as e:
            raise RuneRuntimeError(f"cpp backend failed: {e}") from e
        decisions = []
        for step in steps:
            if isinstance(step, Explore):
                _algorithm, explanation = _select_shortest_path_strategy(data)
                decisions.append(_explore_decision(step, explanation))
        return raw, decisions


@functools.lru_cache(maxsize=128)
def compile(source: str) -> Program:
    """Compile a Rune program once; reuse it like a compiled regex."""
    return Program(source)


def run(source, *args, prove=None, backend="python", **bindings) -> Result:
    """One-liner: compile (cached) and run."""
    return compile(source)(*args, prove=prove, backend=backend, **bindings)
```

- [ ] **Step 4: Write `rune/__init__.py`**

```python
"""Rune: describe the algorithm; the compiler chooses the implementation, and
proves it. `import rune` gives the embedding API; see README, "Use it from
Python"."""

from rune.api import (
    Decision,
    Program,
    Proof,
    ProofError,
    Result,
    RuneRuntimeError,
    RuneSyntaxError,
    compile,
    run,
)

__version__ = "0.2.0"
```

- [ ] **Step 5: Run the new tests, then the whole suite**

Run: `python -m pytest tests/test_api.py -q`
Expected: all pass (the cpp test passes when `ziglang` is installed, otherwise skips).

Run: `python -m pytest -q`
Expected: every test passes (119 existing + the new ones).

- [ ] **Step 6: Commit**

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1
git add rune/api.py rune/__init__.py tests/test_api.py
git commit -m "feat(api): embed Rune in Python -- compile, bind by name, plan-carrying results, opt-in proof

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: The Race (`rune/race.py`)

**Files:**
- Create: `rune/race.py`
- Test: `tests/test_race.py`

**Interfaces:**
- Consumes (Task 1): `rune.api.compile`, `Program.steps`, `Program.plan_steps`, `Program.decisions`, `to_plain`, `describe_step`, `describe_plan`, `RuneSyntaxError`. From the runner: `run_program`, `_bfs`, `_dijkstra`, `_bellman_ford` (raises `ValueError` on a negative cycle), `_has_negative_edge`, `_is_weighted`.
- Produces (Task 4 relies on these):
  - `race(source, n=None, seed=42, data=None, on_lane=None) -> RaceReport`; `on_lane(dict)` is called once per lane, the `rune` lane first.
  - `race_kind(source) -> "kadane" | "topk" | "duel" | "none"`
  - `RaceReport(kind, caption, n, seed, lanes, same, speedup, rows, mismatches, error)` with `.to_dict()`
  - `Lane(role, name, plan, complexity, ms, preview)`, `role` in `{"baseline", "rune"}`
  - `Row(node, baseline, rune)`
  - `DEFAULT_GRAPH` (the page's weighted example)

- [ ] **Step 1: Write the failing tests**

Create `tests/test_race.py`:

```python
import json

import pytest

from rune.api import RuneSyntaxError
from rune.race import race, race_kind

KADANE = "MAXIMIZE SUM OVER CONTIGUOUS nums"
TOPK = "GROUP nums BY value\nCOUNT EACH group\nORDER BY count DESC\nTAKE 3"
EXPLORE = "EXPLORE graph FROM a"


def test_race_kind_by_plan_shape():
    assert race_kind(KADANE) == "kadane"
    assert race_kind(TOPK) == "topk"
    assert race_kind(EXPLORE) == "duel"
    assert race_kind("GROUP nums BY value") == "none"


def test_kadane_race_answers_match_and_rune_wins():
    seen = []
    report = race(KADANE, n=2000, on_lane=seen.append)
    assert report.kind == "speed" and report.n == 2000 and report.same
    baseline, rune_lane = report.lanes
    assert baseline.role == "baseline" and rune_lane.role == "rune"
    assert baseline.plan == "MAXIMIZE SUM OVER CONTIGUOUS nums"
    assert rune_lane.plan == "KADANE(maximize)"
    assert rune_lane.ms < baseline.ms
    assert report.speedup > 10
    assert [lane["role"] for lane in seen] == ["rune", "baseline"]


def test_kadane_race_is_seeded():
    a = race(KADANE, n=500, seed=7)
    b = race(KADANE, n=500, seed=7)
    assert a.lanes[0].preview == b.lanes[0].preview


def test_topk_race_is_step_only_and_reports_the_shared_prefix():
    report = race(TOPK, n=20_000)
    assert report.kind == "speed" and report.same
    baseline, rune_lane = report.lanes
    assert baseline.plan == "ORDER BY count DESC → TAKE 3"
    assert rune_lane.plan == "TOP_K(count, 3)"
    assert "GROUP nums BY value → COUNT EACH group" in report.caption
    assert " ms)" in report.caption


def test_weighted_duel_lists_the_nodes_bfs_gets_wrong():
    report = race(EXPLORE)  # no data: the default weighted graph
    assert report.kind == "duel" and not report.same
    assert report.lanes[0].name == "if it always used BFS"
    assert report.lanes[1].name == "Rune chose Dijkstra"
    wrong = {r.node: (r.baseline, r.rune) for r in report.mismatches}
    assert wrong == {"b": (1, 2), "d": (2, 3)}
    assert len(report.rows) == 4


def test_unweighted_duel_agrees_and_rune_picks_bfs():
    graph = {"a": [("b", 1)], "b": [("c", 1)], "c": []}
    report = race(EXPLORE, data=graph)
    assert report.same and report.mismatches == ()
    assert report.lanes[1].name == "Rune chose BFS"


def test_negative_edge_duel_uses_bellman_ford():
    graph = {"a": [("b", 4), ("c", 2)], "c": [("b", -3)], "b": [("d", 1)], "d": []}
    report = race(EXPLORE, data=graph)
    assert report.lanes[0].name == "if it always used Dijkstra"
    assert report.lanes[1].name == "Rune chose Bellman-Ford"


def test_negative_cycle_reports_an_error_instead_of_lanes():
    report = race(EXPLORE, data={"a": [("b", 1)], "b": [("a", -3)]})
    assert report.kind == "duel" and report.lanes == ()
    assert "negative cycle" in report.error


def test_nothing_to_race():
    assert race("GROUP nums BY value").kind == "none"
    merged = race("GROUP nums BY value\nTAKE 5\nTAKE 3")
    assert merged.kind == "none" and "TAKE" in merged.caption


def test_syntax_error_raises():
    with pytest.raises(RuneSyntaxError):
        race("FILTER nums")


def test_report_is_json_ready():
    json.dumps(race(KADANE, n=300).to_dict())
    json.dumps(race(EXPLORE).to_dict())
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_race.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'rune.race'`.

- [ ] **Step 3: Write `rune/race.py`**

```python
"""The Race: the program run exactly as written against the plan Rune chose,
timed by Python, answers compared. Every number the playground shows comes
from here; the page only animates. See DECISIONS.md, "Race timings come from
Python; Top-K is raced step-only".
"""

import random
import time
from dataclasses import asdict, dataclass
from typing import Any, Optional, Tuple

from rune.api import compile, describe_plan, describe_step, to_plain
from rune.model import Explore, Order, Take
from rune.optimizer import KadaneScan, TopK
from rune.runner import (
    _bellman_ford,
    _bfs,
    _dijkstra,
    _has_negative_edge,
    _is_weighted,
    run_program,
)

DEFAULT_GRAPH = {
    "a": [("b", 5), ("c", 1)],
    "b": [("d", 1)],
    "c": [("b", 1), ("d", 10)],
    "d": [],
}

_ALGORITHMS = {
    "BFS": (_bfs, "O(V+E)"),
    "Dijkstra": (_dijkstra, "O((V+E) log V)"),
    "Bellman-Ford": (_bellman_ford, "O(V·E)"),
}


@dataclass(frozen=True)
class Lane:
    role: str  # "baseline" | "rune"
    name: str
    plan: str
    complexity: str
    ms: float
    preview: str


@dataclass(frozen=True)
class Row:
    node: Any
    baseline: Any
    rune: Any


@dataclass(frozen=True)
class RaceReport:
    kind: str  # "speed" | "duel" | "none"
    caption: str
    n: Optional[int] = None
    seed: Optional[int] = None
    lanes: Tuple[Lane, ...] = ()
    same: Optional[bool] = None
    speedup: Optional[float] = None
    rows: Tuple[Row, ...] = ()
    mismatches: Tuple[Row, ...] = ()
    error: Optional[str] = None

    def to_dict(self):
        return asdict(self)


def _kind(prog):
    plan = prog.plan_steps
    if any(isinstance(s, KadaneScan) for s in plan):
        return "kadane"
    if any(isinstance(s, TopK) for s in plan):
        return "topk"
    if len(plan) == 1 and isinstance(plan[0], Explore):
        return "duel"
    return "none"


def race_kind(source) -> str:
    """Which race a program gets, without running anything."""
    return _kind(compile(source))


def race(source, n=None, seed=42, data=None, on_lane=None) -> RaceReport:
    prog = compile(source)
    kind = _kind(prog)
    if kind == "kadane":
        return _race_kadane(prog, n or 2_000, seed, on_lane)
    if kind == "topk":
        return _race_topk(prog, n or 200_000, seed, on_lane)
    if kind == "duel":
        return _duel(prog, DEFAULT_GRAPH if data is None else data, on_lane)
    if {d.rule for d in prog.decisions} == {"COALESCE_TAKES"}:
        caption = (
            "The only rewrite here merges back-to-back TAKEs into one. "
            "It saves a pass, but there is nothing worth racing."
        )
    else:
        caption = "Nothing to race: no rewrite applies, so this program already runs as written."
    return RaceReport(kind="none", caption=caption)


def _preview(value, limit=72):
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _timed(fn, *args):
    t0 = time.perf_counter()
    value = fn(*args)
    return value, (time.perf_counter() - t0) * 1000


def _emit(on_lane, lane):
    if on_lane is not None:
        on_lane(asdict(lane))
    return lane


def _speed_report(n, seed, base_lane, rune_lane, same, caption):
    return RaceReport(
        kind="speed",
        n=n,
        seed=seed,
        lanes=(base_lane, rune_lane),
        same=same,
        speedup=base_lane.ms / max(rune_lane.ms, 1e-6),
        caption=caption,
    )


def _race_kadane(prog, n, seed, on_lane):
    rng = random.Random(seed)
    data = [rng.randint(-100, 100) for _ in range(n)]

    rune_raw, rune_ms = _timed(run_program, list(prog.plan_steps), data)
    rune_value = to_plain(rune_raw)
    rune_lane = _emit(on_lane, Lane(
        "rune", "Rune chose", describe_plan(prog.plan_steps), "O(n)", rune_ms, _preview(rune_value),
    ))
    base_raw, base_ms = _timed(run_program, list(prog.steps), data)
    base_value = to_plain(base_raw)
    base_lane = _emit(on_lane, Lane(
        "baseline", "As written", describe_plan(prog.steps), "O(n²)", base_ms, _preview(base_value),
    ))
    caption = (
        f"{n:,} random integers (seed {seed}). Checking every contiguous subarray is O(n²); "
        "Kadane's single pass is O(n). The complexity class changed, so the gap grows with n."
    )
    return _speed_report(n, seed, base_lane, rune_lane, base_value == rune_value, caption)


def _race_topk(prog, n, seed, on_lane):
    rng = random.Random(seed)
    data = [rng.randint(0, max(n // 2, 1) - 1) for _ in range(n)]
    plan = list(prog.plan_steps)
    at = next(i for i, s in enumerate(plan) if isinstance(s, TopK))
    prefix, topk = plan[:at], plan[at]
    shared, prefix_ms = _timed(run_program, prefix, data)
    literal = [Order(key=topk.key, descending=topk.descending), Take(count=topk.count)]

    rune_raw, rune_ms = _timed(run_program, [topk], shared)
    rune_value = to_plain(rune_raw)
    rune_lane = _emit(on_lane, Lane(
        "rune", "Rune chose", describe_step(topk), "O(m log k)", rune_ms, _preview(rune_value),
    ))
    base_raw, base_ms = _timed(run_program, literal, shared)
    base_value = to_plain(base_raw)
    base_lane = _emit(on_lane, Lane(
        "baseline", "As written", describe_plan(literal), "O(m log m)", base_ms, _preview(base_value),
    ))

    m = len(shared)
    if prefix:
        before = (
            f"The steps before it ({describe_plan(prefix)}) cost the same either way, so they "
            f"ran once, shared ({prefix_ms:,.0f} ms), and only the rewritten step is raced."
        )
    else:
        before = "The raw data feeds the rewritten step directly."
    caption = (
        f"{n:,} random integers (seed {seed}); {m:,} rows reach the rewritten step. {before} "
        f"Sorting all {m:,} rows is O(m log m); a heap of size {topk.count} is O(m log k) and "
        f"holds only {topk.count} rows: a real but modest time win, and a big memory one."
    )
    return _speed_report(n, seed, base_lane, rune_lane, base_value == rune_value, caption)


def _duel(prog, graph, on_lane):
    step = prog.plan_steps[0]
    if _has_negative_edge(graph):
        baseline, rune = "Dijkstra", "Bellman-Ford"
    elif _is_weighted(graph):
        baseline, rune = "BFS", "Dijkstra"
    else:
        baseline, rune = "Dijkstra", "BFS"

    rune_fn, rune_o = _ALGORITHMS[rune]
    try:
        rune_dist, rune_ms = _timed(rune_fn, graph, step.start)
    except ValueError as e:  # Bellman-Ford found a reachable negative cycle
        return RaceReport(
            kind="duel",
            caption=(
                "Bellman-Ford found a negative cycle, so shortest distances are undefined "
                "and there is nothing to compare."
            ),
            error=str(e),
        )
    rune_lane = _emit(on_lane, Lane(
        "rune", f"Rune chose {rune}", rune, rune_o, rune_ms, _preview(rune_dist),
    ))
    base_fn, base_o = _ALGORITHMS[baseline]
    base_dist, base_ms = _timed(base_fn, graph, step.start)
    base_lane = _emit(on_lane, Lane(
        "baseline", f"if it always used {baseline}", baseline, base_o, base_ms, _preview(base_dist),
    ))

    nodes = sorted(set(rune_dist) | set(base_dist), key=str)
    rows = tuple(Row(node, base_dist.get(node), rune_dist.get(node)) for node in nodes)
    mismatches = tuple(r for r in rows if r.baseline != r.rune)
    return RaceReport(
        kind="duel",
        lanes=(base_lane, rune_lane),
        same=not mismatches,
        rows=rows,
        mismatches=mismatches,
        caption=_duel_caption(rune, len(mismatches)),
    )


def _duel_caption(rune, wrong):
    nodes = f"{wrong} node{'' if wrong == 1 else 's'}"
    if rune == "BFS":
        return (
            "Every weight is 1, so BFS and Dijkstra agree, and Rune chose BFS: "
            "the same answer without a priority queue."
        )
    if rune == "Dijkstra":
        if wrong:
            return (
                f"BFS counts hops, not weights, so it would be wrong on {nodes}. "
                "Rune saw weights other than 1 and chose Dijkstra."
            )
        return (
            "BFS happens to agree on this graph, but only by luck: the weights aren't all 1, "
            "so Rune chose Dijkstra, which is right for every such graph."
        )
    if wrong:
        return (
            "Dijkstra assumes no later edge can shorten a finished path. A negative edge "
            f"breaks that, and it would be wrong on {nodes}. Rune chose Bellman-Ford."
        )
    return (
        "Dijkstra happens to agree on this graph, but with a negative edge present that is "
        "luck, so Rune chose Bellman-Ford."
    )
```

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_race.py -q`
Expected: all pass.

Run: `python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1
git add rune/race.py tests/test_race.py
git commit -m "feat(race): time the literal plan against Rune's plan; duel for shortest path

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Judge (`rune/judge.py`, exported as `rune.check`)

**Files:**
- Create: `rune/judge.py`
- Modify: `rune/__init__.py` (add the judge exports)
- Test: `tests/test_judge.py`

**Interfaces:**
- Consumes (Task 1): `rune.api.compile`, `Program.steps`, `to_plain`. From the runner: `run_program`. From the model: `Count`, `Explore`, `Group`, `Objective`, `Order`, `Take`.
- Produces (Task 4 relies on these):
  - `check(fn, source, *, cases=300, seed=0, max_size=30) -> CheckReport`
  - `CheckReport(passed, cases, shape, unit, failing_case, original_size, shrunk_input, expected, got, raised)`; truthy iff passed; `str()`/`repr()` is the verdict line
  - `UnsupportedShape(ValueError)`
  - `rune.check`, `rune.CheckReport`, `rune.UnsupportedShape`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_judge.py`:

```python
import heapq
import math
from collections import Counter, deque

import pytest

import rune
from rune.judge import CheckReport, UnsupportedShape, check

KADANE = "MAXIMIZE SUM OVER CONTIGUOUS nums"
TOPK = "GROUP nums BY value\nCOUNT EACH group\nORDER BY count DESC\nTAKE 2"
EXPLORE = "EXPLORE graph FROM a"


def good_kadane(nums):
    best = cur = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best


def buggy_kadane(nums):
    best = cur = 0
    for x in nums:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best


def dijkstra_solution(graph, start):
    dist = {start: 0}
    heap = [(0, start)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist.get(u, math.inf):
            continue
        for v, w in graph.get(u, []):
            if d + w < dist.get(v, math.inf):
                dist[v] = d + w
                heapq.heappush(heap, (d + w, v))
    return dist


def bfs_solution(graph, start):
    dist = {start: 0}
    queue = deque([start])
    while queue:
        u = queue.popleft()
        for v, _w in graph.get(u, []):
            if v not in dist:
                dist[v] = dist[u] + 1
                queue.append(v)
    return dist


def test_correct_kadane_passes():
    report = check(good_kadane, KADANE)
    assert report and report.passed and report.cases == 300
    assert str(report).startswith("✓ passed 300 cases")


def test_classic_kadane_bug_shrinks_to_minus_one():
    report = check(buggy_kadane, KADANE)
    assert not report
    assert report.shrunk_input == [-1]
    assert report.expected == -1 and report.got == 0
    assert "fails on [-1]" in str(report)
    assert isinstance(report, CheckReport)


def test_minimize_is_judged_too():
    def min_subarray(nums):
        best = cur = nums[0]
        for x in nums[1:]:
            cur = min(x, cur + x)
            best = min(best, cur)
        return best

    assert check(min_subarray, "MINIMIZE SUM OVER CONTIGUOUS nums")


def test_a_raising_function_fails_with_the_exception_named():
    def crashes(nums):
        return 1 // (len(nums) - 1)

    report = check(crashes, KADANE)
    assert not report
    assert report.raised.startswith("ZeroDivisionError")
    assert report.shrunk_input == [0]
    assert "your function raised ZeroDivisionError" in str(report)


def test_topk_accepts_pairs_and_keys_with_any_tie_order():
    assert check(lambda nums: Counter(nums).most_common(2), TOPK)
    assert check(lambda nums: [k for k, _ in Counter(nums).most_common(2)], TOPK)


def test_topk_rejects_a_wrong_count():
    report = check(lambda nums: [(k, c + 1) for k, c in Counter(nums).most_common(2)], TOPK)
    assert not report


def test_topk_rejects_least_frequent_instead_of_most():
    assert not check(lambda nums: [k for k, _ in Counter(nums).most_common()[-2:]], TOPK)


def test_dijkstra_passes_and_bfs_is_caught_on_weighted_graphs():
    assert check(dijkstra_solution, EXPLORE)
    report = check(bfs_solution, EXPLORE)
    assert not report
    assert report.shape == "shortest distances" and report.unit == "nodes"
    assert report.shrunk_input == {"a": [("b", 5)], "b": []}


def test_unreachable_may_be_inf():
    def with_inf(graph, start):
        dist = dijkstra_solution(graph, start)
        return {node: dist.get(node, math.inf) for node in graph}

    assert check(with_inf, EXPLORE)


def test_target_form_accepts_inf_for_unreachable():
    def to_target(graph, start, target):
        return dijkstra_solution(graph, start).get(target, math.inf)

    assert check(to_target, "EXPLORE graph FROM a TO d")


def test_unsupported_shape_raises():
    with pytest.raises(UnsupportedShape, match="supports three program shapes"):
        check(lambda xs: xs, "GROUP words BY key")


def test_same_seed_same_report():
    def fails_on_long_lists(nums):
        return good_kadane(nums) if len(nums) < 7 else 10**9

    a = check(fails_on_long_lists, KADANE, seed=3)
    b = check(fails_on_long_lists, KADANE, seed=3)
    assert a == b and not a
    assert a.failing_case > 7  # past the hand-picked edge cases


def test_check_is_exported_from_the_package():
    assert rune.check is check
    assert rune.UnsupportedShape is UnsupportedShape
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_judge.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'rune.judge'`.

- [ ] **Step 3: Write `rune/judge.py`**

```python
"""Judge: check any implementation of an intent -- yours, a classmate's, a
model's -- against Rune's literal plan on generated inputs, and shrink the
first failure to the smallest input that still breaks it.

The oracle is the plan as written, never the optimized one, so the judge does
not depend on the optimizer being right. See DECISIONS.md, "The judge's oracle
is the literal plan".
"""

import copy
import math
import random
from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional

from rune.api import compile, to_plain
from rune.model import Count, Explore, Group, Objective, Order, Take
from rune.runner import run_program

_SUPPORTED = (
    "best contiguous sum (MAXIMIZE|MINIMIZE SUM OVER CONTIGUOUS <source>)",
    "frequency ranking (GROUP <source> BY value / COUNT EACH <noun> / "
    "ORDER BY count [ASC|DESC] / optional TAKE <k>)",
    "shortest distances (EXPLORE <source> FROM <start> [TO <target>])",
)
_SHRINK_BUDGET = 2_000
_LETTERS = "abcdefghijklmnopqrstuvwxyz"


class UnsupportedShape(ValueError):
    """rune.check has no input generator for this program's shape."""


@dataclass(frozen=True)
class CheckReport:
    passed: bool
    cases: int
    shape: str
    unit: str = "items"
    failing_case: Optional[int] = None
    original_size: Optional[int] = None
    shrunk_input: Any = None
    expected: Any = None
    got: Any = None
    raised: Optional[str] = None

    def __bool__(self):
        return self.passed

    def __str__(self):
        if self.passed:
            return f"✓ passed {self.cases} cases ({self.shape})"
        if self.raised:
            what = f"your function raised {self.raised}"
        else:
            what = f"you returned {self.got!r}, the intent says {self.expected!r}"
        where = f"case {self.failing_case}"
        if self.original_size is not None and self.original_size > len(self.shrunk_input):
            where += f", shrunk from {self.original_size} {self.unit}"
        return f"✗ fails on {self.shrunk_input!r}: {what} ({where})"

    __repr__ = __str__


def _shrink_list(xs, valid):
    """Smaller variants of a list, most aggressive first."""
    n = len(xs)
    if n > 1:
        for part in (xs[: n // 2], xs[n // 2 :]):
            if valid(part):
                yield part
        for i in range(n):
            candidate = xs[:i] + xs[i + 1 :]
            if valid(candidate):
                yield candidate
    for i, x in enumerate(xs):
        for smaller in dict.fromkeys((0, int(x / 2))):
            if abs(smaller) < abs(x):
                candidate = xs[:i] + [smaller] + xs[i + 1 :]
                if valid(candidate):
                    yield candidate


class _ContiguousSum:
    name = "best contiguous sum"
    unit = "items"

    def __init__(self, steps):
        self.steps = list(steps)

    def edge_cases(self):
        return [[5], [-3], [0], [-4, -2, -7], [3, 1, 4], [0, 0, 0], [2, -3, 2, -3, 2]]

    def random_case(self, rng, max_size):
        return [rng.randint(-50, 50) for _ in range(rng.randint(1, max_size))]

    def call(self, fn, inp):
        return fn(copy.deepcopy(inp))

    def oracle(self, inp):
        return to_plain(run_program(self.steps, inp))

    def accepts(self, expected, got, inp):
        return got == expected

    def shrink(self, xs):
        yield from _shrink_list(xs, valid=lambda c: len(c) >= 1)


class _FrequencyRanking:
    name = "frequency ranking"
    unit = "items"

    def __init__(self, steps):
        self.steps = list(steps)
        self.k = steps[3].count if len(steps) == 4 else None
        self.domain = list(range(max(10, self.k or 0)))

    def _valid(self, xs):
        return len(xs) >= 1 and (self.k is None or len(set(xs)) >= self.k)

    def edge_cases(self):
        cases = [
            [1, 1, 1, 2, 2, 3],
            [3, 1, 2],
            [4, 4, 4, 4],
            [0, 1, 0, 1, 2, 2],
            list(range(9, -1, -1)),
            list(range(self.k or 1)),
        ]
        return [c for c in cases if self._valid(c)]

    def random_case(self, rng, max_size):
        need = self.k or 1
        size = rng.randint(need, max(need, max_size))
        xs = rng.sample(self.domain, need) + [rng.choice(self.domain) for _ in range(size - need)]
        rng.shuffle(xs)
        return xs

    def call(self, fn, inp):
        return fn(copy.deepcopy(inp))

    def oracle(self, inp):
        return to_plain(run_program(self.steps, inp))

    def accepts(self, expected, got, inp):
        # Any valid tie order passes: right length, distinct keys, each key's
        # count is its true frequency, and the counts come in the oracle's order.
        if not isinstance(got, (list, tuple)) or len(got) != len(expected):
            return False
        freq = Counter(inp)
        keys, counts = [], []
        for item in got:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                key, count = item
            else:
                key, count = item, None
            try:
                if key not in freq:
                    return False
            except TypeError:  # an unhashable "key"
                return False
            if count is None:
                count = freq[key]
            if count != freq[key]:
                return False
            keys.append(key)
            counts.append(count)
        return len(set(keys)) == len(keys) and counts == [c for _key, c in expected]

    def shrink(self, xs):
        yield from _shrink_list(xs, valid=self._valid)


class _ShortestDistances:
    name = "shortest distances"
    unit = "nodes"

    def __init__(self, steps):
        self.steps = list(steps)
        self.start, self.target = steps[0].start, steps[0].target
        self.required = [self.start]
        if self.target is not None and self.target != self.start:
            self.required.append(self.target)
        self.fillers = [c for c in _LETTERS if c not in self.required]

    def _graph(self, names):
        return {name: [] for name in names}

    def edge_cases(self):
        s = self.start
        if self.target is not None and self.target != s:
            x, y = self.target, self.fillers[0]
        else:
            x, y = self.fillers[0], self.fillers[1]
        names = self.required + [n for n in (x, y) if n not in self.required]
        alone = self._graph(self.required)
        trap = self._graph(names)  # BFS's classic mistake: fewer hops, more weight
        trap[s] = [(x, 5), (y, 1)]
        trap[y] = [(x, 1)]
        chain = self._graph(names)
        chain[s] = [(y, 1)]
        chain[y] = [(x, 1)]
        return [alone, trap, chain]

    def random_case(self, rng, max_size):
        low = len(self.required)
        count = rng.randint(low, max(low, min(8, max_size)))
        names = self.required + self.fillers[: count - low]
        unit_weights = rng.random() < 1 / 3
        return {
            u: [
                (v, 1 if unit_weights else rng.randint(1, 9))
                for v in names
                if v != u and rng.random() < 0.35
            ]
            for u in names
        }

    def call(self, fn, inp):
        graph = copy.deepcopy(inp)
        if self.target is None:
            return fn(graph, self.start)
        return fn(graph, self.start, self.target)

    def oracle(self, inp):
        return to_plain(run_program(self.steps, inp))

    def accepts(self, expected, got, inp):
        if self.target is not None:
            return _scalar(got) == _scalar(expected)
        if not isinstance(got, dict):
            return False
        reached = {k: v for k, v in got.items() if v is not None and v != math.inf}
        return reached == expected

    def shrink(self, graph):
        for name in list(graph):
            if name not in self.required:
                yield {
                    u: [(v, w) for v, w in edges if v != name]
                    for u, edges in graph.items()
                    if u != name
                }
        for u, edges in graph.items():
            for i in range(len(edges)):
                candidate = dict(graph)
                candidate[u] = edges[:i] + edges[i + 1 :]
                yield candidate
        for u, edges in graph.items():
            for i, (v, w) in enumerate(edges):
                if w != 1:
                    candidate = dict(graph)
                    candidate[u] = edges[:i] + [(v, 1)] + edges[i + 1 :]
                    yield candidate


def _scalar(value):
    return None if value is None or value == math.inf else value


def _shape_for(steps):
    if len(steps) == 1 and isinstance(steps[0], Objective):
        return _ContiguousSum(steps)
    if (
        len(steps) in (3, 4)
        and isinstance(steps[0], Group)
        and steps[0].key == "value"
        and isinstance(steps[1], Count)
        and isinstance(steps[2], Order)
        and steps[2].key == "count"
        and (len(steps) == 3 or isinstance(steps[3], Take))
    ):
        return _FrequencyRanking(steps)
    if len(steps) == 1 and isinstance(steps[0], Explore):
        return _ShortestDistances(steps)
    raise UnsupportedShape(
        "rune.check supports three program shapes: " + "; ".join(_SUPPORTED)
    )


def _outcome(shape, fn, inp):
    """None when fn agrees with the oracle on inp, else (expected, got, raised)."""
    expected = shape.oracle(inp)
    try:
        got = shape.call(fn, inp)
    except Exception as e:  # the function under judgement may fail in any way
        return expected, None, f"{type(e).__name__}: {e}"
    if shape.accepts(expected, got, inp):
        return None
    return expected, got, None


def _shrink(shape, fn, inp):
    current, attempts, improved = inp, 0, True
    while improved and attempts < _SHRINK_BUDGET:
        improved = False
        for candidate in shape.shrink(current):
            attempts += 1
            if attempts > _SHRINK_BUDGET:
                break
            if _outcome(shape, fn, candidate) is not None:
                current, improved = candidate, True
                break
    return current


def check(fn, source, *, cases=300, seed=0, max_size=30) -> CheckReport:
    """Judge fn against the intent in source. Truthy when every case passes."""
    shape = _shape_for(compile(source).steps)
    rng = random.Random(seed)
    edge = shape.edge_cases()
    for number in range(1, cases + 1):
        inp = edge[number - 1] if number <= len(edge) else shape.random_case(rng, max_size)
        if _outcome(shape, fn, inp) is None:
            continue
        small = _shrink(shape, fn, inp)
        expected, got, raised = _outcome(shape, fn, small)
        return CheckReport(
            passed=False,
            cases=number,
            shape=shape.name,
            unit=shape.unit,
            failing_case=number,
            original_size=len(inp),
            shrunk_input=small,
            expected=expected,
            got=got,
            raised=raised,
        )
    return CheckReport(passed=True, cases=cases, shape=shape.name, unit=shape.unit)
```

- [ ] **Step 4: Export from the package**

In `rune/__init__.py`, add this line after the `from rune.api import (...)` block:

```python
from rune.judge import CheckReport, UnsupportedShape, check
```

- [ ] **Step 5: Run the tests**

Run: `python -m pytest tests/test_judge.py -q`
Expected: all pass.

Run: `python -m pytest -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1
git add rune/judge.py rune/__init__.py tests/test_judge.py
git commit -m "feat(judge): rune.check judges any implementation against the literal plan, with shrinking

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Playground — worker, race panel, judge panel, share links

**Files:**
- Create: `worker.js`
- Rewrite: `index.html`
- Create (session config, not in the Rune repo): `C:\Users\tharu\portfolio-new\.claude\launch.json` entry for a static server

**Interfaces:**
- Consumes (Tasks 1–3): `rune.race.race`, `rune.race.race_kind`, `rune.judge.check`, `rune.judge.UnsupportedShape`, `rune.api.RuneSyntaxError`; existing `rune.parser.parse_program`, `rune.optimizer.optimize`, `rune.runner.run_program`, `explore_with_explanation`, `CountedBucket`, `rune.model.Explore`.
- Produces: page ↔ worker protocol. Requests `{id, type: "boot" | "analyze" | "race" | "check", ...}`; replies `{id, type: "ready" | "lane" | "result" | "error", payload?, lane?, message?}`. `lane` is a JSON string of a `Lane` dict. `result.payload` for `race` is `RaceReport.to_dict()` (or `{error, lanes: []}`); for `check` it is `{passed, cases, shape, unit, failing_case, original_size, shrunk_size, input, expected, got, raised, function, text}` (or `{error}`); for `analyze` it is the existing shape plus `race_kind`.

- [ ] **Step 1: Write `worker.js`**

```js
/* Rune's Python runs here, off the page's main thread: the page stays
   responsive while a slow plan grinds, and Stop can kill a run outright
   (worker.terminate()). Every number the page shows is measured in Python. */
importScripts("https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js");

const RUNE_FILES = [
  "__init__.py", "lexer.py", "model.py", "parser.py", "optimizer.py", "runner.py",
  "verify.py", "api.py", "race.py", "judge.py",
];

// String.raw keeps any backslash in the Python intact.
const BRIDGE_PY = String.raw`
import ast, json
from rune.api import RuneSyntaxError
from rune.judge import UnsupportedShape, check
from rune.model import Explore
from rune.optimizer import optimize
from rune.parser import parse_program
from rune.race import race, race_kind
from rune.runner import CountedBucket, explore_with_explanation, run_program


def _fmt(r):
    if isinstance(r, list):
        return "[" + ", ".join(_fmt(x) for x in r) + "]"
    if isinstance(r, CountedBucket):
        return f"({r.key!r}: {r.count})"
    if isinstance(r, dict):
        return "{" + ", ".join(f"{k!r}: {v}" for k, v in r.items()) + "}"
    return repr(r)


def analyze(source, data_text):
    try:
        graph = parse_program(source)
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})
    kind = race_kind(source)
    optimized, exps = optimize(graph.steps)
    choices = [{"before": e.before, "after": e.after, "reason": e.reason} for e in exps]
    result = None
    data_text = (data_text or "").strip()
    if data_text:
        try:
            data = ast.literal_eval(data_text)
        except Exception as e:
            return json.dumps({"ok": True, "choices": choices, "result": None, "race_kind": kind,
                               "data_error": f"couldn't read sample data: {e}"})
        try:
            if len(optimized) == 1 and isinstance(optimized[0], Explore):
                res, exp = explore_with_explanation(optimized[0], data)
                choices.append({"before": "EXPLORE (strategy decided from the data)",
                                "after": exp.strategy, "reason": exp.reason})
                result = _fmt(res)
            else:
                result = _fmt(run_program(optimized, data))
        except Exception as e:
            result = f"runtime error: {e}"
    return json.dumps({"ok": True, "choices": choices, "result": result, "race_kind": kind})


def run_race(source, n, data_text, on_lane):
    try:
        data = ast.literal_eval(data_text) if (data_text or "").strip() else None
    except Exception as e:
        return json.dumps({"error": f"couldn't read the sample data: {e}", "lanes": []})
    try:
        report = race(source, n=n, data=data,
                      on_lane=lambda lane: on_lane(json.dumps(lane, default=str)))
    except Exception as e:
        return json.dumps({"error": str(e), "lanes": []})
    return json.dumps(report.to_dict(), default=str)


def run_check(source, code):
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return json.dumps({"error": f"your code has a syntax error on line {e.lineno}: {e.msg}"})
    names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    if not names:
        return json.dumps({"error": "define your solution as a function (def ...); "
                                    "the last one in the code is judged"})
    namespace = {"__name__": "solution"}
    try:
        exec(compile(tree, "<your solution>", "exec"), namespace)
        report = check(namespace[names[-1]], source)
    except (RuneSyntaxError, UnsupportedShape) as e:
        return json.dumps({"error": str(e)})
    except Exception as e:
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
    failed = not report.passed
    return json.dumps({
        "passed": report.passed, "cases": report.cases, "shape": report.shape,
        "unit": report.unit, "failing_case": report.failing_case,
        "original_size": report.original_size,
        "shrunk_size": len(report.shrunk_input) if failed else None,
        "input": repr(report.shrunk_input) if failed else None,
        "expected": repr(report.expected), "got": repr(report.got),
        "raised": report.raised, "function": names[-1], "text": str(report),
    })
`;

let py = null;

async function boot() {
  py = await loadPyodide();
  // mkdirTree roots a bare name at "/", so build the package path from the
  // working directory that writeFile and sys.path resolve against.
  const pkg = py.FS.cwd() + "/rune";
  py.FS.mkdirTree(pkg);
  await Promise.all(RUNE_FILES.map(async (f) => {
    const r = await fetch("rune/" + f);
    if (!r.ok) throw new Error("could not load rune/" + f + " (" + r.status + ")");
    py.FS.writeFile(pkg + "/" + f, await r.text());
  }));
  py.runPython("import sys; sys.path.insert(0, '.')");
  py.runPython(BRIDGE_PY);
}

const booting = boot();

self.onmessage = async (e) => {
  const { id, type } = e.data;
  try {
    await booting;
    if (type === "boot") { postMessage({ id, type: "ready" }); return; }
    py.globals.set("SRC", e.data.src || "");
    let out;
    if (type === "analyze") {
      py.globals.set("DATA", e.data.data || "");
      out = py.runPython("analyze(SRC, DATA)");
    } else if (type === "race") {
      py.globals.set("DATA", e.data.data || "");
      py.globals.set("N", e.data.n == null ? null : e.data.n);
      py.globals.set("ON_LANE", (lane) => postMessage({ id, type: "lane", lane }));
      out = py.runPython("run_race(SRC, N, DATA, ON_LANE)");
    } else if (type === "check") {
      py.globals.set("CODE", e.data.code || "");
      out = py.runPython("run_check(SRC, CODE)");
    } else {
      throw new Error("unknown request: " + type);
    }
    postMessage({ id, type: "result", payload: JSON.parse(out) });
  } catch (err) {
    // Pyodide's FS errors carry an errno, not a message.
    const message = err.message || (err.errno ? "filesystem error " + err.errno : String(err));
    postMessage({ id, type: "error", message });
  }
};
```

- [ ] **Step 2: Rewrite `index.html`**

Replace the whole file with:

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Rune · an optimizing compiler that proves its choices</title>
<meta name="description" content="Describe the algorithm; Rune chooses the implementation, races it against your program as written, and judges any solution against the intent. Live in your browser." />
<meta property="og:type" content="website" />
<meta property="og:title" content="Rune — the compiler chooses your algorithm, and proves it" />
<meta property="og:description" content="Race the program you wrote against the plan Rune chose, or let Rune judge your own solution. Runs live in your browser, no install." />
<meta property="og:url" content="https://tharun99856.github.io/rune/" />
<meta property="og:image" content="https://tharun99856.github.io/rune/assets/og.png" />
<meta property="og:image:width" content="1200" />
<meta property="og:image:height" content="630" />
<meta name="twitter:card" content="summary_large_image" />
<meta name="twitter:image" content="https://tharun99856.github.io/rune/assets/og.png" />
<meta name="twitter:title" content="Rune — the compiler chooses your algorithm, and proves it" />
<meta name="twitter:description" content="Race the program you wrote against the plan Rune chose, or let Rune judge your own solution. Live in your browser." />
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M8 3 V21 M8 3 L17 7 L8 11 M8 11 L18 21' fill='none' stroke='%23d1592f' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E" />
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@500;600;700&family=Spectral:ital,wght@0,400;0,500;1,400&family=JetBrains+Mono:wght@400;500;700&family=Noto+Sans+Runic&display=swap" rel="stylesheet">
<style>
  :root{
    --basalt:#16120d; --stone:#1f1811; --inset:#100c08; --line:#3a2e21;
    --bone:#ece3d2; --dim:#9c8f79; --faint:#6f6455;
    --ember:#d1592f; --ember-2:#e2895d; --patina:#9aa76c; --blood:#c1442f;
    --display:'Cinzel',serif; --body:'Spectral',Georgia,serif;
    --mono:'JetBrains Mono',ui-monospace,monospace;
    --runic:'Noto Sans Runic','Segoe UI Historic',sans-serif;
  }
  *{ box-sizing:border-box; }
  [hidden]{ display:none !important; }
  html{ -webkit-text-size-adjust:100%; }
  body{
    margin:0; background:var(--basalt); color:var(--bone);
    font-family:var(--body); font-size:17px; line-height:1.6; overflow-x:hidden;
  }
  body::before{
    content:""; position:fixed; inset:0; z-index:0; pointer-events:none; opacity:.05;
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
  }
  body::after{
    content:""; position:fixed; left:50%; top:-160px; width:900px; height:520px;
    transform:translateX(-50%); z-index:0; pointer-events:none;
    background:radial-gradient(ellipse at center, rgba(209,89,47,.14), transparent 62%);
  }
  .wrap{ position:relative; z-index:1; max-width:900px; margin:0 auto; padding:0 22px; }
  button:focus-visible, textarea:focus-visible{ outline:2px solid var(--ember-2); outline-offset:2px; }

  /* ---- header / monument ---- */
  header{ text-align:center; padding:76px 0 30px; }
  .kicker{
    font-family:var(--display); font-weight:600; font-size:11.5px; letter-spacing:.42em;
    color:var(--dim); text-transform:uppercase; margin:0 0 22px; padding-left:.42em;
  }
  .lockup{ display:flex; align-items:center; justify-content:center; gap:20px; }
  .mark{ width:58px; height:58px; filter:drop-shadow(0 2px 10px rgba(209,89,47,.45)); }
  .mark path{ stroke:var(--ember); }
  .wordmark{
    font-family:var(--display); font-weight:700; font-size:64px; letter-spacing:.14em;
    margin:0; color:var(--bone); padding-left:.14em; line-height:1;
    text-shadow:0 1px 0 #000, 0 2px 3px rgba(0,0,0,.5);
  }
  .tagline{ max-width:560px; margin:26px auto 0; font-size:19px; color:var(--bone); }
  .tagline b{ color:var(--ember-2); font-weight:500; font-style:italic; }
  .raido{ margin:20px 0 0; font-size:13px; color:var(--faint); letter-spacing:.02em; }
  .raido .g{ font-family:var(--runic); color:var(--ember); font-size:17px; margin-right:7px; }

  /* ---- mode switch ---- */
  .modes{
    display:flex; margin:40px auto 0; width:max-content; max-width:100%;
    border:1px solid var(--line); border-radius:3px; overflow:hidden;
  }
  .modes button{
    font-family:var(--display); font-weight:600; font-size:12px; letter-spacing:.18em;
    text-transform:uppercase; color:var(--dim); background:transparent; border:0;
    padding:12px 20px; cursor:pointer; transition:.18s;
  }
  .modes button + button{ border-left:1px solid var(--line); }
  .modes button:hover{ color:var(--bone); }
  .modes button[aria-selected="true"]{
    color:var(--bone); background:rgba(209,89,47,.14); box-shadow:inset 0 -2px 0 var(--ember);
  }

  /* ---- example tabs ---- */
  .examples{ display:flex; flex-wrap:wrap; gap:9px; justify-content:center; margin:22px 0 20px; }
  .examples button{
    font-family:var(--display); font-weight:600; font-size:11px; letter-spacing:.16em;
    text-transform:uppercase; color:var(--dim); background:transparent;
    border:1px solid var(--line); padding:9px 15px; border-radius:2px; cursor:pointer;
    transition:.18s;
  }
  .examples button:hover{ color:var(--bone); border-color:var(--ember); box-shadow:inset 0 0 0 1px rgba(209,89,47,.25); }

  /* ---- slabs ---- */
  .slab{
    background:linear-gradient(180deg,var(--stone),#1a140e); border:1px solid var(--line);
    border-radius:5px; margin:0 0 16px; overflow:hidden;
    box-shadow:0 1px 0 rgba(255,240,220,.04) inset, 0 18px 40px -24px #000;
  }
  .slab > label, .slab-title{
    display:block; font-family:var(--display); font-weight:600; font-size:11px;
    letter-spacing:.2em; text-transform:uppercase; color:var(--dim); margin:0;
  }
  .slab > label{ padding:13px 16px 0; }
  textarea{
    width:100%; border:0; background:transparent; color:var(--bone);
    font-family:var(--mono); font-size:14.5px; line-height:1.7; padding:10px 16px 16px;
    resize:vertical; outline:none;
  }
  textarea::selection{ background:rgba(209,89,47,.32); }
  #prog{ min-height:132px; } #data{ min-height:52px; font-size:13px; color:var(--dim); }
  #intent{ min-height:64px; } #code{ min-height:200px; font-size:13.5px; }

  /* ---- buttons / run row ---- */
  .run{ display:flex; flex-wrap:wrap; align-items:center; gap:12px 18px; margin:8px 0 26px; }
  .primary{
    font-family:var(--display); font-weight:700; font-size:13px; letter-spacing:.2em;
    text-transform:uppercase; color:#1a0f08; background:var(--ember); border:0;
    padding:14px 30px; border-radius:3px; cursor:pointer; transition:.18s;
    box-shadow:0 6px 20px -8px rgba(209,89,47,.6);
  }
  .primary.small{ padding:10px 18px; font-size:12px; }
  .primary:hover:not(:disabled){ background:var(--ember-2); }
  .primary:disabled{ opacity:.4; cursor:progress; box-shadow:none; }
  .ghost{
    font-family:var(--mono); font-size:12px; color:var(--dim); background:transparent;
    border:1px solid var(--line); border-radius:3px; padding:8px 12px; cursor:pointer; transition:.18s;
  }
  .ghost:hover{ color:var(--bone); border-color:var(--ember); }
  .stop{ color:var(--blood); border-color:rgba(193,68,47,.55); }
  .run .share{ margin-left:auto; }
  .status{ font-family:var(--mono); font-size:12.5px; color:var(--faint); }

  /* ---- verdict / output ---- */
  #out{ display:none; }
  .verdict{
    font-family:var(--display); font-weight:600; font-size:15px; letter-spacing:.06em;
    padding:16px 18px; border-bottom:1px solid var(--line);
  }
  .verdict.ok{ color:var(--patina); }
  .verdict.bad{ color:var(--blood); }
  .body{ padding:18px; }
  .lede{ color:var(--dim); font-size:14px; margin:0 0 16px; }
  .lede code{ font-family:var(--mono); font-size:.92em; color:var(--bone); }
  .choice, .fact{
    background:var(--inset); border:1px solid var(--line); border-radius:4px;
    padding:13px 15px; margin:0 0 12px; box-shadow:0 2px 10px -6px #000 inset;
  }
  .choice .lo, .fact .lo{ font-family:var(--mono); font-size:13px; color:var(--faint); }
  .choice .hi{ font-family:var(--mono); font-size:15px; color:var(--ember-2); margin:3px 0; font-weight:500; }
  .choice .why{ font-size:14px; color:var(--dim); font-style:italic; }
  .fact .hi{ font-family:var(--mono); font-size:15px; color:var(--bone); margin-top:3px; overflow-wrap:anywhere; }
  .fact .hi.ok{ color:var(--patina); } .fact .hi.bad{ color:var(--blood); }
  .result{
    font-family:var(--mono); font-size:14px; color:var(--bone); background:var(--inset);
    border:1px solid var(--line); border-radius:4px; padding:12px 14px; white-space:pre-wrap;
  }
  .err{ font-family:var(--mono); font-size:13.5px; color:var(--blood); white-space:pre-wrap; }

  /* ---- the race ---- */
  .race-head{ display:flex; flex-wrap:wrap; align-items:center; gap:10px 12px; padding:14px 16px 0; }
  .race-head .slab-title{ margin-right:auto; }
  .sizes{ display:flex; flex-wrap:wrap; gap:6px; }
  .chip{
    font-family:var(--mono); font-size:12px; color:var(--dim); background:var(--inset);
    border:1px solid var(--line); border-radius:2px; padding:6px 10px; cursor:pointer;
  }
  .chip[aria-pressed="true"]{ color:var(--bone); border-color:var(--ember); }
  .race-intro{ padding:10px 16px 0; margin:0; }
  .lanes{ padding:14px 16px 4px; display:grid; gap:16px; }
  .lane-top{ display:flex; flex-wrap:wrap; align-items:baseline; gap:2px 12px; margin-bottom:6px; }
  .lane-name{ font-family:var(--display); font-weight:600; font-size:13px; letter-spacing:.08em; color:var(--bone); }
  .lane.rune .lane-name{ color:var(--ember-2); }
  .lane-plan{ font-family:var(--mono); font-size:12.5px; color:var(--dim); }
  .lane-o{ font-family:var(--mono); font-size:12px; color:var(--faint); margin-left:auto; }
  .track{ height:14px; background:var(--inset); border:1px solid var(--line); border-radius:2px; overflow:hidden; }
  .bar{ height:100%; width:100%; background:#8a7a62; transition:width .9s cubic-bezier(.2,.7,.2,1); }
  .lane.rune .bar{ background:var(--ember); }
  .bar.grinding{
    opacity:.35; background-size:23px 23px; animation:grind .6s linear infinite;
    background-image:repeating-linear-gradient(-45deg, rgba(255,255,255,.2) 0 8px, transparent 8px 16px);
  }
  @keyframes grind{ to{ background-position:23px 0; } }
  .lane-foot{ display:flex; flex-wrap:wrap; gap:2px 14px; margin-top:6px; font-family:var(--mono); font-size:13px; }
  .clock{ color:var(--bone); font-variant-numeric:tabular-nums; min-width:8ch; }
  .preview{ color:var(--faint); overflow-wrap:anywhere; }
  .seal{ font-family:var(--display); font-weight:700; font-size:20px; letter-spacing:.04em; padding:8px 16px 0; }
  .seal.ok{ color:var(--patina); } .seal.bad{ color:var(--blood); }
  .caption{ color:var(--dim); font-size:14px; padding:6px 16px 16px; margin:0; }
  table.duel{ border-collapse:collapse; margin:12px 16px 0; font-family:var(--mono); font-size:13px; }
  table.duel th{
    font-family:var(--display); font-weight:600; font-size:10.5px; letter-spacing:.14em;
    text-transform:uppercase; color:var(--dim); text-align:left; padding:6px 16px 6px 0;
    border-bottom:1px solid var(--line);
  }
  table.duel td{ padding:6px 16px 6px 0; border-bottom:1px solid rgba(58,46,33,.5); color:var(--bone); }
  table.duel td.wrong{ color:var(--blood); text-decoration:line-through; text-decoration-color:rgba(193,68,47,.6); }

  /* ---- use it from Python ---- */
  .pyuse .slab-title{ padding:13px 16px 0; }
  .pyuse pre{ margin:0; padding:10px 16px 16px; overflow-x:auto; font-family:var(--mono); font-size:13.5px; line-height:1.7; color:var(--bone); }
  .pyuse .c{ color:var(--faint); }

  footer{ text-align:center; color:var(--faint); font-size:13.5px; padding:44px 22px 56px; }
  footer a{ color:var(--ember-2); text-decoration:none; border-bottom:1px solid transparent; }
  footer a:hover{ border-color:var(--ember-2); }

  /* ---- entrance ---- */
  .reveal{ opacity:0; transform:translateY(14px); animation:rise .8s cubic-bezier(.2,.7,.2,1) forwards; }
  @keyframes rise{ to{ opacity:1; transform:none; } }
  .d1{ animation-delay:.05s } .d2{ animation-delay:.15s } .d3{ animation-delay:.28s }
  .d4{ animation-delay:.42s } .d5{ animation-delay:.55s }
  @media (prefers-reduced-motion: reduce){
    .reveal{ animation:none; opacity:1; transform:none; }
    .bar{ transition:none; } .bar.grinding{ animation:none; }
  }
  @media (max-width:560px){
    .wordmark{ font-size:46px; } .mark{ width:44px; height:44px; } header{ padding:52px 0 20px; }
    body{ font-size:16px; }
    .modes button{ padding:11px 13px; letter-spacing:.12em; }
    .run .share, .lane-o{ margin-left:0; }
    .race-head .slab-title{ width:100%; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <p class="kicker reveal d1">Proof-carrying &middot; algorithm-first compiler</p>
    <div class="lockup reveal d2">
      <svg class="mark" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M8 3 V21 M8 3 L17 7 L8 11 M8 11 L18 21" fill="none" stroke-width="2.1"
              stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <h1 class="wordmark">RUNE</h1>
    </div>
    <p class="tagline reveal d3">You describe the algorithm. The compiler chooses the
      implementation, <b>and proves it correct.</b></p>
    <p class="raido reveal d4"><span class="g">&#5809;</span>Raid&#333; &middot; the rune of the
      journey, the choosing of a path.</p>
  </header>

  <main>
    <div class="modes reveal d5" role="tablist" aria-label="Mode">
      <button role="tab" id="tab-race" aria-controls="mode-race" aria-selected="true">Compile &amp; race</button>
      <button role="tab" id="tab-judge" aria-controls="mode-judge" aria-selected="false">Judge my solution</button>
    </div>

    <section id="mode-race" role="tabpanel" aria-labelledby="tab-race">
      <div class="examples">
        <button data-ex="kadane">Max subarray</button>
        <button data-ex="topk">Top&#8209;K frequent</button>
        <button data-ex="path">Shortest path</button>
        <button data-ex="bad">Rejected example</button>
      </div>
      <div class="slab">
        <label for="prog">Program &middot; say what you want</label>
        <textarea id="prog" spellcheck="false"></textarea>
      </div>
      <div class="slab">
        <label for="data">Sample data &middot; optional Python literal, to actually run it</label>
        <textarea id="data" spellcheck="false"></textarea>
      </div>
      <div class="run">
        <button id="go" class="primary" disabled>Compile</button>
        <span class="status" data-status></span>
        <button class="ghost share" type="button">Copy link</button>
      </div>
      <div class="slab" id="out">
        <div class="verdict" id="verdict" aria-live="polite"></div>
        <div class="body" id="body"></div>
      </div>

      <section class="slab" id="race" aria-labelledby="race-h" hidden>
        <div class="race-head">
          <h2 class="slab-title" id="race-h">The race</h2>
          <div class="sizes" id="sizes" role="group" aria-label="Input size"></div>
          <button id="race-go" class="primary small" disabled>Start the race</button>
          <button class="ghost stop" type="button" hidden>Stop</button>
        </div>
        <p class="lede race-intro" id="race-intro"></p>
        <div class="lanes" id="lanes"></div>
        <div class="seal" id="seal" aria-live="polite"></div>
        <div id="duel"></div>
        <p class="caption" id="caption"></p>
      </section>
    </section>

    <section id="mode-judge" role="tabpanel" aria-labelledby="tab-judge" hidden>
      <div class="examples">
        <button data-jx="kadane">Buggy max subarray</button>
        <button data-jx="topk">Top&#8209;K, keys only</button>
        <button data-jx="path">BFS on a weighted graph</button>
      </div>
      <div class="slab">
        <label for="intent">Intent &middot; what the function must do, in Rune</label>
        <textarea id="intent" spellcheck="false"></textarea>
      </div>
      <div class="slab">
        <label for="code">Your solution &middot; Python, the last def is judged</label>
        <textarea id="code" spellcheck="false"></textarea>
      </div>
      <div class="run">
        <button id="judge" class="primary" disabled>Judge</button>
        <span class="status" data-status></span>
        <button class="ghost stop" type="button" hidden>Stop</button>
        <button class="ghost share" type="button">Copy link</button>
      </div>
      <div class="slab" id="jout" hidden>
        <div class="verdict" id="jverdict" aria-live="polite"></div>
        <div class="body" id="jbody"></div>
      </div>
    </section>

    <section class="slab pyuse" aria-labelledby="py-h">
      <h2 class="slab-title" id="py-h">Use it from Python</h2>
<pre><code>pip install git+https://github.com/tharun99856/rune

import rune
r = rune.run("MAXIMIZE SUM OVER CONTIGUOUS nums", nums=prices)
r.value   <span class="c"># the answer</span>
r.plan    <span class="c"># KADANE(maximize), and why it was chosen</span>

rune.check(my_solution, "MAXIMIZE SUM OVER CONTIGUOUS nums")
          <span class="c"># judges any implementation; shrinks the failure</span></code></pre>
    </section>
  </main>
</div>
<footer>
  Rune runs entirely in your browser via <a href="https://pyodide.org">Pyodide</a>. No server, no install.
  &nbsp;&middot;&nbsp; <a href="https://github.com/tharun99856/rune">source &amp; the story on GitHub</a>
</footer>

<script>
const EXAMPLES = {
  kadane: { prog: "MAXIMIZE SUM OVER CONTIGUOUS nums", data: "[-2, 1, -3, 4, -1, 2, 1, -5, 4]" },
  topk:   { prog: "GROUP nums BY value\nCOUNT EACH group\nORDER BY count DESC\nTAKE 3", data: "[1, 1, 1, 2, 2, 3, 4, 4, 4, 4]" },
  path:   { prog: "EXPLORE graph FROM a",
            data: '{"a": [["b", 5], ["c", 1]], "b": [["d", 1]], "c": [["b", 1], ["d", 10]], "d": []}' },
  bad:    { prog: "FILTER nums WHERE age > 18", data: "[1, 2, 3]" },
};
const JUDGE_EXAMPLES = {
  kadane: { intent: "MAXIMIZE SUM OVER CONTIGUOUS nums",
            code: "def max_subarray(nums):\n    best = cur = 0\n    for x in nums:\n        cur = max(x, cur + x)\n        best = max(best, cur)\n    return best\n" },
  topk:   { intent: "GROUP nums BY value\nCOUNT EACH group\nORDER BY count DESC\nTAKE 2",
            code: "from collections import Counter\n\ndef top_k_frequent(nums):\n    return [key for key, _ in Counter(nums).most_common(2)]\n" },
  path:   { intent: "EXPLORE graph FROM a",
            code: "from collections import deque\n\ndef shortest(graph, start):\n    # BFS: counts hops and ignores the weights\n    dist = {start: 0}\n    queue = deque([start])\n    while queue:\n        node = queue.popleft()\n        for nxt, _weight in graph.get(node, []):\n            if nxt not in dist:\n                dist[nxt] = dist[node] + 1\n                queue.append(nxt)\n    return dist\n" },
};
// Race sizes, fixed after measuring the literal plan in Pyodide (Task 4, Step 5).
const SIZES = { kadane: [1000, 2000, 4000], topk: [50000, 200000, 500000] };
const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtMs = ms => ms < 1 ? ms.toFixed(2) + " ms" : ms < 1000 ? ms.toFixed(1) + " ms" : (ms / 1000).toFixed(2) + " s";
const fmtX = x => (x >= 100 ? Math.round(x).toLocaleString("en-US") : x >= 10 ? String(Math.round(x)) : x.toFixed(1)) + "×";
const fmtN = n => n >= 1000 ? (n / 1000).toLocaleString("en-US") + "K" : String(n);

let mode = "race", raceKind = "none", raceSize = null, ready = false, busy = false;

/* ---------------- worker ---------------- */
let worker = null, nextId = 1;
const pending = new Map();

function setStatus(text) { document.querySelectorAll("[data-status]").forEach(el => el.textContent = text); }
function syncButtons() { ["go", "race-go", "judge"].forEach(id => $(id).disabled = !ready || busy); }
function setBusy(on, stopBtn) { busy = on; syncButtons(); if (stopBtn) stopBtn.hidden = !on; }

function ask(type, fields = {}, onLane = null) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject, onLane });
    worker.postMessage({ id, type, ...fields });
  });
}

function startWorker() {
  ready = false; syncButtons();
  worker = new Worker("worker.js");
  worker.onmessage = e => {
    const m = e.data, p = pending.get(m.id);
    if (!p) return;
    if (m.type === "lane") { if (p.onLane) p.onLane(JSON.parse(m.lane)); return; }
    pending.delete(m.id);
    if (m.type === "error") p.reject(new Error(m.message)); else p.resolve(m.payload);
  };
  worker.onerror = e => setStatus("The compiler failed to start: " + (e.message || "unknown error"));
  return ask("boot").then(() => {
    ready = true; syncButtons();
    setStatus("Ready. Running the real Rune optimizer.");
  }).catch(e => { if (e.message !== "stopped") setStatus("Failed to load: " + e.message); });
}

function stopWorker() {
  worker.terminate();
  for (const p of pending.values()) p.reject(new Error("stopped"));
  pending.clear();
  busy = false;
  document.querySelectorAll(".stop").forEach(b => b.hidden = true);
  setStatus("Stopped. Restarting the compiler…");
  startWorker();
}
document.querySelectorAll(".stop").forEach(b => b.onclick = stopWorker);

/* ---------------- modes ---------------- */
function setMode(m) {
  mode = m;
  $("mode-race").hidden = m !== "race";
  $("mode-judge").hidden = m !== "judge";
  $("tab-race").setAttribute("aria-selected", String(m === "race"));
  $("tab-judge").setAttribute("aria-selected", String(m === "judge"));
}
$("tab-race").onclick = () => setMode("race");
$("tab-judge").onclick = () => setMode("judge");

/* ---------------- compile ---------------- */
function setExample(k) {
  $("prog").value = EXAMPLES[k].prog; $("data").value = EXAMPLES[k].data;
  $("out").style.display = "none"; $("race").hidden = true;
}
document.querySelectorAll("[data-ex]").forEach(b => b.onclick = () => setExample(b.dataset.ex));
$("prog").addEventListener("input", () => { $("race").hidden = true; });

function render(res) {
  const out = $("out"), verdict = $("verdict"), body = $("body");
  out.style.display = "block";
  if (!res.ok) {
    verdict.className = "verdict bad";
    verdict.textContent = "✗  Rejected · not a valid Rune program";
    body.innerHTML = '<div class="err">' + esc(res.error) + '</div>' +
      '<p class="lede" style="margin:14px 0 0">That is the point. The compiler is the source of truth; it will not silently accept a program it cannot understand.</p>';
    return;
  }
  verdict.className = "verdict ok";
  verdict.textContent = "✓  Valid · the compiler understands this";
  let html = "";
  if (res.choices.length === 0) {
    html += '<p class="lede">No rewrite needed; this is already the direct plan.</p>';
  } else {
    html += '<p class="lede">The compiler recognized the intent and chose an algorithm:</p>';
    for (const c of res.choices) {
      html += '<div class="choice"><div class="lo">' + esc(c.before) + '</div>' +
              '<div class="hi">→ ' + esc(c.after) + '</div>' +
              '<div class="why">' + esc(c.reason) + '</div></div>';
    }
  }
  if (res.data_error) { html += '<div class="err">' + esc(res.data_error) + '</div>'; }
  else if (res.result !== null && res.result !== undefined) {
    html += '<p class="lede" style="margin:4px 0 8px">Result on your data:</p>';
    html += '<div class="result">' + esc(res.result) + '</div>';
  }
  body.innerHTML = html;
}

$("go").onclick = async () => {
  setBusy(true, null);
  try {
    const res = await ask("analyze", { src: $("prog").value, data: $("data").value });
    render(res);
    setupRace(res.ok ? res.race_kind : "none");
  } catch (e) {
    if (e.message !== "stopped") setStatus("Error: " + e.message);
  } finally { setBusy(false, null); }
};

/* ---------------- the race ---------------- */
const laneEl = role => $("lanes").querySelector('[data-role="' + role + '"]');

function markSize() {
  $("sizes").querySelectorAll(".chip").forEach(c =>
    c.setAttribute("aria-pressed", String(Number(c.dataset.n) === raceSize)));
}

function setupRace(kind) {
  raceKind = kind;
  $("race").hidden = kind === "none";
  if (kind === "none") return;
  $("lanes").innerHTML = ""; $("seal").textContent = ""; $("seal").className = "seal";
  $("caption").textContent = ""; $("duel").innerHTML = "";
  const sizes = SIZES[kind] || [];
  $("sizes").innerHTML = sizes.map(n =>
    '<button type="button" class="chip" data-n="' + n + '" aria-pressed="false">' + fmtN(n) + '</button>').join("");
  $("sizes").hidden = sizes.length === 0;
  $("sizes").querySelectorAll(".chip").forEach(c => c.onclick = () => { raceSize = Number(c.dataset.n); markSize(); });
  raceSize = sizes.length ? sizes[Math.min(1, sizes.length - 1)] : null;
  markSize();
  const duel = kind === "duel";
  $("race-h").textContent = duel ? "The duel" : "The race";
  $("race-go").textContent = duel ? "Start the duel" : "Start the race";
  $("race-intro").textContent = duel
    ? "Same graph, two algorithms. Rune picked one from the data; see what the other would have answered."
    : "Your program run exactly as written, against the plan Rune chose. Python measures both and compares the answers.";
}

function buildLanes(kind) {
  const names = kind === "duel"
    ? { baseline: "The other algorithm", rune: "Rune's choice" }
    : { baseline: "As written", rune: "Rune chose" };
  $("lanes").innerHTML = ["baseline", "rune"].map(role =>
    '<div class="lane ' + role + '" data-role="' + role + '">' +
      '<div class="lane-top"><span class="lane-name">' + names[role] + '</span>' +
      '<span class="lane-plan"></span><span class="lane-o"></span></div>' +
      '<div class="track"><div class="bar grinding"></div></div>' +
      '<div class="lane-foot"><span class="clock" aria-hidden="true">' + (REDUCED ? "running…" : "0.00 ms") + '</span>' +
      '<span class="preview"></span></div>' +
    '</div>').join("");
  $("seal").textContent = ""; $("seal").className = "seal";
  $("caption").textContent = ""; $("duel").innerHTML = "";
}

function fillLane(l) {
  const el = laneEl(l.role);
  if (!el) return;
  el.querySelector(".lane-name").textContent = l.name.charAt(0).toUpperCase() + l.name.slice(1);
  el.querySelector(".lane-plan").textContent = l.plan;
  el.querySelector(".lane-o").textContent = l.complexity;
  const clock = el.querySelector(".clock");
  clock.textContent = fmtMs(l.ms);
  clock.removeAttribute("aria-hidden");
  el.querySelector(".preview").textContent = "→ " + l.preview;
  const bar = el.querySelector(".bar");
  bar.classList.remove("grinding");
  bar.style.width = "2px";
}

function renderDuel(r) {
  const [b, ru] = r.lanes;
  const fmtD = v => v === null || v === undefined ? "unreachable" : String(v);
  let h = '<table class="duel"><thead><tr><th>Node</th><th>' + esc(b.plan) + '</th><th>' +
          esc(ru.plan) + ' · Rune</th></tr></thead><tbody>';
  for (const row of r.rows) {
    const wrong = row.baseline !== row.rune;
    h += '<tr><td>' + esc(row.node) + '</td><td class="' + (wrong ? "wrong" : "") + '">' +
         esc(fmtD(row.baseline)) + '</td><td>' + esc(fmtD(row.rune)) + '</td></tr>';
  }
  $("duel").innerHTML = h + '</tbody></table>';
}

function showReport(r) {
  if (r.error) {
    $("lanes").innerHTML = "";
    $("seal").className = "seal bad"; $("seal").textContent = "✗ " + r.error;
    $("caption").textContent = r.caption || "";
    return;
  }
  r.lanes.forEach(fillLane);
  const max = Math.max(...r.lanes.map(l => l.ms), 1e-9);
  requestAnimationFrame(() => r.lanes.forEach(l => {
    laneEl(l.role).querySelector(".bar").style.width = "max(2px, " + (l.ms / max * 100).toFixed(2) + "%)";
  }));
  const seal = $("seal");
  if (r.kind === "speed") {
    seal.className = "seal " + (r.same ? "ok" : "bad");
    seal.textContent = r.same ? "✓ Same answer · " + fmtX(r.speedup) + " faster"
                              : "✗ The answers differ (that is a bug; please report it)";
  } else {
    const wrong = r.mismatches.length, other = r.lanes[0].plan;
    seal.className = "seal ok";
    seal.textContent = wrong
      ? "✓ Rune's pick is right · " + other + " would be wrong on " + wrong + " node" + (wrong === 1 ? "" : "s")
      : "✓ Both agree on this graph";
    renderDuel(r);
  }
  $("caption").textContent = r.caption;
}

$("race-go").onclick = async () => {
  const kind = raceKind, stopBtn = $("race").querySelector(".stop");
  buildLanes(kind);
  const running = new Set(["baseline", "rune"]);
  const t0 = performance.now();
  let raf = 0;
  const tick = () => {
    const ms = performance.now() - t0;
    running.forEach(role => { const el = laneEl(role); if (el) el.querySelector(".clock").textContent = fmtMs(ms); });
    raf = requestAnimationFrame(tick);
  };
  if (!REDUCED) raf = requestAnimationFrame(tick);
  setBusy(true, stopBtn);
  setStatus(kind === "duel" ? "Running the duel…" : "Racing…");
  try {
    const report = await ask("race",
      { src: $("prog").value, n: raceSize, data: kind === "duel" ? $("data").value : "" },
      lane => { running.delete(lane.role); fillLane(lane); });
    running.clear();
    showReport(report);
    setStatus("Ready. Running the real Rune optimizer.");
  } catch (e) {
    if (e.message !== "stopped") { $("seal").className = "seal bad"; $("seal").textContent = "✗ " + e.message; }
  } finally {
    running.clear(); cancelAnimationFrame(raf); setBusy(false, stopBtn);
  }
};

/* ---------------- judge ---------------- */
function setJudgeExample(k) {
  $("intent").value = JUDGE_EXAMPLES[k].intent; $("code").value = JUDGE_EXAMPLES[k].code;
  $("jout").hidden = true;
}
document.querySelectorAll("[data-jx]").forEach(b => b.onclick = () => setJudgeExample(b.dataset.jx));

function renderJudge(r) {
  $("jout").hidden = false;
  const v = $("jverdict"), b = $("jbody");
  if (r.error) {
    v.className = "verdict bad"; v.textContent = "✗  Couldn't judge this";
    b.innerHTML = '<div class="err">' + esc(r.error) + '</div>';
    return;
  }
  if (r.passed) {
    v.className = "verdict ok"; v.textContent = "✓  Passed " + r.cases + " cases";
    b.innerHTML = '<p class="lede">Rune checked <code>' + esc(r.function) + '</code> against the intent run exactly as written, on ' +
      r.cases + ' inputs: hand-picked edge cases first, then random ones (seed 0). Shape: ' + esc(r.shape) + '.</p>';
    return;
  }
  v.className = "verdict bad";
  v.textContent = r.raised ? "✗  Your function crashed" : "✗  Wrong answer found";
  const shrunk = r.original_size > r.shrunk_size ? ", shrunk from " + r.original_size + " " + r.unit : "";
  b.innerHTML =
    '<div class="fact"><div class="lo">Smallest input that breaks it</div><div class="hi">' + esc(r.input) + '</div></div>' +
    '<div class="fact"><div class="lo">The intent says</div><div class="hi ok">' + esc(r.expected) + '</div></div>' +
    '<div class="fact"><div class="lo">' + (r.raised ? "Your function raised" : "You returned") + '</div>' +
    '<div class="hi bad">' + esc(r.raised || r.got) + '</div></div>' +
    '<p class="lede">Found on case ' + r.failing_case + shrunk + '. The intent\'s answer comes from the plan run as written, ' +
    'before any optimization, so the judge does not depend on the optimizer being right.</p>';
}

$("judge").onclick = async () => {
  const stopBtn = $("mode-judge").querySelector(".stop");
  setBusy(true, stopBtn);
  setStatus("Judging…");
  try {
    renderJudge(await ask("check", { src: $("intent").value, code: $("code").value }));
    setStatus("Ready. Running the real Rune optimizer.");
  } catch (e) {
    if (e.message !== "stopped") renderJudge({ error: e.message });
  } finally { setBusy(false, stopBtn); }
};

/* ---------------- share links ---------------- */
function b64e(s) {
  const bytes = new TextEncoder().encode(s);
  let bin = "";
  for (const byte of bytes) bin += String.fromCharCode(byte);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function b64d(s) {
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/"));
  return new TextDecoder().decode(Uint8Array.from(bin, c => c.charCodeAt(0)));
}
function shareUrl() {
  const parts = ["m=" + mode];
  if (mode === "race") parts.push("p=" + b64e($("prog").value), "d=" + b64e($("data").value));
  else parts.push("p=" + b64e($("intent").value), "c=" + b64e($("code").value));
  return location.origin + location.pathname + "#" + parts.join("&");
}
function flash(btn, text) {
  const was = btn.dataset.label || btn.textContent;
  btn.dataset.label = was; btn.textContent = text;
  setTimeout(() => { btn.textContent = was; }, 2000);
}
document.querySelectorAll(".share").forEach(btn => btn.onclick = async () => {
  const url = shareUrl();
  if (url.length > 8000) { flash(btn, "Too long to share"); return; }
  history.replaceState(null, "", url);
  try { await navigator.clipboard.writeText(url); flash(btn, "Link copied"); }
  catch { flash(btn, "Link is in the address bar"); }
});
function restoreFromHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (!h.has("p")) return;
  try {
    if (h.get("m") === "judge") {
      $("intent").value = b64d(h.get("p")); $("code").value = h.has("c") ? b64d(h.get("c")) : "";
      setMode("judge");
    } else {
      $("prog").value = b64d(h.get("p")); $("data").value = h.has("d") ? b64d(h.get("d")) : "";
      setMode("race");
    }
  } catch { /* a mangled link just leaves the defaults in place */ }
}

/* ---------------- start ---------------- */
setExample("kadane");
setJudgeExample("kadane");
restoreFromHash();
setStatus("Kindling the compiler (Python, in a background worker)…");
startWorker();
</script>
</body>
</html>
```

- [ ] **Step 3: Add a static-server preview config**

Read `C:\Users\tharu\portfolio-new\.claude\launch.json` if it exists and add this entry to its `configurations` array (create the file with this content if it does not exist):

```json
{
  "version": "0.0.1",
  "configurations": [
    {
      "name": "rune-playground",
      "runtimeExecutable": "python",
      "runtimeArgs": ["-m", "http.server", "8765", "--directory", "C:/Users/tharu/rune"],
      "port": 8765
    }
  ]
}
```

Start it with `preview_start` (name `rune-playground`) and open `http://localhost:8765/`.

- [ ] **Step 4: Verify every interaction in the built-in browser (desktop)**

Check each, reading page text (`get_page_text` / `find`) and console errors (`read_console_messages`, `onlyErrors: true`):

1. Status reaches "Ready. Running the real Rune optimizer." and Compile enables.
2. Max subarray → Compile → valid verdict with KADANE; the race slab appears with chips 1K / 2K / 4K, 2K selected.
3. Start the race → stopwatches tick, the Rune lane finishes first, seal reads "✓ Same answer · N× faster", bars drawn to scale, caption mentions O(n²) → O(n).
4. Top-K frequent → Compile → Start the race → "✓ Same answer"; the caption names the shared GROUP+COUNT steps and their time.
5. Shortest path → Compile → Start the duel → seal "✓ Rune's pick is right · BFS would be wrong on 2 nodes"; table rows b and d struck through.
6. Edit the data to `{"a": [["b", 1]], "b": [["c", 1]], "c": []}` → Compile → duel → "✓ Both agree on this graph", Rune lane "Rune chose BFS".
7. Rejected example → Compile → rejected verdict, no race slab.
8. Judge tab → Buggy max subarray → Judge → "✗ Wrong answer found"; smallest input `[-1]`, the intent says `-1`, you returned `0`.
9. Top-K, keys only → Judge → "✓ Passed 300 cases".
10. BFS on a weighted graph → Judge → "✗ Wrong answer found" with a small graph.
11. Replace the code with `def f(nums):\n    while True:\n        pass` → Judge → Stop appears → click Stop → status "Stopped. Restarting the compiler…" then "Ready…"; Judge works again.
12. Max subarray at 4K → Start → click Stop mid-race → recovers the same way.
13. Copy link in each mode → open the copied URL in a new tab → the same program/data (or intent/code) and mode are restored, nothing auto-runs.
14. No console errors.

- [ ] **Step 5: Fix the race sizes from Pyodide measurements**

In the browser, race Max subarray at 4K and read the "As written" time. Then temporarily add `8000` to `SIZES.kadane`, race at 8K, and read it. Keep 8K only if that lane finished in ≤ 8 s; otherwise remove it again. Race Top-K at 500K: if the page becomes unresponsive or the run exceeds 8 s in total, replace 500000 with 300000. Record the measured times in the commit message.

- [ ] **Step 6: Verify at phone width**

`resize_window` preset `mobile`, reload, wait for Ready, then repeat checks 3, 5 and 8. Expect no horizontal scroll (`document.documentElement.scrollWidth <= innerWidth` via `javascript_tool`), lanes readable, chips wrapping. Reset with preset `desktop`.

- [ ] **Step 7: Commit**

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1
git add worker.js index.html
git commit -m "feat(playground): the race, the duel, judge-my-solution, share links; Python moves to a worker

Measured in Pyodide on the dev laptop: <fill with the Step 5 times>.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

(The commit message's measured times come from Step 5; write the real numbers, never an estimate.)

---

### Task 5: Packaging, PyPI workflow, README, decisions

**Files:**
- Modify: `pyproject.toml`
- Create: `.github/workflows/publish.yml`
- Modify: `README.md`
- Modify: `docs/language/decisions/DECISIONS.md` (append)
- Create: `docs/language/primitives/candidates/host-parameter-binding.md`

**Interfaces:**
- Consumes: the public API from Tasks 1–3 (examples in the README must run as written).
- Produces: version `0.2.0`; a workflow named `publish` with environment `pypi`.

- [ ] **Step 1: Bump the version and setuptools floor in `pyproject.toml`**

Change `requires = ["setuptools>=61.0"]` to `requires = ["setuptools>=77.0"]` (the SPDX string `license = "MIT"` needs setuptools 77+), and `version = "0.1.0"` to `version = "0.2.0"`.

- [ ] **Step 2: Create `.github/workflows/publish.yml`**

```yaml
name: publish

# Publishes to PyPI when a GitHub release is published. Uses PyPI trusted
# publishing (OIDC): no API token is stored anywhere. One-time setup is done
# by the owner on pypi.org (pending publisher: project rune-lang, repository
# tharun99856/rune, workflow publish.yml, environment pypi).
on:
  release:
    types: [published]

jobs:
  pypi:
    runs-on: ubuntu-latest
    environment: pypi
    permissions:
      id-token: write
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Build sdist and wheel
        run: |
          python -m pip install --upgrade build
          python -m build

      - name: Publish to PyPI
        uses: pypa/gh-action-pypi-publish@release/v1
```

- [ ] **Step 3: Check that the package builds**

Run:
```bash
cd /c/Users/tharu/rune && python -m pip wheel . --no-deps -w "C:/Users/tharu/AppData/Local/Temp/claude/s/600433441513/scratchpad/wheel" -q && ls "C:/Users/tharu/AppData/Local/Temp/claude/s/600433441513/scratchpad/wheel"
```
Expected: `rune_lang-0.2.0-py3-none-any.whl`. Then confirm the new modules are inside:
```bash
python -c "import zipfile,glob; z=zipfile.ZipFile(glob.glob('C:/Users/tharu/AppData/Local/Temp/claude/s/600433441513/scratchpad/wheel/*.whl')[0]); print(sorted(n for n in z.namelist() if n.startswith('rune/')))"
```
Expected: the list includes `rune/api.py`, `rune/race.py`, `rune/judge.py`.

- [ ] **Step 4: Update `README.md`**

4a. Replace the hero image source `assets/og.png` with `https://raw.githubusercontent.com/tharun99856/rune/main/assets/og.png` (PyPI renders the README and cannot resolve relative paths).

4b. Replace the line starting `**▶ Try it in your browser:` and its continuation line with:

```markdown
**▶ Try it in your browser: https://tharun99856.github.io/rune/** — race the
program you wrote against the plan Rune chose, or let Rune judge your own
solution. The real optimizer, running as Python via Pyodide, no install.
```

4c. Insert these two sections immediately before `## The one thing that makes Rune Rune`:

````markdown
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

Install from GitHub: `pip install git+https://github.com/tharun99856/rune`.

## Rune judges your code

Write the intent once. Rune checks any implementation of it (yours, a
classmate's, a model's) against the program run exactly as written, on
hundreds of generated inputs, and shrinks the first failure to the smallest
input that still breaks it:

```python
def max_subarray(nums):
    best = cur = 0                   # the classic bug
    for x in nums:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best

print(rune.check(max_subarray, "MAXIMIZE SUM OVER CONTIGUOUS nums"))
# ✗ fails on [-1]: you returned 0, the intent says -1 (case 2)
```

`assert rune.check(...)` works in pytest. Three shapes are supported: best
contiguous sum, frequency ranking (top-k; any valid tie order passes), and
shortest distances. Anything else raises `rune.UnsupportedShape`, never a
silent pass. The playground's **Judge my solution** tab does this in your
browser.
````

4d. Run both README examples and paste the real output over the commented lines if anything differs:
```bash
cd /c/Users/tharu/rune && python -c "
import rune
top = rune.compile('GROUP nums BY value\nCOUNT EACH group\nORDER BY count DESC\nTAKE 2')
print(top.inputs); print(top.explain()); print(top(nums=[1,1,1,2,2,3,4,4,4,4]).value)
def max_subarray(nums):
    best = cur = 0
    for x in nums:
        cur = max(x, cur + x); best = max(best, cur)
    return best
print(rune.check(max_subarray, 'MAXIMIZE SUM OVER CONTIGUOUS nums'))
"
```

4e. In `## Status`, replace `115 tests,` with the current count from `python -m pytest -q | tail -1` (e.g. `170 tests,`).

- [ ] **Step 5: Append three ADRs to `docs/language/decisions/DECISIONS.md`**

```markdown

---

## The embed API borrows from regex and SQL; proof is opt-in

**Category:** Architecture (API)
**Status:** Accepted — 2026-12-31, the owner's call ("use Rune from Python, the way you'd use SQL — think deeper")
**Revisit:** If a second host language gets an embedding, or if proving every call becomes cheap.
**Maintenance Cost:** Low — a thin layer over parse/optimize/run (`rune/api.py`).

**Decision:** `rune.compile(source)` returns a reusable program (regex's
compile-once, run-many, with a 128-entry cache like `re`). Its one input binds
by name, like a SQL parameter; `explain()` is EXPLAIN. Results are plain
Python and carry their plan. `prove=True` (or `RUNE_PROVE=1`) also runs the
literal plan and raises `ProofError` on any difference.

**Reason:** SQL is the right analogy for "declare it, the engine picks the
plan", and the wrong one for everything else: SQL data lives in a server,
SQL's predicates are open, and SQL's planner is trusted rather than checked.
Rune's data lives in the caller's memory, its vocabulary is closed, and its
plans can be checked. The closest real relative is RE2 — a closed language
that gives up backreferences to guarantee linear time, as Rune gives up
predicates to keep its choices provable.

**Trade-offs:** Proof is off by default because a proof costs exactly the
slow plan the optimizer avoids; defaulting it on would make Rune slower than
the naive code. SQL-style placeholders were not added (see
`primitives/candidates/host-parameter-binding.md`).

---

## The judge's oracle is the literal plan

**Category:** Architecture (verification)
**Status:** Accepted — 2026-12-31
**Revisit:** If a supported shape's literal plan becomes too slow for small generated inputs.
**Maintenance Cost:** Medium — one input generator, acceptance rule and shrinker per shape (`rune/judge.py`).

**Decision:** `rune.check(fn, source)` compares `fn` against the program run
exactly as written, never the optimized plan, on hand-picked edge cases then
seeded random inputs, and shrinks the first failure. Three shapes only: best
contiguous sum, frequency ranking, shortest distances. Others raise
`UnsupportedShape`.

**Reason:** The literal plan is obviously correct; the optimized plan is
correct because it was checked against the literal one. Judging against the
literal plan keeps the judge independent of the optimizer. Frequency ranking
accepts any valid tie order, because a correct solution that breaks ties
differently is still correct.

**Trade-offs:** No in-process timeout (Python cannot stop a running
function); the browser can, by terminating its worker.

---

## Race timings come from Python; Top-K is raced step-only

**Category:** Architecture (honesty)
**Status:** Accepted — 2026-12-31
**Revisit:** Never for the first half. The second half if Top-K gains a whole-pipeline win.
**Maintenance Cost:** Low (`rune/race.py`).

**Decision:** Every time on the playground is `time.perf_counter` inside the
Python run; the page only animates and then shows Python's number. Top-K races
only the rewritten ORDER+TAKE step, with the shared GROUP+COUNT run once and
reported; shortest path is a correctness duel, not a speed race.

**Reason:** Same finding as the complexity report: over the whole pipeline the
Top-K rewrite is ~1.0–1.4x, because GROUP+COUNT dominates; the step alone is
~1.4–2.4x (measured 2026-12-31). Racing the whole pipeline would show a
near-tie and mislead; racing the step without saying so would oversell it.
The caption says which.
```

- [ ] **Step 6: Create `docs/language/primitives/candidates/host-parameter-binding.md`**

```markdown
# Candidate: binding host values into a program (naming undecided — NOT "$1")

**Status:** Logged, not under investigation. One source of pressure, and it is
not problem evidence. `[reasoned]`

**Why is this being considered?**
The embed API (`rune.compile`, 2026-12-31) binds the program's one input by
name, like a SQL parameter. SQL also has placeholders inside the query
(`WHERE id = $1`). The Rune equivalent would let a host value replace an
identifier such as the start node in `EXPLORE graph FROM start`.

**Problems requiring it:** None from the atlas. The pressure comes from
embedding ergonomics (one shortest-path program reused for many start
nodes), not from a DSA problem.

**Why it is not built:** In `EXPLORE graph FROM start`, `start` is a node
name. Letting a Python value replace it changes what existing programs mean
(a graph with a node literally called `start`). That is a semantics change,
which by `CLAUDE.md` needs repeated, independent, verified pressure first.

**Alternative syntaxes considered:** none, on purpose: capability before
syntax.

**Future work:** If embedded use keeps asking for it, test whether the
current grammar already covers it (compile one program per start node is
cheap and cached), then whether it can be a compile-side rewrite, before any
new form.
```

- [ ] **Step 7: Run the full suite and commit**

Run: `python -m pytest -q`
Expected: all pass.

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1
git add pyproject.toml .github/workflows/publish.yml README.md docs/language/decisions/DECISIONS.md docs/language/primitives/candidates/host-parameter-binding.md docs/superpowers
git commit -m "docs+release: README for embed and judge, three ADRs, PyPI trusted-publishing workflow, v0.2.0

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Launch kit — preview card, screenshots, post draft

**Files:**
- Create: `assets/og.html`
- Replace: `assets/og.png`
- Outside the repo: screenshots in `C:\Users\tharu\rune-launch\`

**Interfaces:**
- Consumes: the speedup the live playground showed for Max subarray at 4K in Task 4 Step 5 (call it `X`, rounded down to the nearest 10 with a thousands separator, e.g. `1,750×`), and the playground itself.
- Produces: `assets/og.png` 1200×630; screenshot files; the post text (in chat only).

- [ ] **Step 1: Write `assets/og.html`**

Replace `{{SPEEDUP}}` with `X` before rendering (the only substitution; it is a measured number from Task 4).

```html
<!doctype html>
<html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Spectral:ital,wght@0,400;1,400&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
  *{ box-sizing:border-box; margin:0; }
  body{ width:1200px; height:630px; background:#16120d; color:#ece3d2; font-family:'Spectral',serif;
        position:relative; overflow:hidden; }
  body::after{ content:""; position:absolute; left:50%; top:-220px; width:1100px; height:620px; transform:translateX(-50%);
               background:radial-gradient(ellipse at center, rgba(209,89,47,.18), transparent 62%); }
  .in{ position:relative; z-index:1; padding:64px 80px; }
  .lock{ display:flex; align-items:center; gap:18px; }
  .lock svg{ width:52px; height:52px; }
  .word{ font-family:'Cinzel',serif; font-weight:700; font-size:58px; letter-spacing:.14em; }
  .tag{ font-size:30px; margin-top:22px; max-width:900px; }
  .tag b{ color:#e2895d; font-style:italic; font-weight:400; }
  .lanes{ margin-top:46px; display:grid; gap:20px; }
  .row{ display:grid; grid-template-columns:190px 1fr 150px; align-items:center; gap:18px;
        font-family:'JetBrains Mono',monospace; font-size:20px; }
  .name{ font-family:'Cinzel',serif; font-weight:600; font-size:20px; letter-spacing:.06em; }
  .track{ height:22px; background:#100c08; border:1px solid #3a2e21; border-radius:3px; overflow:hidden; }
  .bar{ height:100%; }
  .slow .bar{ width:100%; background:#8a7a62; } .fast .bar{ width:3px; background:#d1592f; }
  .fast .name{ color:#e2895d; }
  .t{ text-align:right; color:#9c8f79; }
  .seal{ margin-top:34px; font-family:'Cinzel',serif; font-weight:700; font-size:40px; color:#9aa76c; letter-spacing:.03em; }
  .url{ position:absolute; right:80px; bottom:52px; z-index:1; font-family:'JetBrains Mono',monospace; font-size:18px; color:#6f6455; }
</style></head>
<body><div class="in">
  <div class="lock">
    <svg viewBox="0 0 24 24"><path d="M8 3 V21 M8 3 L17 7 L8 11 M8 11 L18 21" fill="none" stroke="#d1592f" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>
    <div class="word">RUNE</div>
  </div>
  <p class="tag">You describe the algorithm. The compiler chooses it, <b>races it, and proves it.</b></p>
  <div class="lanes">
    <div class="row slow"><span class="name">As written</span><div class="track"><div class="bar"></div></div><span class="t">O(n²)</span></div>
    <div class="row fast"><span class="name">Rune chose</span><div class="track"><div class="bar"></div></div><span class="t">O(n)</span></div>
  </div>
  <p class="seal">✓ Same answer · {{SPEEDUP}} faster</p>
</div>
<div class="url">tharun99856.github.io/rune</div>
</body></html>
```

- [ ] **Step 2: Render it to `assets/og.png` with headless Edge**

```bash
cd /c/Users/tharu/rune && "/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --window-size=1200,630 --virtual-time-budget=6000 --screenshot="C:\\Users\\tharu\\rune\\assets\\og.png" "file:///C:/Users/tharu/rune/assets/og.html"
python -c "from PIL import Image; im=Image.open('assets/og.png'); print(im.size)"
```
Expected: `(1200, 630)`. Open `assets/og.png` with the Read tool and check: fonts loaded (Cinzel, not a fallback serif), no clipping, the seal shows the real number.

- [ ] **Step 3: Capture the screenshots**

In the built-in browser at `http://localhost:8765/` (desktop size): (a) Max subarray race at 4K, finished, lanes and seal in view; (b) Shortest path duel, table in view; (c) Judge tab, buggy max subarray, the counterexample in view. Each `computer` screenshot result names its saved image file; copy each to `C:\Users\tharu\rune-launch\` as `1-race.jpg`, `2-duel.jpg`, `3-judge.jpg`, and give the user those full paths.

- [ ] **Step 4: Draft the LinkedIn post (in chat, not a file in the repo)**

Write it against these rules: lead with product thinking (a language whose features were frozen on evidence; designed for what makes people depend on a tool), not research jargon; no user counts; never "the AI language" framing; no hype words ("revolutionary", "game-changer"); every number is one measured in this work (the 4K race speedup, 100 problems, 0.56 → 0.15 → 0.02 new concepts per problem); end with the playground link and the GitHub link. Run the draft through the `avoid-ai-writing` skill in detect mode before showing it.

- [ ] **Step 5: Commit the card**

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1
git add assets/og.html assets/og.png
git commit -m "feat(brand): preview card shows the race, rendered from assets/og.html

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Ship (owner-gated)

- [ ] **Step 1: Ask the owner for the OK to push `main`** (this deploys GitHub Pages). Do nothing further without an explicit yes in the conversation.
- [ ] **Step 2: Push and verify live**

```bash
cd /c/Users/tharu/rune && git fetch -q && git status -sb | head -1 && git push origin main
```
Wait ~30 s, open `https://tharun99856.github.io/rune/` in the built-in browser, hard-reload, and repeat Task 4 checks 3, 5 and 8 on the live site. Confirm `https://tharun99856.github.io/rune/assets/og.png` serves the new card.

- [ ] **Step 3: Hand the owner the PyPI steps** (Claude does not touch the owner's PyPI account):
  1. On pypi.org → Account → Publishing → add a pending publisher: project `rune-lang`, owner `tharun99856`, repository `rune`, workflow `publish.yml`, environment `pypi`.
  2. On GitHub → the repo → Settings → Environments → create `pypi`.
  3. On GitHub → Releases → draft a release with tag `v0.2.0` → Publish. The `publish` workflow uploads to PyPI.
- [ ] **Step 4: After the owner confirms the release is on PyPI**, switch the install lines to `pip install rune-lang` in `README.md` ("Use it from Python") and in `index.html` (the `.pyuse` block), run `python -m pytest -q`, commit, and push again only after a new OK.
