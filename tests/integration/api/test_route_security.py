"""A safety net over every route the application registers.

1. A route is public only if it is listed in PUBLIC_ROUTES. Every other route must answer 401
   without a key, so a route added without authentication fails here, not in production.
2. Every route with a path parameter must have a cross-firm case in CROSS_FIRM_CASES, checking
   that one firm's key gets 404 for another firm's resource. Later stages add their cases.

Routes are read from the running app's OpenAPI schema (public and stable, and it reports each
route's full path even inside included routers), plus the framework's own top-level routes
such as /docs. Consequence: API routes must not be hidden with include_in_schema=False.
"""

import re
from collections.abc import Callable
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Route

from tests.integration.api.conftest import Firm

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

# For each route with a path parameter: given the owning firm and an intruder firm, build the
# request path for a resource owned by `owner`. The intruder must get 404.
CrossFirmCase = Callable[[TestClient, Firm], str]
CROSS_FIRM_CASES: dict[Endpoint, CrossFirmCase] = {}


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


def test_unknown_paths_get_a_problem_response(client: TestClient) -> None:
    response = client.get("/no-such-route")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "not_found"
