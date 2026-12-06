"""Record a provider's HTTP exchanges against the real API, for review.

`just record agentmail|gmail [scenario...]` runs each scenario's calls through the provider's
adapter with a `RecordingTransport` around the real network, scrubs the key, and writes
`tests/recordings/<provider>/<scenario>.json`, which `ea.recordings.ReplayTransport`
plays back in the contract suite. It spends a real key, so it is run by hand, never in
CI; read the recording before committing it.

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
from ea.gmail import GmailProvider
from ea.mail import MailProvider, ProviderError
from ea.recordings import RecordingTransport, save, scrub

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
    return json.loads(json.dumps(scrub(exchanges, [key])).replace(inbox, INBOX))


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
    exchanges = scrub(transport.exchanges, [token])
    save(RECORDINGS / "gmail" / f"{scenario}.json", exchanges)
    print(
        f"wrote gmail/{scenario}.json ({len(exchanges)} exchanges): read it before committing"
    )


def main() -> None:
    """Record the named provider's scenarios."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("provider", choices=["agentmail", "gmail"])
    parser.add_argument(
        "scenarios", nargs="*", default=["inbox", "auth_failure", "not_found"]
    )
    args = parser.parse_args()
    variable = "GMAIL_ACCESS_TOKEN" if args.provider == "gmail" else "AGENTMAIL_API_KEY"
    key = os.environ.get(variable)
    if not key:
        sys.exit(f"set {variable} to the credential of the recording mailbox")
    record = record_gmail if args.provider == "gmail" else record_agentmail
    for scenario in args.scenarios:
        record(scenario, key)


if __name__ == "__main__":
    main()
