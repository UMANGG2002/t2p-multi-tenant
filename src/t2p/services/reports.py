"""Reports over a firm's own proposals."""

from uuid import UUID

from sqlalchemy import Engine

from t2p.db import tenant_tx
from t2p.domain.proposals import ProposalStatus
from t2p.repositories import reports as repository
from t2p.repositories.reports import Summary


def summary(engine: Engine, firm_id: UUID) -> Summary:
    with tenant_tx(engine, firm_id) as tx:
        return repository.summary(tx, [status.value for status in ProposalStatus])
