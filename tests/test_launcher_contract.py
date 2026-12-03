"""The launcher contract: one suite, run over `FakeLauncher` and over `SdkLauncher`.

The SDK launcher is pointed at the replay `claude` executable, playing the cassettes in
`tests/cassettes` (reply, tool use, rate-limit event, error, hang). Each scenario is a
cassette for the SDK and a script for the fake; both must satisfy the same assertions.
"""

import asyncio

import pytest

from ea.launcher import (
    Caps,
    FakeLauncher,
    Hang,
    RateLimit,
    Result,
    SessionStarted,
    StartRequest,
    TextDelta,
    ToolUse,
    WarmRequest,
)
from ea.sdk_launcher import SdkLauncher

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


FAKE_SCRIPTS = {
    "reply": [TextDelta("po"), TextDelta("ng")],
    "tool_use": [ToolUse("Bash", {"command": "echo hello"}), TextDelta("done")],
    "rate_limit": [RateLimit("rejected"), Result("fake-1", is_error=True)],
    "error": [Result("fake-1", is_error=True)],
    "hang": [RateLimit("allowed"), Hang()],
}


class Backend:
    """How one launcher implementation plays a named scenario."""

    def __init__(self, kind, replay, monkeypatch):
        self.kind, self.replay, self.monkeypatch = kind, replay, monkeypatch

    def launcher(self, scenario):
        if self.kind == "fake":
            return FakeLauncher(lambda _request: FAKE_SCRIPTS[scenario])
        self.replay.play(self.monkeypatch, scenario)
        return SdkLauncher(cli_path=self.replay.cli_path)


@pytest.fixture(params=["fake", "sdk"])
def backend(request, replay, monkeypatch):
    return Backend(request.param, replay, monkeypatch)


def request_to(tmp_path, **kwargs):
    """A request run in a home that exists, as `ea setup` leaves it."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return StartRequest(agent="assistant", home=home, prompt="hi", **kwargs)


async def collect(launcher, request):
    return [event async for event in launcher.start(request)]


async def test_a_reply_streams_its_text_and_ends_in_a_result(backend, tmp_path):
    events = await collect(backend.launcher("reply"), request_to(tmp_path))
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert text == "pong"
    assert isinstance(events[-1], Result)
    assert not events[-1].is_error
    assert events[-1].session_id


async def test_a_new_session_announces_its_id_before_its_result(backend, tmp_path):
    events = await collect(backend.launcher("reply"), request_to(tmp_path))
    started = [e for e in events if isinstance(e, SessionStarted)]
    assert [e.session_id for e in started] == [events[-1].session_id]
    assert events.index(started[0]) < events.index(events[-1])


async def test_a_resumed_session_does_not_announce_an_id(backend, tmp_path):
    request = request_to(tmp_path, resume_id="sess-1")
    events = await collect(backend.launcher("reply"), request)
    assert not any(isinstance(e, SessionStarted) for e in events)


async def test_a_warmed_spare_serves_the_next_new_session(backend, tmp_path):
    launcher = backend.launcher("reply")
    env = {"EA_TOKEN": "spare"}
    (tmp_path / "home").mkdir(exist_ok=True)
    await launcher.warm(WarmRequest("assistant", tmp_path / "home", env))
    events = await collect(launcher, request_to(tmp_path, env=env))
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert text == "pong"
    assert isinstance(events[-1], Result)
    if backend.kind == "sdk":
        assert len(backend.replay.calls()) == 2  # one launch (argv), one prompt


async def test_a_session_closes_without_losing_its_id(backend, tmp_path):
    launcher = backend.launcher("reply")
    events = await collect(launcher, request_to(tmp_path))
    await launcher.close(events[-1].session_id)
    again = await collect(
        launcher, request_to(tmp_path, resume_id=events[-1].session_id)
    )
    assert isinstance(again[-1], Result)
    assert not again[-1].is_error


async def test_a_tool_use_is_reported_by_name(backend, tmp_path):
    events = await collect(backend.launcher("tool_use"), request_to(tmp_path))
    assert any(isinstance(e, ToolUse) and e.name == "Bash" for e in events)
    assert isinstance(events[-1], Result)


async def test_a_rate_limit_event_reaches_the_stream_before_the_result(
    backend, tmp_path
):
    events = await collect(backend.launcher("rate_limit"), request_to(tmp_path))
    limits = [e for e in events if isinstance(e, RateLimit)]
    assert [limit.status for limit in limits] == ["rejected"]
    assert isinstance(events[-1], Result)


async def test_a_failed_session_ends_in_an_error_result(backend, tmp_path):
    events = await collect(backend.launcher("error"), request_to(tmp_path))
    assert isinstance(events[-1], Result)
    assert events[-1].is_error


async def test_a_hung_session_ends_in_an_error_result_when_its_time_cap_passes(
    backend, tmp_path
):
    request = request_to(tmp_path, caps=Caps(max_seconds=1))
    events = await asyncio.wait_for(
        collect(backend.launcher("hang"), request), timeout=30
    )
    assert isinstance(events[-1], Result)
    assert events[-1].is_error


async def test_stop_interrupts_a_hung_session_into_an_error_result(backend, tmp_path):
    launcher = backend.launcher("hang")
    stream = launcher.start(request_to(tmp_path, resume_id="sess-1"))
    first = await asyncio.wait_for(anext(stream), timeout=30)
    assert first is not None
    await launcher.stop("sess-1")
    rest = await asyncio.wait_for(_drain(stream), timeout=30)
    assert isinstance(rest[-1], Result)
    assert rest[-1].is_error


async def test_compact_completes_for_a_session_that_ran(backend, tmp_path):
    launcher = backend.launcher("reply")
    events = await collect(launcher, request_to(tmp_path))
    await asyncio.wait_for(launcher.compact(events[-1].session_id), timeout=30)


async def _drain(stream):
    return [event async for event in stream]
