"""Sending a proposal and the signing webhook, end to end.

The webhook authenticates by HMAC signature, so these tests sign bodies with each firm's own
secret (the one it received at sign-up) and check every case the brief names: a good event
moves the status, a bad signature is rejected, a replay is ignored, and a correctly signed
event for one firm that names another firm's proposal changes nothing.
"""

import hashlib
import hmac
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.integration.api.conftest import (
    ANSWER,
    TRANSCRIPT,
    Firm,
    create_proposal,
    put_fee_table,
    sign_up,
)

pytestmark = pytest.mark.integration


def no_review():
    from t2p.domain.extraction import ModelExtraction

    return ModelExtraction.model_validate({**ANSWER.model_dump(), "review_items": []})


@pytest.fixture
def firm(client: TestClient) -> Firm:
    firm = sign_up(client, "Northwind Tax")
    put_fee_table(client, firm)
    return firm


def a_sent_proposal(client: TestClient, firm: Firm, model, *, transcript: str = TRANSCRIPT) -> dict[str, Any]:
    """A draft proposal (no review items) that has been sent for signature."""
    proposal = create_proposal(client, firm, model, transcript=transcript, answer=no_review())
    sent = client.post(f"/proposals/{proposal['id']}/send", headers=firm.auth)
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "sent"
    return sent.json()


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_event(
    client: TestClient,
    firm: Firm,
    proposal_id: str,
    *,
    event: str = "signed",
    secret: str | None = None,
    signature: str | None = None,
    event_id: str | None = None,
    body: bytes | None = None,
):
    payload = body if body is not None else json.dumps(
        {
            "proposal_id": proposal_id,
            "event": event,
            "timestamp": "2026-12-17T10:00:00Z",
            **({"event_id": event_id} if event_id else {}),
        }
    ).encode()
    secret = secret if secret is not None else firm.webhook_secret
    header = signature if signature is not None else sign(secret, payload)
    return client.post(
        f"/webhooks/esign/{firm.id}",
        content=payload,
        headers={"X-Signature": header, "Content-Type": "application/json"},
    )


# ---------------------------------------------------------------------------------- send


def test_a_draft_proposal_can_be_sent(client: TestClient, firm: Firm, model) -> None:
    proposal = create_proposal(client, firm, model, answer=no_review())

    response = client.post(f"/proposals/{proposal['id']}/send", headers=firm.auth)

    assert response.status_code == 200
    assert response.json()["status"] == "sent"


def test_sending_is_refused_while_a_review_item_is_open(client: TestClient, firm: Firm, model) -> None:
    proposal = create_proposal(client, firm, model)  # default answer has a review item
    assert proposal["status"] == "needs_review"

    response = client.post(f"/proposals/{proposal['id']}/send", headers=firm.auth)

    assert response.status_code == 409
    assert response.json()["code"] == "proposal_has_open_reviews"
    assert client.get(f"/proposals/{proposal['id']}", headers=firm.auth).json()["status"] == "needs_review"


def test_a_proposal_can_be_sent_after_its_reviews_are_resolved(client: TestClient, firm: Firm, model) -> None:
    proposal = create_proposal(client, firm, model)
    item = proposal["review_items"][0]
    client.post(
        f"/proposals/{proposal['id']}/review_items/{item['id']}/resolve",
        json={"note": "No discount."},
        headers=firm.auth,
    )

    response = client.post(f"/proposals/{proposal['id']}/send", headers=firm.auth)

    assert response.status_code == 200
    assert response.json()["status"] == "sent"


def test_sending_twice_is_a_no_op(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)

    again = client.post(f"/proposals/{sent['id']}/send", headers=firm.auth)

    assert again.status_code == 200
    assert again.json()["status"] == "sent"


