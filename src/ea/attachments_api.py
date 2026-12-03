"""The daemon's routes for attachments: upload, download, and naming them in a message."""

from collections.abc import Sequence

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ea.api_common import refuse, require_thread
from ea.attachments import (
    MAX_BYTES,
    MAX_IMAGE_BYTES,
    STAGED,
    AttachmentStore,
    StoredAttachment,
)
from ea.store import Store


class AttachmentOut(BaseModel):
    """An uploaded attachment, to be named in a message."""

    id: str
    name: str
    media_type: str
    size_bytes: int


def resolve_attachments(
    files: AttachmentStore, thread_id: str, ids: Sequence[str]
) -> list[StoredAttachment]:
    """The thread's attachments with these ids; refuses (422) one that isn't there."""
    found: list[StoredAttachment] = []
    for attachment_id in ids:
        attachment = files.find(thread_id, attachment_id)
        if attachment is None:
            raise refuse(
                422,
                f"no such attachment {attachment_id}: upload it to this thread first",
            )
        found.append(attachment)
    return found


def require_staged(files: AttachmentStore, ids: Sequence[str]) -> None:
    """Refuse (422) unless every id names a staged attachment."""
    for attachment_id in ids:
        if files.find(STAGED, attachment_id) is None:
            raise refuse(
                422,
                f"no such staged attachment {attachment_id}: upload it to /attachments",
            )


def adopt_staged(
    files: AttachmentStore, thread_id: str, ids: Sequence[str]
) -> list[StoredAttachment]:
    """Move the staged attachments into the thread, checked by `require_staged`."""
    return [a for i in ids if (a := files.adopt(thread_id, i)) is not None]


async def _read_upload(request: Request) -> tuple[str, bytes]:
    """The request's media type and body, refused if empty or over its limit."""
    media_type = (
        request.headers.get("content-type", "").split(";")[0].strip()
        or "application/octet-stream"
    )
    image = media_type.startswith("image/")
    limit = MAX_IMAGE_BYTES if image else MAX_BYTES
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            kind = "images are" if image else "attachments are"
            raise refuse(
                413,
                f"{kind} limited to {limit // (1024 * 1024)} MB: send a smaller one",
            )
        chunks.append(chunk)
    if size == 0:
        raise refuse(422, "the attachment is empty")
    return media_type, b"".join(chunks)


def _out(saved: StoredAttachment) -> "AttachmentOut":
    return AttachmentOut(
        id=saved.id,
        name=saved.name,
        media_type=saved.media_type,
        size_bytes=saved.size_bytes,
    )


UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {"*/*": {"schema": {"type": "string", "format": "binary"}}},
    }
}


def staging_router(files: AttachmentStore) -> APIRouter:
    """`POST /attachments`: a file picked before its thread exists, held for it."""
    router = APIRouter(prefix="/attachments")

    @router.post(
        "", response_model=AttachmentOut, status_code=201, openapi_extra=UPLOAD_BODY
    )
    async def stage(request: Request, name: str) -> AttachmentOut:
        """Hold the request body until `POST /threads` names it."""
        media_type, data = await _read_upload(request)
        return _out(files.save(STAGED, name, media_type, data))

    return router


def attachments_router(store: Store, files: AttachmentStore) -> APIRouter:
    """Routes under `/threads/{id}/attachments`, saving into `files`."""
    router = APIRouter(prefix="/threads/{thread_id}/attachments")

    @router.post(
        "", response_model=AttachmentOut, status_code=201, openapi_extra=UPLOAD_BODY
    )
    async def upload(thread_id: str, request: Request, name: str) -> AttachmentOut:
        """Save the request body as an attachment of the thread, named `name`."""
        require_thread(store, thread_id)
        media_type, data = await _read_upload(request)
        return _out(files.save(thread_id, name, media_type, data))

    @router.get(
        "/{attachment_id}",
        response_class=FileResponse,
        responses={200: {"description": "The attachment's bytes."}},
    )
    def download(thread_id: str, attachment_id: str) -> FileResponse:
        require_thread(store, thread_id)
        found = files.find(thread_id, attachment_id)
        if found is None:
            raise refuse(404, "no such attachment")
        return FileResponse(
            found.path, media_type=found.media_type, filename=found.name
        )

    return router
