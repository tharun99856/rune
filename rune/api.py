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
            f"({_fmt_ms(self.chosen_ms)} vs {_fmt_ms(self.literal_ms)})"
        )


def _fmt_ms(ms):
    return f"{ms * 1000:,.0f} µs" if ms < 1 else f"{ms:,.1f} ms"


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
