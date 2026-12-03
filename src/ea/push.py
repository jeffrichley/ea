"""Web Push: reaching the principal's devices when it matters, and only then.

The daemon owns its VAPID keys (made once, kept in the store) and decides what is
pushed and how urgently; agents only post items. What is pushed: an approval request or
choice, a failed or capped run, the first item of a thread an agent opened, and a
holder's message while the PWA is not open. Progress and every other event never are.
A push's text is the item's gist.
"""

import base64
import json
import logging
import os
import threading
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush

from ea.ledger import PRINCIPAL
from ea.store import Item, PushSubscription, Store

log = logging.getLogger(__name__)

PRIVATE_KEY = "vapid_private_pem"
URGENT_WITHIN = timedelta(hours=24)
FAILURE_KINDS = ("run_failed", "cap_hit")
GONE = (404, 410)
ASK_TITLES = {"approval_request": "Approval needed", "choice": "A choice"}
SUBJECT = os.environ.get("EA_PUSH_SUBJECT", "mailto:ea@example.com")


@dataclass(frozen=True)
class PushMessage:
    """What one push says. `urgency` is Web Push's: `normal` or `high`."""

    title: str
    body: str
    url: str
    urgency: str = "normal"


class PushSender(Protocol):
    """Delivers a message to one subscription; False when the device is gone."""

    def send(self, sub: PushSubscription, message: PushMessage) -> bool:
        """Deliver `message` to `sub`; False when the push service says it is gone."""
        ...


@dataclass
class FakePushSender:
    """A sender for tests and the fake launcher: records pushes, sends nothing."""

    sent: list[tuple[PushSubscription, PushMessage]] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)

    def send(self, sub: PushSubscription, message: PushMessage) -> bool:
        """Record the push; report a gone endpoint as gone."""
        self.sent.append((sub, message))
        return sub.endpoint not in self.gone


def _vapid(store: Store) -> Vapid02:
    """The daemon's VAPID key, made on first use and kept in the store."""
    fresh = Vapid02()
    fresh.generate_keys()
    pem = store.set_setting_once(PRIVATE_KEY, fresh.private_pem().decode())
    return Vapid02.from_pem(pem.encode())


def public_key(store: Store) -> str:
    """The VAPID public key in the form a browser subscribes with (base64url)."""
    raw = _vapid(store).public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class WebPushSender:  # pragma: no cover -- talks to the real push services
    """Sends through the browsers' push services, signed with the daemon's key."""

    def __init__(self, store: Store) -> None:
        """Load (or make) the daemon's VAPID key."""
        self._key = _vapid(store)

    def send(self, sub: PushSubscription, message: PushMessage) -> bool:
        """Deliver one push; False for a subscription the service reports gone."""
        payload = {"title": message.title, "body": message.body, "url": message.url}
        try:
            webpush(
                {
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                json.dumps(payload),
                vapid_private_key=self._key,
                vapid_claims={"sub": SUBJECT},
                ttl=24 * 3600,
                headers={"Urgency": message.urgency},
                timeout=10,
            )
        except WebPushException as error:
            status = error.response.status_code if error.response is not None else None
            if status in GONE:
                return False
            log.warning("push failed: %s", error)
        return True


class Presence:
    """Counts the PWA's open streams: while one is open, someone is looking."""

    def __init__(self) -> None:
        """Start with nothing open."""
        self._open = 0
        self._lock = threading.Lock()

    @property
    def open(self) -> bool:
        """Whether any client holds a stream open."""
        return self._open > 0

    @contextmanager
    def attend(self) -> Iterator[None]:
        """Count one open stream for the length of the block."""
        with self._lock:
            self._open += 1
        try:
            yield
        finally:
            with self._lock:
                self._open -= 1


class PushService:
    """Decides what is pushed, and sends it to every subscribed device."""

    def __init__(self, store: Store, sender: PushSender, presence: Presence) -> None:
        """Wire the service; sends happen off the caller's thread."""
        self._store = store
        self._sender = sender
        self._presence = presence
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push")
        self._pending: set[Future[None]] = set()

    def item(self, item: Item) -> None:
        """Push for a newly saved item, if it is one that reaches the principal."""
        message = self._for_item(item)
        if message is not None:
            self._push(message)

    def heads_up(self, title: str, gist: str, *, urgent: bool, url: str) -> None:
        """Push something that has no thread item: a failed run, a held ask."""
        self._push(PushMessage(title, gist, url, "high" if urgent else "normal"))

    def drain(self) -> None:
        """Wait for sends in flight (for tests and shutdown)."""
        for future in list(self._pending):
            future.result()

    def _for_item(self, item: Item) -> PushMessage | None:
        url = f"#/threads/{item.thread_id}"
        body = item.body
        if item.type in ASK_TITLES:
            urgency = self._ask_urgency(body)
            return PushMessage(ASK_TITLES[item.type], item.gist, url, urgency)
        if item.type == "event" and body.get("kind") in FAILURE_KINDS:
            urgency = "high" if body.get("urgent") else "normal"
            return PushMessage("A run failed", item.gist, url, urgency)
        if item.type != "message" or item.author in (PRINCIPAL, "daemon"):
            return None
        if "opened_by" in body:
            return PushMessage(f"{item.author} opened a thread", item.gist, url)
        if self._presence.open:
            return None
        return PushMessage(item.author, item.gist, url)

    def _ask_urgency(self, body: dict[str, object]) -> str:
        needed_by = body.get("needed_by")
        if not isinstance(needed_by, str):
            return "normal"
        due = datetime.fromisoformat(needed_by)
        return "high" if due - self._store.now() <= URGENT_WITHIN else "normal"

    def _push(self, message: PushMessage) -> None:
        subs = self._store.push_subscriptions()
        if subs:
            future = self._pool.submit(self._deliver, subs, message)
            self._pending.add(future)
            future.add_done_callback(self._pending.discard)

    def _deliver(self, subs: list[PushSubscription], message: PushMessage) -> None:
        for sub in subs:
            try:
                if not self._sender.send(sub, message):
                    self._store.remove_push_subscription(sub.endpoint)
            except Exception:
                log.exception("push to a device failed")
