"""Response models. JSON uses camelCase."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from doc_agent.domain import Author, ChatSession, FileKind, FileVersion, StoredFile
from doc_agent.ingest.extract import Extracted

MAX_PREVIEW_CHARS_PER_PAGE = 20_000
# Every API route is mounted under this; /healthz is not.
API_PREFIX = "/api/v1"


class ApiModel(BaseModel):
    """Base model: camelCase aliases, immutable."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class SessionOut(ApiModel):
    """A chat session."""

    id: str
    created_at: datetime

    @classmethod
    def of(cls, session: ChatSession) -> "SessionOut":
        """Build from the domain object."""
        return cls(id=session.id, created_at=session.created_at)


class FileVersionOut(ApiModel):
    """One file version."""

    version: int
    mime: str
    extension: str
    size_bytes: int
    page_count: int | None
    created_by: Author
    note: str | None
    created_at: datetime
    content_url: str
    preview_url: str

    @classmethod
    def of(cls, version: FileVersion, session_id: str) -> "FileVersionOut":
        """Build from the domain object, including relative download/preview URLs."""
        base = (
            f"{API_PREFIX}/sessions/{session_id}/files/{version.file_id}/versions/{version.version}"
        )
        return cls(
            version=version.version,
            mime=version.mime,
            extension=version.extension,
            size_bytes=version.size_bytes,
            page_count=version.page_count,
            created_by=version.created_by,
            note=version.note,
            created_at=version.created_at,
            content_url=f"{base}/content",
            preview_url=f"{base}/preview",
        )


class FileOut(ApiModel):
    """A file with all of its versions, oldest first."""

    id: str
    session_id: str
    name: str
    kind: FileKind
    created_at: datetime
    latest_version: int
    versions: list[FileVersionOut]

    @classmethod
    def of(cls, stored: StoredFile) -> "FileOut":
        """Build from the domain object."""
        return cls(
            id=stored.id,
            session_id=stored.session_id,
            name=stored.name,
            kind=stored.kind,
            created_at=stored.created_at,
            latest_version=stored.latest.version,
            versions=[FileVersionOut.of(v, stored.session_id) for v in stored.versions],
        )


class PreviewPageOut(ApiModel):
    """Plain-text content of one page. Never HTML."""

    index: int
    title: str | None
    text: str
    truncated: bool


class PreviewOut(ApiModel):
    """Displayable content of a file version."""

    file_id: str
    version: int
    kind: FileKind
    page_count: int | None
    width: int | None
    height: int | None
    pages: list[PreviewPageOut]

    @classmethod
    def of(cls, file_id: str, version: int, kind: FileKind, extracted: Extracted) -> "PreviewOut":
        """Build from extraction output, truncating very long pages."""
        pages = [
            PreviewPageOut(
                index=p.index,
                title=p.title,
                text=p.text[:MAX_PREVIEW_CHARS_PER_PAGE],
                truncated=len(p.text) > MAX_PREVIEW_CHARS_PER_PAGE,
            )
            for p in extracted.pages
        ]
        return cls(
            file_id=file_id,
            version=version,
            kind=kind,
            page_count=extracted.page_count,
            width=extracted.width,
            height=extracted.height,
            pages=pages,
        )


class ErrorOut(ApiModel):
    """Error body."""

    detail: str
