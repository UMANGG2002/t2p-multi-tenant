"""PUT and GET /fee-table: whole-table replacement, versioning, atomicity and isolation."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.domain.fee_table import parse_fee_table
from t2p.repositories import fee_tables as fee_table_repository
from t2p.services.fee_tables import replace_fee_table
from tests.integration.api.conftest import Firm, sign_up

pytestmark = pytest.mark.integration

FIRMS_DIR = Path(__file__).parents[3] / "data" / "firms"


def sample_table(firm: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads((FIRMS_DIR / f"{firm}.json").read_text())["fee_table"]
    return rows


def put(client: TestClient, firm: Firm, body: object) -> Any:
    return client.put("/fee-table", json=body, headers=firm.auth)


def versions_in_database(owner_engine: Engine, firm: Firm) -> list[int]:
    with owner_engine.connect() as connection:
        return list(
            connection.execute(
                text("SELECT version FROM fee_table_versions WHERE firm_id = :f ORDER BY 1"),
                {"f": firm.id},
            ).scalars()
        )


# ------------------------------------------------------------------ replacing


def test_put_saves_version_1_and_get_returns_it_unchanged(client: TestClient) -> None:
    firm = sign_up(client)
    table = sample_table("northbeam")

    saved = put(client, firm, table)
    current = client.get("/fee-table", headers=firm.auth)

    assert saved.status_code == 200
    assert saved.json()["version"] == 1
    assert saved.json()["changed"] is True
    assert current.json()["rows"] == table
    assert current.json()["version"] == 1
    assert current.json()["content_hash"] == parse_fee_table(table).content_hash()


def test_rows_wrapped_in_an_object_are_accepted(client: TestClient) -> None:
    firm = sign_up(client)

    assert put(client, firm, {"rows": sample_table("ridgeway")}).json()["version"] == 1


def test_an_identical_table_creates_no_new_version(
    client: TestClient, owner_engine: Engine
) -> None:
    firm = sign_up(client)
    put(client, firm, sample_table("northbeam"))

    again = put(client, firm, sample_table("northbeam"))

    assert again.json()["version"] == 1
    assert again.json()["changed"] is False
    assert versions_in_database(owner_engine, firm) == [1]


def test_every_change_creates_the_next_version_and_keeps_the_old_one(
    client: TestClient,
) -> None:
    firm = sign_up(client)
    original = sample_table("northbeam")
    put(client, firm, original)
    repriced = [{**row, "unit_price": row["unit_price"] + 100} for row in original]

    second = put(client, firm, repriced)

    assert second.json()["version"] == 2
    assert client.get("/fee-table", headers=firm.auth).json()["rows"] == repriced
    assert client.get("/fee-table?version=1", headers=firm.auth).json()["rows"] == original


def test_an_empty_table_is_a_valid_version(client: TestClient) -> None:
    firm = sign_up(client)
    put(client, firm, sample_table("northbeam"))

    emptied = put(client, firm, [])

    assert emptied.json() | {"created_at": None} == {
        "version": 2,
        "content_hash": parse_fee_table([]).content_hash(),
        "created_at": None,
        "rows": [],
        "changed": True,
    }


def test_firm_profile_shows_the_current_version(client: TestClient) -> None:
    firm = sign_up(client)
    put(client, firm, sample_table("northbeam"))

    assert client.get("/firm", headers=firm.auth).json()["fee_table_version"] == 1


# ------------------------------------------------------------------ rejected tables


def test_an_invalid_table_is_rejected_whole_with_every_problem(
    client: TestClient, owner_engine: Engine
) -> None:
    firm = sign_up(client)
    put(client, firm, sample_table("northbeam"))
    broken = sample_table("northbeam")
    broken[0]["unit_price"] = "90000"
    broken[4]["free_units"] = -1

    response = put(client, firm, broken)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_fee_table"
    assert [error["path"] for error in response.json()["errors"]] == [
        "rows[0].unit_price",
        "rows[4].free_units",
    ]
    assert versions_in_database(owner_engine, firm) == [1]
    assert client.get("/fee-table", headers=firm.auth).json()["rows"] == sample_table("northbeam")


def test_a_body_that_is_not_json_is_rejected(client: TestClient) -> None:
    firm = sign_up(client)

    response = client.put(
        "/fee-table",
        content=b"code,name",
        headers={**firm.auth, "Content-Type": "application/json"},
    )

    assert response.status_code == 422


def test_a_failure_mid_write_saves_nothing(
    client: TestClient, owner_engine: Engine, app_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The version row is written, then the pointer update fails: both must roll back."""
    firm = sign_up(client)

    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(fee_table_repository, "set_current_version", fail)
    with pytest.raises(RuntimeError, match="went away"):
        replace_fee_table(app_engine, firm.id, parse_fee_table(sample_table("northbeam")))

    assert versions_in_database(owner_engine, firm) == []
    assert client.get("/fee-table", headers=firm.auth).json()["version"] is None


