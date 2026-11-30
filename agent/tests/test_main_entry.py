"""The doc-agent console script and the container entrypoint that chooses how to start it."""

import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import amp_instrumentation
import pytest
import uvicorn

from doc_agent import __main__ as entry
from tests.conftest import make_settings

ENTRYPOINT = Path(__file__).resolve().parents[1] / "docker-entrypoint.sh"
BOOTSTRAP = Path(amp_instrumentation.__file__).parent / "_bootstrap"


@pytest.mark.parametrize(("value", "port"), [(None, 8080), ("9090", 9090)])
def test_main_serves_on_server_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str | None, port: int
) -> None:
    overrides = {} if value is None else {"server_port": int(value)}
    monkeypatch.setattr(entry, "Settings", lambda: make_settings(tmp_path, **overrides))
    served: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: served.update(app=app, **kw))

    entry.main()

    assert served["host"] == "0.0.0.0"  # noqa: S104 - the container binds every interface
    assert served["port"] == port
    assert served["app"].title == "Document Agent"


def test_server_port_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SERVER_PORT", "8181")

    assert make_settings(tmp_path).server_port == 8181


def _run_entrypoint(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    # A stand-in doc-agent that reports how it was started; python is the real interpreter, so the
    # entrypoint finds the installed amp-instrumentation bootstrap.
    stub = tmp_path / "doc-agent"
    stub.write_text('#!/bin/sh\necho "doc-agent PYTHONPATH=${PYTHONPATH:-}"\n', encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    python_dir = Path(sys.executable).parent
    path = os.pathsep.join([str(tmp_path), str(python_dir), "/usr/bin", "/bin"])
    return subprocess.run(  # noqa: S603 - fixed script, test-controlled environment
        ["/bin/sh", str(ENTRYPOINT)],
        env={"PATH": path, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_amp_instrumentation_ships_the_bootstrap_the_entrypoint_uses() -> None:
    assert (BOOTSTRAP / "sitecustomize.py").is_file()


def test_entrypoint_loads_amp_instrumentation_when_agent_manager_is_configured(
    tmp_path: Path,
) -> None:
    result = _run_entrypoint(
        tmp_path, AMP_OTEL_ENDPOINT="https://amp.test", AMP_AGENT_API_KEY="k", PYTHONPATH="/x"
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"doc-agent PYTHONPATH={BOOTSTRAP}{os.pathsep}/x"


@pytest.mark.parametrize(
    "env", [{}, {"AMP_OTEL_ENDPOINT": "https://amp.test"}, {"AMP_AGENT_API_KEY": "k"}]
)
def test_entrypoint_runs_untraced_otherwise(tmp_path: Path, env: dict[str, str]) -> None:
    result = _run_entrypoint(tmp_path, **env)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "doc-agent PYTHONPATH="
