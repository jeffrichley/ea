"""The Gmail adapter alone: what it sends, and how it reads what comes back.

Behaviour every provider shares is in `test_mail_contract.py`, the choice of provider
per account in `test_mail_routing.py`. These are the adapter's own: its requests and
its reading of Gmail's message shapes, over a replay transport, so nothing leaves the
machine.
"""

import base64
import json
from email import message_from_bytes

import httpx
import pytest

from ea.gmail import GmailProvider
from ea.mail import ProviderError
from ea.recordings import ReplayTransport, load
from helpers import RECORDINGS

TOKEN = "ya29.token-VALUE-for-tests"
CREDENTIAL = json.dumps({"access_token": TOKEN, "refresh_token": "1//refresh"})
MESSAGES = "https://gmail.googleapis.com/gmail/v1/users/me/messages"


def adapter(scenario="inbox", exchanges=None):
    transport = ReplayTransport(
        exchanges or load(RECORDINGS / "gmail" / f"{scenario}.json")
    )
    return GmailProvider(httpx.Client(transport=transport)), transport


def answer(url, body, method="GET"):
    return {
        "request": {"method": method, "url": url},
        "response": {"status": 200, "headers": {}, "json": body},
    }


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_every_call_carries_the_access_token_as_a_bearer_token():
    provider, transport = adapter()
    provider.search(CREDENTIAL, "", 20)
    assert {r.headers["authorization"] for r in transport.requests} == {
        f"Bearer {TOKEN}"
    }


def test_the_refresh_token_is_never_sent():
    provider, transport = adapter()
    provider.search(CREDENTIAL, "", 20)
    assert all(
        "1//refresh" not in str(r.headers) + str(r.url) for r in transport.requests
    )


def test_a_credential_that_is_not_a_token_is_an_auth_failure_without_a_request():
    provider, transport = adapter()
    with pytest.raises(ProviderError) as refused:
        provider.search("not json", "", 20)
    assert refused.value.kind == "auth"
    assert transport.requests == []


def test_search_asks_gmail_for_metadata_only_never_a_body():
    provider, transport = adapter()
    provider.search(CREDENTIAL, "", 20)
    assert {r.url.params["format"] for r in transport.requests[1:]} == {"metadata"}


def test_a_message_dates_as_the_time_it_arrived():
    provider, _ = adapter()
    assert provider.search(CREDENTIAL, "", 20)[0].date == "2026-12-03T09:00:00Z"


def test_a_search_follows_gmails_pages_up_to_its_limit():
    first = answer(
        f"{MESSAGES}?maxResults=3",
        {"messages": [{"id": "a"}, {"id": "b"}], "nextPageToken": "t2"},
    )
    second = answer(
        f"{MESSAGES}?maxResults=1&pageToken=t2", {"messages": [{"id": "c"}]}
    )
    meta = [
        answer(
            f"{MESSAGES}/{i}?format=metadata&metadataHeaders=From&metadataHeaders=Subject&metadataHeaders=Date",
            {"id": i, "internalDate": "0", "payload": {"headers": []}},
        )
        for i in "abc"
    ]
    provider, _ = adapter(exchanges=[first, second, *meta])
    assert [m.id for m in provider.search(CREDENTIAL, "", 3)] == ["a", "b", "c"]


def test_a_message_with_only_html_reads_as_its_html():
    provider, _ = adapter()
    (meta,) = provider.search(CREDENTIAL, "Invoice 42", 20)
    assert "<b>$420</b>" in provider.read(CREDENTIAL, meta.id).text


def test_plain_text_is_preferred_over_html_in_a_multipart_message():
    parts = {
        "id": "a",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": b64("plain words")}},
                {"mimeType": "text/html", "body": {"data": b64("<p>html words</p>")}},
            ],
        },
    }
    provider, _ = adapter(exchanges=[answer(f"{MESSAGES}/a?format=full", parts)])
    assert provider.read(CREDENTIAL, "a").text == "plain words"


def test_an_attachment_over_the_cap_is_left_out_and_said_so():
    big = {
        "id": "a",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": b64("hi")}},
                {
                    "mimeType": "video/mp4",
                    "filename": "film.mp4",
                    "body": {"attachmentId": "att", "size": 11 * 1024 * 1024},
                },
            ],
        },
    }
    provider, transport = adapter(exchanges=[answer(f"{MESSAGES}/a?format=full", big)])
    message = provider.read(CREDENTIAL, "a")
    assert message.attachments == ()
    assert "film.mp4" in message.text
    assert len(transport.requests) == 1


def sent_mail(transport):
    request = transport.requests[-1]
    raw = json.loads(request.content)["raw"]
    return message_from_bytes(base64.urlsafe_b64decode(raw))


def test_a_sent_message_is_plain_text_to_the_recipient():
    provider, transport = adapter()
    provider.send(CREDENTIAL, "friend@example.com", "Lunch?", "Noon works.")
    mail = sent_mail(transport)
    assert (mail["To"], mail["Subject"]) == ("friend@example.com", "Lunch?")
    assert mail.get_payload().strip() == "Noon works."


def test_a_reply_stays_in_the_thread_it_answers():
    provider, transport = adapter()
    provider.reply(CREDENTIAL, "18f000000000001", "Paid, thanks.")
    mail = sent_mail(transport)
    assert json.loads(transport.requests[-1].content)["threadId"] == "18f000000000001"
    assert mail["Subject"] == "Re: Invoice 42 due"
    assert (
        mail["In-Reply-To"]
        == mail["References"]
        == "<18f000000000001@mail.example.com>"
    )
    assert "billing@example.com" in mail["To"]


def test_a_label_that_exists_is_used_not_made_again():
    labels = answer(
        "https://gmail.googleapis.com/gmail/v1/users/me/labels",
        {"labels": [{"id": "Label_1", "name": "Receipts"}]},
    )
    modify = answer(f"{MESSAGES}/a/modify", {"id": "a"}, "POST")
    modify["request"]["json"] = {"addLabelIds": ["Label_1"]}
    provider, transport = adapter(exchanges=[labels, modify])
    provider.label(CREDENTIAL, "a", "receipts")
    assert [r.method for r in transport.requests] == ["GET", "POST"]


def test_a_line_break_in_a_subject_cannot_inject_a_header():
    provider, transport = adapter()
    with pytest.raises(ProviderError):
        provider.send(CREDENTIAL, "a@example.com", "Hi\nBcc: eve@example.net", "text")
    assert transport.requests == []
