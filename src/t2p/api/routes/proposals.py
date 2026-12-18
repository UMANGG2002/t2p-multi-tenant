"""Proposals: create one from a transcript, list, read, edit lines, resolve review items, render.

All amounts are integer US cents. Another firm's proposal is indistinguishable from one that
does not exist: both get 404.
"""

import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

from t2p.api.dependencies import CallingFirm, EngineDep, GatewayDep
from t2p.api.errors import ApiError
from t2p.domain.extraction import InvalidTranscriptError
from t2p.domain.proposals import (
    MAX_EDITS,
    InvalidLineEditsError,
    LineEdits,
    NewLine,
    Proposal,
    ProposalLine,
    ProposalReviewItem,
    ProposalStatus,
    QuantityChange,
    render_html,
    render_markdown,
)
from t2p.llm import FailureKind, ModelCallError
from t2p.repositories.proposals import ProposalSummary
from t2p.services import proposals as service
from t2p.services.extraction import EmptyFeeTableError

router = APIRouter(tags=["proposals"])
logger = logging.getLogger(__name__)

# Strict: unknown fields are an error, so a typo is reported instead of silently ignored.
_STRICT = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------------- responses


class LineResponse(BaseModel):
    id: UUID
    code: str
    name: str
    quantity: int
    unit_price: int = Field(description="US cents, copied from the fee table when priced.")
    pricing: dict[str, Any] = Field(description='The rule and its settings, e.g. {"rule": ...}.')
    pricing_note: str
    line_total: int = Field(description="US cents.")
    evidence: str | None = Field(description="Transcript sentence behind an extracted line.")
    source: Literal["extracted", "added"]

    @classmethod
    def of(cls, line: ProposalLine) -> "LineResponse":
        return cls(
            id=line.id,
            code=line.code,
            name=line.name,
            quantity=line.quantity,
            unit_price=line.unit_price,
            pricing=line.pricing.model_dump(),
            pricing_note=line.pricing_note,
            line_total=line.line_total,
            evidence=line.evidence,
            source=line.source.value,
        )


class ReviewItemResponse(BaseModel):
    id: UUID
    kind: str
    reason: str
    evidence: str
    status: Literal["open", "resolved"]
    resolution_note: str | None
    resolved_at: datetime | None

    @classmethod
    def of(cls, item: ProposalReviewItem) -> "ReviewItemResponse":
        return cls(
            id=item.id,
            kind=item.kind,
            reason=item.reason,
            evidence=item.evidence,
            status="open" if item.is_open else "resolved",
            resolution_note=item.resolution_note,
            resolved_at=item.resolved_at,
        )


class ProposalResponse(BaseModel):
    id: UUID
    status: ProposalStatus
    client_name: str | None
    total: int = Field(description="US cents: the sum of the line totals.")
    open_review_count: int
    fee_table_version: int = Field(description="The fee table version this was priced from.")
    revision: int = Field(description="Send as expected_revision to detect concurrent edits.")
    created_at: datetime
    updated_at: datetime
    lines: list[LineResponse]
    review_items: list[ReviewItemResponse]
    transcript: str
    extraction: dict[str, Any] = Field(description="Model, prompt version and raw model answer.")

    @classmethod
    def of(cls, proposal: Proposal) -> "ProposalResponse":
        return cls(
            id=proposal.id,
            status=proposal.status,
            client_name=proposal.client_name,
            total=proposal.total,
            open_review_count=len(proposal.open_review_items),
            fee_table_version=proposal.fee_table_version,
            revision=proposal.revision,
            created_at=proposal.created_at,
            updated_at=proposal.updated_at,
            lines=[LineResponse.of(line) for line in proposal.lines],
            review_items=[ReviewItemResponse.of(item) for item in proposal.review_items],
            transcript=proposal.transcript,
            extraction=proposal.extraction,
        )


class ProposalSummaryResponse(BaseModel):
    id: UUID
    status: ProposalStatus
    client_name: str | None
    total: int = Field(description="US cents.")
    line_count: int
    open_review_count: int
    fee_table_version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, summary: ProposalSummary) -> "ProposalSummaryResponse":
        return cls(**vars(summary))


