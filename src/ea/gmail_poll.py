"""Gmail as a `MailSource`: new mail found by walking Gmail's history from a history id.

The mailboxes are the Google accounts with a read token (`google-<account>-read`) and no
`mail-<account>` secret (that account is AgentMail's, as `mail_routing` says). A poll
asks `users.history.list` for messages added since the cursor's history id: one cheap
call when nothing came.

The cursor is JSON: `history` (the history id to continue from) plus `at` and `ids`,
the newest arrival time seen and the message ids at that time. Gmail keeps history for
about a week; a cursor older than that is refused (404), and the poll then lists the
recent mail instead and keeps what is newer than `at`, so nothing is told twice and
nothing that fits in one page is missed.
"""

import json
import logging
from datetime import UTC, datetime

from ea.credentials import Credentials
from ea.gmail import PAGE, GmailProvider
from ea.google import token_secret
from ea.mail import MailMeta, ProviderError, account_secret
from ea.mail_poll import Arrival, Polled

log = logging.getLogger(__name__)

READ = "-read"
GOOGLE_PREFIX = token_secret("", "read").removesuffix(READ)  # "google-"


def _when(date: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(date)
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _encode(history: str, at: datetime, ids: set[str]) -> str:
    return json.dumps({"history": history, "at": at.isoformat(), "ids": sorted(ids)})


class GmailSource:
    """Polls Gmail accounts through a `GmailProvider`, by history id."""

    def __init__(self, provider: GmailProvider, credentials: Credentials) -> None:
        """Poll through `provider`, with the read tokens in `credentials`."""
        self._provider = provider
        self._credentials = credentials

    def mailboxes(self) -> list[str]:
        """Every Google account with a read token that AgentMail does not already own."""
        names = set(self._credentials.names())
        accounts = [
            name.removeprefix(GOOGLE_PREFIX).removesuffix(READ)
            for name in sorted(names)
            if name.startswith(GOOGLE_PREFIX) and name.endswith(READ)
        ]
        return [a for a in accounts if a and account_secret(a) not in names]

    def poll(self, mailbox: str, cursor: str | None) -> Polled:
        """The messages that arrived since `cursor`, oldest first (none the first time)."""
        return self._credentials.with_value(
            token_secret(mailbox, "read"), lambda cred: self._poll(cred, cursor)
        )

    def _poll(self, cred: str, cursor: str | None) -> Polled:
        if cursor is None:
            return self._start(cred)
        kept = json.loads(cursor)
        at = _when(kept["at"])
        ids: set[str] = set(kept["ids"])
        try:
            added, history = self._provider.added_since(cred, kept["history"])
        except ProviderError as error:
            if error.kind != "not_found":
                raise
            return self._recover(cred, kept["history"], at, ids)
        arrivals: list[Arrival] = []
        told: set[str] = set()
        floor = int(kept["history"]) if str(kept["history"]).isdigit() else -1
        for record, message_id in added:
            # Gmail may hand back the record the cursor names: it was handled already.
            if (record.isdigit() and int(record) <= floor) or message_id in told:
                continue
            told.add(message_id)
            meta = self._provider.meta(cred, message_id)
            if meta is None or (meta.id in ids and _when(meta.date) == at):
                continue  # gone, or told by a recovery that listed it already
            at, ids = self._seen(at, ids, meta)
            arrivals.append(Arrival(meta, _encode(record, at, ids)))
        return Polled(arrivals, _encode(history, at, ids))

    def _start(self, cred: str) -> Polled:
        history = self._provider.history_id(cred)
        newest = self._provider.search(cred, "", 1)
        at, ids = (
            self._seen(_when(""), set(), newest[0])
            if newest
            else (_when(""), set[str]())
        )
        return Polled([], _encode(history, at, ids))

    def _recover(self, cred: str, old: str, at: datetime, ids: set[str]) -> Polled:
        """History is gone: list the recent mail and keep what is newer than the cursor."""
        history = self._provider.history_id(
            cred
        )  # first: mail landing now is next poll's
        since = int(at.timestamp()) - 1 if at.year > 1 else 0
        query = f"after:{since}" if since > 0 else ""
        listed = self._provider.search(cred, query, PAGE)
        ordered = sorted(listed, key=lambda m: (_when(m.date), m.id))
        arrivals: list[Arrival] = []
        for meta in ordered:
            when = _when(meta.date)
            if when < at or (when == at and meta.id in ids):
                continue
            at, ids = self._seen(at, ids, meta)
            # Until the last one, keep the old id: a crash recovers again, from `at`.
            arrivals.append(Arrival(meta, _encode(old, at, ids)))
        if len(listed) >= PAGE and len(arrivals) >= PAGE:
            log.warning("gmail poll: history expired and a whole page was new")
        return Polled(arrivals, _encode(history, at, ids))

    @staticmethod
    def _seen(at: datetime, ids: set[str], meta: MailMeta) -> tuple[datetime, set[str]]:
        """The newest arrival time and the ids at it, once `meta` has been seen."""
        when = _when(meta.date)
        if when > at:
            return when, {meta.id}
        if when == at:
            return at, ids | {meta.id}
        return at, ids
