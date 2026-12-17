"""Storing and loading proposals, their lines and their review items.

Every function takes a ``TenantTx``; row-level security limits each one to the calling firm's
rows, and the explicit ``firm_id`` conditions say the same thing in the query itself.
"""

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, insert, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from t2p.db import TenantTx
from t2p.db.tables import fee_table_versions, proposal_lines, proposals, review_items
from t2p.domain.imports import to_signed
from t2p.domain.pricing import parse_rule
from t2p.domain.proposals import (
    EditedLines,
    LineSource,
    Proposal,
    ProposalLine,
    ProposalReviewItem,
    ProposalStatus,
)


@dataclass(frozen=True)
class NewProposal:
    id: UUID
    fee_table_version_id: UUID
    status: ProposalStatus
    client_name: str | None
    transcript: str
    transcript_fingerprint: str
    transcript_simhash: int
    extraction: dict[str, Any]
    lines: tuple[ProposalLine, ...]
    review_items: tuple[ProposalReviewItem, ...]


@dataclass(frozen=True)
class ProposalSummary:
    id: UUID
    status: ProposalStatus
    client_name: str | None
    total: int
    line_count: int
    open_review_count: int
    fee_table_version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Cursor:
    """Where a page of the newest-first listing ended."""

    created_at: datetime
    id: UUID

    def encode(self) -> str:
        raw = f"{self.created_at.isoformat()}|{self.id}".encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, value: str) -> "Cursor":
        """Raises ``ValueError`` for anything that is not a cursor this API issued."""
        try:
            raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode()
            created_at, proposal_id = raw.split("|")
            parsed = cls(datetime.fromisoformat(created_at), UUID(proposal_id))
        except (binascii.Error, UnicodeDecodeError, ValueError) as error:
            raise ValueError("not a valid cursor") from error
        if parsed.created_at.tzinfo is None:
            raise ValueError("not a valid cursor")
        return parsed


# ---------------------------------------------------------------------------------- writes


def find_id_by_fingerprint(tx: TenantTx, fingerprint: str) -> UUID | None:
    return tx.connection.execute(
        select(proposals.c.id).where(
            proposals.c.firm_id == tx.firm_id,
            proposals.c.transcript_fingerprint == fingerprint,
        )
    ).scalar_one_or_none()


def insert_proposal(tx: TenantTx, new: NewProposal) -> bool:
    """Store ``new`` with its lines and review items. False if this call is already stored.

    The unique (firm_id, transcript_fingerprint) constraint decides, so two requests racing
    with the same transcript store one proposal, never two.
    """
    inserted = tx.connection.execute(
        pg_insert(proposals)
        .values(
            id=new.id,
            firm_id=tx.firm_id,
            fee_table_version_id=new.fee_table_version_id,
            status=new.status.value,
            client_name=new.client_name,
            transcript=new.transcript,
            transcript_fingerprint=new.transcript_fingerprint,
            transcript_simhash=to_signed(new.transcript_simhash),
            extraction=new.extraction,
        )
        .on_conflict_do_nothing(index_elements=["firm_id", "transcript_fingerprint"])
        .returning(proposals.c.id)
    ).scalar_one_or_none()
    if inserted is None:
        return False

    insert_lines(tx, new.id, new.lines)
    if new.review_items:
        tx.connection.execute(
            insert(review_items),
            [
                {
                    "id": item.id,
                    "firm_id": tx.firm_id,
                    "proposal_id": new.id,
                    "position": item.position,
                    "kind": item.kind,
                    "reason": item.reason,
                    "evidence": item.evidence,
                }
                for item in new.review_items
            ],
        )
    return True


def insert_lines(tx: TenantTx, proposal_id: UUID, lines: tuple[ProposalLine, ...]) -> None:
    if not lines:
        return
    tx.connection.execute(
        insert(proposal_lines),
        [
            {
                "id": line.id,
                "firm_id": tx.firm_id,
                "proposal_id": proposal_id,
                "fee_table_position": line.fee_table_position,
                "code": line.code,
                "name": line.name,
                "unit_price": line.unit_price,
                "rule": line.pricing.rule,
                "rule_params": line.pricing.model_dump(exclude={"rule"}),
                "quantity": line.quantity,
                "line_total": line.line_total,
                "evidence": line.evidence,
                "source": line.source.value,
            }
            for line in lines
        ],
    )


def save_line_edits(tx: TenantTx, proposal_id: UUID, edited: EditedLines) -> None:
    """Write an edit: only quantity and total change on an existing line, never its price."""
    if edited.removed:
        tx.connection.execute(
            delete(proposal_lines).where(
                proposal_lines.c.proposal_id == proposal_id,
                proposal_lines.c.id.in_(edited.removed),
            )
        )
    for line in edited.changed:
        tx.connection.execute(
            update(proposal_lines)
            .where(proposal_lines.c.proposal_id == proposal_id, proposal_lines.c.id == line.id)
            .values(quantity=line.quantity, line_total=line.line_total)
        )
    insert_lines(tx, proposal_id, edited.added)


def resolve_review_item(tx: TenantTx, item_id: UUID, note: str) -> None:
    tx.connection.execute(
        update(review_items)
        .where(review_items.c.id == item_id, review_items.c.resolved_at.is_(None))
        .values(resolution_note=note, resolved_at=func.now())
    )


