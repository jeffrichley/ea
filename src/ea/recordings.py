"""HTTP recordings: a real provider's API replayed over the real httpx client.

The pattern every provider adapter's tests follow (AgentMail, Gmail, Calendar, Drive).
An adapter takes an `httpx.Client`; a test hands it one whose transport is a
`ReplayTransport` over a recording in `tests/recordings/<provider>/<scenario>.json`, so
the adapter's own request building, parsing and error mapping all run, with no network.
`just record <provider>` swaps the transport for a `RecordingTransport` around the real
one, by hand, and rewrites the recordings. CI never records.

A recording is a list of exchanges: the request (method, url with its query, and the
JSON body when there is one) and the response (status, the few headers worth keeping,
and a JSON body or text). It never holds a credential: the Authorization header is not
stored, and `scrub` removes any string the caller names from what is.
"""

import json
import re
from collections import defaultdict, deque
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

KEPT_HEADERS = ("content-type", "retry-after")

# What a live recording may keep of an address: the reserved example domains, and Google's
# own (calendar ids, iCalUIDs). Anything else is a real person's and is renamed.
_ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
_KEPT_DOMAINS = ("example.com", "example.net", "example.org", "google.com")


class RecordingError(AssertionError):
    """A request no recording answers: the adapter asked for something never recorded."""


def _key(method: str, url: str) -> tuple[str, str]:
    """A request's identity: method and url with its query sorted."""
    parts = urlsplit(url)
    query = urlencode(sorted(parse_qsl(parts.query)))
    return method.upper(), urlunsplit(
        (parts.scheme, parts.netloc, parts.path, query, "")
    )


def load(path: Path) -> list[dict[str, Any]]:
    """The exchanges in the recording at `path`."""
    exchanges: list[dict[str, Any]] = json.loads(path.read_text())["exchanges"]
    return exchanges


def save(path: Path, exchanges: list[dict[str, Any]]) -> None:
    """Write `exchanges` as a recording at `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exchanges": exchanges}, indent=2) + "\n")


class ReplayTransport(httpx.BaseTransport):
    """Answers each request from a recording; a request it has no answer for fails.

    Exchanges for one request answer in recorded order (or, when their recorded bodies
    differ, the one whose body equals what was sent); the last repeats, so a lookup the
    adapter makes on every call needs recording once. A recorded JSON body must equal
    the request's, which pins what the adapter sends.
    """

    def __init__(self, exchanges: list[dict[str, Any]]) -> None:
        """Replay `exchanges`."""
        self._queues: dict[tuple[str, str], deque[dict[str, Any]]] = defaultdict(deque)
        for exchange in exchanges:
            request = exchange["request"]
            self._queues[_key(request["method"], request["url"])].append(exchange)
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Answer `request` from the recording."""
        self.requests.append(request)
        queue = self._queues.get(_key(request.method, str(request.url)))
        if not queue:
            raise RecordingError(f"no recording for {request.method} {request.url}")
        try:
            sent = json.loads(request.content or b"null")
        except ValueError:  # not JSON (an upload's multipart body): nothing to match on
            sent = None
        # Of several exchanges for one request, the first whose recorded body equals the
        # one sent answers (two sends with different bodies), else the first in order.
        exchange = next(
            (e for e in queue if e["request"].get("json") == sent), queue[0]
        )
        if len(queue) > 1:
            queue.remove(exchange)
        recorded = exchange["request"].get("json")
        if recorded is not None and sent != recorded:
            raise RecordingError(
                f"{request.method} {request.url} sent a body the recording does not hold"
            )
        response = exchange["response"]
        headers = response.get("headers", {})
        if "json" in response:
            return httpx.Response(
                response["status"], headers=headers, json=response["json"]
            )
        return httpx.Response(
            response["status"],
            headers=headers,
            content=response.get("text", "").encode(),
        )


class RecordingTransport(httpx.BaseTransport):
    """Passes requests to `inner` (the real network) and keeps each exchange."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        """Record what goes through `inner`."""
        self._inner = inner
        self.exchanges: list[dict[str, Any]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Send `request` for real; keep it and its answer."""
        response = self._inner.handle_request(request)
        response.read()
        sent: dict[str, Any] = {"method": request.method, "url": str(request.url)}
        if request.content:
            sent["json"] = json.loads(request.content)
        answer: dict[str, Any] = {
            "status": response.status_code,
            "headers": {k: v for k, v in response.headers.items() if k in KEPT_HEADERS},
        }
        try:
            answer["json"] = response.json()
        except ValueError:
            answer["text"] = response.text
        self.exchanges.append({"request": sent, "response": answer})
        return response


def scrub(exchanges: list[dict[str, Any]], secrets: list[str]) -> list[dict[str, Any]]:
    """`exchanges` with every string in `secrets` replaced, wherever it appears."""
    text = json.dumps(exchanges)
    for secret in secrets:
        if secret:
            text = text.replace(json.dumps(secret)[1:-1], "REDACTED")
    kept: list[dict[str, Any]] = json.loads(text)
    return kept


def _real(domain: str) -> bool:
    """Whether `domain` is not one of the domains a recording may keep."""
    low = domain.lower()
    return not any(low == d or low.endswith("." + d) for d in _KEPT_DOMAINS)


def real_addresses(text: str) -> set[str]:
    """The addresses in `text` that a public recording must not hold."""
    return {m.group(0) for m in _ADDRESS.finditer(text) if _real(m.group(1))}


def scrub_addresses(
    exchanges: list[dict[str, Any]], keep: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """`exchanges` with every real address (not in `keep`) renamed `person-<n>@example.com`.

    A live recording of a mailbox or a calendar holds its owner's address in headers,
    profiles, attendee lists and queries; the repo is public, so each one gets the same
    stand-in wherever it appears, case aside.
    """
    text = json.dumps(exchanges)
    names: dict[str, str] = {}
    for found in sorted(real_addresses(text) - keep):
        names.setdefault(found.lower(), f"person-{len(names) + 1}@example.com")
    for found, name in names.items():
        text = re.sub(re.escape(found), name, text, flags=re.IGNORECASE)
    kept: list[dict[str, Any]] = json.loads(text)
    return kept
