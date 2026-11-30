"""The agent's tools, bound to one chat session.

Tools return ``(content, artifact)``. The content is what the model reads. The artifact is a
small :class:`ToolArtifact` dict used by the server: ``file_version`` tells the chat stream that
a file changed, and ``view_image`` tells the image middleware which image to show the model.
"""

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import wraps
from typing import Literal, TypedDict

import openai
from langchain_core.tools import BaseTool, StructuredTool
from openai import AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError

from doc_agent.domain import FileKind, StoredFile
from doc_agent.errors import DocAgentError
from doc_agent.services.files import FileService, VersionContent
from doc_agent.tools import docx_ops, image_ops, pptx_ops, text_ops, xlsx_ops
from doc_agent.tools.reading import describe_files, format_page, page_of

logger = logging.getLogger(__name__)

_MAX_INSTRUCTION_NOTE = 300


class ToolArtifact(TypedDict):
    """Server-side result of a tool call (never shown to the model)."""

    kind: Literal["file_version", "view_image"]
    file_id: str
    version: int


ToolResult = tuple[str, ToolArtifact | None]


@dataclass(frozen=True)
class ToolContext:
    """Everything the tools need for one session."""

    session_id: str
    files: FileService
    image_client: AsyncOpenAI
    image_model: str


# ---- argument schemas ------------------------------------------------------------------------

_VERSION_DESCRIPTION = "Version to use; omit for the latest"


class NoArgs(BaseModel):
    """No arguments."""


class ReadDocumentArgs(BaseModel):
    """Arguments for read_document."""

    file_id: str
    page: int = Field(default=1, ge=1, description="1-based page to read")
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class ViewImageArgs(BaseModel):
    """Arguments for view_image."""

    file_id: str
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class EditImageArgs(BaseModel):
    """Arguments for edit_image."""

    file_id: str
    instruction: str = Field(min_length=1, description="What to change, in plain language")
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class TransformImageArgs(BaseModel):
    """Arguments for transform_image."""

    file_id: str
    operations: list[image_ops.ImageOp] = Field(min_length=1)
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class EditDocxArgs(BaseModel):
    """Arguments for edit_docx."""

    file_id: str
    operations: list[docx_ops.DocxOp] = Field(min_length=1)
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class EditXlsxArgs(BaseModel):
    """Arguments for edit_xlsx."""

    file_id: str
    operations: list[xlsx_ops.XlsxOp] = Field(min_length=1)
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class EditPptxArgs(BaseModel):
    """Arguments for edit_pptx."""

    file_id: str
    operations: list[pptx_ops.PptxOp] = Field(min_length=1)
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class EditTextArgs(BaseModel):
    """Arguments for edit_text."""

    file_id: str
    operations: list[text_ops.TextOp] = Field(min_length=1)
    version: int | None = Field(default=None, ge=1, description=_VERSION_DESCRIPTION)


class CreateDocumentArgs(BaseModel):
    """Arguments for create_document."""

    name: str = Field(min_length=1, max_length=150, description="File name without extension")
    format: text_ops.NewDocumentFormat
    content: str = Field(
        description="docx: light Markdown (#, ##, ###, '- ', '1. '); xlsx/csv: CSV text; "
        "md/txt: the text"
    )


# ---- error handling --------------------------------------------------------------------------


def _report_errors[**P](
    func: Callable[P, Awaitable[ToolResult]],
) -> Callable[P, Awaitable[ToolResult]]:
    """Turn expected failures into a message the model can act on, instead of aborting the turn."""

    @wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> ToolResult:
        try:
            return await func(*args, **kwargs)
        except (DocAgentError, ValueError) as exc:
            logger.info("Tool failed tool=%s error=%s", func.__name__, type(exc).__name__)
            return f"Error: {exc}", None
        except openai.APIError as exc:
            logger.warning("LLM endpoint call failed tool=%s error=%s", func.__name__, exc)
            return f"Error: the model endpoint rejected the request ({type(exc).__name__}).", None

    return wrapper


