"""Shared request dependencies: the database engine, the secret box, and the calling firm."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine

from t2p.api.errors import ApiError
from t2p.security.secret_box import SecretBox
from t2p.services.firms import authenticate

# auto_error=False: we return our own problem response instead of FastAPI's default 403.
_bearer = HTTPBearer(auto_error=False, description="The API key returned by POST /firms.")


def get_engine(request: Request) -> Engine:
    engine: Engine = request.app.state.engine
    return engine


def get_secret_box(request: Request) -> SecretBox:
    secret_box: SecretBox = request.app.state.secret_box
    return secret_box


def get_calling_firm(
    engine: Annotated[Engine, Depends(get_engine)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> UUID:
    """The id of the firm whose API key is in ``Authorization: Bearer <key>``.

    Every failure (no header, wrong scheme, unknown, revoked or malformed key) gets the same
    401, so a caller learns nothing about which keys exist.
    """
    firm_id = authenticate(engine, credentials.credentials) if credentials else None
    if firm_id is None:
        raise ApiError(
            401,
            "invalid_api_key",
            "Send a valid API key as: Authorization: Bearer <key>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return firm_id


EngineDep = Annotated[Engine, Depends(get_engine)]
SecretBoxDep = Annotated[SecretBox, Depends(get_secret_box)]
CallingFirm = Annotated[UUID, Depends(get_calling_firm)]
