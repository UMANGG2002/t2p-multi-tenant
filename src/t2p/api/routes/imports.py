"""Batch imports: queue many transcripts, then watch each one become a proposal or not.

Creating an import returns straight away with every item queued. Workers price them in the
background, so a firm can upload three hundred calls without holding a request open.
"""

import time
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from t2p.api.dependencies import CallingFirm, EngineDep
from t2p.api.errors import ApiError
from t2p.domain.imports import MAX_ITEMS, MAX_LABEL, ImportBatch, ImportItem, ItemState, Outcome
from t2p.domain.imports.files import (
    MAX_UPLOAD_BYTES,
    InvalidUploadError,
    UploadedFile,
    read_upload,
)
from t2p.services import imports as service
from t2p.services.imports import TranscriptToImport

router = APIRouter(tags=["imports"])

_STRICT = ConfigDict(extra="forbid")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LABEL)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


# ---------------------------------------------------------------------------------- responses


class CountsResponse(BaseModel):
    queued: int
    working: int
    done: int
    skipped: int
    failed: int
    total: int
    finished: int


class ItemResponse(BaseModel):
    id: UUID
    position: int
    reference: str | None = Field(description="The caller's own name for this transcript.")
    state: ItemState
    outcome: Outcome | None = Field(description="Why it was skipped, or how it failed.")
    reason: str | None
    proposal_id: UUID | None = Field(
        description="The proposal this made, or the one it duplicates."
    )
    attempts: int
    forced: bool
    can_be_retried: bool
    can_be_forced: bool = Field(
        description="Whether retrying with force would give a different outcome."
    )
    updated_at: datetime

    @classmethod
    def of(cls, item: ImportItem) -> "ItemResponse":
        return cls(
            id=item.id,
            position=item.position,
            reference=item.reference,
            state=item.state,
            outcome=item.outcome,
            reason=item.reason,
            proposal_id=item.proposal_id,
            attempts=item.attempts,
            forced=item.forced,
            can_be_retried=item.can_be_retried,
            can_be_forced=bool(item.outcome and item.outcome.can_be_forced),
            updated_at=item.updated_at,
        )


class SummaryResponse(BaseModel):
    """The import's result in the brief's own terms."""

    created: int = Field(description="Transcripts that became a new proposal.")
    skipped_as_duplicate: int = Field(description="Calls that were already a proposal.")
    failed: int = Field(description="Files that could not be priced; each item says why.")
    pending: int = Field(description="Not finished yet: queued or being worked on.")


class BatchResponse(BaseModel):
    id: UUID
    label: str
    status: Literal["running", "finished"]
    summary: SummaryResponse
    counts: CountsResponse
    created_at: datetime
    items: list[ItemResponse]

    @classmethod
    def of(cls, batch: ImportBatch, *, with_items: bool = True) -> "BatchResponse":
        counts = batch.counts
        return cls(
            id=batch.id,
            label=batch.label,
            status=batch.status,
            summary=SummaryResponse(
                created=counts.done,
                skipped_as_duplicate=counts.skipped,
                failed=counts.failed,
                pending=counts.queued + counts.working,
            ),
            counts=CountsResponse(
                queued=counts.queued,
                working=counts.working,
                done=counts.done,
                skipped=counts.skipped,
                failed=counts.failed,
                total=counts.total,
                finished=counts.finished,
            ),
            created_at=batch.created_at,
            items=[ItemResponse.of(item) for item in batch.items] if with_items else [],
        )


class BatchListResponse(BaseModel):
    items: list[BatchResponse]


# ---------------------------------------------------------------------------------- requests


class TranscriptIn(BaseModel):
    model_config = _STRICT
    transcript: str
    reference: Reference | None = Field(
        default=None, description="Your own name for it: a filename, a CRM id."
    )


class CreateImportRequest(BaseModel):
    model_config = _STRICT
    label: Label = Field(description="What this upload is, e.g. 'October calls'.")
    transcripts: list[TranscriptIn] = Field(min_length=1, max_length=MAX_ITEMS)


class RetryItemRequest(BaseModel):
    model_config = _STRICT
    force: bool = Field(
        default=False,
        description="Price it even if it looks like a near duplicate of an earlier call.",
    )


# ---------------------------------------------------------------------------------- routes


def _inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """A model's JSON schema with its nested definitions inlined, for a request body that
    FastAPI does not parse itself (so it would not publish the schema on its own)."""
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            reference = node.get("$ref", "")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                return walk(definitions[reference.rsplit("/", 1)[1]])
            return {key: walk(value) for key, value in node.items()}
        if isinstance(node, list):
            return [walk(value) for value in node]
        return node

    result: dict[str, Any] = walk(schema)
    return result


_MULTIPART_HELP = (
    "Upload a folder or archive as multipart/form-data: one or more `files` (a .zip is "
    "opened; folders inside it are fine) and an optional `label`. Or send JSON: "
    '{"label": ..., "transcripts": [{"transcript": ..., "reference": ...}]}.'
)
MAX_WAIT_SECONDS = 120


