"""SQLAlchemy tables for sessions, files, file versions, file bytes and conversation state.

On SQL Server these are created ahead of time by ``database/mssql/001_create_schema.sql`` (in the
agent directory); keep the two in step (``tests/test_storage.py`` checks they match). Text columns
are Unicode (NVARCHAR) because the driver sends strings as NVARCHAR, and a VARCHAR key column
compared with an NVARCHAR parameter cannot be seeked.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    VARBINARY,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Table,
    Unicode,
    UnicodeText,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# LangGraph ids (thread, checkpoint, task) are UUID strings; 64 leaves room to spare.
_ID = Unicode(64)
# Empty for the root graph; a subgraph path otherwise. Sized so both checkpoint primary keys
# stay under SQL Server's 900-byte limit for a clustered index key.
_NAMESPACE = Unicode(200)
# VARBINARY(MAX) on SQL Server; SQLAlchemy's default there is the deprecated IMAGE type.
_BYTES = LargeBinary().with_variant(VARBINARY(), "mssql")


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all tables."""


class ChatSessionRow(Base):
    """A conversation; files are scoped to it."""

    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(Unicode(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    files: Mapped[list["FileRow"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class FileRow(Base):
    """A logical file; its content lives in one or more versions."""

    __tablename__ = "files"

    id: Mapped[str] = mapped_column(Unicode(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(Unicode(255))
    kind: Mapped[str] = mapped_column(Unicode(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    session: Mapped[ChatSessionRow] = relationship(back_populates="files")
    versions: Mapped[list["FileVersionRow"]] = relationship(
        back_populates="file",
        cascade="all, delete-orphan",
        order_by="FileVersionRow.version",
    )


class FileVersionRow(Base):
    """One immutable revision of a file. Edits always add a new row."""

    __tablename__ = "file_versions"
    __table_args__ = (UniqueConstraint("file_id", "version", name="uq_file_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    blob_key: Mapped[str] = mapped_column(Unicode(32))
    mime: Mapped[str] = mapped_column(Unicode(127))
    extension: Mapped[str] = mapped_column(Unicode(16))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Unicode(64))
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[str] = mapped_column(Unicode(16))
    note: Mapped[str | None] = mapped_column(Unicode(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    file: Mapped[FileRow] = relationship(back_populates="versions")


# The bytes of a file version, addressed by an opaque server-generated key.
file_blobs = Table(
    "file_blobs",
    Base.metadata,
    Column("blob_key", Unicode(32), primary_key=True),
    Column("data", _BYTES, nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
    ),
)

# One row per LangGraph checkpoint: the conversation state after a step.
checkpoints = Table(
    "checkpoints",
    Base.metadata,
    Column("thread_id", _ID, primary_key=True),
    Column("checkpoint_ns", _NAMESPACE, primary_key=True),
    Column("checkpoint_id", _ID, primary_key=True),
    Column("parent_checkpoint_id", _ID, nullable=True),
    Column("type", Unicode(64), nullable=False),
    Column("checkpoint", _BYTES, nullable=False),
    Column("metadata", UnicodeText, nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
    ),
)

# Writes of a step that has not been folded into a checkpoint yet.
checkpoint_writes = Table(
    "checkpoint_writes",
    Base.metadata,
    Column("thread_id", _ID, primary_key=True),
    Column("checkpoint_ns", _NAMESPACE, primary_key=True),
    Column("checkpoint_id", _ID, primary_key=True),
    Column("task_id", _ID, primary_key=True),
    Column("idx", Integer, primary_key=True, autoincrement=False),
    Column("task_path", UnicodeText, nullable=False),
    Column("channel", Unicode(255), nullable=False),
    Column("type", Unicode(64), nullable=False),
    Column("value", _BYTES, nullable=True),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
    ),
)
