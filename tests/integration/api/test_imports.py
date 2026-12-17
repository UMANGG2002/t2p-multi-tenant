"""Batch imports end to end: queue, work through, skip duplicates, record failures, isolate.

The model is a test double answering per transcript; the queue is drained the way the
background workers would, so each test sees a finished batch.
"""

from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.domain.extraction import ModelExtraction
from t2p.llm import FailureKind, ModelCallError
from tests.fakes import TranscriptModel
from tests.integration.api.conftest import (
    ANSWER,
    ANSWER_TOTAL,
    TRANSCRIPT,
    Firm,
    drain_imports,
    put_fee_table,
    sign_up,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def firm(client: TestClient) -> Firm:
    firm = sign_up(client, "Northwind Tax")
    put_fee_table(client, firm)
    return firm


def call(number: int) -> str:
    """A transcript that is clearly its own call, not a variant of another."""
    return (
        f"Advisor: Good morning, this is call number {number}.\n"
        f"Client {number}: I need my personal return done this year.\n"
        f"Client {number}: And I receive five K-1s from the partnerships I am in.\n"
        f"Advisor: Noted, client {number}. I will put that together."
    )


def answer_for(name: str, number: int = 1) -> ModelExtraction:
    """What the model "finds" in call(number). The evidence is quoted from that transcript,
    so the real grounding check passes and every line is priced."""
    return ModelExtraction.model_validate(
        {
            "client_name": name,
            "line_items": [
                {
                    "code": "RET",
                    "quantity": 1,
                    "evidence": "I need my personal return done this year.",
                },
                {
                    "code": "K1",
                    "quantity": 5,
                    "evidence": "And I receive five K-1s from the partnerships I am in.",
                },
            ],
            "review_items": [],
        }
    )


def start(
    client: TestClient,
    firm: Firm,
    model: TranscriptModel,
    transcripts: list[dict[str, Any]],
    *,
    label: str = "October calls",
    answers: bool = True,
) -> dict[str, Any]:
    if answers:
        for index, entry in enumerate(transcripts):
            model.answer(entry["transcript"], answer_for(f"Client {index}", index))
    response = client.post(
        "/imports", json={"label": label, "transcripts": transcripts}, headers=firm.auth
    )
    assert response.status_code == 202, response.text
    body: dict[str, Any] = response.json()
    return body


def get(client: TestClient, firm: Firm, batch_id: str) -> dict[str, Any]:
    response = client.get(f"/imports/{batch_id}", headers=firm.auth)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def outcomes(batch: dict[str, Any]) -> list[tuple[str, str | None]]:
    return [(item["state"], item["outcome"]) for item in batch["items"]]


# ---------------------------------------------------------------------------------- queueing


def test_an_import_queues_every_transcript_and_returns_at_once(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    transcripts = [
        {"transcript": call(1), "reference": "call-1.txt"},
        {"transcript": call(2), "reference": "call-2.txt"},
        {"transcript": call(3)},
    ]

    batch = start(client, firm, model, transcripts)

    assert batch["status"] == "running"
    assert batch["label"] == "October calls"
    assert batch["counts"] == {
        "queued": 3,
        "working": 0,
        "done": 0,
        "skipped": 0,
        "failed": 0,
        "total": 3,
        "finished": 0,
    }
    assert [item["reference"] for item in batch["items"]] == ["call-1.txt", "call-2.txt", None]
    assert [item["position"] for item in batch["items"]] == [0, 1, 2]
    assert model.transcripts == []  # nothing is priced during the request
    assert get(client, firm, batch["id"]) == batch


def test_the_location_header_points_at_the_import(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    model.answer(call(1), answer_for("A"))

    response = client.post(
        "/imports",
        json={"label": "One", "transcripts": [{"transcript": call(1)}]},
        headers=firm.auth,
    )

    assert response.headers["location"] == f"/imports/{response.json()['id']}"


@pytest.mark.parametrize(
    "body",
    [
        {"label": "x", "transcripts": []},
        {"label": "", "transcripts": [{"transcript": "a"}]},
        {"label": "   ", "transcripts": [{"transcript": "a"}]},
        {"transcripts": [{"transcript": "a"}]},
        {"label": "x", "transcripts": [{"transcript": "a", "price": 1}]},
        {"label": "x", "transcripts": [{"transcript": "a"}], "force": True},
        {"label": "x", "transcripts": [{"transcript": "a"} for _ in range(501)]},
    ],
    ids=["no-items", "blank-label", "whitespace-label", "no-label", "unknown-item-field", "unknown-field", "too-many"],
)
def test_a_malformed_import_is_refused(client: TestClient, firm: Firm, body: dict[str, Any]) -> None:
    response = client.post("/imports", json=body, headers=firm.auth)

    assert response.status_code == 422


# ---------------------------------------------------------------------------------- working through


def test_every_queued_transcript_becomes_a_proposal(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    batch = start(client, firm, model, [{"transcript": call(n)} for n in range(1, 4)])

    drain_imports(app, model)

    finished = get(client, firm, batch["id"])
    assert finished["status"] == "finished"
    assert finished["counts"]["done"] == 3
    assert outcomes(finished) == [("done", None)] * 3
    for item in finished["items"]:
        assert item["proposal_id"] is not None
        proposal = client.get(f"/proposals/{item['proposal_id']}", headers=firm.auth).json()
        assert proposal["total"] == ANSWER_TOTAL

    listed = client.get("/proposals", headers=firm.auth).json()["items"]
    assert len(listed) == 3


def test_items_are_worked_in_the_order_they_arrived(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    transcripts = [{"transcript": call(n)} for n in range(1, 5)]
    start(client, firm, model, transcripts)

    drain_imports(app, model)

    assert model.transcripts == [entry["transcript"] for entry in transcripts]


def test_draining_an_empty_queue_does_nothing(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    assert drain_imports(app, model) == 0


# ---------------------------------------------------------------------------------- duplicates


def test_the_same_transcript_twice_in_one_import_is_priced_once(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    same = call(1)
    batch = start(client, firm, model, [{"transcript": same}, {"transcript": same}])

    drain_imports(app, model)

    finished = get(client, firm, batch["id"])
    assert outcomes(finished) == [("done", None), ("skipped", "duplicate")]
    first, second = finished["items"]
    assert second["proposal_id"] == first["proposal_id"]
    assert len(client.get("/proposals", headers=firm.auth).json()["items"]) == 1


def test_a_transcript_already_imported_is_skipped(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    first = start(client, firm, model, [{"transcript": call(1)}], label="First")
    drain_imports(app, model)
    original = get(client, firm, first["id"])["items"][0]["proposal_id"]

    again = start(client, firm, model, [{"transcript": call(1)}], label="Again")
    drain_imports(app, model)

    item = get(client, firm, again["id"])["items"][0]
    assert (item["state"], item["outcome"]) == ("skipped", "duplicate")
    assert item["proposal_id"] == original


def test_a_nearly_identical_call_is_held_back_for_a_person(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    original = call(1)
    # The same call re-exported: different spacing, straight quotes, one filler word.
    variant = original.replace("Good morning", "Good morning,").replace("\n", " \n") + " "
    batch = start(client, firm, model, [{"transcript": original}, {"transcript": variant}])

    drain_imports(app, model)

    finished = get(client, firm, batch["id"])
    assert outcomes(finished) == [("done", None), ("skipped", "near_duplicate")]
    near = finished["items"][1]
    assert near["proposal_id"] == finished["items"][0]["proposal_id"]
    assert near["can_be_forced"] is True
    assert "force" in near["reason"]


def test_two_different_calls_are_both_priced(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    batch = start(client, firm, model, [{"transcript": call(1)}, {"transcript": call(2)}])

    drain_imports(app, model)

    finished = get(client, firm, batch["id"])
    assert outcomes(finished) == [("done", None), ("done", None)]
    assert finished["items"][0]["proposal_id"] != finished["items"][1]["proposal_id"]


def test_another_firms_calls_never_count_as_duplicates(
    client: TestClient, model: TranscriptModel, app: FastAPI
) -> None:
    first = sign_up(client, "Firm One")
    second = sign_up(client, "Firm Two")
    for firm in (first, second):
        put_fee_table(client, firm)
    start(client, first, model, [{"transcript": call(1)}])
    batch = start(client, second, model, [{"transcript": call(1)}])

    drain_imports(app, model)

    assert outcomes(get(client, second, batch["id"])) == [("done", None)]


# ---------------------------------------------------------------------------------- failures


def test_an_unusable_transcript_fails_on_its_own_without_spoiling_the_batch(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    batch = start(
        client,
        firm,
        model,
        [{"transcript": call(1)}, {"transcript": "   "}, {"transcript": call(2)}],
        answers=False,
    )
    model.answer(call(1), answer_for("A"))
    model.answer(call(2), answer_for("B"))

    drain_imports(app, model)

    finished = get(client, firm, batch["id"])
    assert outcomes(finished) == [
        ("done", None),
        ("failed", "invalid_transcript"),
        ("done", None),
    ]
    assert finished["counts"] == {
        "queued": 0,
        "working": 0,
        "done": 2,
        "skipped": 0,
        "failed": 1,
        "total": 3,
        "finished": 3,
    }
    assert finished["status"] == "finished"


def test_a_firm_without_a_fee_table_fails_each_item_with_a_reason(
    client: TestClient, model: TranscriptModel, app: FastAPI
) -> None:
    firm = sign_up(client, "No Services")
    batch = start(client, firm, model, [{"transcript": call(1)}])

    drain_imports(app, model)

    item = get(client, firm, batch["id"])["items"][0]
    assert (item["state"], item["outcome"]) == ("failed", "fee_table_empty")
    assert "PUT /fee-table" in item["reason"]


def test_a_model_outage_is_tried_again_then_recorded(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    model.answer(call(1), ModelCallError(FailureKind.UNAVAILABLE, "provider down; key sk-secret"))
    batch = start(client, firm, model, [{"transcript": call(1)}], answers=False)

    drain_imports(app, model, passes=12)

    item = get(client, firm, batch["id"])["items"][0]
    assert (item["state"], item["outcome"]) == ("failed", "model_failed")
    assert item["attempts"] == 3  # tried, queued again, tried, queued again, tried
    assert "unavailable" in item["reason"]
    assert "sk-secret" not in item["reason"]


def test_a_model_error_that_will_not_pass_is_recorded_at_once(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    model.answer(call(1), ModelCallError(FailureKind.AUTHENTICATION, "bad key"))
    batch = start(client, firm, model, [{"transcript": call(1)}], answers=False)

    drain_imports(app, model)

    item = get(client, firm, batch["id"])["items"][0]
    assert (item["state"], item["outcome"]) == ("failed", "model_failed")
    assert item["attempts"] == 1  # no point trying a refused key again


def test_an_outage_that_clears_lets_the_item_through(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    model.answer(call(1), ModelCallError(FailureKind.TIMEOUT, "slow"))
    batch = start(client, firm, model, [{"transcript": call(1)}], answers=False)
    drain_imports(app, model, passes=1)

    model.answer(call(1), answer_for("Recovered"))
    drain_imports(app, model)

    item = get(client, firm, batch["id"])["items"][0]
    assert (item["state"], item["outcome"]) == ("done", None)
    assert item["proposal_id"] is not None


# ---------------------------------------------------------------------------------- retry


def test_forcing_a_near_duplicate_prices_it(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    original = call(1)
    variant = original.replace("Good morning", "Good morning,")
    batch = start(client, firm, model, [{"transcript": original}, {"transcript": variant}])
    drain_imports(app, model)
    skipped = get(client, firm, batch["id"])["items"][1]

    retried = client.post(
        f"/imports/{batch['id']}/items/{skipped['id']}/retry",
        json={"force": True},
        headers=firm.auth,
    )
    drain_imports(app, model)

    assert retried.status_code == 200
    assert retried.json()["state"] == "queued"
    assert retried.json()["forced"] is True
    item = get(client, firm, batch["id"])["items"][1]
    assert (item["state"], item["outcome"]) == ("done", None)
    assert item["proposal_id"] != batch["items"][0]["proposal_id"]
    assert len(client.get("/proposals", headers=firm.auth).json()["items"]) == 2


def test_retrying_without_force_skips_a_near_duplicate_again(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    original = call(1)
    batch = start(
        client, firm, model, [{"transcript": original}, {"transcript": original + " "}]
    )
    drain_imports(app, model)
    skipped = get(client, firm, batch["id"])["items"][1]

    client.post(
        f"/imports/{batch['id']}/items/{skipped['id']}/retry",
        json={"force": False},
        headers=firm.auth,
    )
    drain_imports(app, model)

    item = get(client, firm, batch["id"])["items"][1]
    assert item["state"] == "skipped"
    assert item["attempts"] == 1  # the counter was reset by the retry


def test_retrying_a_failed_item_after_fixing_the_fee_table(
    client: TestClient, model: TranscriptModel, app: FastAPI
) -> None:
    firm = sign_up(client, "Late Setup")
    batch = start(client, firm, model, [{"transcript": call(1)}])
    drain_imports(app, model)
    failed = get(client, firm, batch["id"])["items"][0]
    assert failed["state"] == "failed"

    put_fee_table(client, firm)
    client.post(
        f"/imports/{batch['id']}/items/{failed['id']}/retry", json={}, headers=firm.auth
    )
    drain_imports(app, model)

    item = get(client, firm, batch["id"])["items"][0]
    assert (item["state"], item["outcome"]) == ("done", None)


def test_an_item_that_is_still_queued_cannot_be_retried(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    batch = start(client, firm, model, [{"transcript": call(1)}])
    item = batch["items"][0]

    response = client.post(
        f"/imports/{batch['id']}/items/{item['id']}/retry", json={}, headers=firm.auth
    )

    assert response.status_code == 409
    assert response.json()["code"] == "import_item_not_finished"


def test_a_done_item_cannot_be_retried(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    batch = start(client, firm, model, [{"transcript": call(1)}])
    drain_imports(app, model)
    done = get(client, firm, batch["id"])["items"][0]
    assert done["state"] == "done"
    assert done["can_be_retried"] is False

    response = client.post(
        f"/imports/{batch['id']}/items/{done['id']}/retry", json={}, headers=firm.auth
    )

    assert response.status_code == 409
    assert response.json()["code"] == "import_item_not_finished"
    assert get(client, firm, batch["id"])["items"][0]["proposal_id"] == done["proposal_id"]


def test_retrying_an_item_of_an_unknown_import_is_not_found(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    response = client.post(
        f"/imports/{uuid4()}/items/{uuid4()}/retry", json={}, headers=firm.auth
    )

    assert response.status_code == 404
    assert response.json()["code"] == "import_not_found"


def test_an_item_of_another_import_is_not_found(
    client: TestClient, firm: Firm, model: TranscriptModel
) -> None:
    first = start(client, firm, model, [{"transcript": call(1)}], label="First")
    second = start(client, firm, model, [{"transcript": call(2)}], label="Second")

    response = client.post(
        f"/imports/{first['id']}/items/{second['items'][0]['id']}/retry",
        json={},
        headers=firm.auth,
    )

    assert response.status_code == 404
    assert response.json()["code"] == "import_item_not_found"


def test_an_unknown_import_is_not_found(client: TestClient, firm: Firm) -> None:
    response = client.get(f"/imports/{uuid4()}", headers=firm.auth)

    assert response.status_code == 404
    assert response.json()["code"] == "import_not_found"


# ---------------------------------------------------------------------------------- listing


def test_imports_are_listed_newest_first_with_counts_but_no_transcripts(
    client: TestClient, firm: Firm, model: TranscriptModel, app: FastAPI
) -> None:
    older = start(client, firm, model, [{"transcript": call(1)}], label="September")
    drain_imports(app, model)
    newer = start(client, firm, model, [{"transcript": call(2)}], label="October")

    listed = client.get("/imports", headers=firm.auth).json()["items"]

    assert [batch["label"] for batch in listed] == ["October", "September"]
    assert [batch["id"] for batch in listed] == [newer["id"], older["id"]]
    assert [batch["status"] for batch in listed] == ["running", "finished"]
    assert listed[1]["counts"]["done"] == 1
    assert all(batch["items"] == [] for batch in listed)


def test_the_list_is_limited(client: TestClient, firm: Firm, model: TranscriptModel) -> None:
    for number in range(3):
        start(client, firm, model, [{"transcript": call(number)}], label=f"Batch {number}")

    listed = client.get("/imports", params={"limit": 2}, headers=firm.auth).json()["items"]

    assert len(listed) == 2


# ---------------------------------------------------------------------------------- isolation


def test_a_worker_never_takes_another_firms_item(
    client: TestClient, model: TranscriptModel, app: FastAPI, owner_engine: Engine
) -> None:
    firms = []
    for name in ("Alpha", "Beta", "Gamma"):
        firm = sign_up(client, name)
        put_fee_table(client, firm)
        model.answer(f"{call(1)}\n({name})", answer_for(name))
        batch = start(
            client, firm, model, [{"transcript": f"{call(1)}\n({name})"}], answers=False
        )
        firms.append((firm, batch))

    drain_imports(app, model)

    with owner_engine.connect() as connection:
        pairs = connection.execute(
            text(
                "SELECT i.firm_id, p.firm_id FROM import_items i "
                "JOIN proposals p ON p.id = i.proposal_id"
            )
        ).all()
    assert pairs, "no items produced a proposal"
    assert all(item_firm == proposal_firm for item_firm, proposal_firm in pairs)

    for firm, batch in firms:
        assert outcomes(get(client, firm, batch["id"])) == [("done", None)]
        for other, theirs in firms:
            if other is firm:
                continue
            assert client.get(f"/imports/{theirs['id']}", headers=firm.auth).status_code == 404
        listed = client.get("/imports", headers=firm.auth).json()["items"]
        assert [entry["id"] for entry in listed] == [batch["id"]]
