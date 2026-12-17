"""One error format for every response: RFC 9457 problem details (``application/problem+json``).

    {
      "type": "about:blank",
      "title": "Unprocessable Content",
      "status": 422,
      "code": "invalid_request",
      "detail": "The request body is invalid.",
      "errors": [{"path": "contact_email", "message": "...", "code": "value_error"}]
    }

``code`` is stable and machine-readable; ``errors`` lists every field problem at once.
"""

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_JSON = "application/problem+json"


class ApiError(Exception):
    """Raise from any route or dependency to return a problem response."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str,
        *,
        errors: Sequence[dict[str, str]] = (),
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.errors = list(errors)
        self.headers = dict(headers) if headers else None
        self.extra = dict(extra) if extra else {}


def problem_response(problem: ApiError) -> JSONResponse:
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": HTTPStatus(problem.status).phrase,
        "status": problem.status,
        "code": problem.code,
        "detail": problem.detail,
    }
    if problem.errors:
        body["errors"] = problem.errors
    body.update(problem.extra)  # RFC 9457 extension members, e.g. failure_kind
    return JSONResponse(
        body, status_code=problem.status, media_type=PROBLEM_JSON, headers=problem.headers
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def _api_problem(_: Request, problem: ApiError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return problem_response(problem)

    @app.exception_handler(RequestValidationError)
    def _invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return problem_response(
            ApiError(
                422,
                "invalid_request",
                "The request is invalid.",
                errors=[_field_error(item) for item in error.errors()],
            )
        )

    @app.exception_handler(StarletteHTTPException)
    def _http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        status = HTTPStatus(error.status_code)
        code = status.phrase.lower().replace(" ", "_")
        return problem_response(
            ApiError(error.status_code, code, str(error.detail), headers=error.headers)
        )


def _field_error(item: dict[str, Any]) -> dict[str, str]:
    # FastAPI prefixes locations with where the value came from ("body", "query", ...).
    location = [str(part) for part in item.get("loc", ())]
    if location and location[0] in {"body", "query", "path", "header"}:
        location = location[1:]
    message = item.get("msg", "is invalid")
    if item.get("type") == "value_error" and "ctx" in item:
        message = str(item["ctx"].get("error", message))
    return {
        "path": ".".join(location) or "body",
        "message": message,
        "code": str(item.get("type", "invalid")),
    }
