import json
import sqlite3
import threading

import pytest

from case_assistant.auth import Forbidden, Role, User
from case_assistant.llm import ModelError, OfflineModel, Usage
from case_assistant.schemas import Action, Answer, Report, Statement
from case_assistant.service import NotAllowed, Service, hide_names, letter_status
from case_assistant.store import Store

ANA, BEN = User("Ana", Role.ANALYST), User("Ben", Role.APPROVER)
CASE = "CUS-000664"          # structuring and a missing date of birth


class FakeModel:
    """Returns the given changes to a correct report, one for each call."""

    def __init__(self, *changes, model="gpt-6.1-terra"):
        self.changes, self.model, self.prompts = list(changes), model, []

    def generate(self, system, user, schema, **context):
        self.prompts.append(user)
        change = self.changes.pop(0)
        if isinstance(change, (Answer, Exception)):
            result = change
        else:
            result, _ = OfflineModel().generate(system, user, schema, **context)
            change(result)
        if isinstance(result, Exception):
            raise result
        return result, Usage(self.model, 1000, 500)

    def investigate(self, system, user, tools, meter, **_):
        self.prompts.append(user)
        return self.changes.pop(0)


def good(report: Report) -> None:
    pass


def bad(report: Report) -> None:
    report.recommended_action = Action.STANDARD_REVIEW


def test_a_rejected_report_is_corrected_once(cases):
    model = FakeModel(bad, good)
    draft = Service(cases, Store(":memory:"), model).write_report(cases[CASE])
    assert not draft.fallback and "below the minimum" in draft.first_problems[0]
    assert "below the minimum" in model.prompts[1]


def test_two_rejected_reports_fall_back_to_the_template(cases):
    draft = Service(cases, Store(":memory:"), FakeModel(bad, bad)).write_report(cases[CASE])
    assert draft.fallback and draft.report.recommended_action == Action.ESCALATE


def test_cost_is_recorded_and_limited(cases):
    store = Store(":memory:")
    Service(cases, store, FakeModel(good), daily_limit=1).write_report(cases[CASE])
    assert store.spent_today() == pytest.approx(0.0035)
    with pytest.raises(ModelError, match="daily limit"):
        Service(cases, store, FakeModel(good), daily_limit=0.01).write_report(cases[CASE])


def test_an_unusable_answer_is_still_counted(cases):
    store = Store(":memory:")
    model = FakeModel(ModelError("refusal", Usage("gpt-6.1-terra", 1000, 0)))
    with pytest.raises(ModelError):
        Service(cases, store, model).prepare(CASE, ANA)
    assert store.spent_today() == pytest.approx(0.001) and not store.rows("SELECT * FROM reports")


def test_an_unsupported_answer_is_not_shown(cases):
    wrong = Answer(answered=True, statements=[Statement(text="The balance is £5,555.", evidence=["E1"])])
    store = Store(":memory:")
    answer, tools = Service(cases, store, FakeModel(wrong)).ask(CASE, "What is the balance?", ANA)
    assert not answer.answered and tools.withheld
    assert "5555" in json.loads(store.rows("SELECT detail FROM audit")[0]["detail"])["problems"][0]


def test_names_are_removed_from_a_question(cases):
    case = next(c for c in cases.values() if c.customer_type == "Individual" and c.name)
    assert hide_names(f"Why did {case.name.upper()} pay?", case) == "Why did the customer pay?"
    company = next(c for c in cases.values() if c.owners)
    assert company.owners[0][0].split()[-1] not in hide_names(f"Who is {company.owners[0][0]}?", company)


def test_the_preparer_cannot_decide(service):
    report = service.prepare(CASE, ANA)
    with pytest.raises(NotAllowed, match="Another person"):
        service.decide(report, User("ana", Role.APPROVER), True, Action.ESCALATE)
    service.decide(report, BEN, True, Action.ESCALATE)
    with pytest.raises(NotAllowed, match="not waiting"):
        service.decide(report, BEN, True, Action.ESCALATE)


@pytest.mark.parametrize("role, steps", [
    (Role.ANALYST, {"ask", "prepare"}), (Role.APPROVER, {"ask", "decide"}), (Role.ADMIN, set())])
def test_each_role_can_do_only_its_steps(service, role, steps):
    report, user = service.prepare(CASE, ANA), User("Dee", role)
    other = next(c for c in service.cases if c != CASE)
    calls = {"ask": lambda: service.ask(CASE, "Which information is missing?", user),
             "prepare": lambda: service.prepare(other, user),
             "decide": lambda: service.decide(report, user, True, Action.ESCALATE)}
    for step, call in calls.items():
        if step in steps:
            call()
        else:
            with pytest.raises(Forbidden):
                call()


