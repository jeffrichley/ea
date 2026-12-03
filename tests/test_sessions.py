"""The session lifecycle, at the session manager's edge: FakeLauncher and a manual clock.

A layer test: the lifecycle (idle close, compaction, spares, caps, priority) needs a
clock the test moves and a gate on each turn. Resume and stop are also driven through
the daemon's HTTP and SSE edge in `test_daemon.py`.
"""

import pytest

from ea.launcher import FakeLauncher, Hang, Result, TextDelta, Usage
from ea.sessions import Priority, SessionSettings
from helpers import Gate, until

pytestmark = pytest.mark.anyio


def new_thread(managed, holder="assistant"):
    return managed.store.create_thread("topic", holder=holder).id


def events_of(managed, thread_id, kind):
    return [
        item
        for item in managed.store.list_items(thread_id)
        if item.type == "event" and item.body["kind"] == kind
    ]


def replies(managed, thread_id):
    return [
        item.body["text"]
        for item in managed.store.list_items(thread_id)
        if item.author == "assistant"
    ]


async def test_a_threads_next_turn_resumes_its_session_by_id(make_manager):
    managed = make_manager()
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "one")
    await managed.sessions.drain()
    managed.sessions.post(thread, "principal", "two")
    await managed.sessions.drain()

    first, second = managed.launcher.started
    assert first.resume_id is None
    assert second.resume_id == managed.launcher.session_ids[0]


async def test_a_crashed_session_is_resumed_by_its_id(make_manager):
    def script(request):
        if request.resume_id is None:
            return [TextDelta("half"), Result("fake-1", is_error=True)]
        return [TextDelta("recovered")]

    managed = make_manager(launcher=FakeLauncher(script))
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "go")
    await managed.sessions.drain()

    assert [r.resume_id for r in managed.launcher.started] == [None, "fake-1"]
    assert replies(managed, thread) == ["recovered"]
    assert not events_of(managed, thread, "run_failed")


async def test_a_resumed_session_that_already_had_the_prompt_is_not_sent_it_twice(
    make_manager,
):
    def script(request):
        if request.resume_id is None:
            return [TextDelta("half"), Result("fake-1", is_error=True)]
        return [TextDelta("recovered")]

    managed = make_manager(launcher=FakeLauncher(script))
    managed.sessions.post(new_thread(managed), "principal", "book the flight")
    await managed.sessions.drain()

    first, resumed = managed.launcher.started
    assert first.prompt == "book the flight"
    assert resumed.prompt != "book the flight"


async def test_a_resume_that_never_started_is_sent_the_same_prompt_again(make_manager):
    attempts = []

    def script(request):
        attempts.append(request.prompt)
        if request.prompt == "second" and attempts.count("second") == 1:
            raise RuntimeError("could not spawn")
        return [TextDelta("ok")]

    managed = make_manager(launcher=FakeLauncher(script))
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "first")
    await managed.sessions.drain()
    managed.sessions.post(thread, "principal", "second")
    await managed.sessions.drain()

    assert attempts == ["first", "second", "second"]


async def test_a_session_that_keeps_crashing_ends_in_a_failure_event(make_manager):
    managed = make_manager(
        launcher=FakeLauncher(lambda _r: [Result("x", is_error=True)])
    )
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "go")
    await managed.sessions.drain()

    assert len(managed.launcher.started) == 2  # the run, and one resume
    assert len(events_of(managed, thread, "run_failed")) == 1


async def test_a_principal_message_jumps_ahead_of_queued_notices(make_manager):
    gate = Gate()
    managed = make_manager(launcher=FakeLauncher(gate.script))
    thread = new_thread(managed)
    managed.sessions.enqueue(thread, "assistant", "notice 1", Priority.NOTICE)
    await until(lambda: gate.entered == ["notice 1"])
    managed.sessions.enqueue(thread, "assistant", "notice 2", Priority.NOTICE)
    managed.sessions.post(thread, "principal", "me")
    for prompt in ("notice 1", "me", "notice 2"):
        gate.open(prompt)
    await managed.sessions.drain()

    # The turn running when the principal wrote finishes; then the principal goes.
    assert gate.entered == ["notice 1", "me", "notice 2"]


