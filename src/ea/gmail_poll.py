"""Gmail as a `MailSource`: new mail found by walking Gmail's history from a history id.

The mailboxes are the Google accounts with a read token (`google-<account>-read`) and no
`mail-<account>` secret (that account is AgentMail's, as `mail_routing` says). A poll
asks `users.history.list` for messages added since the cursor's history id: one cheap
call when nothing came.

The cursor is `mail_poll`'s (the newest arrival time seen, as `date`, and the message ids
at that time) plus `history`, the history id to continue from. Gmail keeps history for
about a week; a cursor older than that is refused (404), and the poll then lists the
recent mail instead and keeps what is newer than `at`, so nothing is told twice and
nothing that fits in one page is missed.
"""

import logging
from datetime import datetime

from ea.credentials import Credentials
from ea.gmail import PAGE, HistoryProvider
from ea.google import parse_token_name, token_secret
from ea.mail import MailMeta, ProviderError, account_secret
from ea.mail_poll import Arrival, Polled, decode_cursor, encode_cursor, when

log = logging.getLogger(__name__)


class GmailSource:
    """Polls Gmail accounts through a `HistoryProvider`, by history id."""

    def __init__(self, provider: HistoryProvider, credentials: Credentials) -> None:
        """Poll through `provider`, with the read tokens in `credentials`."""
        self._provider = provider
        self._credentials = credentials

    def mailboxes(self) -> list[str]:
        """Every Google account with a read token that AgentMail does not already own."""
        names = set(self._credentials.names())
        accounts = [
            parsed[0]
            for name in sorted(names)
            if (parsed := parse_token_name(name)) is not None and parsed[1] == "read"
        ]
        return [a for a in accounts if account_secret(a) not in names]

    def poll(self, mailbox: str, cursor: str | None) -> Polled:
        """The messages that arrived since `cursor`, oldest first (none the first time)."""
        return self._credentials.with_value(
            token_secret(mailbox, "read"), lambda cred: self._poll(cred, cursor)
        )

    def _poll(self, cred: str, cursor: str | None) -> Polled:
        if cursor is None:
            return self._start(cred)
        at, ids, kept = decode_cursor(cursor)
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
            if meta is None or (meta.id in ids and when(meta.date) == at):
                continue  # gone, or told by a recovery that listed it already
            at, ids = self._seen(at, ids, meta)
            arrivals.append(Arrival(meta, encode_cursor(at, ids, history=record)))
        return Polled(arrivals, encode_cursor(at, ids, history=history))

    def _start(self, cred: str) -> Polled:
        history = self._provider.history_id(cred)
        newest = self._provider.search(cred, "", 1)
        at, ids = (
            self._seen(when(""), set(), newest[0]) if newest else (when(""), set[str]())
        )
        return Polled([], encode_cursor(at, ids, history=history))

    def _recover(self, cred: str, old: str, at: datetime, ids: set[str]) -> Polled:
        """History is gone: list the recent mail and keep what is newer than the cursor."""
        history = self._provider.history_id(
            cred
        )  # first: mail landing now is next poll's
        since = int(at.timestamp()) - 1 if at.year > 1 else 0
        query = f"after:{since}" if since > 0 else ""
        listed = self._provider.search(cred, query, PAGE)
        ordered = sorted(listed, key=lambda m: (when(m.date), m.id))
        arrivals: list[Arrival] = []
        for meta in ordered:
            moment = when(meta.date)
            if moment < at or (moment == at and meta.id in ids):
                continue
            at, ids = self._seen(at, ids, meta)
            # Until the last one, keep the old id: a crash recovers again, from `at`.
            arrivals.append(Arrival(meta, encode_cursor(at, ids, history=old)))
        if len(listed) >= PAGE and len(arrivals) >= PAGE:
            log.warning("gmail poll: history expired and a whole page was new")
        return Polled(arrivals, encode_cursor(at, ids, history=history))

    @staticmethod
    def _seen(at: datetime, ids: set[str], meta: MailMeta) -> tuple[datetime, set[str]]:
        """The newest arrival time and the ids at it, once `meta` has been seen."""
        moment = when(meta.date)
        if moment > at:
            return moment, {meta.id}
        if moment == at:
            return at, ids | {meta.id}
        return at, ids
