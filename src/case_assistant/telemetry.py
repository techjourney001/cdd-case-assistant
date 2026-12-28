"""Traces with OpenTelemetry: how long each step took, which model answered, the tokens and the cost.

Set OTEL_EXPORTER_OTLP_ENDPOINT to send them to Jaeger, Langfuse, Grafana or another tool that reads OTLP. Without it
nothing is sent. Questions, evidence and answers are never put into a trace: the audit log is the place for them.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

tracer = trace.get_tracer("case_assistant")       # does nothing until start()
started = False


def start() -> bool:
    """Called once by the pages, the API and the MCP server."""
    global started
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or os.getenv("OTEL_SDK_DISABLED", "").lower() == "true":
        return False
    if not started:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        send_to(BatchSpanProcessor(OTLPSpanExporter()))
        started = True
    return True


def send_to(processor) -> None:
    """Only the steps of this application are sent. The provider is not made the global one, because then FastAPI would add its
    own spans, which contain the customer id and the text of a search in the address of the request."""
    global tracer
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    provider = TracerProvider(resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "cdd-case-assistant")}))
    provider.add_span_processor(processor)
    tracer = provider.get_tracer("case_assistant")


@contextmanager
def span(name: str, **attributes):
    """A step. An error is recorded by its type only, because its message could contain case data."""
    with tracer.start_as_current_span(name, attributes=attributes, record_exception=False,
                                      set_status_on_exception=False) as current:
        try:
            yield current
        except Exception as error:
            current.set_attribute("error.type", type(error).__name__)
            current.set_status(Status(StatusCode.ERROR))
            raise
