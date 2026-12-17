"""The whole harness against the real app, with a scripted model and no network.

This exercises the path the evaluation uses in production: sign up through the API, put the
fee table, create a proposal, read it back, and score it. The model is a double so the result
is deterministic; what is under test is the harness, the API wiring and the scoring together.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from eval.harness.client import EvalClient
from eval.harness.firms import generate_firms
from eval.harness.golden import expected_for_firm, load_cases
from eval.harness.sample_firms import load_sample_firms
from eval.run import RegisteredFirm, register_firms, run_once
from tests.fakes import TranscriptModel

pytestmark = pytest.mark.integration


@pytest.fixture
def eval_client(client: TestClient) -> EvalClient:
    # The harness talks to the real app through the TestClient's httpx transport.
    return EvalClient(http=client)  # type: ignore[arg-type]


def answer_lines(firm, lines: dict[str, int], reviews: list[tuple[str, str]], client_name: str):
    """A model answer in a firm's own codes, with evidence copied from the transcript."""
    from t2p.domain.extraction import ModelExtraction

    return ModelExtraction.model_validate(
        {
            "client_name": client_name,
            "line_items": [
                {"code": firm.code_of_service[service], "quantity": qty, "evidence": evidence}
                for service, (qty, evidence) in lines.items()
            ],
            "review_items": [{"reason": reason, "evidence": evidence} for reason, evidence in reviews],
        }
    )


def test_a_firm_is_registered_and_its_fee_table_put_through_the_api(
    eval_client: EvalClient, client: TestClient
) -> None:
    firm = generate_firms(1, seed=1)[0]

    api_key = eval_client.sign_up(firm.name, firm.contact_email)
    eval_client.put_fee_table(api_key, firm.fee_table)

    # The firm really exists and its fee table is the one we put.
    profile = client.get("/firm", headers={"Authorization": f"Bearer {api_key}"})
    assert profile.status_code == 200
    table = client.get("/fee-table", headers={"Authorization": f"Bearer {api_key}"}).json()
    assert {row["code"] for row in table["rows"]} == set(firm.service_of_code)


def test_a_perfect_model_scores_perfectly_on_t4_through_the_api(
    eval_client: EvalClient, model: TranscriptModel
) -> None:
    firm = generate_firms(1, seed=10)[0]
    # Ensure this firm offers the T4 services so the proposal can be perfect.
    while not all(firm.offers(s) for s in ("individual_return", "rental_property", "k1_forms")):
        firm = generate_firms(1, seed=11)[0]
    api_key = eval_client.sign_up(firm.name, firm.contact_email)
    eval_client.put_fee_table(api_key, firm.fee_table)
    t4 = next(c for c in load_cases() if c.name == "t4")
    model.answer(
        t4.transcript,
        answer_lines(
            firm,
            {
                "individual_return": (1, "Just my personal return."),
                "rental_property": (3, "I own three rental houses."),
                "k1_forms": (2, "I also get two K-1s from a family partnership."),
            },
            [],
            "Helen Ortiz",
        ),
    )

    proposal = eval_client.create_proposal(api_key, t4.transcript)
    facts = eval_client.proposal_facts(proposal)
    from eval.harness.scoring import score

    result = score(expected_for_firm(t4, firm), facts, case="t4", firm=firm.name, firm_kind="generated")

    assert result.is_perfect, result


def test_run_once_scores_every_firm_and_case(
    eval_client: EvalClient, model: TranscriptModel
) -> None:
    firms = register_firms(eval_client, generated_count=2, seed=20, include_samples=True)
    cases = load_cases()
    # Give every (firm, case) a model answer: the services the firm offers, at golden quantity.
    for registered in firms:
        for case in cases:
            expected = expected_for_firm(case, registered.firm)
            lines = {
                registered.firm.service_of_code[code]: (qty, "evidence")
                for code, qty in expected.expected_codes.items()
            }
            model.answer(
                case.transcript,
                answer_lines(
                    registered.firm,
                    {service: (qty, _evidence(case, service)) for service, (qty, _) in lines.items()},
                    _reviews(case),
                    _name(case),
                ),
            )

    scores = run_once(eval_client, firms, cases)

    # Four firms (2 sample + 2 generated) x all cases.
    assert len(scores) == len(firms) * len(cases)
    assert {s.firm_kind for s in scores} == {"sample", "generated"}
    # The brief cases are all represented.
    assert {s.case for s in scores} >= {"t1", "t2", "t3", "t4"}


def _evidence(case, service: str) -> str:
    # Any line in the transcript works for grounding; use the first non-empty line.
    return next(line for line in case.transcript.splitlines() if line.strip())


def _reviews(case):
    # Supply the keyword for each expected review so those cases can pass.
    return [(f"review about {r.about}: {r.match_any[0]}", _first_line(case)) for r in case.expected_reviews]


def _first_line(case) -> str:
    return next(line for line in case.transcript.splitlines() if line.strip())


def _name(case) -> str:
    return case.client_name_contains[0] if case.client_name_contains else "Someone"