async def test_stop_interrupts_a_brand_new_first_turn(make_manager):
    managed = make_manager(launcher=FakeLauncher(lambda _r: [Hang()]))
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "go")
    await until(lambda: managed.launcher.started)

    assert await managed.sessions.stop(thread)
    await managed.sessions.drain()

    assert managed.launcher.stopped
    assert events_of(managed, thread, "run_stopped")
    assert not events_of(managed, thread, "run_failed")
    assert len(managed.launcher.started) == 1  # a stopped turn is not resumed


async def test_stop_with_no_turn_running_says_so(make_manager):
    managed = make_manager()
    thread = new_thread(managed)

    assert not await managed.sessions.stop(thread)


async def test_stop_leaves_queued_turns_to_run(make_manager):
    def script(request):
        return [Hang()] if request.prompt == "first" else [TextDelta("done")]

    managed = make_manager(launcher=FakeLauncher(script))
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "first")
    await until(lambda: managed.launcher.started)
    managed.sessions.post(thread, "principal", "second")
    await managed.sessions.stop(thread)
    await managed.sessions.drain()

    assert replies(managed, thread) == ["done"]


def quiet_session(make_manager, tokens, settings=None):
    """A manager whose one thread has had a turn that used `tokens` of context."""
    managed = make_manager(
        launcher=FakeLauncher(
            lambda _r: [TextDelta("hi"), Result("s1", usage=Usage(input_tokens=tokens))]
        ),
        settings=settings,
    )
    return managed, new_thread(managed)


async def test_a_quiet_session_is_closed_after_the_idle_time_and_keeps_its_id(
    make_manager,
):
    managed, thread = quiet_session(make_manager, tokens=10)
    managed.sessions.post(thread, "principal", "hi")
    await managed.sessions.drain()

    managed.clock.advance(15 * 60 - 1)
    await managed.sessions.sweep()
    assert not managed.launcher.closed

    managed.clock.advance(1)
    await managed.sessions.sweep()
    assert managed.launcher.closed == ["s1"]
    assert managed.store.get_session_id(thread, "assistant") == "s1"
    assert not managed.launcher.compacted  # small context: nothing to compact


async def test_a_large_context_is_compacted_before_the_session_is_closed(
    make_manager,
):
    managed, thread = quiet_session(make_manager, tokens=150_000)
    managed.sessions.post(thread, "principal", "hi")
    await managed.sessions.drain()

    managed.clock.advance(15 * 60)
    await managed.sessions.sweep()

    assert managed.launcher.compacted == ["s1"]
    assert managed.launcher.closed == ["s1"]


async def test_the_idle_time_and_compaction_size_are_settings(make_manager):
    settings = SessionSettings(idle_seconds=60, compact_tokens=500)
    managed, thread = quiet_session(make_manager, tokens=500, settings=settings)
    managed.sessions.post(thread, "principal", "hi")
    await managed.sessions.drain()

    managed.clock.advance(60)
    await managed.sessions.sweep()

    assert managed.launcher.compacted == ["s1"]


async def test_a_closed_session_is_resumed_by_the_next_message_and_closed_once(
    make_manager,
):
    managed, thread = quiet_session(make_manager, tokens=10)
    managed.sessions.post(thread, "principal", "hi")
    await managed.sessions.drain()
    managed.clock.advance(15 * 60)
    await managed.sessions.sweep()
    await managed.sessions.sweep()
    assert managed.launcher.closed == ["s1"]

    managed.sessions.post(thread, "principal", "back")
    await managed.sessions.drain()

    assert managed.launcher.started[-1].resume_id == "s1"


async def test_a_session_still_in_a_turn_is_not_closed(make_manager):
    gate = Gate()
    managed = make_manager(launcher=FakeLauncher(gate.script))
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "slow")
    await until(lambda: gate.entered)
    managed.clock.advance(3600)
    await managed.sessions.sweep()
    gate.open("slow")
    await managed.sessions.drain()

    assert not managed.launcher.closed


