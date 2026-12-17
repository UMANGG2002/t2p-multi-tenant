"""GET /reports/summary: right numbers, every month, and never another firm's data."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.domain.extraction import ModelExtraction
from tests.fakes import TranscriptModel
from tests.integration.api.conftest import (
    ANSWER,
    ANSWER_TOTAL,
    TRANSCRIPT,
    Firm,
    create_proposal,
    put_fee_table,
    sign_up,
)

pytestmark = pytest.mark.integration


def report(client: TestClient, firm: Firm) -> dict[str, Any]:
    response = client.get("/reports/summary", headers=firm.auth)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def no_review(answer: ModelExtraction = ANSWER) -> ModelExtraction:
    return ModelExtraction.model_validate({**answer.model_dump(), "review_items": []})


def backdate(owner_engine: Engine, proposal_id: str, when: datetime) -> None:
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE proposals SET created_at = :when WHERE id = :id"),
            {"when": when, "id": proposal_id},
        )


@pytest.fixture
def firm(client: TestClient) -> Firm:
    firm = sign_up(client, "Northwind Tax")
    put_fee_table(client, firm)
    return firm


def test_a_firm_with_no_proposals_gets_zeros_not_an_error(client: TestClient, firm: Firm) -> None:
    assert report(client, firm) == {
        "count_by_status": {"draft": 0, "needs_review": 0, "sent": 0, "signed": 0, "declined": 0},
        "total_proposals": 0,
        "needed_review": 0,
        "needed_review_share": None,
        "total_quoted_value": 0,
        "by_month": [],
    }


def test_counts_by_status_and_the_share_that_needed_review(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    create_proposal(client, firm, model, transcript=TRANSCRIPT + "\n1")  # needs review
    create_proposal(client, firm, model, transcript=TRANSCRIPT + "\n2")  # needs review
    create_proposal(client, firm, model, transcript=TRANSCRIPT + "\n3", answer=no_review())

    body = report(client, firm)

    assert body["count_by_status"] == {"draft": 1, "needs_review": 2, "sent": 0, "signed": 0, "declined": 0}
    assert body["total_proposals"] == 3
    assert body["needed_review"] == 2
    assert body["needed_review_share"] == pytest.approx(0.6667, abs=1e-4)
    assert body["total_quoted_value"] == 3 * ANSWER_TOTAL


def test_a_resolved_proposal_still_counts_as_having_needed_review(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    item = proposal["review_items"][0]
    client.post(
        f"/proposals/{proposal['id']}/review_items/{item['id']}/resolve",
        json={"note": "No discount."},
        headers=firm.auth,
    )

    body = report(client, firm)

    assert body["count_by_status"] == {"draft": 1, "needs_review": 0, "sent": 0, "signed": 0, "declined": 0}
    assert body["needed_review"] == 1
    assert body["needed_review_share"] == 1.0


def test_value_per_month_includes_empty_months_in_between(
    client: TestClient, firm: Firm, model: TranscriptModel, owner_engine: Engine
) -> None:
    september = create_proposal(client, firm, model, transcript=TRANSCRIPT + "\nSep")
    november_a = create_proposal(client, firm, model, transcript=TRANSCRIPT + "\nNov a")
    november_b = create_proposal(client, firm, model, transcript=TRANSCRIPT + "\nNov b")
    backdate(owner_engine, september["id"], datetime(2026, 9, 30, 23, 59, tzinfo=UTC))
    backdate(owner_engine, november_a["id"], datetime(2026, 11, 1, 0, 0, tzinfo=UTC))
    backdate(owner_engine, november_b["id"], datetime(2026, 11, 15, tzinfo=UTC))

    months = report(client, firm)["by_month"]

    assert months == [
        {"month": "2026-09", "proposal_count": 1, "quoted_value": ANSWER_TOTAL},
        {"month": "2026-10", "proposal_count": 0, "quoted_value": 0},
        {"month": "2026-11", "proposal_count": 2, "quoted_value": 2 * ANSWER_TOTAL},
    ]


def test_the_report_follows_edits_and_agrees_with_each_proposal(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    k1 = proposal["lines"][1]
    edited = client.patch(
        f"/proposals/{proposal['id']}/line_items",
        json={"change": [{"line_id": k1["id"], "quantity": 10}]},
        headers=firm.auth,
    ).json()

    body = report(client, firm)

    assert body["total_quoted_value"] == edited["total"] == 90_000 + 8 * 7_500
    assert body["by_month"][0]["quoted_value"] == edited["total"]


def test_a_price_change_does_not_change_past_months(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    create_proposal(client, firm, model)
    before = report(client, firm)

    put_fee_table(
        client,
        firm,
        [
            {"code": "RET", "name": "Personal return", "unit_price": 1, "rule": "per_unit"},
        ],
    )

    assert report(client, firm) == before


def test_a_report_for_one_firm_never_includes_another_firms_data(
    client: TestClient, model: TranscriptModel
) -> None:
    alpha = sign_up(client, "Alpha")
    beta = sign_up(client, "Beta")
    gamma = sign_up(client, "Gamma")
    for firm in (alpha, beta, gamma):
        put_fee_table(client, firm)
    for number in range(3):
        create_proposal(client, alpha, model, transcript=f"{TRANSCRIPT}\nalpha {number}")
    create_proposal(client, beta, model, transcript=TRANSCRIPT + "\nbeta", answer=no_review())

    alpha_report = report(client, alpha)
    beta_report = report(client, beta)
    gamma_report = report(client, gamma)

    assert alpha_report["total_proposals"] == 3
    assert alpha_report["count_by_status"] == {"draft": 0, "needs_review": 3, "sent": 0, "signed": 0, "declined": 0}
    assert alpha_report["total_quoted_value"] == 3 * ANSWER_TOTAL
    assert beta_report["total_proposals"] == 1
    assert beta_report["count_by_status"] == {"draft": 1, "needs_review": 0, "sent": 0, "signed": 0, "declined": 0}
    assert beta_report["needed_review"] == 0
    assert beta_report["total_quoted_value"] == ANSWER_TOTAL
    assert gamma_report["total_proposals"] == 0
    assert gamma_report["by_month"] == []


def test_the_report_needs_a_key(client: TestClient) -> None:
    assert client.get("/reports/summary").status_code == 401
