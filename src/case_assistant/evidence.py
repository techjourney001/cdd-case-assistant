"""Turns a case into a numbered list of facts. The language model sees these facts and nothing else.

No name, address or date of birth is included. The facts are calculated here from the transactions, and compared with
the flags in the gold table: a case whose flags cannot be explained is an error, not a guess.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from case_assistant.config import AS_OF
from case_assistant.data import Case, Transaction

REVIEW_MONTHS = {"High": 12, "Medium": 24, "Low": 36}
HIGH_RISK_COUNTRIES = {"Country A", "Country B", "Country C"}     # placeholders in the simulated data
GAP_NAMES = {"name": "full name", "address": "address", "postcode": "postcode", "date_of_birth": "date of birth",
             "company_reg_no": "company registration number", "beneficial_owner": "beneficial owner"}


@dataclass(frozen=True)
class Evidence:
    id: str
    kind: str
    source: str            # table in the lakehouse
    text: str
    records: tuple[str, ...] = ()      # the transactions behind the fact


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    for last in (day.day, 30, 29, 28):
        try:
            return date(year, month, min(day.day, last))
        except ValueError:
            continue
    raise ValueError(day)


def structuring(transactions: list[Transaction]) -> list[Transaction]:
    """Incoming payments of £9,000 to £9,999.99 that belong to a group of four or more within seven days."""
    band = [t for t in transactions if t.direction == "IN" and 9000 <= t.amount < 10000]
    found = {}
    for last in band:
        window = [t for t in band if last.day - timedelta(days=6) <= t.day <= last.day]
        if len(window) >= 4:
            found.update({t.id: t for t in window})
    return sorted(found.values(), key=lambda t: (t.day, t.id))


def large(transactions: list[Transaction]) -> list[Transaction]:
    if not transactions:
        return []
    average = sum(t.amount for t in transactions) / len(transactions)
    return [t for t in transactions if t.amount > 10000 and t.amount > 5 * average]


def payment(t: Transaction) -> str:
    return f"{t.id}: £{t.amount:,.2f} {'received' if t.direction == 'IN' else 'sent'} on {t.day}"


def build_evidence(case: Case) -> list[Evidence]:
    facts: list[tuple] = []

    def add(kind: str, source: str, text: str, records: list[Transaction] | None = None) -> None:
        facts.append((kind, source, text, tuple(t.id for t in records or [])))

    add("profile", "silver_customers", f"The customer is a{'n individual' if case.customer_type == 'Individual' else ' company'} "
        f"with a {case.risk_rating} risk rating.")
    months = REVIEW_MONTHS[case.risk_rating]
    if case.last_review is None:
        add("overdue", "gold_population", "There is no record of a completed review, so the review counts as overdue.")
    else:
        due = add_months(case.last_review, months)
        state = f"It is overdue at {AS_OF}." if case.review_overdue else f"It is not overdue at {AS_OF}."
        add("overdue" if case.review_overdue else "review", "gold_population",
            f"The last review was on {case.last_review}. A {case.risk_rating} risk customer is reviewed every {months} "
            f"months, so the next review was due on {due}. {state}")
    for gap in case.gaps:
        add("gap", "gold_mdr_gaps", f"Required information is missing: {GAP_NAMES[gap]}.")

    group = structuring(case.transactions)
    if group:
        add("structuring", "silver_transactions",
            f"{len(group)} incoming payments of between £9,000 and £9,999.99 were received from {group[0].day} to "
            f"{group[-1].day}, total £{sum(t.amount for t in group):,.2f}. At least 4 of them fall within 7 days. "
            f"Payments: {'; '.join(payment(t) for t in group)}.", group)
    by_country = defaultdict(list)
    for t in case.transactions:
        if t.country in HIGH_RISK_COUNTRIES:
            by_country[t.country].append(t)
    for country, items in sorted(by_country.items()):
        add("high_risk_country", "silver_transactions",
            f"{len(items)} payment{'s' if len(items) > 1 else ''} with {country}, which is on the high-risk list, total "
            f"£{sum(t.amount for t in items):,.2f}. Payments: {'; '.join(payment(t) for t in items)}.", items)
    big = large(case.transactions)
    if big:
        average = sum(t.amount for t in case.transactions) / len(case.transactions)
        for t in big:
            add("large", "silver_transactions", f"An unusually large payment: {payment(t)}. The customer's average payment "
                f"is £{average:,.2f}.", [t])
    if case.transactions:
        ins = [t.amount for t in case.transactions if t.direction == "IN"]
        outs = [t.amount for t in case.transactions if t.direction == "OUT"]
        add("activity", "silver_transactions",
            f"{len(case.transactions)} payments from {case.transactions[0].day} to {case.transactions[-1].day}: "
            f"{len(ins)} received, total £{sum(ins):,.2f}, and {len(outs)} sent, total £{sum(outs):,.2f}.")
    if case.owners:
        add("owners", "silver_beneficial_owners", f"{len(case.owners)} beneficial owner{'s' if len(case.owners) > 1 else ''} "
            f"recorded, with ownership of {', '.join(f'{pct}%' for _, pct in case.owners)}.")
    counts = Counter(kind for kind, _ in case.links)
    if counts["shared_address"]:
        others = ", ".join(sorted(other for kind, other in case.links if kind == "shared_address"))
        add("link", "gold_entity_links", f"The address is shared with another customer: {others}.")
    if counts["owner_is_customer"]:
        n = counts["owner_is_customer"]
        add("name_match", "gold_entity_links", f"A beneficial owner has the same name as {n} individual customer"
            f"{'s' if n > 1 else ''}. This is a name match only: it does not show that they are the same person.")

    actual = (bool(group), sum(map(len, by_country.values())), len(big))
    expected = (case.flag_structuring, case.high_risk_country_txns, case.large_txns)
    if actual != expected:
        raise ValueError(f"{case.customer_id}: the transactions give {actual}, but the gold table says {expected}")
    return [Evidence(f"E{n}", *fact) for n, fact in enumerate(facts, start=1)]
