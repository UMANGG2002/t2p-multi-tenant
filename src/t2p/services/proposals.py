"""Creating, reading, editing and reviewing proposals.

Creating one takes two short transactions with the model call between them, so a slow model
never holds a database connection or lock:

1. read: is this call already a proposal? Which fee table version is current? (pinned)
2. model call, outside any transaction (``extract``)
3. write: store the proposal priced from the pinned version, with its lines and review items

If the same transcript arrives twice at once, both may reach the model, but the unique
fingerprint constraint stores only one proposal and both callers get it.
"""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import Engine

from t2p.db import TenantTx, tenant_tx
from t2p.domain.extraction import check_transcript, transcript_fingerprint
from t2p.domain.fee_table import FeeTable
from t2p.domain.imports import simhash
from t2p.domain.proposals import (
    LineEdits,
    LineSource,
    Proposal,
    ProposalDocument,
    ProposalLine,
    ProposalReviewItem,
    ProposalStatus,
    apply_line_edits,
    status_for,
)
from t2p.llm import ModelGateway
from t2p.repositories import fee_tables as fee_table_repository
from t2p.repositories import firms as firm_repository
from t2p.repositories import proposals as repository
from t2p.repositories.proposals import Cursor, NewProposal, ProposalSummary
from t2p.services.extraction import EmptyFeeTableError, Extraction, extract


class ProposalNotFoundError(LookupError):
    pass


class ReviewItemNotFoundError(LookupError):
    pass


class ReviewItemAlreadyResolvedError(ValueError):
    pass


class ProposalNotEditableError(ValueError):
    """A proposal that has been sent for signature can no longer be edited."""

    def __init__(self, status: ProposalStatus) -> None:
        super().__init__(f"a {status.value} proposal cannot be changed")
        self.status = status


class RevisionConflictError(ValueError):
    """The proposal changed since the caller read it."""

    def __init__(self, expected: int, current: int) -> None:
        super().__init__(f"expected revision {expected}, but the proposal is at {current}")
        self.expected = expected
        self.current = current


@dataclass(frozen=True)
class CreateResult:
    proposal: Proposal
    created: bool  # False when this transcript was already a proposal


@dataclass(frozen=True)
class ProposalPage:
    items: list[ProposalSummary]
    next_cursor: str | None


def create_proposal(
    engine: Engine, gateway: ModelGateway, firm_id: UUID, transcript: str
) -> CreateResult:
    """Raises ``InvalidTranscriptError``, ``EmptyFeeTableError`` or ``ModelCallError``.

    Nothing is stored unless the model call succeeds.
    """
    check_transcript(transcript)
    fingerprint = transcript_fingerprint(transcript)

    with tenant_tx(engine, firm_id) as tx:
        existing_id = repository.find_id_by_fingerprint(tx, fingerprint)
        if existing_id is not None:
            return CreateResult(_must_get(tx, existing_id), created=False)
        pinned = fee_table_repository.get_current(tx)

    if pinned is None or pinned.table.is_empty:
        raise EmptyFeeTableError(
            "your fee table has no services; add them with PUT /fee-table before "
            "creating proposals"
        )

    extraction = extract(gateway, pinned.table, transcript)
    new = _new_proposal(extraction, pinned.version_id, pinned.table, transcript, fingerprint)

    with tenant_tx(engine, firm_id) as tx:
        created = repository.insert_proposal(tx, new)
        proposal_id = new.id if created else repository.find_id_by_fingerprint(tx, fingerprint)
        assert proposal_id is not None  # a conflict means the other proposal exists
        return CreateResult(_must_get(tx, proposal_id), created=created)


@dataclass(frozen=True)
class PreviewProposal:
    """What a transcript would produce against the caller's current fee table. Never stored:

    for a firm to try a transcript (its own, or one of the eval golden transcripts) against its
    own catalogue without creating a real proposal or affecting its reports. There is no golden
    comparison here — only the admin evaluation console (generated firms, a known golden set)
    can score precision/recall, since there is no mapping from an arbitrary firm's own codes to
    the golden set's service keys.
    """

    status: ProposalStatus
    client_name: str | None
    lines: tuple[ProposalLine, ...]
    review_items: tuple[ProposalReviewItem, ...]

    @property
    def total(self) -> int:
        return sum(line.line_total for line in self.lines)


def preview_proposal(
    engine: Engine, gateway: ModelGateway, firm_id: UUID, transcript: str
) -> PreviewProposal:
    """Raises ``InvalidTranscriptError``, ``EmptyFeeTableError`` or ``ModelCallError``."""
    check_transcript(transcript)
    with tenant_tx(engine, firm_id) as tx:
        pinned = fee_table_repository.get_current(tx)

    if pinned is None or pinned.table.is_empty:
        raise EmptyFeeTableError(
            "your fee table has no services; add them with PUT /fee-table before trying a "
            "transcript"
        )

    extraction = extract(gateway, pinned.table, transcript)
    reconciled = extraction.reconciled
    position = {row.code: index for index, row in enumerate(pinned.table.rows)}
    lines = tuple(
        ProposalLine.priced(
            line.row,
            fee_table_position=position[line.row.code],
            quantity=line.quantity,
            evidence=line.evidence,
            source=LineSource.EXTRACTED,
        )
        for line in reconciled.lines
    )
    review_items = tuple(
        ProposalReviewItem(
            id=uuid4(), position=index, kind=item.kind.value, reason=item.reason, evidence=item.evidence
        )
        for index, item in enumerate(reconciled.review_items)
    )
    return PreviewProposal(
        status=status_for(review_items),
        client_name=reconciled.client_name,
        lines=lines,
        review_items=review_items,
    )


