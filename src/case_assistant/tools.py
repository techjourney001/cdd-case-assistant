"""Read-only searches of one case, shared by the investigation agent and the MCP server.

Each result becomes a numbered piece of evidence (T1, T2 …), so an answer that uses it is checked like any other sentence.
Results never contain a name or an address. Passages of the law are numbered R1, R2 … and are not about the customer.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from case_assistant.data import Case, Transaction
from case_assistant.evidence import Evidence, build_evidence, payment
from case_assistant.knowledge import Passage, load_knowledge
from case_assistant.telemetry import span

MOST_LISTED = 25


class SearchPayments(BaseModel):
    """Find payments of this customer by direction, country, amount and date. Gives the number, the total and the payments."""
    model_config = ConfigDict(extra="forbid")
    direction: Literal["IN", "OUT"] | None = Field(description="IN is received, OUT is sent, null is both")
    country: str | None = Field(description="Country of the other party, or null for all")
    min_amount: float | None = Field(allow_inf_nan=False, description="Lowest amount in pounds, or null")
    max_amount: float | None = Field(allow_inf_nan=False, description="Highest amount in pounds, or null")
    from_date: date | None = Field(description="First day, or null")
    to_date: date | None = Field(description="Last day, or null")


class PaymentTotals(BaseModel):
    """Number and total of this customer's payments for each month or each country."""
    model_config = ConfigDict(extra="forbid")
    group_by: Literal["month", "country"]
    direction: Literal["IN", "OUT"] | None = Field(description="IN is received, OUT is sent, null is both")


class LinkedCustomers(BaseModel):
    """List the customers linked to this customer, by a shared address or by an owner with the same name."""
    model_config = ConfigDict(extra="forbid")


class LinkedCustomerFacts(BaseModel):
    """Read the facts of a customer that LinkedCustomers has listed. Other customers are refused."""
    model_config = ConfigDict(extra="forbid")
    customer_id: str


class SearchRegulations(BaseModel):
    """Search the text of the UK Money Laundering Regulations 2017, for questions about what a bank must do. Not for facts
    about the customer. Gives the paragraphs that fit best, which may not contain the answer."""
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=3, max_length=300, description="What to look for, in the words of the law if you know them")


TOOLS: dict[str, type[BaseModel]] = {"search_payments": SearchPayments, "payment_totals": PaymentTotals,
                                     "linked_customers": LinkedCustomers, "linked_customer_facts": LinkedCustomerFacts,
                                     "search_regulations": SearchRegulations}


class Refused(ValueError):
    """A call that the tools do not allow. The model sees the reason. Any other error is a bug and stops the question."""


