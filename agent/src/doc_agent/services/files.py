"""File use-cases: upload, read, preview, delete, and agent-made versions. Each is traced."""

import hashlib
import logging
from dataclasses import dataclass

from doc_agent.domain import Author, FileVersion, NewVersion, StoredFile
from doc_agent.errors import NotFoundError, UnsupportedFileError
from doc_agent.ingest.detect import DetectedType, detect_type
from doc_agent.ingest.extract import Extracted, extract
from doc_agent.ingest.safety import check_content, check_size, sanitize_filename
from doc_agent.storage.blob_store import BlobStore
from doc_agent.storage.repository import Repository
from doc_agent.telemetry import tracer

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VersionContent:
    """Bytes of a version plus what a download needs."""

    file: StoredFile
    version: FileVersion
    data: bytes

    @property
    def download_name(self) -> str:
        """``report.v2.docx`` style name; version 1 keeps the original name."""
        stem = self.file.name.rsplit(".", 1)[0]
        suffix = "" if self.version.version == 1 else f".v{self.version.version}"
        return f"{stem}{suffix}.{self.version.extension}"


class FileService:
    """Coordinates detection, safety checks, extraction, blob storage and metadata."""

    def __init__(self, repository: Repository, blobs: BlobStore, max_upload_bytes: int) -> None:
        self._repo = repository
        self._blobs = blobs
        self._max_upload_bytes = max_upload_bytes

    def upload(self, session_id: str, filename: str, data: bytes) -> StoredFile:
        """Validate and store a user upload as version 1 of a new file."""
        return self._create(session_id, filename, data, Author.USER, note=None)

    def create_file(self, session_id: str, filename: str, data: bytes, note: str) -> StoredFile:
        """Store a file the agent generated as version 1 of a new file."""
        return self._create(session_id, filename, data, Author.AGENT, note=note)

    def save_version(self, session_id: str, file_id: str, data: bytes, note: str) -> StoredFile:
        """Store agent-edited content as the next version of an existing file.

        The content goes through the same checks as an upload and must stay the same kind of
        file (an image may change format, a document may not become an image).
        """
        with tracer().start_as_current_span("file.save_version") as span:
            span.set_attributes({"session.id": session_id, "file.id": file_id})
            stored = self.get_in_session(session_id, file_id)
            detected = self._validate(data, stored.name)
            if detected.kind is not stored.kind:
                raise UnsupportedFileError(
                    f"edited content is {detected.kind}, expected {stored.kind}"
                )
            new = self._store_blob(data, detected, self._page_count(detected, data), note)
            try:
                version = self._repo.add_version(file_id, new)
            except Exception:
                self._blobs.delete(new.blob_key)
                raise
            span.set_attribute("file.version", version.version)
            logger.info("File version saved file_id=%s version=%d", file_id, version.version)
            return self._repo.get_file(file_id)

    def get_file(self, file_id: str) -> StoredFile:
        """File metadata with all versions."""
        return self._repo.get_file(file_id)

    def get_in_session(self, session_id: str, file_id: str) -> StoredFile:
        """File metadata, only if it belongs to ``session_id``; otherwise not found."""
        stored = self._repo.get_file(file_id)
        if stored.session_id != session_id:
            raise NotFoundError(f"file {file_id} not found")
        return stored

    def read_in_session(
        self, session_id: str, file_id: str, version: int | None = None
    ) -> VersionContent:
        """Like :meth:`read`, but only for files in ``session_id``."""
        self.get_in_session(session_id, file_id)
        return self.read(file_id, version)

    def list_files(self, session_id: str) -> list[StoredFile]:
        """Files in an existing session."""
        self._repo.get_session(session_id)
        return self._repo.list_files(session_id)

    def read(self, file_id: str, version: int | None = None) -> VersionContent:
        """Bytes of a version (latest when ``version`` is ``None``)."""
        with tracer().start_as_current_span("storage.read") as span:
            stored = self._repo.get_file(file_id)
            selected = stored.latest if version is None else stored.version_named(version)
            if selected is None:
                raise NotFoundError(f"file {file_id} has no version {version}")
            span.set_attributes({"file.id": file_id, "file.version": selected.version})
            return VersionContent(stored, selected, self._blobs.get(selected.blob_key))

    def preview(
        self, session_id: str, file_id: str, version: int | None = None
    ) -> tuple[VersionContent, Extracted]:
        """Extracted content of a version, for display. Only for files in ``session_id``."""
        content = self.read_in_session(session_id, file_id, version)
        with tracer().start_as_current_span("file.extract") as span:
            span.set_attributes({"file.id": file_id, "file.kind": content.file.kind})
            return content, extract(content.file.kind, content.data)

    def delete(self, session_id: str, file_id: str) -> None:
        """Delete a file, all its versions and their blobs. Only for files in ``session_id``."""
        with tracer().start_as_current_span("storage.delete") as span:
            span.set_attributes({"session.id": session_id, "file.id": file_id})
            self.get_in_session(session_id, file_id)
            for key in self._repo.delete_file(file_id):
                self._blobs.delete(key)
            logger.info("File deleted file_id=%s", file_id)

    def _create(
        self, session_id: str, filename: str, data: bytes, author: Author, note: str | None
    ) -> StoredFile:
        # Exceptions leaving a span are recorded on it and mark it as an error automatically.
        with tracer().start_as_current_span("file.ingest") as span:
            span.set_attributes(
                {"session.id": session_id, "file.size_bytes": len(data), "file.author": author}
            )
            self._repo.get_session(session_id)
            detected = self._validate(data, filename)
            new = self._store_blob(
                data, detected, self._page_count(detected, data), note, author=author
            )
            name = sanitize_filename(filename, detected.extension)
            try:
                stored = self._repo.add_file(session_id, name, detected.kind, new)
            except Exception:
                self._blobs.delete(new.blob_key)
                raise
            span.set_attributes({"file.id": stored.id, "file.kind": stored.kind})
            logger.info(
                "File created file_id=%s kind=%s author=%s size=%d",
                stored.id,
                stored.kind,
                author,
                len(data),
            )
            return stored

    def _validate(self, data: bytes, filename: str) -> DetectedType:
        check_size(len(data), self._max_upload_bytes)
        with tracer().start_as_current_span("file.detect") as span:
            detected = detect_type(data, filename)
            span.set_attributes({"file.kind": detected.kind, "file.mime": detected.mime})
        with tracer().start_as_current_span("file.safety_check"):
            check_content(detected.kind, data)
        return detected

    def _page_count(self, detected: DetectedType, data: bytes) -> int | None:
        with tracer().start_as_current_span("file.extract") as span:
            page_count = extract(detected.kind, data).page_count
            if page_count is not None:
                span.set_attribute("file.page_count", page_count)
            return page_count

    def _store_blob(
        self,
        data: bytes,
        detected: DetectedType,
        page_count: int | None,
        note: str | None,
        author: Author = Author.AGENT,
    ) -> NewVersion:
        with tracer().start_as_current_span("storage.write_version") as span:
            key = self._blobs.put(data)
            span.set_attribute("storage.blob_key", key)
            return NewVersion(
                blob_key=key,
                mime=detected.mime,
                extension=detected.extension,
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                page_count=page_count,
                created_by=author,
                note=note,
            )
