"""Gmail's new mail becomes `mail.received` signals, polled by history id.

The walk is one recording (`tests/recordings/gmail/poll.json`): first poll, two arrivals
(one the owner sent) and one message deleted before it was read, a quiet poll, then
Gmail forgetting the history id, then history again.
"""

import json

import pytest

from ea.mail import FakeMailProvider, MailBody, MailMeta
from ea.mail_poll import POLL_EVERY, SIGNAL
from helpers import FakeKeyStore, ManualClock, gmail_mailbox

TOKEN = json.dumps({"access_token": "ya29.token-VALUE"})


class Box:
    def __init__(self, daemon):
        self.daemon = daemon
        self.poller = daemon.app.state.mail_poller
        self.clock = daemon.clock
        self.mail = daemon.mail

    def signals(self):
        return self.daemon.app.state.signals.list_all(SIGNAL)

    def subjects(self):
        return [s.subject["subject"] for s in self.signals()]


@pytest.fixture
def make_box(make_daemon, tmp_path):
    def build(*secrets, scenario="poll"):
        (tmp_path / "agents" / "assistant").mkdir(parents=True, exist_ok=True)
        clock = ManualClock()
        mail = FakeMailProvider()
        daemon = make_daemon(
            mail=mail,
            gmail=gmail_mailbox(scenario),
            keys=FakeKeyStore(),
            clock=clock,
        )
        daemon.clock = clock
        daemon.mail = mail
        features = daemon.app.state.features
        features.verifiers["mail"] = lambda: None
        features.turn_on("mail")
        for name in secrets or ("google-me-read",):
            daemon.app.state.credentials.set_secret(name, TOKEN, [])
        return Box(daemon)

    return build


def test_gmail_mail_becomes_signals_with_the_same_fields_as_agentmail(make_box):
    box = make_box()
    box.poller.poll()  # the first poll only finds where to start

    assert box.poller.poll() == 1

    [signal] = box.signals()
    assert signal.subject == {
        "mailbox": "me",
        "from": "ada@example.com",
        "label": ["INBOX", "UNREAD"],
        "subject": "Lunch",
        "message": "18f000000000102",
    }


def test_mail_already_there_is_not_news(make_box):
    box = make_box()

    assert box.poller.poll() == 0
    assert box.signals() == []


def test_the_cursor_is_kept_in_the_store(make_box):
    box = make_box()
    box.poller.poll()
    first = json.loads(box.poller.cursor("me"))

    box.poller.poll()
    second = json.loads(box.poller.cursor("me"))

    assert first["history"] == "1000"
    assert second["history"] == "1004"


def test_a_quiet_poll_changes_nothing(make_box):
    box = make_box()
    box.poller.poll()
    box.poller.poll()
    kept = box.poller.cursor("me")

    assert box.poller.poll() == 0
    assert box.poller.cursor("me") == kept


def test_an_expired_history_id_recovers_without_duplicates_or_gaps(make_box):
    box = make_box()
    box.poller.poll()
    box.poller.poll()
    box.poller.poll()  # quiet

    recovered = box.poller.poll()  # Gmail has forgotten the history id

    assert recovered == 2
    assert box.subjects() == ["Lunch", "Report", "Invoice"]
    assert json.loads(box.poller.cursor("me"))["history"] == "1010"

    assert box.poller.poll() == 0  # history resumes; Invoice is not told twice
    assert box.subjects() == ["Lunch", "Report", "Invoice"]


def test_polls_come_every_few_minutes_on_the_clock(make_box):
    box = make_box()
    assert box.poller.poll_due() == 0
    assert box.poller.poll_due() is None

    box.clock.advance(POLL_EVERY.total_seconds())

    assert box.poller.poll_due() == 1


def test_agentmail_and_gmail_accounts_are_polled_together(make_box):
    box = make_box("mail-pepper", "google-me-read")
    box.poller.poll()
    box.mail.messages.insert(
        0,
        MailBody(
            MailMeta("am1", "Ann <ann@example.com>", "Hi", "2030-01-01T09:00:00Z", 1),
            "x",
        ),
    )

    assert box.poller.poll() == 2  # one from each provider
    assert {s.subject["mailbox"] for s in box.signals()} == {"pepper", "me"}


def test_an_account_with_an_agentmail_key_is_not_polled_as_gmail(make_box):
    box = make_box("mail-me", "google-me-read")

    box.poller.poll()

    assert "date" in json.loads(
        box.poller.cursor("me")
    )  # AgentMail's cursor, not Gmail's


class HistoryFake(FakeMailProvider):
    """A stand-in with Gmail's history verbs: every message after the start is new."""

    def history_id(self, credential):
        return str(len(self.messages))

    def added_since(self, credential, start):
        added = [(str(i + 1), m.meta.id) for i, m in enumerate(self.messages)]
        return added[int(start) :], str(len(self.messages))

    def meta(self, credential, message_id):
        return next(m.meta for m in self.messages if m.meta.id == message_id)


def test_a_stand_in_with_history_verbs_is_polled_like_gmail(make_daemon, tmp_path):
    (tmp_path / "agents" / "assistant").mkdir(parents=True)
    fake = HistoryFake()
    daemon = make_daemon(
        mail=FakeMailProvider(),
        gmail=fake,
        keys=FakeKeyStore(),
        clock=ManualClock(),
    )
    features = daemon.app.state.features
    features.verifiers["mail"] = lambda: None
    features.turn_on("mail")
    daemon.app.state.credentials.set_secret("google-me-read", TOKEN, [])
    poller = daemon.app.state.mail_poller
    poller.poll()  # the first poll only finds where to start

    fake.messages.append(
        MailBody(
            MailMeta("h1", "ada@example.com", "Hi", "2026-01-01T09:00:00Z", 2), "x"
        )
    )

    assert poller.poll() == 1
    [signal] = daemon.app.state.signals.list_all(SIGNAL)
    assert signal.subject["message"] == "h1"
