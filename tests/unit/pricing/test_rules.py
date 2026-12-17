"""Pricing rules: exact cases from the brief, rejected inputs, and rule settings validation."""

from typing import Literal

import pytest
from pydantic import ValidationError

from t2p.domain.pricing import (
    RULE_NAMES,
    PerUnit,
    PerUnitAfterFree,
    PricingError,
    PricingRuleBase,
    parse_rule,
    price_line,
)

# ------------------------------------------------------------------ exact cases


@pytest.mark.parametrize(
    ("rule", "unit_price", "quantity", "expected"),
    [
        pytest.param(PerUnit(), 90_000, 1, 90_000, id="per_unit-single"),
        pytest.param(PerUnit(), 35_000, 12, 420_000, id="per_unit-monthly-bookkeeping-T2"),
        pytest.param(PerUnitAfterFree(free_units=2), 7_500, 5, 22_500, id="northbeam-k1-T2"),
        pytest.param(PerUnitAfterFree(free_units=1), 6_000, 2, 6_000, id="ridgeway-k1-T4"),
        pytest.param(PerUnitAfterFree(free_units=2), 7_500, 2, 0, id="quantity-equals-free"),
        pytest.param(PerUnitAfterFree(free_units=2), 7_500, 1, 0, id="quantity-below-free"),
        pytest.param(PerUnitAfterFree(free_units=0), 7_500, 5, 37_500, id="zero-free-is-per-unit"),
        pytest.param(PerUnitAfterFree(free_units=100), 7_500, 3, 0, id="free-far-above-quantity"),
        pytest.param(PerUnit(), 0, 4, 0, id="free-service-per-unit"),
        pytest.param(PerUnitAfterFree(free_units=1), 0, 4, 0, id="free-service-after-free"),
    ],
)
def test_price_line_matches_expected_cents(
    rule: PricingRuleBase, unit_price: int, quantity: int, expected: int
) -> None:
    assert price_line(rule, unit_price=unit_price, quantity=quantity) == expected


# ------------------------------------------------------------------ rejected inputs


@pytest.mark.parametrize("quantity", [0, -1, 1.5, "3", True, None])
def test_price_line_rejects_bad_quantity(quantity: object) -> None:
    with pytest.raises(PricingError, match="quantity must be a whole number >= 1"):
        price_line(PerUnit(), unit_price=100, quantity=quantity)  # type: ignore[arg-type]


@pytest.mark.parametrize("unit_price", [-1, 1.5, "100", True, None])
def test_price_line_rejects_bad_unit_price(unit_price: object) -> None:
    with pytest.raises(PricingError, match="unit_price must be a whole number >= 0"):
        price_line(PerUnit(), unit_price=unit_price, quantity=1)  # type: ignore[arg-type]


# ------------------------------------------------------------------ rule settings


def test_rule_names_are_the_closed_set_from_the_brief() -> None:
    assert RULE_NAMES == ("per_unit", "per_unit_after_free")


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"rule": "per_unit"}, PerUnit()),
        ({"rule": "per_unit_after_free", "free_units": 2}, PerUnitAfterFree(free_units=2)),
        ({"rule": "per_unit_after_free", "free_units": 0}, PerUnitAfterFree(free_units=0)),
    ],
)
def test_parse_rule_accepts_valid_settings(data: dict[str, object], expected: object) -> None:
    assert parse_rule(data) == expected


@pytest.mark.parametrize(
    ("data", "error_type"),
    [
        pytest.param({"rule": "per_unit_after_free"}, "missing", id="free_units-missing"),
        pytest.param(
            {"rule": "per_unit_after_free", "free_units": -1},
            "greater_than_equal",
            id="free_units-negative",
        ),
        pytest.param(
            {"rule": "per_unit_after_free", "free_units": "2"}, "int_type", id="free_units-string"
        ),
        pytest.param(
            {"rule": "per_unit_after_free", "free_units": 1.0}, "int_type", id="free_units-float"
        ),
        pytest.param(
            {"rule": "per_unit_after_free", "free_units": True}, "int_type", id="free_units-bool"
        ),
        pytest.param(
            {"rule": "per_unit", "free_units": 1}, "extra_forbidden", id="free_units-on-per_unit"
        ),
        pytest.param({"rule": "flat"}, "union_tag_invalid", id="unknown-rule"),
        pytest.param({"rule": 5}, "union_tag_invalid", id="rule-not-a-string"),
        pytest.param({}, "union_tag_not_found", id="rule-missing"),
    ],
)
def test_parse_rule_rejects_invalid_settings(data: dict[str, object], error_type: str) -> None:
    with pytest.raises(ValidationError) as caught:
        parse_rule(data)

    assert [error["type"] for error in caught.value.errors()] == [error_type]


def test_unknown_rule_error_lists_the_allowed_names() -> None:
    with pytest.raises(ValidationError, match="'per_unit', 'per_unit_after_free'"):
        parse_rule({"rule": "flat"})


# ------------------------------------------------------------------ labels


@pytest.mark.parametrize(
    ("rule", "label"),
    [
        (PerUnit(), "per unit"),
        (PerUnitAfterFree(free_units=0), "per unit"),
        (PerUnitAfterFree(free_units=1), "first 1 free"),
        (PerUnitAfterFree(free_units=2), "first 2 free"),
    ],
)
def test_describe_gives_a_short_label(rule: PricingRuleBase, label: str) -> None:
    assert rule.describe() == label


# ------------------------------------------------------------------ contract enforcement


class _ReturnsNegative(PricingRuleBase):
    rule: Literal["test_negative"] = "test_negative"

    def charge(self, unit_price: int, quantity: int) -> int:
        return -1

    def describe(self) -> str:
        return "broken"


class _ReturnsFloat(PricingRuleBase):
    rule: Literal["test_float"] = "test_float"

    def charge(self, unit_price: int, quantity: int) -> int:
        return unit_price * quantity * 0.5  # type: ignore[return-value]

    def describe(self) -> str:
        return "broken"


class _ReturnsBool(PricingRuleBase):
    rule: Literal["test_bool"] = "test_bool"

    def charge(self, unit_price: int, quantity: int) -> int:
        return True

    def describe(self) -> str:
        return "broken"


@pytest.mark.parametrize("broken_rule", [_ReturnsNegative(), _ReturnsFloat(), _ReturnsBool()])
def test_price_line_refuses_a_rule_that_breaks_its_contract(broken_rule: PricingRuleBase) -> None:
    with pytest.raises(PricingError, match="broke its contract"):
        price_line(broken_rule, unit_price=100, quantity=3)


def test_base_rule_cannot_be_used_directly() -> None:
    with pytest.raises(TypeError):
        PricingRuleBase()  # type: ignore[abstract]
