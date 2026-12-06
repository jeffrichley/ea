"""The recording tools every provider's tests share: replay, record, scrub."""

import httpx
import pytest

from ea.recordings import (
    RecordingError,
    RecordingTransport,
    ReplayTransport,
    load,
    save,
    scrub,
)


def exchange(url, body, method="GET", sent=None):
    request = {"method": method, "url": url}
    if sent is not None:
        request["json"] = sent
    return {"request": request, "response": {"status": 200, "json": body}}


def client(*exchanges):
    return httpx.Client(transport=ReplayTransport(list(exchanges)))


def test_a_request_the_recording_lacks_fails_loudly():
    with pytest.raises(RecordingError):
        client().get("https://api.example.com/x")


def test_the_order_of_a_query_does_not_matter():
    http = client(exchange("https://api.example.com/x?a=1&b=2", {"ok": True}))
    assert http.get("https://api.example.com/x?b=2&a=1").json() == {"ok": True}


def test_repeated_requests_answer_in_recorded_order_and_the_last_repeats():
    url = "https://api.example.com/x"
    http = client(exchange(url, 1), exchange(url, 2))
    assert [http.get(url).json() for _ in range(3)] == [1, 2, 2]


def test_a_recorded_body_must_match_what_was_sent():
    url = "https://api.example.com/x"
    http = client(exchange(url, 1, "POST", {"a": 1}))
    assert http.post(url, json={"a": 1}).json() == 1
    with pytest.raises(RecordingError):
        http.post(url, json={"a": 2})


def test_what_is_recorded_replays_and_holds_no_authorization(tmp_path):
    real = httpx.MockTransport(lambda r: httpx.Response(200, json={"hello": "world"}))
    recorder = RecordingTransport(real)
    httpx.Client(transport=recorder).get(
        "https://api.example.com/x", headers={"Authorization": "Bearer sekret"}
    )
    path = tmp_path / "scenario.json"
    save(path, recorder.exchanges)
    assert "sekret" not in path.read_text()
    assert client(*load(path)).get("https://api.example.com/x").json() == {
        "hello": "world"
    }


def test_a_scrubbed_recording_no_longer_holds_the_secret():
    kept = scrub(
        [exchange("https://api.example.com/x", {"key": 'sek"ret'})], ['sek"ret']
    )
    assert "sek" not in str(kept)