def test_a_sent_proposal_can_no_longer_be_edited(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    line = sent["lines"][0]

    response = client.patch(
        f"/proposals/{sent['id']}/line_items",
        json={"change": [{"line_id": line["id"], "quantity": 9}]},
        headers=firm.auth,
    )

    assert response.status_code == 409
    assert response.json()["code"] == "proposal_not_editable"


# ---------------------------------------------------------------------------------- webhook: happy path


@pytest.mark.parametrize(("event", "status"), [("signed", "signed"), ("declined", "declined")])
def test_a_correctly_signed_event_moves_the_status(
    client: TestClient, firm: Firm, model, event: str, status: str
) -> None:
    sent = a_sent_proposal(client, firm, model)

    response = post_event(client, firm, sent["id"], event=event)

    assert response.status_code == 200
    assert response.json() == {"status": status, "applied": True}
    assert client.get(f"/proposals/{sent['id']}", headers=firm.auth).json()["status"] == status


# ---------------------------------------------------------------------------------- bad signatures


@pytest.mark.parametrize(
    "signature",
    ["", "deadbeef", "not-hex-" * 8, "0" * 64],
    ids=["empty", "short", "wrong-length-ish", "wrong-digest"],
)
def test_a_bad_signature_is_rejected_and_nothing_changes(
    client: TestClient, firm: Firm, model, signature: str
) -> None:
    sent = a_sent_proposal(client, firm, model)

    response = post_event(client, firm, sent["id"], signature=signature)

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_signature"
    assert client.get(f"/proposals/{sent['id']}", headers=firm.auth).json()["status"] == "sent"


def test_a_missing_signature_header_is_rejected(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    body = json.dumps({"proposal_id": sent["id"], "event": "signed", "timestamp": "2026-12-17T10:00:00Z"}).encode()

    response = client.post(f"/webhooks/esign/{firm.id}", content=body)

    assert response.status_code == 401


def test_a_signature_from_the_wrong_secret_is_rejected(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)

    response = post_event(client, firm, sent["id"], secret="not-the-real-secret")

    assert response.status_code == 401
    assert client.get(f"/proposals/{sent['id']}", headers=firm.auth).json()["status"] == "sent"


def test_tampering_with_the_body_after_signing_is_rejected(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    body = json.dumps({"proposal_id": sent["id"], "event": "signed", "timestamp": "2026-12-17T10:00:00Z"}).encode()
    signature = sign(firm.webhook_secret, body)
    tampered = body.replace(b"signed", b"declined")

    response = client.post(
        f"/webhooks/esign/{firm.id}",
        content=tampered,
        headers={"X-Signature": signature},
    )

    assert response.status_code == 401


def test_a_sha256_prefixed_signature_is_accepted(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    body = json.dumps({"proposal_id": sent["id"], "event": "signed", "timestamp": "2026-12-17T10:00:00Z"}).encode()

    response = post_event(client, firm, sent["id"], body=body, signature="sha256=" + sign(firm.webhook_secret, body))

    assert response.status_code == 200


# ---------------------------------------------------------------------------------- replay


def test_the_same_event_sent_twice_is_ignored(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    body = json.dumps({"proposal_id": sent["id"], "event": "signed", "timestamp": "2026-12-17T10:00:00Z", "event_id": "evt-1"}).encode()

    first = post_event(client, firm, sent["id"], body=body)
    second = post_event(client, firm, sent["id"], body=body)

    assert first.json() == {"status": "signed", "applied": True}
    assert second.status_code == 200
    assert second.json() == {"status": "signed", "applied": False}


def test_a_byte_identical_replay_without_an_event_id_is_also_ignored(
    client: TestClient, firm: Firm, model
) -> None:
    sent = a_sent_proposal(client, firm, model)
    body = json.dumps({"proposal_id": sent["id"], "event": "signed", "timestamp": "2026-12-17T10:00:00Z"}).encode()

    first = post_event(client, firm, sent["id"], body=body)
    second = post_event(client, firm, sent["id"], body=body)

    assert first.json()["applied"] is True
    assert second.json()["applied"] is False


def test_a_declined_after_a_signed_does_not_flip_the_status(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    post_event(client, firm, sent["id"], event="signed", event_id="a")

    later = post_event(client, firm, sent["id"], event="declined", event_id="b")

    # The proposal already reached a final state; a second, different event is refused.
    assert later.status_code == 409
    assert later.json()["code"] == "proposal_not_sent"
    assert client.get(f"/proposals/{sent['id']}", headers=firm.auth).json()["status"] == "signed"


# ---------------------------------------------------------------------------------- cross-firm


def test_a_signed_event_for_another_firms_proposal_changes_nothing(
    client: TestClient, model
) -> None:
    alpha = sign_up(client, "Alpha")
    beta = sign_up(client, "Beta")
    for firm in (alpha, beta):
        put_fee_table(client, firm)
    alpha_proposal = a_sent_proposal(client, alpha, model, transcript=TRANSCRIPT + "\nalpha")

    # Beta signs the event correctly with Beta's own secret, but names Alpha's proposal.
    response = post_event(client, beta, alpha_proposal["id"], event="signed")

    assert response.status_code == 404
    assert response.json()["code"] == "proposal_not_found"
    # Alpha's proposal is untouched.
    assert client.get(f"/proposals/{alpha_proposal['id']}", headers=alpha.auth).json()["status"] == "sent"


def test_an_event_for_an_unknown_firm_is_rejected_like_a_bad_signature(
    client: TestClient, firm: Firm, model
) -> None:
    from uuid import uuid4

    sent = a_sent_proposal(client, firm, model)
    body = json.dumps({"proposal_id": sent["id"], "event": "signed", "timestamp": "2026-12-17T10:00:00Z"}).encode()

    response = client.post(
        f"/webhooks/esign/{uuid4()}",
        content=body,
        headers={"X-Signature": sign(firm.webhook_secret, body)},
    )

    assert response.status_code == 401  # same uniform rejection; does not reveal the firm is unknown


# ---------------------------------------------------------------------------------- bad bodies


def test_an_oversized_body_is_rejected(client: TestClient, firm: Firm) -> None:
    response = client.post(
        f"/webhooks/esign/{firm.id}",
        content=b"x" * (64 * 1024 + 1),
        headers={"X-Signature": "0" * 64},
    )

    assert response.status_code == 401


def test_a_signed_proposal_cannot_be_sent_again(client: TestClient, firm: Firm, model) -> None:
    sent = a_sent_proposal(client, firm, model)
    post_event(client, firm, sent["id"], event="signed")

    response = client.post(f"/proposals/{sent['id']}/send", headers=firm.auth)

    assert response.status_code == 409
    assert response.json()["code"] == "proposal_not_sendable"
    assert response.json()["status"] == "signed"


def test_an_event_for_a_proposal_that_was_never_sent_is_refused(client: TestClient, firm: Firm, model) -> None:
    proposal = create_proposal(client, firm, model, answer=no_review())  # draft, not sent

    response = post_event(client, firm, proposal["id"], event="signed")

    assert response.status_code == 409
    assert response.json()["code"] == "proposal_not_sent"


@pytest.mark.parametrize(
    "payload",
    [
        {"proposal_id": "not-a-uuid", "event": "signed", "timestamp": "2026-12-17T10:00:00Z"},
        {"event": "signed", "timestamp": "2026-12-17T10:00:00Z"},
        {"proposal_id": "00000000-0000-0000-0000-000000000000", "event": "maybe", "timestamp": "2026-12-17T10:00:00Z"},
        {"proposal_id": "00000000-0000-0000-0000-000000000000", "event": "signed", "timestamp": "not a date"},
    ],
    ids=["bad-uuid", "missing-field", "bad-event", "bad-timestamp"],
)
def test_a_validly_signed_but_malformed_body_is_a_422(
    client: TestClient, firm: Firm, payload: dict[str, Any]
) -> None:
    body = json.dumps(payload).encode()

    response = client.post(
        f"/webhooks/esign/{firm.id}",
        content=body,
        headers={"X-Signature": sign(firm.webhook_secret, body)},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_event"
