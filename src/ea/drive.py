"""The drive provider interface, and a fake provider behind it.

Like mail: a provider takes the credential the daemon hands it for one call and does the
work; nothing else holds the credential. The Google adapter (`ea.google_drive`) plugs in
behind the same interface. Names, contents and bytes of a file are outside data.
`read_secret` and `act_secret` are where an account names its secrets: finding and
reading use the read consent, upload the act consent.
"""

from dataclasses import dataclass, field
from typing import Protocol

from ea.google import token_secret
from ea.mail import ProviderError

__all__ = [
    "DriveFile",
    "DriveMeta",
    "DriveProvider",
    "FakeDriveProvider",
    "ProviderError",
    "act_secret",
    "read_secret",
]


@dataclass(frozen=True)
class DriveMeta:
    """A file's metadata: what a read verb returns before any contents."""

    id: str
    name: str
    mime_type: str
    modified: str
    size: int


@dataclass(frozen=True)
class DriveFile:
    """A file's contents as bytes, in the form `mime_type` names.

    A native Google document comes as an export (`text/plain`, `text/csv`), so
    `mime_type` and `name` describe these bytes, `meta` the file in Drive.
    """

    meta: DriveMeta
    name: str
    mime_type: str
    data: bytes


class DriveProvider(Protocol):
    """What every drive provider does, for the credential it is handed."""

    def find(self, credential: str, query: str, limit: int) -> list[DriveMeta]:
        """Metadata of the files matching `query`, newest first."""
        ...

    def metadata(self, credential: str, file_id: str) -> DriveMeta:
        """One file's metadata, no contents."""
        ...

    def fetch(self, credential: str, file_id: str) -> DriveFile:
        """One file's contents."""
        ...

    def upload(
        self,
        credential: str,
        name: str,
        data: bytes,
        mime_type: str,
        folder: str | None,
    ) -> str:
        """Make a new file (in `folder` when given); return its id."""
        ...


def read_secret(account: str) -> str:
    """The name of the secret that lets `account`'s drive be read."""
    return token_secret(account, "read")


def act_secret(account: str) -> str:
    """The name of the secret that lets files be made in `account`'s drive."""
    return token_secret(account, "act")


@dataclass
class FakeDriveProvider:
    """A drive in memory. It accepts only `credential` when one is set.

    `seen` lists the credentials it was handed, so a test can show the value reached it;
    `uploads` keeps what was uploaded as `(name, data, mime_type, folder)`.
    """

    files: list[DriveFile] = field(default_factory=list)
    credential: str | None = None
    seen: list[str] = field(default_factory=list)
    uploads: list[tuple[str, bytes, str, str | None]] = field(default_factory=list)
    down: ProviderError | None = None  # when set, every call fails with it

    def _check(self, credential: str) -> None:
        self.seen.append(credential)
        if self.down is not None:
            raise self.down
        if self.credential is not None and credential != self.credential:
            raise ProviderError("the provider rejected the credential", "auth")

    def _file(self, file_id: str) -> DriveFile:
        for file in self.files:
            if file.meta.id == file_id:
                return file
        raise ProviderError(f"no file {file_id}", "not_found")

    def find(self, credential: str, query: str, limit: int) -> list[DriveMeta]:
        """Files whose name contains `query`."""
        self._check(credential)
        needle = query.lower()
        found = [f.meta for f in self.files if needle in f.meta.name.lower()]
        return found[:limit]

    def metadata(self, credential: str, file_id: str) -> DriveMeta:
        """The metadata of the file with `file_id`."""
        self._check(credential)
        return self._file(file_id).meta

    def fetch(self, credential: str, file_id: str) -> DriveFile:
        """The file with `file_id`."""
        self._check(credential)
        return self._file(file_id)

    def upload(
        self,
        credential: str,
        name: str,
        data: bytes,
        mime_type: str,
        folder: str | None,
    ) -> str:
        """Keep an upload."""
        self._check(credential)
        self.uploads.append((name, data, mime_type, folder))
        return f"up-{len(self.uploads)}"
