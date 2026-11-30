"""Word (.docx) editing operations. Paragraph indexes are 0-based over body paragraphs."""

import io
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated, Literal

import docx
from docx.document import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pydantic import BaseModel, Field

from doc_agent.tools.text_replace import compile_pattern, replace_in_runs


class ReplaceText(BaseModel):
    """Replace every occurrence of ``find`` (body and tables)."""

    op: Literal["replace_text"] = "replace_text"
    find: str = Field(min_length=1)
    replace: str
    match_case: bool = True


class SetParagraph(BaseModel):
    """Replace the whole text of one paragraph."""

    op: Literal["set_paragraph"] = "set_paragraph"
    index: int = Field(ge=0)
    text: str


class InsertParagraph(BaseModel):
    """Insert a paragraph before ``before_index``, or at the end when it is omitted."""

    op: Literal["insert_paragraph"] = "insert_paragraph"
    text: str
    before_index: int | None = Field(default=None, ge=0)
    style: str | None = Field(
        default=None, description="Word style name, e.g. 'Heading 1', 'List Bullet'"
    )


class DeleteParagraph(BaseModel):
    """Delete one paragraph."""

    op: Literal["delete_paragraph"] = "delete_paragraph"
    index: int = Field(ge=0)


DocxOp = Annotated[
    ReplaceText | SetParagraph | InsertParagraph | DeleteParagraph, Field(discriminator="op")
]


@dataclass(frozen=True)
class OutlineEntry:
    """One body paragraph as the agent sees it."""

    index: int
    style: str
    text: str


def outline(data: bytes) -> list[OutlineEntry]:
    """Body paragraphs with their indexes and style names."""
    document = docx.Document(io.BytesIO(data))
    return [
        OutlineEntry(index=i, style=_style_name(p), text=p.text)
        for i, p in enumerate(document.paragraphs)
    ]


def apply_docx_ops(data: bytes, ops: list[DocxOp]) -> tuple[bytes, str]:
    """Apply ``ops`` in order; each sees the result of the previous one.

    Returns the new file and a short summary. Raises ``ValueError`` when an operation cannot
    apply (index out of range, text not found, unknown style).
    """
    document = docx.Document(io.BytesIO(data))
    summaries = [_apply(document, op) for op in ops]
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue(), "; ".join(summaries)


def _apply(document: Document, op: DocxOp) -> str:
    if isinstance(op, ReplaceText):
        pattern = compile_pattern(op.find, op.match_case)
        count = sum(replace_in_runs(p.runs, pattern, op.replace) for p in _all_paragraphs(document))
        if count == 0:
            raise ValueError(f"text not found: {op.find!r}")
        return f"replaced {count} occurrence(s) of {op.find!r}"
    if isinstance(op, SetParagraph):
        paragraph = _paragraph(document, op.index)
        _set_text(paragraph, op.text)
        return f"rewrote paragraph {op.index}"
    if isinstance(op, InsertParagraph):
        return _insert(document, op)
    paragraph = _paragraph(document, op.index)
    # python-docx has no public delete; removing the XML element is the documented workaround.
    element = paragraph._element
    element.getparent().remove(element)
    return f"deleted paragraph {op.index}"


def _insert(document: Document, op: InsertParagraph) -> str:
    try:
        if op.before_index is None:
            document.add_paragraph(op.text, op.style)
            return "appended a paragraph"
        _paragraph(document, op.before_index).insert_paragraph_before(op.text, op.style)
    except KeyError as exc:
        raise ValueError(f"unknown style {op.style!r}") from exc
    return f"inserted a paragraph before {op.before_index}"


def _paragraph(document: Document, index: int) -> Paragraph:
    paragraphs = document.paragraphs
    if index >= len(paragraphs):
        raise ValueError(f"paragraph {index} does not exist; last index is {len(paragraphs) - 1}")
    return paragraphs[index]


def _set_text(paragraph: Paragraph, text: str) -> None:
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def _all_paragraphs(document: Document) -> Iterator[Paragraph]:
    yield from document.paragraphs
    for table in document.tables:
        yield from _table_paragraphs(table)


def _table_paragraphs(table: Table) -> Iterator[Paragraph]:
    for row in table.rows:
        for cell in row.cells:
            yield from cell.paragraphs
            for nested in cell.tables:
                yield from _table_paragraphs(nested)


def _style_name(paragraph: Paragraph) -> str:
    style = paragraph.style
    return style.name if style is not None and style.name else "Normal"