def test_concurrent_writes_get_consecutive_versions(
    client: TestClient, app_engine: Engine, owner_engine: Engine
) -> None:
    """The firm row lock serialises writers, so version numbers never collide."""
    firm = sign_up(client)
    base = sample_table("northbeam")
    tables = [
        parse_fee_table([{**row, "unit_price": row["unit_price"] + i} for row in base])
        for i in range(1, 9)
    ]

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda t: replace_fee_table(app_engine, firm.id, t), tables))

    assert sorted(result.stored.version for result in results) == list(range(1, 9))
    assert versions_in_database(owner_engine, firm) == list(range(1, 9))


# ------------------------------------------------------------------ reading


def test_a_firm_without_a_fee_table_gets_an_empty_one(client: TestClient) -> None:
    firm = sign_up(client)

    assert client.get("/fee-table", headers=firm.auth).json() == {
        "version": None,
        "content_hash": None,
        "created_at": None,
        "rows": [],
    }


@pytest.mark.parametrize(
    ("query", "status", "code"),
    [
        ("?version=99", 404, "fee_table_version_not_found"),
        ("?version=0", 422, "invalid_request"),
        ("?version=abc", 422, "invalid_request"),
    ],
)
def test_asking_for_a_version_that_does_not_exist(
    client: TestClient, query: str, status: int, code: str
) -> None:
    firm = sign_up(client)
    put(client, firm, sample_table("northbeam"))

    response = client.get(f"/fee-table{query}", headers=firm.auth)

    assert (response.status_code, response.json()["code"]) == (status, code)


# ------------------------------------------------------------------ isolation


def test_firms_never_see_each_others_tables(client: TestClient) -> None:
    northbeam, ridgeway, newcomer = sign_up(client), sign_up(client), sign_up(client)
    put(client, northbeam, sample_table("northbeam"))
    put(client, ridgeway, sample_table("ridgeway"))

    assert client.get("/fee-table", headers=northbeam.auth).json()["rows"] == sample_table(
        "northbeam"
    )
    assert client.get("/fee-table", headers=ridgeway.auth).json()["rows"] == sample_table(
        "ridgeway"
    )
    assert client.get("/fee-table", headers=newcomer.auth).json()["rows"] == []


def test_asking_for_another_firms_version_number_returns_only_your_own(
    client: TestClient,
) -> None:
    owner, other = sign_up(client), sign_up(client)
    put(client, owner, sample_table("northbeam"))

    response = client.get("/fee-table?version=1", headers=other.auth)

    assert response.status_code == 404


def test_two_firms_may_use_the_same_code_with_different_prices(client: TestClient) -> None:
    first, second = sign_up(client), sign_up(client)
    row = sample_table("northbeam")[0]
    put(client, first, [row])
    put(client, second, [{**row, "unit_price": row["unit_price"] * 2}])

    first_price = client.get("/fee-table", headers=first.auth).json()["rows"][0]["unit_price"]
    second_price = client.get("/fee-table", headers=second.auth).json()["rows"][0]["unit_price"]

    assert second_price == first_price * 2


def test_rows_come_back_in_the_firms_order_whatever_the_storage_order(
    client: TestClient, owner_engine: Engine
) -> None:
    """Rows are written here in reverse position order; reading must still sort by position."""
    firm = sign_up(client)
    table = parse_fee_table(sample_table("ridgeway"))
    with owner_engine.begin() as connection:
        version_id = connection.execute(
            text(
                "INSERT INTO fee_table_versions (firm_id, version, content_hash, row_count) "
                "VALUES (:f, 1, :h, :n) RETURNING id"
            ),
            {"f": firm.id, "h": table.content_hash(), "n": len(table.rows)},
        ).scalar_one()
        for position, row in reversed(list(enumerate(table.rows))):
            connection.execute(
                text(
                    "INSERT INTO fee_table_rows (firm_id, version_id, position, code, name, "
                    "unit_price, rule, rule_params, quantity_hint) "
                    "VALUES (:f, :v, :p, :code, :name, :price, :rule, "
                    "CAST(:params AS jsonb), :hint)"
                ),
                {
                    "f": firm.id,
                    "v": version_id,
                    "p": position,
                    "code": row.code,
                    "name": row.name,
                    "price": row.unit_price,
                    "rule": row.pricing.rule,
                    "params": json.dumps(row.pricing.model_dump(exclude={"rule"})),
                    "hint": row.quantity_hint,
                },
            )

    response = client.get("/fee-table?version=1", headers=firm.auth)

    assert response.json()["rows"] == sample_table("ridgeway")
