import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from doc_agent.config import Settings
from doc_agent.main import create_app
from doc_agent.storage.repository import connect
from doc_agent.storage.schema import apply_script

_EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))
# The global provider can be set once per process. In production amp-instrument installs it; here
# an in-memory one stands in, so app spans (HTTP, agent.turn, file.*) can be asserted.
trace.set_tracer_provider(_PROVIDER)

# The suite runs on SQLite by default. Set TEST_DATABASE_URL (and TEST_DATABASE_PASSWORD) to
# run all of it against a real SQL Server instead; the schema scripts are applied first.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
TEST_DATABASE_PASSWORD = os.environ.get("TEST_DATABASE_PASSWORD", "")
# agent/database/mssql: the scripts a DBA runs before the agent starts on SQL Server.
DATABASE_SCRIPTS = Path(__file__).resolve().parents[1] / "database" / "mssql"
API = "/api/v1"


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "llm_base_url": "https://llm.test/v1",
        "llm_api_key": SecretStr("sk-test"),
        "llm_chat_model": "chat-model",
        "llm_image_model": "image-model",
        "database_url": TEST_DATABASE_URL or f"sqlite:///{tmp_path / 'agent.db'}",
        "database_password": SecretStr(TEST_DATABASE_PASSWORD),
        "max_upload_mb": 1,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture(scope="session", autouse=True)
def _sql_server_schema() -> None:
    """Prepare the SQL Server under test exactly as a deployment would: with the scripts."""
    if not TEST_DATABASE_URL:
        return
    scripts = (("000_create_database.sql", "master"), ("001_create_schema.sql", None))
    for script, database in scripts:
        engine = connect(TEST_DATABASE_URL, TEST_DATABASE_PASSWORD, database=database)
        try:
            apply_script(engine, DATABASE_SCRIPTS / script)
        finally:
            engine.dispose()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def session_id(client: TestClient) -> str:
    response = client.post(f"{API}/sessions")
    assert response.status_code == 201
    return str(response.json()["id"])


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    _EXPORTER.clear()
    yield _EXPORTER
    _EXPORTER.clear()
