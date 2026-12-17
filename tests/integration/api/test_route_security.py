"""A safety net over every route the application registers.

1. A route is public only if it is listed in PUBLIC_ROUTES. Every other route must answer 401
   without a key, so a route added without authentication fails here, not in production.
2. Every route with a path parameter must have a cross-firm case in CROSS_FIRM_CASES: one
   firm's key must get the same 404 for another firm's resource as for one that does not exist,
   and the resource must be unchanged afterwards.

Routes are read from the running app's OpenAPI schema (public and stable, and it reports each
route's full path even inside included routers), plus the framework's own top-level routes
such as /docs. Consequence: API routes must not be hidden with include_in_schema=False.
"""

import re
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Route

from tests.fakes import TranscriptModel
from tests.integration.api.conftest import Firm, firm_with_proposal, sign_up

pytestmark = pytest.mark.integration

Endpoint = tuple[str, str]  # (method, path template)

# Reviewed list of routes that work without an API key.
PUBLIC_ROUTES: set[Endpoint] = {
    ("GET", "/healthz"),
    ("POST", "/firms"),
    ("GET", "/openapi.json"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
}

# For each route with a path parameter: create a resource owned by a new firm and return
# (owner, path to that resource, a valid request body). Another firm must get 404 there.
CrossFirmCase = Callable[[TestClient, TranscriptModel], tuple[Firm, str, dict[str, Any]]]


def _proposal(client: TestClient, model: TranscriptModel) -> tuple[Firm, dict[str, Any]]:
    return firm_with_proposal(client, model, name=f"Owner {uuid4().hex[:6]}")


def _get_proposal(client: TestClient, model: TranscriptModel) -> tuple[Firm, str, dict[str, Any]]:
    owner, proposal = _proposal(client, model)
    return owner, f"/proposals/{proposal['id']}", {}


def _edit_lines(client: TestClient, model: TranscriptModel) -> tuple[Firm, str, dict[str, Any]]:
    owner, proposal = _proposal(client, model)
    line = proposal["lines"][0]
    body = {"change": [{"line_id": line["id"], "quantity": 7}]}
    return owner, f"/proposals/{proposal['id']}/line_items", body


def _resolve(client: TestClient, model: TranscriptModel) -> tuple[Firm, str, dict[str, Any]]:
    owner, proposal = _proposal(client, model)
    item = proposal["review_items"][0]
    path = f"/proposals/{proposal['id']}/review_items/{item['id']}/resolve"
    return owner, path, {"note": "Decided"}


def _document(client: TestClient, model: TranscriptModel) -> tuple[Firm, str, dict[str, Any]]:
    owner, proposal = _proposal(client, model)
    return owner, f"/proposals/{proposal['id']}/document", {}


CROSS_FIRM_CASES: dict[Endpoint, CrossFirmCase] = {
    ("GET", "/proposals/{proposal_id}"): _get_proposal,
    ("PATCH", "/proposals/{proposal_id}/line_items"): _edit_lines,
    ("POST", "/proposals/{proposal_id}/review_items/{item_id}/resolve"): _resolve,
    ("GET", "/proposals/{proposal_id}/document"): _document,
}


def registered_routes(app: FastAPI) -> set[Endpoint]:
    endpoints: set[Endpoint] = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    for route in app.routes:  # framework routes (/docs, /openapi.json) are not in the schema
        if isinstance(route, Route) and not isinstance(route, APIRoute):
            endpoints.update(
                (method, route.path) for method in route.methods or () if method != "HEAD"
            )
    return endpoints


def _fill_path_parameters(path: str) -> str:
    return re.sub(r"\{[^}]+\}", str(uuid4()), path)


def test_public_routes_list_has_no_stale_entries(app: FastAPI) -> None:
    assert registered_routes(app) >= PUBLIC_ROUTES


def test_every_non_public_route_requires_an_api_key(app: FastAPI, client: TestClient) -> None:
    unprotected = []
    for method, path in sorted(registered_routes(app) - PUBLIC_ROUTES):
        response = client.request(method, _fill_path_parameters(path), json={})
        if response.status_code != 401:
            unprotected.append(f"{method} {path} -> {response.status_code}")

    assert unprotected == []


def test_every_route_with_an_id_has_a_cross_firm_case(app: FastAPI) -> None:
    with_ids = {endpoint for endpoint in registered_routes(app) if "{" in endpoint[1]}

    assert with_ids - PUBLIC_ROUTES == set(CROSS_FIRM_CASES)


@pytest.mark.parametrize("endpoint", sorted(CROSS_FIRM_CASES), ids=" ".join)
def test_another_firms_resource_is_indistinguishable_from_a_missing_one(
    client: TestClient, model: TranscriptModel, endpoint: Endpoint
) -> None:
    method, _ = endpoint
    owner, path, body = CROSS_FIRM_CASES[endpoint](client, model)
    intruder = sign_up(client, "Intruder")
    before = client.get(_proposal_path(path), headers=owner.auth).json()

    theirs = client.request(method, path, json=body, headers=intruder.auth)
    missing = client.request(method, _fill_ids(path), json=body, headers=intruder.auth)

    assert theirs.status_code == missing.status_code == 404
    assert theirs.json()["code"] == missing.json()["code"]
    assert client.get(_proposal_path(path), headers=owner.auth).json() == before


def _proposal_path(path: str) -> str:
    """The proposal a path belongs to, to check that it did not change."""
    match = re.match(r"^/proposals/[0-9a-f-]{36}", path)
    assert match is not None
    return match.group(0)


def _fill_ids(path: str) -> str:
    return re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", str(uuid4()), path)


def test_unknown_paths_get_a_problem_response(client: TestClient) -> None:
    response = client.get("/no-such-route")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "not_found"
