"""The evaluation: one command that proves extraction works for any firm.

    uv run python -m eval.run --base-url http://localhost:8000 --generated 5 --runs 3

Each run registers fresh firms through the public API, puts their fee tables, runs every
golden transcript against every firm, and scores the result. Sample firms (the two from the
brief) and generated firms (random codes, names, prices, rules, a random subset of services)
are reported separately. Three runs by default, because the model's output varies, with the
headline rates compared at the end.

Nothing here reaches into the database: it is the same path a customer uses.
"""

import argparse
import sys
import time
from dataclasses import dataclass
from typing import Any

from eval.harness.client import ApiError, EvalClient
from eval.harness.firms import generate_firms
from eval.harness.golden import GoldenCase, expected_for_firm, load_cases
from eval.harness.report import format_run, format_variance
from eval.harness.sample_firms import load_sample_firms
from eval.harness.scoring import CaseScore, score


@dataclass
class RegisteredFirm:
    name: str
    kind: str  # "sample" or "generated"
    api_key: str
    firm: Any  # SampleFirm or GeneratedFirm; both expose offers/code_of_service/fee_table


def register_firms(
    client: EvalClient, generated_count: int, seed: int, *, include_samples: bool
) -> list[RegisteredFirm]:
    registered: list[RegisteredFirm] = []
    firms: list[tuple[str, Any]] = []
    if include_samples:
        firms += [("sample", firm) for firm in load_sample_firms()]
    firms += [("generated", firm) for firm in generate_firms(generated_count, seed=seed)]

    for kind, firm in firms:
        api_key = client.sign_up(firm.name, firm.contact_email)
        client.put_fee_table(api_key, firm.fee_table)
        registered.append(RegisteredFirm(name=firm.name, kind=kind, api_key=api_key, firm=firm))
    return registered


def run_once(
    client: EvalClient, firms: list[RegisteredFirm], cases: list[GoldenCase]
) -> list[CaseScore]:
    scores: list[CaseScore] = []
    for registered in firms:
        for case in cases:
            expected = expected_for_firm(case, registered.firm)
            try:
                proposal = client.create_proposal(registered.api_key, case.transcript)
            except ApiError as error:
                # A firm with an empty fee table cannot price anything; otherwise record the
                # failure as a zeroed case so the run still completes and the miss is visible.
                print(f"  ! {case.name} / {registered.name}: {error}", file=sys.stderr)
                scores.append(_failed_case(expected, case, registered, str(error)))
                continue
            facts = client.proposal_facts(proposal)
            scores.append(
                score(
                    expected,
                    facts,
                    case=case.name,
                    firm=registered.name,
                    firm_kind=registered.kind,
                )
            )
    return scores


def _failed_case(
    expected: Any, case: GoldenCase, registered: RegisteredFirm, reason: str
) -> CaseScore:
    from eval.harness.scoring import LineMiss

    return CaseScore(
        case=case.name,
        firm=registered.name,
        firm_kind=registered.kind,
        expected_line_count=len(expected.expected_codes),
        proposed_line_count=0,
        correct_line_count=0,
        quantities_match=False,
        expected_total=expected.expected_total,
        actual_total=0,
        total_matches=expected.expected_total == 0,
        expected_review_count=len(expected.expected_reviews) + len(expected.unoffered),
        raised_review_count=0,
        missing_lines=tuple(
            LineMiss(code, qty, None) for code, qty in expected.expected_codes.items()
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the extraction evaluation.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--generated", type=int, default=5, help="generated firms per run")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--seed", type=int, default=None, help="fix the random seed")
    parser.add_argument("--no-samples", action="store_true", help="skip the two sample firms")
    args = parser.parse_args(argv)

    client = EvalClient(args.base_url)
    if not client.health():
        print(
            f"Cannot reach the API at {args.base_url}. Start it (docker compose up) and set "
            "LLM_MODEL, then run this again.",
            file=sys.stderr,
        )
        return 2

    cases = load_cases()
    base_seed = args.seed if args.seed is not None else int(time.time())
    all_runs: list[list[CaseScore]] = []
    try:
        for run_index in range(1, args.runs + 1):
            # Fresh firms each run, so a run never reuses another's proposals as duplicates.
            seed = base_seed + run_index
            print(f"Run {run_index}: registering firms (seed {seed})...", file=sys.stderr)
            firms = register_firms(
                client, args.generated, seed, include_samples=not args.no_samples
            )
            scores = run_once(client, firms, cases)
            all_runs.append(scores)
            print(format_run(run_index, scores))
    finally:
        client.close()

    if len(all_runs) > 1:
        print(format_variance(all_runs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
