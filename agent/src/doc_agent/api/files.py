"""File endpoints: upload, list, download, preview, delete."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Path, Response, UploadFile, status

from doc_agent.api.deps import FileServiceDep, SettingsDep
from doc_agent.api.schemas import ErrorOut, FileOut, PreviewOut
from doc_agent.errors import FileTooLargeError

router = APIRouter(tags=["files"])

VersionParam = Annotated[int, Path(ge=1)]


@router.post(
    "/sessions/{session_id}/files",
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"model": ErrorOut},
        413: {"model": ErrorOut},
        415: {"model": ErrorOut},
        422: {"model": ErrorOut},
    },
)
def upload_file(
    session_id: str,
    file: Annotated[UploadFile, File(description="Image or document to upload")],
    files: FileServiceDep,
    settings: SettingsDep,
) -> FileOut:
    """Upload a file. It becomes version 1 of a new file in the session."""
    # Read one byte past the limit so oversize uploads are rejected without reading them fully.
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise FileTooLargeError(f"file exceeds the {settings.max_upload_mb} MB limit")
    return FileOut.of(files.upload(session_id, file.filename or "upload", data))


@router.get("/sessions/{session_id}/files", responses={404: {"model": ErrorOut}})
def list_files(session_id: str, files: FileServiceDep) -> list[FileOut]:
    """All files in the session with their versions."""
    return [FileOut.of(f) for f in files.list_files(session_id)]


@router.get(
    "/sessions/{session_id}/files/{file_id}/versions/{version}/content",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}, 404: {"model": ErrorOut}},
)
def download_version(
    session_id: str, file_id: str, version: VersionParam, files: FileServiceDep
) -> Response:
    """Download the bytes of a version as an attachment."""
    content = files.read_in_session(session_id, file_id, version)
    return Response(
        content=content.data,
        media_type=content.version.mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(content.download_name)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=31536000, immutable",
        },
    )


@router.get(
    "/sessions/{session_id}/files/{file_id}/versions/{version}/preview",
    responses={404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)
def preview_version(
    session_id: str, file_id: str, version: VersionParam, files: FileServiceDep
) -> PreviewOut:
    """Plain-text content of a version, split into pages, for display."""
    content, extracted = files.preview(session_id, file_id, version)
    return PreviewOut.of(file_id, content.version.version, content.file.kind, extracted)


@router.delete(
    "/sessions/{session_id}/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorOut}},
)
def delete_file(session_id: str, file_id: str, files: FileServiceDep) -> None:
    """Delete a file and all of its versions."""
    files.delete(session_id, file_id)