class ProposalListResponse(BaseModel):
    items: list[ProposalSummaryResponse]
    next_cursor: str | None = Field(description="Pass as ?cursor= for the next page.")


class PreviewResponse(BaseModel):
    status: ProposalStatus
    client_name: str | None
    total: int = Field(description="US cents.")
    lines: list[LineResponse]
    review_items: list[ReviewItemResponse]

    @classmethod
    def of(cls, preview: "service.PreviewProposal") -> "PreviewResponse":
        return cls(
            status=preview.status,
            client_name=preview.client_name,
            total=preview.total,
            lines=[LineResponse.of(line) for line in preview.lines],
            review_items=[ReviewItemResponse.of(item) for item in preview.review_items],
        )


# ---------------------------------------------------------------------------------- requests


class CreateProposalRequest(BaseModel):
    model_config = _STRICT
    transcript: str = Field(description="The call transcript, as plain text.")


class QuantityChangeIn(BaseModel):
    model_config = _STRICT
    line_id: UUID
    quantity: StrictInt


class NewLineIn(BaseModel):
    model_config = _STRICT
    code: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    quantity: StrictInt


class LineEditsRequest(BaseModel):
    model_config = _STRICT
    change: list[QuantityChangeIn] = Field(default=[], max_length=MAX_EDITS)
    remove: list[UUID] = Field(default=[], max_length=MAX_EDITS)
    add: list[NewLineIn] = Field(
        default=[],
        max_length=MAX_EDITS,
        description="Services from the fee table version this proposal was priced from.",
    )
    expected_revision: int | None = Field(
        default=None, description="If given, the edit is refused (409) unless it matches."
    )

    def to_domain(self) -> LineEdits:
        return LineEdits(
            change=tuple(QuantityChange(item.line_id, item.quantity) for item in self.change),
            remove=tuple(self.remove),
            add=tuple(NewLine(item.code, item.quantity) for item in self.add),
        )


Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_000)]


class ResolveReviewItemRequest(BaseModel):
    model_config = _STRICT
    note: Note = Field(description="What was decided, in a short sentence.")
    expected_revision: int | None = None


# ---------------------------------------------------------------------------------- routes


@router.post(
    "/proposals",
    status_code=201,
    summary="Create a proposal from a transcript",
    description=(
        "Finds the services in the transcript using the caller's current fee table, prices them "
        "in code, and stores the proposal (status draft or needs_review). The same transcript "
        "sent again returns the existing proposal with 200 instead of creating another. "
        "409 if the fee table is empty; 502/503 if the model call fails (nothing is stored)."
    ),
    responses={200: {"description": "This transcript is already a proposal; returned as is."}},
)
def create_proposal(
    firm_id: CallingFirm,
    engine: EngineDep,
    gateway: GatewayDep,
    body: CreateProposalRequest,
    response: Response,
) -> ProposalResponse:
    try:
        result = service.create_proposal(engine, gateway, firm_id, body.transcript)
    except InvalidTranscriptError as error:
        raise ApiError(
            422,
            "invalid_transcript",
            f"The transcript cannot be used: {error}.",
            errors=[{"path": "transcript", "message": str(error), "code": "invalid_transcript"}],
        ) from error
    except EmptyFeeTableError as error:
        raise ApiError(
            409,
            "fee_table_empty",
            "Your fee table has no services. Add them with PUT /fee-table, then try again.",
        ) from error
    except ModelCallError as error:
        raise _model_failure(error) from error

    response.headers["Location"] = f"/proposals/{result.proposal.id}"
    if not result.created:
        response.status_code = 200
    return ProposalResponse.of(result.proposal)


