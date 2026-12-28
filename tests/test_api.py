import pytest
from fastapi.testclient import TestClient

from case_assistant import api, config
from case_assistant.llm import ModelError
from case_assistant.store import Store

CASE = "CUS-000664"
ANA, BEN = {"Authorization": "Bearer key-a"}, {"Authorization": "Bearer key-b"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "cases.db")
    monkeypatch.setattr(config, "PROVIDER", "offline")
    monkeypatch.setattr(config, "API_KEYS", "Ana:key-a, Ben:key-b, Empty:")
    return TestClient(api.app)


def test_a_key_is_required(client, monkeypatch):
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}):
        assert client.get("/cases", headers=headers).status_code == 401
    monkeypatch.setattr(config, "API_KEYS", "")
    assert client.get("/cases", headers=ANA).status_code == 401
    assert client.get("/health").status_code == 200


def test_from_case_to_decision(client):
    first = client.get("/cases?limit=1", headers=ANA).json()
    assert first == [{"customer_id": CASE, "priority_score": 10, "minimum_action": "escalate", "status": "new"}]
    made = client.post(f"/cases/{CASE}/reports", headers=ANA)
    assert made.status_code == 201 and made.json()["prepared_by"] == "Ana"
    assert client.post(f"/cases/{CASE}/reports", headers=ANA).status_code == 409
    url, decision = f"/reports/{made.json()['id']}/decision", {"approve": True, "action": "escalate"}
    assert "Another person" in client.post(url, json=decision, headers=ANA).json()["detail"]
    done = client.post(url, json=decision, headers=BEN).json()
    assert (done["status"], done["reviewed_by"]) == ("approved", "Ben")
    assert done["letter_status"] == "on hold for the nominated officer"
    assert Store(config.DATABASE).audit_is_intact()


def test_a_question_returns_its_searches(client):
    body = client.post(f"/cases/{CASE}/questions", json={"question": "What was sent to Country C?"}, headers=ANA).json()
    assert body["answered"] and body["searches"][0]["tool"] == "search_payments"
    assert body["evidence"][0]["id"] == "T1" and "£315.85" in body["evidence"][0]["fact"]


def test_the_law_can_be_searched(client):
    assert client.get("/regulations?query=40(3)").status_code == 401
    first = client.get("/regulations?query=40(3)", headers=ANA).json()[0]
    assert first["regulation"] == "40(3)" and "five years" in first["text"] and first["url"].endswith("/regulation/40")


@pytest.mark.parametrize("method, path, body, status", [
    ("get", "/cases/CUS-999999", None, 404), ("get", "/reports/99", None, 404), ("get", "/cases?limit=0", None, 422),
    ("get", "/regulations?query=x", None, 422),
    ("post", f"/cases/{CASE}/questions", {"question": ""}, 422),
    ("post", f"/cases/{CASE}/questions", {"question": "x", "person": "Ben"}, 422),
    ("post", "/reports/99/decision", {"approve": True, "action": "ignore"}, 422),
])
def test_wrong_requests(client, method, path, body, status):
    assert client.request(method, path, json=body, headers=ANA).status_code == status


def test_a_model_failure_is_a_503(client, monkeypatch):
    class Broken:
        model = "offline-template"

        def generate(self, *_, **__):
            raise ModelError("no usable answer")

    monkeypatch.setattr(api, "model", lambda _: Broken())
    assert client.post(f"/cases/{CASE}/reports", headers=ANA).status_code == 503
