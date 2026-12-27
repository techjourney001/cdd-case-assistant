from datetime import date
from decimal import Decimal

import pytest

from case_assistant.data import Transaction
from case_assistant.evidence import add_months, build_evidence, large, structuring
from case_assistant.prompts import report_prompt
from case_assistant.schemas import Action


def pay(day, amount, direction="IN", n=0):
    return Transaction(f"TXN-{day}-{n}", date(2024, 3, day), Decimal(amount), direction, "United Kingdom")


def test_every_case_agrees_with_the_gold_table(cases):
    """build_evidence raises an error if the transactions do not explain the flags of the lakehouse."""
    assert len(cases) == 564
    for case in cases.values():
        kinds = {e.kind for e in build_evidence(case)}
        assert ("structuring" in kinds) == case.flag_structuring
        assert ("overdue" in kinds) == case.review_overdue


def test_a_flag_without_transactions_is_an_error(cases):
    from dataclasses import replace
    case = next(c for c in cases.values() if c.flag_structuring)
    with pytest.raises(ValueError, match="the gold table says"):
        build_evidence(replace(case, transactions=[]))


@pytest.mark.parametrize("payments, expected", [
    ([pay(d, 9000) for d in (1, 2, 3, 7)], 4),                 # day 1 to day 7 is seven days
    ([pay(d, 9000) for d in (1, 2, 3, 8)], 0),                 # day 8 is outside the window
    ([pay(d, 9000) for d in (1, 2, 3)], 0),
    ([pay(d, "9999.99") for d in (1, 2, 3, 4)], 4),
    ([pay(d, 10000) for d in (1, 2, 3, 4)], 0),
    ([pay(d, "8999.99") for d in (1, 2, 3, 4)], 0),
    ([pay(d, 9500, "OUT") for d in (1, 2, 3, 4)], 0),
])
def test_structuring_boundaries(payments, expected):
    assert len(structuring(payments)) == expected


def test_large_needs_both_conditions():
    small = [pay(1, 100, n=n) for n in range(20)]
    assert len(large([*small, pay(2, "10000.01")])) == 1
    assert large([*small, pay(2, 10000)]) == []
    assert large([pay(1, 9000), pay(2, 12000)]) == []


def test_add_months_at_the_end_of_a_month():
    assert add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)
    assert add_months(date(2023, 12, 31), 24) == date(2025, 12, 31)


def test_personal_details_never_reach_the_prompt(cases):
    for case in cases.values():
        prompt = report_prompt(build_evidence(case), Action.ESCALATE)
        private = [case.name, case.address, *(owner for owner, _ in case.owners)]
        assert not [p for p in private if p and p in prompt], case.customer_id
