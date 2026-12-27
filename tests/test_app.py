from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from case_assistant import ui
from case_assistant.ui import plain

APP = str(Path(__file__).parents[1] / "streamlit_app.py")
CASE = "CUS-000664"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "DATABASE", tmp_path / "cases.db")
    monkeypatch.setattr(ui, "PROVIDER", "offline")
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    return at


def click(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception
    return at


def test_queue_filters(app):
    assert len(app.dataframe[0].value) == 564
    app.segmented_control(key="tier").set_value("Urgent").run()
    assert set(app.dataframe[0].value["Tier"]) == {"Urgent"}
    app.text_input(key="find").set_value("nothing like this").run()
    assert not app.dataframe and app.info


def test_a_case_from_report_to_decision(app):
    app.switch_page("app_pages/case.py").run()
    app.selectbox(key="customer").select(CASE).run()
    click(app, "Prepare the report")
    assert app.error[0].value == "Enter your name"
    app.text_input(key="person").set_value("Ana").run()
    click(app, "Prepare the report")
    assert "Another person must decide" in app.success[0].value
    click(app, "Approve")
    assert "you prepared this report" in app.error[0].value
    app.text_input(key="person").set_value("Ben").run()
    click(app, "Approve")
    assert app.success[0].value == "Approved."
    assert "On hold for the nominated officer" in str(app.table[1].value)
    app.switch_page("app_pages/audit.py").run()
    assert not app.exception and app.success
    assert list(app.dataframe[0].value["Event"]) == ["report_approved", "report_prepared"]


def test_ask(app):
    app.switch_page("app_pages/case.py").run()
    app.selectbox(key="customer").select(CASE).run()
    app.text_input(key="person").set_value("Ana").run()
    app.text_input(key="question_text").set_value("Which information is missing?")
    click(app, "Ask")
    assert any("date of birth" in m.value for m in app.markdown)
    app.text_input(key="question_text").set_value("What was received between £9,000 and £9,999.99?")
    click(app, "Ask")
    assert any("£67,010" in m.value for m in app.markdown) and app.expander


def test_model_text_is_shown_as_text():
    assert plain("![x](http://a.b)") == r"\!\[x\]\(http\://a\.b\)"
