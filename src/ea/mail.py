"""The mail provider interface, and a fake provider behind it.

A provider takes the credential the daemon hands it for one call and does the work;
nothing else holds the credential. Real providers (Google, AgentMail) plug in behind
the same interface. `account_secret` is the one place an account names its secret.
"""

from dataclasses import dataclass, field
from typing import Protocol


class ProviderError(Exception):
    """The provider could not do the call (a rejected credential, an outage).

    `kind` says which, for a caller that cares: `auth` (the credential was refused),
    `not_found`, `rate_limited`, `unavailable` (an outage or no route to it), or
    `failed` (anything else). The message is for people.
    """

    def __init__(self, message: str, kind: str = "failed") -> None:
        """Fail with `message`; `kind` is one of those above."""
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class MailMeta:
    """A message's metadata: what a read verb returns before any body."""

    id: str
    sender: str
    subject: str
    date: str
    size: int
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class MailAttachment:
    """A file that came with a message. Its name and bytes are outside data."""

    name: str
    data: bytes


@dataclass(frozen=True)
class MailBody:
    """A message read in full."""

    meta: MailMeta
    text: str
    attachments: tuple[MailAttachment, ...] = ()


class MailProvider(Protocol):
    """What every mail provider does, for the credential it is handed."""

    def search(self, credential: str, query: str, limit: int) -> list[MailMeta]:
        """Metadata of the messages matching `query`, newest first."""
        ...

    def read(self, credential: str, message_id: str) -> MailBody:
        """One message in full."""
        ...

    def draft(self, credential: str, to: str, subject: str, text: str) -> str:
        """Save a draft; return its id."""
        ...

    def send(self, credential: str, to: str, subject: str, text: str) -> str:
        """Send a message; return its id."""
        ...

    def reply(self, credential: str, message_id: str, text: str) -> str:
        """Reply to a message; return the reply's id."""
        ...

    def label(self, credential: str, message_id: str, label: str) -> None:
        """Put `label` on a message."""
        ...


def account_secret(account: str) -> str:
    """The name of the secret that holds `account`'s credential."""
    return f"mail-{account}"


@dataclass
class FakeMailProvider:
    """A mailbox in memory. It accepts only `credential` when one is set.

    `seen` lists the credentials it was handed, so a test can show the value reached it.
    """

    messages: list[MailBody] = field(default_factory=list)
    credential: str | None = None
    seen: list[str] = field(default_factory=list)
    sent: list[tuple[str, str, str]] = field(default_factory=list)
    drafts: list[tuple[str, str, str]] = field(default_factory=list)
    labels: list[tuple[str, str]] = field(default_factory=list)
    down: ProviderError | None = None  # when set, every call fails with it

    def _check(self, credential: str) -> None:
        self.seen.append(credential)
        if self.down is not None:
            raise self.down
        if self.credential is not None and credential != self.credential:
            raise ProviderError("the provider rejected the credential", "auth")

    def search(self, credential: str, query: str, limit: int) -> list[MailMeta]:
        """Messages whose sender or subject contains `query`."""
        self._check(credential)
        needle = query.lower()
        found = [
            m.meta
            for m in self.messages
            if needle in m.meta.sender.lower() or needle in m.meta.subject.lower()
        ]
        return found[:limit]

    def read(self, credential: str, message_id: str) -> MailBody:
        """The message with `message_id`."""
        self._check(credential)
        for message in self.messages:
            if message.meta.id == message_id:
                return message
        raise ProviderError(f"no message {message_id}", "not_found")

    def draft(self, credential: str, to: str, subject: str, text: str) -> str:
        """Keep a draft."""
        self._check(credential)
        self.drafts.append((to, subject, text))
        return f"draft-{len(self.drafts)}"

    def send(self, credential: str, to: str, subject: str, text: str) -> str:
        """Record a message as sent."""
        self._check(credential)
        self.sent.append((to, subject, text))
        return f"sent-{len(self.sent)}"

    def reply(self, credential: str, message_id: str, text: str) -> str:
        """Record a reply as sent."""
        self._check(credential)
        self.sent.append((message_id, "", text))
        return f"sent-{len(self.sent)}"

    def label(self, credential: str, message_id: str, label: str) -> None:
        """Keep a label."""
        self._check(credential)
        self.labels.append((message_id, label))