def record_change(tx: TenantTx, proposal_id: UUID, *, status: ProposalStatus) -> None:
    """Mark the proposal changed: set its status, bump its revision and updated_at."""
    tx.connection.execute(
        update(proposals)
        .where(proposals.c.firm_id == tx.firm_id, proposals.c.id == proposal_id)
        .values(status=status.value, revision=proposals.c.revision + 1, updated_at=func.now())
    )


# ---------------------------------------------------------------------------------- reads


def get(tx: TenantTx, proposal_id: UUID, *, for_update: bool = False) -> Proposal | None:
    """The whole proposal. ``for_update`` locks it until the transaction ends, so two edits to
    the same proposal run one after the other."""
    query = (
        select(proposals, fee_table_versions.c.version.label("fee_table_version"))
        .join(fee_table_versions, fee_table_versions.c.id == proposals.c.fee_table_version_id)
        .where(proposals.c.id == proposal_id)
    )
    if for_update:
        query = query.with_for_update(of=proposals)
    header = tx.connection.execute(query).one_or_none()
    if header is None:
        return None

    line_rows = tx.connection.execute(
        select(proposal_lines)
        .where(proposal_lines.c.proposal_id == proposal_id)
        .order_by(proposal_lines.c.fee_table_position)
    ).all()
    item_rows = tx.connection.execute(
        select(review_items)
        .where(review_items.c.proposal_id == proposal_id)
        .order_by(review_items.c.position)
    ).all()

    return Proposal(
        id=header.id,
        status=ProposalStatus(header.status),
        client_name=header.client_name,
        transcript=header.transcript,
        fee_table_version_id=header.fee_table_version_id,
        fee_table_version=header.fee_table_version,
        lines=tuple(
            ProposalLine(
                id=row.id,
                fee_table_position=row.fee_table_position,
                code=row.code,
                name=row.name,
                unit_price=row.unit_price,
                pricing=parse_rule({"rule": row.rule, **row.rule_params}),
                quantity=row.quantity,
                line_total=row.line_total,
                evidence=row.evidence,
                source=LineSource(row.source),
            )
            for row in line_rows
        ),
        review_items=tuple(
            ProposalReviewItem(
                id=row.id,
                position=row.position,
                kind=row.kind,
                reason=row.reason,
                evidence=row.evidence,
                resolution_note=row.resolution_note,
                resolved_at=row.resolved_at,
            )
            for row in item_rows
        ),
        revision=header.revision,
        created_at=header.created_at,
        updated_at=header.updated_at,
        extraction=header.extraction,
    )


def list_summaries(
    tx: TenantTx, *, status: ProposalStatus | None, limit: int, after: Cursor | None
) -> list[ProposalSummary]:
    """Newest first. Totals and counts are computed in the database."""
    total = (
        select(func.coalesce(func.sum(proposal_lines.c.line_total), 0))
        .where(proposal_lines.c.proposal_id == proposals.c.id)
        .scalar_subquery()
    )
    line_count = (
        select(func.count())
        .where(proposal_lines.c.proposal_id == proposals.c.id)
        .scalar_subquery()
    )
    open_reviews = (
        select(func.count())
        .where(review_items.c.proposal_id == proposals.c.id, review_items.c.resolved_at.is_(None))
        .scalar_subquery()
    )
    query = (
        select(
            proposals.c.id,
            proposals.c.status,
            proposals.c.client_name,
            proposals.c.created_at,
            proposals.c.updated_at,
            fee_table_versions.c.version,
            total.label("total"),
            line_count.label("line_count"),
            open_reviews.label("open_review_count"),
        )
        .join(fee_table_versions, fee_table_versions.c.id == proposals.c.fee_table_version_id)
        .where(proposals.c.firm_id == tx.firm_id)
        .order_by(proposals.c.created_at.desc(), proposals.c.id.desc())
        .limit(limit)
    )
    if status is not None:
        query = query.where(proposals.c.status == status.value)
    if after is not None:
        query = query.where(
            tuple_(proposals.c.created_at, proposals.c.id) < tuple_(after.created_at, after.id)
        )

    return [
        ProposalSummary(
            id=row.id,
            status=ProposalStatus(row.status),
            client_name=row.client_name,
            total=int(row.total),
            line_count=row.line_count,
            open_review_count=row.open_review_count,
            fee_table_version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in tx.connection.execute(query)
    ]


def record_signing_event(
    tx: TenantTx,
    *,
    proposal_id: UUID,
    event: str,
    provider_event_id: str,
    signed_at: datetime,
) -> bool:
    """Store a signing event. False when this event is already stored (a provider replay).

    The unique (firm_id, provider_event_id) constraint decides, so the same delivery arriving
    twice is recorded and applied once.
    """
    from t2p.db.tables import signing_events

    inserted = tx.connection.execute(
        pg_insert(signing_events)
        .values(
            firm_id=tx.firm_id,
            proposal_id=proposal_id,
            event=event,
            provider_event_id=provider_event_id,
            signed_at=signed_at,
        )
        .on_conflict_do_nothing(index_elements=["firm_id", "provider_event_id"])
        .returning(signing_events.c.id)
    ).scalar_one_or_none()
    return inserted is not None
