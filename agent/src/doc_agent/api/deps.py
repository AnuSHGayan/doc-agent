"""FastAPI dependencies. Shared objects live on ``app.state``, created by the app factory."""

from typing import Annotated, cast

from fastapi import Depends, Request

from doc_agent.config import Settings
from doc_agent.core.chat import ChatService
from doc_agent.services.files import FileService
from doc_agent.storage.repository import Repository


def get_settings(request: Request) -> Settings:
    """Settings for this app instance."""
    return cast(Settings, request.app.state.settings)


def get_repository(request: Request) -> Repository:
    """Metadata repository."""
    return cast(Repository, request.app.state.repository)


def get_file_service(request: Request) -> FileService:
    """File use-cases."""
    return cast(FileService, request.app.state.file_service)


def get_chat_service(request: Request) -> ChatService:
    """Chat turns and history."""
    return cast(ChatService, request.app.state.chat_service)


SettingsDep = Annotated[Settings, Depends(get_settings)]
RepositoryDep = Annotated[Repository, Depends(get_repository)]
FileServiceDep = Annotated[FileService, Depends(get_file_service)]
ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
