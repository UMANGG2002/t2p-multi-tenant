"""Scoring one evaluation case, and the metrics a run is summarised by.

Two kinds of run share one pipeline (extract → price → compare) and differ only in what decides
a case's outcome:

- **Deterministic Evaluation** — lines, quantities and the total compared exactly against the
  case's expectation. Expected review items are matched by the model, because a review is free
  text and a paraphrase is not a miss; that is the only model judgement in it.
- **LLM-as-a-Judge Evaluation** — the same comparison, plus a second model call per line and
  per raised review item asking whether its quoted evidence really supports it. The outcome is
  the judge's; it is advisory and never changes a deterministic number.

``METRIC_DEFINITIONS`` is the single source for what every metric means and how it is computed:
the API serves it, the UI renders it, and ``eval/METRICS.md`` documents it.
"""

from dataclasses import dataclass
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

RunKind = Literal["deterministic", "llm_judge"]
Outcome = Literal["pass", "fail", "error"]

RUN_KIND_LABEL: dict[str, str] = {
    "deterministic": "Deterministic Evaluation",
    "llm_judge": "LLM-as-a-Judge Evaluation",
}


# ------------------------------------------------------------------------------ result shapes


class ResolvedLine(BaseModel):
    service: str | None
    code: str
    quantity: int
    line_total: int | None = None
    evidence: str | None = None


class ReviewOutcome(BaseModel):
    about: str
    raised: bool
    covered_by: int | None
    why: str


class JudgeLineVerdict(BaseModel):
    code: str
    quantity: int
    evidence: str | None
    supported: bool
    judge_reason: str
    judge_failed: bool = False


class JudgeReviewVerdict(BaseModel):
    reason: str
    evidence: str
    supported: bool
    judge_reason: str
    judge_failed: bool = False


MissKind = Literal[
    "error",
    "missing_line",
    "wrong_quantity",
    "extra_line",
    "forbidden_line",
    "too_many_lines",
    "total",
    "missing_review",
    "judge_disputed",
]


class MissDetail(BaseModel):
    kind: MissKind
    description: str
    code: str | None = None


class CaseResult(BaseModel):
    """Everything about one case in one run: what was expected, what happened, and why."""

    name: str
    tag: str = "golden"
    source: str = "golden"
    case_version: int = 0
    transcript: str
    expected_lines: list[ResolvedLine]
    actual_lines: list[ResolvedLine]
    raised_reviews: list[dict[str, str]] = []
    expected_reviews: list[str] = []
    expected_total: int
    actual_total: int
    precision: float | None
    recall: float | None
    quantities_match: bool
    total_matches: bool
    forbidden_hit: bool = False
    review_outcomes: list[ReviewOutcome] = []
    reviews_all_raised: bool
    is_perfect: bool
    error: str | None = None
    misses: list[MissDetail] = []
    judge_verdicts: list[JudgeLineVerdict] = []
    judge_review_verdicts: list[JudgeReviewVerdict] = []
    duration_ms: int = 0


# --------------------------------------------------------------------------------- comparison


@dataclass(frozen=True)
class Comparison:
    precision: float | None
    recall: float | None
    quantities_match: bool
    total_matches: bool
    forbidden_hit: bool
    misses: list[MissDetail]


