"""PowerPoint (.pptx) editing operations. Slide numbers are 1-based."""

import io
from collections.abc import Iterator
from typing import Annotated, Any, Literal

import pptx
from pydantic import BaseModel, Field

from doc_agent.tools.text_replace import compile_pattern, replace_in_runs

_TITLE_AND_CONTENT_LAYOUT = 1


class ReplaceSlideText(BaseModel):
    """Replace every occurrence of ``find``, on one slide or all slides."""

    op: Literal["replace_text"] = "replace_text"
    find: str = Field(min_length=1)
    replace: str
    match_case: bool = True
    slide: int | None = Field(default=None, ge=1, description="1-based; omit for all slides")


class AddSlide(BaseModel):
    """Append a title-and-content slide. Each line of ``body`` becomes a bullet."""

    op: Literal["add_slide"] = "add_slide"
    title: str
    body: str = ""


PptxOp = Annotated[ReplaceSlideText | AddSlide, Field(discriminator="op")]


def apply_pptx_ops(data: bytes, ops: list[PptxOp]) -> tuple[bytes, str]:
    """Apply ``ops`` in order. Returns the new file and a summary; ``ValueError`` on failure."""
    presentation = pptx.Presentation(io.BytesIO(data))
    summaries = [
        _replace(presentation, op) if isinstance(op, ReplaceSlideText) else _add(presentation, op)
        for op in ops
    ]
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue(), "; ".join(summaries)


def _replace(presentation: Any, op: ReplaceSlideText) -> str:
    slides = list(presentation.slides)
    if op.slide is not None and op.slide > len(slides):
        raise ValueError(f"slide {op.slide} does not exist; there are {len(slides)}")
    targets = slides if op.slide is None else [slides[op.slide - 1]]
    pattern = compile_pattern(op.find, op.match_case)
    count = sum(
        replace_in_runs(paragraph.runs, pattern, op.replace)
        for slide in targets
        for paragraph in _paragraphs(slide)
    )
    if count == 0:
        raise ValueError(f"text not found: {op.find!r}")
    return f"replaced {count} occurrence(s) of {op.find!r}"


def _add(presentation: Any, op: AddSlide) -> str:
    layouts = presentation.slide_layouts
    layout = layouts[min(_TITLE_AND_CONTENT_LAYOUT, len(layouts) - 1)]
    slide = presentation.slides.add_slide(layout)
    if slide.shapes.title is not None:
        slide.shapes.title.text = op.title
    body = next((s for s in slide.placeholders if s.placeholder_format.idx == 1), None)
    if body is not None and op.body:
        body.text_frame.text = op.body
    return f"added slide {len(presentation.slides)}"


def _paragraphs(slide: Any) -> Iterator[Any]:
    for shape in slide.shapes:
        if shape.has_text_frame:
            yield from shape.text_frame.paragraphs
        if getattr(shape, "has_table", False):
            for row in shape.table.rows:
                for cell in row.cells:
                    yield from cell.text_frame.paragraphs
