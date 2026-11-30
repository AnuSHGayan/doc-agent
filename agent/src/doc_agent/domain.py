"""Domain types shared by the API, services and (later) the agent tools."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class FileKind(StrEnum):
    """Supported file families. Each maps to one reader/editor implementation."""

    IMAGE = "image"
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    TEXT = "text"


class Author(StrEnum):
    """Who created a file version."""

    USER = "user"
    AGENT = "agent"


@dataclass(frozen=True)
class ChatSession:
    """A conversation."""

    id: str
    created_at: datetime


@dataclass(frozen=True)
class FileVersion:
    """One immutable revision of a file."""

    file_id: str
    version: int
    blob_key: str
    mime: str
    extension: str
    size_bytes: int
    sha256: str
    page_count: int | None
    created_by: Author
    note: str | None
    created_at: datetime


@dataclass(frozen=True)
class StoredFile:
    """A logical file with all of its versions, oldest first."""

    id: str
    session_id: str
    name: str
    kind: FileKind
    created_at: datetime
    versions: tuple[FileVersion, ...]

    @property
    def latest(self) -> FileVersion:
        """The newest version. Every stored file has at least one."""
        return self.versions[-1]

    def version_named(self, version: int) -> FileVersion | None:
        """The given version, or ``None`` if it does not exist."""
        return next((v for v in self.versions if v.version == version), None)


@dataclass(frozen=True)
class NewVersion:
    """Content metadata for a version about to be stored."""

    blob_key: str
    mime: str
    extension: str
    size_bytes: int
    sha256: str
    page_count: int | None
    created_by: Author
    note: str | None = None
