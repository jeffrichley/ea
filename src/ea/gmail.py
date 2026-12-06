"""Gmail behind the mail provider interface: the principal's own mail.

The credential is a Google token secret's value (`ea connect google`): a read token for
`search` and `read`, an act token for `draft`, `send`, `reply` and `label`. The adapter
takes an `httpx.Client`, so its tests replay recordings over the real client.
API: https://developers.google.com/gmail/api/reference/rest (base
`https://gmail.googleapis.com/gmail/v1/users/me`). Calls go through `ea.google.GoogleApi`.

`search` hands the query to Gmail as it is, so Gmail's own operators (`from:`, `is:`,
`newer_than:`) work for the principal's agents.
"""

import base64
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from ea.google import GoogleApi
from ea.mail import MailAttachment, MailBody, MailMeta, MailProvider, ProviderError

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
PAGE = 100  # Gmail's default page; a larger limit follows `nextPageToken`
ATTACHMENT_CAP = 10 * 1024 * 1024  # bytes: a larger attachment is left out, and said so
_META_HEADERS = ("From", "Subject", "Date")
_REPLY_HEADERS = ("From", "Reply-To", "Subject", "Message-ID", "References")


def _decode(data: str) -> bytes:
    """Gmail's base64url (padding optional) as bytes."""
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _headers(raw: dict[str, Any]) -> dict[str, str]:
    """A message's headers by lower-case name."""
    found = (raw.get("payload") or {}).get("headers") or []
    return {h["name"].lower(): h["value"] for h in found}