async def test_a_warm_spare_serves_the_next_new_thread_and_is_replaced(make_manager):
    managed = make_manager()
    await managed.sessions.warm_spare()
    assert len(managed.launcher.warmed) == 1

    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "hi")
    await managed.sessions.drain()

    assert managed.launcher.spares_taken == managed.launcher.warmed[:1]
    assert len(managed.launcher.warmed) == 2  # a fresh spare for the one after
    token = managed.launcher.started[0].env["EA_TOKEN"]
    assert token in managed.launcher.warmed[0].env.values()


async def test_a_spare_sessions_token_is_good_only_for_the_thread_it_took(
    make_manager,
):
    seen = {}

    def script(request):
        session = managed.tokens.lookup(request.env["EA_TOKEN"])
        seen["thread"] = session.thread_id if session else None
        return [TextDelta("hi")]

    managed = make_manager(launcher=FakeLauncher(script))
    spare = managed.tokens.reserve("assistant")
    assert managed.tokens.lookup(spare.token) is None  # speaks for no one yet
    await managed.sessions.warm_spare()
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "hi")
    await managed.sessions.drain()

    assert seen["thread"] == thread


async def test_a_resumed_thread_does_not_take_the_spare(make_manager):
    managed = make_manager()
    thread = new_thread(managed)
    managed.sessions.post(thread, "principal", "one")
    await managed.sessions.drain()
    await managed.sessions.warm_spare()
    managed.sessions.post(thread, "principal", "two")
    await managed.sessions.drain()

    assert not managed.launcher.spares_taken


async def test_by_default_sessions_in_different_threads_run_at_once(make_manager):
    gate = Gate()
    managed = make_manager(launcher=FakeLauncher(gate.script))
    for prompt in ("a", "b", "c"):
        managed.sessions.post(new_thread(managed), "principal", prompt)
    await until(lambda: sorted(gate.entered) == ["a", "b", "c"])
    for prompt in "abc":
        gate.open(prompt)
    await managed.sessions.drain()


@pytest.mark.parametrize(
    "settings",
    [
        SessionSettings(max_sessions=1),
        SessionSettings(max_sessions_per_agent={"assistant": 1}),
    ],
    ids=["install cap", "agent cap"],
)
async def test_a_session_cap_holds_a_turn_back_until_a_slot_frees(
    make_manager, settings
):
    gate = Gate()
    managed = make_manager(launcher=FakeLauncher(gate.script), settings=settings)
    managed.sessions.post(new_thread(managed), "principal", "a")
    managed.sessions.post(new_thread(managed), "principal", "b")
    await until(lambda: gate.entered)
    assert len(gate.entered) == 1

    gate.open(gate.entered[0])
    await until(lambda: len(gate.entered) == 2)
    gate.open(gate.entered[1])
    await managed.sessions.drain()


async def test_at_a_cap_a_principal_turn_goes_before_a_queued_notice(make_manager):
    gate = Gate()
    managed = make_manager(
        launcher=FakeLauncher(gate.script), settings=SessionSettings(max_sessions=1)
    )
    managed.sessions.post(new_thread(managed), "principal", "running")
    await until(lambda: gate.entered == ["running"])
    managed.sessions.enqueue(
        new_thread(managed), "assistant", "a notice", Priority.NOTICE
    )
    managed.sessions.post(new_thread(managed), "principal", "from you")

    gate.open("running")
    await until(lambda: len(gate.entered) == 2)
    assert gate.entered[1] == "from you"
    gate.open("from you")
    gate.open("a notice")
    await managed.sessions.drain()


async def test_an_agent_cap_does_not_hold_back_another_agent(make_manager):
    gate = Gate()
    managed = make_manager(
        launcher=FakeLauncher(gate.script),
        settings=SessionSettings(max_sessions_per_agent={"assistant": 1}),
    )
    managed.sessions.post(new_thread(managed), "principal", "a")
    managed.sessions.post(new_thread(managed, holder="other"), "principal", "b")
    await until(lambda: sorted(gate.entered) == ["a", "b"])
    gate.open("a")
    gate.open("b")
    await managed.sessions.drain()
