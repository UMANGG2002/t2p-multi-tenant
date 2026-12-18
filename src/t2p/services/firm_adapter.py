"""A real firm, shaped the way the golden harness already expects.

``eval.harness.golden.expected_for_firm`` resolves a golden case against anything that can say
which services it offers, under which code, with a fee table to price from. The sample firms
and the generated firms both provide that shape; this does the same for a real firm, from its
own fee table plus an approved service mapping. With it, a firm that signed up five minutes ago
is scored by exactly the same code as the sample firms.
"""

from dataclasses import dataclass
from typing import Any

from t2p.domain.fee_table import FeeTable


@dataclass(frozen=True)
class RealFirm:
    name: str
    fee_table: list[dict[str, Any]]  # the brief's flat row format, what the harness prices from
    code_of_service: dict[str, str]
    service_of_code: dict[str, str]

    def offers(self, service: str) -> bool:
        return service in self.code_of_service


def adapt(name: str, table: FeeTable, mapping: dict[str, str]) -> RealFirm:
    """``mapping`` is service key -> this firm's code, as approved by a person."""
    codes = {row.code for row in table.rows}
    usable = {service: code for service, code in mapping.items() if code in codes}
    return RealFirm(
        name=name,
        fee_table=[row.to_wire() for row in table.rows],
        code_of_service=usable,
        service_of_code={code: service for service, code in usable.items()},
    )
