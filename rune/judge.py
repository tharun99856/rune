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