def compare(
    *,
    expected_codes: dict[str, int],
    expected_total: int,
    forbidden_codes: frozenset[str],
    max_line_items: int | None,
    actual_lines: list[ResolvedLine],
    actual_total: int,
    error: str | None,
) -> Comparison:
    actual_codes = {line.code: line.quantity for line in actual_lines}
    missing = [code for code in expected_codes if code not in actual_codes]
    wrong = [
        (code, want, actual_codes[code])
        for code, want in expected_codes.items()
        if code in actual_codes and actual_codes[code] != want
    ]
    extra = [code for code in actual_codes if code not in expected_codes]
    correct = len(expected_codes) - len(missing) - len(wrong)

    # An empty proposal for an empty expectation is perfect; an empty one for a non-empty
    # expectation has no precision to speak of (nothing was proposed), only a recall of 0.
    if actual_codes:
        precision: float | None = correct / len(actual_codes)
    else:
        precision = None if expected_codes else 1.0
    if expected_codes:
        recall: float | None = correct / len(expected_codes)
    else:
        recall = None if actual_codes else 1.0

    misses: list[MissDetail] = []
    if error:
        misses.append(MissDetail(kind="error", description=error))
    for code in missing:
        misses.append(
            MissDetail(kind="missing_line", code=code, description=f"missing {code} ×{expected_codes[code]}")
        )
    for code, want, got in wrong:
        misses.append(
            MissDetail(kind="wrong_quantity", code=code, description=f"{code}: expected {want}, got {got}")
        )
    for code in extra:
        if code in forbidden_codes:
            misses.append(
                MissDetail(kind="forbidden_line", code=code, description=f"{code} must not be billed here")
            )
        else:
            misses.append(MissDetail(kind="extra_line", code=code, description=f"extra {code}"))
    if max_line_items is not None and len(actual_lines) > max_line_items:
        misses.append(
            MissDetail(
                kind="too_many_lines",
                description=f"{len(actual_lines)} lines, at most {max_line_items} expected",
            )
        )
    if not error and actual_total != expected_total:
        misses.append(
            MissDetail(
                kind="total",
                description=f"expected ${expected_total / 100:,.2f}, got ${actual_total / 100:,.2f}",
            )
        )
    return Comparison(
        precision=precision,
        recall=recall,
        quantities_match=not missing and not wrong,
        total_matches=error is None and actual_total == expected_total,
        forbidden_hit=any(code in forbidden_codes for code in extra),
        misses=misses,
    )


def outcome_of(result: CaseResult, kind: str) -> Outcome:
    if result.error:
        return "error"
    if kind == "llm_judge":
        verdicts = [*result.judge_verdicts, *result.judge_review_verdicts]
        if any(v.judge_failed for v in verdicts):
            return "error"
        return "fail" if any(not v.supported for v in verdicts) else "pass"
    return "pass" if result.is_perfect else "fail"