def get_proposal(engine: Engine, firm_id: UUID, proposal_id: UUID) -> Proposal:
    with tenant_tx(engine, firm_id) as tx:
        return _get_or_raise(tx, proposal_id)


def list_proposals(
    engine: Engine,
    firm_id: UUID,
    *,
    status: ProposalStatus | None = None,
    limit: int,
    cursor: str | None = None,
) -> ProposalPage:
    """Raises ``ValueError`` for a cursor this API did not issue."""
    after = Cursor.decode(cursor) if cursor is not None else None
    with tenant_tx(engine, firm_id) as tx:
        items = repository.list_summaries(tx, status=status, limit=limit + 1, after=after)
    next_cursor = None
    if len(items) > limit:
        items = items[:limit]
        next_cursor = Cursor(items[-1].created_at, items[-1].id).encode()
    return ProposalPage(items=items, next_cursor=next_cursor)


def edit_lines(
    engine: Engine,
    firm_id: UUID,
    proposal_id: UUID,
    edits: LineEdits,
    *,
    expected_revision: int | None = None,
) -> Proposal:
    """Apply an advisor's line edits all-or-nothing. Raises ``InvalidLineEditsError``,
    ``ProposalNotFoundError`` or ``RevisionConflictError``."""
    with tenant_tx(engine, firm_id) as tx:
        proposal = _get_or_raise(tx, proposal_id, for_update=True)
        _require_editable(proposal)
        _check_revision(proposal, expected_revision)

        pinned = fee_table_repository.get_by_id(tx, proposal.fee_table_version_id)
        assert pinned is not None  # versions are never deleted, and the foreign key holds
        edited = apply_line_edits(proposal.lines, edits, pinned.table)

        repository.save_line_edits(tx, proposal_id, edited)
        repository.record_change(tx, proposal_id, status=proposal.status)
        return _must_get(tx, proposal_id)


def resolve_review_item(
    engine: Engine,
    firm_id: UUID,
    proposal_id: UUID,
    item_id: UUID,
    note: str,
    *,
    expected_revision: int | None = None,
) -> Proposal:
    """Close one review item with a note. The proposal becomes ``draft`` when none is open."""
    with tenant_tx(engine, firm_id) as tx:
        proposal = _get_or_raise(tx, proposal_id, for_update=True)
        _require_editable(proposal)
        _check_revision(proposal, expected_revision)

        item = proposal.review_item(item_id)
        if item is None:
            raise ReviewItemNotFoundError(f"no review item {item_id} on this proposal")
        if not item.is_open:
            raise ReviewItemAlreadyResolvedError("this review item is already resolved")

        repository.resolve_review_item(tx, item_id, note)
        still_open = [other for other in proposal.review_items if other.id != item_id]
        repository.record_change(tx, proposal_id, status=status_for(still_open))
        return _must_get(tx, proposal_id)


def get_document(engine: Engine, firm_id: UUID, proposal_id: UUID) -> ProposalDocument:
    with tenant_tx(engine, firm_id) as tx:
        proposal = _get_or_raise(tx, proposal_id)
        return ProposalDocument(firm_name=firm_repository.get_firm(tx).name, proposal=proposal)


# ---------------------------------------------------------------------------------- helpers


def _new_proposal(
    extraction: Extraction,
    fee_table_version_id: UUID,
    table: FeeTable,
    transcript: str,
    fingerprint: str,
) -> NewProposal:
    reconciled = extraction.reconciled
    position = {row.code: index for index, row in enumerate(table.rows)}
    lines = tuple(
        ProposalLine.priced(
            line.row,
            fee_table_position=position[line.row.code],
            quantity=line.quantity,
            evidence=line.evidence,
            source=LineSource.EXTRACTED,
        )
        for line in reconciled.lines
    )
    review_items = tuple(
        ProposalReviewItem(
            id=uuid4(),
            position=index,
            kind=item.kind.value,
            reason=item.reason,
            evidence=item.evidence,
        )
        for index, item in enumerate(reconciled.review_items)
    )
    metadata = extraction.metadata
    return NewProposal(
        id=uuid4(),
        fee_table_version_id=fee_table_version_id,
        status=status_for(review_items),
        client_name=reconciled.client_name,
        transcript=transcript,
        transcript_fingerprint=fingerprint,
        transcript_simhash=simhash(transcript),
        extraction={
            "model": metadata.model,
            "prompt_version": extraction.prompt_version,
            "output_mode": metadata.output_mode,
            "attempts": metadata.attempts,
            "latency_ms": metadata.latency_ms,
            "input_tokens": metadata.input_tokens,
            "output_tokens": metadata.output_tokens,
            "model_output": extraction.raw_output.model_dump(mode="json"),
        },
        lines=lines,
        review_items=review_items,
    )


def _require_editable(proposal: Proposal) -> None:
    if not proposal.status.is_open_for_editing:
        raise ProposalNotEditableError(proposal.status)


def _check_revision(proposal: Proposal, expected: int | None) -> None:
    if expected is not None and expected != proposal.revision:
        raise RevisionConflictError(expected, proposal.revision)


def _get_or_raise(tx: TenantTx, proposal_id: UUID, *, for_update: bool = False) -> Proposal:
    proposal = repository.get(tx, proposal_id, for_update=for_update)
    if proposal is None:
        raise ProposalNotFoundError(f"no proposal {proposal_id}")
    return proposal


def _must_get(tx: TenantTx, proposal_id: UUID) -> Proposal:
    proposal = repository.get(tx, proposal_id)
    assert proposal is not None  # written or found in this same transaction
    return proposal
