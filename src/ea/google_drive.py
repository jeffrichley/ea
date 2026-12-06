"""Google Drive behind the drive provider interface.

The credential is a Google token secret's value (`ea.google`): `GoogleRest` opens the
bearer and maps every failure to a `ProviderError`. The adapter takes an `httpx.Client`,
so its tests replay recordings over the real client (`ea.recordings`).
API: https://developers.google.com/workspace/drive/api/reference/rest/v3 (Drive v3,
`files.list`, `files.get` with `alt=media`, `files.export`, and a multipart upload).

Reading uses the `drive.readonly` consent, uploading the `drive.file` one, which only
reaches files this app made.
"""

import json
import secrets
from typing import Any
from urllib.parse import quote

import httpx

from ea.drive import DriveFile, DriveMeta
from ea.google import GoogleRest
from ea.mail import ProviderError

BASE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FIELDS = "id,name,mimeType,modifiedTime,size"
PAGE = 100  # files a find asks for at most
DOWNLOAD_CAP = 25 * 1024 * 1024  # bytes: a larger file is not downloaded
NATIVE = "application/vnd.google-apps."
FOLDER = f"{NATIVE}folder"
# What a native document is exported as (Drive's export limit is 10 MB): mime, extension.
EXPORTS = {
    f"{NATIVE}document": ("text/plain", ".txt"),
    f"{NATIVE}presentation": ("text/plain", ".txt"),
    f"{NATIVE}spreadsheet": ("text/csv", ".csv"),
}


def _quoted(text: str) -> str:
    """`text` as a Drive query string literal."""
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _meta(raw: dict[str, Any]) -> DriveMeta:
    """Drive's file resource as metadata (`size` is a string, and absent for documents)."""
    return DriveMeta(
        id=raw["id"],
        name=raw.get("name") or "",
        mime_type=raw.get("mimeType") or "",
        modified=raw.get("modifiedTime") or "",
        size=int(raw.get("size") or 0),
    )


def _file_url(file_id: str, *tail: str) -> str:
    return "/".join([BASE, "files", quote(file_id, safe=""), *tail])


class GoogleDriveProvider:
    """A Google Drive, reached with the token each call is handed."""

    def __init__(self, client: httpx.Client) -> None:
        """Make every call through `client` (a test hands one over a replay transport)."""
        self._rest = GoogleRest(client, "Drive")

    def find(self, credential: str, query: str, limit: int) -> list[DriveMeta]:
        """Files whose name or text holds `query`, newest first, at most `limit`."""
        q = "trashed = false"
        if query:
            term = _quoted(query)
            q += f" and (name contains {term} or fullText contains {term})"
        found = self._rest.request(
            credential,
            "GET",
            f"{BASE}/files",
            params={
                "q": q,
                "pageSize": str(max(1, min(limit, PAGE))),
                "orderBy": "modifiedTime desc",
                "fields": f"files({FIELDS})",
            },
        ).json()
        return [_meta(raw) for raw in found.get("files") or []][:limit]

    def metadata(self, credential: str, file_id: str) -> DriveMeta:
        """One file's metadata."""
        raw = self._rest.request(
            credential, "GET", _file_url(file_id), params={"fields": FIELDS}
        ).json()
        return _meta(raw)

    def fetch(self, credential: str, file_id: str) -> DriveFile:
        """A file's bytes; a native document is exported as text (or csv for a sheet)."""
        meta = self.metadata(credential, file_id)
        if meta.mime_type in EXPORTS:
            mime, extension = EXPORTS[meta.mime_type]
            response = self._rest.request(
                credential,
                "GET",
                _file_url(file_id, "export"),
                params={"mimeType": mime},
            )
            return DriveFile(meta, meta.name + extension, mime, response.content)
        if meta.mime_type.startswith(NATIVE):
            kind = (
                "a folder" if meta.mime_type == FOLDER else "a Google file of that kind"
            )
            raise ProviderError(f"{meta.name} is {kind}: it has no contents to read")
        if meta.size > DOWNLOAD_CAP:
            raise ProviderError(f"{meta.name} is over 25 MB: too large to download")
        response = self._rest.request(
            credential, "GET", _file_url(file_id), params={"alt": "media"}
        )
        return DriveFile(meta, meta.name, meta.mime_type, response.content)

    def upload(
        self,
        credential: str,
        name: str,
        data: bytes,
        mime_type: str,
        folder: str | None,
    ) -> str:
        """Make a file with a multipart upload; its id."""
        boundary = f"ea-{secrets.token_hex(16)}"
        metadata: dict[str, Any] = {"name": name, "mimeType": mime_type}
        if folder:
            metadata["parents"] = [folder]
        body = (
            (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(metadata)}\r\n"
                f"--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n"
            ).encode()
            + data
            + f"\r\n--{boundary}--".encode()
        )
        made = self._rest.request(
            credential,
            "POST",
            UPLOAD,
            params={"uploadType": "multipart", "fields": "id"},
            content=body,
            content_type=f"multipart/related; boundary={boundary}",
        ).json()
        return str(made["id"])
