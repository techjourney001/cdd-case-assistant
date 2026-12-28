"""The steps of the workflow: draft a report, answer a question, and record a person's decision."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from case_assistant import prompts
from case_assistant.checks import check_answer, check_report
from case_assistant.config import DAILY_LIMIT_USD, MAX_OUTPUT_TOKENS, PRICES
from case_assistant.data import Case
from case_assistant.evidence import Evidence, build_evidence
from case_assistant.llm import ModelError, OfflineModel, Usage
from case_assistant.policy import SEVERITY, customer_letter, minimum_action, tipping_off_terms
from case_assistant.schemas import Action, Answer, Report
from case_assistant.store import Store, now
from case_assistant.telemetry import span
from case_assistant.tools import Toolbox


class NotAllowed(ValueError):
    """A rule of the workflow forbids the request."""


@dataclass
class Draft:
    report: Report
    evidence: list[Evidence]
    fallback: bool                  # True: the model's report failed the checks twice, so the template was used
    first_problems: list[str]       # what the checks found in the model's first report
    usage: list[Usage]


class Service:
    def __init__(self, cases: dict[str, Case], store: Store, model, daily_limit: float = DAILY_LIMIT_USD, fallback=None):
        self.cases, self.store, self.daily_limit = cases, store, daily_limit
        self.models = [m for m in (model, fallback) if m]          # the second one is asked if the first one fails

    # ---------- Model calls ----------

    def _generate(self, purpose: str, system: str, user: str, schema: type, **context):
        def call(model):
            meter = SpendingMeter(self, purpose, model.model)
            meter.check(len(system + user))
            try:
                result, usage = model.generate(system, user, schema, **context)
            except ModelError as error:
                if error.usage:                          # an unusable answer is still billed
                    meter.add(error.usage)
                raise
            meter.add(usage)
            return result, usage
        return self._first_that_works(call)

    def _first_that_works(self, call):
        for model in self.models:
            try:
                return call(model)
            except ModelError:
                if model is self.models[-1]:
                    raise

    def write_report(self, case: Case) -> Draft:
        with span("report", **{"case_assistant.evidence": len(build_evidence(case))}) as current:
            draft = self._write_report(case)
            current.set_attributes({"case_assistant.problems": len(draft.first_problems),
                                    "case_assistant.template": draft.fallback})
            return draft

    def _write_report(self, case: Case) -> Draft:
        evidence, minimum = build_evidence(case), minimum_action(case)
        usage, first_problems, problems = [], [], None
        for attempt in range(2):
            report, used = self._generate("report", prompts.REPORT, prompts.report_prompt(evidence, minimum, problems),
                                          Report, evidence=evidence, minimum=minimum)
            usage.append(used)
            problems = check_report(report, evidence, minimum)
            if attempt == 0:
                first_problems = problems
            if not problems:
                return Draft(report, evidence, False, first_problems, usage)
        report, _ = OfflineModel().generate("", "", Report, evidence=evidence, minimum=minimum)
        if problems := check_report(report, evidence, minimum):
            raise ModelError(f"the template failed the checks: {problems}")
        return Draft(report, evidence, True, first_problems, usage)

    def ask(self, customer_id: str, question: str, person: str) -> tuple[Answer, Toolbox]:
        """Let the model investigate with read-only tools. The toolbox holds the evidence and the calls it made."""
        case, person = self.cases[customer_id], _person(person)
        question = hide_names(question.strip()[:500], case)
        if not question:
            raise NotAllowed("Enter a question")
        tools, problems, answer, used = Toolbox(case, self.cases), [], None, []

        def call(model):
            used.append(model.model)
            return model.investigate(prompts.ANSWER, prompts.question_prompt(tools.evidence, question), tools,
                                     SpendingMeter(self, "question", model.model), question=question)
        try:
            with span("question") as current:
                answer = self._first_that_works(call)
                problems = check_answer(answer, tools.evidence)
                current.set_attributes({"case_assistant.problems": len(problems), "case_assistant.answered": answer.answered})
            if problems:                                 # an unsupported answer is never shown
                answer = Answer(answered=False, statements=[])
        finally:                                         # the searches are recorded even if the model fails
            with self.store.transaction():
                self.store.audit(person, "question", customer_id, question=question, tools=tools.calls, models=used,
                                 answered=bool(answer and answer.answered), problems=problems)
        return answer, tools

    # ---------- Workflow ----------

    def prepare(self, customer_id: str, person: str) -> int:
        case, person = self.cases[customer_id], _person(person)
        draft = self.write_report(case)
        with self.store.transaction():
            if self.store.rows("SELECT id FROM reports WHERE customer_id = ? AND status = 'waiting'", customer_id):
                raise NotAllowed("A report for this case is already waiting for a decision")
            report_id = self.store.db.execute(
                "INSERT INTO reports (customer_id, prepared_by, created_at, report, evidence, letter, model, fallback, "
                "first_problems) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [customer_id, person, now(), draft.report.model_dump_json(),
                 json.dumps([asdict(e) for e in draft.evidence], ensure_ascii=False), customer_letter(case),
                 draft.usage[-1].model, draft.fallback, json.dumps(draft.first_problems, ensure_ascii=False)]).lastrowid
            self.store.audit(person, "report_prepared", customer_id, report=report_id, model=draft.usage[-1].model,
                             fallback=draft.fallback, action=draft.report.recommended_action)
        return report_id

    def decide(self, report_id: int, person: str, approve: bool, action: Action, note: str = "",
               letter: str | None = None) -> None:
        """Approve a report with a final action, or return it. The person who prepared it cannot decide."""
        person, note = _person(person), note.strip()
        with self.store.transaction():
            found = self.store.rows("SELECT * FROM reports WHERE id = ?", report_id)
            if not found or found[0]["status"] != "waiting":
                raise NotAllowed("This report is not waiting for a decision")
            row = found[0]
            if person.casefold() == row["prepared_by"].casefold():
                raise NotAllowed("Another person must decide: you prepared this report")
            recommended = json.loads(row["report"])["recommended_action"]
            letter = row["letter"] if letter is None or row["letter"] is None else letter.strip()
            if approve:
                minimum = minimum_action(self.cases[row["customer_id"]])
                if SEVERITY.index(action) < SEVERITY.index(minimum):
                    raise NotAllowed(f"The lowest action allowed for this case is {minimum}")
                if action != recommended and not note:
                    raise NotAllowed("Explain in the note why you changed the recommended action")
                if letter and (terms := tipping_off_terms(letter)):
                    raise NotAllowed(f"The letter must not mention: {', '.join(terms)}")
            elif not note:
                raise NotAllowed("Explain in the note why you return the report")
            status = "approved" if approve else "returned"
            self.store.db.execute(
                "UPDATE reports SET status = ?, reviewed_by = ?, reviewed_at = ?, final_action = ?, note = ?, letter = ? "
                "WHERE id = ?", [status, person, now(), action if approve else None, note, letter, report_id])
            self.store.audit(person, f"report_{status}", row["customer_id"], report=report_id, recommended=recommended,
                             final=action if approve else None, note=note, letter=letter_status(status, action, letter))


class SpendingMeter:
    def __init__(self, service: Service, purpose: str, model: str):
        self.service, self.purpose, self.model = service, purpose, model

    def check(self, characters: int) -> None:
        price_in, price_out = PRICES[self.model]
        # A token is rarely shorter than two characters of English, so this is an upper estimate
        most = (characters / 2 * price_in + MAX_OUTPUT_TOKENS * price_out) / 1_000_000
        if most > 0 and self.service.store.spent_today() + most > self.service.daily_limit:
            raise ModelError(f"the daily limit of ${self.service.daily_limit:.2f} would be exceeded")

    def add(self, usage: Usage) -> None:
        self.service.store.db.execute("INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?)", [
            now(), usage.model, self.purpose, usage.input_tokens, usage.output_tokens, usage.cost_usd])


def letter_status(status: str, action: str | None, letter: str | None) -> str:
    """Nothing is sent by this application. An escalated case keeps its letter back until the nominated officer decides."""
    if not letter:
        return "none"
    if status != "approved":
        return "draft"
    return "on hold for the nominated officer" if action == Action.ESCALATE else "ready to send"


def hide_names(text: str, case: Case) -> str:
    """Replace the names in this case, so a question does not send them to the model."""
    people = [(owner, "the owner") for owner, _ in case.owners]
    people.append((case.name, "the customer"))
    for name, label in people:
        is_person = label == "the owner" or case.customer_type == "Individual"
        for part in filter(None, [name, *(name.split() if is_person else [])]):
            text = re.sub(rf"\b{re.escape(part)}\b", label, text, flags=re.I)
    return text


def _person(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise NotAllowed("Enter your name")
    return name
