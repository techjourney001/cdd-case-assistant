"""Checks every answer of the language model against the evidence before a person sees it."""
from __future__ import annotations

import re
from datetime import date, datetime

from case_assistant.evidence import Evidence
from case_assistant.policy import SEVERITY
from case_assistant.schemas import Action, Answer, Report, Statement

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
WORDS = {w: str(n) for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()) if n > 1}
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
LONG = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({MONTHS}),? (\d{{4}})\b", re.I)
MONTH_YEAR = re.compile(rf"\b({MONTHS}) (\d{{4}})\b", re.I)
RANGE = re.compile(rf"\b(\d{{1,2}})(?: ({MONTHS}))? (to|until|and) (?=\d{{1,2}} ({MONTHS}),? (\d{{4}})\b)", re.I)
IDENTIFIER = re.compile(r"\b(?:TXN|CUS)-\d+\b")
EVIDENCE_ID = re.compile(r"\b[ETR]\d+\b")
REGULATION = re.compile(r"\bregulations? (\d+[A-Z]*)(\(\w+\))?", re.I)
PARAGRAPHS = re.compile(r"\bparagraphs? ((?:\(\w+\)(?:, | and | or | to )?)+)")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
ACCUSATION = re.compile(r"(?<!not )\bguilty\b|\bcriminals?\b|\bfraudsters?\b|\bis (?:money )?laundering\b|"
                        r"\b(?:has|have) committed\b|\b(?:is|are|was|were) (?:deliberately|intentionally)\b|"
                        r"(?<!not )\bproves?\b", re.I)


def facts_in(text: str) -> set[str]:
    """Every date, month, identifier and number in a text, in one format."""
    found = set()
    text = EVIDENCE_ID.sub(" ", text)
    text = RANGE.sub(whole_date, text)

    def take(pattern: re.Pattern, convert) -> None:
        nonlocal text
        for match in pattern.finditer(text):
            found.add(convert(match))
        text = pattern.sub(" ", text)

    take(IDENTIFIER, lambda m: m.group(0))
    take(ISO, lambda m: m.group(0))
    take(LONG, lambda m: f"{m[3]}-{datetime.strptime(m[2][:3], '%b').month:02d}-{int(m[1]):02d}")
    take(MONTH_YEAR, lambda m: f"{m[2]}-{datetime.strptime(m[1][:3], '%b').month:02d}")
    for match in NUMBER.finditer(text):
        found.add(number(match.group(0)))
    found.update(WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in WORDS)
    return found


def whole_date(match: re.Match) -> str:
    """The first date of "25 April to 1 May 2024" and "25 to 30 April 2024" takes what it lacks from the second one."""
    day, month, word, next_month, year = match.groups()
    if word.lower() == "and" and not month:              # "7 and 1 May 2024" may be a number and a date
        return match.group(0)
    return f"{day} {month or next_month} {year} {word} "


def number(text: str) -> str:
    text = text.replace(",", "")
    return text.rstrip("0").rstrip(".") if "." in text else text


def known_facts(evidence: list[Evidence]) -> set[str]:
    known = set().union(*(facts_in(e.text) for e in evidence)) if evidence else set()
    for item in list(known):
        if ISO.fullmatch(item):
            date.fromisoformat(item)
            known.update({item[:7], item[:4]})        # "in March 2024" and "in 2024" are supported by a full date
    return known


def check_statement(statement: Statement, evidence: dict[str, Evidence], where: str) -> list[str]:
    problems = []
    unknown = [i for i in statement.evidence if i not in evidence]
    if unknown:
        problems.append(f"{where}: evidence {', '.join(unknown)} does not exist")
    if not statement.evidence:
        problems.append(f"{where}: no evidence is cited")
    cited = [evidence[i] for i in statement.evidence if i in evidence]
    invented = sorted(facts_in(statement.text) - known_facts(cited))
    if invented:
        problems.append(f"{where}: {', '.join(invented)} is not in the cited evidence")
    quoted = {(regulation + part).upper() for e in cited for regulation, sub in REGULATION.findall(e.text) for part in ("", sub)}
    for e in cited:
        if e.kind == "regulation":                       # "paragraph (9)" in the text of regulation 35(11) is regulation 35(9)
            own = REGULATION.match(e.text)[1]
            quoted |= {(own + part).upper() for group in PARAGRAPHS.findall(e.text) for part in re.findall(r"\(\w+\)", group)}
    for regulation, sub in REGULATION.findall(statement.text):
        if (regulation + sub).upper() not in quoted:
            problems.append(f"{where}: regulation {regulation}{sub} is not in the cited evidence")
    if found := ACCUSATION.search(statement.text):
        problems.append(f"{where}: \"{found.group(0)}\" states a conclusion that only a person may draw")
    return problems


def check_report(report: Report, evidence: list[Evidence], minimum: Action) -> list[str]:
    by_id = {e.id: e for e in evidence}
    problems = []
    for name, statements in (("summary", report.summary), ("finding", report.findings), ("reason", [report.reason])):
        for n, statement in enumerate(statements, start=1):
            problems += check_statement(statement, by_id, f"{name} {n}")
    if not report.summary:
        problems.append("the summary is empty")
    cited = {i for s in report.findings for i in s.evidence}
    missed = [e.id for e in evidence if e.kind in ("overdue", "gap", "structuring", "high_risk_country", "large")
              and e.id not in cited]
    if missed:
        problems.append(f"no finding covers {', '.join(missed)}")
    if SEVERITY.index(report.recommended_action) < SEVERITY.index(minimum):
        problems.append(f"the action {report.recommended_action} is below the minimum for this case, {minimum}")
    for n, step in enumerate(report.next_steps, start=1):
        if facts_in(step):
            problems.append(f"next step {n}: contains a figure, date or identifier")
        if found := ACCUSATION.search(step):
            problems.append(f"next step {n}: \"{found.group(0)}\" states a conclusion that only a person may draw")
    return problems


def check_answer(answer: Answer, evidence: list[Evidence]) -> list[str]:
    if not answer.answered:
        return []
    if not answer.statements:
        return ["the answer is empty"]
    by_id = {e.id: e for e in evidence}
    return [p for n, s in enumerate(answer.statements, start=1) for p in check_statement(s, by_id, f"answer {n}")]
