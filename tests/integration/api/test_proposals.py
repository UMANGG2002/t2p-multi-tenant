"""The proposal API end to end: create, price, deduplicate, edit, resolve, render, isolate.

The model is a test double that answers per transcript (``TranscriptModel``); everything else
is the real application against a real database.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.domain.extraction import ModelExtraction
from t2p.llm import FailureKind, ModelCallError
from tests.fakes import TranscriptModel
from tests.integration.api.conftest import (
    ANSWER,
    ANSWER_TOTAL,
    FEE_TABLE,
    TRANSCRIPT,
    Firm,
    create_proposal,
    firm_with_proposal,
    put_fee_table,
    sign_up,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def firm(client: TestClient) -> Firm:
    firm = sign_up(client, "Northwind Tax")
    put_fee_table(client, firm)
    return firm


def get(client: TestClient, firm: Firm, proposal_id: str) -> dict[str, Any]:
    response = client.get(f"/proposals/{proposal_id}", headers=firm.auth)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def patch(client: TestClient, firm: Firm, proposal_id: str, body: dict[str, Any]) -> Any:
    return client.patch(f"/proposals/{proposal_id}/line_items", json=body, headers=firm.auth)


def resolve(client: TestClient, firm: Firm, proposal: dict[str, Any], index: int = 0) -> Any:
    item = proposal["review_items"][index]
    return client.post(
        f"/proposals/{proposal['id']}/review_items/{item['id']}/resolve",
        json={"note": "Told the client we do not discount."},
        headers=firm.auth,
    )


def markdown(client: TestClient, firm: Firm, proposal_id: str) -> str:
    response = client.get(f"/proposals/{proposal_id}/document", headers=firm.auth)
    assert response.status_code == 200, response.text
    return response.text


def rendered_total(document: str) -> str:
    match = re.search(r"\| \*\*Total\*\* \|(?: \|)* \*\*(\$[\d,]+\.\d\d)\*\* \|", document)
    assert match is not None, document
    return match.group(1)


def proposal_count(owner_engine: Engine) -> int:
    with owner_engine.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM proposals")).scalar_one()


def answer(**changes: Any) -> ModelExtraction:
    """ANSWER with some fields replaced; validated like a real model answer."""
    return ModelExtraction.model_validate({**ANSWER.model_dump(), **changes})


# ---------------------------------------------------------------------------------- create


def test_a_transcript_becomes_a_priced_proposal(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    model.answer(TRANSCRIPT, ANSWER)

    response = client.post("/proposals", json={"transcript": TRANSCRIPT}, headers=firm.auth)

    assert response.status_code == 201
    body = response.json()
    assert response.headers["location"] == f"/proposals/{body['id']}"
    assert body["status"] == "needs_review"
    assert body["client_name"] == "Pat Doe"
    assert body["fee_table_version"] == 1
    assert body["revision"] == 1
    assert [
        (line["code"], line["quantity"], line["unit_price"], line["line_total"])
        for line in body["lines"]
    ] == [("RET", 1, 90_000, 90_000), ("K1", 5, 7_500, 3 * 7_500)]
    assert body["lines"][1]["pricing"] == {"rule": "per_unit_after_free", "free_units": 2}
    assert body["lines"][1]["pricing_note"] == "first 2 free"
    assert body["total"] == ANSWER_TOTAL
    assert [(item["kind"], item["status"]) for item in body["review_items"]] == [
        ("raised_by_model", "open")
    ]
    assert body["open_review_count"] == 1
    assert body["extraction"]["model"] == "fake:transcript-model"
    assert body["extraction"]["model_output"] == ANSWER.model_dump(mode="json")
    assert get(client, firm, body["id"]) == body


def test_lines_follow_the_firms_fee_table_order(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    reversed_answer = answer(line_items=list(reversed(ANSWER.model_dump()["line_items"])))

    body = create_proposal(client, firm, model, answer=reversed_answer)

    assert [line["code"] for line in body["lines"]] == ["RET", "K1"]


def test_a_proposal_with_nothing_to_review_is_a_draft(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    body = create_proposal(client, firm, model, answer=answer(review_items=[]))

    assert body["status"] == "draft"
    assert body["review_items"] == []


def test_a_code_not_in_the_fee_table_becomes_a_review_item_not_a_line(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    unknown = {"code": "CRYPTO", "quantity": 3, "evidence": "I need my personal return done."}

    body = create_proposal(
        client, firm, model, answer=answer(line_items=[*ANSWER.model_dump()["line_items"], unknown])
    )

    assert "CRYPTO" not in [line["code"] for line in body["lines"]]
    assert "unknown_code" in [item["kind"] for item in body["review_items"]]
    assert body["status"] == "needs_review"
    assert body["total"] == ANSWER_TOTAL


@pytest.mark.parametrize("rows", [None, []], ids=["no-fee-table", "empty-fee-table"])
def test_a_firm_without_services_gets_409_and_the_model_is_not_called(
    client: TestClient, model: TranscriptModel, rows: list[Any] | None
) -> None:
    firm = sign_up(client)
    if rows is not None:
        put_fee_table(client, firm, rows)

    response = client.post("/proposals", json={"transcript": TRANSCRIPT}, headers=firm.auth)

    assert response.status_code == 409
    assert response.json()["code"] == "fee_table_empty"
    assert "PUT /fee-table" in response.json()["detail"]
    assert model.transcripts == []


@pytest.mark.parametrize("transcript", ["", "   \n ", "Pat: hi\x00"], ids=["empty", "blank", "nul"])
def test_an_unusable_transcript_is_refused_before_the_model(
    client: TestClient, firm: Firm, model: TranscriptModel, transcript: str
) -> None:
    response = client.post("/proposals", json={"transcript": transcript}, headers=firm.auth)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_transcript"
    assert response.json()["errors"][0]["path"] == "transcript"
    assert model.transcripts == []


def test_unknown_fields_in_the_request_are_refused(client: TestClient, firm: Firm) -> None:
    response = client.post(
        "/proposals", json={"transcript": TRANSCRIPT, "prices": {}}, headers=firm.auth
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["path"] == "prices"


# ---------------------------------------------------------------------------------- duplicates


def test_the_same_call_sent_again_returns_the_existing_proposal(
    client: TestClient, firm: Firm, model: TranscriptModel, owner_engine: Engine
) -> None:
    first = create_proposal(client, firm, model)
    reformatted = "\ufeff" + TRANSCRIPT.replace("\n", "\r\n").replace("'", "\u2019") + "\n\n"

    again = client.post("/proposals", json={"transcript": reformatted}, headers=firm.auth)

    assert again.status_code == 200
    assert again.json()["id"] == first["id"]
    assert model.transcripts == [TRANSCRIPT]  # the model was asked once
    assert proposal_count(owner_engine) == 1


def test_a_different_call_is_never_treated_as_a_duplicate(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    first = create_proposal(client, firm, model)
    other = TRANSCRIPT.replace("five", "Five")  # any change to the words is another call

    second = create_proposal(client, firm, model, transcript=other)

    assert second["id"] != first["id"]


def test_two_firms_can_send_the_same_transcript(client: TestClient, model: TranscriptModel) -> None:
    proposals = []
    for name in ("Firm One", "Firm Two"):
        firm = sign_up(client, name)
        put_fee_table(client, firm)
        proposals.append(create_proposal(client, firm, model))

    assert proposals[0]["id"] != proposals[1]["id"]


def test_the_same_call_sent_twice_at_once_makes_one_proposal(
    client: TestClient, firm: Firm, model: TranscriptModel, owner_engine: Engine
) -> None:
    model.answer(TRANSCRIPT, ANSWER)

    def send() -> Any:
        return client.post("/proposals", json={"transcript": TRANSCRIPT}, headers=firm.auth)

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: send(), range(4)))

    assert sorted(response.status_code for response in responses).count(201) >= 1
    assert all(response.status_code in (200, 201) for response in responses)
    assert len({response.json()["id"] for response in responses}) == 1
    assert proposal_count(owner_engine) == 1


# ---------------------------------------------------------------------------------- model failures


@pytest.mark.parametrize(
    ("kind", "status", "code"),
    [
        (FailureKind.RATE_LIMITED, 503, "model_unavailable"),
        (FailureKind.TIMEOUT, 503, "model_unavailable"),
        (FailureKind.INVALID_OUTPUT, 502, "model_call_failed"),
        (FailureKind.AUTHENTICATION, 502, "model_call_failed"),
        (FailureKind.NOT_CONFIGURED, 502, "model_call_failed"),
    ],
)
def test_a_failed_model_call_stores_nothing(
    client: TestClient,
    firm: Firm,
    model: TranscriptModel,
    owner_engine: Engine,
    kind: FailureKind,
    status: int,
    code: str,
) -> None:
    model.answer(TRANSCRIPT, ModelCallError(kind, "provider said no; key sk-secret"))

    response = client.post("/proposals", json={"transcript": TRANSCRIPT}, headers=firm.auth)

    assert response.status_code == status
    body = response.json()
    assert body["code"] == code
    assert body["failure_kind"] == kind.value
    assert "sk-secret" not in response.text  # the provider's message is not passed on
    assert proposal_count(owner_engine) == 0
    if status == 503:
        assert int(response.headers["retry-after"]) >= 1


def test_after_a_failure_the_same_transcript_can_be_sent_again(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    model.answer(TRANSCRIPT, ModelCallError(FailureKind.TIMEOUT, "slow"))
    assert client.post("/proposals", json={"transcript": TRANSCRIPT}, headers=firm.auth).is_error

    assert create_proposal(client, firm, model)["total"] == ANSWER_TOTAL


# ---------------------------------------------------------------------------------- price changes


def test_changing_the_fee_table_leaves_an_existing_proposal_unchanged(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    before = create_proposal(client, firm, model)
    document_before = markdown(client, firm, before["id"])
    doubled = [{**row, "unit_price": row["unit_price"] * 2} for row in FEE_TABLE]
    doubled[1]["free_units"] = 0

    put_fee_table(client, firm, doubled)

    after = get(client, firm, before["id"])
    assert after == before
    assert after["total"] == ANSWER_TOTAL
    assert markdown(client, firm, before["id"]) == document_before


def test_editing_after_a_price_change_still_uses_the_proposals_own_prices(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    put_fee_table(client, firm, [{**row, "unit_price": 1} for row in FEE_TABLE])
    k1 = proposal["lines"][1]

    edited = patch(client, firm, proposal["id"], {"change": [{"line_id": k1["id"], "quantity": 6}]})

    assert edited.status_code == 200
    assert edited.json()["lines"][1]["line_total"] == (6 - 2) * 7_500
    assert edited.json()["fee_table_version"] == 1


def test_a_new_proposal_uses_the_new_prices(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    put_fee_table(client, firm, [{**row, "unit_price": row["unit_price"] + 100} for row in FEE_TABLE])

    body = create_proposal(client, firm, model)

    assert body["fee_table_version"] == 2
    assert body["total"] == (90_000 + 100) + 3 * (7_500 + 100)


# ---------------------------------------------------------------------------------- editing


def test_an_edit_changes_the_total_and_the_rendered_total_together(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    assert rendered_total(markdown(client, firm, proposal["id"])) == "$1,125.00"
    k1 = proposal["lines"][1]

    response = patch(client, firm, proposal["id"], {"change": [{"line_id": k1["id"], "quantity": 10}]})

    assert response.status_code == 200
    edited = response.json()
    assert edited["total"] == 90_000 + 8 * 7_500
    assert rendered_total(markdown(client, firm, proposal["id"])) == "$1,500.00"
    assert edited["revision"] == 2


def test_lines_can_be_removed_and_services_added(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    ret = proposal["lines"][0]

    response = patch(
        client,
        firm,
        proposal["id"],
        {"remove": [ret["id"]], "add": [{"code": "book", "quantity": 12}]},
    )

    assert response.status_code == 200
    lines = response.json()["lines"]
    assert [(line["code"], line["source"], line["line_total"]) for line in lines] == [
        ("K1", "extracted", 3 * 7_500),
        ("BOOK", "added", 12 * 35_000),
    ]
    assert lines[1]["evidence"] is None
    assert response.json()["total"] == 3 * 7_500 + 12 * 35_000


def test_added_services_come_from_the_proposals_fee_table_version(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    newer = [*FEE_TABLE, {"code": "NEW", "name": "New", "unit_price": 1, "rule": "per_unit"}]
    newer[2] = {**newer[2], "unit_price": 1}
    put_fee_table(client, firm, newer)

    not_in_version = patch(client, firm, proposal["id"], {"add": [{"code": "NEW", "quantity": 1}]})
    old_price = patch(client, firm, proposal["id"], {"add": [{"code": "BOOK", "quantity": 1}]})

    assert not_in_version.status_code == 422
    assert not_in_version.json()["errors"][0]["code"] == "unknown_code"
    assert old_price.json()["lines"][-1]["unit_price"] == 35_000


def test_every_problem_with_an_edit_is_reported_and_nothing_changes(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    ret, k1 = proposal["lines"]

    response = patch(
        client,
        firm,
        proposal["id"],
        {
            "change": [
                {"line_id": ret["id"], "quantity": 0},
                {"line_id": str(uuid4()), "quantity": 2},
                {"line_id": k1["id"], "quantity": 4},
            ],
            "remove": [k1["id"]],
            "add": [{"code": "RET", "quantity": 1}, {"code": "NOPE", "quantity": 1}],
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "invalid_line_edits"
    assert {(error["path"], error["code"]) for error in body["errors"]} == {
        ("change[0].quantity", "invalid_quantity"),
        ("change[1].line_id", "unknown_line"),
        ("change[2].line_id", "conflicting_edit"),
        ("remove[0]", "conflicting_edit"),
        ("add[0].code", "already_on_proposal"),
        ("add[1].code", "unknown_code"),
    }
    assert get(client, firm, proposal["id"]) == proposal


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"change": [{"line_id": "not-a-uuid", "quantity": 1}]},
        {"change": [{"line_id": str(uuid4()), "quantity": "2"}]},
        {"add": [{"code": "RET", "quantity": 1.0}]},
        {"price": 1},
    ],
    ids=["empty", "bad-id", "string-quantity", "float-quantity", "unknown-field"],
)
def test_malformed_edits_are_refused(
    client: TestClient, firm: Firm, model: TranscriptModel, body: dict[str, Any]
) -> None:
    proposal = create_proposal(client, firm, model)

    response = patch(client, firm, proposal["id"], body)

    assert response.status_code == 422


def test_an_edit_against_an_old_revision_is_refused(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    k1 = proposal["lines"][1]
    change = {"change": [{"line_id": k1["id"], "quantity": 3}]}
    assert patch(client, firm, proposal["id"], {**change, "expected_revision": 1}).is_success

    stale = patch(client, firm, proposal["id"], {**change, "expected_revision": 1})

    assert stale.status_code == 409
    assert stale.json()["code"] == "revision_conflict"
    assert stale.json()["current_revision"] == 2


def test_resolving_against_an_old_revision_is_refused(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    k1 = proposal["lines"][1]
    patch(client, firm, proposal["id"], {"change": [{"line_id": k1["id"], "quantity": 3}]})
    item = proposal["review_items"][0]

    response = client.post(
        f"/proposals/{proposal['id']}/review_items/{item['id']}/resolve",
        json={"note": "No discount", "expected_revision": 1},
        headers=firm.auth,
    )

    assert response.status_code == 409
    assert response.json()["current_revision"] == 2
    assert get(client, firm, proposal["id"])["review_items"][0]["status"] == "open"


def test_concurrent_edits_are_applied_one_after_the_other(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    k1 = proposal["lines"][1]

    def set_quantity(quantity: int) -> Any:
        return patch(
            client, firm, proposal["id"], {"change": [{"line_id": k1["id"], "quantity": quantity}]}
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert all(response.is_success for response in pool.map(set_quantity, range(3, 8)))

    final = get(client, firm, proposal["id"])
    assert final["revision"] == 6
    assert final["lines"][1]["line_total"] == (final["lines"][1]["quantity"] - 2) * 7_500


# ---------------------------------------------------------------------------------- review items


def test_resolving_the_last_review_item_makes_the_proposal_a_draft(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)

    response = resolve(client, firm, proposal)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["open_review_count"] == 0
    item = body["review_items"][0]
    assert item["status"] == "resolved"
    assert item["resolution_note"] == "Told the client we do not discount."
    assert item["resolved_at"] is not None


def test_a_proposal_stays_in_review_while_any_item_is_open(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    two_items = answer(
        review_items=[
            *ANSWER.model_dump()["review_items"],
            {"reason": "Maybe bookkeeping", "evidence": ""},
        ]
    )
    proposal = create_proposal(client, firm, model, answer=two_items)

    body = resolve(client, firm, proposal, index=1).json()

    assert body["status"] == "needs_review"
    assert body["open_review_count"] == 1


def test_a_review_item_cannot_be_resolved_twice(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)
    resolve(client, firm, proposal)

    again = resolve(client, firm, proposal)

    assert again.status_code == 409
    assert again.json()["code"] == "review_item_already_resolved"


def test_a_review_item_of_another_proposal_is_not_found(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    first = create_proposal(client, firm, model)
    second = create_proposal(client, firm, model, transcript=TRANSCRIPT + "\nAdvisor: Bye.")
    item = second["review_items"][0]

    response = client.post(
        f"/proposals/{first['id']}/review_items/{item['id']}/resolve",
        json={"note": "x"},
        headers=firm.auth,
    )

    assert response.status_code == 404
    assert response.json()["code"] == "review_item_not_found"


@pytest.mark.parametrize("note", ["", "   ", "x" * 1_001], ids=["empty", "blank", "too-long"])
def test_a_resolution_needs_a_short_note(
    client: TestClient, firm: Firm, model: TranscriptModel, note: str
) -> None:
    proposal = create_proposal(client, firm, model)
    item = proposal["review_items"][0]

    response = client.post(
        f"/proposals/{proposal['id']}/review_items/{item['id']}/resolve",
        json={"note": note},
        headers=firm.auth,
    )

    assert response.status_code == 422
    assert get(client, firm, proposal["id"])["status"] == "needs_review"


# ---------------------------------------------------------------------------------- document


def test_the_document_shows_firm_client_lines_and_total_but_no_review_items(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)

    response = client.get(f"/proposals/{proposal['id']}/document", headers=firm.auth)

    assert response.headers["content-type"].startswith("text/markdown")
    document = response.text
    assert document.startswith("# Proposal for Pat Doe")
    assert "**Prepared by:** Northwind Tax" in document
    assert proposal["open_review_count"] == 1
    assert "review" not in document.lower()  # review items are for the firm, not the client
    assert "| Personal return | 1 | $900.00 | per unit | $900.00 |" in document
    assert "| K\\-1 forms" not in document  # hyphens are left alone
    assert "| K-1 forms | 5 | $75.00 | first 2 free | $225.00 |" in document
    assert rendered_total(document) == "$1,125.00"


def test_the_html_document_escapes_everything_from_the_call(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    hostile = "<script>alert(1)</script>"
    transcript = f"{TRANSCRIPT}\nPat Doe: Call me {hostile} please."
    proposal = create_proposal(
        client,
        firm,
        model,
        transcript=transcript,
        answer=answer(
            client_name=f"Pat {hostile}",
            review_items=[{"reason": hostile, "evidence": f"Call me {hostile} please."}],
        ),
    )

    response = client.get(
        f"/proposals/{proposal['id']}/document", params={"format": "html"}, headers=firm.auth
    )

    assert response.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "<script>" not in response.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.text
    assert "<td class=num>$1,125.00</td></tr></tfoot>" in response.text


def test_an_unknown_document_format_is_refused(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    proposal = create_proposal(client, firm, model)

    response = client.get(
        f"/proposals/{proposal['id']}/document", params={"format": "pdf"}, headers=firm.auth
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------------- listing


def test_proposals_are_listed_newest_first_with_totals(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    older = create_proposal(client, firm, model)
    newer = create_proposal(
        client, firm, model, transcript=TRANSCRIPT + "\nAdvisor: Bye.", answer=answer(review_items=[])
    )

    items = client.get("/proposals", headers=firm.auth).json()["items"]

    assert [item["id"] for item in items] == [newer["id"], older["id"]]
    assert [(item["status"], item["total"], item["line_count"], item["open_review_count"]) for item in items] == [
        ("draft", ANSWER_TOTAL, 2, 0),
        ("needs_review", ANSWER_TOTAL, 2, 1),
    ]


def test_the_list_can_be_filtered_by_status(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    in_review = create_proposal(client, firm, model)
    create_proposal(
        client, firm, model, transcript=TRANSCRIPT + "\nAdvisor: Bye.", answer=answer(review_items=[])
    )

    items = client.get("/proposals", params={"status": "needs_review"}, headers=firm.auth).json()

    assert [item["id"] for item in items["items"]] == [in_review["id"]]


def test_the_list_pages_through_every_proposal_exactly_once(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    created = {
        create_proposal(client, firm, model, transcript=f"{TRANSCRIPT}\nAdvisor: Call {n}.")["id"]
        for n in range(5)
    }

    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = client.get("/proposals", params=params, headers=firm.auth).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert len(seen) == len(created) == 5
    assert set(seen) == created


@pytest.mark.parametrize("cursor", ["nonsense", "MjAyNnxub3QtYS11dWlk"], ids=["garbage", "bad-id"])
def test_an_invalid_cursor_is_refused(client: TestClient, firm: Firm, cursor: str) -> None:
    response = client.get("/proposals", params={"cursor": cursor}, headers=firm.auth)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_cursor"


# ---------------------------------------------------------------------------------- isolation


def test_three_firms_see_and_change_only_their_own_proposals(
    client: TestClient, model: TranscriptModel
) -> None:
    firms = [firm_with_proposal(client, model, name) for name in ("Alpha", "Beta", "Gamma")]

    for firm, own in firms:
        listed = client.get("/proposals", headers=firm.auth).json()["items"]
        assert [item["id"] for item in listed] == [own["id"]]

        for other, theirs in firms:
            if other is firm:
                continue
            pid = theirs["id"]
            line, item = theirs["lines"][0], theirs["review_items"][0]
            requests: list[tuple[str, str, dict[str, Any] | None]] = [
                ("GET", f"/proposals/{pid}", None),
                ("GET", f"/proposals/{pid}/document", None),
                ("PATCH", f"/proposals/{pid}/line_items", {"remove": [line["id"]]}),
                ("POST", f"/proposals/{pid}/review_items/{item['id']}/resolve", {"note": "x"}),
            ]
            for method, path, body in requests:
                response = client.request(method, path, json=body, headers=firm.auth)
                assert response.status_code == 404, (method, path, response.text)

    for firm, own in firms:
        assert get(client, firm, own["id"]) == own


def test_a_firm_cannot_add_a_line_using_another_firms_line_id(
    client: TestClient, model: TranscriptModel
) -> None:
    alpha, alpha_proposal = firm_with_proposal(client, model, "Alpha")
    beta, beta_proposal = firm_with_proposal(client, model, "Beta")

    response = patch(
        client,
        beta,
        beta_proposal["id"],
        {"change": [{"line_id": alpha_proposal["lines"][0]["id"], "quantity": 9}]},
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "unknown_line"
    assert get(client, alpha, alpha_proposal["id"]) == alpha_proposal
