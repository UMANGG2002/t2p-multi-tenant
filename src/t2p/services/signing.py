"""Sending a proposal for signature, and applying what the signing provider reports back.

Two entry points:

- ``send`` moves a proposal to ``sent``. It is refused while any review item is open, because
  a proposal must not go to a client with a question still unanswered.
- ``apply_webhook`` takes a verified event and moves the proposal to ``signed`` or
  ``declined``. It is idempotent (a provider retries) and strictly scoped to one firm.

Both run inside ``tenant_tx(engine, firm_id)``. For the webhook the firm id comes from the URL
path, so that firm becomes the transaction's scope and row-level security confines every read
and write to it. A webhook addressed to firm A that names firm B's proposal therefore cannot
see it: the proposal is simply not there, and nothing changes. The isolation is the database's,
not a check in this code that could be forgotten.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine

from t2p.db import tenant_tx
from t2p.domain.proposals import Proposal, ProposalStatus
from t2p.repositories import proposals as repository
from t2p.services.proposals import ProposalNotFoundError, _get_or_raise


class ProposalNotSendableError(ValueError):
    """A proposal cannot be sent in its current state."""

    def __init__(self, status: ProposalStatus, *, open_reviews: int = 0) -> None:
        if open_reviews:
            message = f"{open_reviews} review item(s) still open; resolve them before sending"
        else:
            message = f"a {status.value} proposal cannot be sent"
        super().__init__(message)
        self.status = status
        self.open_reviews = open_reviews


class ProposalNotSentError(ValueError):
    """A signing event arrived for a proposal that was never sent."""

    def __init__(self, status: ProposalStatus) -> None:
        super().__init__(f"a {status.value} proposal has not been sent for signature")
        self.status = status


@dataclass(frozen=True)
class WebhookResult:
    proposal: Proposal
    applied: bool  # False when this event was already applied (a replay)


def send(engine: Engine, firm_id: UUID, proposal_id: UUID) -> Proposal:
    """Move a proposal to ``sent``. Raises ``ProposalNotFoundError`` or
    ``ProposalNotSendableError`` (open reviews, or already sent/signed/declined).

    Sending again once ``sent`` is a no-op that returns the proposal, so a double click does
    not error; only an unresolved review or a finished proposal is refused.
    """
    with tenant_tx(engine, firm_id) as tx:
        proposal = _get_or_raise(tx, proposal_id, for_update=True)
        if proposal.status is ProposalStatus.SENT:
            return proposal
        if proposal.status is ProposalStatus.NEEDS_REVIEW or proposal.open_review_items:
            raise ProposalNotSendableError(
                proposal.status, open_reviews=len(proposal.open_review_items)
            )
        if proposal.status is not ProposalStatus.DRAFT:
            raise ProposalNotSendableError(proposal.status)
        repository.record_change(tx, proposal_id, status=ProposalStatus.SENT)
        return _reload(tx, proposal_id)


def apply_webhook(
    engine: Engine,
    firm_id: UUID,
    *,
    proposal_id: UUID,
    event: str,
    provider_event_id: str,
    signed_at: datetime,
) -> WebhookResult:
    """Apply a verified signing event to one of ``firm_id``'s proposals.

    The signature is checked by the caller; this trusts the firm scope and the event. Raises
    ``ProposalNotFoundError`` when the proposal is not this firm's (so a cross-firm event
    changes nothing) and ``ProposalNotSentError`` when it was never sent.
    """
    target = ProposalStatus.SIGNED if event == "signed" else ProposalStatus.DECLINED
    with tenant_tx(engine, firm_id) as tx:
        proposal = _get_or_raise(tx, proposal_id, for_update=True)

        # Record the event first; if it is a replay the status is already where it should be.
        newly = repository.record_signing_event(
            tx,
            proposal_id=proposal_id,
            event=event,
            provider_event_id=provider_event_id,
            signed_at=signed_at,
        )
        if not newly:
            return WebhookResult(proposal=proposal, applied=False)

        # A new event is only applied to a proposal that is out for signature. A signed or
        # declined proposal has already reached a final state and is not moved again.
        if proposal.status is not ProposalStatus.SENT:
            raise ProposalNotSentError(proposal.status)

        repository.record_change(tx, proposal_id, status=target)
        return WebhookResult(proposal=_reload(tx, proposal_id), applied=True)


def _reload(tx: object, proposal_id: UUID) -> Proposal:
    from t2p.db import TenantTx

    assert isinstance(tx, TenantTx)
    proposal = repository.get(tx, proposal_id)
    assert proposal is not None  # changed in this same transaction
    return proposal