# ------------------------------------------------------------------------------------ metrics


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _percentile(values: list[int], fraction: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def _f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None:
        return None
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


def run_metrics(results: list[CaseResult], outcomes: list[Outcome], kind: str) -> dict[str, float | int | None]:
    """Every metric for one run, keyed as in ``METRIC_DEFINITIONS``. Empty runs give ``{}``."""
    if not results:
        return {}
    cases = len(results)
    scored = [r for r in results if r.error is None]
    precisions = [r.precision for r in scored if r.precision is not None]
    recalls = [r.recall for r in scored if r.recall is not None]
    mean_p = mean(precisions) if precisions else None
    mean_r = mean(recalls) if recalls else None
    review_outcomes = [o for r in scored for o in r.review_outcomes]
    durations = [r.duration_ms for r in results]

    metrics: dict[str, float | int | None] = {
        "cases": cases,
        "passed": outcomes.count("pass"),
        "failed": outcomes.count("fail"),
        "errored": outcomes.count("error"),
        "pass_rate": outcomes.count("pass") / cases,
        "error_rate": outcomes.count("error") / cases,
        "mean_latency_ms": round(mean(durations)) if durations else None,
        "p95_latency_ms": _percentile(durations, 0.95),
        # deterministic, always computed: an LLM-as-a-Judge run extracts the same proposals
        "perfect_rate": _rate(sum(r.is_perfect for r in results), cases),
        "mean_precision": mean_p,
        "mean_recall": mean_r,
        "f1": _f1(mean_p, mean_r),
        "quantity_match_rate": _rate(sum(r.quantities_match for r in scored), len(scored)),
        "total_match_rate": _rate(sum(r.total_matches for r in scored), len(scored)),
        "mean_abs_total_error_cents": round(mean(abs(r.actual_total - r.expected_total) for r in scored)) if scored else None,
        "review_recall": _rate(sum(o.raised for o in review_outcomes), len(review_outcomes)),
        "forbidden_violation_rate": _rate(sum(r.forbidden_hit for r in scored), len(scored)),
    }

    if kind == "llm_judge":
        lines = [v for r in scored for v in r.judge_verdicts if not v.judge_failed]
        reviews = [v for r in scored for v in r.judge_review_verdicts if not v.judge_failed]
        failed_calls = sum(
            v.judge_failed for r in scored for v in [*r.judge_verdicts, *r.judge_review_verdicts]
        )
        known_bad = 0
        agreed = 0
        for r in scored:
            bad = {m.code for m in r.misses if m.kind in {"extra_line", "forbidden_line", "wrong_quantity"}}
            for verdict in r.judge_verdicts:
                if verdict.code in bad and not verdict.judge_failed:
                    known_bad += 1
                    agreed += not verdict.supported
        metrics.update(
            {
                "judged_items": len(lines) + len(reviews),
                "evidence_support_rate": _rate(sum(v.supported for v in lines), len(lines)),
                "review_justification_rate": _rate(sum(v.supported for v in reviews), len(reviews)),
                "overall_support_rate": _rate(
                    sum(v.supported for v in lines) + sum(v.supported for v in reviews),
                    len(lines) + len(reviews),
                ),
                "disputed_case_rate": _rate(
                    sum(
                        any(not v.supported and not v.judge_failed for v in [*r.judge_verdicts, *r.judge_review_verdicts])
                        for r in scored
                    ),
                    len(scored),
                ),
                "judge_agreement_on_known_bad": _rate(agreed, known_bad),
                "known_bad_lines": known_bad,
                "judge_call_failures": failed_calls,
            }
        )
    return metrics


# ---------------------------------------------------------------------------- the definitions


class MetricDefinition(BaseModel):
    key: str
    label: str
    applies_to: list[RunKind]
    format: Literal["percent", "count", "cents", "ms", "ratio"]
    better: Literal["higher", "lower", "neutral"]
    definition: str
    formula: str = Field(description="How it is calculated, in words a reviewer can check.")
    headline: bool = False


_BOTH: list[RunKind] = ["deterministic", "llm_judge"]
_JUDGE: list[RunKind] = ["llm_judge"]

METRIC_DEFINITIONS: list[MetricDefinition] = [
    MetricDefinition(
        key="pass_rate", label="Pass rate", applies_to=_BOTH, format="percent", better="higher", headline=True,
        definition="Share of cases whose outcome is pass. In a Deterministic Evaluation a case passes "
        "only when it is perfect; in an LLM-as-a-Judge Evaluation it passes when the judge supports "
        "every line and every raised review item.",
        formula="cases with outcome = pass ÷ cases in the run",
    ),
    MetricDefinition(
        key="perfect_rate", label="Perfect cases", applies_to=_BOTH, format="percent", better="higher",
        definition="A case is perfect when every expected line is present at the right quantity, no "
        "other line is proposed, the total matches to the cent, every expected review item is raised "
        "and the pipeline did not error.",
        formula="perfect cases ÷ cases",
    ),
    MetricDefinition(
        key="mean_recall", label="Recall", applies_to=_BOTH, format="percent", better="higher", headline=True,
        definition="How much of what should be billed was billed. A line counts as correct only when "
        "the expected code appears at the expected quantity.",
        formula="per case: correct lines ÷ expected lines (1.0 when nothing is expected and nothing "
        "is proposed); then the mean over cases with a defined value",
    ),
    MetricDefinition(
        key="mean_precision", label="Precision", applies_to=_BOTH, format="percent", better="higher", headline=True,
        definition="How much of what was billed should have been. Extra, forbidden and wrong-quantity "
        "lines all lower it.",
        formula="per case: correct lines ÷ proposed lines (1.0 when nothing is expected and nothing "
        "is proposed); then the mean over cases with a defined value",
    ),
    MetricDefinition(
        key="f1", label="F1", applies_to=_BOTH, format="percent", better="higher",
        definition="One number balancing precision and recall.",
        formula="2 × mean precision × mean recall ÷ (mean precision + mean recall)",
    ),
    MetricDefinition(
        key="quantity_match_rate", label="Quantities right", applies_to=_BOTH, format="percent", better="higher",
        definition="Share of cases where every expected line is present at exactly the expected "
        "quantity (extra lines do not count against it).",
        formula="cases with no missing and no wrong-quantity line ÷ cases that did not error",
    ),
    MetricDefinition(
        key="total_match_rate", label="Total exact", applies_to=_BOTH, format="percent", better="higher", headline=True,
        definition="Share of cases whose proposal total equals the expected total to the cent. The "
        "expected total is priced by the same code the application prices with.",
        formula="cases with actual total = expected total ÷ cases that did not error",
    ),
    MetricDefinition(
        key="mean_abs_total_error_cents", label="Mean total error", applies_to=_BOTH, format="cents", better="lower",
        definition="How far off the totals are, in money.",
        formula="mean of |actual total − expected total| over cases that did not error",
    ),
    MetricDefinition(
        key="review_recall", label="Review recall", applies_to=_BOTH, format="percent", better="higher",
        definition="Share of expected review items the pipeline actually raised. Expected items "
        "include one per service the case needs that the firm does not offer. Matching is done by "
        "the model, because a review is free text.",
        formula="expected review items matched by a raised one ÷ expected review items",
    ),
    MetricDefinition(
        key="forbidden_violation_rate", label="Forbidden lines", applies_to=_BOTH, format="percent", better="lower",
        definition="Share of cases that billed a service the case says must not appear (a retracted, "
        "injected or invented service).",
        formula="cases with at least one forbidden line ÷ cases that did not error",
    ),
    MetricDefinition(
        key="error_rate", label="Error rate", applies_to=_BOTH, format="percent", better="lower",
        definition="Share of cases where the pipeline (or the judge) failed to produce an answer: "
        "a model call error, a rejected transcript, an empty fee table.",
        formula="cases with outcome = error ÷ cases",
    ),
    MetricDefinition(
        key="mean_latency_ms", label="Mean latency", applies_to=_BOTH, format="ms", better="lower",
        definition="Wall-clock time to run one case end to end, model calls included.",
        formula="mean of per-case duration",
    ),
    MetricDefinition(
        key="p95_latency_ms", label="p95 latency", applies_to=_BOTH, format="ms", better="lower",
        definition="The slow tail: 95% of cases finished at least this fast.",
        formula="95th percentile (nearest rank) of per-case duration",
    ),
    MetricDefinition(
        key="evidence_support_rate", label="Evidence supported", applies_to=_JUDGE, format="percent", better="higher", headline=True,
        definition="Share of proposed lines whose quoted evidence the judge says genuinely supports "
        "the service at that quantity.",
        formula="lines judged supported ÷ lines judged (judge call failures excluded)",
    ),
    MetricDefinition(
        key="review_justification_rate", label="Reviews justified", applies_to=_JUDGE, format="percent", better="higher",
        definition="Share of raised review items the judge says are supported by their evidence and "
        "are something a person really must decide.",
        formula="review items judged supported ÷ review items judged",
    ),
    MetricDefinition(
        key="overall_support_rate", label="Overall support", applies_to=_JUDGE, format="percent", better="higher",
        definition="Lines and review items together.",
        formula="(supported lines + supported review items) ÷ everything judged",
    ),
    MetricDefinition(
        key="disputed_case_rate", label="Disputed cases", applies_to=_JUDGE, format="percent", better="lower",
        definition="Share of cases where the judge disputed at least one line or review item.",
        formula="cases with ≥ 1 unsupported verdict ÷ cases that did not error",
    ),
    MetricDefinition(
        key="judge_agreement_on_known_bad", label="Judge catches known-bad", applies_to=_JUDGE, format="percent", better="higher",
        definition="A check on the judge itself: of the lines the deterministic comparison already "
        "proved wrong (extra, forbidden or wrong quantity), how many the judge also disputed. A judge "
        "that waves those through is rubber-stamping, and its support rates mean little.",
        formula="known-bad lines the judge disputed ÷ known-bad lines judged",
    ),
    MetricDefinition(
        key="judge_call_failures", label="Judge call failures", applies_to=_JUDGE, format="count", better="lower",
        definition="Judge calls that errored. Their verdicts are left out of every rate above and the "
        "case's outcome is error, so an outage never reads as a dispute.",
        formula="count of failed judge calls",
    ),
]
