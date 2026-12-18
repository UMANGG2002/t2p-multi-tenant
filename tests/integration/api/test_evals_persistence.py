"""A firm's evaluation is stored: the mapping is approved once, runs and results outlive the
request (and the process), and failing cases land in the Failed Cases Inbox."""

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.fakes import TranscriptModel
from tests.integration.api.conftest import Firm, sign_up

pytestmark = pytest.mark.integration

ROWS = [
    {"code": "A1", "name": "Personal return", "unit_price": 1000, "rule": "per_unit"},
    {"code": "R9", "name": "Rental schedule", "unit_price": 500, "rule": "per_unit"},
]


def _firm_with_mapping(client: TestClient) -> Firm:
    firm = sign_up(client, "Eval Firm")
    assert client.put("/fee-table", json={"rows": ROWS}, headers=firm.auth).status_code == 200
    response = client.put(
        "/evals/mapping",
        json={"entries": [{"service": "individual_return", "code": "A1"}]},
        headers=firm.auth,
    )
    assert response.status_code == 200, response.text
    return firm


def _settled(client: TestClient, firm: Firm, run_id: str) -> dict[str, Any]:
    for _ in range(200):
        run: dict[str, Any] = client.get(f"/evals/runs/{run_id}", headers=firm.auth).json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_a_new_fee_table_version_inherits_the_approved_mapping(client: TestClient) -> None:
    firm = _firm_with_mapping(client)
    client.put("/fee-table", json={"rows": [*ROWS, {**ROWS[0], "code": "NEW", "name": "Crypto"}]}, headers=firm.auth)

    mapping = client.get("/evals/mapping", headers=firm.auth).json()

    assert mapping["status"] == "approved"
    assert mapping["carried_from"] == 1
    chosen = {e["service"]: e["chosen_code"] for e in mapping["entries"]}
    assert chosen["individual_return"] == "A1"
    assert {r["code"] for r in mapping["unmapped_rows"]} == {"R9", "NEW"}


def test_an_unmapped_row_can_become_a_service_of_the_firms_own(client: TestClient) -> None:
    firm = _firm_with_mapping(client)

    mapping = client.post(
        "/evals/services", json={"rows": [{"code": "R9"}]}, headers=firm.auth
    ).json()

    own = [e for e in mapping["entries"] if e["custom"]]
    assert [(e["service"], e["chosen_code"]) for e in own] == [("rental_schedule", "R9")]
    assert {r["code"] for r in mapping["unmapped_rows"]} == set()

    case = client.post(
        "/evals/cases",
        json={
            "name": "my-rental",
            "tag": "edge_case",
            "transcript": "Advisor: Hello.\nPat: Two rentals and my return please.",
            "definition": {
                "expected_line_items": [
                    {"service": "individual_return", "quantity": 1},
                    {"service": "rental_schedule", "quantity": 2},
                ]
            },
        },
        headers=firm.auth,
    )
    assert case.status_code == 201, case.text
    assert case.json()["expected_total"] == 1000 + 2 * 500
    assert case.json()["tag"] == "edge_case"


def test_golden_cases_carry_tags(client: TestClient) -> None:
    firm = _firm_with_mapping(client)

    tags = {c["name"]: c["tag"] for c in client.get("/evals/cases", headers=firm.auth).json()}

    assert tags["t1"] == "golden"
    assert tags["a1"] == "negative"
    assert tags["a3"] == "ambiguous"


def test_runs_and_results_are_stored_and_failures_open_in_the_inbox(
    client: TestClient, model: TranscriptModel
) -> None:
    firm = _firm_with_mapping(client)  # the fake model has no answer: every case errors

    started = client.post(
        "/evals/runs", json={"kind": "llm_judge", "cases": ["t1", "a1"], "label": "baseline"}, headers=firm.auth
    )
    assert started.status_code == 202, started.text
    run = _settled(client, firm, started.json()["id"])

    assert run["status"] == "finished"
    assert run["kind_label"] == "LLM-as-a-Judge Evaluation"
    assert run["label"] == "baseline"
    assert run["model"] == model.model_name
    assert run["prompt_version"] and run["code_version"] and run["judge_version"]
    assert [r["case"]["name"] for r in run["results"]] == ["t1", "a1"]
    assert {r["outcome"] for r in run["results"]} == {"error"}
    assert run["metrics"]["error_rate"] == 1.0

    history = client.get("/evals/runs", headers=firm.auth).json()
    assert [h["id"] for h in history] == [run["id"]]

    inbox = client.get("/evals/inbox", headers=firm.auth).json()
    assert {i["result"]["case"]["name"] for i in inbox} == {"t1", "a1"}
    assert client.get("/evals/overview", headers=firm.auth).json()["inbox_open"] == 2

    client.post(
        f"/evals/runs/{run['id']}/cases/0/classify",
        json={"classification": "accepted"},
        headers=firm.auth,
    )
    assert [i["result"]["case"]["name"] for i in client.get("/evals/inbox", headers=firm.auth).json()] == ["a1"]
    resolved = client.get("/evals/inbox?status=resolved", headers=firm.auth).json()
    assert [i["result"]["classification"] for i in resolved] == ["accepted"]


def test_rerunning_a_case_makes_a_new_run_and_keeps_the_old_one(client: TestClient) -> None:
    firm = _firm_with_mapping(client)
    first = _settled(
        client, firm, client.post("/evals/runs", json={"cases": ["t1"]}, headers=firm.auth).json()["id"]
    )

    rerun = client.post(f"/evals/runs/{first['id']}/cases/0/rerun", headers=firm.auth)
    assert rerun.status_code == 202, rerun.text
    second = _settled(client, firm, rerun.json()["id"])

    assert second["id"] != first["id"]
    assert second["kind"] == first["kind"] == "deterministic"
    assert len(client.get("/evals/runs", headers=firm.auth).json()) == 2


def test_metric_definitions_cover_both_kinds(client: TestClient) -> None:
    firm = sign_up(client, "Docs")

    definitions = client.get("/evals/metrics", headers=firm.auth).json()

    kinds = {kind for d in definitions for kind in d["applies_to"]}
    assert kinds == {"deterministic", "llm_judge"}
    assert all(d["definition"] and d["formula"] for d in definitions)
