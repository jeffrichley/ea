"""AgentMail behind the mail provider interface: Pepper's own mailbox.

The credential is the account's AgentMail API key, pasted with `ea secret set
mail-<account>`; the mailbox is the first inbox that key can see. The adapter takes an
`httpx.Client`, so its tests replay recordings over the real client (`ea.recordings`).
API: https://docs.agentmail.to (base `https://api.agentmail.to/v0`, bearer key).

AgentMail has no text search on a listing, so `search` pages through the newest
messages and matches sender and subject itself, like every provider here.
"""

from http import HTTPStatus
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from ea.mail import MailAttachment, MailBody, MailMeta, ProviderError

BASE = "https://api.agentmail.to/v0"
PAGE = 100  # messages per listing request, AgentMail's maximum
MAX_PAGES = 5  # a search looks this far back, no further
ATTACHMENT_CAP = 10 * 1024 * 1024  # bytes: a larger attachment is left out, and said so
MESSAGE_CAP = 200  # characters of AgentMail's own error text we pass on


def _path(*parts: str) -> str:
    """`parts` as one path, each part escaped (an inbox id is an address)."""
    return "/" + "/".join(quote(p, safe="@") for p in parts)


def _meta(raw: dict[str, Any]) -> MailMeta:
    return MailMeta(
        id=raw["message_id"],
        sender=raw.get("from") or "",
        subject=raw.get("subject") or "",
        date=raw.get("timestamp") or "",
        size=int(raw.get("size") or 0),
        labels=tuple(raw.get("labels") or ()),
    )


def _reason(response: httpx.Response) -> str:
    """AgentMail's own words for a refused call, cut short."""
    try:
        return str(response.json().get("message", response.status_code))[:MESSAGE_CAP]
    except (ValueError, AttributeError):
        return str(response.status_code)


class AgentMailProvider:
    """A mailbox on AgentMail, reached with the key each call is handed."""

    def __init__(self, client: httpx.Client) -> None:
        """Make every call through `client` (a test hands one over a replay transport)."""
        self._client = client

    def _send(self, request: httpx.Request) -> httpx.Response:
        """Send `request`; a failure becomes a `ProviderError` naming its kind."""
        try:
            response = self._client.send(request)
        except httpx.HTTPError:
            raise ProviderError("AgentMail is unreachable", "unavailable") from None
        if response.is_success:
            return response
        status = response.status_code
        if status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            raise ProviderError(
                "AgentMail refused the API key: ask the principal to set it again "
                "with `ea secret set`",
                "auth",
            )
        if status == HTTPStatus.NOT_FOUND:
            raise ProviderError("AgentMail has no such inbox or message", "not_found")
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            wait = response.headers.get("retry-after")
            after = f", retry in {wait}s" if wait and wait.isdigit() else ""
            raise ProviderError(
                f"AgentMail is rate limiting this key{after}", "rate_limited"
            )
        if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise ProviderError(f"AgentMail failed ({status})", "unavailable")
        raise ProviderError(f"AgentMail refused the call: {_reason(response)}")

    def _api(
        self,
        credential: str,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> Any:  # noqa: ANN401 -- AgentMail's JSON: an object, by route
        """Call `path` (with its query) as the key's owner; AgentMail's JSON answer."""
        request = self._client.build_request(
            method,
            BASE + path,
            json=body,
            headers={"Authorization": f"Bearer {credential}"},
        )
        return self._send(request).json()

    def _inbox(self, credential: str) -> str:
        """The address of the key's first inbox."""
        found = self._api(credential, "GET", "/inboxes?limit=1")
        inboxes = found.get("inboxes") or []
        if not inboxes:
            raise ProviderError("this AgentMail key has no inbox: create one first")
        return str(inboxes[0]["inbox_id"])

    def search(self, credential: str, query: str, limit: int) -> list[MailMeta]:
        """Newest messages whose sender or subject contains `query`, at most `limit`."""
        inbox = self._inbox(credential)
        needle = query.lower()
        found: list[MailMeta] = []
        token: str | None = None
        for _ in range(MAX_PAGES if needle else 1):
            params = {
                "limit": str(PAGE if needle else max(1, min(limit, PAGE))),
                "ascending": "false",
            }
            if token:
                params["page_token"] = token
            page = self._api(
                credential,
                "GET",
                f"{_path('inboxes', inbox, 'messages')}?{urlencode(params)}",
            )
            for raw in page.get("messages") or []:
                meta = _meta(raw)
                if (
                    not needle
                    or needle in meta.sender.lower()
                    or needle in meta.subject.lower()
                ):
                    found.append(meta)
            token = page.get("next_page_token")
            if len(found) >= limit or not token:
                break
        return found[:limit]

    def read(self, credential: str, message_id: str) -> MailBody:
        """One message in full: its text (or its HTML, stripped later) and attachments."""
        inbox = self._inbox(credential)
        path = _path("inboxes", inbox, "messages", message_id)
        raw = self._api(credential, "GET", path)
        text = raw.get("text") or raw.get("html") or ""
        files: list[MailAttachment] = []
        for item in raw.get("attachments") or []:
            if int(item.get("size") or 0) > ATTACHMENT_CAP:
                text += (
                    f"\n[attachment {item.get('filename', '')} left out: over 10 MB]"
                )
                continue
            link = self._api(
                credential, "GET", f"{path}/attachments/{quote(item['attachment_id'])}"
            )
            # The download URL is signed and on another host: the key stays home.
            data = self._send(
                self._client.build_request("GET", link["download_url"])
            ).content
            files.append(MailAttachment(item.get("filename") or "attachment", data))
        return MailBody(_meta(raw), text, tuple(files))

    def draft(self, credential: str, to: str, subject: str, text: str) -> str:
        """Save a draft in the inbox; its id."""
        inbox = self._inbox(credential)
        made = self._api(
            credential,
            "POST",
            _path("inboxes", inbox, "drafts"),
            body={"to": [to], "subject": subject, "text": text},
        )
        return str(made["draft_id"])

    def send(self, credential: str, to: str, subject: str, text: str) -> str:
        """Send a new message from the inbox; its id."""
        inbox = self._inbox(credential)
        sent = self._api(
            credential,
            "POST",
            _path("inboxes", inbox, "messages", "send"),
            body={"to": [to], "subject": subject, "text": text},
        )
        return str(sent["message_id"])

    def reply(self, credential: str, message_id: str, text: str) -> str:
        """Reply to a message; the reply's id."""
        inbox = self._inbox(credential)
        sent = self._api(
            credential,
            "POST",
            _path("inboxes", inbox, "messages", message_id, "reply"),
            body={"text": text},
        )
        return str(sent["message_id"])

    def label(self, credential: str, message_id: str, label: str) -> None:
        """Put `label` on a message."""
        inbox = self._inbox(credential)
        self._api(
            credential,
            "PATCH",
            _path("inboxes", inbox, "messages", message_id),
            body={"add_labels": [label]},
        )
