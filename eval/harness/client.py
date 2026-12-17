"""A thin client over the public API, used by the evaluation exactly as a real caller would.

The brief says to register the generated firms "through your public API", so the harness
goes over HTTP: it signs a firm up, puts its fee table, creates a proposal from a transcript,
and reads the proposal back. No shortcut into the database, so the evaluation exercises the
same path a customer does.
"""

import time
from dataclasses import dataclass
from typing import Any

import httpx

from eval.harness.scoring import ProposalFacts


class ApiError(RuntimeError):
    def __init__(self, status: int, body: Any) -> None:
        self.status = status
        self.body = body
        code = body.get("code") if isinstance(body, dict) else None
        super().__init__(f"API {status}" + (f" ({code})" if code else ""))


@dataclass
class EvalClient:
    base_url: str = "http://localhost:8000"
    timeout: float = 240.0
    http: httpx.Client | None = None  # injected in tests; a real client otherwise

    def __post_init__(self) -> None:
        self._http = self.http or httpx.Client(
            base_url=self.base_url.rstrip("/"), timeout=self.timeout
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "EvalClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------------ setup

    def health(self) -> bool:
        try:
            return self._http.get("/healthz").status_code == 200
        except httpx.HTTPError:
            return False

    def sign_up(self, name: str, contact_email: str) -> str:
        """Register a firm and return its API key."""
        body = self._json(
            self._http.post("/firms", json={"name": name, "contact_email": contact_email}), 201
        )
        key: str = body["api_key"]
        return key

    def put_fee_table(self, api_key: str, rows: list[dict[str, Any]]) -> None:
        self._json(self._http.put("/fee-table", json=rows, headers=_auth(api_key)), 200)

    # ------------------------------------------------------------------ the run

    def create_proposal(self, api_key: str, transcript: str) -> dict[str, Any]:
        """Create a proposal, retrying a transient model failure a few times."""
        last: ApiError | None = None
        for attempt in range(4):
            response = self._http.post(
                "/proposals", json={"transcript": transcript}, headers=_auth(api_key)
            )
            if response.status_code in (200, 201):
                return self._json(response, response.status_code)
            error = ApiError(response.status_code, _safe_json(response))
            if response.status_code not in (502, 503):
                raise error
            last = error
            time.sleep(min(2**attempt, 8))
        assert last is not None
        raise last

    def proposal_facts(self, proposal: dict[str, Any]) -> ProposalFacts:
        lines = {line["code"]: line["quantity"] for line in proposal["lines"]}
        reviews = tuple(
            f"{item['reason']} {item['evidence']}".lower() for item in proposal["review_items"]
        )
        return ProposalFacts(lines=lines, total=proposal["total"], review_texts=reviews)

    # ------------------------------------------------------------------ internals

    def _json(self, response: httpx.Response, expected: int) -> dict[str, Any]:
        if response.status_code != expected:
            raise ApiError(response.status_code, _safe_json(response))
        body: dict[str, Any] = response.json()
        return body


def _auth(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text[:200]
