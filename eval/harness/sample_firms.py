"""The two sample firms, adapted to the same interface the generated firms use.

The brief says to report sample and generated firms separately, so the harness scores the
sample firms too. Their fee tables live in ``data/firms``; the only thing added here is the
map from each firm's own codes to the service vocabulary, which is what the scorer needs and
which no model ever sees.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "firms"

# Each sample firm's codes mapped to service keys. Hand-written, because only a person can say
# that Northbeam's "SCH_C" and Ridgeway's "SOLE-PROP" are the same service.
SAMPLE_CODE_MAP: dict[str, dict[str, str]] = {
    "northbeam.json": {
        "IND_1040": "individual_return",
        "SCH_C": "sole_prop_business",
        "SCH_E_RENTAL": "rental_property",
        "S_CORP_1120S": "s_corp_return",
        "K1": "k1_forms",
        "STATE_EXTRA": "extra_state",
        "BOOKKEEPING_MONTHLY": "bookkeeping_monthly",
        "PLANNING_MEETING": "planning_meeting",
    },
    "ridgeway.json": {
        "PERS-RET": "individual_return",
        "SOLE-PROP": "sole_prop_business",
        "RENTAL": "rental_property",
        "K1-FORMS": "k1_forms",
        "STATE-ADD": "extra_state",
        "PLAN-SESSION": "planning_meeting",
    },
    "lakeshore.json": {
        "LS-1040": "individual_return",
        "LS-BIZ-SCHED": "sole_prop_business",
        "LS-RENT": "rental_property",
        "LS-SCORP": "s_corp_return",
        "LS-K1": "k1_forms",
        "LS-BOOKS": "bookkeeping_monthly",
    },
    "summit.json": {
        "SL-PERSONAL": "individual_return",
        "SL-SOLO-BIZ": "sole_prop_business",
        "SL-LANDLORD": "rental_property",
        "SL-S-CORP": "s_corp_return",
        "SL-OTHER-STATE": "extra_state",
        "SL-BOOKKEEP": "bookkeeping_monthly",
        "SL-STRATEGY": "planning_meeting",
    },
    "harborview.json": {
        "HV-IND": "individual_return",
        "HV-BUS": "sole_prop_business",
        "HV-RENTAL": "rental_property",
        "HV-K1": "k1_forms",
        "HV-STATE2": "extra_state",
        "HV-MEET": "planning_meeting",
    },
}


@dataclass(frozen=True)
class SampleFirm:
    name: str
    contact_email: str
    fee_table: list[dict[str, Any]]
    code_of_service: dict[str, str]
    service_of_code: dict[str, str] = field(default_factory=dict)

    def offers(self, service: str) -> bool:
        return service in self.code_of_service


def load_sample_firms() -> list[SampleFirm]:
    firms: list[SampleFirm] = []
    for filename, code_map in SAMPLE_CODE_MAP.items():
        data = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
        codes_present = {row["code"] for row in data["fee_table"]}
        missing = set(code_map) - codes_present
        extra = codes_present - set(code_map)
        if missing or extra:  # keep the map honest if a sample fee table changes
            raise ValueError(f"{filename}: code map out of sync (missing {missing}, extra {extra})")
        service_of_code = code_map
        code_of_service = {service: code for code, service in code_map.items()}
        firms.append(
            SampleFirm(
                name=data["name"],
                contact_email=data["contact_email"],
                fee_table=data["fee_table"],
                code_of_service=code_of_service,
                service_of_code=service_of_code,
            )
        )
    return firms
