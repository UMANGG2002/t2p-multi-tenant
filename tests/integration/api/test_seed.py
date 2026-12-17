"""The seed tool registers firms through the public API and is safe to run again."""

import json
import shutil
import stat
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.tools.seed import SeedError, Transport, main, seed
from tests.integration.conftest import application_tables

pytestmark = pytest.mark.integration

FIRMS_DIR = Path(__file__).parents[3] / "data" / "firms"


def client_transport(client: TestClient) -> Transport:
    def send(method: str, path: str, body: object | None, api_key: str | None) -> tuple[int, Any]:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        response = client.request(method, path, json=body, headers=headers)
        return response.status_code, response.json()

    return send


def firm_count(owner_engine: Engine) -> int:
    with owner_engine.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM firms")).scalar_one()


def test_first_run_signs_up_every_firm_and_uploads_its_table(
    client: TestClient, tmp_path: Path
) -> None:
    credentials = tmp_path / ".secrets" / "firms.json"

    results = seed(client_transport(client), FIRMS_DIR, credentials)

    assert [(r.file, r.signed_up, r.fee_table_version, r.fee_table_changed) for r in results] == [
        ("northbeam.json", True, 1, True),
        ("ridgeway.json", True, 1, True),
    ]
    saved = json.loads(credentials.read_text())
    for firm_file in ("northbeam", "ridgeway"):
        expected = json.loads((FIRMS_DIR / f"{firm_file}.json").read_text())["fee_table"]
        auth = {"Authorization": f"Bearer {saved[firm_file]['api_key']}"}
        assert client.get("/fee-table", headers=auth).json()["rows"] == expected


def test_running_again_creates_no_firms_and_no_versions(
    client: TestClient, owner_engine: Engine, tmp_path: Path
) -> None:
    credentials = tmp_path / "firms.json"
    seed(client_transport(client), FIRMS_DIR, credentials)

    again = seed(client_transport(client), FIRMS_DIR, credentials)

    assert firm_count(owner_engine) == 2
    assert [(r.signed_up, r.fee_table_version, r.fee_table_changed) for r in again] == [
        (False, 1, False),
        (False, 1, False),
    ]


def test_credentials_file_is_readable_only_by_its_owner(client: TestClient, tmp_path: Path) -> None:
    credentials = tmp_path / "firms.json"

    seed(client_transport(client), FIRMS_DIR, credentials)

    assert stat.S_IMODE(credentials.stat().st_mode) == 0o600
    assert set(json.loads(credentials.read_text())["northbeam"]) == {
        "firm_id",
        "name",
        "api_key",
        "webhook_secret",
    }


def test_firms_are_signed_up_again_after_a_database_reset(
    client: TestClient, owner_engine: Engine, tmp_path: Path
) -> None:
    credentials = tmp_path / "firms.json"
    seed(client_transport(client), FIRMS_DIR, credentials)
    with owner_engine.begin() as connection:
        tables = ", ".join(f'"{name}"' for name in application_tables(owner_engine))
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))

    results = seed(client_transport(client), FIRMS_DIR, credentials)

    assert all(result.signed_up for result in results)
    assert firm_count(owner_engine) == 2


def test_an_invalid_firm_file_stops_with_a_clear_message(
    client: TestClient, tmp_path: Path
) -> None:
    firms = tmp_path / "firms"
    firms.mkdir()
    (firms / "broken.json").write_text(json.dumps({"name": "No Table", "contact_email": "a@b.c"}))

    with pytest.raises(SeedError, match=r"broken\.json: missing fee_table"):
        seed(client_transport(client), firms, tmp_path / "creds.json")


def test_an_invalid_fee_table_reports_the_api_errors(client: TestClient, tmp_path: Path) -> None:
    firms = tmp_path / "firms"
    firms.mkdir()
    shutil.copy(FIRMS_DIR / "northbeam.json", firms / "northbeam.json")
    firm = json.loads((firms / "northbeam.json").read_text())
    firm["fee_table"][0]["rule"] = "flat"
    (firms / "northbeam.json").write_text(json.dumps(firm))

    with pytest.raises(SeedError, match=r"fee table rejected \(422\).*rows\[0\]\.rule"):
        seed(client_transport(client), firms, tmp_path / "creds.json")


def test_command_line_reports_an_unreachable_api(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["--api", "http://127.0.0.1:9", "--credentials", str(tmp_path / "creds.json")])

    assert exit_code == 1
    assert "seed failed" in capsys.readouterr().err
