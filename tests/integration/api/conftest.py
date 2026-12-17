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
from t2p.domain.extraction import ModelExtraction
from t2p.llm import ModelGateway, RetryPolicy
from t2p.main import create_app
from tests.fakes import TranscriptModel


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
def model() -> TranscriptModel:
    """The model the app talks to; tests set its answers per transcript."""
    return TranscriptModel()


@pytest.fixture
def app(app_engine: Engine, model: TranscriptModel) -> FastAPI:
    # run_workers=False: tests drive the import queue themselves, so what they observe is
    # never a race with a background thread.
    gateway = ModelGateway(model, RetryPolicy(max_attempts=1))
    return create_app(Settings(), engine=app_engine, gateway=gateway, run_workers=False)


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


# A small fee table and a call that uses it. Codes and prices live only in tests.
FEE_TABLE: list[dict[str, Any]] = [
    {"code": "RET", "name": "Personal return", "unit_price": 90_000, "rule": "per_unit"},
    {
        "code": "K1",
        "name": "K-1 forms",
        "unit_price": 7_500,
        "rule": "per_unit_after_free",
        "free_units": 2,
        "quantity_hint": "Total K-1s received",
    },
    {"code": "BOOK", "name": "Monthly bookkeeping", "unit_price": 35_000, "rule": "per_unit"},
]
TRANSCRIPT = (
    "Advisor: Welcome, Pat.\n"
    "Pat Doe: I need my personal return done.\n"
    "Pat Doe: I also get five K-1s from partnerships.\n"
    "Pat Doe: Could you give me a discount?"
)
ANSWER = ModelExtraction.model_validate(
    {
        "client_name": "Pat Doe",
        "line_items": [
            {"code": "RET", "quantity": 1, "evidence": "I need my personal return done."},
            {"code": "K1", "quantity": 5, "evidence": "I also get five K-1s from partnerships."},
        ],
        "review_items": [
            {"reason": "Asked for a discount", "evidence": "Could you give me a discount?"}
        ],
    }
)
# 1 x $900 + (5 - 2 free) x $75
ANSWER_TOTAL = 90_000 + 3 * 7_500


def put_fee_table(client: TestClient, firm: Firm, rows: list[dict[str, Any]] = FEE_TABLE) -> None:
    response = client.put("/fee-table", json=rows, headers=firm.auth)
    assert response.status_code == 200, response.text


def create_proposal(
    client: TestClient,
    firm: Firm,
    model: TranscriptModel,
    *,
    transcript: str = TRANSCRIPT,
    answer: ModelExtraction = ANSWER,
) -> dict[str, Any]:
    """Create a proposal through the API, with the model answering ``answer``."""
    model.answer(transcript, answer)
    response = client.post("/proposals", json={"transcript": transcript}, headers=firm.auth)
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def firm_with_proposal(
    client: TestClient, model: TranscriptModel, name: str = "Test Firm"
) -> tuple[Firm, dict[str, Any]]:
    firm = sign_up(client, name)
    put_fee_table(client, firm)
    return firm, create_proposal(client, firm, model, transcript=f"{TRANSCRIPT}\n({name})")


def drain_imports(app: FastAPI, model: TranscriptModel, *, passes: int = 10) -> int:
    """Work through every queued import item, as the background workers would.

    Returns how many items were worked on. Runs a bounded number of passes so a test can
    never hang on an item that keeps being queued again.
    """
    from t2p.llm import ModelGateway, RetryPolicy
    from t2p.workers.imports import work_once

    gateway = ModelGateway(model, RetryPolicy(max_attempts=1))
    worked = 0
    for _ in range(passes):
        did = work_once(app.state.engine, gateway, lease_seconds=60)
        worked += did
        if did == 0:
            break
    return worked
