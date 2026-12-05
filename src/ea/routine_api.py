"""The routines' routes, `/agent/routines`: add, list, show and remove, for agents.

A routine belongs to the agent that adds it. Anyone may read; the owner or the
Assistant removes. Adding or removing wakes the daemon's loop so it re-reads the
earliest fire time.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.api_common import refuse
from ea.ledger import ASSISTANT, Ledger, Run
from ea.routine_jobs import (
    CommandJob,
    Job,
    NoOutput,
    Output,
    RemindJob,
    RunJob,
    ThreadOutput,
    parse_output,
)
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import (
    DEFAULT_CHECK_AT,
    TRIGGERS,
    AtTrigger,
    CatchUp,
    CatchUpPolicy,
    CronTrigger,
    EveryTrigger,
    OnSignal,
    SilenceTrigger,
    Trigger,
    parse_check_at,
    parse_hours,
    parse_interval,
)
from ea.routines import CheckRun, NewRoutine, Routine, Routines, Skip
from ea.signals import parse_filter
from ea.store import PAUSED
from ea.task_api import parse_time
from ea.tokens import AgentSession


class RoutineOut(BaseModel):
    """A routine."""

    id: str
    name: str
    owner: str
    thread_id: str | None
    trigger: dict[str, Any]
    job: dict[str, Any]
    output: dict[str, Any]
    active_hours: dict[str, Any] | None
    state: str
    pause_reason: str | None
    consecutive_failures: int
    next_fire_at: str | None
    last_fired_at: str | None
    created_at: str
    updated_at: str
    skips: list[Skip]
    catchup: dict[str, Any]
    check_script: str | None
    last_check: CheckRun | None


class NewRoutineBody(BaseModel):
    """What `ea routine add` sends: one of `at`, `every`, `cron`, `silence` or `on`, and what to do."""

    at: str | None = None
    every: str | None = None
    cron: str | None = None
    tz: str | None = None
    hours: str | None = None
    on: str | None = None
    silence: str | None = None
    silence_for: str | None = None
    check_at: str | None = None
    filter: list[str] = []
    prompt: str | None = None
    playbook: str | None = None
    remind: str | None = None
    command: str | None = None
    timeout: float | None = None
    max_turns: int | None = None
    max_seconds: float | None = None
    name: str | None = None
    output: str | None = None
    catchup: str | None = None
    stale_after: str | None = None
    check: str | None = None


class RoutineRunOut(BaseModel):
    """One run of a routine: how it ended and whether its result was delivered."""

    id: str
    started_at: str
    ended_at: str | None
    outcome: str
    delivery: str | None
    delivery_error: str | None


class RoutineDetail(RoutineOut):
    """A routine with its runs, oldest first."""

    runs: list[RoutineRunOut]


def run_out(run: Run) -> RoutineRunOut:
    """A run as `ea routine show` carries it."""
    return RoutineRunOut(
        id=run.id,
        started_at=run.started_at,
        ended_at=run.ended_at,
        outcome=run.outcome,
        delivery=run.delivery,
        delivery_error=run.delivery_error,
    )


def _job(body: NewRoutineBody) -> Job:
    given = [x for x in (body.prompt or body.playbook, body.remind, body.command) if x]
    if len(given) != 1:
        raise refuse(
            422,
            "pass one of `--prompt <what to do>` (or `--playbook <path>`), "
            "`--remind <title>` or `--command <script>`",
        )
    caps = {"max-turns": body.max_turns, "max-seconds": body.max_seconds}
    for flag, value in caps.items():
        if value is not None and value <= 0:
            raise refuse(422, f"--{flag} must be above zero")
    if any(v is not None for v in caps.values()) and not (body.prompt or body.playbook):
        raise refuse(
            422,
            "`--max-turns` and `--max-seconds` cap a worker's run: "
            "use them with `--prompt` or `--playbook`",
        )
    if body.command is not None:
        if body.timeout is None:
            return CommandJob(script=body.command)
        if body.timeout <= 0:
            raise refuse(422, "--timeout must be above zero")
        return CommandJob(script=body.command, timeout=body.timeout)
    if body.remind is not None:
        return RemindJob(title=body.remind)
    return RunJob(
        prompt=body.prompt,
        playbook=body.playbook,
        max_turns=body.max_turns,
        max_seconds=body.max_seconds,
    )


def _silence(body: NewRoutineBody) -> SilenceTrigger:
    if body.silence_for is None:
        raise refuse(422, "a silence needs a window: pass `--for 5d`")
    assert body.silence is not None  # given
    window = parse_interval(body.silence_for, "--for")
    return SilenceTrigger(
        silence=body.silence,
        filter=parse_filter(body.filter),
        window=window,
        check_at=parse_check_at(body.check_at)
        if body.check_at is not None
        else [DEFAULT_CHECK_AT],
        tz=body.tz,
    )


def _trigger(body: NewRoutineBody) -> Trigger:
    """The trigger the body names; refuse none or several."""
    given = [k for k in TRIGGERS if getattr(body, k) is not None]
    if len(given) != 1:
        raise refuse(
            422,
            "give one of `--at`, `--every`, `--cron`, `--silence <signal>` "
            "or `--on <signal>`",
        )
    if body.tz is not None and given not in (["cron"], ["silence"]):
        raise refuse(
            422,
            "`--tz` goes with `--cron` or `--silence`: "
            "the system timezone is used otherwise",
        )
    if body.filter and given not in (["on"], ["silence"]):
        raise refuse(
            422, "`--filter` goes with `--on <signal>` or `--silence <signal>`"
        )
    if (body.silence_for or body.check_at) and given != ["silence"]:
        raise refuse(422, "`--for` and `--check-at` go with `--silence <signal>`")
    if body.silence is not None:
        return _silence(body)
    if body.on is not None:
        return OnSignal(on=body.on, filter=parse_filter(body.filter))
    if body.at is not None:
        when = parse_time(body.at, "--at")
        assert when is not None  # given
        return AtTrigger(at=when)
    if body.every is not None:
        return EveryTrigger(every=parse_interval(body.every))
    assert body.cron is not None  # given
    return CronTrigger(expr=body.cron, tz=body.tz)


def _catchup(body: NewRoutineBody) -> CatchUp:
    """The catch-up policy `--catchup` and `--stale-after` ask for, or refuse."""
    try:
        policy = CatchUpPolicy(body.catchup or CatchUpPolicy.ONCE)
    except ValueError:
        raise refuse(
            422, "--catchup is `once` or `skip`: pass one of the two"
        ) from None
    return CatchUp(
        policy=policy,
        stale_after=parse_interval(body.stale_after) if body.stale_after else None,
    )


def routine_out(routine: Routine) -> RoutineOut:
    """A routine as the API carries it."""
    return RoutineOut(
        id=routine.id,
        name=routine.name,
        owner=routine.owner,
        thread_id=routine.thread_id,
        trigger=routine.trigger.model_dump(mode="json"),
        job=routine.job.model_dump(mode="json"),
        output=routine.output.model_dump(mode="json"),
        active_hours=routine.active_hours.model_dump(mode="json")
        if routine.active_hours
        else None,
        state=routine.state,
        pause_reason=routine.pause_reason,
        consecutive_failures=routine.consecutive_failures,
        next_fire_at=routine.next_fire_at,
        last_fired_at=routine.last_fired_at,
        created_at=routine.created_at,
        updated_at=routine.updated_at,
        skips=list(routine.skips),
        catchup=routine.catchup.model_dump(mode="json"),
        check_script=routine.check_script,
        last_check=routine.last_check,
    )


def routine_router(  # noqa: C901 - one nested route per verb
    routines: Routines,
    loop: RoutineLoop,
    ledger: Ledger,
    current_session: Callable[..., AgentSession],
) -> APIRouter:
    """Routes for agents to manage routines, under `/agent/routines`."""
    router = APIRouter(prefix="/agent/routines")
    acting = Annotated[AgentSession, Depends(current_session)]

    @router.post("", response_model=RoutineOut, status_code=201)
    async def add(body: NewRoutineBody, session: acting) -> RoutineOut:
        trigger = _trigger(body)
        if body.remind is not None and body.output is not None:
            raise refuse(
                422,
                "a reminder lands on Home as a task with a push, never in a thread: "
                "drop `--output`",
            )
        if body.remind is not None:
            output: Output = NoOutput()
        elif body.output is not None:
            output = parse_output(body.output)
        elif session.thread_id is not None:
            output = ThreadOutput(thread_id=session.thread_id)  # where it was set up
        else:
            output = NoOutput()
        job = _job(body)
        routine = routines.create(
            NewRoutine(
                owner=session.agent,
                trigger=trigger,
                job=job,
                thread_id=session.thread_id,
                name=body.name,
                active_hours=parse_hours(body.hours, body.tz) if body.hours else None,
                output=output,
                catchup=_catchup(body),
                check_script=body.check,
            )
        )
        loop.wake()
        return routine_out(routine)

    @router.get(
        "", response_model=list[RoutineOut], dependencies=[Depends(current_session)]
    )
    async def list_routines(owner: str | None = None) -> list[RoutineOut]:
        return [routine_out(r) for r in routines.list_all(owner)]

    @router.get(
        "/{ref}", response_model=RoutineDetail, dependencies=[Depends(current_session)]
    )
    async def show(ref: str) -> RoutineDetail:
        routine = routines.resolve(ref)
        runs = [run_out(r) for r in ledger.routine_runs(routine.id)]
        return RoutineDetail(**routine_out(routine).model_dump(), runs=runs)

    def controlled(ref: str, session: AgentSession, verb: str) -> Routine:
        routine = routines.resolve(ref)
        if session.agent not in (routine.owner, ASSISTANT):
            raise refuse(
                403,
                f"{routine.name} is {routine.owner}'s: "
                f"ask them, or ask the {ASSISTANT} to run "
                f"`ea routine {verb} {routine.id}`",
            )
        return routine

    @router.post("/{ref}/pause", response_model=RoutineOut)
    async def pause(ref: str, session: acting) -> RoutineOut:
        routine = routines.pause(controlled(ref, session, "pause"), by=session.agent)
        loop.wake()
        return routine_out(routine)

    @router.post("/{ref}/resume", response_model=RoutineOut)
    async def resume(ref: str, session: acting) -> RoutineOut:
        routine = routines.resume(controlled(ref, session, "resume"))
        ledger.dismiss_routine_cards(routine.id)  # what they said no longer holds
        loop.wake()
        return routine_out(routine)

    @router.post("/{ref}/run", response_model=RoutineOut)
    async def run(ref: str, session: acting) -> RoutineOut:
        routine = controlled(ref, session, "run")
        if routine.state == PAUSED:
            raise refuse(
                409,
                f"{routine.name} is paused ({routine.pause_reason}): "
                f"`ea routine resume {routine.id}` first",
            )
        if not loop.run_now(routine):
            raise refuse(
                409,
                f"{routine.name} is still running: skipped, "
                f"`ea routine show {routine.id}` lists it",
            )
        return routine_out(routines.require(routine.id))

    @router.delete("/{ref}", response_model=RoutineOut)
    async def remove(ref: str, session: acting) -> RoutineOut:
        routine = controlled(ref, session, "rm")
        routines.remove(routine)
        loop.wake()
        return routine_out(routine)

    return router
