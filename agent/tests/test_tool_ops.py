"""Pure file operations: bytes in, bytes out."""

import io
from typing import cast

import docx
import openpyxl
import pptx
import pytest
from docx.text.paragraph import Paragraph
from PIL import Image

from doc_agent.domain import FileKind
from doc_agent.ingest.extract import extract
from doc_agent.tools import docx_ops, image_ops, pptx_ops, text_ops, xlsx_ops
from doc_agent.tools.text_replace import compile_pattern, replace_in_runs
from tests import samples


def _style(paragraph: Paragraph) -> str | None:
    return paragraph.style.name if paragraph.style is not None else None


def _image(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


class TestImageOps:
    def test_resize_keeps_aspect_when_one_side_given(self) -> None:
        out = image_ops.apply_image_ops(samples.png(80, 40), [image_ops.Resize(width=20)])

        assert _image(out).size == (20, 10)

    def test_crop_rotate_flip_grayscale_chain(self) -> None:
        ops: list[image_ops.ImageOp] = [
            image_ops.Crop(left=0, top=0, right=6, bottom=4),
            image_ops.Rotate(degrees=90),
            image_ops.Flip(direction="horizontal"),
            image_ops.Grayscale(),
        ]

        out = _image(image_ops.apply_image_ops(samples.png(8, 6), ops))

        assert out.size == (4, 6)
        assert out.mode == "L"

    def test_convert_changes_format(self) -> None:
        out = image_ops.apply_image_ops(samples.png(), [image_ops.Convert(format="jpeg")])

        assert _image(out).format == "JPEG"

    def test_keeps_source_format_by_default(self) -> None:
        out = image_ops.apply_image_ops(samples.jpeg(), [image_ops.Rotate(degrees=180)])

        assert _image(out).format == "JPEG"

    @pytest.mark.parametrize(
        ("op", "message"),
        [
            (image_ops.Crop(left=0, top=0, right=100, bottom=2), "exceeds"),
            (image_ops.Crop(left=5, top=0, right=5, bottom=2), "right > left"),
            (image_ops.Resize(), "needs width"),
        ],
    )
    def test_invalid_operations(self, op: image_ops.ImageOp, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            image_ops.apply_image_ops(samples.png(8, 6), [op])

    def test_vision_data_url_is_downscaled_png(self) -> None:
        url = image_ops.to_vision_data_url(samples.png(4000, 1000))

        assert url.startswith("data:image/png;base64,")


class FakeRun:
    def __init__(self, text: str) -> None:
        self.text = text


class TestTextReplace:
    def test_replaces_within_runs_and_keeps_them(self) -> None:
        runs = [FakeRun("Hello "), FakeRun("world")]

        count = replace_in_runs(runs, compile_pattern("world", True), "there")

        assert count == 1
        assert [r.text for r in runs] == ["Hello ", "there"]

    def test_match_across_runs_collapses_into_first_run(self) -> None:
        runs = [FakeRun("Hel"), FakeRun("lo world")]

        count = replace_in_runs(runs, compile_pattern("hello", False), "Goodbye")

        assert count == 1
        assert [r.text for r in runs] == ["Goodbye world", ""]

    def test_replacement_is_literal(self) -> None:
        runs = [FakeRun("a.b")]

        replace_in_runs(runs, compile_pattern(".", True), r"\1")

        assert runs[0].text == r"a\1b"


class TestDocxOps:
    def test_outline_lists_indexes_and_styles(self) -> None:
        entries = docx_ops.outline(samples.docx_file("One", "Two"))

        assert [(e.index, e.style, e.text) for e in entries] == [
            (0, "Normal", "One"),
            (1, "Normal", "Two"),
        ]

    def test_ops_apply_in_order(self) -> None:
        ops: list[docx_ops.DocxOp] = [
            docx_ops.ReplaceText(find="One", replace="Uno"),
            docx_ops.InsertParagraph(text="Title", before_index=0, style="Heading 1"),
            docx_ops.SetParagraph(index=2, text="Dos"),
            docx_ops.InsertParagraph(text="End"),
            docx_ops.DeleteParagraph(index=1),
        ]

        out, summary = docx_ops.apply_docx_ops(samples.docx_file("One", "Two"), ops)

        document = docx.Document(io.BytesIO(out))
        assert [p.text for p in document.paragraphs] == ["Title", "Dos", "End"]
        assert _style(document.paragraphs[0]) == "Heading 1"
        assert "replaced 1 occurrence" in summary

    @pytest.mark.parametrize(
        ("op", "message"),
        [
            (docx_ops.ReplaceText(find="absent", replace="x"), "not found"),
            (docx_ops.DeleteParagraph(index=9), "does not exist"),
            (docx_ops.InsertParagraph(text="x", style="No Such Style"), "unknown style"),
        ],
    )
    def test_invalid_operations(self, op: docx_ops.DocxOp, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            docx_ops.apply_docx_ops(samples.docx_file("One"), [op])


class TestXlsxOps:
    def test_set_append_delete_and_sheets(self) -> None:
        ops: list[xlsx_ops.XlsxOp] = [
            xlsx_ops.SetCell(cell="b2", value=1500),
            xlsx_ops.AppendRow(values=["mouse", 25]),
            xlsx_ops.SetCell(cell="B4", value="=SUM(B2:B3)"),
            xlsx_ops.AddSheet(name="Notes"),
            xlsx_ops.RenameSheet(sheet="Budget", new_name="Costs"),
        ]

        out, _ = xlsx_ops.apply_xlsx_ops(samples.xlsx_file(), ops)

        workbook = openpyxl.load_workbook(io.BytesIO(out))
        assert workbook.sheetnames == ["Costs", "Notes"]
        sheet = workbook["Costs"]
        assert sheet["B2"].value == 1500
        assert sheet["A3"].value == "mouse"
        assert sheet["B4"].value == "=SUM(B2:B3)"

    def test_delete_rows(self) -> None:
        out, _ = xlsx_ops.apply_xlsx_ops(samples.xlsx_file(), [xlsx_ops.DeleteRows(start_row=1)])

        assert openpyxl.load_workbook(io.BytesIO(out)).active["A1"].value == "laptop"

    @pytest.mark.parametrize(
        ("op", "message"),
        [
            (xlsx_ops.SetCell(cell="1A", value=1), "invalid cell"),
            (xlsx_ops.SetCell(sheet="Nope", cell="A1", value=1), "not found"),
            (xlsx_ops.AddSheet(name="Budget"), "already exists"),
        ],
    )
    def test_invalid_operations(self, op: xlsx_ops.XlsxOp, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            xlsx_ops.apply_xlsx_ops(samples.xlsx_file(), [op])

    def test_sheet_view_has_cell_coordinates(self) -> None:
        ((name, view),) = xlsx_ops.sheet_views(samples.xlsx_file())

        assert name == "Budget"
        assert view == "row | A | B\n1 | item | cost\n2 | laptop | 1200"


class TestPptxOps:
    def test_replace_and_add_slide(self) -> None:
        ops: list[pptx_ops.PptxOp] = [
            pptx_ops.ReplaceSlideText(find="Quarterly", replace="Annual"),
            pptx_ops.AddSlide(title="Next steps", body="Hire\nShip"),
        ]

        out, summary = pptx_ops.apply_pptx_ops(samples.pptx_file("Quarterly review"), ops)

        slides = list(pptx.Presentation(io.BytesIO(out)).slides)
        assert len(slides) == 2
        assert slides[0].shapes.title.text == "Annual review"
        assert slides[1].shapes.title.text == "Next steps"
        assert "added slide 2" in summary

    def test_missing_slide(self) -> None:
        with pytest.raises(ValueError, match="slide 5 does not exist"):
            pptx_ops.apply_pptx_ops(
                samples.pptx_file(), [pptx_ops.ReplaceSlideText(find="a", replace="b", slide=5)]
            )


class TestTextOps:
    def test_ops(self) -> None:
        ops: list[text_ops.TextOp] = [
            text_ops.ReplaceInText(find="cat", replace="dog", match_case=False),
            text_ops.AppendText(text="!"),
        ]

        out, _ = text_ops.apply_text_ops(b"Cat and cat", ops)

        assert out == b"dog and dog!"

    def test_replace_all(self) -> None:
        out, _ = text_ops.apply_text_ops(b"old", [text_ops.ReplaceAll(content="new")])

        assert out == b"new"

    def test_docx_from_markdown(self) -> None:
        data = text_ops.build_document("docx", "# Plan\nIntro\n- one\n1. first")

        document = docx.Document(io.BytesIO(data))
        assert [(_style(p), p.text) for p in document.paragraphs] == [
            ("Heading 1", "Plan"),
            ("Normal", "Intro"),
            ("List Bullet", "one"),
            ("List Number", "first"),
        ]

    def test_xlsx_from_csv_converts_numbers(self) -> None:
        data = text_ops.build_document("xlsx", "item,cost\nlaptop,1200\npen,1.5")

        sheet = openpyxl.load_workbook(io.BytesIO(data)).active
        assert [[c.value for c in row] for row in sheet.iter_rows()] == [
            ["item", "cost"],
            ["laptop", 1200],
            ["pen", 1.5],
        ]

    def test_generated_documents_pass_ingest(self) -> None:
        for file_format, kind in (("docx", FileKind.DOCX), ("xlsx", FileKind.XLSX)):
            data = text_ops.build_document(
                cast(text_ops.NewDocumentFormat, file_format), "a,b\n1,2"
            )
            assert extract(kind, data).pages
