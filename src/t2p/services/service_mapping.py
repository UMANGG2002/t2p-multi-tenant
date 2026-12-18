"""Matching a firm's own catalogue to the golden set's service vocabulary, with the model.

The golden cases are written in service keys (``individual_return``) so they can be scored
against any firm. The two sample firms have a hand-written map and generated firms know theirs
by construction, but a real firm that typed its own fee table has neither: ``TX_PREP`` could be
anything. One model call reads that firm's own service names and matches them to the
vocabulary.

Nothing here is trusted on its own: the answer is validated against the closed set of service
keys and the firm's real codes, and a person approves it before any score is computed from it.
A wrong mapping would make the evaluation blame the model for the harness's own mistake, which
is the one error an evaluation must never make.
"""

import json
from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, Field

from t2p.domain.fee_table import FeeTable
from t2p.llm import ModelCallError, ModelGateway, StructuredCall


@dataclass(frozen=True)
class Service:
    key: str
    label: str
    unit: str


def load_services() -> list[Service]:
    """The vocabulary that lives with the golden set, so it stays in step with the cases.

    Imported lazily from the eval package, which resolves its own location: a hard-coded path
    relative to this file would be wrong in the container, where t2p is installed under .venv
    and eval/ sits beside it.
    """
    from eval.harness.golden import GOLDEN_DIR

    data = json.loads((GOLDEN_DIR / "services.json").read_text(encoding="utf-8"))["services"]
    return [Service(key, value["label"], value["unit"]) for key, value in data.items()]


class _Match(BaseModel):
    code: str
    service: str | None = Field(description="A service key, or null when none of them fit.")


class _Mapping(BaseModel):
    matches: list[_Match]


_INSTRUCTIONS: Final = """\
You match an accounting firm's own service catalogue to a fixed list of service types.

For every row of the firm's catalogue, say which service type it is, by key. Use null when no
service type fits that row — a firm may offer things the list does not cover, and a wrong match
is far worse than null. Match on meaning, not on wording: firms name the same service
differently. Use each service key at most once; if two rows could be the same service, pick the
better fit and leave the other null.
"""


def propose_mapping(
    gateway: ModelGateway, table: FeeTable, services: list[Service] | None = None
) -> dict[str, str]:
    """``{service key: the firm's code}`` for the services this firm appears to offer.

    Raises ``ModelCallError``. Services left out are the ones this firm does not offer; the
    caller treats those as "expected in review", which is what the brief asks for.
    """
    services = services if services is not None else load_services()
    catalogue = "\n".join(
        json.dumps(
            {"code": row.code, "service": row.name, "quantity_note": row.quantity_hint or ""},
            ensure_ascii=False,
        )
        for row in table.rows
    )
    vocabulary = "\n".join(
        json.dumps({"key": s.key, "means": s.label, "counted": s.unit}, ensure_ascii=False)
        for s in services
    )
    result = gateway.call(
        StructuredCall(
            instructions=_INSTRUCTIONS,
            user_content=(
                f"<service_types>\n{vocabulary}\n</service_types>\n\n"
                f"<catalogue>\n{catalogue}\n</catalogue>"
            ),
            output_type=_Mapping,
        )
    )
    return _validated(result.output, table, {s.key for s in services})


def _validated(mapping: _Mapping, table: FeeTable, known: set[str]) -> dict[str, str]:
    """Keep only matches that name a real code and a real service, one code per service."""
    codes = {row.code for row in table.rows}
    out: dict[str, str] = {}
    for match in mapping.matches:
        if match.service is None or match.service not in known or match.code not in codes:
            continue
        out.setdefault(match.service, match.code)  # first wins; the reviewer can change it
    return out


def propose_or_empty(
    gateway: ModelGateway, table: FeeTable, services: list[Service] | None = None
) -> tuple[dict[str, str], str | None]:
    """A suggestion plus the reason it is missing, so a model outage never blocks the page."""
    try:
        return propose_mapping(gateway, table, services), None
    except ModelCallError as error:
        return {}, f"{error}"