@router.post(
    "/imports",
    status_code=202,
    summary="Import a folder, an archive or a list of transcripts",
    description=(
        "Every file becomes one item. Files that cannot be read are recorded as failed with "
        "their reason; the rest are priced in the background, and a call that is already a "
        "proposal is skipped, so running the same batch twice creates nothing new. "
        "Returns 202 at once, or with ?wait=N waits up to N seconds and returns 200 with the "
        "final summary if the import finished by then. " + _MULTIPART_HELP
    ),
    responses={200: {"description": "Finished within ?wait; the summary is final."}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "files": {
                                "type": "array",
                                "items": {"type": "string", "format": "binary"},
                            },
                            "label": {"type": "string", "maxLength": MAX_LABEL},
                        },
                        "required": ["files"],
                    }
                },
                "application/json": {"schema": _inline_schema(CreateImportRequest)},
            },
        }
    },
)
async def create_import(
    request: Request,
    firm_id: CallingFirm,
    engine: EngineDep,
    response: Response,
    wait: Annotated[float, Query(ge=0, le=MAX_WAIT_SECONDS)] = 0,
) -> BatchResponse:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        label, transcripts = await _from_upload(request)
    else:
        label, transcripts = _from_json(await request.body())


    try:
        batch = await run_in_threadpool(service.create_import, engine, firm_id, label, transcripts)
    except service.InvalidImportError as error:
        raise ApiError(422, "invalid_import", f"{str(error).capitalize()}.") from error
    response.headers["Location"] = f"/imports/{batch.id}"

    if wait > 0:
        batch = await run_in_threadpool(_wait_for, engine, firm_id, batch, wait)
        if batch.status == "finished":
            response.status_code = 200
    return BatchResponse.of(batch)


def _wait_for(engine: Engine, firm_id: UUID, batch: ImportBatch, seconds: float) -> ImportBatch:
    deadline = time.monotonic() + seconds
    while batch.status == "running" and time.monotonic() < deadline:
        time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
        batch = service.get_batch(engine, firm_id, batch.id)
    return batch


def _from_json(body: bytes) -> tuple[str, list[TranscriptToImport]]:
    try:
        parsed = CreateImportRequest.model_validate_json(body or b"{}")
    except ValidationError as error:
        raise RequestValidationError(
            [{**item, "loc": ("body", *item["loc"])} for item in error.errors()]
        ) from error
    return parsed.label, [
        TranscriptToImport(entry.transcript, entry.reference) for entry in parsed.transcripts
    ]


async def _from_upload(request: Request) -> tuple[str, list[TranscriptToImport]]:
    if int(request.headers.get("content-length") or 0) > MAX_UPLOAD_BYTES + 1024 * 1024:
        raise ApiError(
            413, "upload_too_large", f"Send at most {MAX_UPLOAD_BYTES // 2**20} MB per import."
        )
    form = await request.form(max_files=MAX_ITEMS + 1, max_fields=10)
    uploads = [item for item in form.getlist("files") if isinstance(item, UploadFile)]
    if not uploads:
        raise ApiError(
            422,
            "invalid_import",
            "Attach at least one file in the `files` field.",
            errors=[{"path": "files", "message": "no files attached", "code": "missing"}],
        )
    files = [
        UploadedFile(name=upload.filename or "unnamed file", content=await upload.read())
        for upload in uploads
    ]
    label_field = form.get("label")
    label = label_field.strip() if isinstance(label_field, str) else ""
    if len(label) > MAX_LABEL:
        raise ApiError(
            422,
            "invalid_import",
            f"The label is longer than {MAX_LABEL} characters.",
            errors=[{"path": "label", "message": "too long", "code": "too_long"}],
        )
    if not label:
        label = (
            files[0].name if len(files) == 1 else f"Upload of {datetime.now(UTC):%Y-%m-%d %H:%M} UTC"
        )[:MAX_LABEL]

    try:
        read = read_upload(files)
    except InvalidUploadError as error:
        raise ApiError(422, "invalid_upload", f"{str(error).capitalize()}.") from error
    return label, [
        TranscriptToImport(entry.text or "", entry.reference, entry.problem) for entry in read
    ]


@router.get("/imports", summary="List imports, newest first")
def list_imports(
    firm_id: CallingFirm,
    engine: EngineDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> BatchListResponse:
    batches = service.list_batches(engine, firm_id, limit=limit)
    return BatchListResponse(items=[BatchResponse.of(batch, with_items=False) for batch in batches])


@router.get(
    "/imports/{batch_id}",
    summary="Progress and per-transcript outcomes",
    description="Poll this while status is running. Each item says what became of it.",
)
def get_import(firm_id: CallingFirm, engine: EngineDep, batch_id: UUID) -> BatchResponse:
    try:
        return BatchResponse.of(service.get_batch(engine, firm_id, batch_id))
    except service.BatchNotFoundError as error:
        raise _batch_not_found(batch_id) from error


@router.post(
    "/imports/{batch_id}/items/{item_id}/retry",
    summary="Queue a finished item again",
    description=(
        "Use force=true for an item skipped as a near duplicate when it really is a "
        "different call. Only a finished item can be retried."
    ),
)
def retry_item(
    firm_id: CallingFirm,
    engine: EngineDep,
    batch_id: UUID,
    item_id: UUID,
    body: RetryItemRequest,
) -> ItemResponse:
    try:
        item = service.retry_item(engine, firm_id, batch_id, item_id, force=body.force)
    except service.BatchNotFoundError as error:
        raise _batch_not_found(batch_id) from error
    except service.ItemNotFoundError as error:
        raise ApiError(404, "import_item_not_found", f"No item {item_id} in this import.") from error
    except service.ItemNotFinishedError as error:
        raise ApiError(
            409, "import_item_not_finished", "This item is still queued or being worked on."
        ) from error
    return ItemResponse.of(item)


def _batch_not_found(batch_id: UUID) -> ApiError:
    return ApiError(404, "import_not_found", f"No import {batch_id}.")
