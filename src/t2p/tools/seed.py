"""Register firms from JSON files through the public API: ``python -m t2p.tools.seed``.

Each file in the firms folder (default ``data/firms``) holds::

    {"name": "...", "contact_email": "...", "fee_table": [ ...rows... ]}

For each file the tool signs the firm up (``POST /firms``) and uploads its fee table
(``PUT /fee-table``). It never writes to the database directly.

Safe to run again: credentials are kept in ``.secrets/firms.json`` (readable only by you), and
a firm whose saved key still works is not signed up twice. An unchanged fee table creates no
new version. If the database was reset and a saved key no longer works, the firm is signed up
again.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# (method, path, json_body, api_key) -> (status, decoded JSON body)
Transport = Callable[[str, str, object | None, str | None], tuple[int, Any]]


class SeedError(RuntimeError):
    """A firm file is unusable or the API refused a request."""


@dataclass(frozen=True)
class SeededFirm:
    file: str
    firm_id: str
    name: str
    signed_up: bool  # False when saved credentials were reused
    fee_table_version: int
    fee_table_changed: bool


def seed(transport: Transport, firms_dir: Path, credentials_file: Path) -> list[SeededFirm]:
    firm_files = sorted(firms_dir.glob("*.json"))
    if not firm_files:
        raise SeedError(f"no firm files (*.json) in {firms_dir}")

    credentials = _load_credentials(credentials_file)
    results = []
    for firm_file in firm_files:
        firm = _read_firm_file(firm_file)
        saved = credentials.get(firm_file.stem)
        signed_up = saved is None or not _key_still_works(transport, saved["api_key"])
        if signed_up:
            saved = _sign_up(transport, firm)
            credentials[firm_file.stem] = saved
            _save_credentials(credentials_file, credentials)  # before anything else can fail
        assert saved is not None

        status, body = transport("PUT", "/fee-table", firm["fee_table"], saved["api_key"])
        if status != 200:
            raise SeedError(f"{firm_file.name}: fee table rejected ({status}): {json.dumps(body)}")

        results.append(
            SeededFirm(
                file=firm_file.name,
                firm_id=saved["firm_id"],
                name=firm["name"],
                signed_up=signed_up,
                fee_table_version=body["version"],
                fee_table_changed=body["changed"],
            )
        )
    return results


def _read_firm_file(path: Path) -> dict[str, Any]:
    try:
        firm = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise SeedError(f"{path.name}: not readable JSON ({error})") from error
    missing = {"name", "contact_email", "fee_table"} - set(firm)
    if missing:
        raise SeedError(f"{path.name}: missing {', '.join(sorted(missing))}")
    return firm


def _key_still_works(transport: Transport, api_key: str) -> bool:
    status, _ = transport("GET", "/firm", None, api_key)
    return status == 200


def _sign_up(transport: Transport, firm: dict[str, Any]) -> dict[str, str]:
    status, body = transport(
        "POST", "/firms", {"name": firm["name"], "contact_email": firm["contact_email"]}, None
    )
    if status != 201:
        raise SeedError(f"{firm['name']}: sign-up refused ({status}): {json.dumps(body)}")
    return {
        "firm_id": body["id"],
        "name": body["name"],
        "api_key": body["api_key"],
        "webhook_secret": body["webhook_secret"],
    }


def _load_credentials(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    credentials: dict[str, dict[str, str]] = json.loads(path.read_text())
    return credentials


def _save_credentials(path: Path, credentials: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    # Created readable by the owner only, then renamed into place in one step.
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(credentials, handle, indent=2)
    temporary.replace(path)


def http_transport(base_url: str) -> Transport:
    """Talks to a running API with the standard library only."""

    def send(method: str, path: str, body: object | None, api_key: str | None) -> tuple[int, Any]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310 - URL comes from the operator
            base_url.rstrip("/") + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"null")

    return send


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--api", default=os.environ.get("T2P_API_URL", "http://localhost:8000"))
    parser.add_argument("--firms", type=Path, default=Path("data/firms"))
    parser.add_argument("--credentials", type=Path, default=Path(".secrets/firms.json"))
    args = parser.parse_args(argv)

    try:
        results = seed(http_transport(args.api), args.firms, args.credentials)
    except (SeedError, urllib.error.URLError) as error:
        print(f"seed failed: {error}", file=sys.stderr)
        return 1

    for result in results:
        firm = "signed up" if result.signed_up else "reused"
        table = "new version" if result.fee_table_changed else "unchanged"
        print(
            f"{result.name:<24} {firm:<10} fee table v{result.fee_table_version} ({table})"
            f"  firm_id={result.firm_id}"
        )
    print(f"credentials: {args.credentials}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
