from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from doc_agent.config import Settings
from doc_agent.errors import NotFoundError
from doc_agent.main import create_app
from doc_agent.storage.blob_store import SqlBlobStore
from doc_agent.storage.models import file_blobs
from doc_agent.storage.repository import connect
from tests import samples
from tests.conftest import API

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _upload(client: TestClient, session_id: str, name: str, data: bytes, mime: str = "x/y") -> dict:  # type: ignore[type-arg]
    response = client.post(f"{API}/sessions/{session_id}/files", files={"file": (name, data, mime)})
    assert response.status_code == 201, response.text
    body: dict = response.json()  # type: ignore[type-arg]
    return body


def _file_url(session_id: str, file_id: str, suffix: str = "") -> str:
    return f"{API}/sessions/{session_id}/files/{file_id}{suffix}"


class TestSessions:
    def test_create_and_get(self, client: TestClient) -> None:
        created = client.post(f"{API}/sessions").json()

        fetched = client.get(f"{API}/sessions/{created['id']}")

        assert fetched.status_code == 200
        assert fetched.json() == created
        assert set(created) == {"id", "createdAt"}

    def test_unknown_session_is_404(self, client: TestClient) -> None:
        response = client.get(f"{API}/sessions/nope")

        assert response.status_code == 404
        assert response.json() == {"detail": "session nope not found"}


class TestFiles:
    def test_upload_returns_version_one(self, client: TestClient, session_id: str) -> None:
        body = _upload(client, session_id, "Report.docx", samples.docx_file("Hi"))

        assert body["name"] == "Report.docx"
        assert body["kind"] == "docx"
        assert body["latestVersion"] == 1
        version = body["versions"][0]
        assert version["mime"] == _DOCX_MIME
        assert version["createdBy"] == "user"
        assert version["pageCount"] == 1
        base = f"{API}/sessions/{session_id}/files/{body['id']}/versions/1"
        assert version["contentUrl"] == f"{base}/content"
        assert version["previewUrl"] == f"{base}/preview"

    def test_list_files(self, client: TestClient, session_id: str) -> None:
        _upload(client, session_id, "a.png", samples.png())
        _upload(client, session_id, "b.md", b"# notes")

        names = [f["name"] for f in client.get(f"{API}/sessions/{session_id}/files").json()]

        assert names == ["a.png", "b.md"]

    def test_download_is_an_attachment_with_original_bytes(
        self, client: TestClient, session_id: str
    ) -> None:
        data = samples.png()
        file_id = _upload(client, session_id, "cat photo.png", data)["id"]

        response = client.get(_file_url(session_id, file_id, "/versions/1/content"))

        assert response.status_code == 200
        assert response.content == data
        assert response.headers["content-type"] == "image/png"
        assert response.headers["x-content-type-options"] == "nosniff"
        disposition = unquote(response.headers["content-disposition"])
        assert disposition == "attachment; filename*=UTF-8''cat photo.png"

    @pytest.mark.parametrize(
        ("name", "data", "kind", "expected_text"),
        [
            ("a.pdf", samples.pdf_file("Hello PDF"), "pdf", "Hello PDF"),
            ("a.xlsx", samples.xlsx_file(), "xlsx", "laptop\t1200"),
            ("a.txt", b"plain words", "text", "plain words"),
        ],
    )
    def test_preview_returns_plain_text_pages(
        self,
        client: TestClient,
        session_id: str,
        name: str,
        data: bytes,
        kind: str,
        expected_text: str,
    ) -> None:
        file_id = _upload(client, session_id, name, data)["id"]

        preview = client.get(_file_url(session_id, file_id, "/versions/1/preview")).json()

        assert preview["kind"] == kind
        assert expected_text in preview["pages"][0]["text"]
        assert preview["pages"][0]["truncated"] is False

    def test_preview_of_image_has_dimensions(self, client: TestClient, session_id: str) -> None:
        file_id = _upload(client, session_id, "a.png", samples.png(8, 6))["id"]

        preview = client.get(_file_url(session_id, file_id, "/versions/1/preview")).json()

        assert (preview["width"], preview["height"], preview["pages"]) == (8, 6, [])

    def test_delete_removes_file(self, client: TestClient, session_id: str) -> None:
        file_id = _upload(client, session_id, "a.png", samples.png())["id"]

        assert client.delete(_file_url(session_id, file_id)).status_code == 204
        assert client.get(_file_url(session_id, file_id, "/versions/1/content")).status_code == 404
        assert client.get(f"{API}/sessions/{session_id}/files").json() == []

    @pytest.mark.parametrize(
        ("path", "method"),
        [
            (f"{API}/sessions/nope/files", "get"),
            (f"{API}/sessions/nope/files/nope/versions/1/content", "get"),
            (f"{API}/sessions/nope/files/nope/versions/1/preview", "get"),
            (f"{API}/sessions/nope/files/nope", "delete"),
        ],
    )
    def test_unknown_ids_are_404(self, client: TestClient, path: str, method: str) -> None:
        assert client.request(method, path).status_code == 404

    def test_unknown_version_is_404(self, client: TestClient, session_id: str) -> None:
        file_id = _upload(client, session_id, "a.png", samples.png())["id"]

        assert client.get(_file_url(session_id, file_id, "/versions/2/content")).status_code == 404
        assert client.get(_file_url(session_id, file_id, "/versions/0/content")).status_code == 422

    @pytest.mark.parametrize(
        ("suffix", "method"),
        [("/versions/1/content", "get"), ("/versions/1/preview", "get"), ("", "delete")],
    )
    def test_file_is_not_reachable_from_another_session(
        self, client: TestClient, session_id: str, suffix: str, method: str
    ) -> None:
        file_id = _upload(client, session_id, "a.png", samples.png())["id"]
        other = client.post(f"{API}/sessions").json()["id"]

        response = client.request(method, f"{API}/sessions/{other}/files/{file_id}{suffix}")

        assert response.status_code == 404
        owner = client.get(_file_url(session_id, file_id, "/versions/1/content"))
        assert owner.status_code == 200

    def test_upload_to_unknown_session_is_404(self, client: TestClient) -> None:
        response = client.post(
            f"{API}/sessions/nope/files", files={"file": ("a.png", samples.png())}
        )

        assert response.status_code == 404


