"""Properties checked over thousands of generated inputs.

Two groups:
- the contract every rule must keep, run against every rule in RULE_TYPES;
- properties specific to the two rules in the brief.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from t2p.domain.pricing import (
    RULE_TYPES,
    PerUnit,
    PerUnitAfterFree,
    PricingRuleBase,
    parse_rule,
    price_line,
)
from tests.strategies import RULE_STRATEGIES, any_rule, quantities, unit_prices

# ------------------------------------------------------------------ every rule


def test_every_rule_type_has_a_test_strategy() -> None:
    """A new rule must be added to RULE_STRATEGIES, so the contract below covers it."""
    assert set(RULE_STRATEGIES) == set(RULE_TYPES)


@given(rule=any_rule, unit_price=unit_prices, quantity=quantities)
def test_contract_total_is_a_non_negative_int(
    rule: PricingRuleBase, unit_price: int, quantity: int
) -> None:
    total = price_line(rule, unit_price=unit_price, quantity=quantity)

    assert type(total) is int
    assert total >= 0


@given(rule=any_rule, unit_price=unit_prices, quantity=quantities)
def test_contract_same_inputs_give_the_same_total(
    rule: PricingRuleBase, unit_price: int, quantity: int
) -> None:
    first = price_line(rule, unit_price=unit_price, quantity=quantity)
    second = price_line(rule, unit_price=unit_price, quantity=quantity)

    assert first == second


@given(rule=any_rule)
def test_contract_rules_are_immutable(rule: PricingRuleBase) -> None:
    with pytest.raises(ValidationError):
        rule.rule = "per_unit"  # type: ignore[misc]


@given(rule=any_rule)
def test_contract_rules_survive_a_round_trip_through_their_wire_form(
    rule: PricingRuleBase,
) -> None:
    """Proposals store a rule as JSON and rebuild it later, so this must be lossless."""
    assert parse_rule(rule.model_dump()) == rule


# ------------------------------------------------------------------ the brief's two rules


@given(unit_price=unit_prices, quantity=quantities, free_units=st.integers(0, 1_000))
def test_after_free_equals_per_unit_on_the_billable_units(
    unit_price: int, quantity: int, free_units: int
) -> None:
    after_free = price_line(
        PerUnitAfterFree(free_units=free_units), unit_price=unit_price, quantity=quantity
    )

    billable_units = quantity - free_units
    if billable_units >= 1:
        assert after_free == price_line(PerUnit(), unit_price=unit_price, quantity=billable_units)
    else:
        assert after_free == 0


@given(unit_price=unit_prices, quantity=quantities, free_units=st.integers(0, 1_000))
def test_after_free_never_costs_more_than_per_unit(
    unit_price: int, quantity: int, free_units: int
) -> None:
    after_free = price_line(
        PerUnitAfterFree(free_units=free_units), unit_price=unit_price, quantity=quantity
    )

    assert after_free <= price_line(PerUnit(), unit_price=unit_price, quantity=quantity)


@given(unit_price=unit_prices, quantity=quantities)
def test_zero_free_units_behaves_exactly_like_per_unit(unit_price: int, quantity: int) -> None:
    assert price_line(
        PerUnitAfterFree(free_units=0), unit_price=unit_price, quantity=quantity
    ) == price_line(PerUnit(), unit_price=unit_price, quantity=quantity)


@pytest.mark.parametrize("rule_type", [PerUnit, PerUnitAfterFree])
@given(data=st.data(), unit_price=unit_prices, quantity=quantities)
def test_total_never_drops_when_quantity_rises(
    rule_type: type[PricingRuleBase], data: st.DataObject, unit_price: int, quantity: int
) -> None:
    rule = data.draw(RULE_STRATEGIES[rule_type])

    smaller = price_line(rule, unit_price=unit_price, quantity=quantity)
    larger = price_line(rule, unit_price=unit_price, quantity=quantity + 1)

    assert larger >= smaller


@pytest.mark.parametrize("rule_type", [PerUnit, PerUnitAfterFree])
@given(data=st.data(), unit_price=unit_prices, quantity=quantities)
def test_doubling_the_price_doubles_the_total(
    rule_type: type[PricingRuleBase], data: st.DataObject, unit_price: int, quantity: int
) -> None:
    rule = data.draw(RULE_STRATEGIES[rule_type])

    single = price_line(rule, unit_price=unit_price, quantity=quantity)
    double = price_line(rule, unit_price=unit_price * 2, quantity=quantity)

    assert double == 2 * single
