"""Builds LLM clients from settings, honouring a configurable base URL and auth header."""

from dataclasses import dataclass

import httpx
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI
from pydantic import SecretStr

from doc_agent.config import Settings

_AUTHORIZATION = "authorization"
_BEARER = "bearer"
# The OpenAI SDK refuses to start without a key. When the real credential travels in another
# header, the SDK gets this placeholder and the Authorization header it produces is removed.
_PLACEHOLDER_KEY = "unused-credential-in-custom-header"


@dataclass(frozen=True)
class AuthConfig:
    """How the credential is presented to the LLM endpoint."""

    api_key: str
    """Value given to the SDK's ``api_key``."""
    extra_headers: dict[str, str]
    """Headers added to every request; these override the SDK's own headers."""
    strip_authorization: bool
    """Remove the SDK's ``Authorization`` header before sending."""


def build_auth(settings: Settings) -> AuthConfig:
    """Resolve how the credential is sent.

    - ``Authorization: Bearer <key>``: the SDK sends the key itself. This is also what an
      unset scheme means on ``Authorization``.
    - ``Authorization: <scheme> <key>``: our header overrides the SDK's.
    - Any other header: the key goes in that header, raw unless a scheme is set, and the SDK's
      ``Authorization`` is removed.
    """
    key = settings.llm_api_key.get_secret_value()
    header = settings.llm_auth_header
    scheme = settings.llm_auth_scheme.strip()
    is_authorization = header.lower() == _AUTHORIZATION
    if is_authorization and scheme.lower() in ("", _BEARER):
        return AuthConfig(api_key=key, extra_headers={}, strip_authorization=False)
    value = f"{scheme} {key}" if scheme else key
    return AuthConfig(
        api_key=_PLACEHOLDER_KEY,
        extra_headers={header: value},
        strip_authorization=not is_authorization,
    )


def _strip_authorization(request: httpx.Request) -> None:
    request.headers.pop("Authorization", None)


async def _strip_authorization_async(request: httpx.Request) -> None:
    _strip_authorization(request)


def _sync_http_client(auth: AuthConfig) -> httpx.Client | None:
    if not auth.strip_authorization:
        return None
    return httpx.Client(event_hooks={"request": [_strip_authorization]})


def _async_http_client(auth: AuthConfig) -> httpx.AsyncClient | None:
    if not auth.strip_authorization:
        return None
    return httpx.AsyncClient(event_hooks={"request": [_strip_authorization_async]})


def api_version_query(settings: Settings) -> dict[str, str] | None:
    """``api-version`` query parameter for classic Azure OpenAI endpoints, when configured."""
    return {"api-version": settings.llm_api_version} if settings.llm_api_version else None


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """Chat model used by the agent graph (tool calling, vision, streaming)."""
    auth = build_auth(settings)
    return ChatOpenAI(
        model=settings.llm_chat_model,
        base_url=settings.llm_base_url,
        api_key=SecretStr(auth.api_key),
        default_headers=auth.extra_headers or None,
        default_query=api_version_query(settings),
        http_client=_sync_http_client(auth),
        http_async_client=_async_http_client(auth),
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
        stream_usage=True,
    )


def build_openai_client(settings: Settings) -> AsyncOpenAI:
    """Raw OpenAI client for endpoints LangChain does not wrap, such as ``images.edit``."""
    auth = build_auth(settings)
    return AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=auth.api_key,
        default_headers=auth.extra_headers or None,
        default_query=api_version_query(settings),
        http_client=_async_http_client(auth),
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
    )
