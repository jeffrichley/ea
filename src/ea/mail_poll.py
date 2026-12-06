"""New-mail signals: the daemon polls each mailbox and records `mail.received`.

No model runs here. A **source** knows how to ask one provider what is new in a mailbox,
given the mailbox's **cursor** (an opaque string the source made on the last poll). The
`MailPoller` owns everything provider-neutral: it polls only while the mail feature is
on, keeps each mailbox's cursor in the store (setting `mail.cursor.<mailbox>`), records one
`mail.received` signal per new message, and decides when a poll is due from the store's
clock. Gmail plugs in as another `MailSource` (`gmail_poll.GmailSource`, cursor = history id),
combined with the AgentMail one by `CombinedSource`.

The signal's subject (what an `on mail.received` routine filters on):
`mailbox` (the account name), `from` (the bare, lower-cased address), `label` (every
label on the message; a filter matches any one), `subject`, and `message` (the id).

- The first poll of a mailbox only sets its cursor: mail that was already there is not
  news.
- Mail the feature missed while off is found on the next poll from the kept cursor.
- Mail the mailbox's owner sent or drafted is not received, so it makes no signal.
- A mailbox that fails (key refused, outage) is skipped for this pass with its cursor
  unchanged; the others still poll, and the next pass catches up.
"""

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr
from typing import Protocol

from ea import signals
from ea.credentials import Credentials, SecretRefusedError
from ea.features import ON, Features
from ea.mail import MailMeta, MailProvider, ProviderError, account_secret
from ea.signals import Signals
from ea.store import Store
from ea.untrusted import mark
from ea.vault import VaultError

log = logging.getLogger(__name__)

SIGNAL = "mail.received"
signals.EXTRA_SIGNALS[SIGNAL] = ("mailbox", "from", "label", "subject")
signals.OUTSIDE_FIELDS[SIGNAL] = ("from", "subject")

POLL_EVERY = timedelta(minutes=3)  # a mailbox is polled this often
TICK_SECONDS = 30.0  # how often the daemon asks whether a poll is due
PAGE = 100  # newest messages a poll looks at: more than arrive between two polls
OWN_LABELS = frozenset({"sent", "draft"})  # mail the mailbox's owner wrote

CURSOR_KEY = "mail.cursor.{}"
POLLED_KEY = "mail.polled_at"
SECRET_PREFIX = account_secret("")


@dataclass(frozen=True)
class Arrival:
    """A new message, and the cursor to keep once it has been handled."""

    mail: MailMeta
    cursor: str


@dataclass(frozen=True)
class Polled:
    """What a source found: new messages oldest first, and the cursor after them all."""

    arrivals: list[Arrival]
    cursor: str


class MailSource(Protocol):
    """What the poller needs of a provider."""

    def mailboxes(self) -> list[str]:
        """The accounts to poll."""
        ...

    def poll(self, mailbox: str, cursor: str | None) -> Polled:
        """New messages since `cursor`; with no cursor, none, just where to start."""
        ...


def when(date: str) -> datetime:
    """A message's date as an aware time; one that does not parse sorts first."""
    try:
        parsed = datetime.fromisoformat(date)
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def encode_cursor(at: datetime, ids: set[str], **more: str) -> str:
    """A cursor: the newest date seen and the ids seen at it, plus a source's own `more`."""
    return json.dumps({"date": at.isoformat(), "ids": sorted(ids), **more})


def decode_cursor(cursor: str) -> tuple[datetime, set[str], dict[str, str]]:
    """The date, the ids and the whole of a cursor `encode_cursor` made."""
    kept = json.loads(cursor)
    return datetime.fromisoformat(kept["date"]), set(kept["ids"]), kept


class SearchSource:
    """Polls any `MailProvider` by listing its newest messages.

    The cursor is the newest date seen and the ids seen at that date, so two messages
    in the same second are neither lost nor told twice. Mailboxes are the accounts with
    a `mail-<account>` secret in the vault.
    """

    def __init__(
        self, provider: MailProvider, credentials: Credentials, page: int = PAGE
    ) -> None:
        """List `page` messages per poll through `provider`, using `credentials`' secrets."""
        self._provider = provider
        self._credentials = credentials
        self._page = page

    def mailboxes(self) -> list[str]:
        """Every account whose key is in the vault."""
        return [
            name.removeprefix(SECRET_PREFIX)
            for name in self._credentials.names()
            if name.startswith(SECRET_PREFIX)
        ]

    def poll(self, mailbox: str, cursor: str | None) -> Polled:
        """The messages newer than `cursor`, oldest first (none the first time)."""
        listed = self._credentials.with_value(
            account_secret(mailbox),
            lambda key: self._provider.search(key, "", self._page),
        )
        ordered = sorted(listed, key=lambda m: (when(m.date), m.id))
        if cursor is None:
            start = when(ordered[-1].date) if ordered else when("")
            return Polled(
                [],
                encode_cursor(start, {m.id for m in ordered if when(m.date) == start}),
            )
        newest, ids, _ = decode_cursor(cursor)
        arrivals: list[Arrival] = []
        for meta in ordered:
            at = when(meta.date)
            if at < newest or (at == newest and meta.id in ids):
                continue
            if at > newest:
                newest, ids = at, set()
            ids.add(meta.id)
            arrivals.append(Arrival(meta, encode_cursor(newest, ids)))
        if len(listed) >= self._page and len(arrivals) >= self._page:
            log.warning(
                "mail poll of %s: a whole page was new; older mail may be missed",
                mailbox,
            )
        return Polled(arrivals, encode_cursor(newest, ids))


