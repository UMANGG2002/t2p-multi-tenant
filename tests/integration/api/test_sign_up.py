"""POST /firms: what a new firm gets back, and how its credentials are stored."""

import hashlib
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.config import Settings
from t2p.security.secret_box import SecretBox, SecretBoxError
from tests.integration.api.conftest import sign_up

pytestmark = pytest.mark.integration


def test_sign_up_returns_the_firm_and_its_credentials_once(client: TestClient) -> None:
    response = client.post(
        "/firms", json={"name": "Northbeam CPAs", "contact_email": "partners@northbeam.example"}
    )

    assert response.status_code == 201
    body = response.json()
    assert UUID(body["id"])
    assert body["name"] == "Northbeam CPAs"
    assert body["contact_email"] == "partners@northbeam.example"
    assert body["fee_table_version"] is None
    assert body["api_key"].startswith("t2p_")
    assert body["webhook_secret"].startswith("whsec_")
    assert "only once" in body["notice"]


def test_the_new_key_identifies_the_new_firm(client: TestClient) -> None:
    firm = sign_up(client, "Ridgeway Tax Co")

    response = client.get("/firm", headers=firm.auth)

    assert response.status_code == 200
    assert response.json()["id"] == str(firm.id)
    assert response.json()["name"] == "Ridgeway Tax Co"


def test_credentials_are_never_returned_again(client: TestClient) -> None:
    firm = sign_up(client)

    body = client.get("/firm", headers=firm.auth).json()

    assert "api_key" not in body
    assert "webhook_secret" not in body


def test_only_a_hash_of_the_api_key_is_stored(client: TestClient, owner_engine: Engine) -> None:
    firm = sign_up(client)

    with owner_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT key_hash, key_prefix FROM api_keys WHERE firm_id = :f"), {"f": firm.id}
        ).one()
        # Search every text and bytea column in the database for the key itself.
        dump = connection.execute(
            text("SELECT string_agg(t::text, ' ') FROM (SELECT * FROM api_keys) t")
        ).scalar_one()

    assert stored.key_hash == hashlib.sha256(firm.api_key.encode()).digest()
    assert stored.key_prefix == firm.api_key[:12]
    assert firm.api_key not in dump


def test_webhook_secret_is_stored_encrypted_and_bound_to_its_firm(
    client: TestClient, owner_engine: Engine
) -> None:
    firm = sign_up(client)
    box = SecretBox.from_base64(Settings().secret_encryption_key.get_secret_value())

    with owner_engine.connect() as connection:
        ciphertext = connection.execute(
            text("SELECT webhook_secret_ciphertext FROM firms WHERE id = :f"), {"f": firm.id}
        ).scalar_one()

    assert firm.webhook_secret.encode() not in ciphertext
    assert box.decrypt(ciphertext, firm_id=firm.id) == firm.webhook_secret
    with pytest.raises(SecretBoxError):
        box.decrypt(ciphertext, firm_id=uuid4())


def test_every_sign_up_gets_distinct_credentials(client: TestClient) -> None:
    """Two firms may share a name; they never share an id, key or secret."""
    first, second = sign_up(client, "Same Name"), sign_up(client, "Same Name")

    assert first.id != second.id
    assert first.api_key != second.api_key
    assert first.webhook_secret != second.webhook_secret


# ------------------------------------------------------------------ rejected sign-ups


@pytest.mark.parametrize(
    ("body", "path"),
    [
        pytest.param({"contact_email": "a@b.example"}, "name", id="name-missing"),
        pytest.param({"name": "", "contact_email": "a@b.example"}, "name", id="name-empty"),
        pytest.param({"name": "   ", "contact_email": "a@b.example"}, "name", id="name-blank"),
        pytest.param({"name": " Firm", "contact_email": "a@b.example"}, "name", id="name-padded"),
        pytest.param({"name": "A\tB", "contact_email": "a@b.example"}, "name", id="name-tab"),
        pytest.param({"name": "x" * 201, "contact_email": "a@b.example"}, "name", id="name-long"),
        pytest.param({"name": 42, "contact_email": "a@b.example"}, "name", id="name-number"),
        pytest.param({"name": "Firm"}, "contact_email", id="email-missing"),
        pytest.param(
            {"name": "Firm", "contact_email": "not-an-email"}, "contact_email", id="email"
        ),
        pytest.param(
            {"name": "Firm", "contact_email": "a@b.example", "plan": "pro"}, "plan", id="unknown"
        ),
    ],
)
def test_invalid_sign_up_is_rejected_with_the_field_at_fault(
    client: TestClient, owner_engine: Engine, body: dict[str, object], path: str
) -> None:
    response = client.post("/firms", json=body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    problem = response.json()
    assert problem["code"] == "invalid_request"
    assert path in [error["path"] for error in problem["errors"]]
    with owner_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM firms")).scalar_one() == 0


def test_a_body_that_is_not_json_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/firms", content=b"name=Firm", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_messages_from_our_own_rules_are_plain_words(client: TestClient) -> None:
    response = client.post("/firms", json={"name": " Firm", "contact_email": "a@b.example"})

    (error,) = response.json()["errors"]
    assert error == {
        "path": "name",
        "message": "must not start or end with whitespace",
        "code": "value_error",
    }
