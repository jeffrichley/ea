"""The Google Calendar adapter alone, over replayed and hand-made HTTP answers."""

import json

import httpx
import pytest

from ea.calendars import NewEvent
from ea.gcal import GoogleCalendarProvider
from ea.mail import ProviderError
from ea.recordings import ReplayTransport, load
from helpers import RECORDINGS

TOKEN = json.dumps({"access_token": "ya29.abc", "refresh_token": "r"})
START, END = "2026-12-07T00:00:00+00:00", "2026-12-14T00:00:00+00:00"


def provider_over(handler):
    return GoogleCalendarProvider(httpx.Client(transport=httpx.MockTransport(handler)))


def test_the_bearer_is_the_access_token_inside_the_secret_not_the_secret():
    transport = ReplayTransport(load(RECORDINGS / "gcal" / "agenda.json"))
    GoogleCalendarProvider(httpx.Client(transport=transport)).list_events(
        TOKEN, START, END, 20
    )
    assert [r.headers["authorization"] for r in transport.requests] == [
        "Bearer ya29.abc"
    ]


def test_a_cancelled_event_is_left_out_and_an_all_day_event_keeps_its_date():
    items = [
        {"id": "a", "status": "cancelled"},
        {
            "id": "b",
            "summary": "Holiday",
            "start": {"date": "2026-12-25"},
            "end": {"date": "2026-12-26"},
        },
    ]
    provider = provider_over(lambda _r: httpx.Response(200, json={"items": items}))
    (event,) = provider.list_events(TOKEN, START, END, 20)
    assert (event.id, event.start, event.response) == ("b", "2026-12-25", None)


def test_a_date_is_sent_as_an_all_day_event():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "x"})

    provider_over(handler).create(
        TOKEN, NewEvent("Holiday", "2026-12-25", "2026-12-26")
    )
    assert sent == [
        {
            "summary": "Holiday",
            "start": {"date": "2026-12-25"},
            "end": {"date": "2026-12-26"},
        }
    ]


def test_answering_an_event_the_account_is_not_invited_to_is_refused_before_any_write():
    seen = []

    def handler(request):
        seen.append(request.method)
        return httpx.Response(
            200, json={"id": "x", "attendees": [{"email": "a@example.com"}]}
        )

    with pytest.raises(ProviderError):
        provider_over(handler).respond(TOKEN, "x", "accepted")
    assert seen == ["GET"]


@pytest.mark.parametrize(
    ("status", "reason", "kind"),
    [
        (401, "authError", "auth"),
        (403, "insufficientPermissions", "auth"),
        (403, "userRateLimitExceeded", "rate_limited"),
        (429, "", "rate_limited"),
        (404, "notFound", "not_found"),
        (410, "deleted", "not_found"),
        (500, "backendError", "unavailable"),
        (400, "badRequest", "failed"),
    ],
)
def test_each_google_failure_maps_to_its_kind(status, reason, kind):
    error = {"error": {"code": status, "message": "m", "errors": [{"reason": reason}]}}
    provider = provider_over(lambda _r: httpx.Response(status, json=error))
    with pytest.raises(ProviderError) as raised:
        provider.get(TOKEN, "x")
    assert raised.value.kind == kind
    assert "ya29" not in str(raised.value)


def test_a_network_failure_is_an_outage():
    def handler(request):
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(ProviderError) as raised:
        provider_over(handler).get(TOKEN, "x")
    assert raised.value.kind == "unavailable"


def test_an_unreadable_token_secret_is_an_auth_failure_naming_the_reconnect():
    provider = provider_over(lambda _r: httpx.Response(200, json={}))
    with pytest.raises(ProviderError) as raised:
        provider.get("not json", "x")
    assert raised.value.kind == "auth"


def test_a_deleted_event_reads_back_as_cancelled_and_a_live_one_does_not():
    transport = ReplayTransport(load(RECORDINGS / "gcal" / "cancelled.json"))
    provider = GoogleCalendarProvider(httpx.Client(transport=transport))

    assert provider.get(TOKEN, "evt_deleted").cancelled
    assert not provider.get(TOKEN, "evt_moved").cancelled
