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


def test_fast_lanes_are_repeated_so_a_coarse_clock_cannot_flatten_them():
    # Browsers round timers inside workers (~1 ms). A lane that runs in 0.3 ms
    # must be timed over many runs and reported as the mean, or it reads as
    # 1 ms (or 0) and the speedup is wrong.
    report = race(KADANE, n=2000)
    baseline, rune_lane = report.lanes
    assert baseline.runs == 1
    assert rune_lane.runs > 1
    assert 0 < rune_lane.ms < 5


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


def test_topk_race_measures_peak_memory_for_both_lanes():
    # Top-K's honest win is memory (a heap of k rows vs sorting all m), so the
    # race measures it instead of leaning on a near-tie in time.
    report = race(TOPK, n=20_000)
    baseline, rune_lane = report.lanes
    assert baseline.peak_kb > rune_lane.peak_kb > 0
    assert report.memory_ratio > 5
    assert "KB" in report.caption


def test_speed_lanes_are_named_for_the_two_plans():
    assert [lane.name for lane in race(KADANE, n=300).lanes] == ["Literal plan", "Optimized plan"]
    assert [lane.name for lane in race(TOPK, n=2_000).lanes] == ["Literal plan", "Optimized plan"]


def test_topk_caption_reports_peak_allocation_per_plan():
    caption = race(TOPK, n=2_000).caption
    assert "Peak allocation: sort +" in caption and "lower)" in caption


def test_time_only_lanes_carry_no_memory_figure():
    baseline, rune_lane = race(KADANE, n=300).lanes
    assert baseline.peak_kb is None and rune_lane.peak_kb is None


def test_weighted_duel_lists_the_nodes_bfs_gets_wrong():
    report = race(EXPLORE)  # no data: the default weighted graph
    assert report.kind == "duel" and not report.same
    assert (report.lanes[0].name, report.lanes[0].plan) == ("Rejected", "BFS")
    assert (report.lanes[1].name, report.lanes[1].plan) == ("Selected", "Dijkstra")
    wrong = {r.node: (r.baseline, r.rune) for r in report.mismatches}
    assert wrong == {"b": (1, 2), "d": (2, 3)}
    assert len(report.rows) == 4


def test_unweighted_duel_agrees_and_rune_picks_bfs():
    graph = {"a": [("b", 1)], "b": [("c", 1)], "c": []}
    report = race(EXPLORE, data=graph)
    assert report.same and report.mismatches == ()
    assert (report.lanes[1].name, report.lanes[1].plan) == ("Selected", "BFS")


def test_negative_edge_duel_uses_bellman_ford():
    graph = {"a": [("b", 4), ("c", 2)], "c": [("b", -3)], "b": [("d", 1)], "d": []}
    report = race(EXPLORE, data=graph)
    assert (report.lanes[0].name, report.lanes[0].plan) == ("Rejected", "Dijkstra")
    assert (report.lanes[1].name, report.lanes[1].plan) == ("Selected", "Bellman-Ford")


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