class Toolbox:
    """The tools for one case. `evidence` grows with each successful call, `calls` records all of them."""

    def __init__(self, case: Case, cases: dict[str, Case]):
        self.case, self.cases = case, cases
        self.evidence = build_evidence(case)
        self.calls: list[dict] = []
        self.withheld = False                            # True if the checks rejected the answer

    def call(self, name: str, arguments: dict | str) -> str:
        with span(f"tool {name if name in TOOLS else 'unknown'}") as current:
            result = self._call(name, arguments)
            current.set_attribute("tool.refused", "error" in result)
        return json.dumps(result, ensure_ascii=False)

    def _call(self, name: str, arguments: dict | str) -> dict:
        try:
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            if name not in TOOLS:
                raise Refused("unknown tool")
            checked = TOOLS[name].model_validate(arguments)
            if name == "search_regulations":
                found = self._search_regulations(checked)
                self.calls.append({"tool": name, "arguments": arguments, "found": {e.id: law_name(e) for e in found}})
                return {"passages": [{"id": e.id, "fact": e.text} for e in found]}
            source, text, records = getattr(self, f"_{name}")(checked)
        except ValidationError as error:
            result = {"error": "; ".join(f"{e['loc'][0] if e['loc'] else 'input'}: {e['msg']}" for e in error.errors())}
        except (Refused, json.JSONDecodeError) as error:
            result = {"error": str(error)}
        else:
            found = Evidence(f"T{sum('id' in c for c in self.calls) + 1}", name, source, text, tuple(records))
            self.evidence.append(found)
            result = {"id": found.id, "fact": text}
        self.calls.append({"tool": name, "arguments": arguments, **{k: v for k, v in result.items() if k != "fact"}})
        return result

    def _search_regulations(self, a: SearchRegulations) -> list[Evidence]:
        return [self._law(p) for p in load_knowledge().search(a.query)]

    def _law(self, passage: Passage) -> Evidence:
        """A passage that was found before keeps its number."""
        text = law_text(passage)
        known = [e for e in self.evidence if e.kind == "regulation"]
        for e in known:
            if e.text == text:
                return e
        found = Evidence(f"R{len(known) + 1}", "regulation", passage.url, text)
        self.evidence.append(found)
        return found

    def _search_payments(self, a: SearchPayments) -> tuple[str, str, list[str]]:
        found = [t for t in self.case.transactions
                 if a.direction in (None, t.direction) and (a.country is None or a.country.casefold() == t.country.casefold())
                 and (a.min_amount is None or t.amount >= Decimal(str(a.min_amount)))
                 and (a.max_amount is None or t.amount <= Decimal(str(a.max_amount)))
                 and (a.from_date is None or t.day >= a.from_date) and (a.to_date is None or t.day <= a.to_date)]
        filters = [{"IN": "received", "OUT": "sent", None: "received or sent"}[a.direction]]
        if a.country is not None:
            known = {t.country.casefold(): t.country for t in self.case.transactions}
            # An unknown country is not repeated: text from a model or a person must not become evidence
            filters.append(f"with {known.get(a.country.casefold(), 'a country that this customer has no payment with')}")
        filters += [f"{word} {value}" for word, value in (
            ("of at least", a.min_amount is not None and f"£{a.min_amount:,.2f}"),
            ("of at most", a.max_amount is not None and f"£{a.max_amount:,.2f}"),
            ("from", a.from_date), ("to", a.to_date)) if value]
        return "silver_transactions", f"Payments {', '.join(filters)}: {summary(found)}", [t.id for t in found]

    def _payment_totals(self, a: PaymentTotals) -> tuple[str, str, list[str]]:
        groups = defaultdict(list)
        for t in self.case.transactions:
            if a.direction in (None, t.direction):
                groups[f"{t.day:%Y-%m}-01" if a.group_by == "month" else t.country].append(t)
        order = sorted(groups, key=lambda g: g if a.group_by == "month" else -sum(t.amount for t in groups[g]))
        kind = {"IN": "received", "OUT": "sent", None: "received or sent"}[a.direction]
        lines = "; ".join(f"{label(g, a.group_by)}: {len(groups[g])}, total £{sum(t.amount for t in groups[g]):,.2f}"
                          for g in order)
        return "silver_transactions", f"Payments {kind} by {a.group_by}. {lines or 'None'}.", []

    def _linked_customers(self, _: LinkedCustomers) -> tuple[str, str, list[str]]:
        names = {"shared_address": "same address", "owner_is_customer": "owner has the same name, which is not proof of identity"}
        rows = []
        for kind, other in self.case.links[:MOST_LISTED]:
            tier = f"priority {self.cases[other].tier.split(' - ')[1]}" if other in self.cases else "not in the review queue"
            rows.append(f"{other} ({names[kind]}; {tier})")
        more = f" Only {MOST_LISTED} are listed." if len(self.case.links) > MOST_LISTED else ""
        return "gold_entity_links", f"{len(self.case.links)} linked customers. {'; '.join(rows) or 'None'}.{more}", []

    def _linked_customer_facts(self, a: LinkedCustomerFacts) -> tuple[str, str, list[str]]:
        if a.customer_id not in {other for _, other in self.case.links}:
            raise Refused("this customer is not linked to the case")
        if a.customer_id not in self.cases:
            raise Refused("this customer is not in the review queue, so there is no case file")
        facts = " ".join(e.text.split(" Payments: ")[0] for e in build_evidence(self.cases[a.customer_id]))
        return "gold_customer_review_priority", f"Facts about {a.customer_id}, not about the customer of this case: {facts}", []


def law_text(passage: Passage) -> str:
    return f"Regulation {passage.paragraph}, {passage.heading}: {passage.text}"


def law_name(evidence: Evidence) -> str:
    return evidence.text.split(",")[0]


def label(group: str, group_by: str) -> str:
    return f"{date.fromisoformat(group):%B %Y}" if group_by == "month" else group


def summary(found: list[Transaction]) -> str:
    if not found:
        return "none found."
    listed = "; ".join(payment(t) + f", {t.country}" for t in found[:MOST_LISTED])
    more = f" Only the first {MOST_LISTED} are listed." if len(found) > MOST_LISTED else ""
    return f"{len(found)} found, total £{sum(t.amount for t in found):,.2f}. Payments: {listed}.{more}"