class TestUploadRejections:
    def test_unsupported_type_is_415(self, client: TestClient, session_id: str) -> None:
        response = client.post(
            f"{API}/sessions/{session_id}/files", files={"file": ("run.sh", b"rm -rf /")}
        )

        assert response.status_code == 415

    def test_macro_document_is_422(self, client: TestClient, session_id: str) -> None:
        data = samples.with_extra_zip_entry(samples.docx_file(), "word/vbaProject.bin", b"\x00")

        response = client.post(
            f"{API}/sessions/{session_id}/files", files={"file": ("a.docx", data)}
        )

        assert response.status_code == 422
        assert "macro" in response.json()["detail"]

    def test_oversized_upload_is_413(self, client: TestClient, session_id: str) -> None:
        too_big = b"a" * (1024 * 1024 + 1)

        response = client.post(
            f"{API}/sessions/{session_id}/files", files={"file": ("a.txt", too_big)}
        )

        assert response.status_code == 413

    def test_rejected_upload_leaves_no_blob(
        self, client: TestClient, session_id: str, settings: Settings
    ) -> None:
        client.post(f"{API}/sessions/{session_id}/files", files={"file": ("run.sh", b"x")})

        engine = connect(settings.database_url, settings.database_password.get_secret_value())
        with engine.connect() as conn:
            assert conn.execute(file_blobs.select()).first() is None
        engine.dispose()

    def test_deleted_file_leaves_no_blob(
        self, client: TestClient, session_id: str, settings: Settings
    ) -> None:
        file_id = _upload(client, session_id, "a.png", samples.png())["id"]
        engine = connect(settings.database_url, settings.database_password.get_secret_value())
        with engine.connect() as conn:
            (key,) = conn.execute(
                file_blobs.select().with_only_columns(file_blobs.c.blob_key)
            ).one()

        client.delete(_file_url(session_id, file_id))

        with pytest.raises(NotFoundError):
            SqlBlobStore(engine).get(key)
        engine.dispose()


class TestCors:
    def test_allowed_origin_can_send_traceparent(self, client: TestClient) -> None:
        response = client.options(
            f"{API}/sessions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "traceparent",
            },
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"

    def test_other_origin_is_refused(self, client: TestClient) -> None:
        response = client.options(
            f"{API}/sessions",
            headers={"Origin": "http://evil.test", "Access-Control-Request-Method": "POST"},
        )

        assert "access-control-allow-origin" not in response.headers


class TestTracing:
    def test_upload_emits_action_spans_and_returns_trace_id(
        self, settings: Settings, spans: InMemorySpanExporter
    ) -> None:
        with TestClient(create_app(settings)) as client:
            session_id = client.post(f"{API}/sessions").json()["id"]
            response = client.post(
                f"{API}/sessions/{session_id}/files", files={"file": ("a.png", samples.png())}
            )

        names = {s.name for s in spans.get_finished_spans()}
        assert {
            "file.ingest",
            "file.detect",
            "file.safety_check",
            "file.extract",
            "storage.write_version",
        } <= names
        ingest = next(s for s in spans.get_finished_spans() if s.name == "file.ingest")
        assert response.headers["x-trace-id"] == format(ingest.context.trace_id, "032x")
        assert ingest.attributes is not None
        assert ingest.attributes["file.kind"] == "image"

    def test_rejected_upload_marks_span_as_error(
        self, client: TestClient, session_id: str, spans: InMemorySpanExporter
    ) -> None:
        client.post(f"{API}/sessions/{session_id}/files", files={"file": ("run.sh", b"x")})

        ingest = next(s for s in spans.get_finished_spans() if s.name == "file.ingest")
        assert not ingest.status.is_ok
        assert ingest.status.description is not None
        assert ingest.status.description.startswith("UnsupportedFileError")


def test_healthz(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
