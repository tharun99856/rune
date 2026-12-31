"""The Race: the program run exactly as written against the plan Rune chose,
timed by Python, answers compared. Every number the playground shows comes
from here; the page only animates. See DECISIONS.md, "Race timings come from
Python; Top-K is raced step-only".
"""

import random
import time
import tracemalloc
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
    ms: float  # mean per run
    preview: str
    runs: int = 1
    peak_kb: Optional[float] = None  # peak extra memory of one run (Top-K only)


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
    memory_ratio: Optional[float] = None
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


_MIN_TIMED_MS = 30.0
_MAX_RUNS = 100_000  # the time floor, not this cap, normally ends the loop


def _timed(fn, *args):
    """(value, mean ms per run, runs). Fast work is repeated until the total
    passes _MIN_TIMED_MS: browsers round timers (~1 ms in a worker), and one
    0.3 ms run would read as 1 ms -- or 0 -- and skew the speedup."""
    runs = 0
    t0 = time.perf_counter()
    while True:
        value = fn(*args)
        runs += 1
        elapsed = (time.perf_counter() - t0) * 1000
        if elapsed >= _MIN_TIMED_MS or runs >= _MAX_RUNS:
            return value, elapsed / runs, runs


def _peak_kb(fn, *args):
    """Peak extra memory of one run, in KB -- or None if something else is
    already tracing allocations (stopping it would break the caller)."""
    if tracemalloc.is_tracing():
        return None
    tracemalloc.start()
    try:
        fn(*args)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return peak / 1024


def _emit(on_lane, lane):
    if on_lane is not None:
        on_lane(asdict(lane))
    return lane


def _speed_report(n, seed, base_lane, rune_lane, same, caption, memory_ratio=None):
    return RaceReport(
        kind="speed",
        n=n,
        seed=seed,
        lanes=(base_lane, rune_lane),
        same=same,
        speedup=base_lane.ms / max(rune_lane.ms, 1e-6),
        memory_ratio=memory_ratio,
        caption=caption,
    )


def _race_kadane(prog, n, seed, on_lane):
    rng = random.Random(seed)
    data = [rng.randint(-100, 100) for _ in range(n)]

    rune_raw, rune_ms, rune_runs = _timed(run_program, list(prog.plan_steps), data)
    rune_value = to_plain(rune_raw)
    rune_lane = _emit(on_lane, Lane(
        "rune", "Rune chose", describe_plan(prog.plan_steps), "O(n)", rune_ms,
        _preview(rune_value), rune_runs,
    ))
    base_raw, base_ms, base_runs = _timed(run_program, list(prog.steps), data)
    base_value = to_plain(base_raw)
    base_lane = _emit(on_lane, Lane(
        "baseline", "As written", describe_plan(prog.steps), "O(n²)", base_ms,
        _preview(base_value), base_runs,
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
    t0 = time.perf_counter()
    shared = run_program(prefix, data)  # once: it is shared, not raced
    prefix_ms = (time.perf_counter() - t0) * 1000
    literal = [Order(key=topk.key, descending=topk.descending), Take(count=topk.count)]

    rune_raw, rune_ms, rune_runs = _timed(run_program, [topk], shared)
    rune_value = to_plain(rune_raw)
    rune_kb = _peak_kb(run_program, [topk], shared)
    rune_lane = _emit(on_lane, Lane(
        "rune", "Rune chose", describe_step(topk), "O(m log k)", rune_ms,
        _preview(rune_value), rune_runs, rune_kb,
    ))
    base_raw, base_ms, base_runs = _timed(run_program, literal, shared)
    base_value = to_plain(base_raw)
    base_kb = _peak_kb(run_program, literal, shared)
    base_lane = _emit(on_lane, Lane(
        "baseline", "As written", describe_plan(literal), "O(m log m)", base_ms,
        _preview(base_value), base_runs, base_kb,
    ))
    memory_ratio = base_kb / rune_kb if base_kb and rune_kb else None
    speedup = base_ms / max(rune_ms, 1e-6)

    m = len(shared)
    if prefix:
        before = (
            f"The steps before it ({describe_plan(prefix)}) cost the same either way, so they "
            f"ran once, shared ({prefix_ms:,.0f} ms), and only the rewritten step is raced."
        )
    else:
        before = "The raw data feeds the rewritten step directly."
    if speedup >= 1.2:
        timing = f"On time the heap is {speedup:.1f}× faster, a real but modest win."
    else:
        timing = (
            f"On time the difference is small here ({speedup:.2f}×), so the win to look at "
            "is memory."
        )
    if memory_ratio:
        memory = (
            f" At peak, sorting held {base_kb:,.0f} KB extra and the heap {rune_kb:,.1f} KB: "
            f"{memory_ratio:,.0f}× less."
        )
    else:
        memory = ""
    caption = (
        f"{n:,} random integers (seed {seed}); {m:,} rows reach the rewritten step. {before} "
        f"Sorting all {m:,} rows is O(m log m) and holds all of them; a heap of size "
        f"{topk.count} is O(m log k) and holds {topk.count}. {timing}{memory}"
    )
    return _speed_report(
        n, seed, base_lane, rune_lane, base_value == rune_value, caption, memory_ratio
    )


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
        rune_dist, rune_ms, rune_runs = _timed(rune_fn, graph, step.start)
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
        "rune", f"Rune chose {rune}", rune, rune_o, rune_ms, _preview(rune_dist), rune_runs,
    ))
    base_fn, base_o = _ALGORITHMS[baseline]
    base_dist, base_ms, base_runs = _timed(base_fn, graph, step.start)
    base_lane = _emit(on_lane, Lane(
        "baseline", f"if it always used {baseline}", baseline, base_o, base_ms,
        _preview(base_dist), base_runs,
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