def _invalid_arguments(error: ValidationError) -> str:
    problems = "; ".join(
        f"{'.'.join(str(part) for part in e['loc'])}: {e['msg']}" for e in error.errors()
    )
    return f"Error: invalid arguments - {problems}"


# ---- tools -----------------------------------------------------------------------------------


class SessionTools:
    """Tool implementations for one session. File access is limited to that session."""

    def __init__(self, ctx: ToolContext) -> None:
        self._ctx = ctx

    async def _load(self, file_id: str, version: int | None, kind: FileKind) -> VersionContent:
        content = await asyncio.to_thread(
            self._ctx.files.read_in_session, self._ctx.session_id, file_id, version
        )
        if content.file.kind is not kind:
            raise ValueError(f"file {content.file.name!r} is {content.file.kind}, not {kind}")
        return content

    async def _save(self, content: VersionContent, data: bytes, note: str) -> ToolResult:
        stored: StoredFile = await asyncio.to_thread(
            self._ctx.files.save_version, self._ctx.session_id, content.file.id, data, note
        )
        latest = stored.latest
        artifact = ToolArtifact(kind="file_version", file_id=stored.id, version=latest.version)
        return (
            f"Saved {stored.name!r} as version {latest.version} "
            f"(edited from version {content.version.version}): {note}",
            artifact,
        )

    @_report_errors
    async def list_files(self) -> ToolResult:
        files = await asyncio.to_thread(self._ctx.files.list_files, self._ctx.session_id)
        return describe_files(files), None

    @_report_errors
    async def read_document(
        self, file_id: str, page: int = 1, version: int | None = None
    ) -> ToolResult:
        content = await asyncio.to_thread(
            self._ctx.files.read_in_session, self._ctx.session_id, file_id, version
        )
        paged = await asyncio.to_thread(page_of, content, page)
        return format_page(content, paged), None

    @_report_errors
    async def view_image(self, file_id: str, version: int | None = None) -> ToolResult:
        content = await self._load(file_id, version, FileKind.IMAGE)
        artifact = ToolArtifact(kind="view_image", file_id=file_id, version=content.version.version)
        return (
            f"Image {content.file.name!r} version {content.version.version} is attached in the "
            "next message for you to look at.",
            artifact,
        )

    @_report_errors
    async def edit_image(
        self, file_id: str, instruction: str, version: int | None = None
    ) -> ToolResult:
        content = await self._load(file_id, version, FileKind.IMAGE)
        response = await self._ctx.image_client.images.edit(
            model=self._ctx.image_model,
            image=(content.download_name, content.data, content.version.mime),
            prompt=instruction,
        )
        encoded = response.data[0].b64_json if response.data else None
        if not encoded:
            raise ValueError("the image model returned no inline image data")
        note = f"AI edit: {instruction[:_MAX_INSTRUCTION_NOTE]}"
        return await self._save(content, base64.b64decode(encoded), note)

    @_report_errors
    async def transform_image(
        self, file_id: str, operations: list[image_ops.ImageOp], version: int | None = None
    ) -> ToolResult:
        content = await self._load(file_id, version, FileKind.IMAGE)
        data = await asyncio.to_thread(image_ops.apply_image_ops, content.data, operations)
        return await self._save(content, data, ", ".join(op.op for op in operations))

    @_report_errors
    async def edit_docx(
        self, file_id: str, operations: list[docx_ops.DocxOp], version: int | None = None
    ) -> ToolResult:
        content = await self._load(file_id, version, FileKind.DOCX)
        data, summary = await asyncio.to_thread(docx_ops.apply_docx_ops, content.data, operations)
        return await self._save(content, data, summary)

    @_report_errors
    async def edit_xlsx(
        self, file_id: str, operations: list[xlsx_ops.XlsxOp], version: int | None = None
    ) -> ToolResult:
        content = await self._load(file_id, version, FileKind.XLSX)
        data, summary = await asyncio.to_thread(xlsx_ops.apply_xlsx_ops, content.data, operations)
        return await self._save(content, data, summary)

    @_report_errors
    async def edit_pptx(
        self, file_id: str, operations: list[pptx_ops.PptxOp], version: int | None = None
    ) -> ToolResult:
        content = await self._load(file_id, version, FileKind.PPTX)
        data, summary = await asyncio.to_thread(pptx_ops.apply_pptx_ops, content.data, operations)
        return await self._save(content, data, summary)

    @_report_errors
    async def edit_text(
        self, file_id: str, operations: list[text_ops.TextOp], version: int | None = None
    ) -> ToolResult:
        content = await self._load(file_id, version, FileKind.TEXT)
        data, summary = await asyncio.to_thread(text_ops.apply_text_ops, content.data, operations)
        return await self._save(content, data, summary)

    @_report_errors
    async def create_document(
        self, name: str, format: text_ops.NewDocumentFormat, content: str
    ) -> ToolResult:
        data = await asyncio.to_thread(text_ops.build_document, format, content)
        stored: StoredFile = await asyncio.to_thread(
            self._ctx.files.create_file,
            self._ctx.session_id,
            f"{name}.{format}",
            data,
            "created by the assistant",
        )
        artifact = ToolArtifact(kind="file_version", file_id=stored.id, version=1)
        return f"Created {stored.name!r} (id={stored.id}).", artifact


