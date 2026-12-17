"""Generating test firms with random codes, names, prices and rules.

The point of the evaluation is that extraction works for *any* firm, not the two sample ones.
So each generated firm offers a random subset of the service vocabulary under codes, names,
prices and free-unit settings of its own. The prompt the model sees is built only from a
firm's own catalogue, so a firm that invents the code ``SVC_42`` for "individual return"
tests whether the model picks services by meaning rather than by recognising sample codes.

Every generated firm keeps a map from its codes back to the service keys, so the scorer can
line a proposal's codes up with the golden services. That map is an evaluation device; it is
never sent to the model.

A service a firm does not offer is how the brief's "should become a review item" case is
produced: a transcript that needs it (T2's bookkeeping, say) against a firm without it must
put it in review, because its code is not in that firm's catalogue.
"""

import random
import string
from dataclasses import dataclass, field
from typing import Any

# The eight services, with a few plausible display names and quantity hints each. The hint
# wording varies per firm, like a real fee table, but always says the same thing.
SERVICE_VOCABULARY: dict[str, dict[str, Any]] = {
    "individual_return": {
        "names": ["Individual return", "Personal tax return", "1040 personal filing", "Personal income return"],
        "hints": ["One per single or joint return", "Per return", "One per household return"],
        "rules": ["per_unit"],
    },
    "sole_prop_business": {
        "names": ["Sole proprietor business", "Self-employed schedule", "Small business schedule C", "Freelance business return"],
        "hints": ["Per business", "One per sole proprietorship"],
        "rules": ["per_unit"],
    },
    "s_corp_return": {
        "names": ["S corporation return", "S-corp company filing", "1120-S return", "Corporate S return"],
        "hints": ["Per company", "One per S corporation"],
        "rules": ["per_unit"],
    },
    "rental_property": {
        "names": ["Rental property", "Rental house or unit", "Schedule E rental", "Investment property"],
        "hints": ["Per property", "Per rental unit", "One per rental"],
        "rules": ["per_unit"],
    },
    "k1_forms": {
        "names": ["K-1 forms received", "Partnership K-1 statements", "K-1 schedules", "Partner K-1s"],
        "hints": ["Total number of K-1s received", "Count every K-1 received"],
        "rules": ["per_unit", "per_unit_after_free"],
    },
    "extra_state": {
        "names": ["Extra state return", "Additional state filing", "Out-of-state return", "Second state return"],
        "hints": ["Per state beyond the state of residence", "Per additional state"],
        "rules": ["per_unit"],
    },
    "bookkeeping_monthly": {
        "names": ["Monthly bookkeeping", "Bookkeeping, per month", "Ongoing books service", "Monthly ledger service"],
        "hints": ["Per month; ongoing monthly means 12", "Per month of bookkeeping"],
        "rules": ["per_unit"],
    },
    "planning_meeting": {
        "names": ["Tax planning meeting", "Planning session", "Advisory meeting", "Strategy session"],
        "hints": ["Per meeting; quarterly means 4", "Per planning session; quarterly is 4"],
        "rules": ["per_unit"],
    },
}
ALL_SERVICES = tuple(SERVICE_VOCABULARY)

# Every generated firm offers at least these, so the common T1/T4 lines can always be scored
# and a run is never trivially empty. The rest are a random subset, which is what produces the
# "firm does not offer this service" review cases.
ALWAYS_OFFERED = ("individual_return", "rental_property")

_FIRM_WORDS_A = ["Summit", "Harbor", "Cedar", "Keystone", "Vanguard", "Meridian", "Copper", "Laurel", "Granite", "Pinnacle"]
_FIRM_WORDS_B = ["Tax", "Advisory", "Accounting", "CPA", "Financial", "Partners", "Books"]
_FIRM_WORDS_C = ["Group", "Partners", "LLP", "Associates", "Co", "Collective"]


@dataclass(frozen=True)
class GeneratedFirm:
    name: str
    contact_email: str
    fee_table: list[dict[str, Any]]
    # The firm's code for each service it offers, and the reverse, for the scorer.
    code_of_service: dict[str, str]
    service_of_code: dict[str, str] = field(default_factory=dict)

    def offers(self, service: str) -> bool:
        return service in self.code_of_service


def _code(rng: random.Random) -> str:
    """A code string unlike any sample firm's: a prefix, digits and a suffix."""
    letters = "".join(rng.choices(string.ascii_uppercase, k=rng.randint(2, 4)))
    digits = "".join(rng.choices(string.digits, k=rng.randint(2, 3)))
    separator = rng.choice(["_", "-", ""])
    return f"{letters}{separator}{digits}"


def generate_firm(rng: random.Random, *, index: int) -> GeneratedFirm:
    """One firm offering a random subset of services under random codes, names and prices."""
    optional = [service for service in ALL_SERVICES if service not in ALWAYS_OFFERED]
    rng.shuffle(optional)
    chosen = set(ALWAYS_OFFERED) | set(optional[: rng.randint(2, len(optional))])

    name = f"{rng.choice(_FIRM_WORDS_A)} {rng.choice(_FIRM_WORDS_B)} {rng.choice(_FIRM_WORDS_C)}"
    # A tag keeps names and emails unique across a run, so re-running never collides.
    tag = "".join(rng.choices(string.ascii_lowercase + string.digits, k=6))
    email = f"eval-{index}-{tag}@example.com"

    fee_table: list[dict[str, Any]] = []
    code_of_service: dict[str, str] = {}
    service_of_code: dict[str, str] = {}
    used_codes: set[str] = set()
    # Keep the firm's own order random, so position is never a hidden signal.
    for service in rng.sample(sorted(chosen), k=len(chosen)):
        spec = SERVICE_VOCABULARY[service]
        code = _code(rng)
        while code in used_codes:
            code = _code(rng)
        used_codes.add(code)

        rule = rng.choice(spec["rules"])
        row: dict[str, Any] = {
            "code": code,
            "name": rng.choice(spec["names"]),
            "unit_price": rng.randrange(5_000, 300_000, 500),  # $50 to $3,000, whole dollars
            "rule": rule,
            "quantity_hint": rng.choice(spec["hints"]),
        }
        if rule == "per_unit_after_free":
            row["free_units"] = rng.randint(1, 3)
        fee_table.append(row)
        code_of_service[service] = code
        service_of_code[code] = service

    return GeneratedFirm(
        name=f"{name} #{index}",
        contact_email=email,
        fee_table=fee_table,
        code_of_service=code_of_service,
        service_of_code=service_of_code,
    )


def generate_firms(count: int, *, seed: int) -> list[GeneratedFirm]:
    rng = random.Random(seed)
    return [generate_firm(rng, index=index + 1) for index in range(count)]
