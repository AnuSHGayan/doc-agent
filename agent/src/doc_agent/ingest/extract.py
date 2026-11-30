"""Text extraction, split into pages, used for previews and (later) the agent's read tool.

"Page" means the natural unit of each format: a PDF page, a Word section of paragraphs, a
spreadsheet sheet, a slide, or a fixed-size chunk of a text file.
"""

import io
import logging
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

import docx
import openpyxl
import pptx
from docx.opc.exceptions import PackageNotFoundError as DocxPackageError
from openpyxl.utils.exceptions import InvalidFileException
from PIL import Image
from pptx.exc import PackageNotFoundError as PptxPackageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from doc_agent.domain import FileKind
from doc_agent.errors import UnsafeFileError

TEXT_CHUNK_CHARS = 8_000
DOCX_SECTION_CHARS = 8_000
MAX_SHEET_ROWS = 2_000
MAX_SHEET_COLUMNS = 100

logger = logging.getLogger(__name__)

_PARSE_ERRORS = (
    ValueError,
    KeyError,
    OSError,
    SyntaxError,  # includes lxml's XMLSyntaxError
    zipfile.BadZipFile,
    PdfReadError,
    InvalidFileException,
    DocxPackageError,
    PptxPackageError,
)


class _Sheet(Protocol):
    """The part of an openpyxl worksheet (normal or read-only) that extraction uses."""

    def iter_rows(
        self, *, max_row: int, max_col: int, values_only: bool
    ) -> Iterable[tuple[object, ...]]: ...


@dataclass(frozen=True)
class Page:
    """One unit of extracted content."""

    index: int
    title: str | None
    text: str


@dataclass(frozen=True)
class Extracted:
    """Extraction result. Images have no pages but report their dimensions."""

    pages: tuple[Page, ...]
    width: int | None = None
    height: int | None = None

    @property
    def page_count(self) -> int | None:
        """Number of pages, or ``None`` for images."""
        return None if self.width is not None else len(self.pages)


def extract(kind: FileKind, data: bytes) -> Extracted:
    """Extract content for ``kind``. Raises :class:`UnsafeFileError` if parsing fails."""
    extractor = _EXTRACTORS[kind]
    try:
        return extractor(data)
    except UnsafeFileError:
        raise
    except _PARSE_ERRORS as exc:
        logger.warning("Extraction failed kind=%s error=%s", kind, type(exc).__name__)
        raise UnsafeFileError(f"{kind} file could not be parsed") from exc


def _extract_image(data: bytes) -> Extracted:
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
    return Extracted(pages=(), width=width, height=height)


def _extract_pdf(data: bytes) -> Extracted:
    reader = PdfReader(io.BytesIO(data))
    pages = tuple(
        Page(index=i, title=f"Page {i + 1}", text=page.extract_text() or "")
        for i, page in enumerate(reader.pages)
    )
    return Extracted(pages=pages)


def _extract_docx(data: bytes) -> Extracted:
    document = docx.Document(io.BytesIO(data))
    sections: list[Page] = []
    buffer: list[str] = []
    size = 0
    for paragraph in document.paragraphs:
        text = paragraph.text
        if buffer and size + len(text) > DOCX_SECTION_CHARS:
            sections.append(_section(len(sections), buffer))
            buffer, size = [], 0
        buffer.append(text)
        size += len(text) + 1
    for table in document.tables:
        rows = ["\t".join(cell.text for cell in row.cells) for row in table.rows]
        buffer.append("\n".join(rows))
    if buffer or not sections:
        sections.append(_section(len(sections), buffer))
    return Extracted(pages=tuple(sections))


def _section(index: int, lines: list[str]) -> Page:
    return Page(index=index, title=f"Section {index + 1}", text="\n".join(lines))


def _extract_xlsx(data: bytes) -> Extracted:
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        pages = tuple(
            Page(index=i, title=sheet.title, text=_sheet_text(sheet))
            for i, sheet in enumerate(workbook.worksheets)
        )
    finally:
        workbook.close()
    return Extracted(pages=pages)


def _sheet_text(sheet: _Sheet) -> str:
    lines = []
    for row in sheet.iter_rows(max_row=MAX_SHEET_ROWS, max_col=MAX_SHEET_COLUMNS, values_only=True):
        values = list(row)
        while values and values[-1] is None:
            values.pop()
        if values:
            lines.append("\t".join("" if value is None else str(value) for value in values))
    return "\n".join(lines)


def _extract_pptx(data: bytes) -> Extracted:
    presentation = pptx.Presentation(io.BytesIO(data))
    pages = []
    for i, slide in enumerate(presentation.slides):
        texts = [
            shape.text_frame.text
            for shape in slide.shapes
            if shape.has_text_frame and shape.text_frame.text
        ]
        pages.append(Page(index=i, title=f"Slide {i + 1}", text="\n".join(texts)))
    return Extracted(pages=tuple(pages))


def _extract_text(data: bytes) -> Extracted:
    text = data.decode("utf-8")
    chunks = [text[i : i + TEXT_CHUNK_CHARS] for i in range(0, len(text), TEXT_CHUNK_CHARS)]
    return Extracted(
        pages=tuple(
            Page(index=i, title=f"Part {i + 1}", text=chunk)
            for i, chunk in enumerate(chunks or [""])
        )
    )


_EXTRACTORS: dict[FileKind, Callable[[bytes], Extracted]] = {
    FileKind.IMAGE: _extract_image,
    FileKind.PDF: _extract_pdf,
    FileKind.DOCX: _extract_docx,
    FileKind.XLSX: _extract_xlsx,
    FileKind.PPTX: _extract_pptx,
    FileKind.TEXT: _extract_text,
}