def test_rules_of_a_decision(service, cases):
    other = next(c for c in cases.values() if c.gaps and not c.flag_structuring and c.risk_rating == "High")
    report = service.prepare(other.customer_id, ANA)
    with pytest.raises(NotAllowed, match="lowest action"):
        service.decide(report, BEN, True, Action.STANDARD_REVIEW, "not needed")
    with pytest.raises(NotAllowed, match="why you changed"):
        service.decide(report, BEN, True, Action.ESCALATE)
    with pytest.raises(NotAllowed, match="must not mention"):
        service.decide(report, BEN, True, Action.ENHANCED_REVIEW, letter="Your account is under investigation.")
    with pytest.raises(NotAllowed, match="why you return"):
        service.decide(report, BEN, False, Action.ENHANCED_REVIEW)
    assert len(service.store.rows("SELECT * FROM audit")) == 1          # a refused decision leaves no trace of a change
    service.decide(report, BEN, False, Action.ENHANCED_REVIEW, "Add the source of funds")
    assert service.prepare(other.customer_id, ANA) != report          # a returned case can be prepared again


def test_one_waiting_report_for_each_case(service):
    service.prepare(CASE, ANA)
    with pytest.raises(NotAllowed, match="already waiting"):
        service.prepare(CASE, User("Cem", Role.ANALYST))


def test_a_letter_of_an_escalated_case_is_held():
    assert letter_status("approved", Action.ESCALATE, "Dear") == "on hold for the nominated officer"
    assert letter_status("approved", Action.ENHANCED_REVIEW, "Dear") == "ready to send"
    assert letter_status("approved", Action.ESCALATE, None) == "none"


def test_the_audit_log_cannot_be_changed(service):
    service.prepare(CASE, ANA)
    db = service.store.db
    for statement in ("UPDATE audit SET person = 'Eve'", "DELETE FROM audit"):
        with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
            db.execute(statement)
    assert service.store.audit_is_intact()
    db.execute("DROP TRIGGER audit_no_update")
    db.execute("UPDATE audit SET person = 'Eve'")
    assert not service.store.audit_is_intact()


def test_two_people_decide_at_the_same_time(cases, tmp_path):
    path = tmp_path / "cases.db"
    report = Service(cases, Store(path), OfflineModel()).prepare(CASE, ANA)
    results = []

    def decide(person):
        try:
            Service(cases, Store(path), OfflineModel()).decide(report, User(person, Role.APPROVER), True, Action.ESCALATE)
            results.append("ok")
        except NotAllowed:
            results.append("refused")

    threads = [threading.Thread(target=decide, args=(name,)) for name in ("Ben", "Cem", "Dee")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["ok", "refused", "refused"] and Store(path).audit_is_intact()


def test_the_offline_model_admits_what_it_does_not_know(service):
    answer, tools = service.ask(CASE, "What is the customer's job?", ANA)
    assert not answer.answered and not tools.calls


# ---------- The second provider ----------

def test_the_second_provider_takes_over_and_both_are_billed(cases):
    store = Store(":memory:")
    broken = FakeModel(ModelError("no usable answer", Usage("gpt-6.1-terra", 1000, 0)))
    service = Service(cases, store, broken, fallback=FakeModel(good, model="claude-opus-5-6"))
    service.prepare(CASE, ANA)
    assert store.rows("SELECT model FROM reports")[0]["model"] == "claude-opus-5-6"
    assert store.spent_today() == pytest.approx(0.001 + 0.014)


def test_a_question_records_every_provider_that_saw_it(cases):
    class Down:
        model = "gpt-6.1-terra"

        def investigate(self, *_, **__):
            raise ModelError("down")

    store = Store(":memory:")
    answer, _ = Service(cases, store, Down(), fallback=OfflineModel()).ask(CASE, "What was sent to Country C?", ANA)
    assert answer.answered
    assert json.loads(store.rows("SELECT detail FROM audit")[0]["detail"])["models"] == ["gpt-6.1-terra", "offline-template"]


def test_without_a_second_provider_the_error_is_shown(cases):
    with pytest.raises(ModelError):
        Service(cases, Store(":memory:"), FakeModel(ModelError("down"))).write_report(cases[CASE])


def test_the_daily_limit_also_stops_the_second_provider(cases):
    second = FakeModel(good, model="claude-opus-5-6")
    with pytest.raises(ModelError, match="daily limit"):
        Service(cases, Store(":memory:"), FakeModel(good), daily_limit=0.001, fallback=second).write_report(cases[CASE])
    assert not second.prompts