def build_tools(ctx: ToolContext) -> list[BaseTool]:
    """LangChain tools bound to ``ctx.session_id``."""
    impl = SessionTools(ctx)
    specs: list[tuple[Callable[..., Awaitable[ToolResult]], type[BaseModel], str]] = [
        (impl.list_files, NoArgs, "List the files in this chat with their ids and versions."),
        (
            impl.read_document,
            ReadDocumentArgs,
            "Read one page of a PDF, Word, Excel, PowerPoint or text file. Word pages list "
            "paragraphs as '[index] (style) text'; Excel pages show row numbers and column "
            "letters. Read further pages when the answer may be elsewhere.",
        ),
        (
            impl.view_image,
            ViewImageArgs,
            "Look at an image file. Use before answering questions about an image's content.",
        ),
        (
            impl.edit_image,
            EditImageArgs,
            "Edit an image with the AI image model from a plain-language instruction (change "
            "colours, add or remove objects, change style). Saves a new version.",
        ),
        (
            impl.transform_image,
            TransformImageArgs,
            "Exact image operations: resize, crop, rotate, flip, grayscale, convert format. "
            "Prefer this over edit_image when the change is one of these. Saves a new version.",
        ),
        (
            impl.edit_docx,
            EditDocxArgs,
            "Edit a Word document: replace text, rewrite, insert or delete paragraphs. Indexes "
            "come from read_document and each operation sees the previous one's result. "
            "Saves a new version.",
        ),
        (
            impl.edit_xlsx,
            EditXlsxArgs,
            "Edit an Excel workbook: set cells (values or '=formulas'), append or delete rows, "
            "add or rename sheets. Saves a new version.",
        ),
        (
            impl.edit_pptx,
            EditPptxArgs,
            "Edit a PowerPoint deck: replace text or add a title-and-bullets slide. "
            "Saves a new version.",
        ),
        (
            impl.edit_text,
            EditTextArgs,
            "Edit a txt, md, csv or json file: replace text, append, or rewrite it entirely. "
            "Saves a new version.",
        ),
        (
            impl.create_document,
            CreateDocumentArgs,
            "Create a new file (docx, xlsx, md, txt, csv). Use it when asked for a new document, "
            "or to deliver edits to a PDF, which cannot be edited in place.",
        ),
    ]
    return [
        StructuredTool.from_function(
            coroutine=func,
            name=func.__name__,
            description=description,
            args_schema=schema,
            response_format="content_and_artifact",
            handle_validation_error=_invalid_arguments,
        )
        for func, schema, description in specs
    ]
