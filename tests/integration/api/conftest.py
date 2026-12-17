"""An API client wired to the test database, plus helpers to create firms through the API."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from t2p.config import Settings
from t2p.main import create_app


@dataclass(frozen=True)
class Firm:
    """A firm created through POST /firms, with the credentials it was given."""

    id: UUID
    api_key: str
    webhook_secret: str

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}


@pytest.fixture
def app(app_engine: Engine) -> FastAPI:
    return create_app(Settings(), engine=app_engine)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def sign_up(client: TestClient, name: str = "Test Firm", **overrides: Any) -> Firm:
    response = client.post(
        "/firms", json={"name": name, "contact_email": "owner@firm.example", **overrides}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return Firm(id=UUID(body["id"]), api_key=body["api_key"], webhook_secret=body["webhook_secret"])
