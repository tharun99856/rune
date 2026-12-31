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


def test_proof_text_uses_microseconds_below_a_millisecond():
    text = str(rune.Proof(chosen_ms=0.004, literal_ms=2.5))
    assert "4 µs vs 2.5 ms" in text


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
