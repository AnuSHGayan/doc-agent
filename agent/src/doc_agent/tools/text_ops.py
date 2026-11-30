"""Plain-text file edits (txt, md, csv, json) and new-document generation."""

import csv
import io
from typing import Annotated, Literal

import docx
import openpyxl
from pydantic import BaseModel, Field

from doc_agent.tools.text_replace import compile_pattern, literal


class ReplaceAll(BaseModel):
    """Replace the whole file content."""

    op: Literal["replace_all"] = "replace_all"
    content: str


class ReplaceInText(BaseModel):
    """Replace every occurrence of ``find``."""

    op: Literal["replace_text"] = "replace_text"
    find: str = Field(min_length=1)
    replace: str
    match_case: bool = True


class AppendText(BaseModel):
    """Append text at the end of the file."""

    op: Literal["append"] = "append"
    text: str


TextOp = Annotated[ReplaceAll | ReplaceInText | AppendText, Field(discriminator="op")]

NewDocumentFormat = Literal["docx", "xlsx", "md", "txt", "csv"]


def apply_text_ops(data: bytes, ops: list[TextOp]) -> tuple[bytes, str]:
    """Apply ``ops`` in order. Returns the new UTF-8 content and a summary."""
    text = data.decode("utf-8")
    summaries = []
    for op in ops:
        if isinstance(op, ReplaceAll):
            text = op.content
            summaries.append("rewrote the file")
        elif isinstance(op, ReplaceInText):
            pattern = compile_pattern(op.find, op.match_case)
            text, count = pattern.subn(literal(op.replace), text)
            if count == 0:
                raise ValueError(f"text not found: {op.find!r}")
            summaries.append(f"replaced {count} occurrence(s) of {op.find!r}")
        else:
            text += op.text
            summaries.append("appended text")
    return text.encode("utf-8"), "; ".join(summaries)


def build_document(file_format: NewDocumentFormat, content: str) -> bytes:
    """Build a new file from ``content``.

    - docx: light Markdown: ``#``/``##``/``###`` headings, ``- `` bullets, ``1. `` numbered items.
    - xlsx: CSV text, one sheet; numeric cells become numbers.
    - md/txt/csv: stored as UTF-8 text.
    """
    if file_format == "docx":
        return _docx_from_markdown(content)
    if file_format == "xlsx":
        return _xlsx_from_csv(content)
    return content.encode("utf-8")


_HEADING_PREFIXES = (("### ", "Heading 3"), ("## ", "Heading 2"), ("# ", "Heading 1"))


def _docx_from_markdown(content: str) -> bytes:
    document = docx.Document()
    for line in content.splitlines():
        text, style = _markdown_line(line.rstrip())
        document.add_paragraph(text, style)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _markdown_line(line: str) -> tuple[str, str | None]:
    for prefix, style in _HEADING_PREFIXES:
        if line.startswith(prefix):
            return line[len(prefix) :], style
    if line.startswith(("- ", "* ")):
        return line[2:], "List Bullet"
    number, dot, rest = line.partition(". ")
    if dot and number.isdigit():
        return rest, "List Number"
    return line, None


def _xlsx_from_csv(content: str) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in csv.reader(io.StringIO(content)):
        sheet.append([_cell(value) for value in row])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _cell(value: str) -> str | int | float:
    stripped = value.strip()
    for convert in (int, float):
        try:
            return convert(stripped)
        except ValueError:
            continue
    return value
