"""Record a provider's HTTP exchanges against the real API, for review.

`just record agentmail|gmail [scenario...]` runs each scenario's calls through the provider's
adapter with a `RecordingTransport` around the real network, scrubs the key, and writes
`tests/recordings/<provider>/<scenario>.json`, which `ea.recordings.ReplayTransport`
plays back in the contract suite. It spends a real key, so it is run by hand, never in
CI; read the recording before committing it.

Google Calendar (`just record gcal [agenda|auth_failure|not_found]`): set
`GOOGLE_ACCESS_TOKEN` to a live access token with the calendar.events scope (from the
OAuth Playground) for a calendar that holds the events Standup, Planning and Offsite
inside `GCAL_WINDOW` (Standup with the account as an invited attendee). The run creates
a Lunch event inviting `friend@example.com`, answers Standup, retitles Planning, and
records every request. Window, titles and bodies must match `tests/helpers.py`'s
`CALENDAR_*` and the contract's `LUNCH` / `RESCHEDULE`; read the diff. `rate_limited`
and `unavailable` are kept as edited by hand.

AgentMail: set `AGENTMAIL_API_KEY` to the key of an inbox that holds the messages in
`SEEDS` (send them by hand from any address, the invoice with a 13-byte `invoice.pdf`
holding `%PDF-1.4 fake`). The run checks they are there and says what is missing. It
sends and drafts a real message (to the inbox itself), replies to the invoice and
labels it. Recorded: `inbox`, `auth_failure`, `not_found`. `rate_limited` and
`unavailable` cannot be provoked on demand: they are kept as edited by hand.

Gmail: set `GMAIL_ACCESS_TOKEN` to a live access token (an hour's life) of a throwaway
account that holds the same three messages, with the read and act scopes of
`ea.google.SCOPES` (the OAuth Playground can mint one; so can a read and an act consent
by `ea connect google`). The run sends and drafts a real message to `friend@example.com`
(it bounces), replies to the invoice's sender and makes a label `handled`. The
recording keeps what Gmail answered: the account's address appears in some headers, so
read the diff and replace it by hand before committing.

Drive (`just record drive [scenario...]`): set `GOOGLE_ACCESS_TOKEN` to an access token
(`drive.readonly` and `drive.file`) of a Drive holding the files in `DRIVE_SEEDS`: a
Google Doc "Meeting notes" whose text is the mail contract's trap text, a 6000-character
"Long report.txt", a 13-byte "budget.pdf" holding `%PDF-1.4 fake`, and the contract's
HTML as "Invoice.html", modified in that order (newest first). It uploads a real
`notes.txt`. Recorded: `drive`, `auth_failure`, `not_found`; the other two as for mail.
"""

import argparse
import contextlib
import json
import os
import sys
from http import HTTPStatus
from pathlib import Path

import httpx

from ea.agentmail import AgentMailProvider
from ea.calendars import EventChanges, NewEvent
from ea.gcal import GoogleCalendarProvider
from ea.gmail import GmailProvider
from ea.google_drive import GoogleDriveProvider
from ea.mail import MailProvider, ProviderError
from ea.recordings import RecordingTransport, save, scrub, scrub_addresses

RECORDINGS = Path(__file__).resolve().parent.parent / "tests" / "recordings"
INBOX = "pepper@agentmail.to"  # what a recording calls the inbox, whatever it was
FRIEND = "friend@example.com"  # what a recording calls the recipient it sent to
SEEDS = {  # subject -> text its sender address holds
    "Invoice 42 due": "billing@example.com",
    "Long news": "news@example.com",
    "Hello": "eve@example.net",
}
PDF_NOTE = "the invoice carries invoice.pdf"


def _normalise(exchanges: list[dict], inbox: str, key: str) -> list[dict]:
    """Rename the live inbox and recipient to the names the tests use; drop the key."""
    for e in exchanges:
        body = e["request"].get("json")
        if isinstance(body, dict) and "to" in body:
            body["to"] = [FRIEND]
    renamed = json.loads(json.dumps(scrub(exchanges, [key])).replace(inbox, INBOX))
    return scrub_addresses(renamed, frozenset({INBOX}))


