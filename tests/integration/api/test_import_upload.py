"""POST /imports with a folder or archive, shaped like the brief's vendor delivery.

The delivery holds clean calls, an exact duplicate, the same call re-sent under a new file
name, a malformed file, an empty file, clutter, and a call the model cannot read. Running it
must finish, record every failure with its reason, and running it again must create nothing.
"""

import io
import zipfile
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from t2p.domain.extraction import ModelExtraction
from t2p.llm import FailureKind, ModelCallError
from tests.fakes import TranscriptModel
from tests.integration.api.conftest import Firm, drain_imports, put_fee_table, sign_up

pytestmark = pytest.mark.integration


def call(name: str, returns: int = 1) -> str:
    return (
        f"Advisor: Thanks for coming in, {name}.\n"
        f"{name}: I need my personal return done this year.\n"
        f"{name}: And I receive five K-1s from the partnerships I am in.\n"
        f"Advisor: Understood, {name}. I will prepare a proposal."
    )


ANSWER = {
    "line_items": [
        {"code": "RET", "quantity": 1, "evidence": "I need my personal return done this year."},
        {
            "code": "K1",
            "quantity": 5,
            "evidence": "And I receive five K-1s from the partnerships I am in.",
        },
    ],
    "review_items": [],
}

CLEAN = {f"calls/{name.lower()}.txt": call(name) for name in ("Avery", "Blake", "Casey")}
STRUGGLES = call("Drew") + "\nDrew: [crosstalk] [inaudible] ... you know, the usual."


def delivery() -> dict[str, bytes]:
    files = {name: text.encode() for name, text in CLEAN.items()}
    files["calls/avery-copy.txt"] = CLEAN["calls/avery.txt"].encode()  # exact duplicate
    files["resent/2026-10-02_call_0001.txt"] = (  # same call, new name, Windows export
        "\ufeff" + CLEAN["calls/blake.txt"].replace("\n", "\r\n")
    ).encode("utf-8")
    files["calls/scan.pdf"] = b"%PDF-1.7\n\x00\x01\x02 binary"  # malformed
    files["calls/latin1.txt"] = "Se\xf1or Pe\xf1a: I need a return.".encode("latin-1")
    files["calls/empty.txt"] = b"   \n"
    files["calls/drew.txt"] = STRUGGLES.encode()
    files["__MACOSX/calls/._avery.txt"] = b"\x00\x05\x16\x07"  # clutter, not a transcript
    files["calls/.DS_Store"] = b"\x00\x00\x00\x01Bud1"
    return files


def as_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


@pytest.fixture
def firm(client: TestClient) -> Firm:
    firm = sign_up(client, "Northwind Tax")
    put_fee_table(client, firm)
    return firm


@pytest.fixture
def model_ready(model: TranscriptModel) -> TranscriptModel:
    for name, transcript in CLEAN.items():
        model.answer(
            transcript, ModelExtraction.model_validate({**ANSWER, "client_name": name})
        )
    model.answer(STRUGGLES, ModelCallError(FailureKind.INVALID_OUTPUT, "not JSON"))
    return model


def upload(
    client: TestClient, firm: Firm, archive: bytes, **params: Any
) -> dict[str, Any]:
    response = client.post(
        "/imports",
        files={"files": ("delivery.zip", archive, "application/zip")},
        data={"label": "Vendor delivery"},
        params=params,
        headers=firm.auth,
    )
    assert response.status_code in (200, 202), response.text
    body: dict[str, Any] = response.json()
    return body


