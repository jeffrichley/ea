"""Approval requests, choices and secret requests: an agent asks, the principal answers.

An ask is a task on the ledger assigned to the principal (kind `approval`, `choice` or
`secret`)
and, when the filing session has a thread, an item in it whose body holds the ask and
its state: `open`, then `answered` or `withdrawn`, or `overdue` once past its needed-by
(still answerable, and the agent gets a notice). An answer is final. Answering closes the
task; an approval or a pick then starts a new worker session for the requester that
carries the exact approved payload (or the pick); a decline only tells the requester;
"something else" goes to the thread's holder as a message from the principal. A secret
request is answered by supplying the value, which goes straight to the vault granted to
the requester (the item records only `how`, never the value), or by declining; either
way a new worker session carries on, told which.

A session with no thread files its ask into `held_asks` instead: Home shows it like a
thread's ask and the principal answers it by its task id.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from ea.api_common import refuse
from ea.credentials import Credentials
from ea.google import parse_token_name
from ea.ledger import (
    ASK_KINDS,
    CLOSED,
    PRINCIPAL,
    Ledger,
    NewTask,
    Task,
)
from ea.push import PushService
from ea.sessions import SessionManager
from ea.store import ASK_TYPES, HELD_THREAD, Item, Store, make_gist
from ea.tokens import AgentSession
from ea.vault import VaultError
from ea.workers import WorkerManager

DEFAULT_DUE = timedelta(days=3)
MIN_OPTIONS = 2
MAX_OPTIONS = 6
OPEN_STATES = ("open", "overdue")


@dataclass(frozen=True)
class ApprovalAsk:
    """What `ea ask approval` sends: one exact action and why."""

    summary: str
    kind: str
    target: str
    payload: str | None
    acts_as: str
    why: str
    needed_by: datetime | None


@dataclass(frozen=True)
class ChoiceAsk:
    """What `ea ask choice` sends: a question and its options, one recommended."""

    question: str
    options: list[tuple[str, str | None]]
    recommended: int
    allow_something_else: bool


@dataclass(frozen=True)
class SecretAsk:
    """What `ea ask secret` sends: a vault name, why, and what it unlocks."""

    name: str
    why: str
    unlocks: str
    help_url: str | None
    act: bool


@dataclass(frozen=True)
class Answer:
    """What the principal sent to answer one ask."""

    decision: str | None = None
    edited_payload: str | None = None
    option_id: str | None = None
    something_else: str | None = None
    via: str = "pwa"
    value: str | None = field(default=None, repr=False)  # a secret's value, never shown
    link: str | None = None  # a secret already in the vault, given to the asker
    also_grant: tuple[str, ...] = ()  # agents besides the asker that get the secret


@dataclass(frozen=True)
class Filed:
    """A filed ask: its task, and its item when the session had a thread."""

    task: Task
    item: Item | None


class AskService:
    """Files, withdraws and answers asks, and marks the overdue ones."""

    def __init__(  # noqa: PLR0913, PLR0917 -- the service is wired over these parts
        self,
        store: Store,
        ledger: Ledger,
        sessions: SessionManager,
        workers: WorkerManager,
        push: PushService | None = None,
        credentials: Credentials | None = None,
    ) -> None:
        """Wire the service over the store, the ledger and the session managers."""
        self._store = store
        self._ledger = ledger
        self._sessions = sessions
        self._workers = workers
        self._push = push
        self._credentials = credentials

    # --- filing ---------------------------------------------------------------

    def file_approval(self, session: AgentSession, ask: ApprovalAsk) -> Filed:
        """File an approval request: a principal task, and an item in the thread."""
        body = {
            "action": {
                "kind": ask.kind,
                "summary": ask.summary,
                "target": ask.target,
                "acts_as": ask.acts_as,
                "payload": ask.payload,
                "payload_editable": ask.payload is not None,
            },
            "why": ask.why,
            "needed_by": ask.needed_by.isoformat() if ask.needed_by else None,
        }
        brief = f"{ask.summary}\n\nWhy: {ask.why}"
        return self._file(
            session,
            "approval",
            "approval_request",
            ask.summary,
            brief,
            ask.needed_by,
            body,
        )

    def file_choice(self, session: AgentSession, ask: ChoiceAsk) -> Filed:
        """File a choice: a principal task, and an item in the thread."""
        if not MIN_OPTIONS <= len(ask.options) <= MAX_OPTIONS:
            raise refuse(
                422,
                f"a choice has {MIN_OPTIONS} to {MAX_OPTIONS} options: "
                "pass `--option <label>` that many times",
            )
        if not 1 <= ask.recommended <= len(ask.options):
            raise refuse(
                422,
                f"--recommend names one option, 1 to {len(ask.options)}: "
                "`ea ask choice <question> --option <a> --option <b> --recommend 1`",
            )
        options = [
            {"id": str(n), "label": label, "detail": detail}
            for n, (label, detail) in enumerate(ask.options, start=1)
        ]
        body = {
            "question": ask.question,
            "options": options,
            "recommended_option_id": str(ask.recommended),
            "allow_something_else": ask.allow_something_else,
        }
        return self._file(
            session, "choice", "choice", ask.question, ask.question, None, body
        )

    def file_secret(self, session: AgentSession, ask: SecretAsk) -> Filed:
        """File a secret request: a principal task, and an item in the thread."""
        credentials = self._require_credentials()
        if ask.help_url is not None and not ask.help_url.startswith(
            ("http://", "https://")
        ):
            raise refuse(422, "--help-url is a web link: start it with https://")
        try:
            granted = credentials.grants()
        except VaultError as error:
            raise refuse(503, str(error)) from error
        if session.agent in granted.get(ask.name, []):
            raise refuse(
                409,
                f"{ask.name} is already granted to you: "
                f"`ea secret list` shows it, use the verb that needs it",
            )
        for open_ask in self._open_secret_asks():
            body = open_ask.body
            task = self._ledger.require(body["task_id"])
            if body["name"] == ask.name and task.requester == session.agent:
                raise refuse(
                    409,
                    f"you already asked for {ask.name} and it waits on the "
                    f"principal: end your turn, or `ea ask withdraw {task.name}`",
                )
        body = {
            "name": ask.name,
            "why": ask.why,
            "unlocks": ask.unlocks,
            "help_url": ask.help_url,
            "act": ask.act,
            "method": self._method(ask.name),
            "needed_by": None,
        }
        return self._file(
            session,
            "secret",
            "secret_request",
            f"Secret: {ask.name}",
            f"{ask.why}\n\nIt unlocks: {ask.unlocks}",
            None,
            body,
        )

    @staticmethod
    def _method(name: str) -> dict[str, str]:
        """How the principal supplies it: connect Google for a token's name, else paste."""
        token = parse_token_name(name)
        if token is None:
            return {"kind": "paste"}
        account, access = token
        return {
            "kind": "connect",
            "provider": "Google",
            "account": account,
            "access": access,
        }

    def _open_secret_asks(self) -> list[Item]:
        held = self._store.waiting_held_asks()
        return [
            i
            for i in [*self._store.waiting_asks(), *held]
            if i.type == "secret_request"
        ]

    def _require_credentials(self) -> Credentials:
        if self._credentials is None:
            raise refuse(503, "this daemon has no vault: run `ea status`")
        return self._credentials

    def _file(  # noqa: PLR0913, PLR0917 -- an ask is these parts
        self,
        session: AgentSession,
        kind: str,
        item_type: str,
        name: str,
        brief: str,
        needed_by: datetime | None,
        body: dict[str, Any],
    ) -> Filed:
        due = needed_by or self._store.now() + DEFAULT_DUE
        task = self._ledger.create(
            NewTask(
                name=name,
                assignee=PRINCIPAL,
                requester=session.agent,
                kind=kind,
                brief=brief,
                thread_id=session.thread_id,
                due=due,
                parent_id=session.task_id,
            )
        )
        full = {**body, "task_id": task.id, "state": "open", "answer": None}
        if session.thread_id is None:
            self._store.add_held_ask(
                task.id, item_type, make_gist(name), full, session.agent
            )
            if self._push is not None:
                self._push.heads_up(
                    "Needs you",
                    make_gist(name),
                    urgent=self._ledger.is_urgent(task),
                    url="#/home",
                )
            return Filed(task, None)  # held for Home's Needs-you, answered there
        item = self._sessions.append(
            session.thread_id,
            item_type,
            make_gist(name),
            full,
            session.agent,
        )
        return Filed(task, item)

    # --- withdrawing ----------------------------------------------------------

    def withdraw(self, session: AgentSession, ref: str) -> Task:
        """Withdraw an open ask; only the agent that filed it may."""
        task = self._ledger.resolve(ref)
        if task.kind not in ASK_KINDS:
            raise refuse(
                422,
                f"{task.name} is not an ask: `ea task cancel` ends it",
            )
        if task.requester != session.agent:
            raise refuse(
                403,
                f"{task.requester} filed {task.name}, not {session.agent}: "
                "only the requester withdraws it",
            )
        if task.status in CLOSED:
            raise refuse(403, f"{task.name} is already {task.status} and stays so")
        cancelled = self._ledger.cancel(task)
        item = self._store.find_ask(task.id)
        if item is not None:
            self._sessions.revise_ask(item, {**item.body, "state": "withdrawn"})
        held = self._store.get_held_ask(task.id)
        if held is not None:
            self._store.revise_held_ask(held, {**held.body, "state": "withdrawn"})
        return cancelled

    # --- answering ------------------------------------------------------------

    def answer(self, thread_id: str, item_id: str, answer: Answer) -> Item:
        """Record the principal's answer to an ask item, once, and carry it out."""
        item = self._store.get_item(thread_id, item_id)
        if item is None:
            raise refuse(
                404, "no such item in this thread: `ea thread read` lists them"
            )
        if item.type not in ASK_TYPES:
            raise refuse(422, f"a {item.type} takes no answer")
        if item.body.get("state") not in OPEN_STATES:
            raise refuse(
                409, f"this {item.body.get('state')} item is final: it takes no answer"
            )
        return self._record(item, answer, self._sessions.revise_ask)

    def answer_held(self, task_id: str, answer: Answer) -> Item:
        """Record the principal's answer to an ask held for Home, once."""
        item = self._store.get_held_ask(task_id)
        if item is None:
            raise refuse(404, "no ask is held for that task: `ea task show` names it")
        if item.body.get("state") not in OPEN_STATES:
            raise refuse(
                409, f"this {item.body.get('state')} ask is final: it takes no answer"
            )
        return self._record(item, answer, self._store.revise_held_ask)

    def _record(
        self, item: Item, answer: Answer, revise: Callable[[Item, dict[str, Any]], Item]
    ) -> Item:
        task = self._ledger.require(item.body["task_id"])
        recorded, result, follow_up = self._decide(item, task, answer)
        if item.type == "secret_request":
            self._give_secret(item, task, answer)
        saved = revise(
            item,
            {
                **item.body,
                "state": "answered",
                "answer": {
                    "by": PRINCIPAL,
                    "at": self._store.now().isoformat(),
                    "via": answer.via,
                    **recorded,
                },
            },
        )
        self._ledger.done(task, make_gist(result), [])
        self._carry_on(item, task, answer, follow_up)
        return saved

    def _decide(
        self, item: Item, task: Task, answer: Answer
    ) -> tuple[dict[str, Any], str, str | None]:
        """Check the answer fits the item: what to record, the task's result, the brief."""
        if item.type == "approval_request":
            return self._decide_approval(item, task, answer)
        if item.type == "secret_request":
            if answer.decision == "connected":
                return self._decide_connected(item, task, answer)
            return self._decide_secret(item, answer)
        return self._decide_choice(item, answer)

    def _decide_secret(
        self, item: Item, answer: Answer
    ) -> tuple[dict[str, Any], str, str | None]:
        name = item.body["name"]
        supplied = answer.value is not None
        linked = answer.link is not None
        declined = answer.decision == "declined"
        if supplied and item.body["method"]["kind"] == "connect":
            raise refuse(
                422, "connect Google for this request: it takes no pasted value"
            )
        if (
            answer.option_id
            or answer.something_else
            or answer.edited_payload
            or (supplied + linked + declined != 1)
            or (declined and answer.also_grant)
            or answer.decision == "approved"
            or (supplied and not answer.value)
        ):
            raise refuse(
                422,
                "answer a secret request with the value, a link to a secret in the "
                "vault, or with decision declined",
            )
        if declined:
            brief = (
                f"The principal declined to give you {name}. You still can't use "
                f"it. Carry on without it, or say what you can't do."
            )
            return {"how": "declined"}, f"Declined: {name}", brief
        unlocks = item.body["unlocks"]
        if answer.link is not None:
            self._require_stored(answer.link)
            brief = (
                f"Secret ready: you asked for {name}; the principal granted you "
                f"{answer.link}, already in the vault, instead. Use it through the "
                f"`ea` verb that needs it, by that name; you never see its value. "
                f"Carry on with the work it unlocks: {unlocks}."
            )
            return (
                {"how": "linked", "linked": answer.link},
                f"Linked: {answer.link} for {name}",
                brief,
            )
        brief = (
            f"Secret ready: {name} is now in the vault and granted to you. Use "
            f"it through the `ea` verb that needs it; you never see its value. "
            f"Carry on with the work it unlocks: {unlocks}."
        )
        return {"how": "supplied"}, f"Supplied: {name}", brief

    def _decide_connected(
        self, item: Item, task: Task, answer: Answer
    ) -> tuple[dict[str, Any], str, str | None]:
        """The principal connected Google: the token is in the vault, granted to the asker."""
        name = item.body["name"]
        if item.body["method"]["kind"] != "connect" or (
            answer.value is not None
            or answer.link is not None
            or answer.option_id
            or answer.something_else
        ):
            raise refuse(422, "this secret request is answered with the value")
        try:
            granted = self._require_credentials().grants().get(name)
        except VaultError as error:
            raise refuse(503, str(error)) from error
        if granted is None or task.requester not in granted:
            raise refuse(
                409,
                f"{name} is not in the vault for {task.requester} yet: "
                f"connect Google first, then answer",
            )
        brief = (
            f"Google is connected: {name} is now in the vault and granted to you. "
            f"Use it through the `ea` verb that needs it; you never see the token. "
            f"Carry on with the work it unlocks: {item.body['unlocks']}."
        )
        return {"how": "connected"}, f"Connected: {name}", brief

    def _require_stored(self, name: str) -> None:
        try:
            stored = self._require_credentials().names()
        except VaultError as error:
            raise refuse(503, str(error)) from error
        if name not in stored:
            raise refuse(422, f"no secret {name} in the vault: pick one it holds")

    def _give_secret(self, item: Item, task: Task, answer: Answer) -> None:
        """Store the supplied value or link the chosen secret, and grant the agents."""
        agents = [task.requester, *answer.also_grant]
        credentials = self._require_credentials()
        try:
            if answer.value is not None:
                credentials.set_secret(item.body["name"], answer.value, agents)
            elif answer.link is not None:
                for agent in agents:
                    credentials.grant(answer.link, agent)
        except VaultError as error:
            raise refuse(503, str(error)) from error

    @staticmethod
    def _decide_approval(
        item: Item, task: Task, answer: Answer
    ) -> tuple[dict[str, Any], str, str | None]:
        if answer.decision not in ("approved", "declined") or (
            answer.option_id or answer.something_else
        ):
            raise refuse(
                422, "answer an approval with a decision: approved or declined"
            )
        action = item.body["action"]
        if answer.decision == "declined":
            return {"decision": "declined"}, f"Declined: {task.name}", None
        edited = answer.edited_payload
        if edited is not None and not action["payload_editable"]:
            raise refuse(422, "this approval has no payload to edit")
        if edited is not None and edited == action["payload"]:
            edited = None
        payload = edited if edited is not None else action["payload"]
        recorded: dict[str, Any] = {
            "decision": "approved",
            "edited_payload": edited,
            "standing_rule_scope": None,
        }
        result = "Approved with edits" if edited is not None else "Approved"
        brief = (
            "The principal approved this action. Do exactly this, nothing more.\n\n"
            f"Action: {action['summary']}\nKind: {action['kind']}\n"
            f"Target: {action['target']}\nActs as: "
            f"{'the principal' if action['acts_as'] == 'you' else task.requester}\n"
            f"Why you asked: {item.body['why']}\n"
        )
        if payload is not None:
            label = "edited by the principal" if edited is not None else "as approved"
            brief += f"\nPayload ({label}), exactly:\n{payload}\n"
        return recorded, f"{result}: {task.name}", brief

    @staticmethod
    def _decide_choice(
        item: Item, answer: Answer
    ) -> tuple[dict[str, Any], str, str | None]:
        if answer.decision or (answer.option_id is None) == (
            answer.something_else is None
        ):
            raise refuse(
                422, "answer a choice with one option_id, or with something_else"
            )
        if answer.something_else is not None:
            if not item.body["allow_something_else"]:
                raise refuse(422, "this choice has no something-else answer")
            return (
                {"something_else": answer.something_else},
                f"Something else: {answer.something_else}",
                None,
            )
        picked = next(
            (o for o in item.body["options"] if o["id"] == answer.option_id), None
        )
        if picked is None:
            raise refuse(422, f"no option {answer.option_id}: pick one of the options")
        detail = f" ({picked['detail']})" if picked["detail"] else ""
        brief = (
            f"The principal answered your question: {item.body['question']}\n"
            f"They chose: {picked['label']}{detail}\nCarry on with that."
        )
        return {"option_id": picked["id"]}, f"Chose {picked['label']}", brief

    def _carry_on(
        self, item: Item, task: Task, answer: Answer, brief: str | None
    ) -> None:
        # The card shows the answer, so the thread gets no copy of it as a message.
        if answer.something_else is not None:
            brief = (
                "The principal answered your question in their own words: "
                f"{item.body['question']}\n{answer.something_else}\nCarry on with that."
            )
        if brief is not None:
            self._ledger.create(
                NewTask(
                    name=f"Carry on: {task.name}",
                    assignee=task.requester,
                    requester=PRINCIPAL,
                    brief=brief,
                    thread_id=task.thread_id,
                    parent_id=task.id,
                )
            )
            self._workers.kick()
        else:
            self._ledger.add_notice(
                task.requester,
                make_gist(f"The principal declined: {task.name}"),
                urgent=False,
                thread_id=task.thread_id,
                task_id=task.id,
            )

    # --- overdue --------------------------------------------------------------

    def sweep_overdue(self, now: datetime | None = None) -> None:
        """Mark every open ask past its needed-by overdue, and tell its requester."""
        now = now or self._store.now()
        held = [i for i in self._store.waiting_held_asks() if i.body["state"] == "open"]
        for item in [*self._store.open_asks(), *held]:
            needed_by = item.body.get("needed_by")
            if needed_by is None or datetime.fromisoformat(needed_by) > now:
                continue
            task = self._ledger.require(item.body["task_id"])
            overdue = {**item.body, "state": "overdue"}
            if item.thread_id == HELD_THREAD:
                self._store.revise_held_ask(item, overdue)
            else:
                self._sessions.revise_ask(item, overdue)
            self._ledger.add_notice(
                task.requester,
                make_gist(f"{task.name} is past its needed-by and still waits"),
                urgent=False,
                thread_id=task.thread_id,
                task_id=task.id,
            )
