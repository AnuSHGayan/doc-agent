"""App spans on top of amp-instrument, and the switch that decides whether it runs."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from doc_agent.telemetry import (
    AMP_API_KEY_ENV,
    AMP_ENDPOINT_ENV,
    agent_manager_configured,
    current_trace_id,
    instrument_app,
    tracer,
)


@pytest.mark.parametrize(
    ("endpoint", "key", "expected"),
    [
        ("https://amp.test/otel", "k", True),
        ("https://amp.test/otel", "", False),
        ("", "k", False),
        ("  ", "  ", False),
    ],
)
def test_agent_manager_needs_both_variables(
    monkeypatch: pytest.MonkeyPatch, endpoint: str, key: str, expected: bool
) -> None:
    monkeypatch.setenv(AMP_ENDPOINT_ENV, endpoint)
    monkeypatch.setenv(AMP_API_KEY_ENV, key)

    assert agent_manager_configured() is expected


def test_agent_manager_is_off_without_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(AMP_ENDPOINT_ENV, raising=False)
    monkeypatch.delenv(AMP_API_KEY_ENV, raising=False)

    assert agent_manager_configured() is False


def test_instrumented_app_records_requests_but_not_health_checks(
    spans: InMemorySpanExporter,
) -> None:
    app = FastAPI()
    app.add_api_route("/ping", lambda: {"ok": True})
    app.add_api_route("/healthz", lambda: {"status": "ok"})
    instrument_app(app)

    with TestClient(app) as client:
        client.get("/ping")
        client.get("/healthz")

    names = [s.name for s in spans.get_finished_spans()]
    assert names == ["GET /ping"]


def test_current_trace_id_follows_the_active_span() -> None:
    assert current_trace_id() is None

    with tracer().start_as_current_span("work") as span:
        assert current_trace_id() == format(span.get_span_context().trace_id, "032x")
