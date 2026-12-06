"""Worker sessions: the daemon starts one for every startable task, capped and recorded.

`dispatch` claims each startable task (one atomic update, so a task is sent once) and
runs its assignee's worker session through the launcher, never touching a chat session.
Every run is capped (15 minutes and 100 turns unless the task says otherwise) and
leaves one `runs` row. A session must finish its task (`ea task done`) or stop it
(`ea task block`); a run that crashes, hits a cap, exits in error or ends with the
task still open stops the task and goes to the Assistant as a notice, urgent when the
task is due within a day, and to the task's thread as an event. A run still unfinished
after the redelivery timeout (always longer than the cap) is written off as lost and
its task is sent again.
"""

import asyncio
import contextlib
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from ea.launcher import (
    Caps,
    Launcher,
    RateLimit,
    Result,
    SessionStarted,
    StartRequest,
)
from ea.ledger import (
    ASSISTANT,
    BLOCKED,
    CANCELLED,
    DONE,
    OPEN,
    PRINCIPAL,
    Ledger,
    RunEnd,
    Task,
    effective_max_seconds,
    effective_max_turns,
)
from ea.limits import REJECTED, UsageLimits
from ea.push import PushService
from ea.recaller import Recaller
from ea.routine_failures import RoutineFailures
from ea.routine_output import Delivery
from ea.store import GIST_MAX, Item, make_gist
from ea.tokens import AgentSession, TokenRegistry

# Time a launcher gets to wind a session down after its own cap, before we give up on it.
CAP_GRACE_SECONDS = 5.0
DISPATCH_EVERY_SECONDS = 1.0

Append = Callable[[str, str, str, dict[str, Any], str], Item]

FAILURES = {
    "crashed": "crashed",
    "error": "ended in error",
    "cap_turns": "hit its turn cap",
    "cap_time": "hit its time cap",
    "unfinished": "ended without finishing or blocking the task",
}


SAVE_BEFORE_CLOSE = (
    "Before you end, save anything you learned that is not in your Store: `ea find` "
    "to check, then `ea add` and `ea write` what is missing."
)


SAVE_AT_END = (
    "Your task is settled. Before this session closes: run `ea find` for what you "
    "learned that is not yet in your Store, and `ea add` / `ea write` whatever is "
    "missing. If everything is saved, say so in one line."
)
SAVE_TURN_SECONDS = 120.0  # the last turn is a short one, not a second run


def worker_prompt(task: Task, recall: str = "") -> str:
    """What a worker session is told: the task, what its Store recalls, how to end it."""
    quiet = (
        " A routine's result is posted for the principal to read. If there is nothing "
        "to report, add `--quiet` to `ea task done` and nothing is posted."
        if task.routine_id
        else ""
    )
    recalled = f"{recall}\n\n" if recall else ""
    return (
        f"You have a task on the ledger: {task.name}\n\n{task.brief}\n\n{recalled}"
        f'When it is finished, run `ea task done {task.id} --gist "<the result, at '
        f'most {GIST_MAX} characters>"`.{quiet} If you cannot finish it, run '
        f'`ea task block {task.id} --reason "<why>"`. {SAVE_BEFORE_CLOSE} '
        "End only after one of the two."
    )


