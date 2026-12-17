"""The calling firm's fee table: replace it whole, or read it (current or any past version)."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Query
from pydantic import BaseModel

from t2p.api.dependencies import CallingFirm, EngineDep
from t2p.api.errors import ApiError
from t2p.domain.fee_table import InvalidFeeTableError, parse_fee_table
from t2p.repositories.fee_tables import StoredFeeTable
from t2p.services import fee_tables as fee_table_service

router = APIRouter(tags=["fee table"])


class FeeTableResponse(BaseModel):
    version: int | None
    content_hash: str | None
    created_at: datetime | None
    rows: list[dict[str, Any]]

    @classmethod
    def of(cls, stored: StoredFeeTable | None) -> "FeeTableResponse":
        if stored is None:
            return cls(version=None, content_hash=None, created_at=None, rows=[])
        return cls(
            version=stored.version,
            content_hash=stored.content_hash,
            created_at=stored.created_at,
            rows=stored.table.to_wire(),
        )


class ReplaceFeeTableResponse(FeeTableResponse):
    changed: bool


@router.put(
    "/fee-table",
    summary="Replace the whole fee table",
    description=(
        "Validates the entire table and saves it as a new version in one all-or-nothing write. "
        'The body is a list of rows or {"rows": [...]}. Every problem is reported at once. '
        "Sending a table identical to the current one creates no new version "
        "(the response says changed: false)."
    ),
)
def replace_fee_table(
    firm_id: CallingFirm,
    engine: EngineDep,
    body: Annotated[Any, Body(description='A list of fee table rows, or {"rows": [...]}.')],
) -> ReplaceFeeTableResponse:
    try:
        table = parse_fee_table(body)
    except InvalidFeeTableError as error:
        raise ApiError(
            422,
            "invalid_fee_table",
            f"The fee table has {len(error.errors)} problem(s); nothing was saved.",
            errors=[
                {"path": item.path, "message": item.message, "code": item.code}
                for item in error.errors
            ],
        ) from error

    result = fee_table_service.replace_fee_table(engine, firm_id, table)
    return ReplaceFeeTableResponse(
        **FeeTableResponse.of(result.stored).model_dump(), changed=result.changed
    )


@router.get(
    "/fee-table",
    summary="Read the fee table",
    description=(
        "Returns the current fee table, or a past one with ?version=N. "
        "A firm with no fee table yet gets version null and no rows."
    ),
)
def get_fee_table(
    firm_id: CallingFirm,
    engine: EngineDep,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> FeeTableResponse:
    if version is None:
        return FeeTableResponse.of(fee_table_service.get_current_fee_table(engine, firm_id))

    stored = fee_table_service.get_fee_table_version(engine, firm_id, version)
    if stored is None:
        raise ApiError(404, "fee_table_version_not_found", f"No fee table version {version}.")
    return FeeTableResponse.of(stored)
