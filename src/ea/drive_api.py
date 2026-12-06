"""The daemon's drive routes: a credentialed call, run here, for an agent.

Finding and reading use the account's `read` Google token, uploading its `act` token.
A file's name and contents are outside text: contents come wrapped as untrusted, and a
download is saved to the task's inbox folder, marked untrusted like a mail attachment.
"""

import base64
import binascii
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ea.api_common import refuse
from ea.credentials import Credentials
from ea.drive import DriveFile, DriveMeta, DriveProvider, act_secret, read_secret
from ea.features import Features
from ea.provider_api import REFUSALS, refusal, safe_name, save_file, task_folder
from ea.tokens import AgentSession
from ea.untrusted import wrap_untrusted

UPLOAD_CAP = 5 * 1024 * 1024  # bytes: what a simple upload carries
TEXT_TYPES = (
    "text/",
    "application/json",
    "application/xml",
    "application/xhtml+xml",
    "application/x-yaml",
    "application/yaml",
)


class DriveMetaOut(BaseModel):
    """A file's metadata."""

    id: str
    name: str
    mime_type: str
    modified: str
    size: int


class DriveDownloadOut(BaseModel):
    """A file saved to this task's folder: untrusted, from `source`."""

    name: str
    size: int
    source: str
    untrusted: bool = True
    path: str


class DriveReadOut(BaseModel):
    """A file read: metadata always; wrapped contents and a saved copy only when asked."""

    meta: DriveMetaOut
    body: str | None = None
    next_offset: int | None = None
    download: DriveDownloadOut | None = None


class DriveUploadIn(BaseModel):
    """A new file: its bytes as base64, under 5 MB."""

    account: str
    name: str = Field(min_length=1)
    content: str = Field(max_length=UPLOAD_CAP * 4 // 3 + 8)
    mime_type: str = "application/octet-stream"
    folder: str | None = None


class DriveIdOut(BaseModel):
    """The id of the file that was made."""

    id: str


def _is_text(mime_type: str) -> bool:
    return mime_type.startswith(TEXT_TYPES)


def _meta_out(meta: DriveMeta) -> DriveMetaOut:
    return DriveMetaOut(
        id=meta.id,
        name=meta.name,
        mime_type=meta.mime_type,
        modified=meta.modified,
        size=meta.size,
    )


def _contents(
    file: DriveFile, source: str, account: str, offset: int
) -> tuple[str, int | None]:
    """A text file's contents wrapped as untrusted, and where the rest starts."""
    if not _is_text(file.mime_type):
        raise refuse(
            422,
            f"{file.name} is {file.mime_type}, not text: use --download to save it",
        )
    wrapped = wrap_untrusted(
        file.data.decode("utf-8", errors="replace"),
        source,
        offset=offset,
        more=lambda at: (
            f"ea drive read {file.meta.id} --account {account} --body --offset {at}"
        ),
    )
    return wrapped.text, wrapped.next_offset


def _download(file: DriveFile, source: str, folder: Path) -> DriveDownloadOut:
    """`file` saved in `folder`, and where it went."""
    saved = save_file(folder, file.name, file.data)
    return DriveDownloadOut(
        name=safe_name(file.name),
        size=len(file.data),
        source=f"{source} file",
        path=str(saved),
    )


def _fetch(
    provider: DriveProvider, credential: str, file_id: str, *, contents: bool
) -> tuple[DriveMeta, DriveFile | None]:
    """A file's metadata, with its contents only when `contents`."""
    if not contents:
        return provider.metadata(credential, file_id), None
    file = provider.fetch(credential, file_id)
    return file.meta, file


def _use[T](
    credentials: Credentials,
    session: AgentSession,
    secret: str,
    verb: str,
    call: Callable[[str], T],
) -> T:
    """`call` with the secret's credential, refusals mapped to their routes' answers."""
    try:
        return credentials.use(session.agent, secret, verb, call)
    except REFUSALS as error:
        raise refusal(error) from error


def drive_router(
    credentials: Credentials,
    provider: DriveProvider,
    session_dependency: Callable[..., AgentSession],
    agents_root: Path,
    features: Features,
) -> APIRouter:
    """Routes for `ea drive`, run through `provider`; downloads save under `agents_root`; refused while drive is not on."""
    router = APIRouter(
        prefix="/agent/drive", dependencies=[Depends(features.gate("drive"))]
    )

    @router.get("/find", response_model=list[DriveMetaOut])
    def find(
        account: str,
        session: Annotated[AgentSession, Depends(session_dependency)],
        query: str = "",
        limit: int = 20,
    ) -> list[DriveMetaOut]:
        found = _use(
            credentials,
            session,
            read_secret(account),
            "drive find",
            lambda credential: provider.find(credential, query, limit),
        )
        return [_meta_out(m) for m in found]

    @router.get("/read", response_model=DriveReadOut)
    def read(  # noqa: PLR0913, PLR0917 -- query parameters of one route
        account: str,
        file_id: str,
        session: Annotated[AgentSession, Depends(session_dependency)],
        body: bool = False,
        offset: int = 0,
        download: bool = False,
    ) -> DriveReadOut:
        meta, file = _use(
            credentials,
            session,
            read_secret(account),
            "drive read",
            lambda credential: _fetch(
                provider, credential, file_id, contents=body or download
            ),
        )
        out = DriveReadOut(meta=_meta_out(meta))
        if file is not None:
            source = f"drive {account} {file_id}"
            if body:
                out.body, out.next_offset = _contents(
                    file, source, account, max(0, offset)
                )
            if download:
                out.download = _download(
                    file, source, task_folder(agents_root, session)
                )
        return out

    @router.post("/upload", response_model=DriveIdOut)
    def upload(
        body: DriveUploadIn,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> DriveIdOut:
        try:
            data = base64.b64decode(body.content, validate=True)
        except (binascii.Error, ValueError):
            raise refuse(422, "the file content is not valid base64") from None
        if len(data) > UPLOAD_CAP:
            raise refuse(422, "the file is over 5 MB: too large to upload")
        made = _use(
            credentials,
            session,
            act_secret(body.account),
            "drive upload",
            lambda credential: provider.upload(
                credential, body.name, data, body.mime_type, body.folder
            ),
        )
        return DriveIdOut(id=made)

    return router
