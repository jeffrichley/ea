"""The shared Google REST plumbing alone: bearer token, and Google's errors by kind.

Gmail, Calendar and Drive adapters all call through `GoogleApi`; each has its own tests
for what it sends. These pin how a failure becomes a `ProviderError`.
"""

import json

import httpx
import pytest

from ea.google import GoogleApi
from ea.mail import ProviderError

CREDENTIAL = json.dumps({"access_token": "ya29.secret-VALUE"})
URL = "https://example.googleapis.com/thing"


def api_answering(status, error=None, headers=None):
    body = {"error": error} if error else None

    def handler(request):
        return httpx.Response(status, json=body, headers=headers or {})

    return GoogleApi(httpx.Client(transport=httpx.MockTransport(handler)), "Gmail")


def reason(name, status="X"):
    return {
        "code": 0,
        "message": "words",
        "errors": [{"reason": name}],
        "status": status,
    }


@pytest.mark.parametrize(
    ("status", "error", "kind"),
    [
        (401, reason("authError"), "auth"),
        (403, reason("insufficientPermissions"), "auth"),
        (403, reason("rateLimitExceeded"), "rate_limited"),
        (403, reason("userRateLimitExceeded"), "rate_limited"),
        (429, None, "rate_limited"),
        (404, reason("notFound"), "not_found"),
        (500, None, "unavailable"),
        (503, reason("backendError"), "unavailable"),
        (400, reason("invalidArgument"), "failed"),
        (403, reason("accessNotConfigured"), "failed"),
    ],
)
def test_a_google_failure_is_mapped_to_its_kind_without_the_token(status, error, kind):
    with pytest.raises(ProviderError) as refused:
        api_answering(status, error).json(CREDENTIAL, "GET", URL)
    assert refused.value.kind == kind
    assert "ya29" not in str(refused.value)


def test_a_rate_limit_says_how_long_to_wait():
    with pytest.raises(ProviderError, match="45"):
        api_answering(429, None, {"retry-after": "45"}).json(CREDENTIAL, "GET", URL)


def test_an_answer_that_is_not_json_is_still_a_failure_of_the_right_kind():
    api = GoogleApi(
        httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(502, text="<html>"))
        ),
        "Drive",
    )
    with pytest.raises(ProviderError, match="Drive") as refused:
        api.json(CREDENTIAL, "GET", URL)
    assert refused.value.kind == "unavailable"


def test_a_network_failure_is_unavailable():
    def down(request):
        raise httpx.ConnectError("no route", request=request)

    api = GoogleApi(httpx.Client(transport=httpx.MockTransport(down)), "Calendar")
    with pytest.raises(ProviderError) as refused:
        api.json(CREDENTIAL, "GET", URL)
    assert refused.value.kind == "unavailable"


def test_a_call_sends_the_bearer_token_and_the_query():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    api = GoogleApi(httpx.Client(transport=httpx.MockTransport(handler)), "Drive")
    assert api.json(CREDENTIAL, "GET", URL, params=[("q", "a"), ("q", "b")]) == {
        "ok": True
    }
    assert seen[0].headers["authorization"] == "Bearer ya29.secret-VALUE"
    assert seen[0].url.params.get_list("q") == ["a", "b"]


def test_an_empty_success_answers_with_an_empty_object():
    api = api_answering(204)
    assert api.json(CREDENTIAL, "POST", URL) == {}
