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
    assert str(report).startswith("✓ no counterexample in 300 cases")


def test_classic_kadane_bug_shrinks_to_minus_one():
    report = check(buggy_kadane, KADANE)
    assert not report
    assert report.shrunk_input == [-1]
    assert report.expected == -1 and report.got == 0
    assert str(report) == "✗ counterexample [-1]: expected -1, got 0 (case 2)"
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
    assert ": raised ZeroDivisionError" in str(report)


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
