import io
import zipfile

import pytest

from doc_agent.domain import FileKind
from doc_agent.errors import FileTooLargeError, UnsafeFileError, UnsupportedFileError
from doc_agent.ingest import safety
from doc_agent.ingest.detect import detect_type
from doc_agent.ingest.extract import extract
from tests import samples


class TestDetect:
    @pytest.mark.parametrize(
        ("data", "filename", "kind", "extension"),
        [
            (samples.png(), "x.bin", FileKind.IMAGE, "png"),
            (samples.jpeg(), "photo.png", FileKind.IMAGE, "jpg"),
            (samples.pdf_file(), "doc", FileKind.PDF, "pdf"),
            (samples.docx_file(), "a.docx", FileKind.DOCX, "docx"),
            (samples.xlsx_file(), "a.xlsx", FileKind.XLSX, "xlsx"),
            (samples.pptx_file(), "a.pptx", FileKind.PPTX, "pptx"),
            (b"# Title", "notes.md", FileKind.TEXT, "md"),
            (b"a,b\n1,2", "data.CSV", FileKind.TEXT, "csv"),
            (b'{"a": 1}', "data.json", FileKind.TEXT, "json"),
        ],
    )
    def test_detects_from_content(
        self, data: bytes, filename: str, kind: FileKind, extension: str
    ) -> None:
        detected = detect_type(data, filename)

        assert detected.kind is kind
        assert detected.extension == extension

    def test_rejects_known_but_unsupported_binary(self) -> None:
        gif = b"GIF89a" + b"\x00" * 20
        with pytest.raises(UnsupportedFileError, match="gif"):
            detect_type(gif, "a.gif")

    @pytest.mark.parametrize(
        ("data", "filename", "message"),
        [
            (b"hello", "run.sh", "unrecognised"),
            (b"hel\x00lo", "a.txt", "binary content"),
            (b"\xff\xfe", "a.txt", "UTF-8"),
            (b"{not json", "a.json", "invalid JSON"),
        ],
    )
    def test_rejects_bad_text(self, data: bytes, filename: str, message: str) -> None:
        with pytest.raises(UnsupportedFileError, match=message):
            detect_type(data, filename)


class TestSafety:
    def test_size_limits(self) -> None:
        with pytest.raises(UnsafeFileError, match="empty"):
            safety.check_size(0, 10)
        with pytest.raises(FileTooLargeError):
            safety.check_size(11, 10)
        safety.check_size(10, 10)

    def test_accepts_clean_office_files(self) -> None:
        for data in (samples.docx_file(), samples.xlsx_file(), samples.pptx_file()):
            safety.check_office_archive(data)

    def test_rejects_macros(self) -> None:
        with_macro = samples.with_extra_zip_entry(
            samples.docx_file(), "word/vbaProject.bin", b"\x00"
        )
        with pytest.raises(UnsafeFileError, match="macro"):
            safety.check_office_archive(with_macro)

    def test_rejects_zip_bomb_ratio(self) -> None:
        bomb = samples.with_extra_zip_entry(samples.docx_file(), "word/big.xml", b"0" * 5_000_000)
        with pytest.raises(UnsafeFileError, match="compression ratio"):
            safety.check_office_archive(bomb)

    def test_rejects_too_many_entries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(safety, "MAX_ZIP_ENTRIES", 3)
        with pytest.raises(UnsafeFileError, match="too many parts"):
            safety.check_office_archive(samples.docx_file())

    def test_rejects_zip_without_content_types(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "hi")
        with pytest.raises(UnsafeFileError, match="Office Open XML"):
            safety.check_office_archive(buffer.getvalue())

    def test_rejects_oversized_image(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(safety, "MAX_IMAGE_PIXELS", 10)
        with pytest.raises(UnsafeFileError, match="too large"):
            safety.check_image(samples.png(4, 4))

    def test_rejects_truncated_image(self) -> None:
        with pytest.raises(UnsafeFileError, match="decoded"):
            safety.check_image(samples.png()[:30])

    def test_rejects_corrupt_pdf(self) -> None:
        with pytest.raises(UnsafeFileError, match="PDF"):
            safety.check_pdf(b"%PDF-1.4 garbage")

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("report.docx", "report.docx"),
            ("../../etc/passwd", "passwd.docx"),
            ("C:\\Users\\me\\My Report.docx", "My Report.docx"),
            ("evil\x00name\n.docx", "evilname.docx"),
            ("<script>.docx", "script.docx"),
            ("...", "file.docx"),
            ("a" * 500 + ".docx", "a" * 195 + ".docx"),
        ],
    )
    def test_sanitize_filename(self, name: str, expected: str) -> None:
        assert safety.sanitize_filename(name, "docx") == expected


class TestExtract:
    def test_pdf_text_per_page(self) -> None:
        result = extract(FileKind.PDF, samples.pdf_file("Quarterly numbers"))

        assert result.page_count == 1
        assert "Quarterly numbers" in result.pages[0].text

    def test_docx_paragraphs(self) -> None:
        result = extract(FileKind.DOCX, samples.docx_file("First", "Second"))

        assert result.pages[0].text == "First\nSecond"

    def test_xlsx_one_page_per_sheet(self) -> None:
        result = extract(FileKind.XLSX, samples.xlsx_file())

        assert result.pages[0].title == "Budget"
        assert result.pages[0].text == "item\tcost\nlaptop\t1200"

    def test_pptx_one_page_per_slide(self) -> None:
        result = extract(FileKind.PPTX, samples.pptx_file("Roadmap"))

        assert result.pages[0].title == "Slide 1"
        assert "Roadmap" in result.pages[0].text

    def test_text_chunks(self) -> None:
        result = extract(FileKind.TEXT, b"x" * 20_000)

        assert result.page_count == 3

    def test_image_reports_dimensions_not_pages(self) -> None:
        result = extract(FileKind.IMAGE, samples.png(8, 6))

        assert (result.width, result.height, result.page_count) == (8, 6, None)

    def test_unparseable_file_raises_unsafe(self) -> None:
        with pytest.raises(UnsafeFileError, match="could not be parsed"):
            extract(FileKind.DOCX, b"PK\x03\x04 not really a zip")
