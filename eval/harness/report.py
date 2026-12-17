"""Turning scores into the report the brief asks for: numbers, and the actual misses.

Sample firms and generated firms are reported separately. Three runs are summarised side by
side so the variance from the model is visible. Every miss is listed, not only the rates.
"""

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from eval.harness.scoring import CaseScore


@dataclass(frozen=True)
class Aggregate:
    cases: int
    perfect: int
    mean_precision: float | None
    mean_recall: float | None
    quantity_match_rate: float
    total_match_rate: float
    review_raised_rate: float

    @classmethod
    def of(cls, scores: Sequence[CaseScore]) -> "Aggregate":
        if not scores:
            return cls(0, 0, None, None, 0.0, 0.0, 0.0)
        precisions = [s.precision for s in scores if s.precision is not None]
        recalls = [s.recall for s in scores if s.recall is not None]
        reviews = [s for s in scores if s.expected_review_count > 0]
        return cls(
            cases=len(scores),
            perfect=sum(1 for s in scores if s.is_perfect),
            mean_precision=statistics.mean(precisions) if precisions else None,
            mean_recall=statistics.mean(recalls) if recalls else None,
            quantity_match_rate=sum(s.quantities_match for s in scores) / len(scores),
            total_match_rate=sum(s.total_matches for s in scores) / len(scores),
            review_raised_rate=(
                sum(s.reviews_all_raised for s in reviews) / len(reviews) if reviews else 1.0
            ),
        )


def _pct(value: float | None) -> str:
    return "  n/a" if value is None else f"{value * 100:5.1f}%"


def _dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def format_run(run_index: int, scores: Sequence[CaseScore]) -> str:
    out: list[str] = [f"\n{'=' * 78}", f"RUN {run_index}", "=" * 78]
    for kind, title in (("sample", "SAMPLE FIRMS"), ("generated", "GENERATED FIRMS")):
        group = [s for s in scores if s.firm_kind == kind]
        if not group:
            continue
        out.append(f"\n{title}")
        out.append("-" * 78)
        out.append(
            f"{'case':5} {'firm':26} {'prec':>6} {'rec':>6} {'qty':>4} {'total':>6} {'review':>7}"
        )
        for s in sorted(group, key=lambda s: (s.case, s.firm)):
            out.append(
                f"{s.case:5} {s.firm[:26]:26} {_pct(s.precision)} {_pct(s.recall)} "
                f"{'ok' if s.quantities_match else ' X':>4} "
                f"{'ok' if s.total_matches else ' X':>6} "
                f"{s.raised_review_count}/{s.expected_review_count:<5}"
            )
        agg = Aggregate.of(group)
        out.append("-" * 78)
        out.append(
            f"{'':5} {'mean / rate':26} {_pct(agg.mean_precision)} {_pct(agg.mean_recall)} "
            f"{_rate(agg.quantity_match_rate):>4} {_rate(agg.total_match_rate):>6} "
            f"{_rate(agg.review_raised_rate):>7}"
        )
        out.append(f"      perfect cases: {agg.perfect}/{agg.cases}")

    misses = [s for s in scores if not s.is_perfect]
    if misses:
        out.append(f"\nMISSES ({len(misses)})")
        out.append("-" * 78)
        for s in sorted(misses, key=lambda s: (s.firm_kind, s.case, s.firm)):
            out.append(f"  {s.case} / {s.firm} [{s.firm_kind}]")
            for miss in s.missing_lines:
                out.append(f"      - missing line {miss.code} x{miss.expected_quantity}")
            for miss in s.wrong_quantity_lines:
                out.append(
                    f"      - wrong qty {miss.code}: expected {miss.expected_quantity}, "
                    f"got {miss.actual_quantity}"
                )
            for miss in s.extra_lines:
                out.append(f"      - extra line {miss.code} x{miss.actual_quantity}")
            if not s.total_matches:
                out.append(
                    f"      - total: expected {_dollars(s.expected_total)}, "
                    f"got {_dollars(s.actual_total)}"
                )
            for miss in s.missing_reviews:
                out.append(f"      - review not raised: {miss.about} ({', '.join(miss.keywords)})")
    else:
        out.append("\nNo misses in this run.")
    return "\n".join(out)


def format_variance(runs: Sequence[Sequence[CaseScore]]) -> str:
    """How the headline rates moved across the runs."""
    out: list[str] = [f"\n{'=' * 78}", f"VARIANCE ACROSS {len(runs)} RUNS", "=" * 78]
    for kind, title in (("sample", "Sample"), ("generated", "Generated")):
        aggs = [Aggregate.of([s for s in run if s.firm_kind == kind]) for run in runs]
        aggs = [a for a in aggs if a.cases]
        if not aggs:
            continue
        out.append(f"\n{title} firms, per run:")
        out.append(f"  perfect cases:   {_series(a.perfect for a in aggs)}")
        out.append(f"  mean recall:     {_series_pct(a.mean_recall for a in aggs)}")
        out.append(f"  total match:     {_series_pct(a.total_match_rate for a in aggs)}")
        out.append(f"  review raised:   {_series_pct(a.review_raised_rate for a in aggs)}")
    return "\n".join(out)


def _rate(value: float) -> str:
    return "ok" if value >= 0.999 else f"{value * 100:.0f}%"


def _series(values: object) -> str:
    return "  ".join(str(value) for value in values)  # type: ignore[attr-defined]


def _series_pct(values: object) -> str:
    return "  ".join(_pct(value) for value in values)  # type: ignore[attr-defined]
