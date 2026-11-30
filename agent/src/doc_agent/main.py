"""App factory. Run with ``uvicorn doc_agent.main:create_app --factory``."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langchain_core.language_models import BaseChatModel
from openai import AsyncOpenAI

from doc_agent.api import chat, files, sessions
from doc_agent.api.schemas import API_PREFIX
from doc_agent.config import Settings
from doc_agent.core.chat import ChatService
from doc_agent.errors import (
    DocAgentError,
    FileTooLargeError,
    NotFoundError,
    SessionBusyError,
    UnsafeFileError,
    UnsupportedFileError,
)
from doc_agent.llm.client import build_chat_model, build_openai_client
from doc_agent.services.files import FileService
from doc_agent.storage.blob_store import SqlBlobStore
from doc_agent.storage.checkpoints import SqlCheckpointSaver
from doc_agent.storage.repository import Repository, create_db_engine
from doc_agent.telemetry import current_trace_id, instrument_app

TRACE_ID_HEADER = "X-Trace-Id"
# Multipart framing adds a little on top of the file itself.
_MULTIPART_OVERHEAD_BYTES = 64 * 1024

_ERROR_STATUS: dict[type[DocAgentError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    FileTooLargeError: status.HTTP_413_CONTENT_TOO_LARGE,
    UnsupportedFileError: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    UnsafeFileError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    SessionBusyError: status.HTTP_409_CONFLICT,
}

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    chat_model: BaseChatModel | None = None,
    image_client: AsyncOpenAI | None = None,
) -> FastAPI:
    """Build the API. Settings are read from the environment when not given.

    ``chat_model`` and ``image_client`` default to clients built from the LLM settings; tests
    pass fakes.
    """
    settings = settings or Settings()
    logging.basicConfig(level=settings.log_level.upper())
    model = chat_model or build_chat_model(settings)
    images = image_client or build_openai_client(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.chat_service = ChatService(
            files=app.state.file_service,
            model=model,
            image_client=images,
            image_model=settings.llm_image_model,
            checkpointer=SqlCheckpointSaver(app.state.engine),
            max_steps=settings.agent_max_steps,
        )
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="Document Agent", version="0.1.0", lifespan=lifespan)
    _wire_state(app, settings)
    _add_middleware(app, settings)
    _add_error_handlers(app)
    for router in (sessions.router, files.router, chat.router):
        app.include_router(router, prefix=API_PREFIX)
    app.add_api_route("/healthz", _healthz, methods=["GET"], include_in_schema=False)
    # Added last so the tracing middleware is outermost and wraps everything above.
    instrument_app(app)
    return app


def _wire_state(app: FastAPI, settings: Settings) -> None:
    if settings.uses_default_database:
        logger.warning(
            "DATABASE_URL is not set: data is stored in the local SQLite file %s. "
            "Local development only.",
            settings.database_url,
        )
    engine = create_db_engine(settings.database_url, settings.database_password.get_secret_value())
    repository = Repository(engine)
    app.state.settings = settings
    app.state.engine = engine
    app.state.repository = repository
    app.state.file_service = FileService(
        repository, SqlBlobStore(engine), settings.max_upload_bytes
    )


def _add_middleware(app: FastAPI, settings: Settings) -> None:
    max_body = settings.max_upload_bytes + _MULTIPART_OVERHEAD_BYTES

    @app.middleware("http")
    async def limit_body_and_tag_trace(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > max_body:
            response: Response = _error(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"file exceeds the {settings.max_upload_mb} MB limit",
            )
        else:
            response = await call_next(request)
        trace_id = current_trace_id()
        if trace_id is not None:
            response.headers[TRACE_ID_HEADER] = trace_id
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["content-type", "traceparent", "tracestate"],
        expose_headers=[TRACE_ID_HEADER, "content-disposition"],
    )


def _add_error_handlers(app: FastAPI) -> None:
    async def handle_domain_error(_request: Request, exc: Exception) -> Response:
        code = next(
            (code for cls, code in _ERROR_STATUS.items() if isinstance(exc, cls)),
            status.HTTP_400_BAD_REQUEST,
        )
        logger.info("Request rejected status=%d error=%s", code, type(exc).__name__)
        return _error(code, str(exc))

    app.add_exception_handler(DocAgentError, handle_domain_error)


def _error(code: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=code, content={"detail": detail})


def _healthz() -> dict[str, str]:
    return {"status": "ok"}
