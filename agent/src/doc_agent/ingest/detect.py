"""File type detection from content bytes. The client's filename and MIME type are not trusted."""

import json
from dataclasses import dataclass
from pathlib import PurePath

import filetype

from doc_agent.domain import FileKind
from doc_agent.errors import UnsupportedFileError


@dataclass(frozen=True)
class DetectedType:
    """The verified type of an upload."""

    kind: FileKind
    mime: str
    extension: str


_BINARY_TYPES: dict[str, DetectedType] = {
    "png": DetectedType(FileKind.IMAGE, "image/png", "png"),
    "jpg": DetectedType(FileKind.IMAGE, "image/jpeg", "jpg"),
    "webp": DetectedType(FileKind.IMAGE, "image/webp", "webp"),
    "pdf": DetectedType(FileKind.PDF, "application/pdf", "pdf"),
    "docx": DetectedType(
        FileKind.DOCX,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "docx",
    ),
    "xlsx": DetectedType(
        FileKind.XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    ),
    "pptx": DetectedType(
        FileKind.PPTX,
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "pptx",
    ),
}

_TEXT_TYPES: dict[str, DetectedType] = {
    "txt": DetectedType(FileKind.TEXT, "text/plain", "txt"),
    "md": DetectedType(FileKind.TEXT, "text/markdown", "md"),
    "csv": DetectedType(FileKind.TEXT, "text/csv", "csv"),
    "json": DetectedType(FileKind.TEXT, "application/json", "json"),
}

SUPPORTED_EXTENSIONS: tuple[str, ...] = (*_BINARY_TYPES, "jpeg", *_TEXT_TYPES)


def detect_type(data: bytes, filename: str) -> DetectedType:
    """Identify the upload from its bytes.

    Binary formats are recognised by signature. Content with no binary signature is accepted as
    text only if it is valid UTF-8 without NUL bytes and the filename has a text extension; the
    extension then picks between txt/md/csv/json. Raises :class:`UnsupportedFileError` otherwise.
    """
    guess = filetype.guess(data)
    if guess is not None:
        detected = _BINARY_TYPES.get(guess.extension)
        if detected is None:
            raise UnsupportedFileError(f"file type '{guess.extension}' is not supported")
        return detected
    return _detect_text(data, filename)


def _detect_text(data: bytes, filename: str) -> DetectedType:
    extension = PurePath(filename).suffix.lower().lstrip(".")
    detected = _TEXT_TYPES.get(extension)
    if detected is None:
        raise UnsupportedFileError(
            "unrecognised file type; supported: " + ", ".join(SUPPORTED_EXTENSIONS)
        )
    if b"\x00" in data:
        raise UnsupportedFileError("binary content in a text file")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnsupportedFileError("text files must be UTF-8") from exc
    if detected.extension == "json":
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            raise UnsupportedFileError(f"invalid JSON: {exc.msg}") from exc
    return detected