def _date(raw: dict[str, Any]) -> str:
    """ISO time the message arrived (`internalDate` is epoch milliseconds)."""
    millis = raw.get("internalDate")
    if millis is None:
        return _headers(raw).get("date", "")
    return (
        datetime.fromtimestamp(int(millis) / 1000, UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _meta(raw: dict[str, Any]) -> MailMeta:
    headers = _headers(raw)
    return MailMeta(
        id=raw["id"],
        sender=headers.get("from", ""),
        subject=headers.get("subject", ""),
        date=_date(raw),
        size=int(raw.get("sizeEstimate") or 0),
        labels=tuple(raw.get("labelIds") or ()),
    )


def _parts(part: dict[str, Any]) -> list[dict[str, Any]]:
    """`part` and every part inside it, in order."""
    found = [part]
    for inner in part.get("parts") or []:
        found.extend(_parts(inner))
    return found


def _text(parts: list[dict[str, Any]]) -> str:
    """The message's plain text, else its HTML (stripped later); body parts, not files."""
    wanted: dict[str, list[str]] = {"text/plain": [], "text/html": []}
    for part in parts:
        data = (part.get("body") or {}).get("data")
        kind = part.get("mimeType")
        if data and not part.get("filename") and kind in wanted:
            wanted[kind].append(_decode(data).decode("utf-8", "replace"))
    return "".join(wanted["text/plain"]) or "".join(wanted["text/html"])


def _message(to: str, subject: str, text: str) -> EmailMessage:
    """A plain-text message; Gmail adds From, Date and Message-ID itself."""
    message = EmailMessage()
    try:
        message["To"] = to
        message["Subject"] = subject
    except ValueError:
        raise ProviderError("the address or subject holds a line break") from None
    message.set_content(text)
    return message


def _raw(message: EmailMessage) -> str:
    return base64.urlsafe_b64encode(message.as_bytes()).decode()


class HistoryProvider(MailProvider, Protocol):
    """A mail provider that can say what arrived since a history id (Gmail's way).

    What `GmailSource` polls through; a stand-in that implements these is wired the same
    as `GmailProvider`.
    """

    def history_id(self, credential: str) -> str:
        """The mailbox's current history id: where a poll's cursor starts."""
        ...

    def added_since(
        self, credential: str, start: str
    ) -> tuple[list[tuple[str, str]], str]:
        """(history record id, message id) pairs added after `start`, and the id to go on from."""
        ...

    def meta(self, credential: str, message_id: str) -> MailMeta | None:
        """One message's metadata; None when it is gone."""
        ...


class GmailProvider:
    """A Gmail mailbox, reached with the Google token each call is handed."""

    def __init__(self, client: httpx.Client) -> None:
        """Make every call through `client` (a test hands one over a replay transport)."""
        self._api = GoogleApi(client, "Gmail")

    def _get(
        self, credential: str, path: str, params: list[tuple[str, str]]
    ) -> dict[str, Any]:
        found: dict[str, Any] = self._api.json(
            credential, "GET", BASE + path, params=params
        )
        return found

    def _metadata(
        self, credential: str, message_id: str, headers: tuple[str, ...]
    ) -> dict[str, Any]:
        params = [("format", "metadata")] + [("metadataHeaders", h) for h in headers]
        return self._get(credential, f"/messages/{quote(message_id, safe='')}", params)

    def search(self, credential: str, query: str, limit: int) -> list[MailMeta]:
        """Newest messages matching Gmail's `query`, at most `limit`."""
        ids: list[str] = []
        token: str | None = None
        while len(ids) < limit:
            params = [("maxResults", str(max(1, min(limit - len(ids), PAGE))))]
            if query:
                params.append(("q", query))
            if token:
                params.append(("pageToken", token))
            page = self._get(credential, "/messages", params)
            ids.extend(m["id"] for m in page.get("messages") or [])
            token = page.get("nextPageToken")
            if not token:
                break
        return [
            _meta(self._metadata(credential, i, _META_HEADERS)) for i in ids[:limit]
        ]

    def history_id(self, credential: str) -> str:
        """The mailbox's current history id: where a poll's cursor starts."""
        profile = self._get(credential, "/profile", [])
        return str(profile["historyId"])

    def added_since(
        self, credential: str, start: str
    ) -> tuple[list[tuple[str, str]], str]:
        """Messages added after history id `start`, and the history id to continue from.

        The messages are (history record id, message id) pairs, oldest first.

        An id Gmail no longer keeps (about a week) is a `not_found` ProviderError.
        """
        found: list[tuple[str, str]] = []
        token: str | None = None
        while True:
            params = [
                ("startHistoryId", start),
                ("historyTypes", "messageAdded"),
                ("maxResults", "500"),
            ]
            if token:
                params.append(("pageToken", token))
            page = self._get(credential, "/history", params)
            for record in page.get("history") or []:
                found.extend(
                    (str(record["id"]), added["message"]["id"])
                    for added in record.get("messagesAdded") or []
                )
            token = page.get("nextPageToken")
            if not token:
                return found, str(page.get("historyId") or start)

    def meta(self, credential: str, message_id: str) -> MailMeta | None:
        """One message's metadata; None when it is gone (deleted since it arrived)."""
        try:
            return _meta(self._metadata(credential, message_id, _META_HEADERS))
        except ProviderError as error:
            if error.kind == "not_found":
                return None
            raise

    def read(self, credential: str, message_id: str) -> MailBody:
        """One message in full: its text (or its HTML, stripped later) and attachments."""
        path = f"/messages/{quote(message_id, safe='')}"
        raw = self._get(credential, path, [("format", "full")])
        parts = _parts(raw.get("payload") or {})
        text = _text(parts)
        files: list[MailAttachment] = []
        for part in parts:
            name = part.get("filename")
            body = part.get("body") or {}
            if not name or not (body.get("attachmentId") or body.get("data")):
                continue
            if int(body.get("size") or 0) > ATTACHMENT_CAP:
                text += f"\n[attachment {name} left out: over 10 MB]"
                continue
            data = body.get("data")
            if data is None:
                got = self._get(
                    credential,
                    f"{path}/attachments/{quote(body['attachmentId'], safe='')}",
                    [],
                )
                data = got.get("data", "")
            files.append(MailAttachment(name, _decode(data)))
        return MailBody(_meta(raw), text, tuple(files))

    def draft(self, credential: str, to: str, subject: str, text: str) -> str:
        """Save a draft; its id."""
        made = self._api.json(
            credential,
            "POST",
            BASE + "/drafts",
            json={"message": {"raw": _raw(_message(to, subject, text))}},
        )
        return str(made["id"])

    def send(self, credential: str, to: str, subject: str, text: str) -> str:
        """Send a new message; its id."""
        sent = self._api.json(
            credential,
            "POST",
            BASE + "/messages/send",
            json={"raw": _raw(_message(to, subject, text))},
        )
        return str(sent["id"])

    def reply(self, credential: str, message_id: str, text: str) -> str:
        """Reply to a message, in its thread; the reply's id."""
        original = self._metadata(credential, message_id, _REPLY_HEADERS)
        held = _headers(original)
        subject = held.get("subject", "")
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        message = _message(held.get("reply-to") or held.get("from", ""), subject, text)
        if mid := held.get("message-id"):
            message["In-Reply-To"] = mid
            message["References"] = " ".join(
                filter(None, [held.get("references"), mid])
            )
        body: dict[str, str] = {"raw": _raw(message)}
        if original.get("threadId"):
            body["threadId"] = original["threadId"]
        sent = self._api.json(credential, "POST", BASE + "/messages/send", json=body)
        return str(sent["id"])

    def _label_id(self, credential: str, name: str) -> str:
        """The id of the label called `name`, made when there is none."""
        known = self._get(credential, "/labels", [])
        for label in known.get("labels") or []:
            if label["name"].lower() == name.lower():
                return str(label["id"])
        made = self._api.json(
            credential,
            "POST",
            BASE + "/labels",
            json={
                "name": name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        )
        return str(made["id"])

    def label(self, credential: str, message_id: str, label: str) -> None:
        """Put the label called `label` (made if new) on a message."""
        label_id = self._label_id(credential, label)
        self._api.json(
            credential,
            "POST",
            f"{BASE}/messages/{quote(message_id, safe='')}/modify",
            json={"addLabelIds": [label_id]},
        )