class WorkerManager:
    """Starts and records worker sessions for the ledger's startable tasks."""

    def __init__(  # noqa: PLR0913, PLR0917 - wiring: the manager's collaborators
        self,
        ledger: Ledger,
        launcher: Launcher,
        tokens: TokenRegistry,
        agents_root: Path,
        append: Append,
        limits: UsageLimits | None = None,
        push: PushService | None = None,
        delivery: Delivery | None = None,
        failures: RoutineFailures | None = None,
        recaller: Recaller | None = None,
    ) -> None:
        """Wire the manager; `append(thread, type, gist, body, author)` saves an item.

        With a `recaller`, a task's brief is sent with what the assignee's Store recalls.
        """
        self._ledger = ledger
        self._launcher = launcher
        self._tokens = tokens
        self._agents_root = agents_root
        self._append = append
        self._limits = limits
        self._push = push
        self._delivery = delivery
        self._failures = failures
        self._recaller = recaller
        self._lock = asyncio.Lock()
        self._ending: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    def kick(self) -> None:
        """Dispatch soon, in the running event loop."""
        self._spawn(self.dispatch())

    def _spawn(self, coro: Any) -> None:  # noqa: ANN401 -- any coroutine
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run_forever(self, every: float = DISPATCH_EVERY_SECONDS) -> None:
        """Dispatch on a timer, so a lost run, or a usage limit that resets, is picked up."""
        while True:
            await self.dispatch()
            await asyncio.sleep(every)

    async def dispatch(self) -> None:
        """Write off lost runs, then start a worker session for every startable task."""
        async with self._lock:
            for stale in self._ledger.stale_runs():
                self._lose(stale.id, stale.task_id)
            if self._limits is not None and self._limits.waiting_until() is not None:
                return  # held until the usage limit resets
            for task in self._ledger.startable():
                lost = any(r.outcome == "lost" for r in self._ledger.list_runs(task.id))
                run = self._ledger.begin_run(task, "redelivery" if lost else "task")
                if run is not None:
                    self._spawn(self._work(task, run.id))

    def _lose(self, run_id: str, task_id: str | None) -> None:
        if not self._ledger.end_run(
            run_id, RunEnd("lost", error_gist="the run never reported back")
        ):
            return
        if task_id is None:
            return
        task = self._ledger.require(task_id)
        if task.routine_id is not None:
            # A routine's run is never sent again: the next fire starts a fresh one.
            self._ledger.fail(task_id, "the run never reported back")
            if self._failures is not None:
                self._failures.failed(
                    task.routine_id, "the run never reported back", run_id
                )
        else:
            self._ledger.reopen_after_lost_run(task_id)

    def end_session(self, token: str) -> None:
        """Ask for the worker session holding `token` to be ended: it is finished."""
        self._ending.add(token)

    async def drain(self) -> None:
        """Wait for every running worker session and dispatch to finish."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _recalled(self, session: AgentSession, task: Task) -> str:
        """What the assignee's Store recalls for the task's name and brief, or nothing."""
        if self._recaller is None:
            return ""
        try:
            injection = await asyncio.to_thread(
                self._recaller.recall, session, f"{task.name}\n{task.brief}"
            )
        except (
            sqlite3.Error,
            OSError,
        ):  # a Store that cannot be read costs the run nothing
            return ""
        return injection.text

    async def _work(self, task: Task, run_id: str) -> None:  # noqa: C901 -- one run's whole lifecycle
        caps = Caps(
            max_turns=effective_max_turns(task),
            max_seconds=effective_max_seconds(task),
        )
        session = self._tokens.issue(task.assignee, task.thread_id, task.id)
        request = StartRequest(
            agent=task.assignee,
            home=self._agents_root / task.assignee,
            prompt=worker_prompt(task, await self._recalled(session, task)),
            caps=caps,
            model=task.model,
            env=self._tokens.env(session),
        )
        result: Result | None = None
        failure: str | None = None
        limited = False
        session_id: str | None = None
        ended = False
        try:
            async with asyncio.timeout((caps.max_seconds or 0) + CAP_GRACE_SECONDS):
                async for event in self._launcher.start(request):
                    if isinstance(event, RateLimit):
                        if self._limits is not None:
                            self._limits.record(event)
                        limited = limited or event.status == REJECTED
                    elif isinstance(event, SessionStarted):
                        session_id = event.session_id
                    elif isinstance(event, Result):
                        result = event
                    if session.token in self._ending and session_id:
                        self._ending.discard(session.token)
                        await self._launcher.stop(session_id)
                        ended = True
            if self._should_save(task.assignee, result, ended=ended, limited=limited):
                await self._save_turn(request, result, session_id)
        except TimeoutError:
            failure = "cap_time"
        except Exception as error:
            failure = "crashed"
            self._finish(
                task, run_id, failure, result, f"{type(error).__name__}: {error}"
            )
            return
        finally:
            self._tokens.revoke(session.token)
            self._ending.discard(session.token)
        if limited and (result is None or result.is_error) and not ended:
            failure = "limited"
        # A session ended on purpose (it opened a thread) left its task settled.
        outcome = failure or (
            self._settled(task.id) if ended else self._outcome(task, result)
        )
        self._finish(task, run_id, outcome, result, None)
        self.kick()

    def _should_save(
        self, agent: str, result: Result | None, *, ended: bool, limited: bool
    ) -> bool:
        """A clean finish of an agent that has a Store gets the save-at-end turn."""
        clean = result is not None and not (result.is_error or result.cap)
        has_store = self._recaller is not None and self._recaller.has_store(agent)
        return clean and not (ended or limited) and has_store

    async def _save_turn(
        self, request: StartRequest, result: Result | None, started_id: str | None
    ) -> None:
        """One last turn of the finished session: save what it learned to its Store.

        Costs the run nothing if it fails; its events are not the run's result.
        """
        session_id = (result.session_id if result else "") or started_id
        if not session_id:
            return
        last = replace(
            request,
            prompt=SAVE_AT_END,
            resume_id=session_id,
            caps=Caps(max_seconds=SAVE_TURN_SECONDS),
        )
        with contextlib.suppress(Exception):
            async with asyncio.timeout(SAVE_TURN_SECONDS + CAP_GRACE_SECONDS):
                async for _event in self._launcher.start(last):
                    pass

    def _outcome(self, task: Task, result: Result | None) -> str:
        if result is None:
            return "crashed"
        if result.cap == "turns" or result.turns > effective_max_turns(task):
            return "cap_turns"
        if result.cap == "time":
            return "cap_time"
        if result.is_error:
            return "error"
        return self._settled(task.id)

    def _settled(self, task_id: str) -> str:
        """How a clean exit left the task: done, cancelled, blocked or unfinished."""
        now = self._ledger.require(task_id)
        waiting = now.status == OPEN and self._ledger.open_blockers(now.id)
        if now.status in (DONE, CANCELLED):
            return now.status
        return "blocked" if now.status == BLOCKED or waiting else "unfinished"

    def _finish(
        self,
        task: Task,
        run_id: str,
        outcome: str,
        result: Result | None,
        error: str | None,
    ) -> None:
        reason = FAILURES.get(outcome)
        detail = error or (f"the run {reason}" if reason else None)
        fenced = self._ledger.end_run(
            run_id,
            RunEnd(
                outcome,
                turns=result.turns if result else 0,
                input_tokens=result.usage.input_tokens if result else 0,
                output_tokens=result.usage.output_tokens if result else 0,
                cost_usd=result.cost_usd if result else None,
                error_gist=make_gist(detail) if detail else None,
                session_id=result.session_id or None if result else None,
                transcript=result.transcript if result else None,
                model=result.model if result else None,
            ),
        )
        if not fenced:
            return  # the run was already ended (written off as lost): it is fenced
        if outcome == "limited":
            # Not a failure: the task is sent again once the limit resets.
            self._ledger.reopen_after_lost_run(task.id)
        elif reason is not None:
            self._ledger.fail(task.id, f"the run {reason}")
            counted = task.routine_id is not None and self._failures is not None
            if task.routine_id is not None and self._failures is not None:
                self._failures.failed(task.routine_id, detail or reason, run_id)
            if not (counted and task.thread_id is None):
                # A routine's failure with no thread reaches Home as its routine's card.
                self._tell(
                    task,
                    run_id,
                    f"{task.assignee}'s run on {task.name} {reason}",
                    outcome,
                )
        elif outcome == DONE:
            if task.routine_id is not None and self._failures is not None:
                self._failures.succeeded(task.routine_id)
            if self._delivery is not None:
                self._delivery.deliver(task, run_id)
        elif outcome == "blocked":
            now = self._ledger.require(task.id)
            why = now.block_reason or "no reason given"
            to = task.requester if task.requester != PRINCIPAL else ASSISTANT
            self._tell(task, run_id, f"{task.name} is blocked: {why}", outcome, to)

    def _tell(
        self, task: Task, run_id: str, gist: str, outcome: str, to: str = ASSISTANT
    ) -> None:
        urgent = self._ledger.is_urgent(task)
        gist = make_gist(gist)
        self._ledger.add_notice(
            to,
            gist,
            urgent=urgent,
            thread_id=task.thread_id,
            task_id=task.id,
            run_id=run_id,
        )
        if task.thread_id is None and outcome != "blocked" and self._push:
            # No thread item to push for: a failure still reaches the principal.
            self._push.heads_up("A run failed", gist, urgent=True, url="#/home")
        if task.thread_id is not None:
            kind = "cap_hit" if outcome.startswith("cap_") else "run_failed"
            if outcome == "blocked":
                kind = "task_blocked"
            self._append(
                task.thread_id,
                "event",
                gist,
                {"kind": kind, "task": task.id, "run": run_id, "urgent": urgent},
                "daemon",
            )