def _calls(provider: MailProvider, key: str) -> None:
    """The contract's calls, in the contract's order."""
    provider.search(key, "", 20)
    provider.search(key, "", 2)
    found = {m.subject: m for m in provider.search(key, "", 100)}
    missing = [
        s for s, who in SEEDS.items() if s not in found or who not in found[s].sender
    ]
    if missing:
        sys.exit(
            f"the inbox lacks seeds (subject, from): {[(s, SEEDS[s]) for s in missing]}; {PDF_NOTE}"
        )
    for subject in SEEDS:
        provider.read(key, found[subject].id)
    invoice = found["Invoice 42 due"].id
    provider.draft(key, FRIEND, "Lunch?", "Noon works.")
    provider.send(key, FRIEND, "Lunch?", "Noon works.")
    provider.reply(key, invoice, "Paid, thanks.")
    provider.label(key, invoice, "handled")


def record_agentmail(scenario: str, key: str) -> None:
    """Record `scenario` against the real AgentMail and write its recording."""
    transport = RecordingTransport(httpx.HTTPTransport())
    provider = AgentMailProvider(httpx.Client(transport=transport, timeout=30))
    live_key = key
    if scenario == "auth_failure":
        live_key = "am_not_a_real_key"
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.search(live_key, "", 20)
    elif scenario == "not_found":
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.read(key, "missing")
    else:
        _calls(provider, key)
    inbox = next(
        (
            e["response"]["json"]["inboxes"][0]["inbox_id"]
            for e in transport.exchanges
            if e["request"]["url"].endswith("/inboxes?limit=1")
            and e["response"]["status"] == HTTPStatus.OK
        ),
        INBOX,
    )
    exchanges = _normalise(transport.exchanges, inbox, key)
    save(RECORDINGS / "agentmail" / f"{scenario}.json", exchanges)
    print(
        f"wrote agentmail/{scenario}.json ({len(exchanges)} exchanges): read it before committing"
    )


DRIVE_SEEDS = {  # name -> mime type, newest first (modified in this order, by hand)
    "Meeting notes": "application/vnd.google-apps.document",
    "Long report.txt": "text/plain",
    "budget.pdf": "application/pdf",
    "Invoice.html": "text/html",
}


def _drive_calls(provider: GoogleDriveProvider, credential: str) -> None:
    """The drive contract's calls, in the contract's order."""
    found = {m.name: m for m in provider.find(credential, "", 100)}
    missing = [n for n in DRIVE_SEEDS if n not in found]
    if missing:
        sys.exit(f"the drive lacks seeds (name, type): {missing}: {DRIVE_SEEDS}")
    provider.find(credential, "", 20)
    provider.find(credential, "", 2)
    provider.find(credential, "budget", 20)
    for name in DRIVE_SEEDS:
        provider.find(credential, name, 20)
    for name in DRIVE_SEEDS:
        provider.fetch(credential, found[name].id)
    provider.upload(credential, "notes.txt", b"Remember the milk.", "text/plain", None)


def record_google_drive(scenario: str, token: str) -> None:
    """Record `scenario` against the real Google Drive and write its recording."""
    transport = RecordingTransport(httpx.HTTPTransport())
    provider = GoogleDriveProvider(httpx.Client(transport=transport, timeout=30))
    credential = json.dumps({"access_token": token})
    if scenario == "auth_failure":
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.find(json.dumps({"access_token": "ya29.not-a-real-token"}), "", 20)
    elif scenario == "not_found":
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.metadata(credential, "missing")
    else:
        _drive_calls(provider, credential)
    exchanges = scrub_addresses(scrub(transport.exchanges, [token]))
    save(RECORDINGS / "google_drive" / f"{scenario}.json", exchanges)
    print(
        f"wrote google_drive/{scenario}.json ({len(exchanges)} exchanges): read it before committing"
    )


def record_gmail(scenario: str, token: str) -> None:
    """Record `scenario` against the real Gmail and write its recording."""
    transport = RecordingTransport(httpx.HTTPTransport())
    provider = GmailProvider(httpx.Client(transport=transport, timeout=30))
    credential = json.dumps({"access_token": token})
    if scenario == "auth_failure":
        bad = json.dumps({"access_token": "ya29.not-a-real-token"})
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.search(bad, "", 20)
    elif scenario == "not_found":
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.read(credential, "missing")
    else:
        # The searches the contract makes: a filter, a limit, and one per subject.
        for query, limit in [("invoice", 20), ("news@example.com", 20), ("", 2)]:
            provider.search(credential, query, limit)
        for subject in ("Invoice 42", "Long news", "Hello"):
            provider.search(credential, subject, 20)
        _calls(provider, credential)
    exchanges = scrub_addresses(scrub(transport.exchanges, [token]))
    save(RECORDINGS / "gmail" / f"{scenario}.json", exchanges)
    print(
        f"wrote gmail/{scenario}.json ({len(exchanges)} exchanges): read it before committing"
    )


