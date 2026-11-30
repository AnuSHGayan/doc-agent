"""Runs one chat turn through the LangGraph agent and turns its stream into chat events."""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from openai import AsyncOpenAI

from doc_agent.core.images import ImageAttachmentMiddleware
from doc_agent.core.prompts import system_prompt
from doc_agent.domain import StoredFile
from doc_agent.errors import SessionBusyError
from doc_agent.services.files import FileService
from doc_agent.tools.reading import describe_files
from doc_agent.tools.registry import ToolContext, build_tools

logger = logging.getLogger(__name__)

_MODEL_NODE = "model"
_TOOL_SUMMARY_CHARS = 300


# ---- events ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class TokenEvent:
    """A piece of assistant text."""

    text: str


@dataclass(frozen=True)
class ToolStartEvent:
    """The model called a tool."""

    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolEndEvent:
    """A tool finished."""

    id: str
    name: str
    ok: bool
    summary: str


@dataclass(frozen=True)
class FileVersionEvent:
    """A tool created a file or a new version of one."""

    file: StoredFile


ChatEvent = TokenEvent | ToolStartEvent | ToolEndEvent | FileVersionEvent


@dataclass(frozen=True)
class ChatMessage:
    """A user or assistant message in the history."""

    id: str
    role: str
    text: str


# ---- service ---------------------------------------------------------------------------------


class ChatService:
    """Builds a session-bound agent per turn; conversation state lives in the checkpointer."""

    def __init__(
        self,
        *,
        files: FileService,
        model: BaseChatModel,
        image_client: AsyncOpenAI,
        image_model: str,
        checkpointer: BaseCheckpointSaver[Any],
        max_steps: int,
    ) -> None:
        self._files = files
        self._model = model
        self._image_client = image_client
        self._image_model = image_model
        self._checkpointer = checkpointer
        self._max_steps = max_steps
        self._active: set[str] = set()

    def reserve(self, session_id: str) -> None:
        """Mark the session busy. Raises :class:`SessionBusyError` if a turn is running."""
        if session_id in self._active:
            raise SessionBusyError("a reply is already in progress for this chat")
        self._active.add(session_id)

    def release(self, session_id: str) -> None:
        """Mark the session free again."""
        self._active.discard(session_id)

    async def stream_turn(self, session_id: str, text: str) -> AsyncIterator[ChatEvent]:
        """Run one user turn and yield events as they happen.

        Call :meth:`reserve` first and :meth:`release` when the stream is finished.
        """
        agent = await self._agent_for(session_id)
        stream = agent.astream(
            {"messages": [HumanMessage(content=text)]},
            self._config(session_id),
            stream_mode=["messages", "updates"],
        )
        async for item in stream:
            # With a list of stream modes, LangGraph yields (mode, payload) pairs.
            mode, chunk = cast(tuple[str, Any], item)
            if mode == "messages":
                token = _token(chunk)
                if token:
                    yield TokenEvent(token)
                continue
            for event in await self._events_from_update(chunk):
                yield event

    async def history(self, session_id: str) -> list[ChatMessage]:
        """User and assistant messages of the session, oldest first. Empty for a new chat."""
        saved = await self._checkpointer.aget_tuple(self._config(session_id))
        if saved is None:
            return []
        messages: list[AnyMessage] = saved.checkpoint["channel_values"].get("messages", [])
        result = []
        for message in messages:
            if isinstance(message, HumanMessage) and message.text:
                result.append(ChatMessage(id=message.id or "", role="user", text=message.text))
            elif isinstance(message, AIMessage) and message.text:
                result.append(ChatMessage(id=message.id or "", role="assistant", text=message.text))
        return result

    async def _agent_for(self, session_id: str) -> CompiledStateGraph[Any, Any, Any, Any]:
        files = await asyncio.to_thread(self._files.list_files, session_id)
        ctx = ToolContext(
            session_id=session_id,
            files=self._files,
            image_client=self._image_client,
            image_model=self._image_model,
        )
        return create_agent(
            self._model,
            tools=build_tools(ctx),
            system_prompt=system_prompt(describe_files(files)),
            middleware=[
                ImageAttachmentMiddleware(self._files, session_id),
                ModelCallLimitMiddleware(run_limit=self._max_steps, exit_behavior="end"),
            ],
            checkpointer=self._checkpointer,
            name="doc_agent",
        )

    def _config(self, session_id: str) -> RunnableConfig:
        # Each step is a model call plus a tool call, and middleware adds nodes; the model-call
        # limit above is the real cap, this only guards against runaway graphs.
        return {
            "configurable": {"thread_id": session_id},
            "recursion_limit": self._max_steps * 6 + 10,
            "run_name": "chat_turn",
        }

    async def _events_from_update(self, chunk: dict[str, Any]) -> list[ChatEvent]:
        events: list[ChatEvent] = []
        for update in chunk.values():
            if not isinstance(update, dict):
                continue
            for message in update.get("messages", []):
                if isinstance(message, AIMessage):
                    events.extend(
                        ToolStartEvent(id=call["id"] or "", name=call["name"], args=call["args"])
                        for call in message.tool_calls
                    )
                elif isinstance(message, ToolMessage):
                    events.extend(await self._tool_events(message))
        return events

    async def _tool_events(self, message: ToolMessage) -> list[ChatEvent]:
        text = message.text
        ok = message.status != "error" and not text.startswith("Error:")
        events: list[ChatEvent] = [
            ToolEndEvent(
                id=message.tool_call_id,
                name=message.name or "",
                ok=ok,
                summary=text[:_TOOL_SUMMARY_CHARS],
            )
        ]
        artifact = message.artifact
        if isinstance(artifact, dict) and artifact.get("kind") == "file_version":
            stored = await asyncio.to_thread(self._files.get_file, str(artifact["file_id"]))
            events.append(FileVersionEvent(stored))
        return events


def _token(chunk: tuple[Any, dict[str, Any]]) -> str:
    # Streaming models yield AIMessageChunks; a non-streaming model yields one whole AIMessage
    # (LangGraph does not repeat it after streamed chunks, so both are safe to forward).
    message, metadata = chunk
    if metadata.get("langgraph_node") != _MODEL_NODE or not isinstance(message, AIMessage):
        return ""
    return message.text
