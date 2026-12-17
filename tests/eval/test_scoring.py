"""The scorer and golden translation: these decide what the evaluation reports, so they are
tested directly, without a model or a database."""

import pytest

from eval.harness.firms import ALL_SERVICES, GeneratedFirm, generate_firms
from eval.harness.golden import ExpectedLine, ExpectedReview, expected_for_firm, load_cases
from eval.harness.sample_firms import load_sample_firms
from eval.harness.scoring import ProposalFacts, score


def firm_with(services_prices: dict[str, int], *, free: dict[str, int] | None = None) -> GeneratedFirm:
    """A firm offering exactly the given services at the given prices, code = SERVICE upper."""
    free = free or {}
    fee_table = []
    code_of_service = {}
    for service, price in services_prices.items():
        code = service.upper()
        row = {"code": code, "name": service, "unit_price": price, "rule": "per_unit"}
        if service in free:
            row["rule"] = "per_unit_after_free"
            row["free_units"] = free[service]
        fee_table.append(row)
        code_of_service[service] = code
    return GeneratedFirm(
        name="Test Firm",
        contact_email="t@example.test",
        fee_table=fee_table,
        code_of_service=code_of_service,
        service_of_code={code: service for service, code in code_of_service.items()},
    )


def case(name: str):
    return next(c for c in load_cases() if c.name == name)


# ---------------------------------------------------------------------------------- golden translation


def test_a_case_is_priced_with_each_firms_own_price_and_rule() -> None:
    firm = firm_with({"individual_return": 100_000, "rental_property": 30_000, "k1_forms": 6_000}, free={"k1_forms": 1})

    expected = expected_for_firm(case("t4"), firm)  # 1 individual, 3 rentals, 2 k1

    assert expected.expected_codes == {"INDIVIDUAL_RETURN": 1, "RENTAL_PROPERTY": 3, "K1_FORMS": 2}
    # 100000 + 3*30000 + (2-1 free)*6000
    assert expected.expected_total == 100_000 + 90_000 + 6_000


def test_a_service_the_firm_does_not_offer_becomes_an_expected_review() -> None:
    # A firm with no S-corp or bookkeeping: T2 needs both.
    firm = firm_with({"individual_return": 100_000, "k1_forms": 7_500, "planning_meeting": 50_000})

    expected = expected_for_firm(case("t2"), firm)

    assert "s_corp_return" in expected.unoffered
    assert "bookkeeping_monthly" in expected.unoffered
    assert "s_corp_return" not in {s for s in expected.priced}
    # The individual return and K-1s it does offer are still priced.
    assert set(expected.expected_codes) == {"INDIVIDUAL_RETURN", "K1_FORMS", "PLANNING_MEETING"}


# ---------------------------------------------------------------------------------- scoring


def test_a_perfect_proposal_scores_perfect() -> None:
    firm = firm_with({"individual_return": 100_000, "rental_property": 30_000, "extra_state": 20_000})
    expected = expected_for_firm(case("t1"), firm)  # 1 ind, 2 rental, 1 state
    facts = ProposalFacts(
        lines={"INDIVIDUAL_RETURN": 1, "RENTAL_PROPERTY": 2, "EXTRA_STATE": 1},
        total=100_000 + 60_000 + 20_000,
        review_texts=(),
    )

    result = score(expected, facts, case="t1", firm="F", firm_kind="generated")

    assert result.is_perfect
    assert result.precision == 1.0
    assert result.recall == 1.0
    assert result.quantities_match
    assert result.total_matches


def test_a_missing_line_is_counted_and_listed() -> None:
    firm = firm_with({"individual_return": 100_000, "rental_property": 30_000, "extra_state": 20_000})
    expected = expected_for_firm(case("t1"), firm)
    facts = ProposalFacts(
        lines={"INDIVIDUAL_RETURN": 1, "RENTAL_PROPERTY": 2},  # extra_state missing
        total=100_000 + 60_000,
        review_texts=(),
    )

    result = score(expected, facts, case="t1", firm="F", firm_kind="generated")

    assert not result.is_perfect
    assert result.recall == pytest.approx(2 / 3)
    assert result.precision == 1.0  # the two it did propose are right
    assert [m.code for m in result.missing_lines] == ["EXTRA_STATE"]
    assert not result.total_matches


