"""Authorization: Bearer <key>. Every way of failing looks the same from outside."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.integration.api.conftest import sign_up

pytestmark = pytest.mark.integration


def test_each_key_reaches_only_its_own_firm(client: TestClient) -> None:
    northbeam, ridgeway = sign_up(client, "Northbeam CPAs"), sign_up(client, "Ridgeway Tax Co")

    assert client.get("/firm", headers=northbeam.auth).json()["name"] == "Northbeam CPAs"
    assert client.get("/firm", headers=ridgeway.auth).json()["name"] == "Ridgeway Tax Co"


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-header"),
        pytest.param({"Authorization": "Bearer"}, id="no-key"),
        pytest.param({"Authorization": "Basic dXNlcjpwYXNz"}, id="wrong-scheme"),
        pytest.param({"Authorization": "Bearer not-our-format"}, id="malformed"),
        pytest.param({"Authorization": "Bearer t2p_" + "A" * 43}, id="unknown-key"),
        pytest.param({"Authorization": "Bearer t2p_" + "A" * 500}, id="oversized"),
    ],
)
def test_requests_without_a_valid_key_get_401(client: TestClient, headers: dict[str, str]) -> None:
    sign_up(client)  # a real key exists, so "unknown" really is unknown

    response = client.get("/firm", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_api_key"


def test_a_revoked_key_gets_401(client: TestClient, owner_engine: Engine) -> None:
    firm = sign_up(client)
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE api_keys SET revoked_at = now() WHERE firm_id = :f"), {"f": firm.id}
        )

    assert client.get("/firm", headers=firm.auth).status_code == 401


def test_all_auth_failures_are_indistinguishable(client: TestClient, owner_engine: Engine) -> None:
    """Same status, headers and body whether the key is unknown, revoked or malformed."""
    revoked = sign_up(client)
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE api_keys SET revoked_at = now() WHERE firm_id = :f"), {"f": revoked.id}
        )

    responses = [
        client.get("/firm", headers=headers)
        for headers in (
            {},
            {"Authorization": "Bearer junk"},
            {"Authorization": "Bearer t2p_" + "B" * 43},
            revoked.auth,
        )
    ]

    assert len({(r.status_code, r.text, r.headers["www-authenticate"]) for r in responses}) == 1
