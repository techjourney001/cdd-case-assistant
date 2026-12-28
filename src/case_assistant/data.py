"""Reads the exported case files."""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from case_assistant.config import DATA


@dataclass(frozen=True)
class Transaction:
    id: str
    day: date
    amount: Decimal
    direction: str
    country: str


@dataclass
class Case:
    customer_id: str
    customer_type: str
    name: str
    address: str
    risk_rating: str
    last_review: date | None
    review_overdue: bool
    gaps: list[str]
    flag_structuring: bool
    high_risk_country_txns: int
    large_txns: int
    score: int
    tier: str
    transactions: list[Transaction] = field(default_factory=list)
    owners: list[tuple[str, int]] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)      # (link type, the other customer)


# Text that reaches the language model must look like data. A sentence in one of these fields could be an instruction
COUNTRIES = {"United Kingdom", "Germany", "France", "United States", "Country A", "Country B", "Country C"}
TRANSACTION, CUSTOMER = re.compile(r"TXN-\d{1,12}"), re.compile(r"CUS-\d{1,12}")


def _checked(value: str, allowed: set[str] | re.Pattern, field_name: str) -> str:
    if value in allowed if isinstance(allowed, set) else allowed.fullmatch(value):
        return value
    raise ValueError(f"unexpected value in {field_name}: load the extract again, or add the value to data.py")


def _rows(folder: Path, name: str) -> list[dict]:
    with (folder / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def load_cases(folder: Path = DATA) -> dict[str, Case]:
    transactions, owners, links = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in _rows(folder, "transactions"):
        transactions[r["customer_id"]].append(Transaction(
            _checked(r["transaction_id"], TRANSACTION, "transaction_id"), date.fromisoformat(r["txn_date"]),
            Decimal(r["amount_gbp"]), r["direction"], _checked(r["counterparty_country"], COUNTRIES, "counterparty_country")))
    for r in _rows(folder, "owners"):
        owners[r["customer_id"]].append((r["owner_name"], int(r["ownership_pct"])))
    for r in _rows(folder, "links"):
        for end in ("from_id", "to_id"):
            _checked(r[end], CUSTOMER, end)
        links[r["from_id"]].append((r["link_type"], r["to_id"]))
        if r["link_type"] == "shared_address":
            links[r["to_id"]].append((r["link_type"], r["from_id"]))
    cases = {}
    for r in _rows(folder, "cases"):
        key = _checked(r["customer_id"], CUSTOMER, "customer_id")
        cases[key] = Case(
            customer_id=key, customer_type=r["customer_type"], name=r["name"],
            address=", ".join(x for x in (r["address_line1"], r["town"], r["postcode"]) if x),
            risk_rating=_checked(r["risk_rating"], {"High", "Medium", "Low"}, "risk_rating"),
            last_review=date.fromisoformat(r["last_review_date"]) if r["last_review_date"] else None,
            review_overdue=r["review_overdue"] == "true", gaps=[g for g in r["mdr_gaps"].split(", ") if g],
            flag_structuring=r["flag_structuring"] == "1", high_risk_country_txns=int(r["high_risk_country_txns"]),
            large_txns=int(r["large_txns"]), score=int(r["priority_score"]), tier=r["priority_tier"],
            transactions=sorted(transactions[key], key=lambda t: (t.day, t.id)), owners=owners[key], links=links[key])
    return cases
