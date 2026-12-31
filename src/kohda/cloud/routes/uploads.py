"""The person's files in a workspace (X-Kohda-Workspace): what they attach to a question, and what Kohda made.

POST /uploads (multipart, field "file") · GET /uploads?source=kohda|upload · GET /uploads/{id}/content[?download=1]

An attachment's id goes in /ask {attachments: [{id, name, mimeType}]}. Only the person who has a file can read it."""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Request, UploadFile
from fastapi.responses import Response

from kohda.api.tracing import TracedRoute
from kohda.cloud.models import Upload
from kohda.cloud.security import InWorkspace, Repo
from kohda.cloud.uploads import MAX_BYTES, WORKSPACE_BYTES
from kohda.core.config import settings
from kohda.core.errors import KohdaError

router = APIRouter(prefix="/uploads", tags=["Files"], route_class=TracedRoute)

# What can be attached: what Kohda reads (attachments/images.py and files.py), plus audio for voice notes later.
ACCEPTED = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/heic", "image/heif",
    "application/pdf", "text/plain", "text/markdown", "text/csv", "text/tab-separated-values", "application/json",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/zip", "application/x-zip-compressed",
}
BY_EXTENSION = {".md": "text/markdown", ".csv": "text/csv", ".tsv": "text/tab-separated-values", ".txt": "text/plain",
                ".json": "application/json", ".zip": "application/zip"}
# Shown in the browser (preview); anything else is downloaded, so a file can never run as a page on Kohda's address.
INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf", "text/plain", "text/markdown", "text/csv",
          "audio/mpeg", "audio/wav", "audio/x-wav", "video/mp4"}
POLICY = "sandbox; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"


def upload_view(u: Upload) -> dict:
    return {"id": u.id, "name": u.name, "mimeType": u.mime_type, "size": u.size, "source": u.source,
            "createdAt": u.created_at.isoformat()}


def _mime(file: UploadFile) -> str:
    name = (file.filename or "").lower()
    given = (file.content_type or "").split(";")[0].strip().lower()
    if given in ACCEPTED:
        return given
    for ext, mime in BY_EXTENSION.items():
        if name.endswith(ext):
            return mime
    raise KohdaError(415, "unsupported", "Kohda can read images, PDF, Word, Excel, CSV, text and ZIP files.")


@router.post("", status_code=201, summary="Attach a file (multipart field \"file\", 20 MB max)")
async def upload(file: UploadFile, member: InWorkspace, r: Repo):
    me, ws = member
    mime = _mime(file)
    data = await file.read(MAX_BYTES + 1)
    if not data:
        raise KohdaError(400, "empty", "That file is empty.")
    if len(data) > MAX_BYTES:
        raise KohdaError(413, "too_big", "Files can be up to 20 MB.")
    if await r.uploads_size(ws.id) + len(data) > WORKSPACE_BYTES:
        raise KohdaError(413, "workspace_full", "This workspace's file space is full.")
    name = " ".join((file.filename or "file").replace("/", "_").replace("\\", "_").split())[:180] or "file"
    return upload_view(await r.add_upload(ws.id, me.id, "upload", name, mime, data))


@router.get("", summary="The person's files in this workspace, newest first")
async def list_uploads(member: InWorkspace, r: Repo, source: Literal["upload", "kohda"] | None = None, limit: int = 100):
    me, ws = member
    return [upload_view(u) for u in await r.uploads(ws.id, me.id, source, max(1, min(limit, 200)))]


@router.get("/{upload_id}/content", summary="A file's bytes (preview, or download with ?download=1)")
async def content(upload_id: str, member: InWorkspace, r: Repo, request: Request, download: bool = False):
    me, ws = member
    found = await r.upload_data(upload_id, ws.id, me.id)
    if not found:
        raise KohdaError(404, "not_found", "No such file.")
    return file_response(*found, download)


def file_response(up: Upload, data: bytes, download: bool) -> Response:
    inline = up.mime_type in INLINE and not download
    disposition = f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(up.name)}"
    # Chrome won't open its PDF viewer in a sandboxed document, so a PDF shown inline gets the stricter-elsewhere
    # policy without "sandbox"; every other file keeps it (an HTML or SVG file never runs as a page of ours).
    pdf = inline and up.mime_type == "application/pdf"
    return Response(data, media_type=up.mime_type if inline else "application/octet-stream", headers={
        "Content-Disposition": disposition, "X-File-Type": up.mime_type, "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600",
        "Content-Security-Policy": _pdf_policy() if pdf else POLICY})


def _pdf_policy() -> str:
    """Only Kohda's own web app may frame a PDF (its files panel)."""
    return f"default-src 'none'; object-src 'self'; frame-ancestors 'self' {settings().web_url.rstrip('/')}"
