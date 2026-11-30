"""Chat endpoints: history, and a streamed (Server-Sent Events) reply per user message."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import openai
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from opentelemetry import context as otel_context
from opentelemetry.trace import Span, Status, StatusCode
from pydantic import Field

from doc_agent.api.deps import ChatServiceDep, RepositoryDep
from doc_agent.api.schemas import ApiModel, ErrorOut, FileOut
from doc_agent.core.chat import (
    ChatEvent,
    ChatService,
    FileVersionEvent,
    TokenEvent,
    ToolEndEvent,
    ToolStartEvent,
)
from doc_agent.errors import DocAgentError
from doc_agent.telemetry import current_trace_id, tracer

router = APIRouter(tags=["chat"])
logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 20_000


class SendMessageIn(ApiModel):
    """A user message."""

    text: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatMessageOut(ApiModel):
    """A message in the chat history."""

    id: str
    role: str
    text: str


@router.get("/sessions/{session_id}/messages", responses={404: {"model": ErrorOut}})
async def list_messages(
    session_id: str, repo: RepositoryDep, chat: ChatServiceDep
) -> list[ChatMessageOut]:
    """User and assistant messages, oldest first."""
    await asyncio.to_thread(repo.get_session, session_id)
    return [
        ChatMessageOut(id=m.id, role=m.role, text=m.text) for m in await chat.history(session_id)
    ]


@router.post(
    "/sessions/{session_id}/messages",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}},
        404: {"model": ErrorOut},
        409: {"model": ErrorOut},
    },
)
async def send_message(
    session_id: str, body: SendMessageIn, repo: RepositoryDep, chat: ChatServiceDep
) -> StreamingResponse:
    """Send a message and stream the reply.

    Events: ``token`` {text}, ``tool_start`` {id, name, args}, ``tool_end`` {id, name, ok,
    summary}, ``file_version`` {file}, ``error`` {detail}, and finally ``done`` {traceId}.
    """
    await asyncio.to_thread(repo.get_session, session_id)
    chat.reserve(session_id)
    return StreamingResponse(
        _stream(chat, session_id, body.text, otel_context.get_current()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _stream(
    chat: ChatService, session_id: str, text: str, parent: otel_context.Context
) -> AsyncIterator[str]:
    try:
        with tracer().start_as_current_span(
            "agent.turn", context=parent, record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attribute("session.id", session_id)
            trace_id = current_trace_id()
            try:
                async for event in chat.stream_turn(session_id, text):
                    yield _encode(event)
            except openai.APIError as exc:
                _mark_failed(span, exc)
                logger.warning("LLM endpoint error session=%s error=%r", session_id, exc)
                yield _sse("error", {"detail": _llm_error_detail(exc)})
            except DocAgentError as exc:
                _mark_failed(span, exc)
                yield _sse("error", {"detail": str(exc)})
            except Exception as exc:
                _mark_failed(span, exc)
                logger.exception("Chat turn failed session=%s", session_id)
                yield _sse("error", {"detail": "The assistant hit an internal error."})
        yield _sse("done", {"traceId": trace_id})
    finally:
        chat.release(session_id)


def _mark_failed(span: Span, exc: BaseException) -> None:
    span.record_exception(exc)
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))


def _llm_error_detail(exc: openai.APIError) -> str:
    if isinstance(exc, openai.AuthenticationError):
        return "The model endpoint rejected the credentials. Check LLM_API_KEY and auth settings."
    if isinstance(exc, openai.APIConnectionError):
        return "The model endpoint could not be reached. Check LLM_BASE_URL."
    if isinstance(exc, openai.RateLimitError):
        return "The model endpoint is rate limiting requests. Try again shortly."
    return f"The model endpoint returned an error ({type(exc).__name__})."


def _encode(event: ChatEvent) -> str:
    if isinstance(event, TokenEvent):
        return _sse("token", {"text": event.text})
    if isinstance(event, ToolStartEvent):
        return _sse("tool_start", {"id": event.id, "name": event.name, "args": event.args})
    if isinstance(event, ToolEndEvent):
        return _sse(
            "tool_end",
            {"id": event.id, "name": event.name, "ok": event.ok, "summary": event.summary},
        )
    return _sse("file_version", {"file": _file_json(event)})


def _file_json(event: FileVersionEvent) -> dict[str, Any]:
    return FileOut.of(event.file).model_dump(mode="json", by_alias=True)


def _sse(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, default=str)}\n\n"
