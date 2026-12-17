"""Hypothesis strategies shared across test modules.

Every rule type must have a strategy in RULE_STRATEGIES. A completeness test enforces this,
so a newly added rule cannot skip the contract tests.
"""

from hypothesis import strategies as st

from t2p.domain.pricing import PerUnit, PerUnitAfterFree, PricingRuleBase

RULE_STRATEGIES: dict[type[PricingRuleBase], st.SearchStrategy[PricingRuleBase]] = {
    PerUnit: st.just(PerUnit()),
    PerUnitAfterFree: st.builds(PerUnitAfterFree, free_units=st.integers(0, 1_000)),
}

any_rule = st.one_of(*RULE_STRATEGIES.values())

# Ranges wide enough to cover any realistic fee table, small enough to keep examples readable.
unit_prices = st.integers(min_value=0, max_value=10**10)
quantities = st.integers(min_value=1, max_value=10_000)
