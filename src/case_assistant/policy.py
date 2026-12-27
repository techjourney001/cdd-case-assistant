"""Decisions that are never left to the language model: the lowest action allowed, and what the customer is told.

Telling a customer that suspicious activity has been reported or is being investigated can be a criminal offence in the
UK ("tipping off", Proceeds of Crime Act 2002, section 333A). The letter is therefore a fixed template that only
receives the missing items. It never receives the risk evidence. This is a design choice, not legal advice.
"""
from __future__ import annotations

import re

from case_assistant.data import Case
from case_assistant.evidence import GAP_NAMES
from case_assistant.schemas import Action

SEVERITY = [Action.STANDARD_REVIEW, Action.REQUEST_INFORMATION, Action.ENHANCED_REVIEW, Action.ESCALATE]
ACTION_NAMES = {Action.STANDARD_REVIEW: "Standard review", Action.REQUEST_INFORMATION: "Request missing information",
                Action.ENHANCED_REVIEW: "Enhanced review", Action.ESCALATE: "Escalate to the nominated officer"}
TIPPING_OFF = re.compile(
    r"suspicio|suspect|money.?launder|\bAML\b|terroris|financial crime|fraud|structuring|investigat|high.?risk|"
    r"risk (rating|score)|flagged|escalat|nominated officer|\bMLRO\b|\bSARs?\b|activity report|National Crime Agency|\bNCA\b|"
    r"unusual|sanction|Country [ABC]\b|police|law enforcement", re.I)


def minimum_action(case: Case) -> Action:
    if case.flag_structuring:
        return Action.ESCALATE
    if case.high_risk_country_txns or case.large_txns or case.risk_rating == "High":
        return Action.ENHANCED_REVIEW
    return Action.REQUEST_INFORMATION if case.gaps else Action.STANDARD_REVIEW


def customer_letter(case: Case) -> str | None:
    """A request for the missing items, or None if nothing is missing."""
    if not case.gaps:
        return None
    items = "\n".join(f"- {GAP_NAMES[gap]}" for gap in case.gaps)
    return (f"Dear {case.name or 'customer'},\n\nWe are updating the information we hold about our customers. "
            f"Our records do not include the following:\n\n{items}\n\nPlease reply with these details within 30 days. "
            "If you have any questions, contact us with the number printed on your statement.\n\n"
            "Yours sincerely,\nCustomer Records Team")


def tipping_off_terms(letter: str) -> list[str]:
    return sorted({m.group(0).lower() for m in TIPPING_OFF.finditer(letter)})
