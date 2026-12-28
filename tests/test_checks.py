import pytest

from case_assistant.checks import check_answer, check_report, facts_in
from case_assistant.evidence import build_evidence
from case_assistant.llm import OfflineModel
from case_assistant.policy import customer_letter, minimum_action, tipping_off_terms
from case_assistant.schemas import Action, Answer, Report, Statement


@pytest.fixture
def case(cases):
    return cases["CUS-000664"]


def problems(case, change):
    evidence, minimum = build_evidence(case), minimum_action(case)
    report, _ = OfflineModel().generate("", "", Report, evidence=evidence, minimum=minimum)
    change(report)
    return check_report(report, evidence, minimum)


def test_facts_have_one_format():
    assert facts_in("£9,212.90 on 25 April 2024") == facts_in("9212.9 on 2024-04-25")
    assert facts_in("seven payments (E4)") == {"7"}
    assert "2024-04" in facts_in("in April 2024")
    assert facts_in("from 25 April to 1 May 2024") == {"2024-04-25", "2024-05-01"}
    assert facts_in("from 25 to 30 April 2024") == {"2024-04-25", "2024-04-30"}
    assert facts_in("between 7 and 1 May 2024") == {"7", "2024-05-01"}


def test_a_correct_report_passes(case):
    assert problems(case, lambda r: None) == []


@pytest.mark.parametrize("change, message", [
    (lambda r: r.findings.append(Statement(text="A payment of £12,345 was made.", evidence=["E4"])), "12345 is not in"),
    (lambda r: r.findings.append(Statement(text="The review was due on 9 August 2023.", evidence=["E2"])), "2023-08-09"),
    (lambda r: r.findings.append(Statement(text="The address is out of date.", evidence=["E99"])), "does not exist"),
    (lambda r: r.findings.append(Statement(text="The address is out of date.", evidence=[])), "no evidence is cited"),
    (lambda r: r.findings.append(Statement(text="The customer is laundering money.", evidence=["E4"])), "only a person"),
    (lambda r: r.next_steps.append("The transfers prove a crime: they prove and proves it."), "only a person"),
    (lambda r: r.next_steps.append("Block the account within 14 days."), "contains a figure"),
    (lambda r: r.findings.pop(0), "no finding covers E4"),
    (lambda r: setattr(r, "recommended_action", Action.STANDARD_REVIEW), "below the minimum"),
    (lambda r: r.summary.clear(), "summary is empty"),
])
def test_wrong_reports_are_rejected(case, change, message):
    assert message in " ".join(problems(case, change))


def test_a_true_figure_with_the_wrong_citation_is_rejected(case):
    wrong = Answer(answered=True, statements=[Statement(text="The total was £67,010.37.", evidence=["E1"])])
    right = Answer(answered=True, statements=[Statement(text="The total was £67,010.37.", evidence=["E4"])])
    assert check_answer(wrong, build_evidence(case)) and not check_answer(right, build_evidence(case))


def test_no_letter_mentions_the_risk(cases):
    letters = [letter for case in cases.values() if (letter := customer_letter(case))]
    assert letters and not any(tipping_off_terms(letter) for letter in letters)


@pytest.mark.parametrize("text", ["we are investigating", "suspicious activity", "payments with Country A", "a SAR was filed"])
def test_tipping_off_words(text):
    assert tipping_off_terms(text)


def test_a_denial_of_proof_is_allowed(case):
    text = "A name match does not prove that they are the same person."
    assert problems(case, lambda r: r.findings.append(Statement(text=text, evidence=["E1"]))) == []


def test_a_defence_in_the_law_is_no_accusation(case):
    evidence = build_evidence(case)
    for text, allowed in (("A person who took all reasonable steps is not guilty.", True), ("They are guilty.", False)):
        answer = Answer(answered=True, statements=[Statement(text=text, evidence=["E1"])])
        assert (check_answer(answer, evidence) == []) is allowed
