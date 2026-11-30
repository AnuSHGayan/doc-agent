"""The real ChatOpenAI client against a mocked OpenAI-compatible streaming endpoint."""

import json
from pathlib import Path
from typing import Any

import httpx
import respx
from fastapi.testclient import TestClient

from doc_agent.main import create_app
from tests.conftest import API, make_settings

_URL = "https://llm.test/v1/chat/completions"


def _chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "chat-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def _stream(*chunks: dict[str, Any]) -> httpx.Response:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


_TOOL_CALL = _stream(
    _chunk(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_9",
                    "type": "function",
                    "function": {"name": "list_files", "arguments": ""},
                }
            ],
        }
    ),
    _chunk({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}),
    _chunk({}, finish="tool_calls"),
)
_ANSWER = _stream(
    _chunk({"role": "assistant", "content": "No files "}),
    _chunk({"content": "yet."}),
    _chunk({}, finish="stop"),
)


@respx.mock
def test_streamed_tool_call_then_streamed_answer(tmp_path: Path) -> None:
    route = respx.post(_URL).mock(side_effect=[_TOOL_CALL, _ANSWER])
    settings = make_settings(tmp_path, llm_auth_header="api-key", llm_auth_scheme="")

    with TestClient(create_app(settings)) as client:
        sid = client.post(f"{API}/sessions").json()["id"]
        body = client.post(f"{API}/sessions/{sid}/messages", json={"text": "files?"}).text

    events = [block.split("\n")[0].removeprefix("event: ") for block in body.strip().split("\n\n")]
    assert events == ["tool_start", "tool_end", "token", "token", "done"]
    assert '"text": "No files "' in body

    first = route.calls[0].request
    payload = json.loads(first.content)
    assert payload["model"] == "chat-model"
    assert payload["stream"] is True
    assert {t["function"]["name"] for t in payload["tools"]} >= {"read_document", "edit_docx"}
    assert first.headers["api-key"] == "sk-test"
    assert "authorization" not in first.headers
    second = json.loads(route.calls[1].request.content)
    assert second["messages"][-1] == {
        "role": "tool",
        "content": "No files have been uploaded yet.",
        "tool_call_id": "call_9",
    }
