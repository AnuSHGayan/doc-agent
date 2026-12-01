"""Checks the exact auth headers sent to the LLM endpoint for each configuration."""

from pathlib import Path

import httpx
import pytest
import respx
from langchain_core.messages import HumanMessage

from doc_agent.llm.client import build_auth, build_chat_model, build_openai_client
from tests.conftest import make_settings

_COMPLETION = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "created": 0,
    "model": "chat-model",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hi"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


def test_default_bearer_uses_sdk_key(tmp_path: Path) -> None:
    auth = build_auth(make_settings(tmp_path))

    assert auth.api_key == "sk-test"
    assert auth.extra_headers == {}
    assert auth.strip_authorization is False


def test_custom_header_moves_key_out_of_sdk(tmp_path: Path) -> None:
    auth = build_auth(make_settings(tmp_path, llm_auth_header="api-key", llm_auth_scheme=""))

    assert auth.api_key != "sk-test"
    assert auth.extra_headers == {"api-key": "sk-test"}
    assert auth.strip_authorization is True


def test_explicit_bearer_on_authorization_uses_sdk_key(tmp_path: Path) -> None:
    auth = build_auth(make_settings(tmp_path, llm_auth_scheme="Bearer"))

    assert auth.api_key == "sk-test"
    assert auth.extra_headers == {}
    assert auth.strip_authorization is False


def test_custom_header_without_scheme_sends_raw_key(tmp_path: Path) -> None:
    auth = build_auth(make_settings(tmp_path, llm_auth_header="API-Key"))

    assert auth.extra_headers == {"API-Key": "sk-test"}
    assert auth.strip_authorization is True


def test_custom_header_keeps_explicit_scheme(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, llm_auth_header="X-Gateway-Auth", llm_auth_scheme="Bearer")

    auth = build_auth(settings)

    assert auth.extra_headers == {"X-Gateway-Auth": "Bearer sk-test"}
    assert auth.strip_authorization is True


def test_custom_scheme_on_authorization_header(tmp_path: Path) -> None:
    auth = build_auth(make_settings(tmp_path, llm_auth_scheme="Token"))

    assert auth.extra_headers == {"Authorization": "Token sk-test"}
    assert auth.strip_authorization is False


@respx.mock
def test_chat_model_sends_bearer_to_configured_base_url(tmp_path: Path) -> None:
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_COMPLETION)
    )

    reply = build_chat_model(make_settings(tmp_path)).invoke([HumanMessage("hello")])

    assert reply.content == "hi"
    sent = route.calls.last.request
    assert sent.headers["authorization"] == "Bearer sk-test"
    assert '"model":"chat-model"' in sent.content.decode().replace(" ", "")


@respx.mock
def test_chat_model_with_custom_header_sends_no_authorization(tmp_path: Path) -> None:
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_COMPLETION)
    )
    settings = make_settings(tmp_path, llm_auth_header="api-key", llm_auth_scheme="")

    build_chat_model(settings).invoke([HumanMessage("hello")])

    sent = route.calls.last.request
    assert sent.headers["api-key"] == "sk-test"
    assert "authorization" not in sent.headers


@respx.mock
def test_chat_model_with_am_proxy_header_sends_raw_key(tmp_path: Path) -> None:
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_COMPLETION)
    )

    settings = make_settings(tmp_path, llm_auth_header="API-Key")

    build_chat_model(settings).invoke([HumanMessage("hi")])

    sent = route.calls.last.request
    assert sent.headers["api-key"] == "sk-test"
    assert "authorization" not in sent.headers


@respx.mock
def test_chat_model_with_custom_scheme_overrides_bearer(tmp_path: Path) -> None:
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_COMPLETION)
    )

    build_chat_model(make_settings(tmp_path, llm_auth_scheme="Token")).invoke([HumanMessage("hi")])

    assert route.calls.last.request.headers["authorization"] == "Token sk-test"


@pytest.mark.asyncio
@respx.mock
async def test_openai_client_with_custom_header_sends_no_authorization(tmp_path: Path) -> None:
    route = respx.get("https://llm.test/v1/models").mock(
        return_value=httpx.Response(200, json={"object": "list", "data": []})
    )
    settings = make_settings(tmp_path, llm_auth_header="api-key", llm_auth_scheme="")

    await build_openai_client(settings).models.list()

    sent = route.calls.last.request
    assert sent.headers["api-key"] == "sk-test"
    assert "authorization" not in sent.headers


@respx.mock
def test_chat_model_sends_api_version_query_param_when_set(tmp_path: Path) -> None:
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_COMPLETION)
    )
    settings = make_settings(tmp_path, llm_api_version=" 2024-12-01-preview ")

    build_chat_model(settings).invoke([HumanMessage("hello")])

    assert route.calls.last.request.url.params["api-version"] == "2024-12-01-preview"


@respx.mock
def test_chat_model_omits_api_version_query_param_by_default(tmp_path: Path) -> None:
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=_COMPLETION)
    )

    build_chat_model(make_settings(tmp_path)).invoke([HumanMessage("hello")])

    assert "api-version" not in route.calls.last.request.url.params


@pytest.mark.asyncio
@respx.mock
async def test_openai_client_sends_api_version_query_param_when_set(tmp_path: Path) -> None:
    route = respx.get("https://llm.test/v1/models").mock(
        return_value=httpx.Response(200, json={"object": "list", "data": []})
    )
    settings = make_settings(tmp_path, llm_api_version="2024-12-01-preview")

    await build_openai_client(settings).models.list()

    assert route.calls.last.request.url.params["api-version"] == "2024-12-01-preview"