class CombinedSource:
    """Several sources as one: the mailboxes of each, a poll going to the one that has it."""

    def __init__(self, *sources: MailSource) -> None:
        """Poll `sources`; a mailbox two of them list belongs to the first."""
        self._sources = sources

    def mailboxes(self) -> list[str]:
        """Every source's mailboxes, once each."""
        found: dict[str, None] = {}
        for source in self._sources:
            found.update(dict.fromkeys(source.mailboxes()))
        return list(found)

    def poll(self, mailbox: str, cursor: str | None) -> Polled:
        """Ask the first source that lists `mailbox`."""
        for source in self._sources:
            if mailbox in source.mailboxes():
                return source.poll(mailbox, cursor)
        raise ProviderError(f"no source polls the mailbox {mailbox}", "not_found")


class MailPoller:
    """Turns new mail into signals, while the mail feature is on."""

    def __init__(
        self,
        store: Store,
        signals_: Signals,
        features: Features,
        source: MailSource,
        every: timedelta = POLL_EVERY,
    ) -> None:
        """Poll `source` every `every`, keeping cursors in `store`; signals go to `signals_`."""
        self._store = store
        self._signals = signals_
        self._features = features
        self._source = source
        self._every = every

    async def run_forever(self) -> None:  # pragma: no cover -- the timer
        """Look every `TICK_SECONDS` whether a poll is due, for the daemon's life."""
        while True:
            with contextlib.suppress(Exception):  # one bad pass must not end the timer
                await asyncio.to_thread(self.poll_due)
            await asyncio.sleep(TICK_SECONDS)

    def cursor(self, mailbox: str) -> str | None:
        """Where the next poll of `mailbox` starts, if it has polled."""
        return self._store.setting(CURSOR_KEY.format(mailbox))

    def poll_due(self) -> int | None:
        """Poll if the last poll was long enough ago: the signals recorded, else None.

        None also while the feature is off: nothing is asked, so the first tick after it
        turns on polls straight away.
        """
        if self._features.get("mail").state != ON:
            return None
        now = self._store.now()
        last = self._store.setting(POLLED_KEY)
        if last is not None and now - datetime.fromisoformat(last) < self._every:
            return None
        count = self.poll()
        self._store.set_setting(POLLED_KEY, now.isoformat())
        return count

    def poll(self) -> int:
        """Poll every mailbox now (if the feature is on); how many signals were recorded."""
        if self._features.get("mail").state != ON:
            return 0
        try:
            mailboxes = self._source.mailboxes()
        except VaultError as error:
            log.warning("mail poll: the vault is closed: %s", error)
            return 0
        count = 0
        for mailbox in mailboxes:
            try:
                count += self._poll_one(mailbox)
            except (ProviderError, SecretRefusedError, VaultError) as error:
                log.warning("mail poll of %s failed: %s", mailbox, error)
        return count

    def _poll_one(self, mailbox: str) -> int:
        key = CURSOR_KEY.format(mailbox)
        before = self._store.setting(key)
        polled = self._source.poll(mailbox, before)
        count = 0
        for arrival in polled.arrivals:
            if not OWN_LABELS & {label.lower() for label in arrival.mail.labels}:
                self._record(mailbox, arrival.mail)
                count += 1
            self._store.set_setting(
                key, arrival.cursor
            )  # one at a time: a crash tells at most one twice
        if polled.cursor != self._store.setting(key):
            self._store.set_setting(key, polled.cursor)
        return count

    def _record(self, mailbox: str, mail: MailMeta) -> None:
        sender = parseaddr(mail.sender)[1].lower() or mail.sender.lower()
        subject = {
            "mailbox": mailbox,
            "from": sender,
            "label": list(mail.labels),
            "subject": mail.subject,
            "message": mail.id,
        }
        source = f"mail {mailbox} {mail.id}"
        # `mark` folds each part to one capped line, so the gist stays one line
        gist = f"New mail from {mark(sender, source, cap=60)}: {mark(mail.subject, source)}"
        self._signals.record(SIGNAL, subject, gist)
