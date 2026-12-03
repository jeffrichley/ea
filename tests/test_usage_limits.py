"""Usage limits: a rejected subscription holds work, never drops it, and resumes at reset.

Driven at the session manager's and worker manager's edge, with `FakeLauncher` emitting
rate-limit events and a clock the test moves. A layer test, for the reset time and the
held queue; the limit hold is also driven through the daemon's HTTP and SSE edge in
`test_daemon.py`.
"""

import pytest

from ea.launcher import FakeLauncher, RateLimit, Result, TextDelta
from ea.ledger import NewTask
from helpers import ManualClock

pytestmark = pytest.mark.anyio

HOUR = 3600


def reset_in(seconds):
    """The reset time `seconds` after the start of every test's manual clock."""
    return ManualClock().at(seconds).isoformat()


def limit_script(rejections=1):
    """A launcher script that is rejected until `rejections` turns have passed."""
    seen = []

    def script(request):
        seen.append(request.prompt)
        if len(seen) <= rejections:
            return [
                RateLimit("rejected", reset_in(HOUR), "seven_day"),
                Result("fake-limit", is_error=True),
            ]
        return [TextDelta(f"done: {request.prompt}")]

    return script


def thread_of(managed):
    return managed.store.create_thread("topic", "assistant").id


def kinds(managed, thread_id):
    return [
        i.body["kind"] for i in managed.store.list_items(thread_id) if i.type == "event"
    ]


def replies(managed, thread_id):
    return [
        i.body["text"]
        for i in managed.store.list_items(thread_id)
        if i.author == "assistant"
    ]


async def test_rate_limit_events_are_recorded_with_window_and_reset(make_manager):
    managed = make_manager(
        FakeLauncher(
            lambda _r: [
                RateLimit("allowed_warning", reset_in(5 * HOUR), "five_hour"),
                TextDelta("hi"),
            ]
        )
    )
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()

    [record] = managed.limits.history()
    assert (record.window, record.status) == ("five_hour", "allowed_warning")
    assert record.resets_at == reset_in(5 * HOUR)


async def test_a_rejected_turn_is_not_a_failure_and_is_held_for_the_reset(make_manager):
    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()

    assert "run_failed" not in kinds(managed, thread)
    assert replies(managed, thread) == []
    assert len(managed.launcher.started) == 1


async def test_the_principal_is_told_the_limit_is_hit_and_when_it_resets(make_manager):
    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()

    [event] = [
        i
        for i in managed.store.list_items(thread)
        if i.type == "event" and i.body["kind"] == "limit_hit"
    ]
    assert event.body["resets_at"] == reset_in(HOUR)
    assert event.author == "daemon"


async def test_a_message_sent_while_limited_is_answered_with_the_limit_at_once(
    make_manager,
):
    managed = make_manager(FakeLauncher(limit_script()))
    first = thread_of(managed)
    managed.sessions.post(first, "principal", "hello")
    await managed.sessions.drain()
    other = thread_of(managed)
    managed.sessions.post(other, "principal", "anyone there?")
    await managed.sessions.drain()

    assert "limit_hit" in kinds(managed, other)
    assert len(managed.launcher.started) == 1  # nothing was started while limited


async def test_every_message_held_by_the_limit_gets_the_limit_reply(make_manager):
    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    managed.sessions.post(thread, "principal", "and also")
    await managed.sessions.drain()

    assert kinds(managed, thread).count("limit_hit") == 2


async def test_held_work_runs_after_the_reset_and_not_before(make_manager):
    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()

    managed.clock.advance(HOUR - 1)
    await managed.sessions.resume()
    await managed.sessions.drain()
    assert replies(managed, thread) == []

    managed.clock.advance(2)
    await managed.sessions.resume()
    await managed.sessions.drain()
    assert replies(managed, thread) == ["done: hello"]


async def test_held_principal_messages_still_come_before_held_notices(make_manager):
    from ea.sessions import Priority

    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()
    managed.sessions.enqueue(thread, "assistant", "a notice", Priority.NOTICE)
    managed.sessions.post(thread, "principal", "second")
    await managed.sessions.drain()

    managed.clock.advance(HOUR + 1)
    await managed.sessions.resume()
    await managed.sessions.drain()

    assert [r.prompt for r in managed.launcher.started] == [
        "hello",
        "hello",
        "second",
        "a notice",
    ]


async def test_an_allowed_event_lifts_the_hold_before_the_reset(make_manager):
    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()
    managed.limits.record(RateLimit("allowed", reset_in(HOUR), "seven_day"))

    await managed.sessions.resume()
    await managed.sessions.drain()
    assert replies(managed, thread) == ["done: hello"]


async def test_a_limit_with_no_reset_time_is_tried_again_later(make_manager):
    def script(request):
        if request.resume_id is None and request.prompt == "hello":
            return [
                RateLimit("rejected", None, "five_hour"),
                Result("x", is_error=True),
            ]
        return [TextDelta("ok")]

    managed = make_manager(FakeLauncher(script))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()
    assert managed.limits.waiting_until() is not None

    managed.clock.advance(HOUR)
    assert managed.limits.waiting_until() is None


async def test_the_hold_survives_a_restart(make_manager):
    managed = make_manager(FakeLauncher(limit_script()))
    thread = thread_of(managed)
    managed.sessions.post(thread, "principal", "hello")
    await managed.sessions.drain()

    from ea.limits import UsageLimits

    assert UsageLimits(managed.store).waiting_until() == managed.clock.at(HOUR)


async def test_a_worker_run_that_hits_the_limit_is_held_and_sent_again_after_it(
    make_bench,
):
    bench = make_bench(FakeLauncher(limit_script()))
    task = bench.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )

    await bench.workers.dispatch()
    await bench.workers.drain()

    [run] = bench.ledger.list_runs(task.id)
    assert run.outcome == "limited"
    assert bench.ledger.require(task.id).status == "open"  # not blocked, no notice
    assert bench.ledger.list_notices("assistant") == []

    await bench.workers.dispatch()  # still limited: nothing starts
    await bench.workers.drain()
    assert len(bench.launcher.started) == 1

    bench.clock.advance(HOUR + 1)
    await bench.workers.dispatch()
    await bench.workers.drain()
    assert len(bench.launcher.started) == 2


async def test_a_new_task_is_not_started_while_limited(make_bench):
    bench = make_bench()
    bench.limits.record(RateLimit("rejected", reset_in(HOUR), "seven_day"))
    bench.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )
    await bench.workers.dispatch()
    await bench.workers.drain()
    assert bench.launcher.started == []
