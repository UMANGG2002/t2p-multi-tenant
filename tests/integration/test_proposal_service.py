"""The proposal service against the database, for paths the API tests cannot force."""

from uuid import UUID

import pytest
from pydantic import BaseModel
from sqlalchemy import Engine, text

from t2p.domain.extraction import ModelExtraction
from t2p.domain.fee_table import parse_fee_table
from t2p.llm import ModelGateway, RetryPolicy, StructuredCall
from t2p.llm.gateway import AttemptMode, AttemptResult
from t2p.services.fee_tables import replace_fee_table
from t2p.services.proposals import create_proposal
from tests.fakes import ScriptedBackend
from tests.integration.factories import seed_firm

pytestmark = pytest.mark.integration

TRANSCRIPT = "Prospect: I need one A, please."
ANSWER = ModelExtraction.model_validate(
    {
        "client_name": "Pat",
        "line_items": [{"code": "A", "quantity": 1, "evidence": "I need one A, please."}],
        "review_items": [],
    }
)


class RacingBackend:
    """While the model is "thinking", another request stores the same transcript first."""

    model_name = "fake:racing"

    def __init__(self, engine: Engine, firm_id: UUID) -> None:
        self._engine = engine
        self._firm_id = firm_id
        self.winner: UUID | None = None

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        other = ModelGateway(ScriptedBackend([ANSWER]), RetryPolicy(max_attempts=1))
        self.winner = create_proposal(self._engine, other, self._firm_id, TRANSCRIPT).proposal.id
        return AttemptResult(
            output=ANSWER,  # type: ignore[arg-type]
            input_tokens=None,
            output_tokens=None,
            raw_messages=b"[]",
        )


def test_losing_a_race_on_the_same_transcript_returns_the_winners_proposal(
    app_engine: Engine, owner_engine: Engine
) -> None:
    firm = seed_firm(owner_engine)
    racer = RacingBackend(app_engine, firm.id)

    result = create_proposal(
        app_engine, ModelGateway(racer, RetryPolicy(max_attempts=1)), firm.id, TRANSCRIPT
    )

    assert result.created is False
    assert result.proposal.id == racer.winner
    with owner_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT count(*) FROM proposals WHERE transcript = :t"), {"t": TRANSCRIPT}
        ).scalar_one()
    assert stored == 1


def test_a_proposal_is_priced_from_the_version_the_model_saw(
    app_engine: Engine, owner_engine: Engine
) -> None:
    """If the fee table changes during the model call, the proposal keeps the version (and
    prices) the model was given: its codes were chosen from that catalogue."""
    firm = seed_firm(owner_engine)

    class ChangesPricesMidCall(ScriptedBackend):
        def attempt[T: BaseModel](
            self, call: StructuredCall[T], *, mode: AttemptMode
        ) -> AttemptResult[T]:
            replace_fee_table(
                app_engine,
                firm.id,
                parse_fee_table(
                    [{"code": "A", "name": "Service A", "unit_price": 999, "rule": "per_unit"}]
                ),
            )
            return super().attempt(call, mode=mode)

    gateway = ModelGateway(ChangesPricesMidCall([ANSWER]), RetryPolicy(max_attempts=1))
    proposal = create_proposal(app_engine, gateway, firm.id, TRANSCRIPT).proposal

    assert proposal.fee_table_version_id == firm.fee_table_version_id
    assert proposal.total == 100
