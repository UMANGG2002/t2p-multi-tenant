"""Pricing rules: the only code that turns a quantity into money.

Each rule is a small immutable Pydantic model:

- its fields are the rule's settings (for example ``free_units``), validated strictly;
- ``charge()`` is its formula, returning whole US cents;
- ``describe()`` is a short label for rendered proposals.

Adding a rule type takes two edits in this file: a new subclass, and its name in
``PricingRule`` below. Everything else (fee-table validation, API docs, proposal snapshots,
the contract tests) reads the list of rules from here.
"""

from abc import abstractmethod
from collections.abc import Mapping
from typing import Annotated, Final, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter

NonNegativeInt = Annotated[StrictInt, Field(ge=0)]


class PricingError(ValueError):
    """A line cannot be priced: invalid input, or a rule that broke its contract."""


class PricingRuleBase(BaseModel):
    """Base class for every pricing rule.

    Contract each rule must keep (enforced by ``price_line`` and the contract tests):

    - ``charge()`` returns an ``int`` number of cents that is never negative;
    - it is deterministic: the same inputs always give the same total;
    - a rule that divides must say how it rounds to the cent.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    @abstractmethod
    def charge(self, unit_price: int, quantity: int) -> int:
        """Line total in cents for ``quantity`` units at ``unit_price`` cents each."""

    @abstractmethod
    def describe(self) -> str:
        """Short human label, for example ``"first 2 free"``."""


class PerUnit(PricingRuleBase):
    """unit_price * quantity."""

    rule: Literal["per_unit"] = "per_unit"

    def charge(self, unit_price: int, quantity: int) -> int:
        return unit_price * quantity

    def describe(self) -> str:
        return "per unit"


class PerUnitAfterFree(PricingRuleBase):
    """unit_price * max(0, quantity - free_units): the first ``free_units`` cost nothing."""

    rule: Literal["per_unit_after_free"] = "per_unit_after_free"
    free_units: NonNegativeInt

    def charge(self, unit_price: int, quantity: int) -> int:
        billable_units = max(0, quantity - self.free_units)
        return unit_price * billable_units

    def describe(self) -> str:
        if self.free_units == 0:
            return "per unit"
        return f"first {self.free_units} free"


# The list of rules. A new rule type is added here and nowhere else.
PricingRule = Annotated[PerUnit | PerUnitAfterFree, Field(discriminator="rule")]

RULE_TYPES: Final[tuple[type[PricingRuleBase], ...]] = get_args(get_args(PricingRule)[0])
RULE_NAMES: Final[tuple[str, ...]] = tuple(t.model_fields["rule"].default for t in RULE_TYPES)

_RULE_ADAPTER: Final = TypeAdapter[PerUnit | PerUnitAfterFree](PricingRule)


def parse_rule(data: Mapping[str, object]) -> PricingRule:
    """Build a rule from its wire form, e.g. ``{"rule": "per_unit_after_free", "free_units": 2}``.

    Raises ``pydantic.ValidationError`` naming the rule and field at fault.
    """
    return _RULE_ADAPTER.validate_python(data)


def price_line(rule: PricingRuleBase, *, unit_price: int, quantity: int) -> int:
    """Price one proposal line, in cents. The rest of the application prices only through here.

    Arguments are keyword-only because both are plain integers and easy to swap by mistake.
    """
    _require_whole_number("unit_price", unit_price, minimum=0)
    _require_whole_number("quantity", quantity, minimum=1)

    total = rule.charge(unit_price=unit_price, quantity=quantity)

    if type(total) is not int or total < 0:
        raise PricingError(
            f"rule {type(rule).__name__} broke its contract: returned {total!r} "
            f"for unit_price={unit_price}, quantity={quantity}"
        )
    return total


def _require_whole_number(name: str, value: object, *, minimum: int) -> None:
    # `bool` is a subclass of `int`, so isinstance(True, int) is True. Checking the exact
    # type stops a quantity of True from being priced as 1.
    if type(value) is not int or value < minimum:
        raise PricingError(f"{name} must be a whole number >= {minimum}, got {value!r}")