def by_reference(batch: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    return {item["reference"]: (item["state"], item["outcome"]) for item in batch["items"]}


def proposal_count(owner_engine: Engine) -> int:
    with owner_engine.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM proposals")).scalar_one()


def test_a_messy_delivery_finishes_with_every_file_accounted_for(
    client: TestClient, firm: Firm, model_ready: TranscriptModel, app: FastAPI
) -> None:
    batch = upload(client, firm, as_zip(delivery()))
    assert batch["label"] == "Vendor delivery"

    drain_imports(app, model_ready)
    finished = client.get(f"/imports/{batch['id']}", headers=firm.auth).json()

    assert finished["status"] == "finished"
    assert by_reference(finished) == {
        "calls/avery-copy.txt": ("done", None),  # sorted first, so it is the one priced
        "calls/avery.txt": ("skipped", "duplicate"),
        "calls/blake.txt": ("done", None),
        "calls/casey.txt": ("done", None),
        "calls/drew.txt": ("failed", "model_failed"),
        "calls/empty.txt": ("failed", "unreadable_file"),
        "calls/latin1.txt": ("failed", "unreadable_file"),
        "calls/scan.pdf": ("failed", "unreadable_file"),
        "resent/2026-10-02_call_0001.txt": ("skipped", "duplicate"),
    }
    assert finished["summary"] == {
        "created": 3,
        "skipped_as_duplicate": 2,
        "failed": 4,
        "pending": 0,
    }
    reasons = {item["reference"]: item["reason"] for item in finished["items"]}
    assert "binary" in reasons["calls/scan.pdf"]
    assert "UTF-8" in reasons["calls/latin1.txt"]
    assert "empty" in reasons["calls/empty.txt"]
    assert "invalid_output" in reasons["calls/drew.txt"]


def test_running_the_same_batch_twice_creates_no_new_proposals(
    client: TestClient,
    firm: Firm,
    model_ready: TranscriptModel,
    app: FastAPI,
    owner_engine: Engine,
) -> None:
    archive = as_zip(delivery())
    upload(client, firm, archive)
    drain_imports(app, model_ready)
    after_first = proposal_count(owner_engine)

    second = upload(client, firm, archive)
    drain_imports(app, model_ready)

    assert proposal_count(owner_engine) == after_first == 3
    summary = client.get(f"/imports/{second['id']}", headers=firm.auth).json()["summary"]
    assert summary["created"] == 0
    assert summary["skipped_as_duplicate"] == 5  # every readable call
    assert summary["failed"] == 4  # the same unusable files, recorded again


def test_a_folder_of_separate_files_works_like_an_archive(
    client: TestClient, firm: Firm, model_ready: TranscriptModel, app: FastAPI
) -> None:
    response = client.post(
        "/imports",
        files=[
            ("files", ("avery.txt", CLEAN["calls/avery.txt"].encode(), "text/plain")),
            ("files", ("blake.txt", CLEAN["calls/blake.txt"].encode(), "text/plain")),
        ],
        headers=firm.auth,
    )
    assert response.status_code == 202, response.text
    batch = response.json()
    assert batch["label"].startswith("Upload of ")

    drain_imports(app, model_ready)

    finished = client.get(f"/imports/{batch['id']}", headers=firm.auth).json()
    assert by_reference(finished) == {"avery.txt": ("done", None), "blake.txt": ("done", None)}


def test_a_single_file_is_labelled_with_its_name(client: TestClient, firm: Firm) -> None:
    response = client.post(
        "/imports",
        files={"files": ("october.txt", b"Advisor: hello there friend.", "text/plain")},
        headers=firm.auth,
    )

    assert response.json()["label"] == "october.txt"


def test_an_unreadable_file_cannot_be_retried(
    client: TestClient, firm: Firm, model_ready: TranscriptModel
) -> None:
    batch = upload(client, firm, as_zip({"scan.pdf": b"%PDF\x00\x01"}))
    item = batch["items"][0]
    assert item["can_be_retried"] is False

    response = client.post(
        f"/imports/{batch['id']}/items/{item['id']}/retry", json={}, headers=firm.auth
    )

    assert response.status_code == 409


def test_waiting_returns_the_summary_once_finished(
    client: TestClient, firm: Firm, model_ready: TranscriptModel
) -> None:
    """With nothing working the queue, ?wait gives up at its limit and says so with 202."""
    archive = as_zip({"calls/avery.txt": CLEAN["calls/avery.txt"].encode()})

    response = client.post(
        "/imports",
        files={"files": ("d.zip", archive, "application/zip")},
        params={"wait": 0.3},
        headers=firm.auth,
    )

    assert response.status_code == 202
    assert response.json()["summary"]["pending"] == 1


def test_waiting_for_an_import_that_is_already_finished_returns_200(
    client: TestClient, firm: Firm
) -> None:
    archive = as_zip({"empty.txt": b""})

    response = client.post(
        "/imports",
        files={"files": ("d.zip", archive, "application/zip")},
        params={"wait": 5},
        headers=firm.auth,
    )

    assert response.status_code == 200
    assert response.json()["summary"] == {
        "created": 0,
        "skipped_as_duplicate": 0,
        "failed": 1,
        "pending": 0,
    }


@pytest.mark.parametrize(
    ("files", "code"),
    [
        ({"files": ("bad.zip", b"PK\x03\x04 not really a zip", "application/zip")}, "invalid_upload"),
        ({"files": ("d.zip", as_zip({".DS_Store": b"x", "__MACOSX/a": b"y"}), "application/zip")}, "invalid_upload"),
        ({"other": ("a.txt", b"hello", "text/plain")}, "invalid_import"),
    ],
    ids=["corrupt-zip", "only-clutter", "wrong-field"],
)
def test_an_unusable_upload_is_refused(
    client: TestClient, firm: Firm, files: dict[str, Any], code: str
) -> None:
    response = client.post("/imports", files=files, headers=firm.auth)

    assert response.status_code == 422
    assert response.json()["code"] == code


def test_a_label_that_is_too_long_is_refused(client: TestClient, firm: Firm) -> None:
    response = client.post(
        "/imports",
        files={"files": ("a.txt", b"Advisor: hello there.", "text/plain")},
        data={"label": "x" * 201},
        headers=firm.auth,
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["path"] == "label"


def test_an_upload_for_one_firm_never_touches_another(
    client: TestClient, model_ready: TranscriptModel, app: FastAPI
) -> None:
    alpha = sign_up(client, "Alpha")
    beta = sign_up(client, "Beta")
    for firm in (alpha, beta):
        put_fee_table(client, firm)
    archive = as_zip({name: text.encode() for name, text in CLEAN.items()})

    upload(client, alpha, archive)
    drain_imports(app, model_ready)
    beta_batch = upload(client, beta, archive)
    drain_imports(app, model_ready)

    # Alpha's proposals do not make Beta's copies duplicates: each firm has its own.
    beta_summary = client.get(f"/imports/{beta_batch['id']}", headers=beta.auth).json()["summary"]
    assert beta_summary["created"] == 3
    assert len(client.get("/proposals", headers=alpha.auth).json()["items"]) == 3
    assert len(client.get("/proposals", headers=beta.auth).json()["items"]) == 3
