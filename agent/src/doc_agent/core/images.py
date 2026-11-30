"""Shows images requested via ``view_image`` to the model.

Chat Completions tool results can only carry text, so after the tool results of a step this
middleware adds a user message holding the image. The image is added only to the outgoing
model request; the stored conversation keeps the small tool artifact, not the pixels.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage

from doc_agent.services.files import FileService
from doc_agent.tools.image_ops import to_vision_data_url
from doc_agent.tools.registry import ToolArtifact

ModelHandler = Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]


class ImageAttachmentMiddleware(AgentMiddleware[Any, Any]):
    """Attaches viewed images to model requests in the current turn."""

    def __init__(self, files: FileService, session_id: str) -> None:
        super().__init__()
        self._files = files
        self._session_id = session_id

    async def awrap_model_call(
        self, request: ModelRequest[Any], handler: ModelHandler
    ) -> ModelResponse[Any] | AIMessage:
        messages = await asyncio.to_thread(self.with_images, request.messages)
        return await handler(request.override(messages=messages))

    def with_images(self, messages: Sequence[AnyMessage]) -> list[AnyMessage]:
        """Copy of ``messages`` with an image message after each block of tool results that
        includes a ``view_image`` call, limited to the turn that started with the last user
        message."""
        turn_start = _last_user_message_index(messages)
        result: list[AnyMessage] = []
        pending: list[ToolArtifact] = []
        for index, message in enumerate(messages):
            result.append(message)
            if index <= turn_start or not isinstance(message, ToolMessage):
                continue
            artifact = _view_image_artifact(message)
            if artifact is not None:
                pending.append(artifact)
            block_ends = index + 1 == len(messages) or not isinstance(
                messages[index + 1], ToolMessage
            )
            if block_ends and pending:
                result.append(self._image_message(pending))
                pending = []
        return result

    def _image_message(self, artifacts: list[ToolArtifact]) -> HumanMessage:
        content: list[str | dict[str, Any]] = []
        for artifact in artifacts:
            data = self._files.read_in_session(
                self._session_id, artifact["file_id"], artifact["version"]
            )
            content.append(
                {
                    "type": "text",
                    "text": f"Image {data.file.name!r} version {data.version.version} "
                    "(attached because you called view_image):",
                }
            )
            content.append(
                {"type": "image_url", "image_url": {"url": to_vision_data_url(data.data)}}
            )
        return HumanMessage(content=content)


def _last_user_message_index(messages: Sequence[AnyMessage]) -> int:
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            return index
    return -1


def _view_image_artifact(message: ToolMessage) -> ToolArtifact | None:
    artifact = message.artifact
    if isinstance(artifact, dict) and artifact.get("kind") == "view_image":
        return ToolArtifact(
            kind="view_image", file_id=str(artifact["file_id"]), version=int(artifact["version"])
        )
    return None
