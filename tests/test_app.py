from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from case_assistant import ui
from case_assistant.auth import Accounts, Role, User
from case_assistant.store import Store
from case_assistant.ui import plain

APP = str(Path(__file__).parents[1] / "streamlit_app.py")
CASE = "CUS-000664"


PASSWORD = "a long password"


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "DATABASE", tmp_path / "cases.db")
    monkeypatch.setattr(ui, "PROVIDER", "offline")
    found = Accounts(Store(tmp_path / "cases.db"))
    for name, role in (("Ana", Role.ANALYST), ("Ben", Role.APPROVER), ("Cem", Role.ADMIN)):
        found.add(name, role, PASSWORD)
    return found


def sign_in(name, password=PASSWORD):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.text_input(key="name").set_value(name)
    at.text_input(key="password").set_value(password)
    return click(at, "Sign in")


def case_page(name):
    at = sign_in(name).switch_page("app_pages/case.py").run()
    return at.selectbox(key="customer").select(CASE).run()


def click(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception
    return at


def labels(at):
    return {b.label for b in at.button}


def test_nothing_is_shown_before_sign_in(accounts):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception and not at.dataframe and not at.selectbox and labels(at) == {"Sign in"}
    at = sign_in("Ana", "wrong")
    assert at.error and not at.dataframe


def test_queue_filters(accounts):
    app = sign_in("Ana")
    assert len(app.dataframe[0].value) == 564
    app.segmented_control(key="tier").set_value("Urgent").run()
    assert set(app.dataframe[0].value["Tier"]) == {"Urgent"}
    app.text_input(key="find").set_value("nothing like this").run()
    assert not app.dataframe and app.info


def test_a_case_from_report_to_decision(accounts):
    ana = case_page("Ana")
    click(ana, "Prepare the report")
    assert "An approver must decide" in ana.success[0].value and not {"Approve", "Return"} & labels(ana)
    ben = case_page("Ben")
    assert "Prepare the report" not in labels(ben)
    click(ben, "Approve")
    assert ben.success[0].value == "Approved."
    assert "On hold for the nominated officer" in str(ben.table[1].value)
    cem = sign_in("Cem").switch_page("app_pages/audit.py").run()
    assert not cem.exception and cem.success
    assert list(cem.dataframe[0].value["Event"])[:4] == ["signed_in", "report_approved", "signed_in", "report_prepared"]


def test_ask(accounts):
    app = case_page("Ana")
    app.text_input(key="question_text").set_value("Which information is missing?")
    click(app, "Ask")
    assert any("date of birth" in m.value for m in app.markdown)
    app.text_input(key="question_text").set_value("What was received between £9,000 and £9,999.99?")
    click(app, "Ask")
    assert any("£67,010" in m.value for m in app.markdown) and len(app.expander) == 2


def test_an_administrator_sees_no_case(accounts):
    at = sign_in("Cem")
    assert [d.value["Name"].tolist() for d in at.dataframe] == [["Ana", "Ben", "Cem"]]
    page = AppTest.from_file(str(Path(APP).parent / "app_pages" / "case.py"), default_timeout=30)      # past the menu
    page.session_state.account = at.session_state.account
    page.run()
    assert "does not allow" in page.error[0].value and not page.table and not page.selectbox


def test_a_closed_account_is_out_at_the_next_click(accounts):
    at = case_page("Ana")
    accounts.set_active("Ana", False, User("Cem", Role.ADMIN))
    at.run()
    assert labels(at) == {"Sign in"} and not at.table


def test_the_tabs_stay_when_the_message_goes(accounts):
    """If the message took the place of the tabs, the browser would open the first tab again."""
    ana = case_page("Ana")

    def place():
        return next(n for n, block in ana.main.children.items() if block.type == "tab_container")
    before = place()
    assert click(ana, "Prepare the report").success and place() == before
    assert not ana.run().success and place() == before


def test_a_new_person_chooses_a_password(accounts):
    cem = sign_in("Cem")
    cem.text_input(key="new_name").set_value("Dee")
    click(cem, "Add")
    password = cem.code[0].value
    dee = sign_in("Dee", password)
    assert not dee.dataframe and "Change the password" in labels(dee)
    for key, value in (("old_password", password), ("new_password", "my own password"), ("again_password", "my own password")):
        dee.text_input(key=key).set_value(value)
    click(dee, "Change the password")
    assert len(dee.dataframe[0].value) == 564
    assert not cem.run().code                                   # the password is shown once


def test_signing_out_forgets_the_person(accounts):
    at = click(case_page("Ana"), "Sign out")
    assert labels(at) == {"Sign in"} and "account" not in at.session_state


def test_model_text_is_shown_as_text():
    assert plain("![x](http://a.b)") == r"\!\[x\]\(http\://a\.b\)"
