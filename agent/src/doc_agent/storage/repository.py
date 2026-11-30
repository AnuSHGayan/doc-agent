"""Metadata persistence. Returns immutable domain objects, never ORM rows."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, func, inspect, make_url, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from doc_agent.domain import Author, ChatSession, FileKind, FileVersion, NewVersion, StoredFile
from doc_agent.errors import NotFoundError, SchemaMissingError
from doc_agent.storage.models import Base, ChatSessionRow, FileRow, FileVersionRow

# Azure SQL and its gateways drop idle connections; recycle before that happens.
_POOL_RECYCLE_SECONDS = 1800
_SQLITE_MEMORY = ":memory:"


def connect(database_url: str, password: str = "", *, database: str | None = None) -> Engine:
    """An engine for ``database_url``; nothing is checked or created.

    ``password`` (kept out of the URL so it can come from a secret store) and ``database``
    replace the URL's own when given.
    """
    url = make_url(database_url)
    if password:
        url = url.set(password=password)
    if database:
        url = url.set(database=database)
    if url.get_backend_name() == "sqlite":
        _ensure_sqlite_folder(url.database)
        engine = create_engine(url, connect_args={"check_same_thread": False})
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
        return engine
    # A server may drop idle connections (failover, firewall timeouts): test before use.
    return create_engine(url, pool_pre_ping=True, pool_recycle=_POOL_RECYCLE_SECONDS)


def create_db_engine(database_url: str, password: str = "") -> Engine:
    """The agent's engine, with its tables in place.

    SQLite (local development and the unit tests) gets its tables created here. On SQL Server
    they are created ahead of time by ``database/mssql/001_create_schema.sql`` (the agent's
    login needs no DDL rights), so this only checks they exist.

    Raises :class:`SchemaMissingError` when a table is missing.
    """
    engine = connect(database_url, password)
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
        return engine
    missing = missing_tables(engine)
    if missing:
        engine.dispose()
        raise SchemaMissingError(
            f"database tables are missing: {', '.join(missing)}. "
            "Run database/mssql/001_create_schema.sql against the database first."
        )
    return engine


def missing_tables(engine: Engine) -> list[str]:
    """Names of the agent's tables that the database does not have, sorted."""
    return sorted(set(Base.metadata.tables) - set(inspect(engine).get_table_names()))


def _ensure_sqlite_folder(path: str | None) -> None:
    # SQLite creates the file but not its folder. No path, or ":memory:", is in-memory.
    if not path or path == _SQLITE_MEMORY:
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


class Repository:
    """CRUD for sessions, files and file versions."""

    def __init__(self, engine: Engine) -> None:
        self._sessions = sessionmaker(engine, expire_on_commit=False)

    @contextmanager
    def _tx(self) -> Iterator[Session]:
        with self._sessions.begin() as db:
            yield db

    def create_session(self) -> ChatSession:
        """Create and return a new chat session."""
        with self._tx() as db:
            row = ChatSessionRow(id=str(uuid.uuid4()))
            db.add(row)
            db.flush()
            return ChatSession(id=row.id, created_at=_utc(row.created_at))

    def get_session(self, session_id: str) -> ChatSession:
        """Return the session. Raises :class:`NotFoundError` if absent."""
        with self._tx() as db:
            row = db.get(ChatSessionRow, session_id)
            if row is None:
                raise NotFoundError(f"session {session_id} not found")
            return ChatSession(id=row.id, created_at=_utc(row.created_at))

    def add_file(self, session_id: str, name: str, kind: FileKind, first: NewVersion) -> StoredFile:
        """Create a file with version 1. Raises :class:`NotFoundError` if the session is absent."""
        with self._tx() as db:
            if db.get(ChatSessionRow, session_id) is None:
                raise NotFoundError(f"session {session_id} not found")
            row = FileRow(id=str(uuid.uuid4()), session_id=session_id, name=name, kind=kind)
            row.versions.append(_version_row(first, version=1))
            db.add(row)
            db.flush()
            return _to_file(row)

    def add_version(self, file_id: str, new: NewVersion) -> FileVersion:
        """Append the next version to a file. Raises :class:`NotFoundError` if absent."""
        with self._tx() as db:
            if db.get(FileRow, file_id) is None:
                raise NotFoundError(f"file {file_id} not found")
            current = db.scalar(
                select(func.max(FileVersionRow.version)).where(FileVersionRow.file_id == file_id)
            )
            row = _version_row(new, version=(current or 0) + 1)
            row.file_id = file_id
            db.add(row)
            db.flush()
            return _to_version(row)

    def get_file(self, file_id: str) -> StoredFile:
        """Return the file with its versions. Raises :class:`NotFoundError` if absent."""
        with self._tx() as db:
            row = db.scalar(
                select(FileRow).options(selectinload(FileRow.versions)).where(FileRow.id == file_id)
            )
            if row is None:
                raise NotFoundError(f"file {file_id} not found")
            return _to_file(row)

    def list_files(self, session_id: str) -> list[StoredFile]:
        """All files in a session, oldest first. Empty if the session has none."""
        with self._tx() as db:
            rows = db.scalars(
                select(FileRow)
                .options(selectinload(FileRow.versions))
                .where(FileRow.session_id == session_id)
                .order_by(FileRow.created_at, FileRow.id)
            ).all()
            return [_to_file(r) for r in rows]

    def delete_file(self, file_id: str) -> list[str]:
        """Delete a file and its versions. Returns the blob keys that are now unreferenced."""
        with self._tx() as db:
            row = db.scalar(
                select(FileRow).options(selectinload(FileRow.versions)).where(FileRow.id == file_id)
            )
            if row is None:
                raise NotFoundError(f"file {file_id} not found")
            keys = [v.blob_key for v in row.versions]
            db.delete(row)
            return keys


def _version_row(new: NewVersion, version: int) -> FileVersionRow:
    return FileVersionRow(
        version=version,
        blob_key=new.blob_key,
        mime=new.mime,
        extension=new.extension,
        size_bytes=new.size_bytes,
        sha256=new.sha256,
        page_count=new.page_count,
        created_by=new.created_by,
        note=new.note,
    )


def _to_version(row: FileVersionRow) -> FileVersion:
    return FileVersion(
        file_id=row.file_id,
        version=row.version,
        blob_key=row.blob_key,
        mime=row.mime,
        extension=row.extension,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        page_count=row.page_count,
        created_by=Author(row.created_by),
        note=row.note,
        created_at=_utc(row.created_at),
    )


def _to_file(row: FileRow) -> StoredFile:
    return StoredFile(
        id=row.id,
        session_id=row.session_id,
        name=row.name,
        kind=FileKind(row.kind),
        created_at=_utc(row.created_at),
        versions=tuple(_to_version(v) for v in row.versions),
    )


def _utc(value: datetime) -> datetime:
    # SQLite drops tzinfo on read (SQL Server keeps it); every timestamp is written in UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
