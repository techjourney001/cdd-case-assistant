"""What a trace contains, and above all what it must not contain."""
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from case_assistant import api, config, telemetry
from case_assistant.evidence import build_evidence


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "tracer", telemetry.tracer)      # put back after the test
    telemetry.send_to(SimpleSpanProcessor(exporter))
    return exporter.get_finished_spans


def test_a_question_is_traced_without_its_content(service, cases, spans):
    question = "What was sent to Country C?"
    answer, _ = service.ask("CUS-000664", question, "Ana")
    service.prepare("CUS-000664", "Ana")
    names = [s.name for s in spans()]
    assert {"tool search_payments", "question", "report"} <= set(names)
    recorded = " ".join(s.to_json() for s in spans())
    private = [question, "Country C", "Ana", "CUS-000664", cases["CUS-000664"].name, answer.statements[0].text]
    assert not [p for p in private + [e.text for e in build_evidence(cases["CUS-000664"])] if p in recorded]


def test_the_api_adds_no_address_to_a_trace(spans, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "cases.db")
    monkeypatch.setattr(config, "PROVIDER", "offline")
    monkeypatch.setattr(config, "API_KEYS", "Ana:key-a")
    client, headers = TestClient(api.app), {"Authorization": "Bearer key-a"}
    assert client.get("/regulations?query=zebra%20stripes%2040(3)", headers=headers).status_code == 200
    assert client.post("/cases/CUS-000664/reports", headers=headers).status_code == 201
    recorded = " ".join(s.to_json() for s in spans())
    assert {s.name for s in spans()} == {"search_regulations", "report"}
    assert "zebra" not in recorded and "CUS-" not in recorded and "url." not in recorded


def test_an_error_is_recorded_by_its_type_only(spans):
    with pytest.raises(ValueError), telemetry.span("step"):
        raise ValueError("secret detail")
    recorded = spans()[0]
    assert recorded.attributes["error.type"] == "ValueError" and "secret" not in recorded.to_json()


def test_nothing_is_sent_without_an_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert telemetry.start() is False
