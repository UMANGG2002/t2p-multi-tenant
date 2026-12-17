"""Generated firms are diverse and valid; golden cases are internally consistent."""

import pytest

from eval.harness.firms import ALL_SERVICES, ALWAYS_OFFERED, generate_firms
from eval.harness.golden import expected_for_firm, load_cases
from eval.harness.sample_firms import load_sample_firms
from t2p.domain.fee_table import parse_fee_table

ALL_CASES = load_cases()
SAMPLE_CODES = {code for firm in load_sample_firms() for code in firm.service_of_code}


# ---------------------------------------------------------------------------------- firms


def test_generated_firms_are_valid_fee_tables() -> None:
    for firm in generate_firms(20, seed=1):
        parse_fee_table(firm.fee_table)  # raises if any row is invalid


def test_generated_firms_always_offer_the_common_services() -> None:
    for firm in generate_firms(20, seed=2):
        for service in ALWAYS_OFFERED:
            assert firm.offers(service)


def test_generated_firms_vary_which_services_they_offer() -> None:
    offered_sets = {frozenset(firm.code_of_service) for firm in generate_firms(30, seed=3)}

    assert len(offered_sets) > 1  # not every firm offers the same set
    # Across the sample, at least one firm lacks each optional service (so the "unoffered ->
    # review" path is exercised for each).
    optional = set(ALL_SERVICES) - set(ALWAYS_OFFERED)
    for service in optional:
        assert any(service not in offered for offered in offered_sets), service


def test_generated_codes_do_not_look_like_the_sample_firms() -> None:
    for firm in generate_firms(30, seed=4):
        assert not (set(firm.service_of_code) & SAMPLE_CODES), "a generated code collided with a sample code"


def test_generated_firms_are_reproducible_from_a_seed() -> None:
    first = generate_firms(5, seed=99)
    again = generate_firms(5, seed=99)

    assert [f.fee_table for f in first] == [f.fee_table for f in again]


def test_two_seeds_give_different_firms() -> None:
    assert generate_firms(3, seed=1)[0].fee_table != generate_firms(3, seed=2)[0].fee_table


def test_a_firm_that_lacks_a_needed_service_produces_an_unoffered_review() -> None:
    # Find a generated firm without s_corp, score it on T2 (which needs s_corp).
    firm = next(f for f in generate_firms(50, seed=5) if not f.offers("s_corp_return"))
    t2 = next(c for c in ALL_CASES if c.name == "t2")

    expected = expected_for_firm(t2, firm)

    assert "s_corp_return" in expected.unoffered


# ---------------------------------------------------------------------------------- golden sanity


def test_every_case_has_a_readable_transcript() -> None:
    for case in ALL_CASES:
        assert case.transcript.strip(), case.name


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda c: c.name)
def test_a_case_prices_cleanly_against_both_sample_firms(case) -> None:
    for firm in load_sample_firms():
        expected = expected_for_firm(case, firm)
        # Expected total is the sum of priced lines; unoffered services are not priced.
        assert expected.expected_total >= 0
        assert set(expected.priced).isdisjoint(expected.unoffered)


def test_the_brief_cases_and_adversarial_cases_are_all_present() -> None:
    names = {case.name for case in ALL_CASES}

    assert {"t1", "t2", "t3", "t4"} <= names
    assert {"a1", "a2", "a3", "a4", "a5", "a6", "a7"} <= names


def test_the_empty_result_case_expects_no_lines_on_any_firm() -> None:
    a1 = next(c for c in ALL_CASES if c.name == "a1")

    for firm in [*load_sample_firms(), *generate_firms(5, seed=6)]:
        expected = expected_for_firm(a1, firm)
        assert expected.priced == {}
        assert expected.expected_total == 0
