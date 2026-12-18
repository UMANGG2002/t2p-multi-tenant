"""The per-case comparison and the run metrics the firm-facing evaluation reports."""

import pytest

from t2p.services.evaluation_scoring import (
    METRIC_DEFINITIONS,
    CaseResult,
    JudgeLineVerdict,
    ResolvedLine,
    compare,
    outcome_of,
    run_metrics,
)


def _line(code: str, quantity: int) -> ResolvedLine:
    return ResolvedLine(service=None, code=code, quantity=quantity)


def test_perfect_match() -> None:
    result = compare(
        expected_codes={"A": 1, "B": 2},
        expected_total=300,
        forbidden_codes=frozenset(),
        max_line_items=None,
        actual_lines=[_line("A", 1), _line("B", 2)],
        actual_total=300,
        error=None,
    )
    assert (result.precision, result.recall, result.quantities_match, result.total_matches) == (1.0, 1.0, True, True)
    assert result.misses == []


def test_wrong_quantity_extra_and_forbidden_lines() -> None:
    result = compare(
        expected_codes={"A": 1, "B": 2},
        expected_total=300,
        forbidden_codes=frozenset({"X"}),
        max_line_items=2,
        actual_lines=[_line("A", 1), _line("B", 3), _line("X", 1)],
        actual_total=999,
        error=None,
    )
    assert result.precision == pytest.approx(1 / 3)
    assert result.recall == pytest.approx(1 / 2)
    assert result.forbidden_hit
    assert {m.kind for m in result.misses} == {"wrong_quantity", "forbidden_line", "too_many_lines", "total"}


def test_empty_expectation_and_empty_answer_is_perfect() -> None:
    result = compare(
        expected_codes={}, expected_total=0, forbidden_codes=frozenset(), max_line_items=None,
        actual_lines=[], actual_total=0, error=None,
    )
    assert (result.precision, result.recall) == (1.0, 1.0)


def _case(**overrides: object) -> CaseResult:
    base: dict[str, object] = dict(
        name="c", transcript="", expected_lines=[], actual_lines=[], expected_total=100,
        actual_total=100, precision=1.0, recall=1.0, quantities_match=True, total_matches=True,
        reviews_all_raised=True, is_perfect=True,
    )
    base.update(overrides)
    return CaseResult.model_validate(base)


def test_judge_outcome_and_failed_judge_calls_are_not_disputes() -> None:
    supported = JudgeLineVerdict(code="A", quantity=1, evidence="e", supported=True, judge_reason="ok")
    disputed = supported.model_copy(update={"supported": False})
    broken = supported.model_copy(update={"supported": False, "judge_failed": True})

    assert outcome_of(_case(judge_verdicts=[supported]), "llm_judge") == "pass"
    assert outcome_of(_case(judge_verdicts=[disputed]), "llm_judge") == "fail"
    assert outcome_of(_case(judge_verdicts=[broken]), "llm_judge") == "error"
    assert outcome_of(_case(is_perfect=False), "deterministic") == "fail"
    assert outcome_of(_case(error="boom"), "deterministic") == "error"


def test_run_metrics() -> None:
    results = [
        _case(duration_ms=100),
        _case(precision=0.5, recall=0.5, is_perfect=False, total_matches=False, actual_total=150, duration_ms=300),
    ]
    metrics = run_metrics(results, ["pass", "fail"], "deterministic")

    assert metrics["pass_rate"] == 0.5
    assert metrics["mean_precision"] == metrics["mean_recall"] == 0.75
    assert metrics["f1"] == pytest.approx(0.75)
    assert metrics["mean_abs_total_error_cents"] == 25
    assert metrics["mean_latency_ms"] == 200
    assert "evidence_support_rate" not in metrics


def test_every_computed_metric_is_documented() -> None:
    documented = {d.key for d in METRIC_DEFINITIONS}
    computed = set(run_metrics([_case()], ["pass"], "llm_judge"))
    counts = {"cases", "passed", "failed", "errored", "judged_items", "known_bad_lines"}
    assert computed - counts <= documented
    assert documented <= computed


def test_metrics_doc_lists_every_metric() -> None:
    from pathlib import Path

    doc = (Path(__file__).parents[2] / "eval" / "METRICS.md").read_text(encoding="utf-8")
    assert [d.key for d in METRIC_DEFINITIONS if f"`{d.key}`" not in doc] == []
