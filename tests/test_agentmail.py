"""The AgentMail adapter alone: what it sends, and how it maps what comes back.

Behaviour every provider shares is in `test_mail_contract.py`. These are the adapter's
own: its requests, its error kinds, its paging. It runs over the real httpx client with
a replay transport, so nothing leaves the machine.
"""

import httpx
import pytest

from ea.agentmail import MAX_PAGES, AgentMailProvider
from ea.mail import ProviderError
from ea.recordings import RecordingError, ReplayTransport, load
from helpers import RECORDINGS

KEY = "pepper-key-VALUE-for-tests"
INBOX = "https://api.agentmail.to/v0/inboxes"


def adapter(scenario="inbox", exchanges=None):
    transport = ReplayTransport(
        exchanges or load(RECORDINGS / "agentmail" / f"{scenario}.json")
    )
    return AgentMailProvider(httpx.Client(transport=transport)), transport


def exchange(url, body, status=200, headers=None, method="GET"):
    return {
        "request": {"method": method, "url": url},
        "response": {"status": status, "headers": headers or {}, "json": body},
    }


def listing(*ids, token=None):
    page = {
        "messages": [
            {"message_id": i, "from": f"{i}@example.com", "subject": "s", "size": 1}
            for i in ids
        ]
    }
    if token:
        page["next_page_token"] = token
    return page


LOOKUP = exchange(f"{INBOX}?limit=1", {"inboxes": [{"inbox_id": "p@agentmail.to"}]})
MESSAGES = f"{INBOX}/p@agentmail.to/messages"


def test_every_call_carries_the_key_as_a_bearer_token():
    provider, transport = adapter()
    provider.search(KEY, "", 20)
    assert {r.headers["authorization"] for r in transport.requests} == {f"Bearer {KEY}"}


def test_the_key_is_not_sent_to_the_attachment_download_host():
    provider, transport = adapter()
    (meta,) = provider.search(KEY, "invoice", 5)
    provider.read(KEY, meta.id)
    download = [r for r in transport.requests if r.url.host != "api.agentmail.to"]
    assert [r.headers.get("authorization") for r in download] == [None]


def test_a_message_with_only_html_reads_as_its_html():
    provider, _ = adapter()
    (meta,) = provider.search(KEY, "invoice", 5)
    assert "<b>$420</b>" in provider.read(KEY, meta.id).text


def test_sending_posts_the_message_to_the_inboxs_send_route():
    provider, transport = adapter()
    sent = provider.send(KEY, "friend@example.com", "Lunch?", "Noon works.")
    assert sent == "<sent-1@agentmail.to>"
    assert transport.requests[-1].url.path.endswith("/messages/send")


def test_a_body_the_recording_does_not_hold_is_refused():
    provider, _ = adapter()
    with pytest.raises(RecordingError):
        provider.send(KEY, "friend@example.com", "Lunch?", "Another text.")


@pytest.mark.parametrize(
    ("scenario", "kind"),
    [
        ("auth_failure", "auth"),
        ("rate_limited", "rate_limited"),
        ("unavailable", "unavailable"),
    ],
)
def test_a_refusal_is_mapped_to_its_kind_and_never_holds_the_key(scenario, kind):
    provider, _ = adapter(scenario)
    with pytest.raises(ProviderError) as refused:
        provider.search(KEY, "", 5)
    assert refused.value.kind == kind
    assert KEY not in str(refused.value)


def test_a_rate_limit_says_how_long_to_wait():
    provider, _ = adapter("rate_limited")
    with pytest.raises(ProviderError, match="30"):
        provider.search(KEY, "", 5)


def test_an_unknown_message_is_not_found():
    provider, _ = adapter("not_found")
    with pytest.raises(ProviderError) as refused:
        provider.read(KEY, "missing")
    assert refused.value.kind == "not_found"


def test_a_network_failure_is_unavailable():
    def down(request):
        raise httpx.ConnectError("no route", request=request)

    provider = AgentMailProvider(httpx.Client(transport=httpx.MockTransport(down)))
    with pytest.raises(ProviderError) as refused:
        provider.search(KEY, "", 5)
    assert refused.value.kind == "unavailable"


def test_a_key_with_no_inbox_says_to_make_one():
    provider, _ = adapter(
        exchanges=[exchange(f"{INBOX}?limit=1", {"inboxes": [], "count": 0})]
    )
    with pytest.raises(ProviderError, match="no inbox"):
        provider.search(KEY, "", 5)


def test_a_search_pages_back_for_a_match_and_stops_at_its_limit():
    provider, transport = adapter(
        exchanges=[
            LOOKUP,
            exchange(
                f"{MESSAGES}?ascending=false&limit=100", listing("a", "b", token="t2")
            ),
            exchange(
                f"{MESSAGES}?ascending=false&limit=100&page_token=t2", listing("c")
            ),
        ]
    )
    assert [m.id for m in provider.search(KEY, "example.com", 3)] == ["a", "b", "c"]
    assert [m.id for m in provider.search(KEY, "c@", 3)] == ["c"]
    assert len(transport.requests) == 6


def test_a_search_never_looks_back_further_than_its_page_cap():
    pages = [
        exchange(
            f"{MESSAGES}?ascending=false&limit=100"
            + (f"&page_token=t{n}" if n else ""),
            listing(f"m{n}", token=f"t{n + 1}"),
        )
        for n in range(MAX_PAGES + 2)
    ]
    provider, transport = adapter(exchanges=[LOOKUP, *pages])
    assert provider.search(KEY, "nothing-matches", 5) == []
    assert len(transport.requests) == 1 + MAX_PAGES


def test_a_listed_message_carries_its_labels():
    provider, _ = adapter()

    found = provider.search(KEY, "", 20)

    assert "received" in found[0].labels
