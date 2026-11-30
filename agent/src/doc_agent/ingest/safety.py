"""Safety checks applied to every upload before it is stored or parsed."""

import io
import re
import unicodedata
import zipfile
from pathlib import PurePath

from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from doc_agent.domain import FileKind
from doc_agent.errors import FileTooLargeError, UnsafeFileError

# Office files are zip archives; these bound decompression work (zip bombs).
MAX_ZIP_ENTRIES = 5_000
MAX_ZIP_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
MAX_ZIP_ENTRY_RATIO = 200
_RATIO_CHECK_MIN_BYTES = 1024 * 1024

MAX_IMAGE_PIXELS = 60_000_000
MAX_FILENAME_LENGTH = 200
_UNSAFE_FILENAME_CHARS = re.compile(r"[^\w.\- ()]+")
_MACRO_MARKERS = ("vbaproject.bin", "macroenabled")


def check_size(size_bytes: int, max_bytes: int) -> None:
    """Reject empty uploads and uploads over the limit."""
    if size_bytes == 0:
        raise UnsafeFileError("file is empty")
    if size_bytes > max_bytes:
        raise FileTooLargeError(f"file exceeds the {max_bytes // (1024 * 1024)} MB limit")


def check_content(kind: FileKind, data: bytes) -> None:
    """Run the checks for the file's kind. Raises :class:`UnsafeFileError` on failure."""
    if kind in (FileKind.DOCX, FileKind.XLSX, FileKind.PPTX):
        check_office_archive(data)
    elif kind is FileKind.IMAGE:
        check_image(data)
    elif kind is FileKind.PDF:
        check_pdf(data)


def check_office_archive(data: bytes) -> None:
    """Reject macro-enabled, encrypted or zip-bomb Office files."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UnsafeFileError("corrupt Office file") from exc
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise UnsafeFileError("Office file has too many parts")
        if sum(e.file_size for e in entries) > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise UnsafeFileError("Office file expands beyond the allowed size")
        for entry in entries:
            _check_zip_entry(entry)
        content_types = _read_content_types(archive)
    if any(marker in content_types for marker in _MACRO_MARKERS):
        raise UnsafeFileError("macro-enabled Office files are not allowed")


def _check_zip_entry(entry: zipfile.ZipInfo) -> None:
    if entry.flag_bits & 0x1:
        raise UnsafeFileError("encrypted Office files are not supported")
    if any(marker in entry.filename.lower() for marker in _MACRO_MARKERS):
        raise UnsafeFileError("macro-enabled Office files are not allowed")
    if entry.file_size > _RATIO_CHECK_MIN_BYTES:
        ratio = entry.file_size / max(entry.compress_size, 1)
        if ratio > MAX_ZIP_ENTRY_RATIO:
            raise UnsafeFileError("Office file has a suspicious compression ratio")


def _read_content_types(archive: zipfile.ZipFile) -> str:
    try:
        return archive.read("[Content_Types].xml").decode("utf-8", errors="replace").lower()
    except KeyError as exc:
        raise UnsafeFileError("not a valid Office Open XML file") from exc


def check_image(data: bytes) -> None:
    """Reject images that cannot be decoded or that are large enough to exhaust memory."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:
                raise UnsafeFileError("image dimensions are too large")
            image.verify()
    except UnsafeFileError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise UnsafeFileError("image could not be decoded") from exc


def check_pdf(data: bytes) -> None:
    """Reject PDFs that are corrupt or encrypted."""
    try:
        reader = PdfReader(io.BytesIO(data))
        encrypted = reader.is_encrypted
    except PdfReadError as exc:
        raise UnsafeFileError("PDF could not be read") from exc
    if encrypted:
        raise UnsafeFileError("encrypted PDFs are not supported")


def sanitize_filename(name: str, extension: str) -> str:
    """Display-safe filename with the verified extension. Never used as a filesystem path."""
    stem = PurePath(name.replace("\\", "/")).stem
    stem = unicodedata.normalize("NFKC", stem)
    stem = "".join(ch for ch in stem if unicodedata.category(ch)[0] != "C")
    stem = _UNSAFE_FILENAME_CHARS.sub("_", stem).strip(" ._") or "file"
    max_stem = MAX_FILENAME_LENGTH - len(extension) - 1
    return f"{stem[:max_stem]}.{extension}"