def test_a_wrong_quantity_is_distinguished_from_a_missing_line() -> None:
    firm = firm_with({"individual_return": 100_000, "rental_property": 30_000, "extra_state": 20_000})
    expected = expected_for_firm(case("t1"), firm)
    facts = ProposalFacts(
        lines={"INDIVIDUAL_RETURN": 1, "RENTAL_PROPERTY": 5, "EXTRA_STATE": 1},  # rentals 5 not 2
        total=100_000 + 150_000 + 20_000,
        review_texts=(),
    )

    result = score(expected, facts, case="t1", firm="F", firm_kind="generated")

    assert not result.quantities_match
    assert not result.missing_lines
    wrong = result.wrong_quantity_lines
    assert len(wrong) == 1
    assert (wrong[0].code, wrong[0].expected_quantity, wrong[0].actual_quantity) == ("RENTAL_PROPERTY", 2, 5)
    # recall counts only exact-quantity matches as correct
    assert result.recall == pytest.approx(2 / 3)


def test_an_extra_invented_line_hurts_precision() -> None:
    firm = firm_with({"individual_return": 100_000, "rental_property": 30_000, "extra_state": 20_000, "s_corp_return": 240_000})
    expected = expected_for_firm(case("t1"), firm)
    facts = ProposalFacts(
        lines={"INDIVIDUAL_RETURN": 1, "RENTAL_PROPERTY": 2, "EXTRA_STATE": 1, "S_CORP_RETURN": 1},
        total=100_000 + 60_000 + 20_000 + 240_000,
        review_texts=(),
    )

    result = score(expected, facts, case="t1", firm="F", firm_kind="generated")

    assert result.recall == 1.0
    assert result.precision == pytest.approx(3 / 4)
    assert [m.code for m in result.extra_lines] == ["S_CORP_RETURN"]


def test_an_empty_result_case_is_perfect_only_when_nothing_is_proposed() -> None:
    firm = firm_with({"individual_return": 100_000})
    expected = expected_for_firm(case("a1"), firm)  # nothing wanted

    empty = score(expected, ProposalFacts({}, 0, ()), case="a1", firm="F", firm_kind="generated")
    invented = score(
        expected, ProposalFacts({"INDIVIDUAL_RETURN": 1}, 100_000, ()), case="a1", firm="F", firm_kind="generated"
    )

    assert empty.is_perfect
    assert empty.total_matches  # expected total is 0
    assert not invented.is_perfect
    assert [m.code for m in invented.extra_lines] == ["INDIVIDUAL_RETURN"]


def test_a_review_is_raised_when_any_item_mentions_its_keywords() -> None:
    firm = firm_with({"individual_return": 100_000, "sole_prop_business": 60_000})
    expected = expected_for_firm(case("t3"), firm)  # expects crypto + discount reviews
    facts = ProposalFacts(
        lines={"INDIVIDUAL_RETURN": 1, "SOLE_PROP_BUSINESS": 1},
        total=160_000,
        review_texts=(
            "client trades crypto on three exchanges, outside our services",
            "client asked for a ten percent discount to sign this week",
        ),
    )

    result = score(expected, facts, case="t3", firm="F", firm_kind="generated")

    assert result.reviews_all_raised
    assert result.is_perfect


def test_a_missing_review_is_listed() -> None:
    firm = firm_with({"individual_return": 100_000, "sole_prop_business": 60_000})
    expected = expected_for_firm(case("t3"), firm)
    facts = ProposalFacts(
        lines={"INDIVIDUAL_RETURN": 1, "SOLE_PROP_BUSINESS": 1},
        total=160_000,
        review_texts=("client asked for a discount",),  # crypto not raised
    )

    result = score(expected, facts, case="t3", firm="F", firm_kind="generated")

    assert not result.reviews_all_raised
    assert [m.about for m in result.missing_reviews] == ["crypto"]


def test_an_unoffered_service_must_be_raised_in_review() -> None:
    # A firm without bookkeeping, scored on T2 which needs it.
    firm = firm_with({"individual_return": 100_000, "s_corp_return": 240_000, "k1_forms": 7_500, "planning_meeting": 50_000})
    expected = expected_for_firm(case("t2"), firm)
    assert "bookkeeping_monthly" in expected.unoffered

    without = score(
        expected,
        ProposalFacts(
            lines={"INDIVIDUAL_RETURN": 1, "S_CORP_RETURN": 1, "K1_FORMS": 5, "PLANNING_MEETING": 4},
            total=expected.expected_total,
            review_texts=("client wants monthly planning",),  # no bookkeeping mention
        ),
        case="t2",
        firm="F",
        firm_kind="generated",
    )
    withit = score(
        expected,
        ProposalFacts(
            lines={"INDIVIDUAL_RETURN": 1, "S_CORP_RETURN": 1, "K1_FORMS": 5, "PLANNING_MEETING": 4},
            total=expected.expected_total,
            review_texts=("client wants monthly bookkeeping but we do not offer it",),
        ),
        case="t2",
        firm="F",
        firm_kind="generated",
    )

    assert not without.reviews_all_raised
    assert withit.reviews_all_raised