GCAL_WINDOW = ("2026-12-07T00:00:00+00:00", "2026-12-14T00:00:00+00:00")
GCAL_NARROW = (GCAL_WINDOW[0], "2026-12-09T00:00:00+00:00")


def record_gcal(scenario: str, token: str) -> None:
    """Record `scenario` against the real Google Calendar and write its recording."""
    transport = RecordingTransport(httpx.HTTPTransport())
    provider = GoogleCalendarProvider(httpx.Client(transport=transport, timeout=30))
    secret = json.dumps({"access_token": token})
    if scenario == "auth_failure":
        secret = json.dumps({"access_token": "ya29.not-a-real-token"})
        with contextlib.suppress(ProviderError):  # the refusal is what is recorded
            provider.list_events(secret, *GCAL_WINDOW, 20)
    elif scenario == "not_found":
        with contextlib.suppress(ProviderError):
            provider.get(secret, "missing")
    elif scenario == "cancelled":
        sys.exit(
            "gcal/cancelled.json is written from the Calendar v3 docs (events.get of a "
            "deleted event answers status cancelled); edit it by hand"
        )
    else:
        found = {e.title: e for e in provider.list_events(secret, *GCAL_WINDOW, 20)}
        provider.list_events(secret, *GCAL_WINDOW, 2)
        provider.list_events(secret, *GCAL_NARROW, 20)
        for title in ("Standup", "Planning", "Offsite"):
            if title not in found:
                sys.exit(f"the calendar lacks the event {title!r} in {GCAL_WINDOW}")
            provider.get(secret, found[title].id)
        provider.create(
            secret,
            NewEvent(
                "Lunch",
                "2026-12-10T12:00:00-05:00",
                "2026-12-10T13:00:00-05:00",
                (FRIEND,),
                "Noon works.",
            ),
        )
        provider.respond(secret, found["Standup"].id, "accepted")
        provider.update(
            secret,
            found["Planning"].id,
            EventChanges(
                "Planning v2",
                "2026-12-09T11:00:00-05:00",
                "2026-12-09T12:00:00-05:00",
            ),
        )
    exchanges = scrub_addresses(scrub(transport.exchanges, [token]))
    save(RECORDINGS / "gcal" / f"{scenario}.json", exchanges)
    print(
        f"wrote gcal/{scenario}.json ({len(exchanges)} exchanges): read it before committing"
    )


def main() -> None:
    """Record the named provider's scenarios."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("provider", choices=["agentmail", "gmail", "gcal", "drive"])
    parser.add_argument("scenarios", nargs="*")
    args = parser.parse_args()
    if args.provider == "gcal":
        token = os.environ.get("GOOGLE_ACCESS_TOKEN")
        if not token:
            sys.exit("set GOOGLE_ACCESS_TOKEN to a live calendar access token")
        for scenario in args.scenarios or ["agenda", "auth_failure", "not_found"]:
            record_gcal(scenario, token)
        return
    if args.provider == "drive":
        token = os.environ.get("GOOGLE_ACCESS_TOKEN")
        if not token:
            sys.exit("set GOOGLE_ACCESS_TOKEN to an access token with the drive scopes")
        for scenario in args.scenarios or ["drive", "auth_failure", "not_found"]:
            record_google_drive(scenario, token)
        return
    variable = "GMAIL_ACCESS_TOKEN" if args.provider == "gmail" else "AGENTMAIL_API_KEY"
    key = os.environ.get(variable)
    if not key:
        sys.exit(f"set {variable} to the credential of the recording mailbox")
    record = record_gmail if args.provider == "gmail" else record_agentmail
    for scenario in args.scenarios or ["inbox", "auth_failure", "not_found"]:
        record(scenario, key)


if __name__ == "__main__":
    main()
