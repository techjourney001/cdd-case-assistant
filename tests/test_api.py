import pytest
from fastapi.testclient import TestClient

from case_assistant import api, config
from case_assistant.auth import Accounts, Role, User
from case_assistant.llm import ModelError
from case_assistant.store import Store

CASE = "CUS-000664"
PASSWORD = "a long password"


class People:
    """Signs each person in once, and gives the header of the request."""

    def __init__(self, client):
        self.client = client

    def __getattr__(self, name):
        token = self.client.post("/token", data={"username": name, "password": PASSWORD}).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "cases.db")
    monkeypatch.setattr(config, "PROVIDER", "offline")
    accounts = Accounts(Store(config.DATABASE))
    for name, role in (("Ana", Role.ANALYST), ("Ben", Role.APPROVER), ("Cem", Role.ADMIN)):
        accounts.add(name, role, PASSWORD)
    return TestClient(api.app)


@pytest.fixture
def people(client):
    return People(client)


def test_a_token_is_required(client):
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}, {"Authorization": "Basic QW5hOng="}):
        assert client.get("/cases", headers=headers).status_code == 401
    assert client.get("/health").status_code == 200


def test_every_route_but_two_needs_a_token(client):
    """A new route without a check fails here."""
    open_routes = set()
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        for method in methods:
            url = path.replace("{customer_id}", CASE).replace("{report_id}", "1")
            if client.request(method, url).status_code != 401:
                open_routes.add(path)
    assert open_routes == {"/health", "/token"}


@pytest.mark.parametrize("method, path, body, allowed", [
    ("get", "/cases", None, {"Ana", "Ben"}), ("get", f"/cases/{CASE}", None, {"Ana", "Ben"}),
    ("get", "/regulations?query=records", None, {"Ana", "Ben"}), ("get", "/reports/99", None, {"Ana", "Ben"}),
    ("post", f"/cases/{CASE}/questions", {"question": "What is missing?"}, {"Ana", "Ben"}),
    ("post", f"/cases/{CASE}/reports", None, {"Ana"}),
    ("post", "/reports/99/decision", {"approve": True, "action": "escalate"}, {"Ben"}),
])
def test_roles(client, people, method, path, body, allowed):
    refused = {n for n in ("Ana", "Ben", "Cem")
               if client.request(method, path, json=body, headers=getattr(people, n)).status_code == 403}
    assert refused == {"Ana", "Ben", "Cem"} - allowed


def test_from_case_to_decision(client, people):
    first = client.get("/cases?limit=1", headers=people.Ana).json()
    assert first == [{"customer_id": CASE, "priority_score": 10, "minimum_action": "escalate", "status": "new"}]
    made = client.post(f"/cases/{CASE}/reports", headers=people.Ana)
    assert made.status_code == 201 and made.json()["prepared_by"] == "Ana"
    assert client.post(f"/cases/{CASE}/reports", headers=people.Ana).status_code == 409
    url, decision = f"/reports/{made.json()['id']}/decision", {"approve": True, "action": "escalate"}
    assert client.post(url, json=decision, headers=people.Ana).status_code == 403
    accounts = Accounts(Store(config.DATABASE))
    accounts.set_role("Ana", Role.APPROVER, User("Cem", Role.ADMIN))            # a new role does not help either
    assert "Another person" in client.post(url, json=decision, headers=people.Ana).json()["detail"]
    done = client.post(url, json=decision, headers=people.Ben).json()
    assert (done["status"], done["reviewed_by"]) == ("approved", "Ben")
    assert done["letter_status"] == "on hold for the nominated officer"
    assert Store(config.DATABASE).audit_is_intact()


def test_a_question_returns_its_searches(client, people):
    body = client.post(f"/cases/{CASE}/questions", json={"question": "What was sent to Country C?"}, headers=people.Ana).json()
    assert body["answered"] and body["searches"][0]["tool"] == "search_payments"
    assert body["evidence"][0]["id"] == "T1" and "£315.85" in body["evidence"][0]["fact"]


def test_the_law_can_be_searched(client, people):
    assert client.get("/regulations?query=40(3)").status_code == 401
    first = client.get("/regulations?query=40(3)", headers=people.Ana).json()[0]
    assert first["regulation"] == "40(3)" and "five years" in first["text"] and first["url"].endswith("/regulation/40")


@pytest.mark.parametrize("method, path, body, status", [
    ("get", "/cases/CUS-999999", None, 404), ("get", "/reports/99", None, 404), ("get", "/cases?limit=0", None, 422),
    ("get", "/regulations?query=x", None, 422),
    ("post", f"/cases/{CASE}/questions", {"question": ""}, 422),
    ("post", f"/cases/{CASE}/questions", {"question": "x", "person": "Ben"}, 422),
    ("post", "/reports/99/decision", {"approve": True, "action": "ignore"}, 422),
])
def test_wrong_requests(client, people, method, path, body, status):
    assert client.request(method, path, json=body, headers=people.Ana).status_code == status


def test_a_model_failure_is_a_503(client, people, monkeypatch):
    class Broken:
        model = "offline-template"

        def generate(self, *_, **__):
            raise ModelError("no usable answer")

    monkeypatch.setattr(api, "model", lambda _: Broken())
    assert client.post(f"/cases/{CASE}/reports", headers=people.Ana).status_code == 503
