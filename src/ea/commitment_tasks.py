"""The ledger's item for a commitment the principal owes by a date.

An agent's Store holds the commitment; the daemon's ledger holds one principal task
for it, linked by (agent, record ref) in `commitment_tasks`. One action carries its
consequences: closing the task ends the record (`settle`, called on every task change),
and writing over, ending or forgetting the record moves or closes the task (`put`,
`close`, called from the daemon routes in `ea.commitment_api`).
"""

from datetime import datetime

import sqlalchemy as sa

from ea.api_common import refuse
from ea.ledger import CLOSED, DONE, PRINCIPAL, Ledger, NewTask, Task
from ea.memory.lifecycle import end_record
from ea.memory.stores import MemoryStores
from ea.store import Store, commitment_tasks_table
from ea.timeutil import system_timezone

DONE_REASON = "done by the principal"
CANCELLED_REASON = "cancelled"
ACTOR = "principal"


def due_time(day: str) -> datetime:
    """The moment a `YYYY-MM-DD` due date ends: its last minute, in the machine's zone."""
    try:
        return datetime.fromisoformat(day).replace(
            hour=23, minute=59, tzinfo=system_timezone()
        )
    except ValueError:
        raise refuse(422, f"'{day}' is not a date: use YYYY-MM-DD") from None


def _brief(agent: str, ref: str) -> str:
    return f"{agent} wrote this as {ref} in its Store: `ea show {ref} --store {agent}`"


class CommitmentTasks:
    """Keep the ledger's items and the Stores' commitments in step."""

    def __init__(self, store: Store, ledger: Ledger, stores: MemoryStores) -> None:
        """Link tasks in `store`'s ledger to records in `stores`."""
        self._engine = store.engine
        self._ledger = ledger
        self._stores = stores

    def _linked(self, agent: str, ref: str) -> Task | None:
        with self._engine.connect() as conn:
            task_id = conn.execute(
                sa.select(commitment_tasks_table.c.task_id).where(
                    commitment_tasks_table.c.agent == agent,
                    commitment_tasks_table.c.record_ref == ref,
                )
            ).scalar()
        return None if task_id is None else self._ledger.get(task_id)

    def _unlink(self, task_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(commitment_tasks_table).where(
                    commitment_tasks_table.c.task_id == task_id
                )
            )

    def put(
        self, agent: str, ref: str, title: str, due: str, replaces: str | None
    ) -> Task:
        """The item for `ref`: the one `replaces` had, moved to it, else a new task."""
        found = self._linked(agent, replaces) if replaces else None
        found = found or self._linked(agent, ref)
        when = due_time(due)
        if found is not None and found.status not in CLOSED:
            moved = self._ledger.edit(
                found, name=title, brief=_brief(agent, ref), due=when
            )
            with self._engine.begin() as conn:
                conn.execute(
                    sa.update(commitment_tasks_table)
                    .where(commitment_tasks_table.c.task_id == found.id)
                    .values(record_ref=ref)
                )
            return moved
        if found is not None:
            self._unlink(found.id)
        task = self._ledger.create(
            NewTask(
                name=title,
                assignee=PRINCIPAL,
                requester=agent,
                brief=_brief(agent, ref),
                due=when,
            )
        )
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(commitment_tasks_table).values(
                    task_id=task.id, agent=agent, record_ref=ref
                )
            )
        return task

    def close(self, agent: str, ref: str) -> bool:
        """Cancel the item for `ref`, if it has a live one; the record is not touched."""
        found = self._linked(agent, ref)
        if found is None:
            return False
        self._unlink(found.id)  # first, so the change does not settle the record
        if found.status not in CLOSED:
            self._ledger.cancel(found)
        return True

    def settle(self, task: Task) -> None:
        """A linked task closed: end its record, saying how."""
        if task.status not in CLOSED:
            return
        with self._engine.connect() as conn:
            link = conn.execute(
                sa.select(
                    commitment_tasks_table.c.agent, commitment_tasks_table.c.record_ref
                ).where(commitment_tasks_table.c.task_id == task.id)
            ).one_or_none()
        if link is None:
            return
        agent, ref = link
        reason = DONE_REASON if task.status == DONE else CANCELLED_REASON
        if agent in self._stores.agents():  # never create a Store that is gone
            store = self._stores.open(agent, read_only=False)
            try:
                row = store.db.execute(
                    "SELECT valid_to FROM records WHERE id = ?", (int(ref[1:]),)
                ).fetchone()
                if row is not None and row[0] is None:
                    end_record(store, ref, reason=reason, on=None, actor=ACTOR)
            finally:
                store.close()
        self._unlink(task.id)
