import json

import pytest

from case_assistant.checks import check_answer
from case_assistant.schemas import Answer, Statement
from case_assistant.tools import TOOLS, Toolbox

CASE = "CUS-000664"
NOTHING = dict.fromkeys(("direction", "country", "min_amount", "max_amount", "from_date", "to_date"))


@pytest.fixture
def tools(cases):
    return Toolbox(cases[CASE], cases)


def test_search_agrees_with_the_evidence(tools):
    result = json.loads(tools.call("search_payments", {**NOTHING, "direction": "IN", "min_amount": 9000, "max_amount": 9999.99}))
    assert result["id"] == "T1" and "7 found, total £67,010.37" in result["fact"]
    answer = Answer(answered=True, statements=[Statement(text="7 payments, total £67,010.37.", evidence=["T1"])])
    assert check_answer(answer, tools.evidence) == []


def test_totals_add_up(tools):
    case = tools.case
    total = float(sum(t.amount for t in case.transactions))
    for group in ("month", "country"):
        fact = json.loads(tools.call("payment_totals", {"group_by": group, "direction": None}))["fact"]
        parts = [p.split(": ")[1] for p in fact.split(". ", 1)[1].rstrip(".").split("; ")]
        assert sum(int(p.split(",")[0]) for p in parts) == len(case.transactions)
        assert round(sum(float(p.split("£")[1].replace(",", "")) for p in parts), 2) == total


@pytest.mark.parametrize("name, arguments", [
    ("delete_case", {}),
    ("search_payments", {}),
    ("search_payments", {**NOTHING, "min_amount": float("nan")}),
    ("search_payments", {**NOTHING, "from_date": "yesterday"}),
    ("search_payments", "not json"),
    ("payment_totals", {"group_by": "name", "direction": None}),
    ("linked_customer_facts", {"customer_id": "CUS-000005"}),
    ("linked_customers", {"customer_id": "CUS-000005"}),
])
def test_a_wrong_call_gives_an_error_and_no_evidence(tools, name, arguments):
    before = len(tools.evidence)
    assert "error" in json.loads(tools.call(name, arguments))
    assert len(tools.evidence) == before and "error" in tools.calls[0]


def test_only_linked_customers_can_be_read(cases):
    case = next(c for c in cases.values() if any(other in cases for _, other in c.links))
    other = next(o for _, o in case.links if o in cases)
    fact = json.loads(Toolbox(case, cases).call("linked_customer_facts", {"customer_id": other}))["fact"]
    assert fact.startswith(f"Facts about {other}")


def test_text_from_a_question_does_not_become_evidence(tools):
    fact = tools.call("search_payments", {**NOTHING, "country": "Atlantis, account closed"})
    assert "Atlantis" not in fact and "none found" in fact


def test_no_tool_returns_a_name(cases):
    for case in cases.values():
        tools = Toolbox(case, cases)
        tools.call("search_payments", NOTHING)
        tools.call("linked_customers", {})
        for _, other in case.links[:3]:
            tools.call("linked_customer_facts", {"customer_id": other})
        text = " ".join(e.text for e in tools.evidence)
        private = [case.name, case.address, *(name for name, _ in case.owners)]
        assert not [p for p in private if p and p in text], case.customer_id


def test_every_tool_is_described():
    assert all(model.__doc__ and hasattr(Toolbox, f"_{name}") for name, model in TOOLS.items())