@router.post(
    "/proposals/preview",
    summary="Try a transcript against your own fee table, without creating a proposal",
    description=(
        "Same extraction and pricing as POST /proposals, against your current fee table, but "
        "nothing is stored: it never appears in GET /proposals or /reports/summary. For trying "
        "one of the evaluation's example transcripts, or your own, against your own catalogue. "
        "There is no golden-set scoring here — only the admin evaluation console can do that, "
        "since there's no mapping from your own codes to the golden set's service keys."
    ),
)
def preview_proposal(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: CreateProposalRequest
) -> PreviewResponse:
    try:
        preview = service.preview_proposal(engine, gateway, firm_id, body.transcript)
    except InvalidTranscriptError as error:
        raise ApiError(
            422,
            "invalid_transcript",
            f"The transcript cannot be used: {error}.",
            errors=[{"path": "transcript", "message": str(error), "code": "invalid_transcript"}],
        ) from error
    except EmptyFeeTableError as error:
        raise ApiError(
            409,
            "fee_table_empty",
            "Your fee table has no services. Add them with PUT /fee-table, then try again.",
        ) from error
    except ModelCallError as error:
        raise _model_failure(error) from error
    return PreviewResponse.of(preview)


@router.get("/proposals", summary="List proposals, newest first")
def list_proposals(
    firm_id: CallingFirm,
    engine: EngineDep,
    status: ProposalStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ProposalListResponse:
    try:
        page = service.list_proposals(engine, firm_id, status=status, limit=limit, cursor=cursor)
    except ValueError as error:
        raise ApiError(
            422,
            "invalid_cursor",
            "The cursor is not valid; use next_cursor from a previous page.",
            errors=[{"path": "cursor", "message": str(error), "code": "invalid_cursor"}],
        ) from error
    return ProposalListResponse(
        items=[ProposalSummaryResponse.of(item) for item in page.items],
        next_cursor=page.next_cursor,
    )


@router.get("/proposals/{proposal_id}", summary="Read a proposal")
def get_proposal(firm_id: CallingFirm, engine: EngineDep, proposal_id: UUID) -> ProposalResponse:
    try:
        return ProposalResponse.of(service.get_proposal(engine, firm_id, proposal_id))
    except service.ProposalNotFoundError as error:
        raise _proposal_not_found(proposal_id) from error


@router.patch(
    "/proposals/{proposal_id}/line_items",
    summary="Change quantities, remove lines or add services",
    description=(
        "All edits are applied together or not at all, and every problem is reported at once. "
        "Lines are repriced from their own stored price and rule, never the current fee table; "
        "added services come from the fee table version the proposal was priced from."
    ),
)
def edit_line_items(
    firm_id: CallingFirm, engine: EngineDep, proposal_id: UUID, body: LineEditsRequest
) -> ProposalResponse:
    try:
        proposal = service.edit_lines(
            engine,
            firm_id,
            proposal_id,
            body.to_domain(),
            expected_revision=body.expected_revision,
        )
    except service.ProposalNotFoundError as error:
        raise _proposal_not_found(proposal_id) from error
    except service.ProposalNotEditableError as error:
        raise _not_editable(error) from error
    except service.RevisionConflictError as error:
        raise _revision_conflict(error) from error
    except InvalidLineEditsError as error:
        raise ApiError(
            422,
            "invalid_line_edits",
            f"The edit has {len(error.errors)} problem(s); nothing was changed.",
            errors=[
                {"path": item.path, "message": item.message, "code": item.code}
                for item in error.errors
            ],
        ) from error
    return ProposalResponse.of(proposal)


@router.post(
    "/proposals/{proposal_id}/review_items/{item_id}/resolve",
    summary="Resolve a review item with a note",
    description="When no review item is left open, the proposal's status becomes draft.",
)
def resolve_review_item(
    firm_id: CallingFirm,
    engine: EngineDep,
    proposal_id: UUID,
    item_id: UUID,
    body: ResolveReviewItemRequest,
) -> ProposalResponse:
    try:
        proposal = service.resolve_review_item(
            engine,
            firm_id,
            proposal_id,
            item_id,
            body.note,
            expected_revision=body.expected_revision,
        )
    except service.ProposalNotFoundError as error:
        raise _proposal_not_found(proposal_id) from error
    except service.ReviewItemNotFoundError as error:
        raise ApiError(
            404, "review_item_not_found", f"No review item {item_id} on this proposal."
        ) from error
    except service.ReviewItemAlreadyResolvedError as error:
        raise ApiError(
            409, "review_item_already_resolved", "This review item is already resolved."
        ) from error
    except service.ProposalNotEditableError as error:
        raise _not_editable(error) from error
    except service.RevisionConflictError as error:
        raise _revision_conflict(error) from error
    return ProposalResponse.of(proposal)


@router.post(
    "/proposals/{proposal_id}/send",
    summary="Send a proposal for signature",
    description=(
        "Moves the proposal to 'sent'. Refused with 409 while any review item is open. "
        "Sending an already-sent proposal is a no-op. Once sent, its lines and reviews can no "
        "longer be changed."
    ),
)
def send_proposal(
    firm_id: CallingFirm, engine: EngineDep, proposal_id: UUID
) -> ProposalResponse:
    from t2p.services import signing

    try:
        proposal = signing.send(engine, firm_id, proposal_id)
    except service.ProposalNotFoundError as error:
        raise _proposal_not_found(proposal_id) from error
    except signing.ProposalNotSendableError as error:
        code = "proposal_has_open_reviews" if error.open_reviews else "proposal_not_sendable"
        raise ApiError(
            409, code, f"{str(error).capitalize()}.", extra={"status": error.status.value}
        ) from error
    return ProposalResponse.of(proposal)


@router.get(
    "/proposals/{proposal_id}/document",
    summary="The proposal as Markdown or HTML",
    description=(
        "The client-facing proposal: services, fees, total and an acceptance block. Review "
        "items, status and fee-table details are left out. Totals are the same as "
        "GET /proposals/{id}."
    ),
    response_class=PlainTextResponse,
    responses={
        200: {
            "content": {"text/markdown": {}, "text/html": {}},
            "description": "The rendered proposal.",
        }
    },
)
def get_document(
    firm_id: CallingFirm,
    engine: EngineDep,
    proposal_id: UUID,
    format: Literal["markdown", "html"] = "markdown",  # noqa: A002 - the public parameter name
) -> Response:
    try:
        document = service.get_document(engine, firm_id, proposal_id)
    except service.ProposalNotFoundError as error:
        raise _proposal_not_found(proposal_id) from error

    if format == "html":
        return HTMLResponse(
            render_html(document),
            headers={
                # Nothing in the document needs scripts, images or outside resources.
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                "X-Content-Type-Options": "nosniff",
            },
        )
    return PlainTextResponse(
        render_markdown(document),
        media_type="text/markdown; charset=utf-8",
        headers={"X-Content-Type-Options": "nosniff"},
    )


# ---------------------------------------------------------------------------------- errors


def _proposal_not_found(proposal_id: UUID) -> ApiError:
    return ApiError(404, "proposal_not_found", f"No proposal {proposal_id}.")


def _not_editable(error: service.ProposalNotEditableError) -> ApiError:
    return ApiError(
        409,
        "proposal_not_editable",
        f"{str(error).capitalize()}; it has been sent for signature.",
        extra={"status": error.status.value},
    )


def _revision_conflict(error: service.RevisionConflictError) -> ApiError:
    return ApiError(
        409,
        "revision_conflict",
        "The proposal changed since you read it; reload it and try again.",
        extra={"current_revision": error.current},
    )


# Failures that may well clear if the same request is sent again later.
_TRANSIENT = frozenset(
    {
        FailureKind.RATE_LIMITED,
        FailureKind.TIMEOUT,
        FailureKind.UNAVAILABLE,
        FailureKind.DEADLINE_EXCEEDED,
    }
)


def _model_failure(error: ModelCallError) -> ApiError:
    """503 with Retry-After when trying later may work; 502 when the model or its
    configuration must change. The provider's own message is logged, never returned."""
    logger.warning("model call failed after %d attempt(s): %s", error.attempts, error)
    if error.kind in _TRANSIENT:
        retry_after = max(1, round(error.retry_after or 30))
        return ApiError(
            503,
            "model_unavailable",
            "The model could not be reached in time; nothing was stored. Try again later.",
            headers={"Retry-After": str(retry_after)},
            extra={"failure_kind": error.kind.value, "attempts": error.attempts},
        )
    return ApiError(
        502,
        "model_call_failed",
        f"The model call failed ({error.kind.value}); nothing was stored.",
        extra={"failure_kind": error.kind.value, "attempts": error.attempts},
    )
